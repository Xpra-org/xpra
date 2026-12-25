# This file is part of Xpra.
# Copyright (C) 2010 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from typing import Any
from collections.abc import Sequence

from xpra.common import noop, SizedBuffer
from xpra.os_util import POSIX, OSX
from xpra.util.objects import typedict
from xpra.util.env import envint
from xpra.server.source.stub import StubClientConnection
from xpra.net.packet_type import WEBCAM_ACK, WEBCAM_FRAME, WEBCAM_STOP
from xpra.net.webcam_packet import WebcamFrame, check_webcam_frame
from xpra.codecs.constants import RGB_FORMAT_BPP, check_rgb_buffer
from xpra.log import Logger

log = Logger("webcam")

MAX_WEBCAM_DEVICES = envint("XPRA_MAX_WEBCAM_DEVICES", 1)


class WebcamClientForwarder:
    """
    Placeholder device used in client_mode instead of a VirtualWebcam.
    Forwards compressed frames through the webcam-client's ClientConnection
    without any decode/re-encode step.
    """

    def __init__(self, device_id: int, w: int, h: int, target) -> None:
        self._device_id = device_id
        self._w = w
        self._h = h
        self._target = target

    def forward(self, frame_no: int, encoding: str, w: int, h: int, data, options: dict) -> None:
        self._target.send_async(WEBCAM_FRAME, self._device_id, frame_no, encoding, w, h, data, options)

    def get_width(self) -> int:
        return self._w

    def get_height(self) -> int:
        return self._h

    def clean(self) -> None:
        target = self._target
        self._target = None
        if target:
            target.send_async(WEBCAM_STOP, self._device_id, "session ended")

    def __repr__(self) -> str:
        return f"WebcamClientForwarder({self._device_id}, {self._w}x{self._h})"


# the only formats we accept for webcam frames, `open_only` validates the data against them:
WEBCAM_ENCODINGS = ("png", "jpeg", "webp")


def valid_encodings(args: Sequence[str]) -> list[str]:
    encodings = []
    for x in args:
        if x not in WEBCAM_ENCODINGS:
            log.warn("Warning: %s is not supported for webcam forwarding", x)
        else:
            encodings.append(x)
    return encodings


def find_csc_spec(src_format: str, dst_format: str):
    from xpra.codecs.video import getVideoHelper
    specs = getVideoHelper().get_csc_specs(src_format).get(dst_format, ())
    log("find_csc_spec(%s, %s) specs=%s", src_format, dst_format, specs)
    for spec in specs:
        if src_format not in spec.input_colorspace:
            continue
        if dst_format not in spec.output_colorspaces:
            continue
        return spec
    raise ValueError("cannot convert %r to %r", src_format, dst_format)


class WebcamConnection(StubClientConnection):
    """
    Handle webcam forwarding.
    """

    PREFIX = "webcam"

    @classmethod
    def is_needed(cls, caps: typedict) -> bool:
        if not caps.boolget(WebcamConnection.PREFIX):
            return False
        try:
            # webcam forwarding needs the pillow decoder (which requires PIL):
            from xpra.codecs.pillow.decoder import get_encodings  # pylint: disable=import-outside-toplevel
            if not get_encodings():
                # cythonized code can bind None for missing imports
                raise ImportError("no pillow decoder encodings")
        except ImportError:
            return False
        return True

    def __init__(self):
        super().__init__()
        self.webcam_enabled = False
        self.webcam_device = ""
        self.webcam_encodings = []
        self.webcam_client_mode = False
        self.webcam_forwarding_devices: dict = {}
        # device_id → (w, h) for client_mode requests awaiting a webcam-client subprocess
        self.webcam_pending_clients: dict[int, tuple[int, int]] = {}

    def init_from(self, _protocol, server) -> None:
        webcam = server.subsystems["webcam"]
        self.webcam_enabled = webcam.enabled
        self.webcam_device = webcam.device
        self.webcam_encodings = valid_encodings(webcam.encodings)
        self.webcam_client_mode = webcam.client_mode
        log("WebcamMixin: enabled=%s, device=%s, encodings=%s, client_mode=%s",
            self.webcam_enabled, self.webcam_device, self.webcam_encodings, self.webcam_client_mode)

    def init_state(self) -> None:
        # for each webcam device_id, the actual device used (VirtualWebcam or WebcamClientForwarder)
        self.webcam_forwarding_devices: dict = {}
        self.webcam_pending_clients: dict[int, tuple[int, int]] = {}
        self.webcam_client_mode: bool = False

    def cleanup(self) -> None:
        self.stop_all_virtual_webcams()

    def get_info(self) -> dict[str, Any]:
        return {
            WebcamConnection.PREFIX: {
                "encodings": self.webcam_encodings,
                "active-devices": len(self.webcam_forwarding_devices),
            }
        }

    def get_device_options(self, device_id: int) -> dict[Any, Any]:  # pylint: disable=unused-argument
        if not POSIX or OSX or not self.webcam_enabled:
            return {}
        if self.webcam_device:
            # use the device specified:
            return {
                0: {
                    "device": self.webcam_device,
                },
            }
        from xpra.platform.posix.webcam import get_virtual_video_devices  # pylint: disable=import-outside-toplevel
        return get_virtual_video_devices()

    def request_webcam_client_forwarder(self, device_id: int, w: int, h: int) -> None:
        """Record a pending client_mode request.
        The WebcamClientForwarder is constructed in attach_webcam_client()
        once the webcam-client subprocess has connected back."""
        self.webcam_pending_clients[device_id] = (w, h)
        log.info("webcam forwarding using webcam-client process")
        log.info(" device %i, %ix%i", device_id, w, h)

    def attach_webcam_client(self, device_id: int, target) -> bool:
        """Bind a pending client_mode request to the webcam-client subprocess's ClientConnection."""
        wh = self.webcam_pending_clients.pop(device_id, None)
        if wh is None:
            log.warn("Warning: attach_webcam_client: no pending request for device %i", device_id)
            return False
        w, h = wh
        self.webcam_forwarding_devices[device_id] = WebcamClientForwarder(device_id, w, h, target)
        log("webcam-client attached for device %i, sending ack", device_id)
        self.send_webcam_ack(device_id, 0, w, h)
        return True

    def send_webcam_ack(self, device, frame: int, *args) -> None:
        self.send_async(WEBCAM_ACK, device, frame, *args)

    def send_webcam_stop(self, device, message) -> None:
        self.send_async(WEBCAM_STOP, device, message)

    def start_virtual_webcam(self, device_id, w: int, h: int) -> bool:
        log("start_virtual_webcam%s", (device_id, w, h))
        if w <= 0 or h <= 0:
            raise ValueError(f"invalid webcam dimensions: {w}x{h}")
        if self.webcam_forwarding_devices.get(device_id):
            log.warn("Warning: virtual webcam device %s already in use,", device_id)
            log.warn(" stopping it first")
            self.stop_virtual_webcam(device_id)

        def fail(msg) -> None:
            log.error("Error: cannot start webcam forwarding")
            log.error(" %s", msg)
            self.send_webcam_stop(device_id, msg)

        if not self.webcam_enabled:
            fail("webcam forwarding is disabled")
            return False
        devices = self.get_device_options(device_id)
        if not devices:
            fail("no virtual devices found")
            return False
        if len(self.webcam_forwarding_devices) > MAX_WEBCAM_DEVICES:
            ndev = len(self.webcam_forwarding_devices)
            fail(f"too many virtual devices are already in use: {ndev}")
            return False
        errs: dict[str, str] = {}
        for vid, device_info in devices.items():
            log("trying device %s: %s", vid, device_info)
            device_str = device_info.get("device")
            try:
                # pylint: disable=import-outside-toplevel
                from xpra.codecs.v4l2.virtual import VirtualWebcam, get_input_colorspaces
                in_cs = get_input_colorspaces()
                p = VirtualWebcam()
                src_format = in_cs[0]
                p.init_context(w, h, w, src_format, device_str)
                self.webcam_forwarding_devices[device_id] = p
                log.info("webcam forwarding using %s", device_str)
                # this tell the client to start sending, and the size to use - which may have changed:
                self.send_webcam_ack(device_id, 0, p.get_width(), p.get_height())
                return True
            except Exception as e:
                log.error("Error: failed to start virtual webcam")
                log.error(" using device %s: %s", vid, device_info, exc_info=True)
                errs[device_str] = str(e)
                del e
        fail("all devices failed")
        if len(errs) > 1:
            log.error(" tried %i devices:", len(errs))
        for device_str, err in errs.items():
            log.error(" %s : %s", device_str, err)
        return False

    def stop_all_virtual_webcams(self) -> None:
        log("stop_all_virtual_webcams() stopping: %s", self.webcam_forwarding_devices)
        for device_id in tuple(self.webcam_forwarding_devices.keys()):
            self.stop_virtual_webcam(device_id)

    def stop_virtual_webcam(self, device_id, message="") -> None:
        webcam = self.webcam_forwarding_devices.pop(device_id, None)
        log("stop_virtual_webcam(%s, %s) webcam=%s", device_id, message, webcam)
        if not webcam:
            log.warn("Warning: cannot stop webcam device %s: no such context!", device_id)
            return
        try:
            webcam.clean()
        except Exception as e:
            log.error("Error stopping virtual webcam device: %s", e)
            log("%s.clean()", exc_info=True)

    def process_webcam_frame(self, device_id, frame_no: int, encoding: str, w: int, h: int, data: SizedBuffer, options: dict) -> bool:
        webcam = self.webcam_forwarding_devices.get(device_id)
        pending = self.webcam_pending_clients.get(device_id)
        log("process_webcam_frame: device %s, frame no %i: %s %ix%i, %i bytes, options=%s, webcam=%s, pending=%s",
            device_id, frame_no, encoding, w, h, len(data), options, webcam, pending)
        encodings = tuple(self.webcam_encodings) + (("mmap", ) if getattr(self, "mmap_supported", False) else ())
        if error := check_webcam_frame(WebcamFrame(device_id, frame_no, encoding, w, h, data, options), encodings):
            log.error("Error: invalid webcam frame %i for device %i", frame_no, device_id)
            log.error(" %s", error)
            self.send_webcam_stop(device_id, error)
            if webcam:
                self.stop_virtual_webcam(device_id)
            return False

        def ack() -> None:
            self.send_webcam_ack(device_id, frame_no)

        if pending and frame_no < 100:
            ack()
            return True

        if not webcam:
            log.error("Error: webcam forwarding is not active, dropping frame")
            self.send_webcam_stop(device_id, "not started")
            return False
        # client_mode: forward the compressed packet directly, no decode/re-encode
        forward = isinstance(webcam, WebcamClientForwarder)
        free = noop
        try:
            if encoding == "mmap":
                chunks = options.pop("chunks", ())
                mmap_read_area = getattr(self, "mmap_read_area", None)
                if not mmap_read_area:
                    raise ValueError("received an mmap webcam frame, but there is no mmap read area")
                pixels, free = mmap_read_area.mmap_read(*chunks)
                rgb_pixel_format = options.get("pixel-format", "BGRX")
                # the chunks may not hold enough pixels for the frame:
                check_rgb_buffer(rgb_pixel_format, len(pixels), w, h, w * RGB_FORMAT_BPP.get(rgb_pixel_format, 0), "mmap webcam frame")
            else:
                # pylint: disable=import-outside-toplevel
                from xpra.codecs.pillow.decoder import open_only
                if forward:
                    # shortcut: just forward the compressed data:
                    webcam.forward(frame_no, encoding, w, h, data, options)
                    ack()
                    return True
                img = open_only(data, (encoding,))
                # only the header has been parsed so far:
                if img.size != (w, h):
                    raise ValueError(f"{encoding} image is {img.size[0]}x{img.size[1]} but the frame is {w}x{h}")
                if img.mode != "RGBA":
                    img = img.convert("RGBA")
                pixels = img.tobytes("raw", "BGRA")
                rgb_pixel_format = "BGRX"

            from xpra.codecs.image import ImageWrapper
            bpp = RGB_FORMAT_BPP[rgb_pixel_format]
            bgrx_image = ImageWrapper(0, 0, w, h, (pixels,), rgb_pixel_format, 32, w * bpp, bpp, planes=ImageWrapper.PACKED)
            if forward:
                # re-compress because the webcam-client doesn't set up mmap:
                from xpra.codecs.image import to_pil_encoding
                data = to_pil_encoding(bgrx_image, "webp")
                webcam.forward(frame_no, "webp", w, h, data, {})
                ack()
                return True

            src_format = webcam.get_src_format()
            if not src_format:
                log("no webcam src format")
                # closed / closing
                return False
            try:
                csc_spec = find_csc_spec(rgb_pixel_format, src_format)
            except ValueError as e:
                message = f"cannot convert {rgb_pixel_format!r} to {src_format!r}: {e}"
                log(f"Warning: {message}")
                self.send_webcam_stop(device_id, message)
                return False
            tw = webcam.get_width()
            th = webcam.get_height()
            csc = csc_spec.make_instance()
            # v4l2 devices expect studio range YUV:
            csc.init_context(w, h, rgb_pixel_format, tw, th, src_format, typedict({"full-range": False}))
            image = csc.convert_image(bgrx_image)
            webcam.push_image(image)
            # tell the client all is good:
            ack()
            return True
        except Exception as e:
            log("error on %ix%i frame %i using encoding %s", w, h, frame_no, encoding, exc_info=True)
            log.error("Error processing webcam frame:")
            msg = str(e)
            if not msg:
                msg = "unknown error"
                log.error(f" {webcam} error", exc_info=True)
            log.error(" %s", msg)
            self.send_webcam_stop(device_id, msg)
            self.stop_virtual_webcam(device_id)
            return False
        finally:
            free()
