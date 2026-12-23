# Fuzz harnesses

[Atheris](https://github.com/google/atheris) harnesses for the parsers and native routines that handle network input.
The protocol harnesses run in [OSS-Fuzz](https://github.com/google/oss-fuzz/tree/master/projects/xpra), see [#5148](https://github.com/Xpra-org/xpra/issues/5148).
New harnesses need to be added to the OSS-Fuzz project build before they run continuously there.

| harness | target |
|---|---|
| `rencodeplus_fuzzer.py` | the `rencodeplus` packet decoder |
| `packet_header_fuzzer.py` | packet header parsing, validation and resynchronization |
| `decompress_fuzzer.py` | the `lz4`, `brotli` and `zstd` decompressors |
| `packet_datagram_fuzzer.py` | a whole packet: header, decompression and decoding |
| `websocket_header_fuzzer.py` | websocket frames, including the native unmasking code |
| `http_request_fuzzer.py` | the bounded HTTP request reader, request line and headers |
| `rfb_fuzzer.py` | the RFB server handshake and client message parsers |
| `rdp_fuzzer.py` | RDP TPKT framing and X.224 connection handshakes |
| `ssh_fuzzer.py` | Paramiko's SSH banner and binary packet parsers |
| `image_geometry_fuzzer.py` | Cython r210 conversion, bitmap rectangles, plane scanning, and mmap chunk bounds |
| `libva_parser_fuzzer.c` | the vp8, vp9 and h264 header parsers of the libva decoder, and its h264 reference tracking |

`make_corpus.py` generates the seed corpus from valid packets.

## Running locally

Against the working tree, using a build with the Cython extensions compiled in place:
```sh
pip install atheris paramiko
python3 setup.py build_ext --inplace
PYTHONPATH=. python3 tests/fuzz/make_corpus.py /tmp/corpus
PYTHONPATH=. python3 tests/fuzz/rencodeplus_fuzzer.py -max_total_time=60 /tmp/corpus/rencodeplus_fuzzer
```
`libva_parser_fuzzer.c` is a [libFuzzer](https://llvm.org/docs/LibFuzzer.html) harness,
it does not need a GPU or a build of xpra:
```sh
clang -g -O1 -fsanitize=fuzzer,address,undefined -fno-sanitize-recover=all -I. tests/fuzz/libva_parser_fuzzer.c \
    $(pkg-config --cflags --libs libva libva-drm) -o /tmp/libva_parser_fuzzer
/tmp/libva_parser_fuzzer -max_total_time=60 -timeout=5 /tmp/corpus/libva_parser_fuzzer
```

The Atheris command above only instruments the Python code. To also get coverage and sanitizer checks for the native code,
use the OSS-Fuzz tooling with a local checkout:
```sh
python3 infra/helper.py build_image xpra
python3 infra/helper.py build_fuzzers --sanitizer address xpra /path/to/xpra
python3 infra/helper.py run_fuzzer xpra rencodeplus_fuzzer
```
