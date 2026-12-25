# This file is part of Xpra.
# Copyright (C) 2025 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import sys
import os.path
from math import ceil
from typing import Any
from time import monotonic
from collections.abc import Buffer, Sequence

from xpra.common import noop
from xpra.net.constants import ConnectionMessage
from xpra.os_util import gi_import
from xpra.util.env import envint
from xpra.util.objects import typedict
from xpra.util.str_fn import csv
from xpra.net.common import Packet, MmapPointerError, REMOTE_CODEC_PROTOCOL_VERSION, packet_handler
from xpra.util.version import protocol_compat_check
from xpra.net.compression import Compressed
from xpra.net.protocol.socket_handler import SocketProtocol
from xpra.codecs.image import ImageWrapper, PlanarFormat
from xpra.codecs.constants import (
    COMPRESS_RATIO, COMPRESS_FMT_SUFFIX, TransientCodecException,
    RGB_FORMAT_BPP, check_image_size, check_rgb_buffer,
)
from xpra.server.base import ServerBase
from xpra.codecs.video import getVideoHelper
from xpra.net.packet_type import (
    CONTEXT_CLOSE, CONTEXT_COMPRESS, CONTEXT_DATA, CONTEXT_REQUEST, CONTEXT_RESPONSE, ENCODE,
    ENCODE_RESPONSE,
)
from xpra.log import Logger

GLib = gi_import("GLib")

log = Logger("server", "encoder")
compresslog = Logger("compress")

# ensure we don't create loops!
codec_key = "xpra.codecs.remote"
assert codec_key not in sys.modules
# noinspection PyTypeChecker
sys.modules[codec_key] = None


SAVE_TO_FILE = os.environ.get("XPRA_SAVE_TO_FILE", "")
CONTEXT_READY_TIMEOUT = envint("XPRA_ENCODER_CONTEXT_READY_TIMEOUT", 10)
SAVE_TO_FILE_FORMAT = os.environ.get("XPRA_SAVE_TO_FILE_FORMAT", "png")
assert (not SAVE_TO_FILE) and SAVE_TO_FILE_FORMAT in ("jpeg", "png", "webp")

COMPRESS_FMT = (
    "compress: %5.1fms for %4ix%-4i pixels at %4i,%-4i               using %9s" + COMPRESS_RATIO + COMPRESS_FMT_SUFFIX
)


def add_device_context(ss, options: dict):
    device_context = ss.allocate_cuda_device_context()
    log(f"add_device_context: cuda_device_context={device_context}")
    if device_context:
        options["cuda-device-context"] = device_context


def _make_video_encoder(encoding: str, src_format: str, codec_type=""):
    specs = getVideoHelper().get_encoder_specs(encoding).get(src_format, ())
    if not specs:
        return None

    def find_spec():
        for espec in specs:
            if codec_type and espec.codec_type != codec_type:
                continue
            assert espec.encoding == encoding
            assert espec.input_colorspace == src_format
            return espec
        return specs[0]

    spec = find_spec()
    return spec.make_instance()


def csc_image(image: ImageWrapper, format_options: Sequence[str]) -> ImageWrapper | None:
    pixel_format = image.get_pixel_format()
    width = image.get_width()
    height = image.get_height()
    for fmt in format_options:
        for csc_spec in getVideoHelper().get_csc_specs(pixel_format).get(fmt, ()):
            log(f"csc {pixel_format!r} -> {csc_spec.codec_type!r} via {csc_spec!r}")
            converter = csc_spec.make_instance()
            converter.init_context(width, height, pixel_format, width, height, fmt, typedict())
            result = converter.convert_image(image)
            converter.clean()
            log(f" -> {result}")
            return result
    return None


class EncoderServer(ServerBase):
    # we only use the modern packet type names:
    PROTOCOL_VERSION = REMOTE_CODEC_PROTOCOL_VERSION

    def __init__(self):
        log("EncoderServer.__init__()")
        ServerBase.__init__(self)
        self.session_type = "encoder"
        self.encoders: dict[str, dict[int, Any]] = {}

    def __repr__(self):
        return "EncoderServer"

    def init(self, opts) -> None:
        # this also dispatches `init` to all the subsystems used below:
        super().init(opts)
        from xpra.codecs.pillow.encoder import get_encodings
        encodings = get_encodings()
        if enc := self.get_subsystem("encoding"):
            if enc.encoding not in ("auto", ) and enc.encoding not in encodings:
                raise ValueError(f"unsupported encoding {enc.encoding!r}")
        if sharing := self.get_subsystem("sharing"):
            # default to True rather than None (aka "auto"):
            sharing.sharing = sharing.sharing is not False

    def cleanup_source(self, source) -> None:
        if encoders := self.encoders.pop(source.uuid, {}):
            # the encode thread may still be using these encoders,
            # and they must be cleaned before the cuda device context they may be using -
            # which is also freed from the encode thread, and queued after this one
            # since `EncodingsConnection.cleanup` only runs from `source.close()` below:
            source.call_in_encode_thread_at_end(self.clean_encoders, source, encoders)
        super().cleanup_source(source)

    @staticmethod
    def clean_encoders(source, encoders: dict[int, Any]) -> None:
        log("clean_encoders(%s, %s)", source, encoders)
        for seq, encoder in encoders.items():
            try:
                encoder.clean()
            except RuntimeError:
                log.error(f"Error cleaning encoder {encoder} for sequence {seq} of connection {source}")

    def parse_hello(self, ss, c: typedict) -> str | ConnectionMessage:
        if err := super().parse_hello(ss, c):
            return err
        # v7 clients use the legacy packet type names, which we don't use:
        if err := protocol_compat_check(c.inttupleget("protocol-version"), REMOTE_CODEC_PROTOCOL_VERSION):
            return f"incompatible version: {err}"
        from xpra.server.source.encoding import EncodingsConnection
        if not isinstance(ss, EncodingsConnection):
            return "client did not enable encoding"
        return ""

    def add_new_client(self, ss, *args) -> None:
        super().add_new_client(ss, *args)
        ss.protocol.large_packets.append(ENCODE_RESPONSE)
        # the packet handlers run on the network parse thread,
        # so the encode thread they would start would inherit its seccomp filter,
        # which does not allow the video encoders to initialize, ie: `eventfd2` for CUDA:
        # start it now instead (see `docs/Usage/Seccomp.md`)
        ss.call_in_encode_thread(noop)

    @packet_handler(ENCODE)
    def _process_encode(self, proto: SocketProtocol, packet: Packet) -> None:
        # this function is only used by the `encode` client,
        # not the `remote` encoder
        ss = self.get_server_source(proto)
        if not ss:
            return
        ss.call_in_encode_thread(self.do_process_encode, ss, proto, packet)

    def do_process_encode(self, ss, proto: SocketProtocol, packet: Packet) -> None:
        input_coding = packet.get_str(1)
        pixel_format = packet.get_str(2)
        raw_data = packet.get_buffer(3)
        width = packet.get_u16(4)
        height = packet.get_u16(5)
        rowstride = packet.get_u32(6)
        options = packet.get_dict(7)
        metadata = packet.get_dict(8)
        depth = 32
        bpp = 4
        full_range = True
        encoding = "png" if ss.encoding in ("auto", "") else ss.encoding
        log("encode request from %s, %s to %s (from %s)", ss, input_coding, encoding, ss.encoding)
        # connection encoding options:
        eo = dict(ss.default_encoding_options)
        # the request can override:
        eo.update(options)
        log("using settings: %s", eo)
        free = noop
        rgb_data = raw_data
        if input_coding == "mmap":
            if not ss.mmap_supported or not ss.mmap_read_area:
                raise RuntimeError("mmap packet but mmap read is not available")
            chunks = options.pop("chunks", ())
            rgb_data, free = ss.mmap_read_area.mmap_read(*chunks)
        if options.get("lz4", 0) > 0:
            from xpra.net.lz4.lz4 import decompress
            rgb_data = decompress(rgb_data, max_size=64*1024*1024)
            free()
            free = noop

        try:
            # these dimensions, rowstride and pixel format are all attacker controlled,
            # validate them against the buffer before handing them to a codec:
            # a tiny packet claiming a huge `width` x `height` (or a large `scaled-*` request)
            # would otherwise make an encoder allocate gigabytes (DoS), see `oom-client.py`
            if pixel_format not in RGB_FORMAT_BPP:
                raise ValueError(f"unsupported pixel format {pixel_format!r}")
            check_rgb_buffer(pixel_format, len(rgb_data), width, height, rowstride, "encode request")
            for attr in ("scaled-width", "scaled-height"):
                if (scaled := eo.get(attr)) is not None:
                    check_image_size(int(scaled), 1, attr)
            image = ImageWrapper(0, 0, width, height, (rgb_data,), pixel_format, depth, rowstride,
                                 bpp, PlanarFormat.PACKED, True, None, full_range)
            if SAVE_TO_FILE:
                from xpra.codecs.debug import save_imagewrapper
                now = int(monotonic()*1000)
                filename = f"{now}.{SAVE_TO_FILE_FORMAT}"
                save_imagewrapper(image, filename)
                log.info(f"saved {image}, pixels={len(rgb_data)} {type(rgb_data)} to {filename!r}")
            from xpra.codecs.pillow.encoder import encode, get_encodings
            if encoding in get_encodings():
                # simple path: use pillow
                coding, compressed, client_options, width, height, stride, bpp = encode(encoding, image, typedict(eo))
                bdata = compressed.data
            else:
                # try a video encoder:
                encoder = _make_video_encoder(encoding, pixel_format)
                if not encoder:
                    msg = f"no video encoders found for {encoding!r} and {pixel_format!r}"
                    log(msg)
                    especs = getVideoHelper().get_encoder_specs(encoding)
                    input_cs_options = ()
                    if especs:
                        input_cs_options = tuple(especs.keys())
                        if image := csc_image(image, input_cs_options):
                            pixel_format = image.get_pixel_format()
                            encoder = _make_video_encoder(encoding, pixel_format)
                    if not encoder:
                        log(f" supported pixel formats for {encoding!r}: %s", csv(input_cs_options))
                        raise ValueError(msg)
                add_device_context(ss, options)
                try:
                    encoder.init_context(encoding, width, height, pixel_format, typedict(options))
                    bdata, client_options = encoder.compress_image(image, typedict(options))
                finally:
                    # A one-shot encoder has no owner after this request.
                    # Always clean it explicitly so its CUDA resources are
                    # released under the correct context rather than from
                    # Encoder.__dealloc__.
                    try:
                        encoder.clean()
                    except Exception:
                        # Do not replace a successful encode result or mask
                        # the original encode failure with a cleanup error.
                        log.error(f"Error cleaning one-shot encoder {encoder}", exc_info=True)
                bpp = 24
                stride = 0
                coding = encoding
        except (TypeError, ValueError, BufferError, RuntimeError) as e:
            log("encode failed", exc_info=True)
            self.network.disconnect_client(proto, ConnectionMessage.SERVER_ERROR, f"failed to encode: {e}")
            return
        finally:
            free()
        packet = Packet(ENCODE_RESPONSE, coding, bdata, client_options, width, height, stride, bpp, metadata)
        ss.send_async(*packet)

    @packet_handler(CONTEXT_CLOSE)
    def _process_context_close(self, proto: SocketProtocol, packet: Packet) -> None:
        ss = self.get_server_source(proto)
        if not ss:
            return
        ss.call_in_encode_thread(self.do_process_context_close, ss, packet)

    def do_process_context_close(self, ss, packet: Packet) -> None:
        seq = packet.get_u64(1)
        message = packet.get_str(2)
        encoder = self.encoders.get(ss.uuid, {}).pop(seq, None)
        if not encoder:
            log(f"closing: encoder not found for uuid {ss.uuid!r} and sequence {seq}")
            return
        log(f"context-close: {encoder!r}, {message=}")
        try:
            encoder.clean()
        except RuntimeError:
            log.error(f"Error cleaning encoder {encoder} for sequence {seq} of connection {ss}")

    @packet_handler(CONTEXT_REQUEST)
    def _process_context_request(self, proto: SocketProtocol, packet: Packet) -> None:
        ss = self.get_server_source(proto)
        if not ss:
            return
        ss.call_in_encode_thread(self.do_process_context_request, ss, packet)

    def do_process_context_request(self, ss, packet: Packet) -> None:
        seq = packet.get_u64(1)
        codec_type = packet.get_str(2)
        encoding = packet.get_str(3)
        width = packet.get_u16(4)
        height = packet.get_u16(5)
        src_format = packet.get_str(6)
        options = packet.get_dict(7)
        try:
            encoder = _make_video_encoder(encoding, src_format, codec_type)
            add_device_context(ss, options)
            encoder.init_context(encoding, width, height, src_format, typedict(options))
            self.encoders.setdefault(ss.uuid, {})[seq] = encoder
            log(f"new encoder: {encoder}")
        except (RuntimeError, ValueError) as e:
            log("context request failed", exc_info=True)
            ss.send(CONTEXT_RESPONSE, seq, False, f"initialization error: {e}", {})
            return
        # some encoders finish their initialization in a thread, ie: nvenc,
        # and they cannot compress anything until then:
        # the client must not use the encoder before we send the response
        start = monotonic()

        def send_response_when_ready() -> bool:
            if encoder.is_closed():
                ss.send(CONTEXT_RESPONSE, seq, False, "initialization failed", {})
            elif encoder.is_ready():
                log("%s ready after %ims", encoder, (monotonic() - start) * 1000)
                ss.send(CONTEXT_RESPONSE, seq, True, "", encoder.get_info())
            elif monotonic() - start > CONTEXT_READY_TIMEOUT:
                log.warn(f"Warning: encoder {encoder} is still not ready after {CONTEXT_READY_TIMEOUT} seconds")
                ss.send(CONTEXT_RESPONSE, seq, False, "initialization timeout", {})
            else:
                # check again later:
                return True
            return False

        if send_response_when_ready():
            GLib.timeout_add(10, send_response_when_ready)

    @packet_handler(CONTEXT_COMPRESS)
    def _process_context_compress(self, proto: SocketProtocol, packet: Packet) -> None:
        ss = self.get_server_source(proto)
        if not ss:
            return
        ss.call_in_encode_thread(self.do_process_context_compress, ss, packet)

    def do_process_context_compress(self, ss, packet: Packet) -> None:
        seq = packet.get_u64(1)
        metadata = packet.get_dict(2)
        options = packet.get_dict(4)
        send_opts = packet.get_dict(5)
        encoder = self.encoders.get(ss.uuid, {}).get(seq)
        if not encoder:
            log.error(f"Error encoder not found for uuid {ss.uuid!r} and sequence {seq}")
            ss.send(CONTEXT_DATA, seq, b"", {"error": "context not found"}, {})
            return
        encoding = encoder.get_encoding()
        free_cb = []

        def free_all() -> None:
            for free_fn in free_cb:
                free_fn()
            free_cb[:] = []

        chunks = send_opts.pop("chunks", ())
        planes = PlanarFormat(metadata.get("planes", PlanarFormat.PACKED))
        if planes == PlanarFormat.INVALID:
            raise ValueError("invalid pixel plane format")
        packed = planes == PlanarFormat.PACKED
        log("compress request with %i planes, mmap chunks=%s", planes, chunks)
        start = monotonic()
        try:
            if chunks:
                if packet.get_typed(3, bytes):
                    raise ValueError("mmap pixels require an empty inline payload")
                if packed:
                    pixels, free = ss.mmap_read_area.mmap_read(*chunks)
                    free_cb.append(free)
                else:
                    if len(chunks) != planes:
                        raise ValueError(f"expected {planes} mmap pixel planes, got {len(chunks)}")
                    pixels = []
                    for plane_chunks in chunks:
                        plane_pixels, free = ss.mmap_read_area.mmap_read(*plane_chunks)
                        free_cb.append(free)
                        pixels.append(plane_pixels)
            elif packed:
                pixels = packet.get_typed(3, Buffer)
            else:
                pixels = packet.get_sequence(3)
                if len(pixels) != planes:
                    raise ValueError(f"expected {planes} pixel planes, got {len(pixels)}")
                if not all(isinstance(plane, Buffer) for plane in pixels):
                    raise TypeError("each pixel plane must support the buffer protocol")

            if send_opts.get("lz4", 0) > 0:
                from xpra.net.lz4.lz4 import decompress
                pixels = decompress(pixels) if packed else [decompress(plane) for plane in pixels]
                free_all()

            metadata["pixels"] = (pixels,) if packed else pixels
            image = ImageWrapper(**metadata)
            log(f"{encoder=} {image=}")
            add_device_context(ss, options)
            bdata, client_options = encoder.compress_image(image, typedict(options))
        except TransientCodecException as e:
            # ie: nvenc "failed to acquire cuda device lock", the client can try again:
            log("compress_image(%s, ..)", image, exc_info=True)
            ss.send(CONTEXT_DATA, seq, b"", {"error": str(e)}, {})
            return
        finally:
            free_all()

        delayed = client_options.get("delayed", 0)
        if bdata is None and not delayed:
            log.warn(f"Warning: no data from encoder {encoder}")
            log.warn(" options:%s", client_options)
            ss.send(CONTEXT_DATA, seq, b"", {"error": "no data from encoder"}, {})
            return
        reply_opts = {}
        data = Compressed(encoding, bdata or b"")
        if len(data) >= 4096:
            mmap_write_area = getattr(ss, "mmap_write_area", None)
            log(f"{len(bdata)} bytes, {client_options=}, {mmap_write_area=}")
            if mmap_write_area:
                try:
                    reply_opts["chunks"] = mmap_write_area.write_data(bdata)
                    data = b""
                except MmapPointerError as e:
                    # the client has corrupted the control header of its own mmap area,
                    # send the data the slow way instead:
                    log("write_data(%i bytes)", len(bdata), exc_info=True)
                    log.error("Error: %s", e)
                    log.error(" the client is not using the mmap area correctly, mmap is now disabled")
                    mmap_write_area.enabled = False
                    ss.mmap_write_area = None
        ss.send(CONTEXT_DATA, seq, data, client_options, reply_opts)
        end = monotonic()
        csize = len(bdata or b"")
        psize = image.get_bytesperpixel() * image.get_width() * image.get_height()
        x = image.get_x()
        y = image.get_y()
        outw = encoder.get_width()
        outh = encoder.get_height()
        compresslog(COMPRESS_FMT,
                    (end-start) * 1000, outw, outh, x, y, encoding,
                    100.0*csize/psize, ceil(psize/1024), ceil(csize/1024),
                    seq, client_options, options)
