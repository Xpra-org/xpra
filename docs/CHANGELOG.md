# Changelog

## [5.1.x] Unreleased
* 🖧 Network:
  * [handle empty hostnames without raising an exception](https://github.com/Xpra-org/xpra/commit/b97e18e5a6833582ff2932fb8527b6f97c280d0d)
  * [keep passwords out of socket endpoints and SSH connection failure logs](https://github.com/Xpra-org/xpra/commit/dc0f9eff8aace1cb26221a0b25a105eda931c689)
  * [close VSOCK connections and failed connection attempts without leaking file descriptors](https://github.com/Xpra-org/xpra/commit/3a348e0a14)
  * [retain per-socket authentication options on QUIC connections](https://github.com/Xpra-org/xpra/commit/6124c218e6)
  * [redirect HTTP directory requests to their URL path without exposing server filesystem paths](https://github.com/Xpra-org/xpra/commit/8433d721cd)
  * [avoid out-of-bounds WebSocket masking on short frames and correct masking across frame fragments](https://github.com/Xpra-org/xpra/commit/92822c60b504cb39e4a79db00b9699bbbbc66e47c)
  * [release connection capacity when an HTTP request takes over a socket](https://github.com/Xpra-org/xpra/commit/2a01dc9780a2fb153fab8bf0b26c82312ab97985)
  * [limit QUIC WebSocket and WebTransport streams when connection capacity is exhausted](https://github.com/Xpra-org/xpra/commit/e2cb65530a28c98c8e432c69f8c532fb745caaa4)
* 🌈 Encodings:
  * [show the last x264 frames when video pauses](https://github.com/Xpra-org/xpra/commit/9947ce1baa) [including pictures queued in the decoder](https://github.com/Xpra-org/xpra/commit/081dcfc3e4)
  * [prevent scroll detection from hanging on images taller than 16383 pixels](https://github.com/Xpra-org/xpra/commit/26995b91e2)
  * [avoid a V4L2 buffer overflow when the driver changes webcam frame dimensions](https://github.com/Xpra-org/xpra/commit/5ca64bcb73)
  * [avoid a crash when the x264 encoder cannot open a context](https://github.com/Xpra-org/xpra/commit/c731a781ae)
  * [release WebP pixel buffers when decoding fails](https://github.com/Xpra-org/xpra/commit/9e7fd64afe)
  * [release JPEG decoder resources when rejecting malformed image or alpha data](https://github.com/Xpra-org/xpra/commit/a1613d7b11)
  * [reject short or invalid planar image buffers before native colour conversion](https://github.com/Xpra-org/xpra/commit/f5d5cac80e)
  * [avoid out-of-bounds chroma reads when converting small or odd-sized YUV420P images](https://github.com/Xpra-org/xpra/commit/6210f3d2e7)
  * [check the size of every V4L2 webcam colour plane before copying it](https://github.com/Xpra-org/xpra/commit/e033cafad1)
  * [reject unsafe image dimensions and short pixel buffers before native conversion and decoding](https://github.com/Xpra-org/xpra/commit/a0450f8aef39b3a9eb514874ab2b1bbf10147ed3)
* SSL:
  * [refuse QUIC listeners that require client certificates because they cannot enforce that setting](https://github.com/Xpra-org/xpra/commit/5e70b0d79c)
  * [honour explicit QUIC trust-anchor data](https://github.com/Xpra-org/xpra/commit/6968c60ae4)
  * [honour QUIC trust-anchor files and directories and reject invalid paths](https://github.com/Xpra-org/xpra/commit/df704803c4)
  * [reject invalid TLS trust-anchor data instead of falling back to system certificates](https://github.com/Xpra-org/xpra/commit/263d7e3620)
  * [trust only the accepted certificate after a hostname mismatch and disregard older unsafe saved exceptions](https://github.com/Xpra-org/xpra/commit/26350707e443935624cb497a83c2ac79b95bc5e6)
  * [exclude private keys and other file contents from certificates sent during TLS upgrades](https://github.com/Xpra-org/xpra/commit/a52d23d582c8cc0091cc27d7b7bf23b723a29024)
* Server security:
  * [honour per-socket authentication on SSH connections](https://github.com/Xpra-org/xpra/commit/d3bdf0e1b9)
  * [restore SSH password authentication](https://github.com/Xpra-org/xpra/commit/844a27b385)
  * [retain the listener's authentication policy after an SSH upgrade](https://github.com/Xpra-org/xpra/commit/d3dd7357fc1dbf88f1f86d4a61a5e41507e53e8b)
  * [deny control commands and remote stop, exit, or detach requests in readonly mode](https://github.com/Xpra-org/xpra/commit/f5c68e5cf949a73031b2950b5a6d68286f41f125)
  * [deny printing and printer updates in readonly mode](https://github.com/Xpra-org/xpra/commit/f438ba22317501f98556f6bdbd904ce4a7afa805)
  * [honour disabled file and URL opening when a peer replies to a data request](https://github.com/Xpra-org/xpra/commit/7d43d0e408a8740c46be8cc9b7840858f56c0585)
* Windows:
  * [stop waiting for PDF print jobs when Windows fails to start them](https://github.com/Xpra-org/xpra/commit/40d1d0f75c)
  * [release GDI bitmaps when screen capture fails](https://github.com/Xpra-org/xpra/commit/e0377cf6dd)
  * [exclude Xpra's own windows from Windows shadow sessions](https://github.com/Xpra-org/xpra/commit/38add26902)
  * [restore taskbar lookup for Show Desktop and shadow capture](https://github.com/Xpra-org/xpra/commit/3d8b61682b)
* Packaging:
  * [include the cryptography asymmetric module in Windows and macOS bundles](https://github.com/Xpra-org/xpra/commit/2ce7409e73)

## [5.1.8] 2026-11-24
* Client and display:
  * [resend tray icon geometry when display scaling changes](https://github.com/Xpra-org/xpra/commit/005bd994eadc725da4cf043537eb974d14557bf5) [and accept resize counters in the tray handler](https://github.com/Xpra-org/xpra/commit/6de6bd8e7c8a7eb128c404536791071995d1b2b4)
  * [restore minimized X11 windows when the client gives them focus](https://github.com/Xpra-org/xpra/commit/6cfd4f3495a291c4d238aefab8f4fdfdccba62d6)
  * [suppress wheel-button events when `--mousewheel=no`](https://github.com/Xpra-org/xpra/commit/2baa80a0b2528cc883ae8dd314c89e3432a661f8)
  * [use declared defaults for unset window properties](https://github.com/Xpra-org/xpra/commit/39cedf95fd9b3f625b18ae048c6e95a43f8c8af0)
  * [ignore notification replies from disconnected clients](https://github.com/Xpra-org/xpra/commit/a600a4d3f759b68968c2e17dfee021e5f77ad757)
  * [report the signal that stopped the OpenGL probe](https://github.com/Xpra-org/xpra/commit/94ebb99ff9cb203f2e8fa4c338da58149b04a29b)
* 🌈 Encodings:
  * [allocate and validate full chroma planes for odd-sized video frames](https://github.com/Xpra-org/xpra/commit/aef1c8bcd8e63d988dc36dff63477593634a8a14)
  * [preserve the auto-refresh delay and interpret control-command delays in seconds](https://github.com/Xpra-org/xpra/commit/a434efed16691a4845cbc5c1bf17d2f167013f78)
  * [keep JPEG and WebP picture encoding available when clients omit their colour-space conversion modes](https://github.com/Xpra-org/xpra/commit/3f20988a1a8172bc59866932e62cfb5caa9598b2)
* 🖧 Network:
  * [let clients finish disconnecting when late packets arrive](https://github.com/Xpra-org/xpra/commit/7e85bc83dd6d6ff8d3225f34b0cb357285e384ab)
  * [restore proxy ping warnings and timeouts after a ping reply](https://github.com/Xpra-org/xpra/commit/d59bd3febf2340fb76609d3d4b76d0d759d2f52b)
  * [handle and log short packets in client and server callbacks](https://github.com/Xpra-org/xpra/commit/f113a439dad6e5ca9c2d8cd69327ee2106b5a17f)
  * [reject integers in packet fields that require byte strings](https://github.com/Xpra-org/xpra/commit/a83411aa8ef6ba5a46cc014fa215563e0e636a8c)
  * [report invalid decoder input as `ValueError`](https://github.com/Xpra-org/xpra/commit/6482e08eaf7bf3ae9cae0d23168002901d452738)
  * [avoid RFB callback errors when a packet arrives during cleanup](https://github.com/Xpra-org/xpra/commit/2bb18b7cb7615368a0578c08a972bd305d6cbf13)
  * [fix proxy connection handover and make the control socket optional](https://github.com/Xpra-org/xpra/commit/94be5dfe3316a6a8f0969f0ab005485b34f22bfb)
  * [avoid a second error when logging an empty HTTP request](https://github.com/Xpra-org/xpra/commit/c53d348c55e929ec4064e063fe4c3dbfd81ae714)
  * [show the original error when network interface parsing fails](https://github.com/Xpra-org/xpra/commit/485ed3f535775d1a723a6e83813b1f06b37b836a)
* SSL:
  * [support separate TLS certificate and key files while retaining combined-file lookup](https://github.com/Xpra-org/xpra/commit/b0aba3217798c7ab188e046ed9d636854d397cab)
  * [stop browsers prompting for a client certificate by default](https://github.com/Xpra-org/xpra/commit/82d8bb01a5c8e9078a0c6066b1d426e19283357f)
  * [use the TLS handshake timeout when upgrading WebSocket connections to WSS](https://github.com/Xpra-org/xpra/commit/8523ed0b6566223a9c541f374e5728cb35d741c6)
  * [shut down SSL readers promptly](https://github.com/Xpra-org/xpra/commit/816fab4d792532b5bf517f88990bd547c7609051)
  * [offer only HMAC digests in FIPS mode](https://github.com/Xpra-org/xpra/commit/8164a09fdaee455e603362717fcd887a2f37c208)
* Session startup and configuration:
  * [use the target user's home for `XAUTHORITY` so proxy-started sessions can start](https://github.com/Xpra-org/xpra/commit/8871ab6573a287aaae6e64830f6a9f41a9645c88)
  * [clean up the virtual display process group when running it as another user](https://github.com/Xpra-org/xpra/commit/7e856465d683425e5868a26665293506d3390768)
  * [accept existing Xpra runtime subdirectories that other users can read but cannot write to](https://github.com/Xpra-org/xpra/commit/b2fc98ea95e0eef36e68f41849aca38e5f90ac68)
  * [run the system service from its private working directory](https://github.com/Xpra-org/xpra/commit/b90022d1f23c6fc762a89c8e26f00608f380e3c9)
  * [start correctly when `XDG_RUNTIME_DIR` is empty](https://github.com/Xpra-org/xpra/commit/c5be00a8a8a06189eb31074b149a1916756bcd54)
  * [recognize directories writable by all users in permission checks](https://github.com/Xpra-org/xpra/commit/29936786335dba81070788244a5359178a2341d2)
  * [preserve command-line connect, disconnect and last-client-exit hooks when starting over SSH](https://github.com/Xpra-org/xpra/commit/87f4a4d93a631ba19dbb28c12c98e9e81985d20d)
  * [preserve default lists when parsing PulseAudio setup commands, key shortcuts and password files](https://github.com/Xpra-org/xpra/commit/5304d3c33849223a9ef4b2e41558d84c2996e0c3)
  * [document and test that `xpra.conf` takes precedence over `conf.d`](https://github.com/Xpra-org/xpra/commit/6d34d75aac688bc7be763e867c3c50f8a2c22802)
  * [suppress warnings about `audio-sink` in configurations from newer versions](https://github.com/Xpra-org/xpra/commit/babec0289d74f21307acc5656ede29466e8971f6)
  * [close the signal watcher's stdin when sending the exit request fails](https://github.com/Xpra-org/xpra/commit/c5a978af1978ea72dfa5593ac077d9d7b55c1796)
* 🔧 Platforms, build and packaging:
  * [update Ubuntu Stonking build dependencies](https://github.com/Xpra-org/xpra/commit/50d59337fa2545af60caf67de565d474cf703e26)
  * [stop Debian packaging when source extraction fails](https://github.com/Xpra-org/xpra/commit/8dbe8a7e0d3a62030bd0f565f7b1a6f8f0f311c5)
  * [fix CUDA compiler setup and add Clang build dependencies for Ubuntu Resolute and Stonking](https://github.com/Xpra-org/xpra/commit/aa988adbfc064817f4d395dc5b04418aeec9fa37)
  * [add a development package list for CentOS Stream 10](https://github.com/Xpra-org/xpra/commit/0465a44a706a648b52f3d05043d69ab83d1ea68f)
  * [correct the Cython package name in Fedora and Enterprise Linux build lists](https://github.com/Xpra-org/xpra/commit/3ec19b13558e05a66c180de77ccdefc252f92c38)
  * [set application and package versions to 5.1.8](https://github.com/Xpra-org/xpra/commit/983b7fc2aae84094d7118ae63a7d0675560c41e7)
* 📦 RPM:
  * [declare the `python3dist(xpra)` dependency capability on Fedora 42 and later](https://github.com/Xpra-org/xpra/commit/215b85986a14cc0ca3221019c295d572a51efa3d)
  * [`pylsqpack` 1.1.0, with the EL8 pin to 0.3.16 retained](https://github.com/Xpra-org/xpra/commit/b2020fda40c7a177b24095314c70e05d6ca71a5f), [1.1.1](https://github.com/Xpra-org/xpra/commit/13b36eac61c5c2396056925c7832a71783523b97), [1.1.2](https://github.com/Xpra-org/xpra/commit/30d246de13a892e33b4665ec4412f91bc6b6427a)
  * [`pynvml` 13.615.71](https://github.com/Xpra-org/xpra/commit/ecead0be44787449b6841b341af56428ab2b9035)
  * [`nasm` 3.02](https://github.com/Xpra-org/xpra/commit/b9b8de810c30d1233a5c1b8d93a9dfa2a6c99c1a)
  * [`libyuv` 0.65 snapshot from 2026-11-18 (revision 1984)](https://github.com/Xpra-org/xpra/commit/6a2cf6fa5db5c29f8bbe068d0ce0e55086df2e83)
  * [make PyCUDA's pytools, platformdirs and mako dependencies optional so EL10 upgrades can proceed](https://github.com/Xpra-org/xpra/commit/3d0e065cb8694d2ade747c88da2994cbf0692b29)
  * [fix PyCUDA builds with CUDA 13 on EL8](https://github.com/Xpra-org/xpra/commit/9ec947a3184efb0074a5fc30be8f25184e4ad90b)
  * [build PyOpenGL 3.1.10 and its acceleration module](https://github.com/Xpra-org/xpra/commit/37172bc65316d70536b2cfdb4db42b7c6cb0e595)
* Maintenance:
  * [add regression coverage for permission checks, FIPS, notifications, virtual display cleanup and proxy control sockets](https://github.com/Xpra-org/xpra/commit/d3fcb29c89fd6dc6e44037ce77bc1a27b75768f8)
  * [document the legacy X11 resize check](https://github.com/Xpra-org/xpra/commit/dc1e04780ae3f0bd97df5c6275d0ad79d6c8e5cd)

## [5.1.7] 2026-11-07
* 🔧 Platforms, build and packaging:
  * [honour `--root ROOT` when installing](https://github.com/Xpra-org/xpra/commit/17226720ee22ad7f8cade2f1284557459b3d4b02)
  * [better install prefix detection](https://github.com/Xpra-org/xpra/commit/9a08d5bbdd2c671fc99b0296a717340b4c2d2863)
  * [fix OpenBSD dependency and CUPS paths, and omit systemd files on BSD](https://github.com/Xpra-org/xpra/commit/73342171c4401b4666ddbc799fdf43f775663856)
  * [recognize OpenBSD in operating system names and platform icons](https://github.com/Xpra-org/xpra/commit/73342171c4401b4666ddbc799fdf43f775663856)
  * [RPM packages could lack the cairo typelib required by Gtk and Rsvg](https://github.com/Xpra-org/xpra/commit/885b5bf346a76fbb34c16c291ef191bc74008717)
  * [X11 window tests failed to import on Python 3.6](https://github.com/Xpra-org/xpra/commit/22c1d4f812d0b8760bfd20fc5f18e5b490222e03)
  * [verify deb packages before copying to the repo](https://github.com/Xpra-org/xpra/commit/3c2cdc90c4189798404d6938891b88578eaa16c7)
  * [stop building DEBs on any failure](https://github.com/Xpra-org/xpra/commit/0ccc067461763958f886df14bb18d0f24b8e8774)
  * [Fedora 45 package list](https://github.com/Xpra-org/xpra/commit/657e131701d1ad9a383821d1a1460835c78606ed)
  * [almalinux build failures](https://github.com/Xpra-org/xpra/commit/e371556e6710cb19b02f215af7f4754313d59f00) [and rockylinux](https://github.com/Xpra-org/xpra/commit/dc839d9bc7bdd46b7161b37f89d98263b2405a1f)
  * [missing default build list](https://github.com/Xpra-org/xpra/commit/403e684f0cb731c01e2799ac4c335110268c0605) - [unused arm64 list](https://github.com/Xpra-org/xpra/commit/ebdcf11bb30609e541c5b47a7dded68affce2d12)
  * [RHEL builds need our private openh264](https://github.com/Xpra-org/xpra/commit/c31381a14a88580626dbf1e61356af2e5f9dbd2d) [and CentOS](https://github.com/Xpra-org/xpra/commit/46941f44b363f2bf37a7bcddfc15ccf83102ccb4)
  * [Python 3.6 syntax compatibility](https://github.com/Xpra-org/xpra/commit/0d8384964f8a1ae2e505eba6fd4839daf142d707)
  * [no `pyopengl` to build here](https://github.com/Xpra-org/xpra/commit/bcd98f8557dff2609a448f7b357756dbaa870d0e)
  * [Ubuntu Stonking packaging](https://github.com/Xpra-org/xpra/commit/60cc38a77942eb7cfd7c141f25421228e4c14aaa)
  * [googlesource downloads are not reliable](https://github.com/Xpra-org/xpra/commit/8eca03acb642b27e47d372b73e2393355fc947a5)
  * [macOS: always enable logging to file when spawned from the GUI](https://github.com/Xpra-org/xpra/commit/f78b14b5e9bedd9a214600fb906e3d6efec57a00)
  * [macOS menu fixes](https://github.com/Xpra-org/xpra/commit/6b07c02f43f3ecf9ec3f7e6c5d3f5e66b5356542)
  * [restore Python 3.6+ compatibility](https://github.com/Xpra-org/xpra/commit/bd363c223a701f4a72916ed22d5aca6f612be2b8)
  * [`xserver-xorg-video-dummy` failed on Debian `arm64`](https://github.com/Xpra-org/xpra/commit/fd618d718c928ae000e205ff306025b66e81844a)
  * [ignore cython generated shared objects in source tree](https://github.com/Xpra-org/xpra/commit/7409e2fa76db17b236e15d6f566998e5fcffb302)
  * [recognize `OpenBSD` platform names](https://github.com/Xpra-org/xpra/commit/cca7583e7520ee228fcf93a2e5684f98ad0baeeb)
  * [`OpenBSD` build paths](https://github.com/Xpra-org/xpra/commit/763144b289bb7d0eef1d74194eea1a960cf7a3e7)
  * [`is_arm` should match all 64-bit `arm`](https://github.com/Xpra-org/xpra/commit/c18c34f4c52e4a2e9f2537d85b5de45eb159255d)
  * [enable speaker forwarding on `arm`](https://github.com/Xpra-org/xpra/commit/7e3686f3420d5a6f52be1609c7d65afd8768553c)
  * [oudated `raspbian` workaround](https://github.com/Xpra-org/xpra/commit/aac1590c63db9320323a5c9b7116ab6ea13961a2)
  * [don't start Xorg if its config file is missing](https://github.com/Xpra-org/xpra/commit/7954e7496e1d40da17b4e39a64bd6cfa2d79735d)
  * [failure to build due to missing `libfakeXinerama` dependency in some RPM builds](https://github.com/Xpra-org/xpra/commit/d81b7a87ef3cb1ece77b26cad074daf3d6d66ebb)
  * [RHEL 10 and clones must use weston+Xwayland as vfb command](https://github.com/Xpra-org/xpra/commit/a9942da4edff7a87ad98f4ff4aac231a2449fa12)
  * [macOS 27 window transparency issue](https://github.com/Xpra-org/xpra/commit/408a58c6cd98c32f9a6448af63c99d7481430120)
  * [macOS: use the bundled GIO module directory](https://github.com/Xpra-org/xpra/commit/b68eea3752b46b4e2527baad950d3d3cc60a0c0e)
* 📦 RPM:
  * [RPM dependency fixes](https://github.com/Xpra-org/xpra/commit/79cde9dd26fde94c88671dc9281dfea19f5b5dd3)
  * [prevent version conflicts](https://github.com/Xpra-org/xpra/commit/9c05a16fcf8f1efe9aa3126cda2836a24e5f9853)
  * [`pytools 2026.1.1`, `2022.1.12` for RHEL 8](https://github.com/Xpra-org/xpra/commit/fa823fc41f552e46ade2ac614f1d18bea3e9c676) + [build dependencies on RHEL8](https://github.com/Xpra-org/xpra/commit/f3da1b4bae3077c789f4442b8221b5dd334e65d3):
  * [`typing-extensions 4.1.1`](https://github.com/Xpra-org/xpra/commit/026edef98a0e103c8a540aed03def6874cbd007c)
  * [`platformdirs 2.4.0`](https://github.com/Xpra-org/xpra/commit/b6d97d855ca5d8c0606586eb8e7f2fecb85fc725)
  * [`siphash24 1.6`](https://github.com/Xpra-org/xpra/commit/e4f1e1ed3719d1436b7e66522d290e84ab8142e5) + [update build lists](https://github.com/Xpra-org/xpra/commit/a831c8951e64d3af8d88ce9b77f799360411dab9)
  * [`libfakeXinerama` build flags and license](https://github.com/Xpra-org/xpra/commit/cc73d82c98eaef9b22ef1964f9685d3fb2cdfaa0)
  * [`pylsqpack 0.3.23`](https://github.com/Xpra-org/xpra/commit/dca7ae98444e2b133af046d27ee36f18cbbeb3af), [`0.3.16` on RHEL8](https://github.com/Xpra-org/xpra/commit/b2cb8ecb829f47d8c8f7d944dcdb7716d12b0348)
  * [`pyu2f 0.1.5`](https://github.com/Xpra-org/xpra/commit/63ee7f73d663fa8c38e5a4fb22363156e897900c)
  * [`uinput 1.0.1`](https://github.com/Xpra-org/xpra/commit/b7d85fd97ab0c8da8fcd7e4be0e4e7d226aac469)
  * [`wheel 0.41.3`](https://github.com/Xpra-org/xpra/commit/72becd77debb437e85aef73694be3a698a5aecf0)
  * [`openh264` 2.7.0](https://github.com/Xpra-org/xpra/commit/c42940e7e2c2bc5ad76ee89bdd4ffd1fca838c31)
  * [`pycuda` missing package dependencies](https://github.com/Xpra-org/xpra/commit/caf012fe23faaeb5fade55575e2530b363aacb9f)
* ⚠️ Major:
  * [mistimed early packets could cause clients to disconnect](https://github.com/Xpra-org/xpra/commit/b92a35c3bcfab20d3c6dd390060861588c4a43a8)
  * [don't leave the client waiting when an authentication module raises](https://github.com/Xpra-org/xpra/commit/dc38abdd4d9a44caafaf610f3d6909a95462ac78)
  * [prevent an endless window info lookup when a parent window disappears](https://github.com/Xpra-org/xpra/commit/44da3d0fd0cdaa48b8f010ba552c663e88865a22)
  * [numeric list options could return a single integer instead of the converted list](https://github.com/Xpra-org/xpra/commit/9677fd266c8181e08657636f26413a8b84a16ce5)
  * [clients failed to connect to shadow servers because the server's hello packet could not be encoded](https://github.com/Xpra-org/xpra/commit/50ae567c93b9156fcfe70e8bdb9e2195d375e008)
  * [drag-and-drop can get wedged and stop working](https://github.com/Xpra-org/xpra/commit/0d25acfcd80e56e6561f5e5d96e41514ca10079d)
  * [Gtk clients fail to restack a window above or below another window](https://github.com/Xpra-org/xpra/commit/69f4ec9fcd05607c028868b91fe0310011cae4ee)
  * [don't reconfigure monitors unless required](https://github.com/Xpra-org/xpra/commit/4e35a64a5a7c14482f4d8e81772ec3d20d1bca84)
  * [resizing desktop sessions has no effect on Xvfb displays](https://github.com/Xpra-org/xpra/commit/1d3600ea0b86b651ea0b6904fa9b732586d78a9a)
  * [X11 error callbacks could use Python state without holding the GIL](https://github.com/Xpra-org/xpra/commit/4bbef138154edee5524173be2cc5df6fe9e971d9)
  * [X11 events could stop being routed after unmatched filter cleanup](https://github.com/Xpra-org/xpra/commit/23f81b0c5119e4c2c619e67a1cc20558ee972ae9) [or shared filter use](https://github.com/Xpra-org/xpra/commit/91bf9a9025c52ed862025eacfd09c10153484783)
  * [X11 32-bit sign extension of property values](https://github.com/Xpra-org/xpra/commit/166423f1b039eb6996dbcda891f081e7a0ff74ab)
  * [handle duplicated mode attribute in session files](https://github.com/Xpra-org/xpra/commit/d8ac8e684c21689b7c43e2c230d06dc7c535f543)
  * [allow upgrades on displays where no window manager is left](https://github.com/Xpra-org/xpra/commit/d564e1a846369563b10730d594cbbd7d3c232ee9)
  * [chunked file transfer early rejection errors out](https://github.com/Xpra-org/xpra/commit/075e60d24ca4e14b06321864afb32a51cf6b7514)
  * [wheel events may land in the wrong location](https://github.com/Xpra-org/xpra/commit/dc79a541d7c9c933679ecdd5592103bfd75301ee)
  * [misnamed X11 atoms](https://github.com/Xpra-org/xpra/commit/8415ce33966344590a169cf62ed2083cae93e79a)
  * [macOS client crash with audio enabled](https://github.com/Xpra-org/xpra/commit/06ff3beccd197d88e72e5e52eb852db74e52a1f8) [or speaker state changes](https://github.com/Xpra-org/xpra/commit/06ff3beccd197d88e72e5e52eb852db74e52a1f8)
  * [nvenc: choose a profile matching the chroma format](https://github.com/Xpra-org/xpra/commit/68767858b81bed6d3c6342048850ea57e50183ec)
  * [remove `AES-CFB`](https://github.com/Xpra-org/xpra/commit/9ffaa01629804cdbc27133f225fa6b14b2e7d950)
  * [crashes with sharing and disconnections](https://github.com/Xpra-org/xpra/commit/c71c69fd9ab5cd56976894d90341dd0183eae693)
  * [paint issues when pointer overlay and border are used together](https://github.com/Xpra-org/xpra/commit/bfe1f50a8c8ae14f051aeb4fd404910f8e6806fa)
  * [misplaced transient windows with desktop scaling](https://github.com/Xpra-org/xpra/commit/7ad5794b0d8da751c4a5bed106a0d272d8b27542)
  * [child reaper detects the wrong exit code](https://github.com/Xpra-org/xpra/commit/f9abe994c194af3f5ed42c7a8ad1ac0118256673)
  * [X11 configure requests mishandled when only one axis is modified](https://github.com/Xpra-org/xpra/commit/dc90de974b4e57306f1dc2446d9f954e4f47a3ce)
  * [weston+Xwayland vfb option left processes behind](https://github.com/Xpra-org/xpra/commit/5441089b2f697ee17195f691c89e33c393a183a5) [and was racy](https://github.com/Xpra-org/xpra/commit/8562b9f84e4d8bd46f429a2baaa0c173d1edcee8)
  * [proxy server compatibility with newer display forms](https://github.com/Xpra-org/xpra/commit/ddb50efae51c846771fbf800ef6ade4f482c615a)
* ⊞ MS Windows:
  * [SBOM generation failed when Python was installed outside `Python312`](https://github.com/Xpra-org/xpra/commit/b02833ffac97a4a3e88ddb32db553b0b2ec425b9)
  * [SBOM: skip empty licenses](https://github.com/Xpra-org/xpra/commit/72f213405ccee2d13df69cc4e7b3f862b0879206)
  * [builds and server socket tests failed to parse on Python 3.6 / 3.7](https://github.com/Xpra-org/xpra/commit/2bd57d2750ea8d6adb6ea5a2b1a0f976f432d2e2)
  * [builds don't need the service tool](https://github.com/Xpra-org/xpra/commit/13a553905a1436914beb486ec30fb1bc8ba642f5)
  * [try harder to find `nvcc`](https://github.com/Xpra-org/xpra/commit/ca3f90da2bc659b0a0a2a5fb53d1ba41d0d2c1f7)
  * [remove obsolete `soup` and `croco` dependencies](https://github.com/Xpra-org/xpra/commit/00c12bf42cd6cb48a6d2e6202e34bd6e859a3706), [`gnutls` and `crypto++`](https://github.com/Xpra-org/xpra/commit/26e1a4800761ef1169670f5efac7cbbe22058cdc)
  * [remove unused GStreamer video codecs](https://github.com/Xpra-org/xpra/commit/ef6e1887d00c5d83609e296e0f49347217a1e10a)
  * [console commands redirected their output to a log file](https://github.com/Xpra-org/xpra/commit/fd694b9509c9c685f37a407a3434e54b8f3a8bff)
  * [object leak querying desktop name](https://github.com/Xpra-org/xpra/commit/893a8ca8b5974bf7938dae26530a8f03a1d42b43)
  * [object leak querying cursors](https://github.com/Xpra-org/xpra/commit/af3000c0ac4bb3915cd0b40041aa4368b9f05b38)
  * [avoid using comtypes](https://github.com/Xpra-org/xpra/commit/f8f139dbd141f603e51f313ad2435f0ea24e5048)
  * [`mmap` uses unavailable API calls](https://github.com/Xpra-org/xpra/commit/88d977f6cc0a985f5f106e76926e6e717dced548)
  * [clipboard memory handle bugs](https://github.com/Xpra-org/xpra/commit/ccb0ed1fca55d1440711c8440ed211e22bed9176)
  * [don't forward the ssh agent](https://github.com/Xpra-org/xpra/commit/8e24997587ba6f06f2526345e2a97330a1d0ac6e)
* 🌈 Encodings:
  * [auto-refresh is delayed too long](https://github.com/Xpra-org/xpra/commit/8d2a6fc31594bc524a0f4546f6c84a5f60ac8229)
  * [load the `libcuda` runtime soname](https://github.com/Xpra-org/xpra/commit/aa4e9fba91cca8a3c4229016faf2de6b7986faed)
  * [`cuda` context free race crash](https://github.com/Xpra-org/xpra/commit/ebcead00d3c7ae830b907f54c98fe120ed257bc3)
  * [`cuda` context stays locked on errors](https://github.com/Xpra-org/xpra/commit/8ab766a42857fc8ea72a3edc150364a0c4b5ddb9)
  * [validate `jpeg` and `vpx` dimensions and strides decoded from untrusted systems](https://github.com/Xpra-org/xpra/commit/c9555d622c5eba46802ac39b02c8ac75135ac64f)
  * [unreliable GStreamer video decoders were enabled by default](https://github.com/Xpra-org/xpra/commit/57f2b5b43ccd360316535c910b1e479b15d4749b)
  * [nvenc: set hevc level](https://github.com/Xpra-org/xpra/commit/2f14b20e7c950f071c63ae6def7cb025ef20a823)
  * [nvenc: only advertise YUV444 output when the device supports it for h264 / h265](https://github.com/Xpra-org/xpra/commit/1ec2e7ede52b75d737f956547e40dd69036c225b)
  * [ARGB conversions reported the wrong bytes-per-pixel value](https://github.com/Xpra-org/xpra/commit/ebc12cc5f198dd85df6c36655037b12154494803)
  * [damage cancellation could free images while they were still being encoded](https://github.com/Xpra-org/xpra/commit/b8293340957ff401f06833f42779f2c19941fa46)
  * [concurrent damage could start multiple encode threads](https://github.com/Xpra-org/xpra/commit/ea08e44ac490654dc2b0fd06c9417ca88f553f63)
  * [lossy updates could miss their auto-refresh](https://github.com/Xpra-org/xpra/commit/4f57718ee5dad0bf63c45eda79d59895f34021a8)
  * [Cython CSC validation](https://github.com/Xpra-org/xpra/commit/a729bf03259bf37cd78d29d89b99cd92d2f1cf37), [conversion rounding](https://github.com/Xpra-org/xpra/commit/237b28358bdd8c42debee1d5e12be31b37d33344), [30-bit issues](https://github.com/Xpra-org/xpra/commit/d8cbf7fa27f417f40e8acc8b1d4e03f02e82f0ed)
  * [invalid scroll rectangles emitted when the damage region moves](https://github.com/Xpra-org/xpra/commit/b3c9df9e052ff5bdb210341b047d7)
  * [BGRX must use opaque alpha](https://github.com/Xpra-org/xpra/commit/e9fed0db4ab04c1a3bd3c5ded9c9e2a83d56ec16)
  * [swapped colour channels](https://github.com/Xpra-org/xpra/commit/5147834e3102ca55eb0ce22c7442e2c001344fe4), [miscalculated rowstride](https://github.com/Xpra-org/xpra/commit/000c5781cbe4089e5cabf9d380e1a92cec3e44fb)
  * [prefer BGRX / BGRA by default](https://github.com/Xpra-org/xpra/commit/ef94cda09a1fb27ba8f5340b22331a1958f98e9c)
  * [cairo: discard alpha from 32-bit data when needed](https://github.com/Xpra-org/xpra/commit/dcd74737010a7adbc8d3b38d04956a52f6b8217c)
  * [remove unused avif decoder in pillow](https://github.com/Xpra-org/xpra/commit/75b1e6f0d9313bb08ef53b862d9a2699b68ae4e3)
  * [encoders that subsample are lossy](https://github.com/Xpra-org/xpra/commit/9478abff43573c8c3077ffbe4345664245dd9074)
  * [grayscale video fails](https://github.com/Xpra-org/xpra/commit/425a992b0ad6cbfc6f686ec16f6564dc9affdb55)
* 📬 Notifications:
  * [swapped RGB channels](https://github.com/Xpra-org/xpra/commit/71d8879d2fe896181619e83f296a5a2964cf80bc)
  * [only forward icon theme names as `app_icon`](https://github.com/Xpra-org/xpra/commit/7cff0c0cdc4aa8b77e77ea9cb498e2dc42a2c2f0)
  * [remove images and links from the body](https://github.com/Xpra-org/xpra/commit/022d073dfa389de2b9f68e2fdc23afa5f1363292)
  * [escape the notification summary in Gtk fallback notifier](https://github.com/Xpra-org/xpra/commit/507d8fe7ea38eedf70a6985447acfd6d6e7feb95)
  * [strip unsafe markup](https://github.com/Xpra-org/xpra/commit/353752013babe7a7aab37655e9b564e2748050e8)
  * [dbus retry loop](https://github.com/Xpra-org/xpra/commit/06447a5f67d9ba3a0dedad1f435b1f86cc90d4ed)
  * [forget notifications closed by the client](https://github.com/Xpra-org/xpra/commit/307c20b7d8b8321b5aa33f1c146a95538f43a2ae)
  * [detect loops via the service name](https://github.com/Xpra-org/xpra/commit/7cf0a60c3eb639f14db1dbaf5567c275815ce4ed)
  * [try the next notifier backend when one fails](https://github.com/Xpra-org/xpra/commit/cc1dde1226dcab2fc64c4021370a09977e5be36f)
  * [skip notification warnings during cleanup](https://github.com/Xpra-org/xpra/commit/d329fc942cd9475f67bdce1c13280dac98d1d9a5)
* 🖧 Network:
  * [socket leaks when the proxy connection fails](https://github.com/Xpra-org/xpra/commit/4bc22532d3860039ba7be6f7f67e129e9bbc1cc9)
  * [don't mask exceptions raised without arguments](https://github.com/Xpra-org/xpra/commit/b3b0d2f57c56e2d3d4ae64b2f9e240fe1e817f4d)
  * [don't block forever on a websocket upgrade that never completes](https://github.com/Xpra-org/xpra/commit/2b3704a59917051b7236802593e560e06959ec59)
  * [don't leak the client socket when the tcp connection setup fails](https://github.com/Xpra-org/xpra/commit/93466b3cf85f79e4277b7ade8b538208463dfb6d)
  * [don't busy-loop when the server closes the connection during the websocket upgrade](https://github.com/Xpra-org/xpra/commit/96c3b5cd4795e890a58dd0dc7e2d098684060c40)
  * [limit the time clients have to send their http request headers](https://github.com/Xpra-org/xpra/commit/d42a2a2657284f2cf92f1fae4c418ff8df1469e1)
  * [stop reading the websocket upgrade response at the end of its headers](https://github.com/Xpra-org/xpra/commit/7aeb9ccbcddfc22ba4d7544239136c7c02ccadd7)
  * [check the http status of the websocket upgrade response](https://github.com/Xpra-org/xpra/commit/4b8f19a746a866a619526d3213fcbdbc7bf8850f)
  * [don't send an http error after the websocket upgrade response](https://github.com/Xpra-org/xpra/commit/f9ad43c16a4ec8370a255afe334a55c90dde3325)
  * [accept websocket subprotocol lists with spaces](https://github.com/Xpra-org/xpra/commit/d2e0a9bd44c31484bb2560581cfdf241bf6db2f0)
  * [fix default HTTP headers directory for WebSocket errors](https://github.com/Xpra-org/xpra/commit/083582bf25b049ba76201f4d45fde1c0d40710bf)
  * [don't drop clients that are slow to send their first packet](https://github.com/Xpra-org/xpra/commit/b29e54dde8c411f82a5a57ad2d0b625331563360)
  * [socket fast read timeout handling on older Python](https://github.com/Xpra-org/xpra/commit/b1983adde9f3960beebe7d0e177b5abae062f487)
  * [paramiko: try ssh keys in the same order as openssh](https://github.com/Xpra-org/xpra/commit/e8676a54869a79cadf539162886f80ad20f5a220)
  * [expose the real hostname via mDNS](https://github.com/Xpra-org/xpra/commit/28c9e919cb51d62d72876c69e21adc7670dd1daf)
  * [socket lookup race during server startup](https://github.com/Xpra-org/xpra/commit/0a80334a55955f8a316f9bd2e62e99443b6acbd5)
  * [socket activation error handler bug](https://github.com/Xpra-org/xpra/commit/3a531f60742ee232b0b265a9246b0a6af99fa318)
* SSL:
  * [ssl upgrade must override defaults](https://github.com/Xpra-org/xpra/commit/d9d0bd47ab5ba6d9249a786dcf765733a639e9a8)
  * [clients could remain stuck after an SSL upgrade failed](https://github.com/Xpra-org/xpra/commit/357e80d99a241e2447f2aa209ec3687f035ccc68) [or the server closed the connection during the upgrade](https://github.com/Xpra-org/xpra/commit/fef346766767091186836ead62cfc546a52e74e6)
  * [ssl retry needs a brand new socket](https://github.com/Xpra-org/xpra/commit/74164597ae2ef45298cd73b1efb41f5792767c1a)
  * [download ssl certificate using the same connection path](https://github.com/Xpra-org/xpra/commit/d955f011a097b68c8e1433b7a21954a2bd451caf), [same configuration options](https://github.com/Xpra-org/xpra/commit/c11b8fbeeb75e144120f68693176e499563b387e)
  * [warn when the certificate no longer matches the one accepted previously](https://github.com/Xpra-org/xpra/commit/c04b2519b91e0c2f103e1cdd1662223942bc9d35)
  * [changed self-signed certificates were not reported with OpenSSL 3.0](https://github.com/Xpra-org/xpra/commit/5a4a3217652fc8c5f179a166a5d032bb2cd07d46)
  * [fix SSL upgrade verification overrides](https://github.com/Xpra-org/xpra/commit/e9f05871ab034b1bf58500172b7fce9561e9ac27)
  * [don't wait forever for the client's TLS handshake to complete](https://github.com/Xpra-org/xpra/commit/67f79437bd543ff7406ee187aed40e16622770d5)
  * [don't let SSL connections wait past their deadline](https://github.com/Xpra-org/xpra/commit/86ba0f9acc72dd270a3579725e479231803666a6)
  * [apply a timeout to every TLS handshake](https://github.com/Xpra-org/xpra/commit/aa4fd151d3ae4d089e701fa46c6db3b481ef5427)
  * [fail the SSL handshake when the peer closes the connection](https://github.com/Xpra-org/xpra/commit/a9d1ee4cba0e491ffef954239997a089da1579a7)
  * [close the ssl connection when the server side handshake fails](https://github.com/Xpra-org/xpra/commit/45b65b61dfd27bea1f67a9bb1ff74d050887ae35)
  * [don't leave failed SSL connections dangling](https://github.com/Xpra-org/xpra/commit/82fd7732ac578683851947adb840fd1dc38de51d)
  * [don't pass encrypted peek data to the protocol after an SSL upgrade](https://github.com/Xpra-org/xpra/commit/98b524ee254669ae4920650764728906dd44a5ff)
  * [silence macOS legacy SSL warnings](https://github.com/Xpra-org/xpra/commit/a1cfa47710b50ef57db447f7b9d08ce76c49ad89)
* ⌨ Keyboard:
  * [keyboard layout group could be wrong after a keymap or keyboard state reset](https://github.com/Xpra-org/xpra/commit/a85da624603ce72a6d9adec935cd845fc29f5268)
  * [unicode keysyms parsing](https://github.com/Xpra-org/xpra/commit/8411e1191e64857426b8345c9f1bd6a9948b99e0)
  * [comma-separated keyboard layouts were parsed as individual characters](https://github.com/Xpra-org/xpra/commit/27163f510760c67945fafd80a800d6ef473af9e9)
  * [cython compilation warning](https://github.com/Xpra-org/xpra/commits/v5.1.x/)
* 📋 Clipboard:
  * [fail the requests waiting on an incremental transfer which times out](https://github.com/Xpra-org/xpra/commit/f2b1cf44557e2a1501a3877af3c93c4deeafa766)
  * [give incremental transfers longer than `CONVERT_TIMEOUT` to complete](https://github.com/Xpra-org/xpra/commit/02b6c10a73fc48603cec146e99a8843b12182b50)
  * [test must wait for synchronization to occur](https://github.com/Xpra-org/xpra/commit/1606dd16f427008aaddfe8730c353184ebb5953d)
  * [test all selections](https://github.com/Xpra-org/xpra/commit/fbc302218e9ac7f64ac88c6a37408a3b54f504cc)
  * [detailed test errors](https://github.com/Xpra-org/xpra/commit/7fe7bb8368bcc0a35a150e50a3fee059bb6e38e6)
  * [honour debugging flag in tests](https://github.com/Xpra-org/xpra/commit/d468dc5bf694b15f54db7c5dc78fa4f335bea9de)
  * [simultaneous large and small clipboard transfers no longer mix their contents or time out](https://github.com/Xpra-org/xpra/commit/91634100f1bbc07ba875464081148b692c24998f)
  * [clipboard requests could be left unanswered when a client reset](https://github.com/Xpra-org/xpra/commit/bff0639c236a7d5a70ab49ced33963bac3a7d7b4)
  * [raw atoms cause connection to drop](https://github.com/Xpra-org/xpra/commit/87b6b68166283fd583b2edea29a9900dfe27e23f)
  * [blinking for every pending transfer is excessive](https://github.com/Xpra-org/xpra/commit/fc3fa9099ba82168bee3afa5275a746ee1285fe8)
  * [don't ask the server for progress updates](https://github.com/Xpra-org/xpra/commit/8a6a81a91f44cd73c8b926c1be5d58c1277465d6)
  * [send empty replies to pending requests on cleanup](https://github.com/Xpra-org/xpra/commit/eaa39510dc2dcf0e3f0f2d470d63a2d24f6f6168)
  * [remove unused root events](https://github.com/Xpra-org/xpra/commit/ac4888e390068a4496ebbde0dbdba6ce3beb8f4c)
* Mmap:
  * [confine client-named files to the server mmap directory and reject symlinks](https://github.com/Xpra-org/xpra/commit/1b7083ae4790882cbcab7ce0f0799e42b877c5f3)
  * [use the actual mmap area size](https://github.com/Xpra-org/xpra/commit/24dc52eaf80dd446c86af8600929a8aaefd8bf2f)
  * [validate control header pointers and disconnect clients that corrupt them](https://github.com/Xpra-org/xpra/commit/0326bc21f986f60cc684186a5d39953557975b04)
  * [validate chunks supplied by the peer](https://github.com/Xpra-org/xpra/commit/deca6f067a5793668b680e11ebbb7edd1d943958)
  * [validate chunks before freeing data for a window that is gone](https://github.com/Xpra-org/xpra/commit/04b6c0ae21ecb729f693d938f48c504bca04a5e4)
  * [reject missing server mmap tokens](https://github.com/Xpra-org/xpra/commit/3bef31354ce9485d7733b9661db4ff9530ebb891)
  * [limit is actually 4GB](https://github.com/Xpra-org/xpra/commit/0377ba073f3ead0b6d69505e74c9faee2504f8ba)
  * [validate the token location and size](https://github.com/Xpra-org/xpra/commit/ddec4ce4fcef68ba4a3f395a916007838b53ff4e)
* OpenGL:
  * [verify the rgb buffer size](https://github.com/Xpra-org/xpra/commit/40e182d4381c8044bacf5178bd88aea8672a9d39)
  * [Gtk X11 clients errors](https://github.com/Xpra-org/xpra/commit/4c7dab57dc77fea015e58f4ecfe27714d5720403)
  * [don't request contexts with depth or stencil buffers](https://github.com/Xpra-org/xpra/commit/67511f70785c6bc2e5741d0a68b5e8c349db10d0)
  * [OpenGL pixel upload format](https://github.com/Xpra-org/xpra/commit/079c72dd3673457e346c78feff79c5ff8b2c22b3)
  * [discard alpha padding in RGBX uploads](https://github.com/Xpra-org/xpra/commit/8b18363e5b798464b53690aa6c0ff92f6f936494)
  * [include unit test](https://github.com/Xpra-org/xpra/commit/ded0b142584bd3af0ab2f2c737afc52d64cce106)
* Minor:
  * [fully transparent opacity is not unset](https://github.com/Xpra-org/xpra/commit/251011644b28d4e92fe4a9b4343d5fd85a8306ac)
  * [busy loop while waiting for the X11 server to start](https://github.com/Xpra-org/xpra/commit/0801a107c3225f9d750619772168cc361f57344e)
  * [PulseAudio failed to start in read-only containers](https://github.com/Xpra-org/xpra/commit/cfb538c87eb230eed6646f5db22341e9f5f0a75f)
  * [read-only Gtk clients failed to resize windows](https://github.com/Xpra-org/xpra/commit/c7d55647e234785c5c034e0e96a488cbc5973e91)
  * [Gtk window move and resize requests failed with an undefined warning handler](https://github.com/Xpra-org/xpra/commit/20543b7411d6c6a4af0c885d47f1c608f14edf21)
  * [unknown X11 event names caused errors with Cython 3.3](https://github.com/Xpra-org/xpra/commit/524aa7b59fabbab4f1a8b45988226cfc67d888be)
  * [out of bounds access when comparing monitor configurations](https://github.com/Xpra-org/xpra/commit/dd9dac409447f404c181a7f8ba1876c12ec0bc93)
  * [apply the new DPI before resizing the display](https://github.com/Xpra-org/xpra/commit/ac2f46c037a456b8713da3abdb8ec7035d788212)
  * [don't leave `_NET_ACTIVE_WINDOW` pointing at a window that is gone](https://github.com/Xpra-org/xpra/commit/4cff546dfe0f4933c5637d212decab9a9285194c)
  * [uinput device matching](https://github.com/Xpra-org/xpra/commit/75d1b1ee611721e4a455e24f9a079851ed857abf)
  * [don't hold on to an encoder that has been replaced or closed](https://github.com/Xpra-org/xpra/commit/25d2998d8018ddb07eb93af364e58c7d240ffe69)
  * [prevent UI thread watcher race conditions](https://github.com/Xpra-org/xpra/commit/95565d1d497cfef2b7cd579b87be19a5a2ccf118)
  * [window-icon timers could raise warnings after firing](https://github.com/Xpra-org/xpra/commit/54adc2e24c61efa8d4ede201b9539365b63b1cfc)
  * [VPX bitrate and RandR refresh rates were truncated by Cython integer division](https://github.com/Xpra-org/xpra/commit/f0ba66cc7adbfbab155b6699a1705fc453903346)
  * [zero is a valid uid / gid](https://github.com/Xpra-org/xpra/commit/54d79f73e3c37f9041fce633b552587e5d464529)
  * [allow lookup of session names starting with a digit](https://github.com/Xpra-org/xpra/commit/fa7811f242718bb55f3412e2e9a723767a770f47)
  * [X11 diagnostics queried invalid window ID zero](https://github.com/Xpra-org/xpra/commit/b8ef0a0fe2c1ebdd63268a41700f6ff2195494be)
  * [stale partial refresh regions could be replayed after a full repaint](https://github.com/Xpra-org/xpra/commit/8e142a5b00707a0447936090e7bfb3038d5c908b)
  * [popup windows could prevent regular modal windows from regaining their modal state](https://github.com/Xpra-org/xpra/commit/aefa64cb2042170dc1ffe5044998f8d746fd39f9)
  * [scaled cursors could be distorted or disappear when clamped to a maximum size](https://github.com/Xpra-org/xpra/commit/bba3e4d38c4c767f703e0b5d706bda6a211bccb3)
  * [GStreamer initialization failed with newer PyGObject versions](https://github.com/Xpra-org/xpra/commit/57389b2061698936b703d4929ffbc814280ce4c2)
  * [runtime directory creation could race concurrent server starts](https://github.com/Xpra-org/xpra/commit/3f0e754d54579ab4fae7292d872e2e102dc359a7)
  * [video maximum-size overrides ignored the requested height](https://github.com/Xpra-org/xpra/commit/5898b8646f545a0de1bf8bd1d4c672edb495b377)
  * [dangling SSH agent symlinks were left behind on session cleanup](https://github.com/Xpra-org/xpra/commit/fb455661350e09bafc04f196abcc68bdf2299648)
  * [`xpra clean-sockets` could skip every socket](https://github.com/Xpra-org/xpra/commit/cd4aef51336f98e5dc2288dabccf0c67f2e6afd6)
  * [clean dead ssh agent symlinks](https://github.com/Xpra-org/xpra/commit/00074c3f140b86995c49dc48b04bac0a1ff085c6)
  * [always point the ssh agent symlink at a client](https://github.com/Xpra-org/xpra/commit/c587579aae44e34d4efbeaacf68a8462a6d02e9f)
  * [clamp the shadow server refresh rate](https://github.com/Xpra-org/xpra/commit/c71a1022c4854ec051c1ff48d0e447c5bdbfc6bd)
  * [validate port numbers ourselves](https://github.com/Xpra-org/xpra/commit/c23aa1018334e940feaeb3b12ffa8a9064d59fe0)
  * [IPv6 socket warnings](https://github.com/Xpra-org/xpra/commit/9ce8904e7a7a88263e62d76f68be4ecdcce0db86)
  * [potential UI watcher errors](https://github.com/Xpra-org/xpra/commit/668cc5c8678e77047e03953530b5e8e15c6b9ca5)
  * [UI watcher resume never fires](https://github.com/Xpra-org/xpra/commit/62c7af0a050f02a511ec8e6852518d87968b6516)
  * [drop audio `removesilence` since it never worked properly](https://github.com/Xpra-org/xpra/commit/1d42adab7d4c19808044a7d17c3bc2bf866ff1a1)
  * [cursor logging errors](https://github.com/Xpra-org/xpra/commit/129c36fd113671f1d6c0bf0437a81a0e12e8f9a8)
  * [missing type conversion](https://github.com/Xpra-org/xpra/commit/97367b88e92ee3228cbd5507e6195b146f103b25)
  * [windows can disappear as we inspect them](https://github.com/Xpra-org/xpra/commit/06883b1e04e3363bb0f345505f952f3b27082dee)
  * [error picking an audio monitor device](https://github.com/Xpra-org/xpra/commit/dcbfd83cbd7e5ceed0925b40f1b8b0c96c38e074)
  * [error picking a default printer](https://github.com/Xpra-org/xpra/commit/7cf357d703432b18f710a8d686e1135052414185)
  * [convert all buffer types to bytes](https://github.com/Xpra-org/xpra/commit/c62c94a527ae5136ad2c609959d84c46a8989003)
  * [client properties wrongly reset](https://github.com/Xpra-org/xpra/commit/7c03150cc93caabf33f43c8bd7b6214735220beb)
  * [proxy server warnings](https://github.com/Xpra-org/xpra/commit/22d2c7b299a6b695f82ef3f68342bdcb59da1b2e)
  * [win32 build test](https://github.com/Xpra-org/xpra/commit/17f68d7d6d45b44d13d9165bf7c811a5afc6da98)
* 💄 Cosmetic:
  * [incorrect library versions reported](https://github.com/Xpra-org/xpra/commit/bea62f73e74f525b20c030ff63a5376dfa553fdb)
  * [skip video warnings for clients without video support](https://github.com/Xpra-org/xpra/commit/645791eb6e80862ff96ee4bc7d1c6d38d55e4c79)
  * [HTTP request timeouts were logged as errors before Python 3.10](https://github.com/Xpra-org/xpra/commit/2de4e753fe141e2d4cff8b540f30ac80d32f4393)
  * [proxy destination regression test](https://github.com/Xpra-org/xpra/commit/1799a358e7291123be57f2d96a8eca160e9bf1b3)
  * [indentation](https://github.com/Xpra-org/xpra/commit/508c80c7852e5f7f96d843ad7378df263f7074a1)
  * [share the refresh-rate conversion](https://github.com/Xpra-org/xpra/commit/e2bc692bc5c99c3064a2913b119172d0760936f9)
  * [document limitations of cert data authenticity with older Python versions](https://github.com/Xpra-org/xpra/commit/20b4f8f88adc6fe0f9a92fd1f89b719984d86732)
  * [Gtk clipboard replies and timeouts could raise errors](https://github.com/Xpra-org/xpra/commit/3eb7a16577db66803e0bcbd97e9176cdc2588b08)
  * [Gtk clients can send duplicate scroll events](https://github.com/Xpra-org/xpra/commit/033f48d776a5fd094e401e82d97fa84522c7a0e5)
  * [cleanup pam config](https://github.com/Xpra-org/xpra/commit/a0a0b3021b38f46068767c492106281bd0f9079b)
  * [keyboard option parsing type mismatch](https://github.com/Xpra-org/xpra/commit/e1e7155d2f5b228a6d9195999c03655f0e6c1857)
  * [consistent attribute initialization](https://github.com/Xpra-org/xpra/commit/765f3d0414e80c674a7c5060f4991f6a9d060aa8)
  * [remove unavailable test commands](https://github.com/Xpra-org/xpra/commit/d4e6364916d51ac5346f09c4f0716f00270e230e)
  * [fix ignored test](https://github.com/Xpra-org/xpra/commit/0d26fafe2a6818691925ed8ced4908c388143eea)
  * [X11 tests failed due to invalid xauth cookie](https://github.com/Xpra-org/xpra/commit/f089558d9d56b1cf1430b60ef97d42db7bafd917)
  * [tests now stop the `dbus-daemon`s left behind](https://github.com/Xpra-org/xpra/commit/66c3f3ed8d69b50449e2eba01ed016ee3459b643)
  * [newer servers expose multiple desktop entries with the same name](https://github.com/Xpra-org/xpra/commit/777e537691edf8d57a1ed491267b05a60fa4ac7f)
  * [accept SVG files starting with a doctype](https://github.com/Xpra-org/xpra/commit/8ee8b9010d9366aa8ff1a7597c07188c1487a6e2)
  * [missing session icon for default desktop sessions](https://github.com/Xpra-org/xpra/commit/03dec7326dcfcd2939de1ede4db2b47cded398fe)

## [5.1.6] 2026-06-30
* Platforms, build and packaging:
    * [honour pkgconfig file for Gtk build paths](https://github.com/Xpra-org/xpra/commit/cbf056e6374abc873bcdf167710315a9d1393740) + [fixup](https://github.com/Xpra-org/xpra/commit/a36e8331966962aad26cc1cf375734ca97f2ca63)
    * [MSWindows clients unstable resizing of headerbar windows](https://github.com/Xpra-org/xpra/commit/dad05c198995329cc2fd4b9eb61777d7039ebc5f)
    * [MS Windows builds should install the qrencode library](https://github.com/Xpra-org/xpra/commit/94a5f6250d10b12eeceebc9c15d4e90f0051cb91)
    * [don't rely on CPython import side-effects](https://github.com/Xpra-org/xpra/commit/532adc82c25487fd03d8da01efa525f9bb5aef75)
    * [remove Ubuntu Plucky](https://github.com/Xpra-org/xpra/commit/21462a908d76eadf394a554cd2e939dde842f302), [add Ubuntu Resolute](https://github.com/Xpra-org/xpra/commit/0cc74e2655ddba47911042f90aebfb7b6228a27d)
    * [update active Fedora releases](https://github.com/Xpra-org/xpra/commit/365ab954fb2bcf47fc46271c90ab0d83fb99a2c2)
    * [macOS packaging update for newer GStreamer versions](https://github.com/Xpra-org/xpra/commit/076901c07429b776f02386e49a77fd56d00c8280), [newer python-zeroconf](https://github.com/Xpra-org/xpra/commit/f1ff8ed3d93da20a5332504152ea30c4a9734d43)
    * [macOS source files missing from source distribution](https://github.com/Xpra-org/xpra/commit/a8c61fd6ce819a1591cf649d61d0b2a7d6da9436)
    * [`GLibUnix` warnings on macOS](https://github.com/Xpra-org/xpra/commit/09d840977ee7edcd386cfd6135fd0183972aa9ee)
    * [RHEL 10 packaging for libyuv](https://github.com/Xpra-org/xpra/commit/6264a802bb66809bec26faed526b5587d82af421)
    * [openh264 RPM packaging conflicts](https://github.com/Xpra-org/xpra/commit/fa8d72ca65dbd4de700f2068e443c93dde2fa739)
    * [`pynvml 13.610.43`](https://github.com/Xpra-org/xpra/commit/288d3a389c4c2684b380dab95722ccfd67da5d4c)
* Security:
    * [RCE: URL parsing subversion](https://github.com/Xpra-org/xpra/commit/102a14dc6940b3657e237889240f788a1f1fb8d5)
    * [don't download to `$HOME` as fallback](https://github.com/Xpra-org/xpra/commit/356bf071278bdad0a379821058a4f4e6776d6d52)
    * [no longer enable control channel on clients by default](https://github.com/Xpra-org/xpra/commit/0719e0ddad5a339a611bf0a8f11231fe6fd5febb)
    * [tighten file transfer authorization](https://github.com/Xpra-org/xpra/commit/58d6ba62e48d44296efe60ec15d143d0a429454c)
    * [reject malformed file transfer input](https://github.com/Xpra-org/xpra/commit/4c539f5c219acfab8cda8c4cd947d75505d93fc4)
    * [never download to a dot file](https://github.com/Xpra-org/xpra/commit/5be01fa75fab1d247818b2309e36d0771ecb4b2f)
    * [verify download path stays within the download directory](https://github.com/Xpra-org/xpra/commit/55e44747d31d22c276bffe4c3f7a5a5365c81be8)
    * [restrict which types of URLs can be opened](https://github.com/Xpra-org/xpra/commit/11193a8f55e0f40549e1434546654aab44bb23e1)
    * [bind requested-file auto-accept to a client-generated send-id](https://github.com/Xpra-org/xpra/commit/38350c33ac2cf7125f8618035d74ce5c5a7fddab)
    * [ensure file-transfer error handlers clean up properly](https://github.com/Xpra-org/xpra/commit/bd00f629b8fc5701bfbf38e4f0750688af733c60)
* Major:
    * [`pinentry` error handling](https://github.com/Xpra-org/xpra/commit/88b8b6d0d0a5c3b1a01cbb802d45bbdd3c3c8dfa) [fails to parse output](https://github.com/Xpra-org/xpra/commit/41435fa8dd5479f443b20c948a37266b859dd40e), [fail faster](https://github.com/Xpra-org/xpra/commit/88b8b6d0d0a5c3b1a01cbb802d45bbdd3c3c8dfa)
    * [use a clean environment for launching clients from the session GUI](https://github.com/Xpra-org/xpra/commit/1094ffb6c0ef0252ccba08136adbd856b68ebe8d)
    * [do skip query string overrides, as we claim to do](https://github.com/Xpra-org/xpra/commit/e670505f3bb12d38a0af81d397661f811049ae2b)
    * [RandR parsing error on cloned outputs](https://github.com/Xpra-org/xpra/commit/3f36d58e1547e5f60b1763aa54ab9cb85a2e33e2)
    * [cairo backend fails to paint in 30 bit per pixel mode](https://github.com/Xpra-org/xpra/commit/0dcbbb9bff86106f60ac1e6ecc26889a20d69c2b)
* Minor:
    * [openh264 codecs could crash](https://github.com/Xpra-org/xpra/commit/c6505300ee7d80d80d7c0210f838a1eeaf19c653)
    * [window size-constraints not honoured with OpenGL backend](https://github.com/Xpra-org/xpra/commit/1df4107b4598d6b21874b625fb01033a22259a52)
    * [broken screenshot subcommand with shadow servers](https://github.com/Xpra-org/xpra/commit/869e5f405c675553cda18bcc61d53b59a5214a56)
    * [fail fast](https://github.com/Xpra-org/xpra/commit/50258605e810f095fc3508aa636a9018d7aba36d)
    * [Gtk fails to guess the backend to use for the splash screen](https://github.com/Xpra-org/xpra/commit/81512a3daccd24f65a0f2e0633e8f804cefbacd8)
    * [headerbar windows missing a title](https://github.com/Xpra-org/xpra/commit/10d535fc2e35a8b07bbaaf65db74c50dfeef7915)
    * [failure to stop a proxy instance should not propagate](https://github.com/Xpra-org/xpra/commit/7384eed50f40838ee5b4adfd2f78cf65c8df1ad8)
    * [proxy deadlocks](https://github.com/Xpra-org/xpra/commit/d338b02cc882ad9b58a703629ac43622ac8dff06)
    * ["raise windows" tray menu entry nonfunctional](https://github.com/Xpra-org/xpra/commit/22e7248bd5da580422b74276e33cb0a8d5a614c6)
    * [ensure cleanup methods are always called from the correct context](https://github.com/Xpra-org/xpra/commit/a7cd163fb95bbbc441160fdaa437387a81e17d0b)
    * [socket directory double-quoted in runner script](https://github.com/Xpra-org/xpra/commit/1c9bb8b96df5c59e8cceda68bfa231a630d2082b)
    * [no need to try to use invalid displayfd values](https://github.com/Xpra-org/xpra/commit/020646ea5bfc8acc1b25f462fec1b0df3f8610d4)
    * [ssh proxied connections used the wrong config](https://github.com/Xpra-org/xpra/commit/f76f0f3772906e04a945c7dc07ce03a03ece7f8e)
    * [keyboard errors with X11 servers missing the Xkb extension](https://github.com/Xpra-org/xpra/commit/325765968bc8b5de272d940dcb904663e143cc7f)
    * [workarea calculations could fail](https://github.com/Xpra-org/xpra/commit/34d2fb8f7fb2d68ba7493e387c48da76ca948677)
    * [`monitor` mode is desktop-like for clients](https://github.com/Xpra-org/xpra/commit/e65b3b540588e3b4db397736771142cfd715b678)
* Network:
    * [closed connections can shortcut out](https://github.com/Xpra-org/xpra/commit/4b07127c5ce2707f679f45f44ea161a906f13fa2)
    * [incomplete thread cleanup](https://github.com/Xpra-org/xpra/commit/2e0f563ff8242d5a9d0d195f491b4c3118b9f1bc)
    * [infinite socket path recursion](https://github.com/Xpra-org/xpra/commit/7686e1fd213816ec6460dcd93810ebeec075259f)
    * [reject more unexpected / tricky SSH agent socket paths](https://github.com/Xpra-org/xpra/commit/b4e2e22bcaa24c81d61ab3a523cb12db9ad833a5)
    * [allow more time for SSH connections to reach the connected state](https://github.com/Xpra-org/xpra/commit/546b62bb1d864960b62772f93626ce0cfed37ff3)
    * [honour the timeout provided](https://github.com/Xpra-org/xpra/commit/805be6a59c533ba589a9cdf212e0d257a4df9faf)
    * [named-pipe fixes and thorough tests](https://github.com/Xpra-org/xpra/commit/2f707d66595c2be3f828a92abfcd0eb2934caa4d) + [fixup](https://github.com/Xpra-org/xpra/commit/c9975f7c4c587b3cde467d8142719cbb127dce67) + [fixup](https://github.com/Xpra-org/xpra/commit/413f19080fd397cc7f94640cd074261e78b8552e)
* SSL:
    * [SSL session ticket caused connection errors](https://github.com/Xpra-org/xpra/commit/d55b97edb9e577d38653ec6f8d2016ea9bf8604f) + [fixup](https://github.com/Xpra-org/xpra/commit/c487aa1c1c199b2cf0aa592f08a1700938f68fbf)
    * [make test more resilient](https://github.com/Xpra-org/xpra/commit/529ba0da4bcec5b4cc74492219511922867b9657)
    * [early handshake](https://github.com/Xpra-org/xpra/commit/4efa9097444df59a9e5c8422abbedc773a5b35c4)
* Keyboard:
    * [handle lack of keymap more gracefully](https://github.com/Xpra-org/xpra/commit/c2da15e93dc66d2c60e1885ff46c6f0811f725a6)
* Cosmetic:
    * [theoretically unsafe path evaluation](https://github.com/Xpra-org/xpra/commit/ee3303fcf6072e39ff786739f514e2717bb19cc5)
    * [more helpful message for incomplete installation issues](https://github.com/Xpra-org/xpra/commit/6eb9a14b5612b71a78fbfd2ce3f84f5429bb327e)
    * [server logs errors when processing info requests](https://github.com/Xpra-org/xpra/commit/7dc955042e34799f8e9a5e5ec7fc13eeb3701093)
    * [return correct type](https://github.com/Xpra-org/xpra/commit/97368ae6d0d5535919340eea449a5d85ed808b5b)
    * [headerbar enum warnings](https://github.com/Xpra-org/xpra/commit/1a1b99dcf82b6575272b1c06f438b59bb27f7b13)
    * [redundant / confusing statement](https://github.com/Xpra-org/xpra/commit/824803a237ec91dbf13bdbc512a3be7a7ef840df)
    * [`monitor` mode should get the same warnings as `desktop`](https://github.com/Xpra-org/xpra/commit/bb22d0a7341a5a7c4caca482e5a8881cf481c5c8)
    * [key event logging could mess up the log output](https://github.com/Xpra-org/xpra/commit/54e43655f5172c22b77523d4087c906d8db23d64)
    * [nested dictionary formatting](https://github.com/Xpra-org/xpra/commit/653cce76bb4a04ada15138fff09502fe18cef820)
    * [static gravity warning is obsolete](https://github.com/Xpra-org/xpra/commit/e4b7863082d637e88580eb22279ac3634dc2ba88)
    * [hide bandwidth menu when the feature is not available](https://github.com/Xpra-org/xpra/commit/71ff7fea83b9252abf9fc777de61ee69bcf52ec5)
    * [message shows incorrect mmap limit](https://github.com/Xpra-org/xpra/commit/66090bcfb9b05a7a948d5b674cc8ceb36ec4f36b)
    * [remove legacy unused file](https://github.com/Xpra-org/xpra/commit/4b77dab1667ba0101c3c31083560e4cf2a6d952d)
    * [remove bogus statements](https://github.com/Xpra-org/xpra/commit/043ede137b9fe026b61148ff0f0727a179ac21f9)

## [5.1.5] 2026-05-03
* Platforms, build and packaging:
    * [Ubuntu Noble and earlier fails to install](https://github.com/Xpra-org/xpra/commit/18c8c65050fc5b4749417546d297b712ee760ec9)
    * [Python compatibility regression](https://github.com/Xpra-org/xpra/commit/1282fa77ee948c459e69538095a96d08310e18d7) [and again](https://github.com/Xpra-org/xpra/commit/bc1aa0da761a9d611c56bb4e2fa42d3481886be6)
    * [prefer non-dot ssh paths on MS Windows](https://github.com/Xpra-org/xpra/commit/92a70ad0c562ac7092513b86b086437c9ef5e572)
    * [`pyu2f` missing build dependency](https://github.com/Xpra-org/xpra/commit/86e68e3ae450449032899b2513bf8e2c0d71251e)
    * [partial support for some RHEL 10 clones](https://github.com/Xpra-org/xpra/commit/21a305e28ed70ad0ba3e107502c4220ad14a4293)
    * [`pynvml` 13.590.48](https://github.com/Xpra-org/xpra/commit/2c2e1f5d5183094d82f8c0238582326ccc736e42)
    * [`pycuda` 2026.1](https://github.com/Xpra-org/xpra/commit/61e3f248cfa59e342776585d1aec9e500e7b0d1f)
    * [`cx_Freeze` compatibility update](https://github.com/Xpra-org/xpra/commit/adcbef97111b0798556d9cc9d93208b905ac7ed9)
    * [remove EOL Ubuntu releases: Lunar, Mantic, Plucky and Oracular](https://github.com/Xpra-org/xpra/commit/b90bb750c2573517db1a1bb71ff9942bb6e23f42)
    * [add packaging for Ubuntu Questing and Resolute](https://github.com/Xpra-org/xpra/commit/9101cfff6a8d1b99f2412deeaf9d9c36eb432dc6)
    * [avoid gi warnings on MS Windows](https://github.com/Xpra-org/xpra/commit/d088ad9ec6ea75fab10af14a22c3069ad483bcf6)
* MacOS:
    * [verify signing key is available](https://github.com/Xpra-org/xpra/commit/ac431a96b7aa8d91e2a5c060cdbdca5501309d49)
    * [enable `avif`](https://github.com/Xpra-org/xpra/commit/4f057fa9bdf28e22f57d318f0e145b238205b780) [but not GStreamer video](https://github.com/Xpra-org/xpra/commit/e539bf12dfaf0d77a706876df1bbfea0262d0a1a)
    * [log `$ARCH` build log](https://github.com/Xpra-org/xpra/commit/125520531b748580cd5b8e6507ae72f6564a52a9)
    * [workaround `GioUnix-2.0.typelib` warnings](https://github.com/Xpra-org/xpra/commit/8b97840484358d68e58c30a6bd1ca4d1ce1873fa)
    * [silence Gtk warning](https://github.com/Xpra-org/xpra/commit/8da9dece466a83bd961d2cef09feda31697e758e) + [fixup](https://github.com/Xpra-org/xpra/commit/d99540c6a04e9b2eb7706b204ef4703447ea05f8), [remove corresponding logging workaround](https://github.com/Xpra-org/xpra/commit/7d3fcced598cad201161363a257eee8b6a78c77e)
    * [support newer `GdkPixbuf` versions](https://github.com/Xpra-org/xpra/commit/9b0a009a5d30a62a92cb3a05d166c2efdb1f00fc)
* MS Windows:
    * [client errors on control-c](https://github.com/Xpra-org/xpra/commit/c0d8374cc2edf60b3b3963a7bdfcef6cc2cd45ac)
    * [packaging fix for python-pillow](https://github.com/Xpra-org/xpra/commit/1ac190a1dd5c733e336eef7d4dbcc3afef5710f0)
    * [warnings when `named-pipe`s are the only local sockets available](https://github.com/Xpra-org/xpra/commit/a0ffd57f4e34c7a405e04edd345284bb799c8339)
    * [directsound device queries](https://github.com/Xpra-org/xpra/commit/045a23e94e58bd93612ac1333bf29b9243ad44db)
* Major:
    * [virtual monitor geometry synchronization](https://github.com/Xpra-org/xpra/commit/18344cff9a1aab0d2f323aa7f1b557f80314f50a) + [fixup](https://github.com/Xpra-org/xpra/commit/bc8b7d1493790ee307e33961c50d41d80efb278a) + [another](https://github.com/Xpra-org/xpra/commit/ef512c6ecda9ab1587a8cda83efa76502060d715)
    * [virtual display refresh rate confusion](https://github.com/Xpra-org/xpra/commit/69198dc21a47b15464f6aa41766addc7e1d4e946)
    * [handle notify2 backend failures gracefully](https://github.com/Xpra-org/xpra/commit/715f4c5bb6189697c0fd207e8140d5c59944204b)
    * [initial "fast" socket read could spin until the connection failed](https://github.com/Xpra-org/xpra/commit/332fb57b108865ff672b5277d66fefb3b1e23c88) + [fixup](https://github.com/Xpra-org/xpra/commit/30f7a939cd8ea8b2159adb0bb243adbac325a6b5)
    * [DND errors under Wayland](https://github.com/Xpra-org/xpra/commit/50f2c82d2881df0bb1b478a28aa1ab186b7843e7)
    * [X11 calls missing trap context](https://github.com/Xpra-org/xpra/commit/3e5d16ae9d851c6753b1258e66db290c74d4a12a)
    * [missing CUDA context when clients connect early](https://github.com/Xpra-org/xpra/commit/c350adc106af923478ca97f53fa93058f022a286)
    * [CUDA context leak](https://github.com/Xpra-org/xpra/commit/bda4627c336f91337ba8f23513fd6a2b7dedb282)
    * [missing encodings](https://github.com/Xpra-org/xpra/commit/8710475d7d08c9d2436b5acd60a59026efa5e525)
    * [override-redirect windows using outdated dimensions](https://github.com/Xpra-org/xpra/commit/3d4a7e3cb896b621caf577fa677ad12d18202a8e)
    * [sub-image use after free](https://github.com/Xpra-org/xpra/commit/e8ff043812714bf278e1210e6dcf540c6a04a4c9)
    * [video downscaling becomes sticky](https://github.com/Xpra-org/xpra/commit/4239a441f2db21a820c859c459a63769c1dee8e5)
    * [audio source could buffer to much](https://github.com/Xpra-org/xpra/commit/29a69d521eb82a696940e4d227ec171d33359339)
    * [saved ssh key fingerprint never matched](https://github.com/Xpra-org/xpra/commit/ab96520e436198fb21f2cc1bfe1295ce1d449d63)
    * [explicit ssl handshake](https://github.com/Xpra-org/xpra/commit/2510fdb3e11a85224573647b8478ff989be4fd75)
    * [generating image menu items is excruciatingly slow](https://github.com/Xpra-org/xpra/commit/5260680f69281ad82b45c41b3375074e300cbad6)
    * [header bar transparency issues](https://github.com/Xpra-org/xpra/commit/3ad5874dc2fdc4c7c4a5dd4859dc4280011bccb1)
    * [handle failure to add screen size more gracefully](https://github.com/Xpra-org/xpra/commit/8898443b00422560b1747277e74486301a389e5b)
* Printing:
    * [incorrect cups backend exit codes could cause DoS](https://github.com/Xpra-org/xpra/commit/6127a6d704ab71b6043a4a3a3b7a173e51626c16), [ie: `FILE_TOO_BIG`](https://github.com/Xpra-org/xpra/commit/194f2cb38f3d4d62c2664ef3b90297575f7a5c79)
    * [use more widely compatible socket syntax](https://github.com/Xpra-org/xpra/commit/01a91109d6a69aae2f741a9ff92b68986d2674f8)
    * [`SELinux` warnings](https://github.com/Xpra-org/xpra/commit/1edf362de4a3dd46d1bae04b1dc2ec3a499f7280) [+ fixup](https://github.com/Xpra-org/xpra/commit/d37855f7211b8b467073e34bbf268049974b0b07)
* Keyboard:
    * [don't send empty modifier strings](https://github.com/Xpra-org/xpra/commit/d7e9e48c28ea9aa91b1b210cd08c8e11c2f3dec9)
    * [default keyboard configuration should have default modifier mappings](https://github.com/Xpra-org/xpra/commit/4d605f1a5f58c03aed0230e17b70ca0f73f03b59)
    * [help clients figure out modifier mappings](https://github.com/Xpra-org/xpra/commit/eef78cba394471ff1fccac708304cf4843ad55f0)
    * [client keyboard 'options' attribute was not forwarded](https://github.com/Xpra-org/xpra/commit/639cf8c4c445c0b389b66e316ca65f64afacdf93)
    * [honour layout and variant overrides](https://github.com/Xpra-org/xpra/commit/7978abb0fd1dc4900dfb07875c14289064143308)
    * [keyboard repeat rate lost after client sets new keymap](https://github.com/Xpra-org/xpra/commit/f05436dafb93910c8fbd8e8a706dc20d19f6d445) + [fixup](https://github.com/Xpra-org/xpra/commit/d3c87a62eec2fb0897454b22f905e5a71e285727)
* Minor:
    * [try harder to locate the notification icons](https://github.com/Xpra-org/xpra/commit/b3beb4544f3805202d8747140c6f617ade34ac34) [but not `SVG`s](https://github.com/Xpra-org/xpra/commit/7225fe9f8180116d572fbc5cc19624d4e41f2916)
    * [honour the `XPRA_MONITOR_CHANGE_REINIT` environment variable](https://github.com/Xpra-org/xpra/commit/1b81940da7c6529a70a988ba67c27060c1b9740d)
    * [spurious UI thread events on client startup](https://github.com/Xpra-org/xpra/commit/316a5762aae49ba256f7516a19919fb727bd9f7a)
    * [expose `desktop` flag for desktop windows](https://github.com/Xpra-org/xpra/commit/84744d437e25d2bc942136d63048907d31ced4ed)
    * [window size changed mis-detection](https://github.com/Xpra-org/xpra/commit/64aa726f0505188249c4dec7239d9f9fb94fb690)
    * [better backwards compatibility for exposing version data](https://github.com/Xpra-org/xpra/commit/abd64fc2f9ff01990b7ad10ea3753b30c6cdbea4)
    * [`XPRA_MIN_DPI` would actually clamp the DPI to that value](https://github.com/Xpra-org/xpra/commit/152a9a430110ba3a0b4a6ca69949ed1104a761d8)
    * [bail out early when connection is already closed](https://github.com/Xpra-org/xpra/commit/9de2be7505bdbc87aa948fe7179805688718bf10)
    * [clipboard tray menu entry is not pre-selected](https://github.com/Xpra-org/xpra/commit/9359397253c20c0b85a3addc2cf6379024d16149)
    * [`netdev_query` module is optional](https://github.com/Xpra-org/xpra/commit/951a91dab1e193db4ea5579f863b674b3c146cda)
    * [bump version of the notification spec we claim to support](https://github.com/Xpra-org/xpra/commit/20ec1ed240c000486269239acf29d0c0024b77fe)
    * [slots interfere with pygobject and should not be used](https://github.com/Xpra-org/xpra/commit/2fcceabdefa6a04d6e8ecf6659bcce683c3328ef)
    * [pulseaudio setup race condition](https://github.com/Xpra-org/xpra/commit/41219f1d50869535bbdfbff5b62d6bd21f0045b2)
    * [add guard against threading issues](https://github.com/Xpra-org/xpra/commit/5ffb040dfe63191141393e50ca9461d4706a39f0)
    * [move-resize could miss the last event](https://github.com/Xpra-org/xpra/commit/b1858b399ff167b614e9273de20f1ff0ef019f07)
    * [NVENC's `hevc` does support lossless mode](https://github.com/Xpra-org/xpra/commit/f59ac826b9a75a0ea0a322abe27c3945e465af5f)
    * [about dialog cannot be shown again](https://github.com/Xpra-org/xpra/commit/2792f27241ed7f1f4fd91430a92993165b6716f5)
    * [honour move-resize in read-only mode](https://github.com/Xpra-org/xpra/commit/95f620b41633598c3a379bf080172a6b48d6c032)
    * [revert: do honour `USPosition` / `PPosition` and `USSize` / `PSize`](https://github.com/Xpra-org/xpra/commit/7ef1dedab3613ccd96f43cacf849a59005bdffa2)
    * [always interact with Gtk from the main thread](https://github.com/Xpra-org/xpra/commit/487559c3b4317f27db8807c9983dd6b0ff1fbd19)
    * [file transfer data not freed on error](https://github.com/Xpra-org/xpra/commit/ae2e63e1566bdbb15a21c9391fb457729d25a95d)
    * [exclude `nvjpeg` from video fallback](https://github.com/Xpra-org/xpra/commit/a3beabc2340dadc9f3e66cce951f38b6b6747c31)
    * [cairo missing hint](https://github.com/Xpra-org/xpra/commit/cd4ed755eb8ea1fb6dc2ffee05c2fa82c3dde424)
    * [better forwards compatibility](https://github.com/Xpra-org/xpra/commit/9682cdf2b0f3644f41add17e76ac8a8a84b7b15b)
    * [splash toggle not honoured with server start and attach](https://github.com/Xpra-org/xpra/commit/299596e290314958efb9c0ba2887afc240098a3a)
* Cosmetic:
    * [make socket eof detection less spammy](https://github.com/Xpra-org/xpra/commit/a7a00921edc54294b37c49622d3f63f548555091)
    * [invalid syntax used in man page](https://github.com/Xpra-org/xpra/commit/2291f9bb214d245b56340e8e20b61f2ca6d27787)
    * [more useful message](https://github.com/Xpra-org/xpra/commit/0f2626a0750d9fa587e280f1efacfedf32f09c2e)
    * [log exception if that's all we have](https://github.com/Xpra-org/xpra/commit/0cbecd74f93b381de9dafa008a43283541603c83)
    * [`XPRA_MIN_COMPRESS_SIZE` environment variable did not match its intent](https://github.com/Xpra-org/xpra/commit/cbe84efc866b85b5fffb9ded9f4c81a4eb3451e8)
    * [avoid warning when the server doesn't support av-sync](https://github.com/Xpra-org/xpra/commit/7988c852268e996bb5d89253bb311fa891c764fe)
    * [substitutions missing from log messages](https://github.com/Xpra-org/xpra/commit/c1415a412777af8104579b2f90cbc6517dd9a860)
    * [EDID data scrambled the message](https://github.com/Xpra-org/xpra/commit/ace76ebc5e1e3e66cf64831ee7200d44652aa723)
    * [remove duplicate version data](https://github.com/Xpra-org/xpra/commit/ed884e42347fb02fc5319984671b044490904cdb)
    * [avoid `KeyError` parsing some broken icon files](https://github.com/Xpra-org/xpra/commit/273d1ac232d822375328d6d34835014c9b8fa691)
    * [more meaningful labels on session info dialog](https://github.com/Xpra-org/xpra/commit/67eee64b41a59bf49cf140533a18959e78558ac7)
    * [log line wrapping](https://github.com/Xpra-org/xpra/commit/da456cc4198b0e16813692c2651b698c608d6ae6)
    * [correct type for XI2 cython bindings](https://github.com/Xpra-org/xpra/commit/0c74c0a4825afa9cf505be05eb422bc7b87de899)
    * [file descriptor leak warning](https://github.com/Xpra-org/xpra/commit/d19291bc1bbd02aaa838ffde4504b1f5212d5e6c)
    * [paramiko ssh errors on close](https://github.com/Xpra-org/xpra/commit/e2bdc5283b6bef83e669ecc093a6469db3882290)
    * [unnecessary timer](https://github.com/Xpra-org/xpra/commit/51d86afc14383cf065674161ddf1768f5c77416d)
    * [potential race condition](https://github.com/Xpra-org/xpra/commit/5862fff817d12196d08e5070bdc328261e5325a8)
    * [only free valid timers](https://github.com/Xpra-org/xpra/commit/dcd2ff3d8f6c08790dc1d0437ba6ddde2ae01caf)

## [5.1.4] 2025-12-04
* Platforms, build and packaging:
    * [re-enable build tests for release tags](https://github.com/Xpra-org/xpra/commit/1cee002b6325c9907f9ded53dcc998318c84b312)
* MS Windows fixes:
    * [ensure we always find a writeable location](https://github.com/Xpra-org/xpra/commit/07f799c94823a9cb6e329f1231a4de3e1101a848)
    * [failure to run the client with some unicode usernames](https://github.com/Xpra-org/xpra/commit/7082c0a08206a5162e23f50828823c8306e52df9)
    * [don't sync log files over the network](https://github.com/Xpra-org/xpra/commit/85f07281470ce3da4a0287461bd29dbeb383c576)
* Major:
    * [errors with some virtual monitors with zero dimensions](https://github.com/Xpra-org/xpra/commit/3888b6e2a3c273d630acaa4519eb5d2253e70736)
    * [errors update virtual screen geometry when monitors are turned off](https://github.com/Xpra-org/xpra/commit/1a4bdceae77587806bfc05cd1343b203c5f9d741)
    * [`openh264` encoder streams missing metadata required by html5 client](https://github.com/Xpra-org/xpra/commit/0fd0a5093d24057a3bef5a3890f451bfe473f1b0)

## [5.1.3] 2025-11-11
* Platforms, build and packaging:
    * [Debian Forky](https://github.com/Xpra-org/xpra/commit/feb249a22306d07b3a5d6d94db03831c1c68487a)
    * [`pynvml 13.580.82`](https://github.com/Xpra-org/xpra/commit/1689dadee1185fa3a853d1e084a3dae7f301ca32)
    * [`pylsqpack 0.3.23`](https://github.com/Xpra-org/xpra/commit/4de25f5f41e3b7c27b57611b88016f22c2b0be54)
    * [`aioquic 1.3.0`](https://github.com/Xpra-org/xpra/commit/2ede2cb2f7ae448d5eea4c86aca56936eb3093d6)
    * [typo in specfile](https://github.com/Xpra-org/xpra/commit/36b468b0fdba7fbda3b066b5e145a0aa5cb2e987)
    * [cython 3.2.0b3 workarounds](https://github.com/Xpra-org/xpra/commit/5c0fee362285e7ae1b2b8552490f28d70389bb56)
    * [skip tests failing on CI](https://github.com/Xpra-org/xpra/commit/340af66b15606827788b3cd458905a4888ebce39)
    * [don't bundle GStreamer video codecs to avoid crashes](https://github.com/Xpra-org/xpra/commit/bc04be471f409c9f3d60dc8fd14a6c50b02ff477)
    * [don't even ship the GStreamer video modules](https://github.com/Xpra-org/xpra/commit/0fee0378b1233739b733f5517acf4d550ab1bba6)
    * [workaround for Fedora's unnecessary breakage](https://github.com/Xpra-org/xpra/commit/139ea6e571998531bb3237a9e45b15e6db2f2e05) [and for EL](https://github.com/Xpra-org/xpra/commit/d42f62c82f3f661415a2dad2cb89c317f1b54703)
* Major:
    * [some application windows cannot be moved or resized](https://github.com/Xpra-org/xpra/commit/d22a52def560f42be88c2207859a090ed09ae074)
    * [unused exception handling speedup](https://github.com/Xpra-org/xpra/commit/8d0c5af072dc72f236754a06544a10304d1760f8)
    * [socket permission check too strict](https://github.com/Xpra-org/xpra/commit/a67833b25f267345753fb4d3cd5ec3709f438dbf)
    * [honour shutdown flag with `exit` requests](https://github.com/Xpra-org/xpra/commit/0bd401b53dd79568e4c0dc64d5b87d495dd80620)
    * [mouse wheel spurious events](https://github.com/Xpra-org/xpra/commit/a6f517af6c84b57a648c33733291f3c5aad162bb)
    * [missing icon capabilities](https://github.com/Xpra-org/xpra/commit/3743874fdc31985a1cb070bff19c007eb1538aed)
    * [GStreamer crash](https://github.com/Xpra-org/xpra/commit/06588c7b264c0501bca8d607ead492c0d56a12a7)
    * [desktop scaling miscalculations for monitor data](https://github.com/Xpra-org/xpra/commit/eba18d2a07dd94834ce1b4d5c6c12ff68eb3de16)
* Minor:
    * [don't send cursor data to clients that don't support it](https://github.com/Xpra-org/xpra/commit/d739efd8cb5177a4283dd8eb98c7eecea6afc8e0)
    * [clipboard tool failed to set text](https://github.com/Xpra-org/xpra/commit/b8ce4f4a2a128dcfbea9384a1519224e33179a32)
    * [don't skip default values in window info](https://github.com/Xpra-org/xpra/commit/4fd88e42dc1db09138064ee5ebdc8c9f10c6d474)
    * [only schedule an eof timer check once](https://github.com/Xpra-org/xpra/commit/f345236f009f1b1ae89f3a40fd619ea473aeff41)
    * [unit tests must now wait longer for connection failures](https://github.com/Xpra-org/xpra/commit/e7bc879a536da79209e6ed7668c1f55b83c4c494)
    * [honour flag disabling `pyxdg` menus](https://github.com/Xpra-org/xpra/commit/49ff526689ca2f2b4fe024ade7dc84e5197138c1)
    * [window `iconic` attribute may not be initialized](https://github.com/Xpra-org/xpra/commit/d283ca54043375cae41f0c5e78902911cce23a40)
    * [validate websocket payload more strictly](https://github.com/Xpra-org/xpra/commit/78004499a07859ddaaed6d5bd2f0b5c5eb5b189b)
    * [icon path lookup could return bogus data](https://github.com/Xpra-org/xpra/commit/ef1d046f0f838a846c4f75abdf85758c19faa83c)
    * [refresh rate was rounded down](https://github.com/Xpra-org/xpra/commit/f1949ab117ee6d5141227e538b30c9f299fdf01e)
    * [redundant window refresh on decode error](https://github.com/Xpra-org/xpra/commit/be463afa6ff63dbeb74dcd431e1b9711d62ffa3c)
    * [use thread safe variable](https://github.com/Xpra-org/xpra/commit/4d5a901fcef159d482dd76481540ec9446d8d287)
* Cosmetic:
    * [file leak warnings](https://github.com/Xpra-org/xpra/commit/b4ef16c979f8008b72e852c69469f8e250b3ba7e)
    * [MacOS menu title too long](https://github.com/Xpra-org/xpra/commit/8210f2bdc263c2d36bdce8e31ec2f869829ad8df)
    * [focus reset errors](https://github.com/Xpra-org/xpra/commit/de802fda9b5eb30530f8b679de5dd4ed076793c9)
    * [bell events errors](https://github.com/Xpra-org/xpra/commit/6900e3de3ecc360456544d4fbf17c9a2031f4cf9)
    * [window-icon no-data packets causes type errors](https://github.com/Xpra-org/xpra/commit/cd23117bee76a2c047a52caf5668e265af0c36b9)
    * [remove arguments from command string to match icon names](https://github.com/Xpra-org/xpra/commit/2c679e060d235bfc415ef3aa5aeb0ce96f2bc78d)
    * [warn just once when `python-cryptography` is not available](https://github.com/Xpra-org/xpra/commit/3677a6f7ea06b825a803ef6555f43fe44ba51dfb)
    * [Download file menu entry tooltip said upload](https://github.com/Xpra-org/xpra/commit/fef6b0afbb1e2bb0df6ab8d1e42938520bd91792)
    * [always enable access to file transfer dialog](https://github.com/Xpra-org/xpra/commit/764c08c6a800faca4c1c8c3e3eeb0583da2aa793)
    * [typo in manual](https://github.com/Xpra-org/xpra/commit/e60d6ebd04c7b3185cac0e7fd48569a41dddf90d)
    * [unit test debug log spam](https://github.com/Xpra-org/xpra/commit/e8b10bd9b8c41bdaf09056713ad8d7893f0f997e)
    * [unit tests too slow when `pyxdg` menus are loaded](https://github.com/Xpra-org/xpra/commit/fedca99bcf52d916c8fd9dc66a730705abf4b022)
    * [logging category](https://github.com/Xpra-org/xpra/commit/650801be125db8e75bc49decc327633121c57ed8)

## [5.1.2] 2025-09-19
* Platforms, build and packaging:
    * [clang 20 no longer recognizes `unreachable-code-fallthrough` warning](https://github.com/Xpra-org/xpra/commit/39c80ca0e373c8ee2787a5c07613d28bda07b3d3)
    * [`xpra-server` DEB missing `adduser` dependency](https://github.com/Xpra-org/xpra/commit/a0cc1d3dfb3db1e8dee9df99e50083b926c10b18)
    * [bundle `GioWin32` on MS Windows](https://github.com/Xpra-org/xpra/commit/21600b9381a3974420527b01b63bf082bc1f49ad)
* MacOS:
    * [switch to `Adwaita` theme](https://github.com/Xpra-org/xpra/commit/2273a2c92ec3cb91487284070c5ad9845c477df7)
    * [`locale.alias` warnings in command line tools](https://github.com/Xpra-org/xpra/commit/ccda64fdfc98021139c4c46aabc0123e636d9234)
    * [`/Library/` path requires root](https://github.com/Xpra-org/xpra/commit/adeb40bba6e01f5fdb30c0f65f65fe08ab26bccc)
    * [Packaging update for python-cryptography](https://github.com/Xpra-org/xpra/commit/3feea36da572a0f07594a4a169969b54a5631fda)
    * [ignore spurious keymap changes](https://github.com/Xpra-org/xpra/commit/6a9d079db521d06d7502ca7e30b464fd9aa2a094)
    * [set architecture to avoid requiring rosetta](https://github.com/Xpra-org/xpra/commit/e7374629054f6c6de341cc4753d94393bb1c44fc) [everywhere](https://github.com/Xpra-org/xpra/commit/33aab1d11a908241ff4521e5859ddf9ce535b305)
    * [explicitly require macOS 12 or later](https://github.com/Xpra-org/xpra/commit/bef981f596c0c4fc4b582a07659bc18aff0f4d79)
    * [_nodock_ bundle out of date metadata](https://github.com/Xpra-org/xpra/commit/9724a2ed263e4d3999688e3667395e097ae37054)
    * [out of date copyright notice](https://github.com/Xpra-org/xpra/commit/632a98be5400993f36f8a2a402193dbfda6f4131)
    * [ignore open-url and open-file events once started](https://github.com/Xpra-org/xpra/commit/b7c0223a431fc457e4124b2109921c86da1ba95e)
    * [don't use headerbar due to rendering glitches](https://github.com/Xpra-org/xpra/commit/ad7f4556778fa2561c02a46bc6ba86f3c1e08456)
    * [version check needs CA certificate data file](https://github.com/Xpra-org/xpra/commit/8a2c2c2bcf33d5c5c7f8e5f8f4c1db5fc178ba9f)
* Security:
    * [don't log http passwords in debug logging](https://github.com/Xpra-org/xpra/commit/2f22dc0e03a5233a97bfe4c2be1e1990f50c5581)
    * [don't log authentication data using `http` debug logging](https://github.com/Xpra-org/xpra/commit/cb908966d270fcb9c5a291adc1b73aa9f09ea171)
    * [authentication messages should only use `auth` logging category](https://github.com/Xpra-org/xpra/commit/131660fc13971a8dbfbc9d5ef6e2e4d1904f9b90)
    * [clients should not be able to enable `auth` debug logging](https://github.com/Xpra-org/xpra/commit/6f814281e7dbba8a26f4844a671df7fb8c93f740)
* Encodings:
    * [`openh264`: expose frame number and use default settings as base](https://github.com/Xpra-org/xpra/commit/8c8c02a611c71ab6e0d86fc93f9dd05beed35a89) [and update definitions](https://github.com/Xpra-org/xpra/commit/df18c717db3812f8bbe6297cd28e07c4adad527d), [fixup backport](https://github.com/Xpra-org/xpra/commit/ebbdf48d53fd6eb36074c1169ddb6d16a629ebb3)
    * [expose nvidia GPU attributes as strings](https://github.com/Xpra-org/xpra/commit/b22335086ce36db9fe18d1139875df22abb32ee4)
    * [version parsing errors with newer nvidia kernel modules](https://github.com/Xpra-org/xpra/commit/efba061385cff96bb582afd97056339660d2cab1)
* Network:
    * [SSL connections drop](https://github.com/Xpra-org/xpra/commit/684ec7e8d43dcfc3662b0301f0c1d182543e4489)
    * [regression: socket directories not created](https://github.com/Xpra-org/xpra/commit/bbcded4dc4fb947dcc09ebf0ef7ae6707f12d89d)
    * [downgrade to TLS v1.2](https://github.com/Xpra-org/xpra/commit/1cf94046cfac16f1175ee6b686f722c16093ea43)
    * [early ping packets could cause connection to drop](https://github.com/Xpra-org/xpra/commit/e8a54c1d4eabefe16bc6ebe9e7c063561a73fc73)
    * [ssh config port number parsing errors](https://github.com/Xpra-org/xpra/commit/3982fdd94da72dec037234e0c751598465f80b60)
    * [`quic` client connections should also timeout](https://github.com/Xpra-org/xpra/commit/f1663b02d03aa9c095865b90659573f434929715)
    * [zeroconf mDNS errors on loopback addresses](https://github.com/Xpra-org/xpra/commit/6fc832dbfbf158d105cce6ca6c064ec4d32ad3e8)
    * [errors with `ssl` disabled](https://github.com/Xpra-org/xpra/commit/a9b54d11fb16e161a5c7214188ee9df5d2563d54)
    * [try harder to find an `ssl` certificate](https://github.com/Xpra-org/xpra/commit/4f70148e3a4e97c0607d3df5480394e3ef8c7ad5)
    * [potentially misleading ssl validation error message](https://github.com/Xpra-org/xpra/commit/1a1f1c80795969c3a2537bbc624ca021062222d5)
    * [preserve URI form when parsing some IP protocols](https://github.com/Xpra-org/xpra/commit/7bc6fae93504a1079eded0fa3ae023fbefdc88fe)
    * [preserve URI path](https://github.com/Xpra-org/xpra/commit/c3b07f62c710bb321bfad73c808febd29e23575e)
* Major:
    * [re-connection fails if URL contains the password](https://github.com/Xpra-org/xpra/commit/d930e2209b99e788c0e14c4199d292c4c57a6375)
    * [focus breaks after 25 days or so](https://github.com/Xpra-org/xpra/commit/54e5c8f48347a1910cdf702c16965e3bef40ebe4)
    * [focus delay issues](https://github.com/Xpra-org/xpra/commit/c4e2881ab59842c6a72d18253807589b57797468)
    * [`vpx` decoder fails during self-test](https://github.com/Xpra-org/xpra/commit/cf316484a170bae336b29090efb984b47fed4f2a)
    * [never use a zero value as vertical refresh rate](https://github.com/Xpra-org/xpra/commit/906cc0dd04b957c4508e864b2dac33bf64fa1e33)
    * [enumerate all the keyboard layout groups](https://github.com/Xpra-org/xpra/commit/a4d83d706fd34f832417af623d90c21d37b70455)
    * [DPI notification message can cause connection to drop](https://github.com/Xpra-org/xpra/commit/ea25bd695d6fe1756765fd316c30476b2078d229)
    * [webp encoder errors when scaling](https://github.com/Xpra-org/xpra/commit/f16a4d0b5c335587fb33aa4a392d349102065721)
    * [`libproc` error when the `XRes` bindings are not available](https://github.com/Xpra-org/xpra/commit/aef80cf7902ef3dde9dcd6731ff1e86defc2a684)
* Minor:
    * [if unpressing a key worked, record it](https://github.com/Xpra-org/xpra/commit/cc42db08feb25dbc8ad4ed5143aa6cbb95833a20)
    * [map `kitty` to `text` content type](https://github.com/Xpra-org/xpra/commit/9863c617754cb37af0ebd5675c5f9f5550dc77a3)
    * [distinguish client session running on a different display](https://github.com/Xpra-org/xpra/commit/7d28fdb6430a54baf9d240ef3bc0e0074f596fe6)
    * [preserve window positions when re-initializing OpenGL](https://github.com/Xpra-org/xpra/commit/17933323bbf571c3737250102fdbb96d1b14aa98)
    * [reset clipboard incremental data on timeout](https://github.com/Xpra-org/xpra/commit/8af41126b955ed5086dac67e661ecfe3e05c3fc1)
    * [remove event receivers when windows are closed](https://github.com/Xpra-org/xpra/commit/d8bc30e86fb4ffc82a3f403357a571b65d4175b2)
    * [incorrect double-click settings may be used](https://github.com/Xpra-org/xpra/commit/3fc459a4ecfc4baf4e67f090ca97513a49905032)
    * [client errors on exit](https://github.com/Xpra-org/xpra/commit/b0748a1412919a02287b6907bea46c04b1787db5)
    * [avoid image cleanup race condition warning](https://github.com/Xpra-org/xpra/commit/8da6cf74bb7b4654db7905d60c2aa99add56ca36)
    * [statistics can throw errors](https://github.com/Xpra-org/xpra/commit/46eda2e57f1e4f4a0e32547afaff4a15032c5e5e)
    * [`xpra gui` fails to run subcommands](https://github.com/Xpra-org/xpra/commit/886a4c60518a216d228c45f2677dbaff6f12b7da)
* Cosmetic:
    * [remove unused attribute](https://github.com/Xpra-org/xpra/commit/80ad4d7b46bf545845cc6f6ba00e4798b224723d)
    * [make it easier to disable xdg menus](https://github.com/Xpra-org/xpra/commit/82259530d9ae59f7f475f1b95790be3e19748702)
    * [remove outdated and misleading docstring](https://github.com/Xpra-org/xpra/commit/493d81c559c2902796b77001d7ecfb377cdf4353)
    * [debug failing unit tests](https://github.com/Xpra-org/xpra/commit/4af212c14842e611256fd09f61a891d903efa4d8) [+ fixup](https://github.com/Xpra-org/xpra/commit/454da10805aa0232f3a9bfd18f9769522510c16c)
    * [Cython compilation warning](https://github.com/Xpra-org/xpra/commit/565ead79229c26b3995ceecb591b17b7563bdabc)
    * [text entry example incomplete](https://github.com/Xpra-org/xpra/commit/62025173389ec29dfda882b9a0e6a0535430498e)
    * [log more disconnection details](https://github.com/Xpra-org/xpra/commit/07c18b9c5264bd1bb5034555e8ba59af2eea010e)
    * [invalid "class-instance" warnings](https://github.com/Xpra-org/xpra/commit/97b1a2cb51ff987701c2528a30b7950e0ae567f4)
    * [authentication debug logging](https://github.com/Xpra-org/xpra/commit/c9759a596329ea076d979f6fd3293c14239db3dc)
    * [bug report tooltip](https://github.com/Xpra-org/xpra/commit/23a952edd4977c9b7f121d0af1c9c793e974c5fa)

## [5.1.1] 2025-06-18
* Platforms, build and packaging:
    * [improved](https://github.com/Xpra-org/xpra/commit/8d2b3f670bc9ce73159a085a99bf6f6d085b4939) [MS Windows signtool compatibility](https://github.com/Xpra-org/xpra/commit/b8224c7a8db65900f99dc1fd72e4a11bfdb1bf4d)
    * [duplicated tag in python3-pycuda spec file](https://github.com/Xpra-org/xpra/commit/9215ee38ab0c6faf1316d6c3ab8ed02b21db56da)
    * [fix https version check compatibility with newer Python versions](https://github.com/Xpra-org/xpra/commit/24ddaf2069aadf46f3a021ddc3e8c89994f4e862)
    * [automatically bump version in DEB build script](https://github.com/Xpra-org/xpra/commit/6d511b756c4d84599f1452af279dd9b93ea96169)
    * [Ubuntu Plucky openh264 dependency renamed](https://github.com/Xpra-org/xpra/commit/25c01025f059575f7003ded7e41f38082e5b7065), [also for Debian Trixie + Sid](https://github.com/Xpra-org/xpra/commit/3ff0de694fe03debbaf771481e24d037310641d0)
    * [add explicit weak dependency on notification library to DEBs](https://github.com/Xpra-org/xpra/commit/2a9115587af9120528c65bdafda8edbcafc06c97)
    * [PyCUDA 2025.1.1](https://github.com/Xpra-org/xpra/commit/4bdf8263e8d6b84852b778f3e004b2c3baf7d0d2)
    * [compatibility with Cython 3.1](https://github.com/Xpra-org/xpra/commit/d1523ba82517bbb0a4fc39064fd5f62a72f48ff5)
    * [MS Windows SBOM path not matched](https://github.com/Xpra-org/xpra/commit/afe087bc397c3622fc6980436f179d51005d257a)
    * [`exit-with-children` not honoured in polling mode (ie: MS Windows)](https://github.com/Xpra-org/xpra/commit/6a8fdf89a775be0173ed931e7e18e5c4dd49950a)
    * Cython warnings in [macOS bindings](https://github.com/Xpra-org/xpra/commit/ccd02c168944686f428ba7a502ccc70c3bbbbc88) and [procps library](https://github.com/Xpra-org/xpra/commit/f6067973380ac7a98411463525f8b904dcacdaaf)
* Encodings:
    * [`openh264` encoder should set `full-range` metadata for native stream decoders](https://github.com/Xpra-org/xpra/commit/315b6374e650608fcd47b981009a20b7cda35cfe)
    * [`openh264` codecs not preserving full-range metadata](https://github.com/Xpra-org/xpra/commit/c04cf8606f6d70d754b122b47a7405c1fb70b1bf)
    * [`vp9` encoder should expose `full-range` attribute](https://github.com/Xpra-org/xpra/commit/3a1eb01953ecd3d245b9b1782296ca954e84ddc0)
    * [disable `scroll` encoding](https://github.com/Xpra-org/xpra/commit/86192aa5c33216f31e5acd7c435e2a86ae308d6a)
* Major:
    * [xvfb fails to resize after a while](https://github.com/Xpra-org/xpra/commit/721a7d7d60543a553bce71d30a8b8241860e33b8)
    * [error connecting to display `:0` in ssh mode](https://github.com/Xpra-org/xpra/commit/9c409b19c0c2cd32b9c6bf4e8193c866943ad70c)
    * [ignore obsolete X11 size hints](https://github.com/Xpra-org/xpra/commit/a5d572750d554ab38a112202be672c38369f6e07)
    * [parsing of `NET_WM_STRUT[_PARTIAL]` on 64-bit systems](https://github.com/Xpra-org/xpra/commit/46ec5c074db495e56a40d76c7524bd215cbb4a67)
    * [don't allow ssl upgrades when 'ssl' flag is disabled](https://github.com/Xpra-org/xpra/commit/5854034b6bc1a3d2b777253db56ac160e0b70cee)
    * [desktop geometry attributes not always updated](https://github.com/Xpra-org/xpra/commit/780656124a1cac5730425f3a8752eba865cd62ec)
    * [opaque region parsing errors](https://github.com/Xpra-org/xpra/commit/3667a4868ffe5aee9d2b9fd4b8facbb5fba2cf0d)
    * [client should run even if local sockets cannot be created](https://github.com/Xpra-org/xpra/commit/67f0808dae54d482f106cee4258b0489bd285755)
    * [error code path returns invalid type](https://github.com/Xpra-org/xpra/commit/624de099b28c1d91c31d402a266f136c2b8216be)
    * [don't use IPv6 if not supported](https://github.com/Xpra-org/xpra/commit/9158b2e81002fae93b293b327bee49b46c26fcdb)
    * [missing ssh mDNS records with zeroconf backend](https://github.com/Xpra-org/xpra/commit/860a202fe63569d208652bfa1c65e3453b86b856)
* Monitor and Desktop modes:
    * [event receiver setup errors](https://github.com/Xpra-org/xpra/commit/80f871bc3c2ee482643ebd873a2c7784475497e8)
    * [monitor mode does work in 8-bit palette mode](https://github.com/Xpra-org/xpra/commit/8fa9dcb91cf9395563a0881a2a9951fe79e0e87e)
    * [always update desktop geometry attributes on resize](https://github.com/Xpra-org/xpra/commit/518d8d2b88ffc77405ebbb98158a6a901b836603)
    * [xpra supports 'show-desktop', so expose the feature](https://github.com/Xpra-org/xpra/commit/3d190d3c606a7e7154b5ab00d2e53ee036e710af)
* Minor:
    * [keys used to break the moveresize should not propagate](https://github.com/Xpra-org/xpra/commit/68e1c649623e1f93787f2c0d132eee1333a28e33)
    * [servers should always honour `cursors` flag](https://github.com/Xpra-org/xpra/commit/c841e08203727fe72d7f6c663677f3fc98630f60)
    * [potential OpenGL future bug](https://github.com/Xpra-org/xpra/commit/05b362bf0811dc1d71b744d9ed99e85ffbac5720)
    * [potential path substitution type errors](https://github.com/Xpra-org/xpra/commit/94fc2164b7676f237ab4c28cca13081b49eaf7cd)
    * [potential unexpected type returned](https://github.com/Xpra-org/xpra/commit/ffec28b5b83992680d2c80918a3b40f1b621b8b4)
    * [correct detection of invalid `command_response` data](https://github.com/Xpra-org/xpra/commit/ff2c1093975cccc304913007976284d9ef802894)
    * [don't discard Xwayland displays as xvfb options](https://github.com/Xpra-org/xpra/commit/18fddeef91e736947b264b86d86c83219ec3e315)
    * [shadow servers don't stop the refresh loop](https://github.com/Xpra-org/xpra/commit/8ecbcddd50a6a01fc3d539e14c6143a778bba7c6)
    * [strict type in `webp` encoder](https://github.com/Xpra-org/xpra/commit/5e24d79f2cb829e94a04e7f1a2cdf35ec3f1cb27)
    * [starting servers with remote display can error out](https://github.com/Xpra-org/xpra/commit/646bb802a07e4d5e0eb85d38c74f882f2a4b1e0d)
* Cosmetic:
    * [avoid empty OpenGL validation error message](https://github.com/Xpra-org/xpra/commit/3847f50ef5c40f722571a8586d0cda46d96da57e)
    * [add `id` subcommand to man page](https://github.com/Xpra-org/xpra/commit/d36d53c6e9baf55631ca186ad5c19f25d4c4be85)
    * [avoid scary uinput message](https://github.com/Xpra-org/xpra/commit/c3b25a0d38b4b368d33189937137ade1390646d7)
    * [remove unused and misnamed attribute](https://github.com/Xpra-org/xpra/commit/dd4ee1bb100654f1e9ee71f67603cda4d210373e)
    * [skip failing CI test](https://github.com/Xpra-org/xpra/commit/8d0b5495a7819deff3d17a437e02409181d96c32)
    * [show mdns records as strings](https://github.com/Xpra-org/xpra/commit/dcff4458c37f080a1665c7b7ea372d0648056e96)

## [5.1] 2025-04-09
* Platforms, build and packaging:
    * [prefer CUDA arch specific pkg-config file for `nvdec`](https://github.com/Xpra-org/xpra/commit/87a0e81f9df262b79d348e5c53ea046ac68cb97e)
    * [CUDA build errors with newer compilers](https://github.com/Xpra-org/xpra/commit/9fdc7b3d68f795c54890d41989cae0ee58762597)
    * [Python 3.14 parallel build errors](https://github.com/Xpra-org/xpra/commit/0977328ec0cf8b767baedc3a806ccf1b2a0b97b2)
    * [Fedora 42 package list](https://github.com/Xpra-org/xpra/commit/25a6ab33867c4d6e12d0a04e2aad12f56c154086) [with default Python](https://github.com/Xpra-org/xpra/commit/7e18f0353527a5c3c5df59c0ee541531f50a3ed6), workarounds for [dependencies](https://github.com/Xpra-org/xpra/commit/3df6f2b395105e10c6ffb096675877de8961e675)
    * [add Ubuntu Plucky](https://github.com/Xpra-org/xpra/commit/627df9428434dfb443622c5d8e24a2403a59f87c), [remove Ubuntu Lunar](https://github.com/Xpra-org/xpra/commit/beb308a4292444044626c6c525e773a1d316a21c)
    * [PyCUDA 2025.1](https://github.com/Xpra-org/xpra/commit/d4c0df6e55ff5a0315a0c488c50b2db111288000)
    * [Cython 3.0.12](https://github.com/Xpra-org/xpra/commit/0a7f75bdbec97544ef9c2818cd5acfc96ece9898)
    * [`libyuv` 0.1899](https://github.com/Xpra-org/xpra/commit/8487756a59a23162e8b191e602b77e04837dacc9)
    * [`pyu2f` incorrect build dependency](https://github.com/Xpra-org/xpra/commit/fa251355257bac7484a2c04d07f47eb69f4fb1d8)
    * [missing RPM `python3` direct dependency for some Python libraries](https://github.com/Xpra-org/xpra/commit/c97d565504eb54751b95f2cdfa9608bda13641d4)
    * [errors installing `libexec` scripts into a prefix](https://github.com/Xpra-org/xpra/commit/9b9da1e93f9b1f1a95964ee690e4127a004d3d9b)
    * [detect MS Windows version for all codepages](https://github.com/Xpra-org/xpra/commit/40402e0e38e304ea517e7c4982a9810b7a62cfe7)
    * [better compatibility with arm64 MS Windows installer packaging](https://github.com/Xpra-org/xpra/commit/4132e85b1cef77d0b8d1326913e57c1f02c1c2f1)
    * [valid default options for MS Windows arm64 non-light builds](https://github.com/Xpra-org/xpra/commit/92f126459a9c349bd1c3a1e74712d29df7773fdc)
    * [named-pipes shutdown errors](https://github.com/Xpra-org/xpra/commit/f42cee0253b0ccdabdd77dd429baba1facde1420)
    * [don't enable splash unconditionally on non-posix](https://github.com/Xpra-org/xpra/commit/51d82468d1bb8d0e85e452440ca28521091eb44b)
    * [spng codecs missing due to pkg-config changes](https://github.com/Xpra-org/xpra/commit/76f961cc009f410d02afe6b63da2ac1e57ebcc95)
    * [Ubuntu Oracular package name revert](https://github.com/Xpra-org/xpra/commit/5bd5666c2a0415e3fd5bc2104bc655e18799e7f5)
    * [Debian distributions with Python >= 3.13 need `setuptools`](https://github.com/Xpra-org/xpra/commit/952c3e672a4c899582542091c5f2153d050954d5)
    * [`pam_misc` upgrade breaks include path](https://github.com/Xpra-org/xpra/commit/d339be7f51b92afb811c41372571af5f55f74150), [incorrect workaround attempt](https://github.com/Xpra-org/xpra/commit/6ca947d5bb4f23e186573d39b7672fab87828df7) + [fixup](https://github.com/Xpra-org/xpra/commit/b010bff95083bbb4636059c90528b5e0d8c38fe9) + [another](https://github.com/Xpra-org/xpra/commit/07326cc279f590d26c7e083fb8f99d9e1bd91131) [and another](https://github.com/Xpra-org/xpra/commit/54e85a03deafbf23280571c67529c7a5b41a40f3)
    * [don't enable nvidia codecs on riscv64](https://github.com/Xpra-org/xpra/commit/7527112416e0635cd29c06aad302e610ce8dc040)
* New features:
    * [keycloak authentication module](https://github.com/Xpra-org/xpra/commit/da2c6f3d1af401f19090442cf171e61ab744244f)
* Encodings:
    * [`nvenc` context interface mismatch](https://github.com/Xpra-org/xpra/commit/9f3c782230097eab9c50c40e0a5adfa5346184cf)
    * [don't import proxy encoder module unless needed](https://github.com/Xpra-org/xpra/commit/50308fc3378ee122558807a3ee88a1d74f34ba44)
    * [video encoder runtime factor ignored](https://github.com/Xpra-org/xpra/commit/07d1670d87d1703fc9d1883f88966da2b1936552)
    * [cuda context tests cleanup errors](https://github.com/Xpra-org/xpra/commit/b8d7d809d3cf5bc3f8fdbdf4ab49ce9edad9b541)
    * [nvdec cleanup errors](https://github.com/Xpra-org/xpra/commit/9cf2e0de6198c0c5b94f0b5279da179af4e9a006)
    * [avoid cuda warnings when not available](https://github.com/Xpra-org/xpra/commit/2b1eaa693ffd0de5ef67e624400b85088b3d8370)
    * [bgrx output image was cropped](https://github.com/Xpra-org/xpra/commit/c88bc7c14dbd0e43ec07e6d10379ec780bdf64dd) [and blanked out](https://github.com/Xpra-org/xpra/commit/9cc672f12a35aa7b52976ef7615d10d016767b03)
    * [disable GStreamer video codecs on MS Windows (can crash)](https://github.com/Xpra-org/xpra/commit/a0a68c4b1bdab482958a580286a9f5bfd2e319b1)
* Network:
    * [strip comments from ssh host config attributes](https://github.com/Xpra-org/xpra/commit/9e9c997726d190f9ad8f3823ee337e9036ddf21f)
* Major:
    * [integer time overflow](https://github.com/Xpra-org/xpra/commit/cbe5a4d1564eb038c597ccf9efcb5427458d6bb7), [prevent more](https://github.com/Xpra-org/xpra/commit/73ac696d5b7da7c7af31cfeabdec2da4da19b733)
    * [server fails to start when sourcing profile strings](https://github.com/Xpra-org/xpra/commit/696f6ed6b3181f815fc188ed0b6a1a58c8d04bba)
    * [honour ssl options in launcher files](https://github.com/Xpra-org/xpra/commit/080b4baac28dcf9247fe02af9150630c49174bd9)
* Minor:
    * [don't expose full OpenSSL version number by default](https://github.com/Xpra-org/xpra/commit/4fbd891a3d7c5f6370a5859ae5373718d74dadae)
    * [don't expose network interface information by default](https://github.com/Xpra-org/xpra/commit/80d77d1e9294e8b996c22fcca934d685f465e61f)
    * [numpy OpenGL import harness](https://github.com/Xpra-org/xpra/commit/11dae42eda83af2992621020ff6404f79bf69b91)
    * [revert to other client's ssh agent socket on disconnection](https://github.com/Xpra-org/xpra/commit/101619ccee38dc412f77585d269df229076b6dc9)
    * [only re-initialize encodings on update message](https://github.com/Xpra-org/xpra/commit/6434e8ba5116cccdc1a441fa97875decdbf8951a)
    * [environment variable override returned invalid type](https://github.com/Xpra-org/xpra/commit/eb7783f3ce73e21a885e6c4c5b4c48141e54e42c)
    * [error generating QR code URLs](https://github.com/Xpra-org/xpra/commit/e6a5e0a1f71b8ce9cb51ea278c5e9c47caf2c6e0)
    * [window info window not showing](https://github.com/Xpra-org/xpra/commit/e4d67a28c204f911da569ce084ff6326fdfd30f2)
* Cosmetic:
    * [fail faster if Xvfb process terminates](https://github.com/Xpra-org/xpra/commit/05ab07a24ce7c4945fd3bd4fac56913e632a9b74)
    * [show connection step in splash screen progress](https://github.com/Xpra-org/xpra/commit/d0c0bcc00841ee6c34cc1719d5d1c12c3cab0f32)
    * [expose X11 errors](https://github.com/Xpra-org/xpra/commit/68cf81658c3432296eff305c2c5c0fc0d9a92e6f)
    * [Gtk unhelpful deprecation warnings](https://github.com/Xpra-org/xpra/commit/cdee59c489dc128ec9810a3fb9b637adde7a4581)
    * [Rsvg warnings](https://github.com/Xpra-org/xpra/commit/bd6bf6ba6f6b66f40609ece688eabeb189b7bb53)
    * [invalid encoder state reported](https://github.com/Xpra-org/xpra/commit/004416a6fdc1bbeeb4ae4366890234250080151a)
    * [don't use deprecated syntax in documentation example](https://github.com/Xpra-org/xpra/commit/7291a0fae3bce22ce55aee4e45c97bad82877d08)
    * [documentation broken link](https://github.com/Xpra-org/xpra/commit/8a25a78fdf6ffb58b14b085bb239645060656926)
    * [don't log passwords in (unused) login shim](https://github.com/Xpra-org/xpra/commit/2dd9c64045e92c9b3fcb682b810e889576052ae2)
    * [preserve option types for keyboard parameters](https://github.com/Xpra-org/xpra/commit/bc8b0537df649765da524d94af7fdef8d49b3a4a) + [fixup](https://github.com/Xpra-org/xpra/commit/ca32c3d9cdd1252374673770267ead2f75b8505b) and [fix parsing of csv values](https://github.com/Xpra-org/xpra/commit/1fc81d44d57a22d9e44a145f38145b63fa1577b0)
    * [duplicated platform name](https://github.com/Xpra-org/xpra/commit/dac52920ed006d7f6634ae564dd10520e70ecb06) + [fixup](https://github.com/Xpra-org/xpra/commit/4aaf4afde2a5739a4ec20c08d8603e664b79e11f)
    * [silence warnings when parsing newer (>= v6.3) configuration files](https://github.com/Xpra-org/xpra/commit/8d08465e2b25ff2badbcf256904c2cd6cc819332)
    * [cursors should not apply to the headerbar](https://github.com/Xpra-org/xpra/commit/0eaecd0bbd8d35fed6a2560e4f14ec09179676e7)
    * [easier debug logging of key network events](https://github.com/Xpra-org/xpra/commit/8b59dbe0f177da9ad60046dfc621c197876d6622)
    * [warn against using AES in this branch](https://github.com/Xpra-org/xpra/commit/b754c72c73f996422018717063cc96ff332fd534)

## [5.0.12] 2025-01-19
* Platforms, build and packaging:
    * [MSYS2 aarch64 build fix](https://github.com/Xpra-org/xpra/commit/fab8d9f02de9b4ca57d7fa88b8031a2c29a77d91) and [prefix detection](https://github.com/Xpra-org/xpra/commit/8166eee7d2f5e4b00327763627b33987edd5e0c7)
    * [RPM support for per-arch cuda pkgconfig](https://github.com/Xpra-org/xpra/commit/fa614d8672658f26d4094834dda89d5ee2d79038)
    * [`exe` installer standalone step](https://github.com/Xpra-org/xpra/commit/7d0c0c30e3d002f7468ec73f8fac6862b020ca6b)
    * [move default package list for newer build script default](https://github.com/Xpra-org/xpra/commit/dc7e2c74fbdfc584c8a830f258b4608af3a20a8c)
    * [invalid refresh rate detected on some MS Windows configurations](https://github.com/Xpra-org/xpra/commit/fa3b06de8a9d8737e9af5ea89a17b806b2f9fff5)
    * [MS Windows EXE upgrades conflict with left-over files](https://github.com/Xpra-org/xpra/commit/047c6e0d7b66c436e005629a504a2ff188cb1d62)
    * [MS Windows build script support for custom arguments](https://github.com/Xpra-org/xpra/commit/7bf6d970f6b43d3b077182d783aee76b4a8a4e9f)
* SBOM:
    * [minor fixes](https://github.com/Xpra-org/xpra/commit/5cb8451158a7070a3c44c0b7715b135ea17e6683)
    * [record CUDA](https://github.com/Xpra-org/xpra/commit/ecd20b6a0523aa8c3b07192f35ca694a03a30280)
    * [record 'Light' builds](https://github.com/Xpra-org/xpra/commit/bd604bf45db130f9066acef98424edd4bca5b854)
    * [export to JSON](https://github.com/Xpra-org/xpra/commit/558ceb8d6cd9e6a6da830909355ba1f1b356649a)
    * [fallback to `pip` package data](https://github.com/Xpra-org/xpra/commit/19842b615760b0a2ab3e504d4c99c204c421c3f6)
* RHEL 10:
    * [package list](https://github.com/Xpra-org/xpra/commit/8a70cfa92e40bd000692c5b5012a0f5e0d1f8604) + [fixup](https://github.com/Xpra-org/xpra/commit/5efb705aaab52c96096a6d8060253d03336ecd7b)
    * [provide wrapper script for `weston` + `Xwayland`](https://github.com/Xpra-org/xpra/commit/d96cdc84a71f8a6f895cee8a9a6a70872de4ba8a)
    * [use `weston` + `Xwayland` as `xvfb` option](https://github.com/Xpra-org/xpra/commit/023870556484b97f35108fc798f79e6fce42ed08)
    * [pycairo build fix](https://github.com/Xpra-org/xpra/commit/facee938bb3cd4891d3e4e8733fb45172126fc8f)
    * [no `pandoc` or `x264`](https://github.com/Xpra-org/xpra/commit/183f9996cfb8b9cbb6176955dfbf37150cc8e56d) + fixups: [x264](https://github.com/Xpra-org/xpra/commit/e94acc7c0f8fcb8f65deafe506c444eb3d42efce), [docs](https://github.com/Xpra-org/xpra/commit/9b4c93b88ddb0136811de2192d4a74f2e039bf7a)
    * [do build `libfakeXinerama`](https://github.com/Xpra-org/xpra/commit/d479991910311d55f9d81c305d4ff12f33a785ad)
* Major:
    * [`SSL` upgrades discard options](https://github.com/Xpra-org/xpra/commit/b6b396c2188f651f994809177368d0c74e4781bb)
    * [use symlinks to prevent ssh agent forwarding setup errors](https://github.com/Xpra-org/xpra/commit/3805cbdfe02244d6ece591acc642b67f6e57b109)
    * [websocket connection loss with some proxies sending empty payloads](https://github.com/Xpra-org/xpra/commit/9d679b30d940d70e8dbc6458b9ad2e3001f5d3b2)
    * [Network Manager API errors in some environments](https://github.com/Xpra-org/xpra/commit/276f8c0f7ced293504286e651cfdf92ebdab11cf)
    * [keyboard layout group regression](https://github.com/Xpra-org/xpra/commit/8068e18bee6a8d74b87084ead15984e63b5ee855)
* Desktop mode:
    * [better compatibility with some window managers when resizing](https://github.com/Xpra-org/xpra/commit/cf39bb72de8fe53f3404b40c7bcf8c1630ec3e5b)
    * [handle fixed size desktops correctly](https://github.com/Xpra-org/xpra/commit/2a440ae37db998d199e1975eff18861709d11f48)
* Clipboard:
    * [always claim the clipboard selection when updated](https://github.com/Xpra-org/xpra/commit/faf1e5c0a3413783d9c213ed8243732d771defe0)
    * [always update the peer when the owner changes](https://github.com/Xpra-org/xpra/commit/885a52f5ebd27df39f3af41dbf749bb9a153db4a)
    * [remote clipboard option not honoured on some platorms](https://github.com/Xpra-org/xpra/commit/1e093325a00c25c185f105edfc7bcf233923722b)
    * [allow all clipboards by default](https://github.com/Xpra-org/xpra/commit/9c48ccb4e5b08aeaade4c774a708ee51682e2522)
* Encodings:
    * [batch delay increase compounded](https://github.com/Xpra-org/xpra/commit/46cc6bdf4e2763f4f3ca9e6be3df605e1a57d707)
    * [avoid damage storms: switch to full frames earlier](https://github.com/Xpra-org/xpra/commit/f488150bc8ae227f71e4d6b7bbd38371b9db4243)
    * [`rgb` errors at unusual bit depths](https://github.com/Xpra-org/xpra/commit/2b0539dd4292235d30ddd3ac2f985c0a735467b9)
    * [transparency detection with 10-bit per channel windows](https://github.com/Xpra-org/xpra/commit/25b03183a9246a2b9c95f5b110e0a86f5dad0fb5)
    * [use `pillow` encoder for 10-bit per channel pictures](https://github.com/Xpra-org/xpra/commit/8db730382934f53f5dd0ae78278358c577b26231)
    * [pillow encoder fixes](https://github.com/Xpra-org/xpra/commit/3e2d7ad77d328bb5aaab1b9099657ca59e41332b)
    * [missing options when encoding is set to `auto` from the system tray menu](https://github.com/Xpra-org/xpra/commit/0319aaa209300b1aa5725c12fe9c561d32a08f6f)
    * [system tray speed control not available](https://github.com/Xpra-org/xpra/commit/aaf99601c6f2f20bccb226e42e4e19a323e915cf)
* Minor:
    * [toolbox examples do not run on some platforms](https://github.com/Xpra-org/xpra/commit/066b159a986ae5e184b0e3a06592f21f73a2386f)
    * [`quic` connections are safe for authentication](https://github.com/Xpra-org/xpra/commit/0355808d3b33a068ace81a82d51ab4ef9b77251c)
    * [`start-gui` fails if no application is selected](https://github.com/Xpra-org/xpra/commit/7a662155c4546642ccc08b5b1d2662bdc3ec863d)
    * [check for latest version from current branch](https://github.com/Xpra-org/xpra/commit/783d2ca9ae7af299f5ef54a83b27bc0017cf8b1c)
    * [clamp `vrefresh` to a useful range](https://github.com/Xpra-org/xpra/commit/62a958b6255c1f1884cfb1b71b88e2c8a95094a1)
    * [division by zero on MS Windows](https://github.com/Xpra-org/xpra/commit/d873fd54cc6c5d202b3f278c76fe5b28a62dbcd6)
    * [typo in nvjpeg encoder / decoder build switches](https://github.com/Xpra-org/xpra/commit/2726353d0751ee4f8da451149e62a0d9b8973989)
    * [avoid potential remote logging loop](https://github.com/Xpra-org/xpra/commit/d8754afd2e15eee00638c06a5e70ef92135dbb17)
* Cosmetic:
    * [proxy error messages formatting](https://github.com/Xpra-org/xpra/commit/b62ea90467389e7c03b84f4bf474653ade3a6f07)
    * [remove superfluous logging](https://github.com/Xpra-org/xpra/commit/e045e44a643914114924fbbcae96124e3446c72d)
    * [don't log scary warning about missing `numpy_formathandler`](https://github.com/Xpra-org/xpra/commit/3143698c630928f59d20780344e1c35dd4ffcc2a)
    * [unset load-balancer CUDA option is valid](https://github.com/Xpra-org/xpra/commit/d4283a911949a5cbdd7e350bd0f31c516348bc19)
    * [icon glob lookup mismatch](https://github.com/Xpra-org/xpra/commit/de9d565e3f43e21e933f6bf08177f5c076a794c3)
    * [typo](https://github.com/Xpra-org/xpra/commit/ee1dfcc16ef8768517c7202a4fad94e9e029391c)
    * [value in debug logging is incorrect](https://github.com/Xpra-org/xpra/commit/55c63aa2c9bdcc4625065d09052b684ef751dabf)
    * [log spam with rpd connection attempts](https://github.com/Xpra-org/xpra/commit/cde5b9da87f755961d594af339a3aafef3af9336)

## [5.0.11] 2024-11-22
* Platforms, build and packaging:
    * [don't build ffmpeg encoder on MacOS](https://github.com/Xpra-org/xpra/commit/bf2f1a3f4927428da0ae4c5d40e5125c4c8617d0)
    * [RPM builds without nvidia codecs failed](https://github.com/Xpra-org/xpra/commit/eeb6fd4cfb7c9c486b0c5649a993c4dc79099f34)
    * [RPM simplify Fedora feature checks](https://github.com/Xpra-org/xpra/commit/034b0a5c5891595b9cbda687f1fed2c25607e4cb)
    * [unnecessary module import on MacOS](https://github.com/Xpra-org/xpra/commit/6c7e63b93f40bc3a2fc710b82edff80c8450b38d)
    * [match `comtypes` module changes](https://github.com/Xpra-org/xpra/commit/51c589e30159e2d3559e144d8f6e64fd3644b869)
    * [run CI on Ubuntu 22.04 image](https://github.com/Xpra-org/xpra/commit/37cbdc2ca3f6991f792ae40786f84da3109db197)
    * [generate SBOM for MS Windows builds](https://github.com/Xpra-org/xpra/commit/3a060d5adfbedc48b71f8fb5ab7cebc610eeb0a8)
    * [missing SVG loader on MS Windows](https://github.com/Xpra-org/xpra/commit/3e98a4a5bbc510dc12f567776350c67514ecd7c9)
    * [loaders cache not populated](https://github.com/Xpra-org/xpra/commit/9923f1597a4841d70ed710a1fd7152e28a4f4960)
    * [record which repository is targeted](https://github.com/Xpra-org/xpra/commit/ad17c3b1fe6428769d232ea645b1e8849810c698)
    * [support providing build arguments using environment](https://github.com/Xpra-org/xpra/commit/986d88119348db767aaccd008cc145416898fb8d)
    * [syntax errors in the MS Windows build setup script](https://github.com/Xpra-org/xpra/commit/92e6cb9fc0c23ad3696620bdcd63aafabe7eaa55)
    * [aioquic 1.2.0 build fix](https://github.com/Xpra-org/xpra/commit/da8b51531850cd4e584d6e62dd8d8a993e505aa2)
    * [use arch specific pkg-config for cuda, if found](https://github.com/Xpra-org/xpra/commit/eca3def0b05f2b690f32a2bdf2c35865e006734a)
    * [patch pycuda for Python 3.13](https://github.com/Xpra-org/xpra/commit/76716a23a19ad5e3d945db01dafbd33289e3d85a)
    * [pynvml 12.560.30](https://github.com/Xpra-org/xpra/commit/963bfd306d30a422996adbcc67e57ca0df6b240d)
    * [pyuinput 1.0.1](https://github.com/Xpra-org/xpra/commit/2b9d5486692e6f72ee96d35e5fde5a09d8c05073)
    * [don't try to build ffmpeg encoder with ffmpeg >= 7](https://github.com/Xpra-org/xpra/commit/6122a4dd8bf0ae1e8674da47590338e949e12dd1)
    * [install clang++ on Debian distros that need it](https://github.com/Xpra-org/xpra/commit/97f1b03aefd3c39c2714ce8d24b91ad47ff79b1f) [but not on riscv64](https://github.com/Xpra-org/xpra/commit/f33422cd5248d92ba3f58f07da842ec2465e9962)
    * [newer libyuv needed newer patches](https://github.com/Xpra-org/xpra/commit/ada3a90820121f9957bd7406386738649d029fcd)
* Major:
    * [prevent buffer overflows in `libyuv` converter](https://github.com/Xpra-org/xpra/commit/b34f986035b7164860fb762f12351d5d2a2c5ee4)
    * [handle padded video streams (ie: from NVENC)](https://github.com/Xpra-org/xpra/commit/b5da77b7386af6737dad7a6053f86f2899da8a91)
    * [`run_scaled` syntax error](https://github.com/Xpra-org/xpra/commit/75d25ef615b8782f221eeacb3d424f6aabbb9b93)
    * [`xpra top` corrupted output](https://github.com/Xpra-org/xpra/commit/d631793d0c1f8d35593aa51c749af4ac70871c3c), [initialization failure](https://github.com/Xpra-org/xpra/commit/be38d098da0302a37e1ef108ad28d44b97472617)
    * [focus lost](https://github.com/Xpra-org/xpra/commit/2551a32bac64aee8354c4962426e80eb9fe3a298)
    * [keycode mapping for Wayland clients](https://github.com/Xpra-org/xpra/commit/1b7a4ea01a964a0a249c1121d89568b1587852cb)
    * [printing errors on MS Windows](https://github.com/Xpra-org/xpra/commit/bb0bd50d37c98a2e2002ba642a4c3d165b5ac62c)
* Network:
    * [verify ssl certificates can be accessed - not just the parent directory](https://github.com/Xpra-org/xpra/commit/f6e1caf75025a9f9354b587262d1350f7f915944)
    * [automatic re-connection path errors with MS Windows clients](https://github.com/Xpra-org/xpra/commit/6bfd2dc03bf5a6253f389f32525bef4b3bbb255a)
    * [ssl redirection errors](https://github.com/Xpra-org/xpra/commit/4e64fb776f4e14f6929dd1faa2a68202705883e5)
    * [raise maximum number of AES key stretching iterations](https://github.com/Xpra-org/xpra/commit/c6c055490605a85bfb02fbff7ac9c3f8e4867989), [and default](https://github.com/Xpra-org/xpra/commit/a296babb5020f1f78232cb8142005fcb44c8831f)
    * [automatic port assignment error](https://github.com/Xpra-org/xpra/commit/cc6582e6c5a61c6a05107c3fd2f9a11f338683c0)
    * [`vsock` connection errors](https://github.com/Xpra-org/xpra/commit/74cef58753b66b9f24f3252a03b6cbed8e17d4da)
* Minor:
    * [quality and speed options can be used with generic encodings](https://github.com/Xpra-org/xpra/commit/28034bef38b8b675fd802c55643b443669a63991)
    * [support pointer polling](https://github.com/Xpra-org/xpra/commit/8a7df98a6683f3af958df74308090e5734306b75)
    * [version update dialog cannot be closed](https://github.com/Xpra-org/xpra/commit/7643e477bf57dda71e137e73fe51f9ebe7ccbd60)
    * [prevent missing menu data from causing connection errors](https://github.com/Xpra-org/xpra/commit/deab47e10cc95005ca13d13afdc9e0f3e05a7c6e)
    * [redirection context errors should not propagate](https://github.com/Xpra-org/xpra/commit/0011ee06954a71b1a8aab9bd43ff0e0ed46578e4)
    * [the `openh264` home page states that 4k is the encoder limit](https://github.com/Xpra-org/xpra/commit/1f0b5aaf811c2eed631387d6832e17cab5edca16)
* Cosmetic:
    * [silence http timeouts](https://github.com/Xpra-org/xpra/commit/892f8de2b8c50928d30c27889350b46be000e83b)
    * [typo in manpage](https://github.com/Xpra-org/xpra/commit/233c8ddca6ceae90fe59ad326ff20f864c658b83)
    * [remove unused logger](https://github.com/Xpra-org/xpra/commit/a2e14564ee7cf349b408e20b51d9e4f0ca8c2c5e)
    * [handle missing `python-pillow` more gracefully](https://github.com/Xpra-org/xpra/commit/01c2f4ac050173f519a9de1b88ae5e4c67fcd17f)

## [5.0.10] 2024-09-10
* Platforms, build and packaging:
    * [syntax compatibility fix](https://github.com/Xpra-org/xpra/commit/8b56099122a8a8f6f753b97421910de487c30335), [and another one](https://github.com/Xpra-org/xpra/commit/a74a949e90c5fb397c8e6cf590e9fed4aad10de4)
    * [`openssl.cnf` location in MS Windows builds](https://github.com/Xpra-org/xpra/commit/3ad6c8e44438912c5dd9dcba427b17d6b20a463f)
    * [force rebuild of dummy driver RPMs](https://github.com/Xpra-org/xpra/commit/528816af936c95ea9a238507bd6a9f371b3baa84)
    * [Fedora can build html documentation again](https://github.com/Xpra-org/xpra/commit/4533efa1ffe7cc0d52cc4063b9b1da3a3478308a)
    * [always build the latest dummy DEB](https://github.com/Xpra-org/xpra/commit/1f7f9e3a8b3418e87b89e5c863a92b058f2a6baf)
    * [MS Windows multi-page printing](https://github.com/Xpra-org/xpra/commit/f3c0e92d3b5b85b7c05d898ad51ed7d24af6ece3)
    * [run CI builds with Python 3.6 and 3.12](https://github.com/Xpra-org/xpra/commit/4af53ffc9c20d5afd90e3bc8e4e14f0be4bbbe8b), [this requires Ubuntu 20.04](https://github.com/Xpra-org/xpra/commit/6ed0f4fce7833fb4a45c0960ce3c24bfe8d84385)
    * [remove outdated numpy workaround](https://github.com/Xpra-org/xpra/commit/a2940534da564578ed7a53fb7e4af92b06ca1978)
    * [libyuv 0.1878](https://github.com/Xpra-org/xpra/commit/eedb55fdcd0d88cccdc30970b9287b090fe82bef)
    * [nasm 2.16.03](https://github.com/Xpra-org/xpra/commit/73ef29ca1077697d7dca47a22d4eb547c5db95fb)
    * [cython 3.0.11](https://github.com/Xpra-org/xpra/commit/468018ed39989fdfc6c87263681c1bb6dfd30051)
    * [aioquic 1.2.0](https://github.com/Xpra-org/xpra/commit/8142aee9b2d6ed713f0b003b21334bab0e8bf802)
    * [pynvml 12.555.43](https://github.com/Xpra-org/xpra/commit/e3115ed747986edbcea4f26300b65854ebacefe5)
    * [pycuda 2024.1.2](https://github.com/Xpra-org/xpra/commit/73767cd45819f621f6e0308ae5bde67191d7cd93)
    * [pycuda RPMs to link against the system boost library](https://github.com/Xpra-org/xpra/commit/313092fa342f66d79ace1b4be552caead2a38b1b), [but not on RHEL 8](https://github.com/Xpra-org/xpra/commit/3f5325acedc0cb917bfb5ef53c22d664ade83803)
    * [build fix for ffmpeg v7 decoder and csc module](https://github.com/Xpra-org/xpra/commit/db493b80c224c2da3de539ea8d5f4615090bcf8d)
    * [build CUDA kernels with clang++ instead of gcc >= 14](https://github.com/Xpra-org/xpra/commit/3a6be55fed30528ce4753b26ec598596007c17f5)
    * [don't ship any Qt components in this branch](https://github.com/Xpra-org/xpra/commit/c595576cabdc33d45061cb92cf65c8c342559ef2)
    * [skip `xauth` setup on MS Windows servers](https://github.com/Xpra-org/xpra/commit/ad335412c4164293823158284794109ecb3fc70f)
* Major:
    * [system tray docking causing server crashes](https://github.com/Xpra-org/xpra/commit/010c091fc4da583d8ec6a32e793467d039084724) [+ fixup](https://github.com/Xpra-org/xpra/commit/141a82a33811b061c544310b67aaa4468eb87ca2)
    * [MS Windows PDF printing crash](https://github.com/Xpra-org/xpra/commit/57b88bc7703a6aebb619ef93809ff7e05d52107b), [library mismatch](https://github.com/Xpra-org/xpra/commit/89377450c9b728366d18208f775cc3419d712b39)
    * [honour `ssh` option when re-connecting](https://github.com/Xpra-org/xpra/commit/45bad59e6255f03087b8dbd51dfd2380472f6f20)
    * [missing http headers caused html5 client caching](https://github.com/Xpra-org/xpra/commit/bb8db97afcbd79ca8924728a674736026201d80f)
    * [mDNS browser handling for binary `text` records from zeroconf](https://github.com/Xpra-org/xpra/commit/14bd95980ce63e08aa6f2532b0a495f541caa01b)
    * [`sync-xvfb`: always free images with an error context](https://github.com/Xpra-org/xpra/commit/85547dac5f0d7fabd361db6d84964c27cba5b6bc)
    * [better compatibility with all builds of python cryptography](https://github.com/Xpra-org/xpra/commit/c91372a566ce46b82e1f406eba5a10ce0b092fb5)
    * [uninitialized pixels when resizing windows](https://github.com/Xpra-org/xpra/commit/c90eee5e235e5b8e288d3ecef5169319e0c28dde)
    * [window border offset with non-opengl renderer](https://github.com/Xpra-org/xpra/commit/bfb21a569858b849b7d752cdeef677c81326c817)
    * [client errors out with window forwarding disabled](https://github.com/Xpra-org/xpra/commit/c62bddc5ad170ca4a2bc7de121c969dce5e65349), [remove more assumptions](https://github.com/Xpra-org/xpra/commit/0541065690c0b52fcc41617d33469bf85a95224e)
    * [xshape client errors with desktop scaling](https://github.com/Xpra-org/xpra/commit/674103206ed64eeae92d8d232358472776647c9b)
    * [xshape windows should still honour the window border](https://github.com/Xpra-org/xpra/commit/e3c659fdf4e06190bc0c97126044a9c1d7cc8ddd)
    * [expose all clipboard targets](https://github.com/Xpra-org/xpra/commit/61ecf3f743c141937844b7eb6f226e6924d3d1aa)
    * [clipboard `INCR` transfers get stuck](https://github.com/Xpra-org/xpra/commit/f51f86a747690fe68f628b7cd72a1513f835607a)
    * [`scroll` paint corruption](https://github.com/Xpra-org/xpra/commit/ae957f2ff9808c9d5570a6b56e21b6e29483e610)
    * [connection drops when downscaling](https://github.com/Xpra-org/xpra/commit/3c66507b31f80eddbeb4ec2bfb66e5da709a4bd4)
    * [authentication aborted due to encryption not detected](https://github.com/Xpra-org/xpra/commit/557efe2514323c647ac2d4a49283dd8e34fc1475)
    * [always set a default initial resolution](https://github.com/Xpra-org/xpra/commit/a5edfc628ed02837faf6e337a167ae02ab925ec5)
    * [honour the initial resolution, even if resizing is disabled](https://github.com/Xpra-org/xpra/commit/1973b37e38f00b22d591445e19ce84b1052aef62)
    * [failure to add new virtual monitors](https://github.com/Xpra-org/xpra/commit/3dd7abcb5732288a421f52623692220883366d2a)
    * [http directory listing](https://github.com/Xpra-org/xpra/commit/3aa22cfa636f21ba079e352b81448d675174d59a) + [handler errors](https://github.com/Xpra-org/xpra/commit/ea6894996a3315311187eceffb1298c42bf904fa)
    * [avoid _Directory listing forbidden_ error](https://github.com/Xpra-org/xpra/commit/309a7c60d6df86f94bf842d93224cabfca0e5fa0)
* Encodings:
    * [`mmap` race condition](https://github.com/Xpra-org/xpra/commit/85e5a753aa96999d8160d71bff094f682ae3fc74)
    * [validate openh264 colorspace](https://github.com/Xpra-org/xpra/commit/0be7faef9ee503efabcd6d925ded8259243e4ac9)
    * [test used potentially invalid colorspace](https://github.com/Xpra-org/xpra/commit/d4883187a0c1497b0ece3330a6864f1b67d1a217)
    * avoid [slow modules](https://github.com/Xpra-org/xpra/commit/7a16475b73ebd8398e3c1b44561647a9d7877933) and [slow encoders](https://github.com/Xpra-org/xpra/commit/38a7b3daaa6b908d7faf93ab2fa31eed3cabc104)
    * [reduce how often quality swings cause scaling changes](https://github.com/Xpra-org/xpra/commit/7951a696e3afb79cd8b60394561eebaf379453b4)
    * [stick to the same video scaling value longer](https://github.com/Xpra-org/xpra/commit/aaf22afec492240dae512230aa5fe88c73546c51)
    * [sub-optimal non-scroll areas](https://github.com/Xpra-org/xpra/commit/3b90fc10cd945ee875bda8fc66497991d6fb01ef)
    * [prettier sampling filter when downscaling](https://github.com/Xpra-org/xpra/commit/5b2c89d53d9c9df119f860209e2c637140989ae1)
    * [nvenc causing decoding errors](https://github.com/Xpra-org/xpra/commit/9d7f74bc6b6d30cd8ffde66451189da42c1fd493)
    * workaround nvenc padded frames: [openh264 decoder](https://github.com/Xpra-org/xpra/commit/124baa8f3f061d81b5d71cb01bd1ee0dd56a0fef) and [ffmpeg decoder](https://github.com/Xpra-org/xpra/commit/9cb2a66791773f7c06ac961990a9466c8d2b56ca)
* Keyboard:
    * [`keyboard-sync` switch](https://github.com/Xpra-org/xpra/commit/404dc1c177ad292bdaca9ffabbf8bb8a709bd947) [not honoured](https://github.com/Xpra-org/xpra/commit/4823b24778329cd9718730ea515dbe72b8c607f2) [and not sent](https://github.com/Xpra-org/xpra/commit/55809937f4cd3aad0c0ba7b04d75377f15dcedc9)
    * [ignore MS Windows keyboard layouts without a valid X11 layout name](https://github.com/Xpra-org/xpra/commit/3eca141e0027e93ea1150a5a5939fc63425d9aaf)
    * [try harder to identify the key event string](https://github.com/Xpra-org/xpra/commit/01b36a92c1d2113c3897166c12bfc1177e4bdc55)
    * [don't show duplicate keyboard layout names](https://github.com/Xpra-org/xpra/commit/07d51f73ea08188b728633da745ea29b5285bb77)
    * [try harder to find a matching key by name](https://github.com/Xpra-org/xpra/commit/f5b83a7d8b19d50f161ecb5d51d44d1e8a4babfc) [try lowercase if needed](https://github.com/Xpra-org/xpra/commit/7c9be1a19755a96c476db74c8b176accf554caa5), [use default modifiers if that's all we've got](https://github.com/Xpra-org/xpra/commit/ef9e2839f494de28353b5aeb6fa01dd63703b582)
* Minor:
    * [remove enum prefix with older Python versions](https://github.com/Xpra-org/xpra/commit/8eabd33b578aed9670c1cef62a24e2dc73370b79)
    * [ssl path checks](https://github.com/Xpra-org/xpra/commit/e29d360cf5d09d1909c7556eca6bdaeadbb5d48a)
    * [RFB connections cannot be upgraded to `http` or `ws`](https://github.com/Xpra-org/xpra/commit/d91d34fb8b1303bbebbfbff733e35fed1ec6fb0a)
    * [make it possible to skip NM api](https://github.com/Xpra-org/xpra/commit/560e25100dafdf4c18caef559539db4510f4b997)
    * [expose QUIC sockets via mDNS](https://github.com/Xpra-org/xpra/commit/c58425cd5512a669da487414483f045943876f27)
    * [only enable gtk error context with x11 Gdk backend](https://github.com/Xpra-org/xpra/commit/161acb245b65e71dae6f179bcbfe0ef8ced230d2)
    * [handle empty ibus daemon command](https://github.com/Xpra-org/xpra/commit/12289c125af7caa58acac01a6b484a6be6fdac0c)
    * [handle invalid dbus-launch command](https://github.com/Xpra-org/xpra/commit/1c7433556d05175d5e43b85dfdcfb88501aab4ca)
    * [system tray setup failures with non-composited screens, ie: 8-bit displays](https://github.com/Xpra-org/xpra/commit/350bd4ac1f639814a0f9d384687394cca366bfdb)
    * [map missing modifiers using defaults](https://github.com/Xpra-org/xpra/commit/905cf2e5ca61e6504ba1cfb0429f659cd6c4842e)
    * [don't setup ssh agent dispatch when ssh is disabled](https://github.com/Xpra-org/xpra/commit/ab61a462d79c9aa0dbda310ef9f561c856bece82)
    * [request mode failures](https://github.com/Xpra-org/xpra/commit/afacb052499549b5ea088cfe95d1bd0321c93ae5)
    * [proxy servers should respond to `id` requests](https://github.com/Xpra-org/xpra/commit/3de103258e8d1a6d297427adf92a6f1ff5763fb7)
    * [system tray menu encoding options don't stick](https://github.com/Xpra-org/xpra/commit/ffe9a6bf8a8abd0c266c137f2abd47ddc8132c06)
* Cosmetic:
    * [errors when connections are closed as we process them](https://github.com/Xpra-org/xpra/commit/4d4ba9a078e91af86cd61b12b5021504a5e75ac2)
    * [try to prevent ATK warnings](https://github.com/Xpra-org/xpra/commit/440a182dbaaf1db0af81ab1b33d05bc454a726a0)
    * [validate application's opaque-region](https://github.com/Xpra-org/xpra/commit/6749cc91f8853ee03e406d6c0cec763c61d13274)
    * [slow CI test times out](https://github.com/Xpra-org/xpra/commit/6dff61f8dba6a1b5f9a59c0cd761cfe9674d5f14), [ignore it](https://github.com/Xpra-org/xpra/commit/0e0c24e679a21f0a63cf727fab6175ab6f5b1cc3)
    * only import modules actually needed: [notifications](https://github.com/Xpra-org/xpra/commit/ac5c314750104b879c5d088dd837ce21d14f1b73), [windows](https://github.com/Xpra-org/xpra/commit/7cb5f913131ccf8ac35d1dc42da5b4498060ebfe), [mmap](https://github.com/Xpra-org/xpra/commit/e0a873ccddcc519196d842f44c70dc4908e1f8d2)
    * [`desktop-scaling=no` parsing warnings](https://github.com/Xpra-org/xpra/commit/fb2f05cf9fba4919ede17831f125612b963474bb)
    * [log `ssl` error just once per socket](https://github.com/Xpra-org/xpra/commit/a409b1bbebece4d86dfe04fdd54c9b7f385fc1a9)
    * [OpenSSH documentation misplaced](https://github.com/Xpra-org/xpra/commit/b074848ada873561dd975238cfeb1ed5cf81ba93)
    * [we do have tests](https://github.com/Xpra-org/xpra/commit/8af9bb37c22f0b696b312c76801ec1b5dc597a74)
    * [incorrect exception debug message](https://github.com/Xpra-org/xpra/commit/8802efbbe28c1a445202f98a904d7210ac853c7c) and [format](https://github.com/Xpra-org/xpra/commit/544a11020a7e345b5eb08fdd5ec627cadba8fc44)
    * [paramiko looks unmaintained](https://github.com/Xpra-org/xpra/commit/253433ddc4e902dbb3b99d49b34148bba70975bd)
    * [AES modes and keydata safety documentation](https://github.com/Xpra-org/xpra/commit/c299b0100865b763284403dce83d496eb76bbeb6)
    * [missing line continuation backslash in example](https://github.com/Xpra-org/xpra/commit/e95b0c8d551ffe85c7644b3d1055d0410086fbfe)
    * [missing quote](https://github.com/Xpra-org/xpra/commit/b88e1667033398ebad55639b10e448a22b08648e)
    * [log opengl probe command](https://github.com/Xpra-org/xpra/commit/675bf35b7f25ac3ec4d5ccd83c0920bba4c9d935)
    * [clarify display name message](https://github.com/Xpra-org/xpra/commit/28f3c30cb10528a91e14b0961b98b1ac2eb47851)
    * [support the same resolution aliases as newer versions](https://github.com/Xpra-org/xpra/commit/f2c3f6bb182a0007a255a0f52fa9ce55886147a5)
    * [log randr error code](https://github.com/Xpra-org/xpra/commit/1ec9ff7752d139a2477fcbe4ab219c9507658eea)
    * [X11 client messages warnings](https://github.com/Xpra-org/xpra/commit/f267241ff07bcb86df10e5ebec19582968626dd0)
    * [avoid 'none' values warnings with video options](https://github.com/Xpra-org/xpra/commit/8eed3948a0ac4f14ffd28a8a1b1baef2047af9be)


## [5.0.9] 2023-06-18
* Encodings:
    * [video encoding errors causing missed screen updates](https://github.com/Xpra-org/xpra/commit/188e9903754e1abc8cd86ecd65bf9427000e7012)
    * [drop alpha if requested](https://github.com/Xpra-org/xpra/commit/6e1934575cabc412782616704bb4ee24b5f36930) and [for video encoders](https://github.com/Xpra-org/xpra/commit/3cbdccbcdd9be7fdf6eabb67b322e612852f108c)
    * [`konsole` is a text application](https://github.com/Xpra-org/xpra/commit/6c46f648ed923615de08385aa4b7e900ad4357dc)
    * [smarter auto refresh encoding selection](https://github.com/Xpra-org/xpra/commit/6f138036414a404bf1782d5554009a038dd6feab)
    * [X264 warning `intra-refresh is not compatible with open-gop`](https://github.com/Xpra-org/xpra/commit/0c8153330e081b1ea894a73529339e052ace5c70)
    * [openh264 decoder self test](https://github.com/Xpra-org/xpra/commit/cd6104331b079714974fe42f50b59abcccb4bd89)
    * [Pillow 10 supports memoryview buffers](https://github.com/Xpra-org/xpra/commit/534c674c920130036e23af8f3ccd029e443d572e)
* Platforms, build and packaging:
    * [arm64 and riscv builds can timeout adding build info](https://github.com/Xpra-org/xpra/commit/85ee52e738a75ab63749c0b986bf7702cf135c5d), [and generating the documentation](https://github.com/Xpra-org/xpra/commit/a6c9c98665d9ad384729a0eb8f74d77a62ff4771)
    * [saner source information defaults](https://github.com/Xpra-org/xpra/commit/79b7484c6f50275f48a3195385d80be918e2aa18)
    * [more simple / reliable OpenGL pixel format attributes on MacOS](https://github.com/Xpra-org/xpra/commit/d95bcdb01d13ee0e363b70f281113ec88b1fadca)
    * [MS Windows usernames should also be using strings](https://github.com/Xpra-org/xpra/commit/6a14cedcaf528d106ccc3d9e80db2f900a4ffa93)
    * [Cython compilation warnings](https://github.com/Xpra-org/xpra/commit/dfd6fea4f3099a3894f93c32c0cfb5904e96ccc5)
    * [CI: build test with Python 3.6 and 3.12](https://github.com/Xpra-org/xpra/commit/1101463901b4db5f2d13b15b8a0b6a52705dbd9a)
    * [missing explicit `cairo` dependency](https://github.com/Xpra-org/xpra/commit/21bc5d847965ff00d548af8d8fb4db90efa53ea0)
    * [RPM revision number missing](https://github.com/Xpra-org/xpra/commit/92247353d4a32b99aab49aa9e499cb29a74beb5a)
* Major:
    * [handle downscaled video correctly without OpenGL](https://github.com/Xpra-org/xpra/commit/e59d1c5f28c06b295bd28eca1ccf728d4ce06a15)
    * [Gtk crashes on exit](https://github.com/Xpra-org/xpra/commit/5032b0144a68e6dadd6f18a095e48c0e8891c4ef)
    * [OpenGL check failures on X11](https://github.com/Xpra-org/xpra/commit/2cb40fa38a7be95431abbe55d784767e52f6ef60)
    * [`OpenGL` check failures on MS Windows when executed from GUI tools](https://github.com/Xpra-org/xpra/commit/72096d0a4b89e9371751d7e07c7be311c8ebf241)
    * [sync-xvfb not honoured](https://github.com/Xpra-org/xpra/commit/fe6b7ea6e0c891ba37844b72bccd71cb48575356)
    * [replace dead ssh agent symlinks](https://github.com/Xpra-org/xpra/commit/37842c6b4d39185385a55df3f34cab4cfd444b0f)
    * [validate http request hostname before sending it back](https://github.com/Xpra-org/xpra/commit/2157a0d12aef852e08d3a75da19a54d510568ee6)
    * [guess content type from commands](https://github.com/Xpra-org/xpra/commit/e1159b5a7b9bf6a25a694646c5b349612bddaba8)
    * [ssh channel pollution](https://github.com/Xpra-org/xpra/commit/14efe7164d555e8bb6255a91454f17b829a43615)
    * [incorrect client exit code with Python 3.10 and earlier](https://github.com/Xpra-org/xpra/commit/5d8a6f7e78eb7125583049a1cd2a3958fa5193c8), [don't convert enums to strings](https://github.com/Xpra-org/xpra/commit/7a9d8f745b7cf566f7fc62521a2424de000d2e9b), [correct matching type hints](https://github.com/Xpra-org/xpra/commit/523d8b1b4a6315f4de10e292fa5bad1c3314dfef)
    * [libyuv converter cannot scale `YUV444P`](https://github.com/Xpra-org/xpra/commit/2623ca48ef3d2314c0afef8fae957e07be889420)
    * [ffmpeg decoder can accept images with dimensions rounded down to a multiple of 2](https://github.com/Xpra-org/xpra/commit/f2ab789f2c623b93f01bb692982125a472181097), [same for swscale](https://github.com/Xpra-org/xpra/commit/ebed4b2b3541641944615e0b61cbbd91bcfdc697)
    * [audio source plugins not found](https://github.com/Xpra-org/xpra/commit/35e8a5c27136294087bd62c6b90fd81128866237)
    * [client startup failures caused by `dbus`](https://github.com/Xpra-org/xpra/commit/160032c06d5f3857986462f80a7007ce7bb117b5)
    * [updated `run_scaled` script](https://github.com/Xpra-org/xpra/commit/d7643c8252bbe7d7d5053323d23d70f1cd5b1706)
    * [use the dynamic speed and quality assigned for video encoders](https://github.com/Xpra-org/xpra/commit/3d4f05939feb82e27c50725f7039c8f8d536407f)
    * [proxy compression broken](https://github.com/Xpra-org/xpra/commit/7138c22ac0b530e66c67e29753f213b65a7dd5dd)
* Minor:
    * [fix parsing of scaling values as percentages](https://github.com/Xpra-org/xpra/commit/848d1658f2f4eb1bef57312736166e3f438fdca9)
    * [fix ssl unit test](https://github.com/Xpra-org/xpra/commit/0a03faadd843450c158df80e7a53729432d1e102), [use SSL specific error codes](https://github.com/Xpra-org/xpra/commit/e52882a6ac2cd3cef3067bb89a227feb59e6fa31)
    * [case-insensitive window role matching](https://github.com/Xpra-org/xpra/commit/e14e3509be23bdfcd2df9b1779a0fa888e9f1d11)
    * [splash screen communication errors due to unexpected characters](https://github.com/Xpra-org/xpra/commit/c8c460db288bb41678bd1e69f5447a0c06f18987)
    * [splash screen can exit cleanly](https://github.com/Xpra-org/xpra/commit/7c9a4748b28a5f422748d9c6264d79d7400cd922)
    * [standlone bug report tool cannot exit cleanly](https://github.com/Xpra-org/xpra/commit/80aabb353aae2c6f1a7e8de35664fead590279cd)
    * [never try to start a display in `proxy` or `shadow` modes](https://github.com/Xpra-org/xpra/commit/688c09c7e37cbb980ca2abf46df7832b176099b7)
    * [do verify that the display is available in `monitor` mode](https://github.com/Xpra-org/xpra/commit/a4a63223409e5a3de2f8eac2f55000e26dec5e9a)
    * [prevent audio DoS in the future](https://github.com/Xpra-org/xpra/commit/c4a88d406aa5fe9c43e6af4059284f434c26139d)
    * [help video decodes with colorspace metadata](https://github.com/Xpra-org/xpra/commit/288a2a5bd8def111efa72eed29eaa24763de3286)
    * [handle decoding of full-range YUV](https://github.com/Xpra-org/xpra/commit/8427da4d6219d74ec7fe075ffbb9feb6949972f8)
    * [`sync-xvfb` requires cairo](https://github.com/Xpra-org/xpra/commit/20ef5ce0f29cb839d428d78c759c35f80b46af8e)
    * [blacklist `llvmpipe` software OpenGL renderer](https://github.com/Xpra-org/xpra/commit/1055dc14b112e5907e09fa5bea34894a261a3139) [but probe server opengl properties anyway](https://github.com/Xpra-org/xpra/commit/b7beadf2ee32198719145463839166fb8e30a106)
    * [allow printing with more socket authentication modules](https://github.com/Xpra-org/xpra/commit/0f73968a69d2a1867635c48d6eb68bf949981775)
    * [map Visual Studio Code to `text`](https://github.com/Xpra-org/xpra/commit/431eca8468dc41c892c21840972ae81d2327dd21)
    * [isolate failures to show or hide a window](https://github.com/Xpra-org/xpra/commit/9087d1bc684a0a6da4a40206d53fe5497acc22c0)
    * [bump openh264 bitstream level](https://github.com/Xpra-org/xpra/commit/16278362c0a417cc4df810b41c738f9bdeab8654)
    * [only reparent windows if needed](https://github.com/Xpra-org/xpra/commit/0356c81c1529c139532f8177f8070afa0d453c29) [but always send `ConfigureNotify`](https://github.com/Xpra-org/xpra/commit/91f1a0b03440c291f53eee836d599931dd06dc60)
    * [full self-tests for `jpeg` decoder](https://github.com/Xpra-org/xpra/commit/df2c2e77f76d0924962b025c72269f97f3727664)
    * [openh264 encoder should set the frame number](https://github.com/Xpra-org/xpra/commit/96fdb7ca2252acd8023ddf0dfaea3c869c9a3aea)
* Cosmetic:
    * [don't spam the logs](https://github.com/Xpra-org/xpra/commit/8e7433178007a82d99eca047894c8a8e1d6bec8a) [because of a `pyxdg` bug](https://github.com/Xpra-org/xpra/commit/720c79b545fea021b5c063db485d9c496b715d5e)
    * [clearer audio error message](https://github.com/Xpra-org/xpra/commit/7adc99fa9143d60e0c8cd7886eb7bdc576373db1)
    * [clearer ssh error message](https://github.com/Xpra-org/xpra/commit/83750ca62606878a01303257b87119ac4dca62ab)
    * [use a consistent shebang](https://github.com/Xpra-org/xpra/commit/93ccf524ea43c3fa3cc2355a109e87e8eb4c35e1)
    * [file upload deprecation warnings](https://github.com/Xpra-org/xpra/commit/f1b44902bbc1e44436fe7988f279f3da89c045c8)
    * [fail fast when testing decoders with junk data](https://github.com/Xpra-org/xpra/commit/cb7a7f1914aa8fceec960a17ba5816980c1d5636)
    * [documentation dead link](https://github.com/Xpra-org/xpra/commit/c3d3abb81127fb979c6f1293e37b9e924f1dc1c6)
    * [make version checks more robust](https://github.com/Xpra-org/xpra/commit/e1e409e579cc89f77a8a32d0ec9471aec272ff55)
    * [skip warning about missing amf gstreamer elements](https://github.com/Xpra-org/xpra/commit/5bc11fc6d4498651aefebf3926c28f1907daa92a)
    * [docstring: server configuration file applies to all servers](https://github.com/Xpra-org/xpra/commit/2a9207c5c3b1d9a654af12c90e414dbbec29300f)
    * [remove X11 keyword from desktop files](https://github.com/Xpra-org/xpra/commit/6ddcecafa00814f87350e47baa8e9ef1410151c5)
    * potential future issues: [variable name shadowing](https://github.com/Xpra-org/xpra/commit/c92dbbd92cfee64d2c29e7d0503ea6b2fa9a6603), [memoryview handling](https://github.com/Xpra-org/xpra/commit/c1e5c05803aedeba2b2b517b2f1fa07bf668c046), [strict type](https://github.com/Xpra-org/xpra/commit/add853dee27ed16d7d70c6a5309d1e921997c8a4)
    * [unused statements](https://github.com/Xpra-org/xpra/commit/4808053c37943048fe572233591de48ec59c8349)
    * [linter warning and consistency](https://github.com/Xpra-org/xpra/commit/717cc581f75f5960007619a6aa99defea7bfc8a1), [consistent return value](https://github.com/Xpra-org/xpra/commit/65f8e5d1ba9e5100e2531ffdb9f6576ea89c8a58)
    * [ignore 'noabstract' v6 bind option](https://github.com/Xpra-org/xpra/commit/72eb7a1861377fc93a163b820723b6f06555890d) + [fixup](https://github.com/Xpra-org/xpra/commit/2dc836e20c1dfba319bd5a2e5538ffbcc25ec667)
    * fix unit tests: [enable previously broken tests](https://github.com/Xpra-org/xpra/commit/d6b576a71f2de3041173302ff72d316e44dd92dc), [faulty backport](https://github.com/Xpra-org/xpra/commit/4c3de0c84e085fe57af06895c93e811332035f3c)
    * [downgrade Wayland warning](https://github.com/Xpra-org/xpra/commit/8467801befdc8ab8d747930a89f2c2488cf24291)
    * [explicit return statement](https://github.com/Xpra-org/xpra/commit/bd0b1f0c072853e1df6457fcb9a3450d0766dc84)
    * [warn users about deprecated syntax](https://github.com/Xpra-org/xpra/commit/4a1aaf1d64a924d9e67fe199b52715c87b8dc719)
    * [discord link had expired](https://github.com/Xpra-org/xpra/commit/f7557893fad97892a49d6fe4b727dd21a1883c36)
    * [codec self tests](https://github.com/Xpra-org/xpra/commit/cc759a64d8168796ccf1f8e755bb15829cabb5fb), [skip tests without sample data](https://github.com/Xpra-org/xpra/commit/08bb25365dd7c476d60b803a514a2d07724a4df6)
    * [pam authentication error messages](https://github.com/Xpra-org/xpra/commit/138f934a72758292bda5fc5230e5625dcdf0af1b), [twice](https://github.com/Xpra-org/xpra/commit/10c6be61a9965c2d1de30cdab61f7bb0dd241240)
    * [prevent future MacOS Gdk Pixbuf path errors](https://github.com/Xpra-org/xpra/commit/8ab8168732076f40c1a686462b2fa82969cb0b3b)
    * [log full details with all threaded initialization errors](https://github.com/Xpra-org/xpra/commit/4448bb0643c4b5aeea9f01533aa2a68202880c55)
    * [match function signature](https://github.com/Xpra-org/xpra/commit/534aec50b9d8b3646f2e4701983bc9b0a2a2895a)


## [5.0.8] 2024-04-03
* Platforms, build and packaging:
    * [MS Windows 'Light' builds](https://github.com/Xpra-org/xpra/issues/4100)
    * [compatibility with multiple "Windows Kits" locations](https://github.com/Xpra-org/xpra/commit/0fed808d376bcf441140609f5d73ac8069566a91)
    * [typo in MacOS bundle file](https://github.com/Xpra-org/xpra/commit/526b6fba3ac3398f810a400a78a5dae1f7df27a2)
    * [force include all brotli dylibs in MacOS builds](https://github.com/Xpra-org/xpra/commit/8a245ebb28ab6132e2c16b049ca35f5738521ab2)
    * [missing 'bcrypt' module](https://github.com/Xpra-org/xpra/commit/5dea9ba3ba5be1de4451b7d4835427e0e3621ad7)
    * [spng encoder build switch not honoured](https://github.com/Xpra-org/xpra/commit/d491e1689c2fc4c2cdcb67d9e9e6f996e0d8cc3d)
    * [Cython 3.0.9](https://github.com/Xpra-org/xpra/commit/6469e52b2ecf37c8a22c4bf0906e20b5e82f8ea9)
    * [aioquic 1.0.0](https://github.com/Xpra-org/xpra/commit/12ba4849a47f0c1f6b5f801126bc83b1c14dc2ef)
    * [include `pynvml` in MS Windows full builds](https://github.com/Xpra-org/xpra/commit/c4760301dd95939af3ea316f2f4b966cf83ab743)
    * [force include `zeroconf` in MS Windows builds](https://github.com/Xpra-org/xpra/commit/b50194dbabe6fd52c58f89963cbcd75b7386966a)
    * [MS Windows builds not waiting for input to close](https://github.com/Xpra-org/xpra/commit/cc0fc8b9cdeb8c897bf648554f13de0ff6d8d17b)
    * [MS Windows tools fail to run](https://github.com/Xpra-org/xpra/commit/1a05229c2001aa4b0cbdafd642e9b63d8b92196e) [due to incomplete environment](https://github.com/Xpra-org/xpra/commit/f6cd59c08b083b5a6189c09a3546f2dfc6354054) [and errors](https://github.com/Xpra-org/xpra/commit/2fb0e13fbb1cefcdee6e265f962eea7c20af85db)
    * [build info cannot be parsed](https://github.com/Xpra-org/xpra/commit/0ba4c924cd0d54dfb6db06f574bd48b91f46aa8b)
    * [debug builds on MS Windows](https://github.com/Xpra-org/xpra/commit/8d3b4edb7e3481bab3aeb6530604d02b9a7ba24f)
* Major:
    * [missing X11 clipboard events](https://github.com/Xpra-org/xpra/commit/5d07825aae44d7d7055ac4fbf44727c8e4c65c8b)
    * [OpenGL cleanup from correct context](https://github.com/Xpra-org/xpra/commit/8e9c4fdb755f7108af83db408540e469989911c1)
    * [nvfbc module loading errors](https://github.com/Xpra-org/xpra/commit/98d34bef02483fb878c813f6f1f9defa8df026c3)
    * [ensure NV12 streams can be decoded properly](https://github.com/Xpra-org/xpra/commit/79803454439839657025dfb7a090ec5426999443)
    * [client chooses the fastest colorspace conversion option](https://github.com/Xpra-org/xpra/commit/635d0f0fb6bc4a93a228aec4698c751380625de9)
    * [use libyuv to convert video to rgb when rendering without OpenGL](https://github.com/Xpra-org/xpra/commit/246685f1c0b6ee23c63eb90701da8e0e94afaeb4)
    * [`xpra top` hanging on start](https://github.com/Xpra-org/xpra/commit/2be7c41fdf44b4320960fa0450911e8a60028862)
    * [network manager unexpected datatype](https://github.com/Xpra-org/xpra/commit/d609f26301b8cd7264ab1b05d6ec1e5c192f31e1)
    * [disable ssl auto upgrades](https://github.com/Xpra-org/xpra/commit/32f62dcdffee2013ce9db9c7746da46ea7239567)
    * [freedesktop portal / remotedesktop should not use X11](https://github.com/Xpra-org/xpra/commit/5992663d24cbf650336c9b8560117abe0ae20dca)
    * password authentication issues with MS Windows and MacOS client: [dialog hangs](https://github.com/Xpra-org/xpra/commit/3698385172b03a8a56d4f95901d00728502d1d20), [client terminates](https://github.com/Xpra-org/xpra/commit/7bb55a06a18ef92c24fabe83a15e995fd5ea2438)
    * [mmap compatibility fix for older clients](https://github.com/Xpra-org/xpra/commit/e968d7f66c3065e47bd0ab87655a6d35202c553c)
    * [mmap client token errors should not be fatal](https://github.com/Xpra-org/xpra/commit/8ef274e97c3532d37948279c98eefadf173b0f2a)
    * [proxy draw passthrough stripping of unused alpha channels](https://github.com/Xpra-org/xpra/commit/7514d88e057b74e8f1ccab5e3ca5f8ff4c079b42)
    * [named pipe connections error](https://github.com/Xpra-org/xpra/commit/afdd06862d66c3825c2eff95cae1085c3f267419)
    * [MS Windows system tray initial icon may be lost](https://github.com/Xpra-org/xpra/commit/662c83816e18d55e0725bedb1afe18bce20f56f7)
    * [`xpra top` client failures recording backtraces](https://github.com/Xpra-org/xpra/commit/7be1883c232c35ae7b899c126b03e137bf6d1395)
    * [never wait for input in a subprocess](https://github.com/Xpra-org/xpra/commit/fc9e0dd459976f67eef63050e73e07a6483abaa6) [or in splash process](https://github.com/Xpra-org/xpra/commit/2c4aac4128d89c4b9ba6d0b5efb70f1ceaaa2635)
* Minor and cosmetic bugs:
    * [shadow server about dialog](https://github.com/Xpra-org/xpra/commit/328d0c4668ec981687b701888b1e2d41c25345d9)
    * [proxy instances signal handlers not firing](https://github.com/Xpra-org/xpra/commit/0cdb7a5427e1b8ebef70117ceb6686616aa558ff)
    * [log the prompt with u2f handler](https://github.com/Xpra-org/xpra/commit/154534049b8795e9a4a4fa9659ae56ca0b07076f)
    * [handle missing stderr more gracefully](https://github.com/Xpra-org/xpra/commit/f700a631ab3c8fae8e87c35f2edd7ba6253499e6)
    * [handle missing timeout value more gracefully](https://github.com/Xpra-org/xpra/commit/c403b497a71a25f43c53a2096b32a0394a099679)
    * [socket setup error handler logging incorrect](https://github.com/Xpra-org/xpra/commit/72664f72c8289e0a80bdef478870e9d018b4f512), [now extra safe](https://github.com/Xpra-org/xpra/commit/7b7b2f9405d4283b5bce764370ff10ec4d033cc5)
    * [socket authentication errors with malformed socket options](https://github.com/Xpra-org/xpra/commit/ffd8fa55b897362757d56863922f6484a6036c4d)
    * [avoid encryption errors during authentication](https://github.com/Xpra-org/xpra/commit/8a35b469fa09d44f15b7ef1c4382e298992b4cc3)
    * [support arguments with `xpra encoding` subcommand](https://github.com/Xpra-org/xpra/commit/99d8f739bdd6edf11c356649dc0299a32382b935)
    * [more tolerant option parsing](https://github.com/Xpra-org/xpra/commit/c9a9ff97e487ba1214d88a1e36542b3575021f99)
    * [avoid sending a warning notification for missing server log](https://github.com/Xpra-org/xpra/commit/3cf9ac8053d5e9eb6f756d34b854c96fcb5ad3ec)
    * [avoid showing warnings for options from newer versions](https://github.com/Xpra-org/xpra/commit/1ec821edf851e8f963b57bdb950cdcc5e56baa72)
    * [missing information from `net_util` tool](https://github.com/Xpra-org/xpra/commit/6b4aac358d783cf2222f4426dabf4c24ff6b59f7)
    * [only warn once per window when no video options are found](https://github.com/Xpra-org/xpra/commit/14b9ed386d736f2460dcb810e7a39d3891a0a40d), [same for csc](https://github.com/Xpra-org/xpra/commit/e1d570cc2ff363842d0dda1b76f6c48b9e78672f) [and when there are no options to choose from](https://github.com/Xpra-org/xpra/commit/f8dfbedbd1fd9ed4e271b20511f9c7a5b50387e1)
    * [update discord link](https://github.com/Xpra-org/xpra/commit/9ebcae3a2658fb9484f3513ab7579f93996ac05c)
    * [more detailed connection error messages](https://github.com/Xpra-org/xpra/commit/972ed49ec4587d1614350087fa78a69ba9e9e583)
    * [point to the pyxdg bug information when theme parsing fails](https://github.com/Xpra-org/xpra/commit/6999c96013ccb436730f9545341de2adb4dcd59a)
    * [typo shown in display information](https://github.com/Xpra-org/xpra/commit/58374bb5f5370da0b74eaf1af7b78d5bd97c4099)
    * [libvpx decoder use correct (unused) pixel format constant](https://github.com/Xpra-org/xpra/commit/d0a03ae2b464aabe1d3abc49614e3fd242c86a76)
    * [ignore dimensions rounded up in openh264 decoder](https://github.com/Xpra-org/xpra/commit/94da7c67aa77309529a5ddbb96aad1de05f7a3a0)
    * [some tests can take long on a slow CI run](https://github.com/Xpra-org/xpra/commit/1d9e881b889f93757128169204e571c80917b8ce)

## [5.0.7] 2024-02-28
* Regressions:
    * [typo causing CUDA codecs error](https://github.com/Xpra-org/xpra/commit/062be135cbe8298ba775582b70e5731e04a16d3f)
    * [window content-type guessing broken with Python < 3.8](https://github.com/Xpra-org/xpra/commit/8141bcfa20df314f11f7b60d770ee3c6a22aeacd)
    * [X11 clipboard backend broken with Python < 3.9](https://github.com/Xpra-org/xpra/commit/0ca51f1848e7d1ce5eaa99f2b6937b45555083b6)
* Platforms and packaging:
    * [installation path for manual pages on FreeBSD](https://github.com/Xpra-org/xpra/commit/94b0acb64b7bf0a5a866c1c10eb30ff7f9e36fec)
    * [comtypes clear cache script executable was moved](https://github.com/Xpra-org/xpra/commit/21736d6616fbb6d9743d266873498343958af78d)
    * [missing RPM soft dependency](https://github.com/Xpra-org/xpra/commit/43ffeeaed02438e4d3556028feb07f18e28ce179)
    * [MacOS builds missing libxxhash](https://github.com/Xpra-org/xpra/commit/ae7a4e4c55fcda3ccc584ef8517fe55d3091b24e)
* Major bugs:
    * [missing feature flags](https://github.com/Xpra-org/xpra/commit/ddeb2f8e64b5fb31bd850e3f8616450f145ad436)
    * [client wrongly claiming file download is not available](https://github.com/Xpra-org/xpra/commit/a0642cc106c5f2a8b852bcd117e47cb558600c47)
    * [desktop geometry changes can't clamp windows to display area](https://github.com/Xpra-org/xpra/commit/80a82f1962d4b6b1f7f4899fc75b42e5ecf24e29)
* Minor and cosmetic bugs:
    * [don't try to query the Linux distributions on MacOS or MS Windows](https://github.com/Xpra-org/xpra/commit/742ee0eedd9b639cf4e63b4c3a2c9a7114587543)
    * [use namespaced capabilities check](https://github.com/Xpra-org/xpra/commit/337452695f39e1cf865095c17ffe2a84b9c0f58e)
    * [potential undesirable side-effects](https://github.com/Xpra-org/xpra/commit/f124abd66095335442cc1c90eba3f3550ce33bfe)
    * [method signature consistency](https://github.com/Xpra-org/xpra/commit/797ec70749b2efe261a41234103e0bf6757c0e01)


## [5.0.6] 2024-02-22
* Major:
    * [windows misplaced on screen, moving unexpectedly](https://github.com/Xpra-org/xpra/commit/bb25b6c8ac4195ab140d7772dba2b05cbe272791)
    * [windows wm-state synchronization issue](https://github.com/Xpra-org/xpra/commit/479f8bea673058fc607d5428de8a80c1a0810dad)
    * [blurry text due to downscaling](https://github.com/Xpra-org/xpra/commit/fc89e36c0b11bb9cc5cb7a28706787e66ee911fb), [faulty commit](https://github.com/Xpra-org/xpra/commit/1aaf6ca3a95390cf3a521b08b2298ded8f96026d), [video size constraints](https://github.com/Xpra-org/xpra/commit/1c532fa30582276ac03f8bea51727446cda47d72), [colorspace subsampling](https://github.com/Xpra-org/xpra/commit/142df20cbc0e0d3eca8c53eb1d96d89b9c8f1b3a)
    * [window model setup delays](https://github.com/Xpra-org/xpra/commit/f0616a69072397727613a40ebbcd3e619930181f)
    * [empty menu data](https://github.com/Xpra-org/xpra/commit/953635c487501d8e57a12fe1414e2042d989794d)
    * [X11 properties clash](https://github.com/Xpra-org/xpra/commit/53208fcd6ca5dc4c2951ad3f417a16e3abb87c80)
    * [try harder to handle unexpected clipboard data formats](https://github.com/Xpra-org/xpra/commit/2e84b222886b75ebfd7eb813e4de8d2fea077943)
    * [`run_scaled` and `attach=yes` errors in virtual envs](https://github.com/Xpra-org/xpra/commit/eda6327a6aee64e03c3be84374c3f4dc1f9e1459)
* Platforms and packaging:
    * [missing ffmpeg RPM dependencies](https://github.com/Xpra-org/xpra/commit/c6cfb44002509286ac0e3bed772041db5047b276) and [stricter submodule dependencies](https://github.com/Xpra-org/xpra/commit/5abff5310795bfbc357420854db0570e96fc225c)
    * [updated service file for DEB packages](https://github.com/Xpra-org/xpra/commit/915b2e699999e36e0120ed69fb6a3af413cfa64b)
    * [remove duplicated systemd service and socket files in DEB packages](https://github.com/Xpra-org/xpra/commit/3692506a7288637e007933a6a234cfb179a18281)
    * [enable OpenGL with Intel drivers](https://github.com/Xpra-org/xpra/commit/2a699ce0a51d762acaf6b12c20b4ee0498f0f9af)
    * [add Ubuntu Noble](https://github.com/Xpra-org/xpra/commit/86a214b69a6b5db0e7a167e9c7b63b9994383e05)
* Minor:
    * [OpenGL error due to numpy import race condition](https://github.com/Xpra-org/xpra/commit/06bba8c7c179595bf15b1388dba915ef7f134649)
    * [`start-child-late` cannot be used alone](https://github.com/Xpra-org/xpra/commit/3049d0b7e7e6be7d951f841eea851d5b4c7af32c)
    * [builtin ssh server connection errors when display is specified](https://github.com/Xpra-org/xpra/commit/eb2d15e7e681478dca239e729e00d32c532880b1)
    * [ssh upgrade errors when unavailable](https://github.com/Xpra-org/xpra/commit/7cd8a6363fa99aededdeaf9cddda068b6e179bba)
    * [blacklist some more greedy clipboard applications](https://github.com/Xpra-org/xpra/commit/38b1b48b630fd748cde02810d8da139b1fb9d224)
    * [pixel buffers we allocate are read-write](https://github.com/Xpra-org/xpra/commit/20007f166aec707cefc4e0492d4ee8830f6a4113)
* Cosmetic:
    * [OpenGL probe error messages](https://github.com/Xpra-org/xpra/commit/925d8a04cec82a780fe366760346c51a0cddab06)
    * [Cython3 warnings](https://github.com/Xpra-org/xpra/commit/ca70ab859050a9b405382f35efd339d0105dadc2)
    * [avoid mDNS errors, log message instead](https://github.com/Xpra-org/xpra/commit/933917d2f03dea31d680baa05b5096841e717f02)
    * [use the expected data type](https://github.com/Xpra-org/xpra/commit/8843b7db531b1f018fa7de1038710937a71b9a0a)
    * [remove unused device context](https://github.com/Xpra-org/xpra/commit/9656a14a46e323e5bf3b6cbf73532b02b5002d5a)
    * [silence spurious messages sent by wine applications](https://github.com/Xpra-org/xpra/commit/962ad206d3efed56169883a4f06ce2fcf503e3ec)
    * [gst-plugin-scanner packaging for MacOS](https://github.com/Xpra-org/xpra/commit/28c380c941b5b5da205acafe6b1e09bf574342f8)
    * [ffmpeg decoder error handler could fail during self tests](https://github.com/Xpra-org/xpra/commit/46e9d6fd12aa1ba011ffe2e002cc492dc38a07dd)
    * [notification errors during shutdown](https://github.com/Xpra-org/xpra/commit/ba74801e3c4acb815b8eeee64b423d48589ed6ec)


## [5.0.5] 2024-02-05
* Major:
    * [race condition in OpenGL initialization](https://github.com/Xpra-org/xpra/commit/498b8f6c7da012bb555fb087ead26ba218701ada)
    * [http socket upgrades for slow requests](https://github.com/Xpra-org/xpra/commit/c2935630d505b11752c2851dc0f1b1590c2788eb)
    * [window state attributes wrongly set to False](https://github.com/Xpra-org/xpra/commit/e46192fb428ac1b32c3f113fc40e0cf7cf69ad7b)
    * [window geometry not updated](https://github.com/Xpra-org/xpra/commit/5feb4058d954e501f39175f90ed1236d847e3767), [not restored](https://github.com/Xpra-org/xpra/commit/e1509849ec63ff24d6ce2222ec1323046a71b972)
    * [handle pointer events missing the shadow window id more gracefully](https://github.com/Xpra-org/xpra/commit/98f38bd8105ca7ec17e39872915542aa305c0cec)
    * [socket setup failure cleanup](https://github.com/Xpra-org/xpra/commit/d6294f80efa635cfe57b492440b5c9eb30363b7b)
    * [ensure text is always lossless](https://github.com/Xpra-org/xpra/commit/0bc563c31ea6e2ad011a6947662cfa7f9415d3c0)
    * [fixup DPI backport for Xvfb users](https://github.com/Xpra-org/xpra/commit/30c7cfa5a9f119aac300b5652d3d545f9ca799cf)
    * [window max-height nor honoured](https://github.com/Xpra-org/xpra/commit/824d488b11d78df580657181fcb10d8021c6c78d)
    * [tools and examples hang on SIGINT](https://github.com/Xpra-org/xpra/commit/6b83eab06d691adcfcf6f7d9d0618aded1d0b774)
    * [start-gui error when specifying a port](https://github.com/Xpra-org/xpra/commit/8d01102dc2b60e6169acfb346b0f5e2af82f0fef)
    * [broken about dialog](https://github.com/Xpra-org/xpra/commit/356dda7aa3fcba9a1ca23e2875dc6ee1c6f13009) [with shadow servers](https://github.com/Xpra-org/xpra/commit/99e227e945dd9ad309c477212621fbddb6eedaf5)
    * [missing shadow server system tray](https://github.com/Xpra-org/xpra/commit/453dd544dc6d3efa4518e8922f1139a46cedab58)
    * [workaround missing icon size config](https://github.com/Xpra-org/xpra/commit/efcb254105600987b06539b9929c66911f9713b5)
    * [workaround paramiko error with agent keys](https://github.com/Xpra-org/xpra/commit/55f2cc6787bfc6f57e1577a803a4cd33a1addbe1)
    * [incomplete desktop server startup with `Xvfb` backend](https://github.com/Xpra-org/xpra/commit/c2dfebc63caa9d85517a2b8f8e6158d1ffeb32f8)
    * [packet encoding error on client control command](https://github.com/Xpra-org/xpra/commit/8f02457af98ab3d45845fa8d6dea23e0d577f5bc)
* Platforms and packaging:
    * [appindicator system tray not shown](https://github.com/Xpra-org/xpra/commit/fff396758291432af40e7d26f12ef3a2615487fd)
    * (Free)BSD compatibility: [don't build pam](https://github.com/Xpra-org/xpra/commit/dd80ab2f02fbd2f4e72165c99012d072a5373952), [do build drm](https://github.com/Xpra-org/xpra/commit/4753b487a56b16d065b868ababc8a27e99e025d0)
    * [don't expand environment variables in config files](https://github.com/Xpra-org/xpra/commit/72bd4497731089fed87393dca9d265e889c7877c)
    * [MS Windows console title was not set](https://github.com/Xpra-org/xpra/commit/70b8e54bafb2444d88c050334ce4e300d81940c1)
    * [close log files to avoid warnings on MS Windows](https://github.com/Xpra-org/xpra/commit/bb77dfc46902ee7e2626d53c688434028fc48610)
    * [only build CUDA kernels if needed](https://github.com/Xpra-org/xpra/commit/c388d6930de7d49da768fca5f27ed39b262c7013)
    * [allow building CUDA kernels with clang](https://github.com/Xpra-org/xpra/commit/6ceb529c46e88a0712abaa8174f5f212ec89af8c)
    * [RHEL8 pycuda 2022.1 patch for compatibility with CUDA 12.x](https://github.com/Xpra-org/xpra/commit/dd3e514f92269ba9cf0c967c576aea59af23a2a0)
    * [libproc module compatibility with GCC 14](https://github.com/Xpra-org/xpra/commit/ffb5abfce7217b49ddd8045e4e83275c34c136c4)
    * [use the correct enum type for nvfbc constants](https://github.com/Xpra-org/xpra/commit/5d962187d75bfe1c77a62e3c5971668c8f444a45)
    * [pycuda 2024.1](https://github.com/Xpra-org/xpra/commit/513d3292bd0181714d9e5778bb857ffb0a0621b2)
    * [Cython 3.0.8](https://github.com/Xpra-org/xpra/commit/3b77de331d8978c5c999c2115dd3fcd75d22632f)
    * [aioquic 0.9.25](https://github.com/Xpra-org/xpra/commit/a026d41f783f53c222b4e0bb16d89fc29382a0e7)
    * [disable auto-dependencies for python modules](https://github.com/Xpra-org/xpra/commit/51cfb4e6bba2db4f4d0237eab0f52bbe1e7c6c04)
* Clipboard:
    * [honour client specified order of clipboard preferred targets](https://github.com/Xpra-org/xpra/commit/0da4d81741fed523e1d356f8ab3fce209cdbd221)
    * [allow `text/html` as `text` target](https://github.com/Xpra-org/xpra/commit/eaf2e5472b7a3f775d2fd3a6944804eaa833f268)
* Minor:
    * [restore chosen window size](https://github.com/Xpra-org/xpra/commit/fc18ad92f3b37d1adf35411fb7ffb2f97bf4a132)
    * [ensure each socket gets its own options object](https://github.com/Xpra-org/xpra/commit/8d4521c179dce07d0ddf6009cc3efd04af26a9a4)
    * [correctly set XImage buffers read-only](https://github.com/Xpra-org/xpra/commit/6b0c1777597ab8859605cc47a7ba0601f82ef058)
    * [cleanup errors with RFB connections](https://github.com/Xpra-org/xpra/commit/4e047e4d388e7c532bcc2473072f289a2fbb0049)
    * [close file descriptors of pinentry subprocess](https://github.com/Xpra-org/xpra/commit/e55c8969e8dbfc967f0c6bfbf768c562c92f8915)
    * [don't wrap our own exceptions twice](https://github.com/Xpra-org/xpra/commit/bc4a33642923ca7274971678325a1a570076b156)
    * [don't try to print a size we don't have](https://github.com/Xpra-org/xpra/commit/93c62c9229e6faf995ac5791549d0ef55a90280e)
    * [support multiple attributes with `bind` options](https://github.com/Xpra-org/xpra/commit/eaf2e5472b7a3f775d2fd3a6944804eaa833f268)
    * [make iconify delay configurable](https://github.com/Xpra-org/xpra/commit/a9441fb82745fb6cd8e0c2f2d085a1c1a7e3fe4c)
    * [update trixie and sid libavif dependency](https://github.com/Xpra-org/xpra/commit/4ba44484eb9d8a3225d11d823f4ea57794dd08b7)
    * [simplify regex syntax](https://github.com/Xpra-org/xpra/commit/8cf8494340a26a1149ee7f273eaa27c1e62a0aab)
    * [pillow unit test failure with versions >= 10](https://github.com/Xpra-org/xpra/commit/1275e3caac610c94174a11862bf7fe61cc8b9f6c)
    * [documentation dead links](https://github.com/Xpra-org/xpra/commit/c322b77f1c3d7d2d95c9ff94362ee1c16cc3e022)
    * [don't import X11 modules under Wayland](https://github.com/Xpra-org/xpra/commit/e896c23e73fc7b4496b66413aafa64296a72dcc5)
    * deprecation warnings: [ssl constants](https://github.com/Xpra-org/xpra/commit/111ec73e442569bc949644a0894340125f94f82e), [re.sub](https://github.com/Xpra-org/xpra/commit/119e58de1a687ba75d917da936bce33d1d4a7d63)
    * [skip test failing on CI](https://github.com/Xpra-org/xpra/commit/0bea6b21193cceecddb892e9f2ab2caa4dce13bd)

## [5.0.4] 2023-11-28
* Major:
    * [missing flush marker with some scroll screen updates](https://github.com/Xpra-org/xpra/commit/ff36bc1a085c6caca3bdb95791c5001c3c6909bb)
    * [fixup tray backport regression](https://github.com/Xpra-org/xpra/commit/6631cfe8b8c228894cd93b679d7ed78ef5715f81)
    * [signal watcher backport regression](https://github.com/Xpra-org/xpra/commit/96f0351ba1dbc5c1dee6bfcf760a4350b2d2b9c0)
    * [exit signal watcher on errors and hangups](https://github.com/Xpra-org/xpra/commit/713009f869468898857038051cffc6eb59f74f45)
    * [avoid menu and input device errors when client is not set](https://github.com/Xpra-org/xpra/commit/ce25a2468194d1b25472562acde6070419fcad28)
    * [ensure the content-type is initialized at least once](https://github.com/Xpra-org/xpra/commit/608bf55e822f78eabfd59f5a4f44929e71dad679)
    * [ensure all encoders are initialized before choosing an encoding](https://github.com/Xpra-org/xpra/commit/dd808947a7ceff1524adae44bc930636eef7a4e7)
    * [video modules lost after initial connection](https://github.com/Xpra-org/xpra/commit/8217fabfcee476c2f44ae78cde1c718ee609157f)
    * [OpenGL crash warnings on MacOS](https://github.com/Xpra-org/xpra/commit/2e4248d5a61a20b81d4f39dce85464689136c69c)
    * [client error if xpra-x11 is not installed](https://github.com/Xpra-org/xpra/commit/5c131462755e004d74126e06db0dd3cd9555fe1a)
    * [DPI fix for older distributions](https://github.com/Xpra-org/xpra/commit/79f183744a16b1606c43baeed67134375ecdd3cb)
* `start-gui` fixes:
    * [display number ignored](https://github.com/Xpra-org/xpra/commit/db7f6f4ea1530e7b6c901b2b0e44f00271c9d8b6)
    * [exit-with-children can't be unchecked in start-gui](https://github.com/Xpra-org/xpra/commit/98ee5a6f26cdac6bf62166b1ceca522b02f6fca4)
    * [port number always specified but not validated](https://github.com/Xpra-org/xpra/commit/bb1c06d77370bd6b4a94e28572311368c2c23817)
* Platform and packaging:
    * [pycuda 2023.1](https://github.com/Xpra-org/xpra/commit/f7b18df18e0f1b1a6134f15b2760d94e764b1b48), 2022.2.2 for RHEL8
    * [Cython 3.0.5](https://github.com/Xpra-org/xpra/commit/3a46ee575f0147f6e4ccc00bab27321825709ab1)
    * [also use Cython 3.x for Debian builds](https://github.com/Xpra-org/xpra/commit/6c11d25ca987e5cb70f5977f34760da169c4605e)
    * library updates: [aioquic 0.9.22](https://github.com/Xpra-org/xpra/commit/8070b632eb7f022d9529c1c7ca1e50842c447fef), [pylsqlpack 0.3.18](https://github.com/Xpra-org/xpra/commit/98e986ee177cfae7a2d11f9ff3db39db555755b6) + [python-wheel](https://github.com/Xpra-org/xpra/commit/a3a4fbefeb3f6a2761eb058a179b3e9895b14ad7) 0.41.3 (0.33.6 for Python 3.6)
    * [C functions cannot raise Python exceptions](https://github.com/Xpra-org/xpra/commit/55e4fe2450aaf96ba049f9b9e825e3c77d6b6b22) + [reorder](https://github.com/Xpra-org/xpra/commit/0618f163b0e6c9102be56b6fd02eef614baae19d)
    * [MacOS pyobjc warnings](https://github.com/Xpra-org/xpra/commit/c17caa0cb25f68fa8a75c975fe886504b142c9a6)
    * [workaround py2app failure](https://github.com/Xpra-org/xpra/commit/262cffc6b3745c68db8b528405652ed1ca709bc8)
    * [bogus date in changelog](https://github.com/Xpra-org/xpra/commit/1562623a170cce00cf286a403bc0e5773aa05369)
    * [improve session type detection](https://github.com/Xpra-org/xpra/commit/1233e0ce1100a7b82454cad728c08dc26cf35ac1)
    * [notification backend order](https://github.com/Xpra-org/xpra/commit/8b3d31cab9220facc917b60d5db971c016638d0e) [and cleanup](https://github.com/Xpra-org/xpra/commit/a09f80b563822990619fb51e973b8a371b3a2e7f)
    * [DEB packages should not rely on transitive dependencies](https://github.com/Xpra-org/xpra/commit/a403a271a80a5d7b5468d9b9a27303188b83547d)
    * [ignore some transient CI failures](https://github.com/Xpra-org/xpra/commit/47cb8affd6a3d59d26392697e1d98fe8ef3a8b00)
    * [use latest Cython with CI](https://github.com/Xpra-org/xpra/commit/cecc5b2e624c78166a79cdac51d14adf896dcd9a)
    * [ship systemd service if building socket activation](https://github.com/Xpra-org/xpra/commit/b2b20f260bfae9951f0f803c1c19a124e1968297)
* Minor:
    * [shortcut out when signal watcher has already terminated](https://github.com/Xpra-org/xpra/commit/f3e922181e5fbabc63f778e9a7d6fe4a7809b6f7)
    * [move-resize test tool broken](https://github.com/Xpra-org/xpra/commit/5e79b41a830203412566b4f3c9fa4119a9a441a6)
    * [safer handshake calls](https://github.com/Xpra-org/xpra/commit/7927461b0532ebc29ba167d7d87addcd66a802f7)
    * [use absolute script paths when re-connecting](https://github.com/Xpra-org/xpra/commit/2d1dc323fadcc97df73472123abf7a680b22ef59)
    * [avoid errors with clients sending packets to disabled subsystems](https://github.com/Xpra-org/xpra/commit/9771a6853f512c7e8a188b06ef522c9ee6c38f75)
    * close all sockets [on errors](https://github.com/Xpra-org/xpra/commit/e07d80a42d9ab380fb440a5a77bc15efe8c0c480), [on permission errors](https://github.com/Xpra-org/xpra/commit/28c6dd726712f58aae67ac0b7bc03ecfba12f554) and [on exit](https://github.com/Xpra-org/xpra/commit/04a76b6a3b6a77eccafbbf34c8a293778302fb88)
    * [ssh error connecting to some hosts](https://github.com/Xpra-org/xpra/commit/c00d9328ce57d4a95006f4ff7a9a69e05688d168) + [fixup](https://github.com/Xpra-org/xpra/commit/493477056fc6148ed551f62bbd93815064a18752)
    * [type safety](https://github.com/Xpra-org/xpra/commit/e490532251abf2a74c8683daa25b3df6f77465f4)
    * [don't include empty key event in debug list](https://github.com/Xpra-org/xpra/commit/f91e7d261418117e7e03430bb9259b0c37f3e41d)
    * [parsing large numbers without units](https://github.com/Xpra-org/xpra/commit/a34c33573fddf319ec4f6a0e2a0c9f0b75396c45)
* OpenGL client accleration:
    * [honour opengl=force option](https://github.com/Xpra-org/xpra/commit/b869ba0466cfe3fdeabb7815fee12d1cb6ab8f65)
    * [X11 OpenGL context manager is not consistent](https://github.com/Xpra-org/xpra/commit/e73187fc427aae60041ebd1dc65582790875d59b)
    * [remove confusing unused method in OpenGL client window](https://github.com/Xpra-org/xpra/commit/8a4151ebcf07b9a88ace25ff0a163c77ad1db356)
    * [OpenGL debugging errors](https://github.com/Xpra-org/xpra/commit/2a45a2e44449fecd1b96a38f26bd89227be440bb)
    * [opengl test window misnamed](https://github.com/Xpra-org/xpra/commit/62784a7510de5c37b8a15e035040a08106d29151)
    * [try harder to exit more cleanly on error](https://github.com/Xpra-org/xpra/commit/fe64f343f149dc8e2b7a82aeaeef54bdcb8d122d)
* Cosmetic:
    * [check all icon directories](https://github.com/Xpra-org/xpra/commit/83ab6c5f21e6546cd459ffb77b70968dbdc1e935) [and themes](https://github.com/Xpra-org/xpra/commit/ec6100cb8a3c12b57c17b9e21d62fecf8209a4a4)
    * [silence GStreamer warnings with auto source](https://github.com/Xpra-org/xpra/commit/65ec4317a663a56af93890f4b76d48b7fea76ccf)
    * [outdated email address](https://github.com/Xpra-org/xpra/commit/a994becb5c3e2fbd0561d1296814f84e1770084a)
    * [don't warn if `avif` decoder is missing](https://github.com/Xpra-org/xpra/commit/3d919bd6e7f7fe1018800ced86641e48151be900), [same for encoder](https://github.com/Xpra-org/xpra/commit/f829661b87631ceac56522d6260bcfe6ceb7c4df)
    * [add newline to clear stdout](https://github.com/Xpra-org/xpra/commit/00427351e049cab6d1c585be7df366248858321d)
    * [extra `%` in tray menu](https://github.com/Xpra-org/xpra/commit/7bc5d5b6059c9c785d72794b945c340ece28486b), [twice](https://github.com/Xpra-org/xpra/commit/1cf818034cf64b12747b0ced126e1f955dfb9c9c)
    * [show failing script](https://github.com/Xpra-org/xpra/commit/a9f0cc35d94e274d4830d320ccc89f959cc2c6d7)
    * [silence deprecation warning](https://github.com/Xpra-org/xpra/commit/6c98ef1c9d8fac81b5ea43e33971b398c9d51e07)
    * [weird Debian changelog format warning](https://github.com/Xpra-org/xpra/commit/58914b4a8653e2af5172a50177bca53d9b0fe677)
    * [man pages fixes](https://github.com/Xpra-org/xpra/commit/1d22676e6d19d47978dd4ca01056b1a037be18bd)

## [5.0.3] 2023-10-05
* Major:
    * [client signal watcher not starting](https://github.com/Xpra-org/xpra/commit/0b1841d6eecbd3af6e11ec5aa79749ec3f3f9910)
    * [pipe and process leak with signal watcher](https://github.com/Xpra-org/xpra/commit/2de2a52e03f40b071fbe84f700d65fd504e0945d)
    * [jpeg decoder invalid image attributes](https://github.com/Xpra-org/xpra/commit/b9cfef343242551d6c338f8a0647a55de3862f89)
    * [video encodings setup error](https://github.com/Xpra-org/xpra/commit/9b365b6fe8aac954de4b85f43ffb43feb920e428)
    * [nvjpeg encoder downscaling](https://github.com/Xpra-org/xpra/commit/a8fcdbc8f292ae8b9fef7f71964cc43a290fd8a3)
    * [prefer native system tray on MS Windows and MacOS](https://github.com/Xpra-org/xpra/commit/e5500b0e0bb3688ad9223db2ecad3e7aff04037d)
    * [avoid None value errors with non-native MS Windows system tray](https://github.com/Xpra-org/xpra/commit/16285978c2c4a5f39202d5121c21ac8531d589b7)
    * [about dialog crashes on MS Windows](https://github.com/Xpra-org/xpra/commit/71011e197f689b69d1a305c71f52b3535357659d)
    * [clipboard size limits](https://github.com/Xpra-org/xpra/commit/b9d8fc7de69e8675a9ac50fe534fd9f1a2d34d60)
    * [splash screen hangs](https://github.com/Xpra-org/xpra/commit/36298db710a42e6744cb9015eb16bad364f85a24)
    * [remove x265 encoder](https://github.com/Xpra-org/xpra/commit/ec12676d68585a926109f1e8d4783f83f4d7768b)
    * [start gui error in encoding dialog](https://github.com/Xpra-org/xpra/commit/e404fb6120afe29cbcd90776fa3031e72f083bca)
    * [dialogs causing crashes on some platforms](https://github.com/Xpra-org/xpra/commit/4666c19a8887299642cd191871064953768d1c1e)
* Compatibility fixes:
    * [build against deprecated NVENC presets](https://github.com/Xpra-org/xpra/commit/2914c8a972f12398d3654f8a9c4b93693e3325b4)
    * [webcam geometry](https://github.com/Xpra-org/xpra/commit/d0dd98591b82f6602d47ac80e17f342e867da77b)
    * [handle microphone option with both state and device](https://github.com/Xpra-org/xpra/commit/cc5e00184423ccb0fab446f4a57bcbd9d99084d6)
    * [MacOS regression](https://github.com/Xpra-org/xpra/commit/597ec5cc7d95bdbfec76b564482452fec78082c1)
    * [all clients support menu updates](https://github.com/Xpra-org/xpra/commit/c1618738fd6fe4ec24c86c08e63e6e75743a1571)
    * [relative pointers](https://github.com/Xpra-org/xpra/commit/4977c28e1ca15a5ef99c1e02f7db4d7471015579)
    * [don't expose numpy datatypes](https://github.com/Xpra-org/xpra/commit/20e5b390438327c56a1db4320c4af556bd7d1169)
    * [still show tray menu without qrcode module](https://github.com/Xpra-org/xpra/commit/276e2282f46f8924e4bc781199ecac4a5f077831)
    * [missing utility wrappers on MS Windows](https://github.com/Xpra-org/xpra/commit/db63e1c8ab4cfe34b148cafc1106dc54047603cd)
* Minor:
    * [fps counter](https://github.com/Xpra-org/xpra/commit/72c31b74e7027ca2522ee4441dab786e312fcc82) [rounded to an int](https://github.com/Xpra-org/xpra/commit/0db7d41005081b5b85b153302a076fb8471e185e) and [dpi values](https://github.com/Xpra-org/xpra/commit/b9cfef343242551d6c338f8a0647a55de3862f89) should use integers
    * [debug logging of Cython modules](https://github.com/Xpra-org/xpra/commit/25805dfe03330e0409ec2b145a8544bb60a04717)
    * [missing OpenGL toolbox on X11](https://github.com/Xpra-org/xpra/commit/0f1435648f968fdda3b0625b82e2e42834773035)
    * invalid type for [max-display-no](https://github.com/Xpra-org/xpra/commit/09d455068a5c9aabe51012ba7dc119af7acf77ba), [watcher pid](https://github.com/Xpra-org/xpra/commit/3bb7d93e1adcd580f9c68047466f420d36dc90b4)
    * [catch invalid display names earlier](https://github.com/Xpra-org/xpra/commit/f9553d961824c87619566964d6358ca640f1bcbc)
    * [re-attach error on MS Windows](https://github.com/Xpra-org/xpra/commit/597ec5cc7d95bdbfec76b564482452fec78082c1)
    * [ensure all required modules are included on MS Windows](https://github.com/Xpra-org/xpra/commit/971d0745b9192c1c124f8fbe8a2e859162ed0823)
    * cosmetic: [typo](https://github.com/Xpra-org/xpra/commit/650e63dc78b98bf71e46f9e647e7d7b9aadb9919) and [bad formatting](https://github.com/Xpra-org/xpra/commit/a8fcdbc8f292ae8b9fef7f71964cc43a290fd8a3), [missing subcommand](https://github.com/Xpra-org/xpra/commit/c55b9989ef104a78de907610b03911702ce8d0b0), [deprecation warning](https://github.com/Xpra-org/xpra/commit/b6f423accefee16f0743578fb67a4f22ee3cbfde), [debug logging](https://github.com/Xpra-org/xpra/commit/5fe516077a9097ee785dd8edb190b6470221cdda)
    * [skip unnecessary processing if bind=none](https://github.com/Xpra-org/xpra/commit/9907947948bc091798e0bdd76c3ab03cf3f1c10c)
    * [avoid uinput warning](https://github.com/Xpra-org/xpra/commit/6307c3f785a1415b0d2948056766bea1dd4c40dc)
    * [incorrect start command request parameters](https://github.com/Xpra-org/xpra/commit/7992dc4abd35195eb799e330bc77d7445b6b8067)

## [5.0.2] 2023-09-13
* Major fixes:
    * [missing x264 encoder in DEB packages](https://github.com/Xpra-org/xpra/commit/b8735c8b53ac908424f4c9092362ccda270a1138)
    * [unusable vsock module](https://github.com/Xpra-org/xpra/commit/b1264a7a3418936c3bed6622c346bc2283c94aa9)
    * [start-after-connect was broken](https://github.com/Xpra-org/xpra/commit/3cf4a83336909d0408caa0d41eff141ae2447532)
    * [Overflow error in MS Windows hooks](https://github.com/Xpra-org/xpra/commit/c46e59398b7833d3f0710d63abada57e9e6b6af5) + [fixup](https://github.com/Xpra-org/xpra/commit/7e2983c0ef73f49dd11684cb3f4af07b739706d6)
    * [notification packet errors due to missing icon](https://github.com/Xpra-org/xpra/commit/57c5baadc5b9f5abc4aa74c669a6632451cd0f44)
* Minor:
    * [workaround for ancient versions of Pillow](https://github.com/Xpra-org/xpra/commit/35f77d9d9dce78d569f453608aea8b5e712aeb25)
    * [log warnings with custom cursors and OpenGL backend](https://github.com/Xpra-org/xpra/commit/563339b8ba42f49a2b5c2bbd62f340d9d3332188)
    * [don't send cursors without a matching encoding](https://github.com/Xpra-org/xpra/commit/fdf79586e6d39e746e67fd291ec9e79524e2f115)
    * [better packet namespace compatibility](https://github.com/Xpra-org/xpra/commit/3e21c8a93ad6bd6390fc87f25cc0f0445a60e45a) + [simplify](https://github.com/Xpra-org/xpra/commit/f60bebd9dbfdfeec6dac4e50d3176166d4c27e90) and [fixup](https://github.com/Xpra-org/xpra/commit/aed7a3791db1cd8e38a2d18a89ce2be3ba18eed6)
    * [only warn once about unknown NVENC presets](https://github.com/Xpra-org/xpra/commit/5baf3e79e9dffadf19521c6e02df2b357ba1a508)
    * [skip unused codec information](https://github.com/Xpra-org/xpra/commit/d10838e9bb5ea9cc4f58490cdb5763bd4e635569)
    * [preserve 'proxy-video-encoders' in remote command lines](https://github.com/Xpra-org/xpra/commit/845fed7586fb600d5d744cf1be146aa8d3c57f5f)
    * [don't setup ssh agent forwarding directory when proxying](https://github.com/Xpra-org/xpra/commit/42ad1f53666a794d7aee7d0f687a59c4ab71d6f4)
    * [handle 'help' for video options](https://github.com/Xpra-org/xpra/commit/a35b5eeb0811352402babf8a0a5c13c255ba3e67)
* Compatibility fixes:
    * [bandwidth flag](https://github.com/Xpra-org/xpra/commit/1a01b86baa78bb67acea2dc21aecb6969f9aee65)
    * [encryption namespace](https://github.com/Xpra-org/xpra/commit/5f576be65d45ef9425df9bd6410a4d7e4bbc06fb)
    * [encoding namespace](https://github.com/Xpra-org/xpra/commit/3ba907a061151684b4628c930d7feaed3d63c421)
    * [script syntax](https://github.com/Xpra-org/xpra/commit/0f036f0b7f356e04e838eaf1b1c68587f16a3c06)
* Proxy:
    * [errors in threaded mode on second connection](https://github.com/Xpra-org/xpra/commit/b502efe919499700eb74550a013a2372916424a0)
    * [compressed picture data forwarding problems](https://github.com/Xpra-org/xpra/commit/7b92b21b31c08d64f26ef20eb284d0eb90606c70)
* System Tray:
    * [empty system tray menu on some platforms](https://github.com/Xpra-org/xpra/commit/b76cca2278b98c3bbe9d764f081afc5e1a6aa884)
    * [missing system tray on some X11 platforms](https://github.com/Xpra-org/xpra/commit/d2765677e71cf0a3038b16039297863991e0bbb5t)
    * [window setup failures due to system tray confusion](https://github.com/Xpra-org/xpra/commit/ba5af99d1ab2542e2a73cf74d28fdd46454c2c62)
    * [unresponsive system tray after explorer.exe restart](https://github.com/Xpra-org/xpra/commit/cb290d9b73ed5641c9f8816e917290c335671444)
* Audio:
    * [pactl output parsing bug](https://github.com/Xpra-org/xpra/commit/3a923c857a249e19ebc72ba2997ceafacd4fd77f)
    * [pactl improve detection of monitor devices](https://github.com/Xpra-org/xpra/commit/d0d1fc249e1d3e893a15affe7ad056b633991022)
    * [microphone support for Chromium](https://github.com/Xpra-org/xpra/commit/c53a983efe41f6e95b31160ef86099a711d62322)
    * [cleaner pulseaudio command options](https://github.com/Xpra-org/xpra/commit/8f903bb9f053eb9d57fa84f0e425fac2b198d169)

## [5.0.1] 2023-08-29
* Major fixes:
    * [missing dbus instance](https://github.com/Xpra-org/xpra/commit/79fda14b3419a0ff9e86405dcffc89082927eca5)
    * [ssh re-connection errors following ssh start command](https://github.com/Xpra-org/xpra/commit/4bfb8577b100e39d18ed72135d33c7cadca112c1)
    * [U2F authentication failures](https://github.com/Xpra-org/xpra/commit/1ca86629b46b60be47917b130cabff41105dfb60)
    * [gstreamer x264 capture errors](https://github.com/Xpra-org/xpra/commit/f7554b9650e32994a1b33d163d73f0dbcccaa4eb)
    * [proxy forwarding of 'draw' packets with stripped alpha](https://github.com/Xpra-org/xpra/commit/6d9814c12843e431453e463555b3a60156a2ccc1)
* Build and packaging:
    * Fedora 39: [debug package errors](https://github.com/Xpra-org/xpra/commit/6e2a4130c581a12f6caee027ec5d748c1454e65d) and [build workarounds](https://github.com/Xpra-org/xpra/commit/293dc03765070c12f78202b664b732059e7c238b)
    * [pycuda RPMs for Python 3.12](https://github.com/Xpra-org/xpra/commit/f4a1ff83173a951851996b32698e09919020b620)
    * [Cython 3.0.2 RPMs](https://github.com/Xpra-org/xpra/commit/910b7e172348a0cf3aef7e4c528c1761df841c4e)
    * [Ubuntu Focal workarounds](https://github.com/Xpra-org/xpra/commit/a392929946697f104c060ea4152edb5981bf32e5)
    * [Debian soft dependency for nvidia codecs](https://github.com/Xpra-org/xpra/commit/451640396e31b4d6c807dc9dabd81df54be6b444) and [pycuda](https://github.com/Xpra-org/xpra/commit/dc382c384f251cd1cd458b96eb4cb45ba3baeead)
    * [Debian x11 dependencies belong in the xpra-x11 package](https://github.com/Xpra-org/xpra/commit/2b67784f2dfe71660145cc7e443554933d9652e5)
    * [automatic revision no when building from source](https://github.com/Xpra-org/xpra/commit/a330a2b994600259f55bfaad003cc637a1f4cecf)
* Minor fixes:
    * [handle invalid compressors more gracefully](https://github.com/Xpra-org/xpra/commit/51095fbb4241a8c579bc4dbda7ded9ee2748fc90)
    * [typo in undocumented environment variable](https://github.com/Xpra-org/xpra/commit/d30268bf58a0e0336d675e84421732c299abbda5)
    * [gtk version info missing for verbosity level](https://github.com/Xpra-org/xpra/commit/1f4f7fdb702d987d9bfa30a90be38c55be23c57b)

## [5.0] 2023-07-18
* Major improvements:
    * [QUIC transport](https://github.com/Xpra-org/xpra/issues/3376)
    * [split packaging](https://github.com/Xpra-org/xpra/issues/3802)
    * [freedesktop screencast / remotedesktop](https://github.com/Xpra-org/xpra/issues/3750) for X11 and Wayland
    * ease of use: [easier basic commands](https://github.com/Xpra-org/xpra/issues/3841), [open html5 client](https://github.com/Xpra-org/xpra/issues/3842), [disable all audio features](https://github.com/Xpra-org/xpra/issues/3835)
* Platforms, build and packaging:
    * [Python 3.12 installations](https://github.com/Xpra-org/xpra/issues/3807)
    * [replace Python2 builds](https://github.com/Xpra-org/xpra/issues/3652)
    * [LTS feature deprecation](https://github.com/Xpra-org/xpra/issues/3592)
    * [stricter type checks](https://github.com/Xpra-org/xpra/issues/3927)
    * [more MacOS workarounds](https://github.com/Xpra-org/xpra/issues/3777)
* Server:
    * [try harder to find a valid menu prefix](https://github.com/Xpra-org/xpra/commit/a42e2343ee572ff2edb28ece0b38904969c75470)
    * [exit with windows](https://github.com/Xpra-org/xpra/issues/3595)
    * [side buttons with MS Windows shadow servers](https://github.com/Xpra-org/xpra/pull/3865)
    * [mirror client monitor layout](https://github.com/Xpra-org/xpra/issues/3749)
    * [side buttons with MS Windows shadow servers](https://github.com/Xpra-org/xpra/pull/3865)
* Client:
    * [allow keyboard shortcuts in readonly mode](https://github.com/Xpra-org/xpra/issues/3899)
    * [show decoder statistics](https://github.com/Xpra-org/xpra/issues/3796)
    * [keyboard layout switching shortcut](https://github.com/Xpra-org/xpra/pull/3859)
    * [layout switching detection for MS Windows](https://github.com/Xpra-org/xpra/issues/3857)
    * [mirror mouse cursor when sharing](https://github.com/Xpra-org/xpra/issues/3767)
* Minor:
    * [generic exec authentication module](https://github.com/Xpra-org/xpra/issues/3790)
    * [audio `removesilence`](https://github.com/Xpra-org/xpra/issues/3709)
    * [make pulseaudio real-time and high-priority scheduling modes configurable](https://github.com/Xpra-org/xpra/pull/3893)
    * [use urrlib for parsing](https://github.com/Xpra-org/xpra/issues/3599)
    * [GTK removal progress](https://github.com/Xpra-org/xpra/issues/3871)
    * documentation updates and fixes: [broken links](https://github.com/Xpra-org/xpra/pull/3839), [typos](https://github.com/Xpra-org/xpra/pull/3836)
* Network:
    * [smaller handshake packet](https://github.com/Xpra-org/xpra/issues/3812)
    * [SSL auto-upgrade](https://github.com/Xpra-org/xpra/issues/3313)
    * [better IPv6](https://github.com/Xpra-org/xpra/issues/3853)
    * [new packet format](https://github.com/Xpra-org/xpra/issues/1942)
    * [ssh agent forwarding automatic switching when sharing](https://github.com/Xpra-org/xpra/issues/3593)
    * [use libnm to query network devices](https://github.com/Xpra-org/xpra/issues/3623)
    * [exclude more user data by default](https://github.com/Xpra-org/xpra/issues/3582)
* Encodings:
    * [use intra refresh](https://github.com/Xpra-org/xpra/issues/3830)
    * [`stream` encoding for desktop mode](https://github.com/Xpra-org/xpra/issues/3872)
    * [GStreamer codecs](https://github.com/Xpra-org/xpra/issues/3706)


## [4.4] 2022-10-01
* Platforms, build and packaging:
    * [Native LZ4 bindings](https://github.com/Xpra-org/xpra/issues/3601)
    * Safer native brotli bindings for [compression](https://github.com/Xpra-org/xpra/issues/3572) and [decompression](https://github.com/Xpra-org/xpra/issues/3258)
    * [Native qrencode bindings](https://github.com/Xpra-org/xpra/issues/3578)
    * [openSUSE build tweaks](https://github.com/Xpra-org/xpra/issues/3597), [Fedora 37](https://github.com/Xpra-org/xpra/commit/414a1ac9ae2775f1566a800aa1eb4688361f2c38), [Rocky Linux / Alma Linux / CentOS Stream : 8 and 9](https://github.com/Xpra-org/repo-build-scripts/commit/f53085abf3227e4b758c3f4c04fa96092fc2b599), [Oracle Linux](https://github.com/Xpra-org/repo-build-scripts/commit/56a2bf9a48e55924782eb777b05e2b37262868e5)
    * [Debian finally moved to `libexec`](https://github.com/Xpra-org/xpra/issues/3493)
    * [MS Windows taskbar integration](https://github.com/Xpra-org/xpra/issues/508)
    * [SSH server support on MS Windows, including starting shadow sessions](https://github.com/Xpra-org/xpra/issues/3626)
* Server:
    * [Configurable vertical refresh rate](https://github.com/Xpra-org/xpra/issues/3600)
    * [Virtual Monitors](https://github.com/Xpra-org/xpra/issues/56)
    * [Multi-monitor desktop mode](https://github.com/Xpra-org/xpra/issues/3524)
    * [Expand an existing desktop](https://github.com/Xpra-org/xpra/issues/3390)
    * [Exit with windows](https://github.com/Xpra-org/xpra/issues/3595)
    * [Full shadow keyboard mapping](https://github.com/Xpra-org/xpra/issues/2630)
    * [xwait subcommand](https://github.com/Xpra-org/xpra/issues/3386)
    * [guess content-type from parent pid](https://github.com/Xpra-org/xpra/issues/2753)
    * [cups print backend status report](https://github.com/Xpra-org/xpra/issues/1228)
    * [Override sockets on upgrade](https://github.com/Xpra-org/xpra/issues/3568)
    * [Allow additional options to X server invocation](https://github.com/Xpra-org/xpra/issues/3553)
    * Control commands for [modifying command environment](https://github.com/Xpra-org/xpra/issues/3502), and [read only flag](https://github.com/Xpra-org/xpra/issues/3466)
    * [Start new commands via a proxy server's SSH listener](https://github.com/Xpra-org/xpra/issues/2898)
* Shadow server:
    * [Geometry restrictions](https://github.com/Xpra-org/xpra/issues/3384)
    * [Shadow specific applications](https://github.com/Xpra-org/xpra/issues/3476)
* Client:
    * [Automatic keyboard grabs](https://github.com/Xpra-org/xpra/issues/3059)
    * [Pointer confinement](https://github.com/Xpra-org/xpra/issues/3059)
    * [Faster window initial data](https://github.com/Xpra-org/xpra/issues/3473)
    * [Improved DPI detection on MS Windows](https://github.com/Xpra-org/xpra/issues/1526)
    * [Show all current keyboard shortcuts](https://github.com/Xpra-org/xpra/issues/2779)
    * [Preserve all options when reconnecting](https://github.com/Xpra-org/xpra/issues/3207)
    * [Option to accept SSL mismatched host permanently](https://github.com/Xpra-org/xpra/issues/3305)
    * [Forward all command line options](https://github.com/Xpra-org/xpra/issues/3566)
    * [Smooth scrolling options](https://github.com/Xpra-org/xpra/issues/3127)
    * [Per-window scaling](https://github.com/Xpra-org/xpra/issues/3454) - experimental
    * [Workaround Wayland startup hangs](https://github.com/Xpra-org/xpra/issues/3630)
* Security and authentication:
    * [Configurable information disclosure](https://github.com/Xpra-org/xpra/issues/3582)
    * [Keycloak authentication](https://github.com/Xpra-org/xpra/issues/3486)
    * [Capability based authentication](https://github.com/Xpra-org/xpra/issues/3575)
    * [Authentication for web server scripts](https://github.com/Xpra-org/xpra/issues/3100)
    * [OTP authentication](https://github.com/Xpra-org/xpra/issues/2906)
    * [Workaround paramiko `No existing session` error](https://github.com/Xpra-org/xpra/issues/3223)
* Encodings and latency:
    * [Option to cap picture quality](https://github.com/Xpra-org/xpra/issues/3420)
    * [Expose scaling quality](https://github.com/Xpra-org/xpra/issues/3598)
    * [NVJPEG decoder](https://github.com/Xpra-org/xpra/issues/3504) (WIP - leaks memory)
    * [AVIF encoding](https://github.com/Xpra-org/xpra/issues/3457)
    * [selective `scroll` encoding detection](https://github.com/Xpra-org/xpra/issues/3519)
* Network:
    * [SOCKS proxy connection support](https://github.com/Xpra-org/xpra/issues/2105)
    * [SSH agent forwarding](https://github.com/Xpra-org/xpra/issues/2303)
    * [proxy network performance improvement](https://github.com/Xpra-org/xpra/issues/2976)
    * [SSH workarounds for polluted stream premable](https://github.com/Xpra-org/xpra/issues/3610)
* Misc:
    * [easier xpra subcommand invocation](https://github.com/Xpra-org/xpra/issues/3371)
* Refactoring and preparation for the next LTS release:
    * [Feature deprecation](https://github.com/Xpra-org/xpra/issues/3592)
    * [Remove "app menus" support](https://github.com/Xpra-org/xpra/issues/2163)
    * [Remove ancient complicated code](https://github.com/Xpra-org/xpra/issues/3537)
    * [Simplify the build file](https://github.com/Xpra-org/xpra/issues/3577)
    * [More robust info handlers](https://github.com/Xpra-org/xpra/issues/3509)
    * [Remove scary warnings](https://github.com/Xpra-org/xpra/issues/3625)
    * [f-strings](https://github.com/Xpra-org/xpra/issues/3579)


## [4.3] 2021-12-05
* Platforms, build and packaging:
	* [arm64 support](https://github.com/Xpra-org/xpra/issues/3291), including [nvenc and nvjpeg](https://github.com/Xpra-org/xpra/issues/3378)
	* [non-system header builds (eg: conda)](https://github.com/Xpra-org/xpra/issues/3360)
	* [fixed MacOS shadow start via ssh](https://github.com/Xpra-org/xpra/issues/3343)
	* [parallel builds](https://github.com/Xpra-org/xpra/issues/3255)
	* [don't ship too may pillow plugins](https://github.com/Xpra-org/xpra/issues/3133)
	* [easier access to documentation](https://github.com/Xpra-org/xpra/issues/3015)
	* [Python 3.10 buffer api compatibility](https://github.com/Xpra-org/xpra/issues/3031)
* Misc:
	* [make it easier to silence OpenGL validation warnings](https://github.com/Xpra-org/xpra/issues/3380)
	* [don't wait for printers](https://github.com/Xpra-org/xpra/issues/3170)
	* [make it easier to autostart](https://github.com/Xpra-org/xpra/issues/3134)
	* ['clean' subcommand](https://github.com/Xpra-org/xpra/issues/3099)
	* [flexible 'run_scaled' subcommand](https://github.com/Xpra-org/xpra/issues/3303)
	* [more flexible key shortcuts configuration](https://github.com/Xpra-org/xpra/issues/3183)
* Encodings and latency:
	* [significant latency and performance improvements](https://github.com/Xpra-org/xpra/issues/3337)
	* [spng decoder](https://github.com/Xpra-org/xpra/issues/3373) and [encoder](https://github.com/Xpra-org/xpra/issues/3374)
	* [jpeg with transparency](https://github.com/Xpra-org/xpra/issues/3367)
	* [faster argb module](https://github.com/Xpra-org/xpra/issues/3361)
	* [faster nvjpeg module using CUDA, add transparency](https://github.com/Xpra-org/xpra/issues/2984)
	* [faster xshape scaling](https://github.com/Xpra-org/xpra/issues/1226)
	* [downscale jpeg and webp](https://github.com/Xpra-org/xpra/issues/3333)
	* [disable av-sync for applications without audio](https://github.com/Xpra-org/xpra/issues/3351)
	* [opaque region support](https://github.com/Xpra-org/xpra/issues/3317)
	* [show FPS on client window](https://github.com/Xpra-org/xpra/issues/3311)
	* [nvenc to use the same device context as nvjpeg](https://github.com/Xpra-org/xpra/issues/3195)
	* [nvenc disable unsupported presets](https://github.com/Xpra-org/xpra/issues/3136)
* Network:
	* [make it easier to use SSL](https://github.com/Xpra-org/xpra/issues/3299)
	* [support more AES modes: GCM, CFB and CTR](https://github.com/Xpra-org/xpra/issues/3247)
	* [forked rencodeplus encoder](https://github.com/Xpra-org/xpra/issues/3229)
* Server:
	* [shadow specific areas or monitors](https://github.com/Xpra-org/xpra/issues/3320)
	* [faster icon lookup](https://github.com/Xpra-org/xpra/issues/3326)
	* [don't trust _NET_WM_PID](https://github.com/Xpra-org/xpra/issues/3251)
	* [move all sessions to a sub-directory](https://github.com/Xpra-org/xpra/issues/3217)
	* [more reliable server cleanup](https://github.com/Xpra-org/xpra/issues/3218)
	* [better VNC support](https://github.com/Xpra-org/xpra/issues/3256)
	* [more seamless server upgrades](https://github.com/Xpra-org/xpra/issues/541)
	* [source /etc/profile](https://github.com/Xpra-org/xpra/issues/3083)
	* [switch input method to ibus](https://github.com/Xpra-org/xpra/issues/2359)


## [4.2] 2021-05-18
* [use pinentry for password prompts](https://github.com/Xpra-org/xpra/issues/3002) and [ssh prompts](https://github.com/Xpra-org/xpra/commit/2d2022d184f31f53c2328b5e5ca804e5ea46ff6c)
* [nvjpeg encoder](https://github.com/Xpra-org/xpra/issues/2984) - also requires [this commit](https://github.com/Xpra-org/xpra-html5/commit/cd846f0055276ecd9b021767a13be05a16e833eb) to the [html5 client](https://github.com/Xpra-org/xpra-html5/)
* [gui for starting remote sessions](https://github.com/Xpra-org/xpra/issues/3070)
* new subcommands: `recover`, `displays`, `list-sessions`, `clean-displays`, `clean-sockets` - [#3098](https://github.com/Xpra-org/xpra/issues/3098), [#3099](https://github.com/Xpra-org/xpra/issues/3099)
* many fixes: [window initial position](https://github.com/Xpra-org/xpra/issues/2008), [focus](https://github.com/Xpra-org/xpra/issues/2852), non-opengl paint corruption, [slow rendering on MacOS](https://github.com/Xpra-org/xpra/commit/5ad0e767441454758b111f1c80baf49c10b964e8), build scripts, [handle smooth scroll events with wayland clients](https://github.com/Xpra-org/xpra/issues/3127), always lossy screen updates for terminals, [clipboard timeout](https://github.com/Xpra-org/xpra/issues/3086), [peercred auth options](https://github.com/Xpra-org/xpra/commit/e401e650c18974288d71cebc6491970698560a9f)
* support multiple clients using mmap simultaneously [with non-default file paths](https://github.com/Xpra-org/xpra/commit/ef936f461996915547141e8d02c15a57516d5ff0)
* [only synchronize xsettings with seamless servers](https://github.com/Xpra-org/xpra/commit/f7cbb40230ed5170859f5b5ea6cbd27ded3d3d02)
* automatic desktop scaling is now [disabled](https://github.com/Xpra-org/xpra/commit/092800cbe44716fb0adaf842de5bc95a6329527a)
* workaround for [gnome applications starting slowly](https://github.com/Xpra-org/xpra/issues/3109)

## [4.1] 2021-02-26
* Overhauled container based [build system](https://github.com/Xpra-org/xpra/tree/master/packaging/buildah)
* [Splash screen](https://github.com/Xpra-org/xpra/issues/2540)
* [`run_scaled` utility script](https://github.com/Xpra-org/xpra/issues/2813)
* Client:
	* [header bar option](https://github.com/Xpra-org/xpra/issues/2539) for window control menu
	* generate a [qrcode](https://github.com/Xpra-org/xpra/issues/2627) to connect
	* show all [keyboard shortcuts](https://github.com/Xpra-org/xpra/issues/2779)
	* [progress bar](https://github.com/Xpra-org/xpra/issues/2678) for file transfers
	* GTK cairo backend support for [more native bit depths](https://github.com/Xpra-org/xpra/issues/2839)
	* [disable xpra's keyboard shortcuts](https://github.com/Xpra-org/xpra/issues/2739) from the system tray menu
	* automatically [include the server log](https://github.com/Xpra-org/xpra/issues/2570) in bug reports
* OpenGL client backend:
	* render at [fixed bit depths](https://github.com/Xpra-org/xpra/issues/2826) with the `pixel-depth` option
	* support [more bit depths](https://github.com/Xpra-org/xpra/issues/2828)
* Clipboard:
	* [MacOS support](https://github.com/Xpra-org/xpra/issues/273) for images, more text formats, etc
	* [MS Windows](https://github.com/Xpra-org/xpra/issues/2619) support for images
	* [wayland](https://github.com/Xpra-org/xpra/issues/2927) clients
* Server:
	* [faster server startup](https://github.com/Xpra-org/xpra/issues/2815)
	* [`xpra list-windows`](https://github.com/Xpra-org/xpra/issues/2700) subcommand
	* new window control commands: [move - resize](https://github.com/Xpra-org/xpra/issues/2774), [map - unmap](https://github.com/Xpra-org/xpra/issues/3028)
	* remote logging: [from server to client](https://github.com/Xpra-org/xpra/issues/2749)
	* support [window re-stacking](https://github.com/Xpra-org/xpra/issues/2896)
* `xpra top`:
	* [show pids, shortcuts](https://github.com/Xpra-org/xpra/issues/2601)
	* more details in the [list view](https://github.com/Xpra-org/xpra/issues/2553)
	* show [speed and quality](https://github.com/Xpra-org/xpra/issues/2719)
* Display:
	* bumped maximum resolution [beyond 8K](https://github.com/Xpra-org/xpra/issues/2628)
	* [set the initial resolution](https://github.com/Xpra-org/xpra/issues/2772) more easily using the 'resize-display' option
* Encoding:
	* server side picture [downscaling](https://github.com/Xpra-org/xpra/issues/2052)
	* [libva](https://github.com/Xpra-org/xpra/issues/451) hardware accelerated encoding
	* NVENC [30-bit](https://github.com/Xpra-org/xpra/issues/1308) accelerated encoding
	* vpx [30-bit](https://github.com/Xpra-org/xpra/issues/1310)
	* x264 [30-bit](https://github.com/Xpra-org/xpra/issues/1462)
	* faster [30-bit RGB subsampling](https://github.com/Xpra-org/xpra/issues/2773)
	* scroll encoding now handled [more generically](https://github.com/Xpra-org/xpra/issues/2810)
	* [black and white](https://github.com/Xpra-org/xpra/issues/1713) mode
* Network:
	* [IGD / UPNP](https://github.com/Xpra-org/xpra/issues/2417)
	* [SO_KEEPALIVE](https://github.com/Xpra-org/xpra/issues/2420) option
	* clients can be [queried](https://github.com/Xpra-org/xpra/issues/2743) and [controlled](https://github.com/Xpra-org/xpra/issues/2856) using local sockets
	* specify connection attributes [using the connection string](https://github.com/Xpra-org/xpra/issues/2794)
	* [nested SSH tunnels](https://github.com/Xpra-org/xpra/issues/2867)
	* websocket [header modules](https://github.com/Xpra-org/xpra/issues/2874)
	* [specify the socket type](https://github.com/Xpra-org/xpra/issues/2914) with socket activation
	* expose the [packet flush flag](https://github.com/Xpra-org/xpra/issues/2975)
	* [`xpra shell`](https://github.com/Xpra-org/xpra/issues/2750) subcommand for interacting with processes in real time
	* [custom group sockets directory](https://github.com/Xpra-org/xpra/issues/2907) permissions and name
* Testing:
	* better [test coverage](https://github.com/Xpra-org/xpra/issues/2598)
	* [cleanup output](https://github.com/Xpra-org/xpra/issues/2938)

## [4.0] 2020-05-10
* Drop support for:
    * Python 2, GTK2
    * legacy versions (pre 1.0)
    * weak authentication
* Network, per socket options:
    * authentication and encryption
    * ssl
    * ssh
    * bind options for client
* make it easier to send files from the server
* xpra toolbox subcommand
* xpra help subcommand
* xpra top new features
* faster startup
* signal handling fixes
* smoother window resizing
* refactoring and testing
    * unit tests coverage and fixes
    * completely skip loading unused features at runtime
    * get rid of capabilities data after parsing it
    * better module dependency separation
    * don't convert to a string before we need it
* more useful window and tray title
* make it easier to source environment
* disable desktop animations in desktop mode
* automatic start-or-upgrade, automatic X11 display rescue
* support MS Windows OpenSSH server to start shadow
* more selective use of OpenGL acceleration in client
* expose server OpenGL capabilities
* cleaner HTML5 syntax


## [3.0] 2019-09-21
* Python 3 port complete, now the default: [#1571](https://github.com/Xpra-org/xpra/issues/1571), [#2195](https://github.com/Xpra-org/xpra/issues/2195)
* much nicer HTML5 client user interface: [#2269](https://github.com/Xpra-org/xpra/issues/2269)
* Window handling:
    * smoother window resizing: [#478](https://github.com/Xpra-org/xpra/issues/478) (OpenGL)
    * honouring gravity: [#2217](https://github.com/Xpra-org/xpra/issues/2217)
    * lock them in readonly mode: [#2137](https://github.com/Xpra-org/xpra/issues/2137)
* xpra top subcommand: [#2348](https://github.com/Xpra-org/xpra/issues/2348)
* faster startup:
    * [#2347](https://github.com/Xpra-org/xpra/issues/2347) faster client startup
    * [#2341](https://github.com/Xpra-org/xpra/issues/2341) faster server startup
* OpenGL:
    * more reliable driver probing: [#2204](https://github.com/Xpra-org/xpra/issues/2204)
    * cursor paint support: [#1497](https://github.com/Xpra-org/xpra/issues/1497)
    * transparency on MacOS: [#1794](https://github.com/Xpra-org/xpra/issues/1794)
* Encoding:
    * lossless window scrolling: [#1320](https://github.com/Xpra-org/xpra/issues/1320)
    * scrolling acceleration for non-OpenGL backends: [#2295](https://github.com/Xpra-org/xpra/issues/2295)
    * harden image parsing: [#2279](https://github.com/Xpra-org/xpra/issues/2279)
    * workaround slow video encoder initialization (ie: NVENC) using replacement frames: [#2048](https://github.com/Xpra-org/xpra/issues/2048)
    * avoid loading codecs we don't need: [#2344](https://github.com/Xpra-org/xpra/issues/2344)
    * skip some CUDA devices, speedup enumeration: [#2415](https://github.com/Xpra-org/xpra/issues/2415)
* Clipboard:
    * new native clipboard implementations for all platforms: [#812](https://github.com/Xpra-org/xpra/issues/812)
    * HTML5 asynchronous clipboard: [#1844](https://github.com/Xpra-org/xpra/issues/1844)
    * HTML5 support for copying images: [#2312](https://github.com/Xpra-org/xpra/issues/2312) (with watermarking)
    * brotli compression for text data: [#2289](https://github.com/Xpra-org/xpra/issues/2289)
* Authentication:
    * modular client authentication handlers: [#1796](https://github.com/Xpra-org/xpra/issues/1796)
    * mysql authentication module: [#2287](https://github.com/Xpra-org/xpra/issues/2287)
    * generic SQL authentication module: [#2288](https://github.com/Xpra-org/xpra/issues/2288)
* Network:
    * client listen mode: [#1022](https://github.com/Xpra-org/xpra/issues/1022)
    * retry to connect until it succeeds or times out: [#2346](https://github.com/Xpra-org/xpra/issues/2346)
    * mdns TXT attributes updated at runtime: [#2187](https://github.com/Xpra-org/xpra/issues/2187)
    * zeroconf fixes: [#2317](https://github.com/Xpra-org/xpra/issues/2317)
    * drop pybonjour: [#2297](https://github.com/Xpra-org/xpra/issues/2297)
    * paramiko honours IdentityFile: [#2282](https://github.com/Xpra-org/xpra/issues/2282), handles SIGINT better: [#2378](https://github.com/Xpra-org/xpra/issues/2378)
    * proxy server fixes for ssl and ssh sockets: [#2399](https://github.com/Xpra-org/xpra/issues/2399), remove spurious options: [#2193](https://github.com/Xpra-org/xpra/issues/2193)
    * proxy ping and timeouts: [#2408](https://github.com/Xpra-org/xpra/issues/2408)
    * proxy dynamic authentication: [#2261](https://github.com/Xpra-org/xpra/issues/2261)
* Automated Testing:
    * test HTML5 client: [#2231](https://github.com/Xpra-org/xpra/issues/2231)
    * many new mixin tests: [#1773](https://github.com/Xpra-org/xpra/issues/1773) (and bugs found)
* start-new-commands is now enabled by default: [#2278](https://github.com/Xpra-org/xpra/issues/2278), and the UI allows free text: [#2221](https://github.com/Xpra-org/xpra/issues/2221)
* basic support for native GTK wayland client: [#2243](https://github.com/Xpra-org/xpra/issues/2243)
* forward custom X11 properties: [#2311](https://github.com/Xpra-org/xpra/issues/2311)
* xpra launcher visual feedback during connection: [#1421](https://github.com/Xpra-org/xpra/issues/1421), sharing option: [#2115](https://github.com/Xpra-org/xpra/issues/2115)
* "Window" menu on MacOS: [#1808](https://github.com/Xpra-org/xpra/issues/1808)


## [2.5] 2019-03-19
* Python 3 port mostly complete, including packaging for Debian
* pixel compression and bandwidth management:
    * better recovery from network congestion
    * distinguish refresh from normal updates
    * better tuning for mmap connections
    * heuristics improvements
    * use video encoders more aggressively
    * prevent too many delayed frames with x264
    * better video region detection with opengl content
* better automatic tuning for client applications
    * based on application categories
    * application supplied hints
    * application window encoding hints
    * using environment variables and disabling video
* HTML5 client improvements
* Client improvements:
    * make it easier to start new commands, provide start menu
    * probe OpenGL in a subprocess to detect and workaround driver crashes
    * use appindicator if available
* Packaging:
    * merge xpra and its dependencies into the ​MSYS2 repository
    * ship fewer files in MS Windows installers
    * partial support for parallel installation of 32-bit and 64-bit version on MS Windows
    * MacOS library updates
    * CentOS 7: libyu## [] and turbojpeg
    * Windows Services for Linux (WSL) support
    * Fedora 30 and Ubuntu Disco support
    * Ubuntu HWE compatibility (manual steps required due to upstream bug)
* Server improvements:
    * start command on last client exit
    * honour minimum window size
    * Python 3
    * upgrade-desktop subcommand
* Network layer:
    * less copying
    * use our own websocket layer
    * make it easier to install mdns on MS Windows
    * make mmap group configurable
    * TCP CORK support on Linux
* SSH transport:
    * support .ssh/config with paramiko backend
    * connecting via ssh proxy hosts
* SSHFP with paramiko:
    * clipboard: restrict clipboard data transfers size
    * audio: support wasapi on MS Windows
* code cleanups, etc
	

## [2.4] 2018-10-13
* SSH client integration (paramiko)
* builtin server support for TCP socket upgrades to SSH (paramiko)
* automatic TCP port allocation
* expose desktop-sessions as VNC via mdns
* add zeroconf backend
* register more URL schemes
* window content type heuristics configuration
* use content type it to better tune automatic encoding selection
* automatic video scaling
* bandwidth-limit management in video encoders
* HTML5 client mpeg1 and h264 decoding
* HTML5 client support for forwarding of URL open requests
* HTML5 client Internet Explorer 11 compatibility
* HTML5 client toolbar improvements
* HTML5 fullscreen mode support
* limit video dimensions to cap CPU and bandwidth usage
* keyboard layout handling fixes
* better memory management and resource usage
* new default GUI welcome screen
* desktop file for starting shadow servers more easily
* clipboard synchronization with multiple clients
* use notifications bubbles for more important events
* workarounds for running under Wayland with GTK3
* modal windows enabled by default
* support xdg base directory specification and socket file time
* improved python3 support (still client only)
* multi-window shadow servers on MacOS and MS Windows
* buildbot upgrade
* more reliable unit tests
* fixes and workarounds for Java client applications
* locally authenticated users can shutdown proxy servers
* restrict potential privileged information leakage
* enhanced per-client window filtering
* remove extra pixel copy in opengl enabled client
* clip pointer events to the actual window content size
* new platforms: Ubuntu Cosmic, Fedora 29


## [2.3] 2018-05-08
* stackable authentication modules
* tcp wrappers authentication module
* gss, kerberos, ldap and u2f authentication modules
* request access to the session
* pulseaudio server per session to prevent audio leaking
* better network bandwidth utilization and congestion management
* faster encoding and decoding: YUV for webp and jpeg, encoder hints, better vsync
* notifications actions forwarding, custom icons, expose warnings
* upload notification and management
* shadow servers multi window mode
* tighter client OS integratioin
* client window positioning and multi-screen support
* unique application icon used as tray icon
* multi stop or attach
* control start commands
* forward signals sent to windows client side
* forward requests to open URLs or files on the server side
* html5 client improvements: top bar, debugging, etc
* custom http headers, support content security policy
* python3 port improvements
* bug fixes: settings synchronization, macos keyboard mapping, etc
* packaging: switch back to ffmpeg system libraries, support GTK3 on macos
* structural improvements: refactoring, fewer synchronized X11 calls, etc


## [2.2] 2017-12-11
* support RFB clients (ie: VNC) with bind-rfb or rfb-upgrade options
* UDP transport (experimental) with bind-udp and udp://host:port URLs
* TCP sockets can be upgrade to Websockets and / or SSL, RFB
* multiple bind options for all socket types supported: tcp, ssl, ws, wss, udp, rfb
* bandwidth-limit option, support for very low bandwidth connections
* detect network performance characteristics
* "xpra sessions" browser tool for both mDNS and local sessions
* support arbitrary resolutions with Xvfb (not with Xdummy yet)
* new OpenGL backends, with support for GTK3 on most platforms
	   and window transparency on MS Windows
* optimized webp encoding, supported in HTML5 client
* uinput virtual pointer device for supporting fine grained scrolling
* connection strings now support the standard URI format protocol://host:port/
* rencode is now used by default for the initial packet
* skip sending audio packets when inactive
* improved support for non-us keyboard layouts with non-X11 clients
* better modifier key support on Mac OS
* clipboard support with GTK3
* displayfd command line option
* cosmetic system tray menu layout changes
* dbus service for the system wide proxy server (stub)
* move mmap file to $XDG_RUNTIME_DIR (where applicable)
* password prompt dialog in client
* fixed memory leaks


## [2.1] 2017-07-24
* improve system wide proxy server, logind support on, socket activation
* new authentication modules:
    * new posix peercred authentication module (used by system wide proxy)
    * new sqlite authentication module
* split packages for RPM, MS Windows and Mac OS
* digitally signed MS Windows installers
* HTML5 client improvements:
    * file upload support
    * better non-us keyboard and language support
    * safe HMAC authentication over HTTP, re-connection etc
    * more complete window management, (pre-)compression (zlib, brotli)
    * mobile on-screen keyboard
    * audio forwarding for IE
    * remote drag and drop support
* better Multicast DNS support, with a GUI launcher
* improved image depth / deep color handling
* desktop mode can now be resized easily
* any window can be made fullscreen (Shift+F11 to trigger)
* Python3 GTK3 client is now usable
* shutdown the server from the tray menu
* terminate child commands on server shutdown
* macos library updates: [#1501](https://github.com/Xpra-org/xpra/issues/1501), support for virtual desktops
* NVENC SDK version 8 and HEVC support
* Nvidia capture SDK support for fast shadow servers
* shadow servers improvements: show shadow pointer in opengl client
* structural improvements and important bug fixes


## [2.0] 2017-03-17
* dropped support for outdated OS and libraries (long list)
* 64-bit builds for MS Windows and MacOSX
* MS Windows MSYS2 based build system with fully up to date libraries
* MS Windows full support for named-pipe connections
* MS Windows and MacOSX support for mmap transfers
* more configurable mmap options to support KVM's ivshmem
* faster HTML5 client, now packaged separately (RPM only)
* clipboard synchronization support for the HTML5 client
* faster window scrolling detection, bandwidth savings
* support more screen bit depths: 8, 16, 24, 30 and 32
* support 10-bit per pixel rendering with the OpenGL client backend
* improved keyboard mapping support when sharing sessions
* faster native turbojpeg codec
* OpenGL enabled by default on more chipsets, with better driver sanity checks
* better handling of tablet input devices (multiple platforms and HTML5 client)
* synchronize Xkb layout group
* support stronger HMAC authentication digest modes
* unit tests are now executed automatically on more platforms
* fix python-lz4 0.9.0 API breakage
* fix html5 visual corruption with scroll paint packets


## [1.0] 2016-12-06
* SSL socket support
* IANA assigned default port 14500 (so specifying the TCP port is now optional)
* include a system-wide proxy server service on our default port, using system authentication
* MS Windows users can start a shadow server from the start menu, which is also accessible via http
* list all local network sessions exposed via mdns using xpra list-mdns
* the proxy servers can start new sessions on demand
* much faster websocket / http server for the HTML5 client, with SSL support
* much improved HTML client, including support for native video decoding
* VNC-like desktop support: "xpra start-desktop"
* pointer grabs using Shift+Menu, keyboard grabs using Control+Menu
* window scrolling detection for much faster compression
* server-side support for 10-bit colours
* better automatic encoding selection and video tuning, support H264 b-frames
* file transfer improvements
* SSH password input support on all platforms in launcher
* client applications can trigger window move and resize with MS Windows and Mac OS X clients
* geometry handling improvements, multi-monitor, fullscreen
* drag and drop support between application windows
* colour management synchronisation (and DPI, workspace, etc)
* the configuration file is now split into multiple logical parts, see /etc/xpra/conf.d
* more configuration options for printers
* clipboard direction restrictions
* webcam improvements: better framerate, device selection menu
* audio codec improvements, new codecs, mpeg audio
* reliable video support for all Debian and Ubuntu versions via private ffmpeg libraries
* use XDG_RUNTIME_DIR if possible, move more files to /run (sockets, log file)
* build and packaging improvements: minify during build: rpm "python2", netbsd v4l
* selinux policy for printing
* Mac OS X PKG installer now sets up ".xpra" file and "xpra:" URL associations
* Mac OS X remote shadow start support (though not all versions are supported)


## [0.17.5] 2016-07-13
* fix webcam skewed picture
* fix size calculations for the 1 pixel bottom edge of video areas
* fix heavy import with side effects for shadow servers
* fix MS Windows shadow servers picture corruption
* fix jpeg wrongly included in auto-refresh encodings
* fix compatibility with ffmpeg 3.1+, warn but don't fail
* fix socket-dir option not being honoured
* fix log dir in commented out Xvfb example
* fix build on some non US locales


## [0.17.4] 2016-06-27
* fix severe regression in damage handling
* fix lossless refresh causing endless loops
* fix path stripping during packaging
* fix password leak in server log file
* fix keyboard layout change handling
* fix openSUSE RPM packaging dependencies
* fix video region API stickiness
* fix application iconification support
* fix XShape performance when scaling
* fix file transfer packet handling and checksum validation
* fix webcam forwarding
* fix spurious pulseaudio exit message on shutdown
* CUDA 8 and Pascal GPU optimization support
* disable webp (black rectangles with some versions)


## [0.17.3] 2016-06-03
* fix logging errors with libyu## [] module (hiding real errors)
* fix memory handling in error cases with x264 encoder
* fix video encoder and colourspace converter leak
* fix rare delta encoding errors
* fix dbus x11 dependency in RPM packaging
* fix dependencies for RHEL 7.0
* fix DPI option miscalculation when used from the client
* fix window aspect ratio hints handling
* fix stripping of temporary build paths
* fix sound subprocess stuck in paused state after an early error
* fix H264 decoding in HTML5 client (disabled for now)
* fix AES padding errors with HTML5 client
* fix spurious import statements in NVENC codecs
* fix crashes in X11 keyboard handling
* fix compatibility with newer GCC versions
* fix OSX and win32 shadow server key mappings
* fix OSX shadow server disconnections with invalid RGB packet data
* fix OSX shadow server crashes with webp
* fix OSX shadow server errors with opus sound codec (disable it)
* fix RGB compression algorithm reported in logging


## [0.17.2] 2016-05-14
* fix suse leap builds (no python3 because os missing dependencies)
* fix aspect-ratio hint handling
* fix sound queue state not getting updated
* fix socket protocol and family information reported
* fix scratchy sound with GStreamer 0.10 (ie: CentOS 6.x)
* fix handling of DPI command line switch client side
* fix printer requests wrongly honoured when printing is disabled
* fix error in websockify error handler
* fix missing matroska container on OSX
* fix Webcam and GTK info scripts on OSX


## [0.17.1] 2016-05-02
* fix SSH error handler
* fix SSH connections with tcsh
* fix launcher GUI with SSH mode
* fix RPM packaging for automatic system installation
* fix / workaround bug in Xorg server 1.18.1 and later
* fix unhelpful systray GDK warning with some desktop environments
* fix duplicate socket paths listed
* fix clipboard issues: timeouts and re-enabling from systray
* fix frame extents warning message to blame the culprit
* fix installation alert message format on Windows XP


## [0.17.0] 2016-04-18
* GStreamer 1.6.x on MS Windows and OSX
* opus is now the default sound codec
* microphone and speaker forwarding no longer cause sound loops
* new sound container formats: matroska, gdp
* much improved shadow servers, especially for OSX and MS Windows
* use newer Plink SSH with Windows Vista onwards
* OSX PKG installer, with file association
* libyu## [] codec for faster colourspace conversion
* NVENC v6, HEVC hardware encoding
* xvid mpeg4 codec
* shadow servers now expose a tray icon and menu
* improved tablet input device support on MS Windows
* improved window geometry handling
* OSX dock clicks now restore existing windows
* OSX clipboard synchronization menu
* new encryption backend: python-cryptography, hardware accelerated AES
* the dbus server can now be started automatically
* support for using /var/run on Linux and multiple sockets
* support for AF_VSOCK virtual networking
* broadcast sessions via mDNS on MS Windows and OSX
* window geometry fixes
* window close event is now configurable, automatically disconnects
* webcam forwarding (limited scope)
* SELinux policy improvements (still incomplete)
* new event based start commands: after connection / on connection
* split file authentication module
* debug logging and message improvements


## [0.16.0] 2015-11-13
* remove more legacy code, cleanups, etc
* switch to GStreamer 1.x on most platforms
* mostly gapless audio playback
* audio-video synchronization
* zero copy memoryview buffers (Python 2.7 and later), safer read-only buffers
* improved vp9 support
* handling of very high client resolutions (8k and above)
* more reliable window positioning and geometry
* add more sanity checks to codecs and csc modules
* network and protocol improvements: safety checks, threading
* encryption improvements: support TCP only encryption, `PKCS#7` padding
* improved printer forwarding
* improved DPI and anti-alias synchronization and handling (incomplete)
* better multi-monitor support
* support for screen capture tools (disabled by default)
* automatic desktop scaling to save bandwidth and CPU (upscale on client)
* support remote SSH start without specifying a display
* support multiple socket directories
* lz4 faster modes with automatic speed tuning
* server file upload from system tray
* new subcommand: "xpra showconfig"
* option to select a specific clipboard to synchronize with (MS Windows only)
* faster OpenGL screen updates: group screen updates
* dbus server for easier runtime control
* replace calls to setxkbmap with native X11 API
* XShm for override-redirect windows and shadow servers
* faster X11 shadow servers
* XShape forwarding for X11 clients
* improved logging and debugging tools, fault injection
* more robust error handling and recovery from client errors
* NVENC support for MS Windows shadow servers


## [0.15.8] 2015-11-10
* fix missing files from build clean target
* fix unnecessary auto-refresh events
* fix x265 encoder
* fix libvpx bitrate calculations, reduce logging spam
* fix validation of mmap security token
* fix handling of file transfers before authentication (disallowed)
* fix handling of requests to open files (honour command line / config flag)
* fix MS Windows multiple monitor bug (when primary monitor is re-added)
* fix video encoding automatic selection for encoders that accept RGB directly
* fix the session info sound graphs when sound stops
* fix RPM packaging of the cups backend
* fix the speed and quality values reported to the clients for x264 encoder
* fix OSX El Capitan sound compatibility issue
* fix codec import error handler
* fix compatibility with Python Pillow 3.0.0 (logging issue)
* fix support for Ubuntu Vivid (Xorg still unusable)
* fix batch delay heuristics during resizing and queue overload
* fix "always batch" mode
* fix missing network-send-speed accounting
* fix error in override redirect window geometry handling
* fix invalid error logging call
* fix error in XSettings handling causing connection failures
* fix race condition causing corrupted video streams
* fix unnecessary double refresh on client decoding error
* fix encoding bug triggered when dependencies are missing
* fix window size hints handling
* support Xorg location and arguments required by Arch Linux
* improved lz4 version detection workaround code
* support Xft/DPI
* safer OSX power event handling code
* workaround clients supplying a password when none is required
* log OpenGL driver information
* clamp desktop size to the maximum screen size
* avoid potential errors with bytes-per-pixel confusion with rgb modes
* disable workspace support by default (compatibility issues with some WM)
* always watch for property changes, even without workspace support
* workaround clients supplying a password when none is required
* export shadow servers flag
* run the window opengl cleanup code


## [0.15.7] 2015-10-13
* fix inband info requests
* fix monitor hotplugging workaround code
* fix OSX menus which should not be shown
* fix cursor lookup by name in local theme
* fix max-size support on MS Windows
* fix max-size handling for windows without any constraints (all platforms)
* fix repaint when using the magic key to toggle window borders
* fix iconification handling
* fix connection error when there are XSettings already present
* fix parsing of invalid display structures
* fix video region detection after resize
* fix vpx quality setting
* fix cursor crashes on Ubuntu
* don't show opengl toggle menu if opengl is not supported
* add new common X11 modes (4k, 5k, etc)
* add missing logging category for x265 (fixes warnings on start)


## [0.15.6] 2015-09-13
* fix missing auth argument with Xdummy
* fix oversize print jobs causing disconnections
* fix server-side copy of the client's desktop dimensions
* fix X11 client errors when window managers clear the window state
* fix spurious warnings if X11 desktop properties are not present
* fix server failing to report sound failures (dangling process)
* fix paint errors with cairo backing
* fix window positioning issues when monitors are added (osx and win32)


## [0.15.5] 2015-08-19
* fix encryption not enabled when pycrypto is missing: error out
* fix encryption information leak, free network packets after use
* fix authentication plugins
* fix latency with many sound codecs: vorbis, flac, opus, speex
* fix the desktop naming code (worked by accident)
* fix OpenGL errors with windows too big for the driver
* fix some subcommands when encryption is enabled
* fix spurious errors on closed connections
* fix incorrect colours using CSC Cython fallback module
* fix size limits on Cython fallback module
* fix some invalid Xorg dummy modelines
* fix aspect ratio not honoured and associated warnings
* fix printing file compression
* fix errors in packet layer accounting
* fix regression in python-lz4 version guessing code
* fix RPM packaging: prefer our private libraries to the system ones
* fix pactl output parsing
* fix error on Posix desktop environments without virtual desktops
* fix unlikely connection closing errors
* fix value overflows when unpremultiplying alpha channel
* ship a default configuration file on OSX
* try not to downscale windows from shadow servers
* add vpx-xpra to the RPM dependency list so we get VPX 1.9 support
* make it possible to generate the EXE installer without running it
* allow the user to remove some atoms from _NET_SUPPORTED
* show maximum OpenGL texture size in diagnostics and bug reports
* minor python3 fixes


## [0.15.4] 2015-08-02
* fix delta compression errors
* fix VP8 and VP9 performance when speed command line option is used
* fix application deadlocks on exit
* fix NVENC on cards with over 4GB of RAM
* fix csc Cython red and blue colours swapped on little endian systems
* fix byteswapping fallback code
* fix cleanup error on MS Windows, preventing process termination
* fix pulseaudio device count reported
* fix timer warnings in GTK2 notifier (mostly used on OSX)
* fix sound communication errors not causing subprocess termination
* fix Xorg path detection for Fedora 22 onwards
* fix invalid list of output colorspaces with x264
* fix bug report tool window so it can be used more than once
* fix bug report tool log file error with Vista onwards
* fix bug report screenshots on MS Windows with multiple screens
* fix shadow mode on MS Windows with multiple screens
* fix OpenCL csc module with Python3
* fix OpenCL platform selection override
* fix Python3 Pillow encoding level (must be an integer)
* fix capture of subprocesses return code
* fix Xvfb dependencies for Ubuntu
* fix ldconfig warning on Debian and Ubuntu
* fix warnings with X11 desktop environments without virtual desktops
* fix use of deprecated ffmpeg enum names
* fix client error if built without webp support
* include the CUDA pre-compiled kernels on Debian / Ubuntu (NVENC)
* packaging fixes for printing on Debian / Ubuntu
* updated dependency list for Debian and Ubuntu distros
* don't require a nonsensical display name on OSX and win32
* safer x264 API initialization call
* safer OpenGL platform checks (prevents crashes with wine)
* safer NVENC API call
* safer lz4 version checking code
* workaround invalid "help" options in config files
* ensure any client decoding errors cause a window refresh
* MS Windows build environment cleanup
* Fedora: update PyOpenGL package dependency


## [0.15.3] 2015-07-07
* fix invalid X11 atom
* fix unhandled failure code from libav
* fix default socket permissions when config file is missing
* fix error handling for missing cuda kernels
* fix OpenGL paint early errors
* fix "print" control command with multiple clients
* skip sending invalid packet to client for the "name" control command
* more helpful dpi warning
* support connecting to named unix domain sockets
* OpenGL option can force enable despite platform checks
* replace unsafe deprecated API call in HTML5 client
* more reliable and clean shutdown of connections and threads
* log internal system failures as errors


## [0.15.2] 2015-06-28
* fix rgb encodings can use speed setting
* fix propagation of dynamic attributes for OR windows
* fix invalid warnings in parsing client connection options
* fix handling of the window decorations flag
* fix missing lock around Python logger callback
* fix size-hints with shadow servers
* fix max-size switch
* fix sound process communication errors during failures
* fix invalid options shown in default config file
* add missing file to clean list
* skip unnecessary workarounds with GTK3 client
* cleaner thread cleanup on server exit
* use the safer and slower code with non-OpenGL clients


## [0.15.1] 2015-06-18
* fix window transparency
* fix displayfd Xorg version check: require version 1.13
* fix GUI debug script on OSX
* fix typo in list of supported X11 atoms
* fix exit-with-children: support sharing mode
* fix html option for client only builds
* fix pulseaudio not killed on exit on Ubuntu
* fix signal leak when client disconnects
* include shared mime info file mapping
* blacklist Ubuntu Vivid, which broke Xdummy, again
* don't reject clients providing a password when none is expected
* raise maximum clipboard requests per second to 20
* remove old VP9 performance warnings


## [0.15.0] 2015-04-28
* printer forwarding
* functional HTML5 client
* add session idle timeout switch
* add html command line switch for easily setting up an HTML5 xpra server
* dropped support for Python 2.5 and older, allowing many code cleanups and improvements
* include manual in html format with MS Windows and OSX builds
* add option to control socket permissions (easier setup of containers)
* client log output forwarding to the server
* fixed workarea coordinates detection for MS Windows clients
* improved video region detection and handling
* more complete support for window states (keep above, below, sticky, etc..) and general window manager responsibilities
* allow environment variables passed to children to be specified in the config files
* faster reformatting of window pixels before compression stage
* support multiple delta regions and expire them (better compression)
* allow new child commands to be started on the fly, also from the client's system tray (disabled by default)
* detect mismatch between some codecs and their shared library dependencies
* NVENC SDK support for versions 4 and 5, YUV444 and lossless mode
* libvpx support for vp9 lossless mode, much improved performance tuning
* add support for child commands that do not interfere with "exit-with-children"
* add scaling command line and config file switch for controlling automatic scaling aggressiveness
* sound processing is now done in a separate process (lower latency, and more reliable)
* add more control over sound command line options, so sound can start disabled and still be turned on manually later
* add command line option for selecting the sound source (pulseaudio, alsa, etc)
* show sound bandwidth usage
* better window icon forwarding, especially for non X11 clients
* optimized OpenGL rendering for X11 clients
* handle screen update storms better
* window group-leader support on MS Windows (correct window grouping in the task bar)
* GTK3 port improvements (still work in progress)
* added unit tests which are run automatically during packaging
* more detailed information in xpra info (cursor, CPU, connection, etc)
* more detailed bug report information
* more minimal MS Windows and OSX builds


## [0.14.0] 2014-08-14
* support for lzo compression
* support for choosing the compressors enabled (lz4, lzo, zlib)
* support for choosing the packet encoders enabled (bencode, rencode, yaml)
* support for choosing the video decoders enabled
* built in bug report tool, capable of collecting debug information
* automatic display selection using Xorg "-displayfd"
* better video region support, increased quality for non-video regions
* more reliable exit and cleanup code, hooks and notifications
* prevent SSH timeouts on login password or passphrase input
* automatic launch the correct tool on MS Windows
* OSX: may use the Application Services folder for a global configuration
* removed python-webm, we now use the native cython codec only
* OpenCL: warn when AMD icd is present (causes problems with signals)
* better avahi mDNS error reporting
* better clipboard compression support
* better packet level network tuning
* support for input methods
* xpra info cleanups and improvements (show children, more versions, etc)
* integrated keyboard layout detection on *nix
* upgrade and shadow now ignore start child
* improved automatic encoding selection, also faster
* keyboard layout selection via system tray on *nix
* more Cython compile time optimizations
* some focus issues fixed


## [0.13.9] 2014-08-13
* fix clipboard on OSX
* fix remote ssh start with start-child issues
* use secure "compare_digest" if available
* fix crashes in codec cleanup
* fix video encoding fallback code
* fix fakeXinerama setup wrongly skipped in some cases
* fix connection failures with large screens and uncompressed RGB
* fix Ubuntu trustyi Xvfb configuration
* fix clipboard errors with no data
* fix opencl platform initialization errors


## [0.13.8] 2014-08-06
* fix server early exit when pulseaudio terminates
* fix SELinux static codec library label (make it persistent)
* fix missed auto-refresh when batching
* fix disabled clipboard packets coming through
* fix cleaner client connection shutdown sequence and exit code
* fix resource leak on connection error
* fix potential bug in fallback encoding selection
* fix deadlock on worker race it was meant to prevent
* fix remote ssh server start timeout
* fix avahi double free on exit
* fix png and jpeg painting via gdk pixbuf (when PIL is missing)
* fix webp refresh loops
* honour lz4-off environment variable
* fix proxy handling of raw RGB data for large screen sizes
* fix potential error from missing data in client packets


## [0.13.7] 2014-07-10
* fix x11 server pixmap memory leak
* fix speed and quality values range (1 to 100)
* fix nvenc device allocation errors
* fix unnecessary refreshes with nvenc
* fix "initenv" compatibility with older servers
* don't start child when upgrading or shadowing


## [0.13.6] 2014-06-14
* fix compatibility older versions of pygtk (centos5)
* fix compatibility with python 2.4 (centos5)
* fix AltGr workaround with win32 clients
* fix some missing keys with 'fr' keyboard layout (win32)
* fix installation on systems without python-glib (centos5)
* fix Xorg version detection for Fedora rawhide


v0.13.5-3 2014-06-14
* re-fix opengl compatibility


## [0.13.5] 2014-06-13
* fix use correct dimensions when evaluating video
* fix invalid latency statistics recording
* fix auto-refresh wrongly cancelled
* fix connection via nested ssh commands
* fix statically linked builds of swscale codec
* fix system tray icons when upgrading server
* fix opengl compatibility with older libraries
* fix ssh connection with shells not starting in home directory
* fix keyboard layout change forwarding


## [0.13.4] 2014-06-10
* fix numeric keypad period key mapping on some non-us keyboards
* fix client launcher GUI on OSX
* fix remote ssh start with clean user account
* fix remote shadow start with automatic display selection
* fix avoid scaling during resize
* fix changes of speed and quality via xpra control (make it stick)
* fix xpra info global batch statistics
* fix focus issue with some applications
* fix batch delay use


## [0.13.3] 2014-06-05
* fix xpra upgrade
* fix xpra control error handling
* fix window refresh on inactive workspace
* fix slow cursor updates
* fix error in rgb strict mode
* add missing x11 server type information


## [0.13.2] 2014-06-01
* fix painting of forwarded tray
* fix initial window workspace
* fix launcher with debug option in config file
* fix compilation of x265 encoder
* fix infinite recursion in cython csc module
* don't include sound utilities when building without sound


## [0.13.1] 2014-05-28
* honour lossless encodings
* fix avcodec2 build for Debian jessie and sid
* fix pam authentication module
* fix proxy server launched without a display
* fix xpra info data format (wrong prefix)
* fix transparency with png/L mode
* fix loss of transparency when toggling OpenGL
* fix re-stride code for compatibility with ancient clients
* fix timer reference leak causing some warnings


## [0.13.0] 2014-05-22
* Python3 / GTK3 client support
* NVENC module included in binary builds
* support for enhanced dummy driver with DPI option
* better build system with features auto-detection
* removed unsupported CUDA csc module
* improved buffer support
* faster webp encoder
* improved automatic encoding selection
* support running MS Windows installer under wine
* support for window opacity forwarding
* fix password mode in launcher
* edge resistance for automatic image downscaling
* increased default memory allocation of the dummy driver
* more detailed version information and tools
* stricter handling of server supplied values


## [0.12.6] 2014-05-16
* fix invalid pixel buffer size causing encoding failures
* fix auto-refresh infinite loop, and honour refresh quality
* fix sound sink with older versions of GStreamer plugins
* fix Qt applications crashes caused by a newline in xsettings..
* fix error with graphics drivers only supporting OpenGL 2.x only
* fix OpenGL crash on OSX with the Intel driver (now blacklisted)
* fix global menu entry text on OSX
* fix error in cairo backing cleanup
* fix RGB pixel data buffer size (re-stride as needed)
* avoid buggy swscale 2.1.0 on Ubuntu


## [0.12.5] 2014-05-03
* fix error when clients supply invalid screen dimensions
* fix MS Windows build without ffmpeg
* fix cairo backing alternative
* fix keyboard and sound test tools initialization and cleanup
* fix gcc version test used for enabling sanitizer build options
* fix exception handling in client when called from the launcher
* fix liba## [] dependencies for Debian and Ubuntu builds


## [0.12.4] 2014-04-23
* fix xpra shadow subcommand
* fix xpra shadow keyboard mapping support for non-posix clients
* avoid Xorg dummy warning in log


## [0.12.3] 2014-04-09
* fix mispostioned windows
* fix quickly disappearing windows (often menus)
* fix server errors when closing windows
* fix NVENC server initialization crash with driver version mismatch
* fix rare invalid memory read with XShm
* fix webp decoder leak
* fix memory leak on client disconnection
* fix focus errors if windows disappear
* fix mmap errors on window close
* fix incorrect x264 encoder speed reported via "xpra info"
* fix potential use of mmap as an invalid fallback for video encoding
* fix logging errors in debug mode
* fix timer expired warning


## [0.12.2] 2014-03-30
* fix switching to RGB encoding via client tray
* fix remote server start via SSH
* fix workspace change detection causing slow screen updates


## [0.12.1] 2014-03-27
* fix 32-bit server timestamps
* fix client PNG handling on installations without PIL / Pillow


## [0.12.0] 2014-03-23
* NVENC support for YUV444 mode, support for automatic bitrate tuning
* NVENC and CUDA load balancing for multiple cards
* proxy encoding: ability to encode on proxy server
* fix fullscreen on multiple monitors via fakeXinerama
* OpenGL rendering improvements (for transparent windows, etc)
* support window grabs (drop down menus, etc)
* support specifying the SSH port number more easily
* enabled TCP_NODELAY socket option by default (lower latency)
* add ability to easily select video encoders and csc modules
* add local unix domain socket support to proxy server instances
* add "xpra control" commands to control encoding speed and quality
* improved handling of window resizing
* improved compatibility with command line tools (xdotool, wmctrl)
* ensure windows on other workspaces do not waste bandwidth
* ensure iconified windows do not waste bandwidth
* ensure maximized and fullscreen windows are prioritised
* ensure we reset xsettings when client disconnects
* better bandwidth utilization of jittery connections
* faster network code (larger receive buffers)
* better automatic encoding selection for smaller regions
* improved command line options (add ability to enable options which are disabled in the config file)
* trimmed all the ugly PyOpenGL warnings on startup
* much improved logging and debugging tools
* make it easier to distinguish xpra windows from local windows (border command line option)
* improved build system: smaller and more correct build output (much smaller OSX images)
* improved MS Windows command wrappers
* improved MS Windows (un)installer checks
* automatically stop remote shadow servers when client disconnects
* MS Windows and OSX build updates: updated Pillow, lz4, etc


## [0.11.6] 2014-03-18
* correct fix for system tray forwarding


## [0.11.5] 2014-03-18
* fix "xpra info" with bencoder
* ensure we re-sanitize window size hints when they change
* workaround applications with nonsensical size hints (ie: handbrake)
* fix 32-bit painting with GTK pixbuf loader (when PIL is not installed or disabled)
* fix system tray forwarding geometry issues
* fix workspace restore
* fix compilation warning
* remove spurious cursor warnings


## [0.11.4] 2014-02-29
* fix NVENC GPU memory leak
* fix video compatibility with ancient clients
* fix vpx decoding in ffmpeg decoders
* fix transparent system tray image with RGB encoding
* fix client crashes with system tray forwarding
* fix webp codec loader error handler


## [0.11.3] 2014-02-14
* fix compatibility with ancient versions of GTK
* fix crashes with malformed socket names
* fix server builds without client modules
* honour mdns flag set in config file
* blacklist VMware OpenGL driver which causes client crashes
* ensure all "control" subcommands run in UI thread


## [0.11.2] 2014-01-29
* fix Cython 0.20 compatibility
* fix OpenGL pixel upload alignment code
* fix xpra command line help page tokens
* fix compatibility with old versions of the python glib library


## [0.11.1] 2014-01-24
* fix compatibility with old/unsupported servers
* fix shadow mode
* fix paint issue with transparent tooltips on OSX and MS Windows
* fix pixel format typo in OpenGL logging


## [0.11.0] 2014-01-20
* NVENC hardware h264 encoding acceleration
* OpenCL and CUDA colourspace conversion acceleration
* proxy server mode for serving multiple sessions through one port
* support for sharing a TCP port with a web server
* server control command for modifying settings at runtime
* server exit command, which leaves Xvfb running
* publish session via mDNS
* faster OSX shadow server
* OSX client two way clipboard support
* OSX keyboard improvements, swap command and control keys
* support for transparency with OpenGL window rendering
* support for transparency with 8-bit PNG modes
* support for more authentication mechanisms
* support remote shadow start via ssh
* support faster lz4 compression
* faster bencoder, rewritten in Cython
* builtin fallback colourspace conversion module
* real time frame latency graphs
* improved system tray forwarding support and native integration
* removed most of the Cython/C code duplication
* stricter and safer value parsing
* more detailed status information via UI and "xpra info"
* experimental HTML5 client
* drop non xpra clients with a more friendly response
* handle non-ASCII characters in output on MS Windows
* libvpx 1.3 and ffmpeg 2.1.3 for OSX, MS Windows and static builds


## [0.10.12] 2014-01-14
* fix missing auto-refresh with lossy colourspace conversion
* fix spurious warning from Nvidia OpenGL driver
* fix OpenGL client crash with some drivers (ie: VirtualBox)
* fix crash in bencoder caused by empty data to encode
* fix OSX popup focus issue
* fix ffmpeg2 h264 decoding (ie: Fedora 20+)
* big warnings about webp leaking memory
* generated debuginfo RPMs


## [0.10.11] 2014-01-07
* fix popup windows focus issue
* fix "xpra upgrade" subcommand
* fix server backtrace in error handler
* restore server target information in tray tooltip
* fix bencoder error with no-windows switch (missing encoding)
* add support for RGBX pixel format required by some clients
* avoid ffmpeg "data is not aligned" warning on client
* ensure x264 encoding is supported on MS Windows shadow servers


## [0.10.10] 2013-12-04
* fix focus regression
* fix MS Windows clipboard copy including null byte
* fix h264 decoding with old versions of avcodec
* fix potential invalid read past the end of the buffer
* fix static vpx build arguments
* fix RGB modes exposed for transparent windows
* fix crash on clipboard loops: detect and disable clipboard
* support for ffmpeg version 2.x
* support for video encoding of windows bigger than 4k
* support video encoders that re-start the stream
* fix crash in decoding error path
* forward compatibility with namespace changes
* forward compatibility with the new generic encoding names


## [0.10.9] 2013-11-05
* fix h264 decoding of padded images
* fix plain RGB encoding with very old clients
* fix "xpra info" error when old clients are connected
* remove warning when "help" is specified as encoding


## [0.10.8] 2013-10-22
* fix misapplied patch breaking all windows with transparency


## [0.10.7] 2013-10-22
* fix client crash on Linux with AMD cards and fglrx driver
* fix MS Windows tray forwarding (was broken by fix from 0.10.6)
* fix missing WM_CLASS on X11 clients
* fix Mac OSX shadow server
* fix "xpra info" on shadow servers
* add usable 1366x768 dummy resolution


## [0.10.6] 2013-10-15
* fix window titles reverting to "unknown host"
* fix tray forwarding bug causing client disconnections
* replace previous rencode fix with warning


## [0.10.5] 2013-10-10
* fix client time out when the initial connection fails
* fix shadow mode
* fix connection failures when some system information is missing
* fix client disconnection requests
* fix encryption cipher error messages
* fix client errors when some features are disabled
* fix potential rencode bug with unhandled data types
* error out if the client requests authentication and none is available


## [0.10.4] 2013-09-10
* fix modifier key handling (was more noticeable with MS Windows clients)
* fix auto-refresh


## [0.10.3] 2013-09-06
* fix transient windows with no parent
* fix metadata updates handling (maximize, etc)


## [0.10.2] 2013-08-29
* fix connection error with unicode user name
* fix vpx compilation warning
* fix python 2.4 compatibility
* fix handling of scaling attribute via environment override
* build fix: ensure all builds include source information


## [0.10.1] 2013-08-20
* fix avcodec buffer pointer errors on some 32-bit Linux
* fix invalid time conversion
* fix OpenGL scaling with fractions
* compilation fix for some newer versions of libav
* disable OpenGL on Ubuntu 12.04 and earlier (non functional)
* honour scaling at high quality settings
* add ability to disable transparency via environment variable
* silence PyOpenGL warnings we can do nothing about
* fix CentOS 6.3 packaging dependencies


## [0.10.0] 2013-08-13
* performance: X11 shared memory (XShm) pixels transfers
* performance: zero-copy window pixels to picture encoders
* performance: zero copy decoded pixels to window (but not with OpenGL..)
* performance: multi-threaded x264 encoding and decoding
* support for speed tuning (latency vs bandwidth) with more encodings (png, jpeg, rgb)
* support for grayscale and palette based png encoding
* support for window and tray transparency
* support webp lossless
* support x264's "ultrafast" preset
* support forwarding of group-leader application window information
* prevent slow encoding from creating backlogs
* OpenGL accelerated client rendering enabled by default wherever supported
* register as a generic URL handler
* fullscreen toggle support
* stricter Cython code
* better handling of sound buffering and overruns
* better OSX support, handle UI stalls more gracefully, system trays
* experimental support for a Qt based client
* support for different window layouts with custom widgets
* basic support of OSX shadow servers
* don't try to synchronize with clipboards that do not exist (for shadow servers mostly)
* refactoring: move features and components to sub-modules
* refactoring: split X11 bindings from pure gtk code
* refactoring: codecs split encoding and decoding side
* refactoring: move more common code to utility classes
* refactoring: remove direct dependency on gobject in many places
* refactoring: platform code better separated
* refactoring: move wimpiggy inside xpra, delete parti
* export and expose more version information (x264/vpx/webp/PIL, OpenGL..)
* export compiler information with build (Cython, C compiler, etc)
* export much more debugging information about system state and statistics
* simplify non-UI subcommands and their packets, also use rencode ("xpra info", "xpra version", etc)


## [0.9.8] 2013-07-29
* fix client workarea size change detection (again)
* fix crashes handling info requests
* fix Ubuntu raring clients: must use Xvfb
* fix server hangs due to sound cleanup deadlock
* use lockless window video decoder cleanup (much faster)
* speedup server startup when no XAUTHORITY file exists yet


## [0.9.7] 2013-07-16
* fix error in sound cleanup code
* fix network threads accounting
* fix missing window icons
* fix client availability of remote session start feature


## [0.9.6] 2013-06-30
* fix client exit lockups on MS Windows
* fix lost clicks on some popup menus (mostly with MS Windows clients)
* fix client workarea size change detection
* fix reading of unique "machine-id" on posix
* fix window reference leak for windows we fail to manage
* fix compatibility with pillow (PIL fork)
* fix session-info window graphs jumping (smoother motion)
* fix webp loading code for non-Linux posix systems
* fix window group-leader attribute setting
* fix man page indentation
* fix variable test vs use (correctness only)
* static binary builds updates: Python 2.7.5, flac 1.3, PyOpenGL 3.1, numpy 1.7.1, webp 0.3.1, liba## [] 9.7
* static binary builds switched to using pillow instead of PIL
* forward compatibility with future "xpra info" namespace changes


## [0.9.5] 2013-06-06
* fix auto-refresh: don't refresh unnecessarily
* fix wrong initial timeout when ssh takes a long time to connect
* fix client monitor/resolution size change detection
* fix attributes reported to clients when encoding overrides are used
* Gentoo ebuild uses virtual to allow one to choose pillow or PIL


## [0.9.4] 2013-05-27
* revert cursor scaling fix which broke other applications
* fix auto refresh mis-firing
* fix type (atom) of the X11 visual property we expose


## [0.9.3] 2013-05-20
* fix clipboard for *nix clients
* fix selection timestamp parsing
* fix crash due to logging code location
* fix pixel area request dimensions for lossless edges
* fix advertised tray visual property
* fix cursors are too small with some applications
* fix crash when low level debug code is enabled
* reset cursors when disabling cursor forwarding
* workaround invalid window size hints


## [0.9.2] 2013-05-13
* fix double error when loading build information (missing about dialog)
* fix and simplify build "clean" subcommand
* fix OpenGL rendering alignment for padded rowstrides case
* fix potential double error when tray initialization fails
* fix window static properties usage


## [0.9.1] 2013-05-08
* honour initial client window's requested position
* fix for hidden appindicator
* fix string formatting error in non-cython fallback math code
* fix error if ping packets fail from the start
* fix for windows without a valid window-type (ie: shadows)
* fix OpenGL missing required feature detection (and add debug)
* add required CentOS RPM libXfont dependency
* tag our /etc configuration files in RPM spec file


## [0.9.0] 2013-04-25
* fix focus problems with old Xvfb display servers
* fix RPM SELinux labelling of static codec builds (CentOS)
* fix CentOS 5.x compatibility
* fix Python 2.4 and 2.5 compatibility (many)
* fix clipboard with MS Windows clients
* fix failed server upgrades killing the virtual display
* fix screenshot command with "OR" windows
* fix support for "OR" windows that move and resize
* IP## [6] server support
* support for many more audio codecs: flac, opus, wavpack, wav, speex
* support starting remote sessions with "xpra start"
* support for Xdummy with CentOS 6.4 onwards
* add --log-file command line option
* add clipboard regex string filtering
* add clipboard transfer in progress animation via system tray
* detect broken/slow connections and temporarily grey out windows
* reduce regular packet header sizes using numeric lookup tables
* allow more options in xpra config and launcher files
* MS Windows fixes for Caps Lock and Num Lock synchronization
* MS Windows and OSX builds trim the amount of GStreamer plugins shipped
* MS Windows, OSX and static codec builds (Ubuntu Lucid, Debian Squeeze) updated to liba## [] 9.4
* MS Windows and OSX builds updated to use Python 2.7.4
* MS Windows library updates (pyasn1, numpy, webp)
* OSX library updates (mpfr, x264, pyasn1, numpy, webp), fixed sound packaging
* safer test for windows to ignore (window IDs starts at 1 again)
* expose more version and statistical data via xpra info
* improved OpenGL client rendering (still disabled by default)
* upgrade to rencode 1.0.2


## [0.8.8] 2013-03-07
* fix server deadlock on dead connections
* fix compatibility with older versions of Python
* fix sound capture script usage via command line
* fix screen number preserve code
* fix error in logs in shadow mode


## [0.8.7] 2013-02-27
* fix x264 crash with older versions of libav
* fix 32-bit builds breakage introduce by python2.4 fix in 0.8.6
* fix missing sound forwarding when using the GUI launcher
* fix microphone forwarding errors
* fix client window properties store
* fix first workspace not preserved and other workspace issues
* fix GStreamer-Info.exe output
* avoid creating unused hidden "group" windows on MS Windows clients


## [0.8.6] 2013-02-22
* fix launcher on MS Windows, better SSH support
* fix python2.4 compatibility in icon grabbing code
* fix liba## [] compatibility on MS Windows with VisualStudio
* fix exit message location
* prevent invalid Python bindings version from being included in the MS Windows installer


## [0.8.5] 2013-02-17
* fix server crash with transient windows


## [0.8.4] 2013-02-13
* fix hello packet encoding bug
* fix colours in launcher and session-info windows


## [0.8.3] 2013-02-12
* Python 2.4 compatibility fixes (CentOS 5.x)
* fix static builds of vpx and x264


## [0.8.2] 2013-02-10
* fix liba## [] uninitialized structure crash
* fix warning on installations without sound libraries
* fix warning when pulseaudio utils are not installed
* fix delta compression race
* fix the return of some ghost windows
* stop pulseaudio on exit, warn if it fails to start
* re-enable system tray forwarding, fix location conflicts
* osx fixes: encodings wrongly grayed out
* osx features: add sound and speed menus
* remove spurious "too many receivers" warnings


## [0.8.1] 2013-02-04
* fix server daemonize on some platforms
* fix server SSH support on platforms with old versions of glib
* fix "xpra upgrade" closing applications
* fix detection of almost-lossless frames with x264
* fix starting of a duplicate pulseaudio server on upgrade
* fix debian packaging: lint warnings, add missing sound dependencies
* fix compatibility with older versions of pulseaudio (pactl)
* fix session-info window when a tray is being forwarded
* remove warning on builds with limited encoding support
* disable tray forwarding by default as it causes problems with some apps
* rename "Quality" to "Min Quality" in tray menu
* update to Cython 0.18 for binary builds
* fix rpm packaging: remove unusable modules


## [0.8.0] 2013-01-31
* fix modal windows support
* fix default mouse cursor: now uses the client's default cursor
* fix "double-apple" in menu on OSX
* fix short lived windows: avoid doing unnecessary work, avoid re-registering handlers
* fix limit the number of raw packets per client to prevent DoS via memory exhaustion
* fix authentication: ensure salt is per connection
* fix for ubuntu global application menus
* fix proxy handling of deadly signals
* fix pixel queue size calculations used for performance tuning decisions
* fix ^C exit on MS Windows: ensure we do cleanup the system tray on exit
* edge resistance for colourspace conversion level changes to prevent yoyo effect
* more aggressive picture quality tuning
* better CPU utilization
* new command line options and tray menu to trade latency for bandwidth
* x264 disable unnecessary I-frames and avoid IDR frames
* performance and latency optimizations in critical sections
* avoid server loops: prevent the client from connecting to itself
* group windows according to the remote application they belong to
* sound forwarding (initial code, high latency)
* faster and more reliable client and server exit (from signal or otherwise)
* SSH support on MS Windows
* "xpra shadow" mode to clone an existing X11 display (compositors not supported yet)
* support for delta pixels mode (most useful for shadow mode)
* avoid warnings and X11 errors with the screenshot command
* better mouse cursor support: send cursors by name so their size matches the client's settings
* mitigate bandwidth eating cursor change storms: introduce simple cursor update batching
* support system tray icon forwarding (limited)
* preserve window workspace
* AES packet encryption for TCP mode (without key secure exchange for now)
* launcher entry box for username in SSH mode
* launcher improvements: highlight the password field if needed, prevent warnings, etc
* better window manager specification compatibility (for broken applications or toolkits)
* use lossless encoders more aggressively when possible
* new x264 tuning options: profiles to use and thresholds
* better detection of dead server sockets: retry and remove them if needed
* improved session information dialog and graphs
* more detailed hierarchical per-window details via "xpra info"
* send window icons in dedicated compressed packet (smaller new-window packets, faster)
* detect overly large main packets
* partial/initial Java/AWT keyboard support
* py2exe, ebuild and distutils improvements: faster and cleaner builds, discarding unwanted modules
* OSX and MS Windows build updates: newer py2app, gtk-mac-bundler, pywin32 and support libraries
* OSX command line path fix
* updated libx264 and liba## [] on OSX
* updated Cython to 0.17.4 for all binary builds


## [0.7.8] 2013-01-15
* fix xsettings integer parsing
* fix 'quality' command line option availability check
* workaround Ubuntu's global menus
* better compatibility with old servers: don't send new xsettings format
* avoid logging for normal "clipboard is disabled" case


## [0.7.7] 2013-01-03
* fix quality menu
* fix for clients not using rencoder (ie: Java, Android..)
* fix pixel queue size accounting


## [0.7.6] 2013-01-01
* fix tray options meant to be unusable until connected
* fix auto refresh delay
* fix missing first bell in error case
* fix potential DoS in client disconnection accounting
* fix network calls coming from wrong thread in error case
* fix unlikely locking issue and reduce lock hold time
* fix disconnect all connected clients cleanly
* fix clipboard flag handling
* fix Mac OSX path with spaces handling
* fix server minimum window dimensions with video encoders
* don't bother trying to auto-refresh in lossless modes


## [0.7.5] 2012-12-06
* fix crash on empty keysym
* fix potential division by zero
* fix network queue access from invalid thread
* fix cleanup code on upgrade corner cases
* fix keyboard layout change detection
* try harder to apply keymaps when the number of free keycodes are limited


## [0.7.4] 2012-11-16
* avoid crash with configure events on windows being destroyed
* fix 100% cpu usage with python2.6 server started with no child


## [0.7.3] 2012-11-08
* fix crash with unknown X11 keysyms
* avoid error with focus being given to a destroyed window
* honour window aspect ratio


## [0.7.2] 2012-11-07
* fix version string hiding ssh password prompt
* fix focus handling for applications setting XWMHints.input to False (ie: Java)
* fix ssh shared connection mode: do not kill it on Ctrl-C
* fix sanitization of aspect ratio hints
* fix undefined variable exception in window setup/cleanup code
* fix undefined variable exception in window damage code
* fix dimensions used for calculating the optimal picture encoding
* reduce Xdummy memory usage by limiting to lower maximum resolutions


## [0.7.1] 2012-10-21
* fix division by zero in graphs causing displayed information to stall
* fix multiple tray shown when using the launcher and password authentication fails
* fix override redirect windows cleanup code
* fix keyboard mapping for AltGr with old versions of X11 server
* fix for Mac OSX zero keycode (letter 'a')
* fix for invalid modifiers: try harder to apply valid mappings
* fix gtk import warning with text clients (xpra version, xpra info)


## [0.7.0] 2012-10-08
* Mac DMG client download
* Android APK download
* fix "AltGr" key handling with MS Windows clients (and others)
* fix crash with x264 encoding
* fix crash with fast disappearing tooltip windows
* avoid storing password in a file when using the launcher (except on MS Windows)
* many latency fixes and improvements: lower latency, better line congestion handling, etc
* lower client latency: decompress pictures in a dedicated thread (including rgb24+zlib)
* better launcher command feedback
* better automatic compression heuristics
* support for Xdummy on platforms with only a suid binary installed
* support for 'webp' lossy picture encoding (better and faster than jpeg)
* support fixed picture quality with x264, webp and jpeg (via command line and tray menu)
* support for multiple "start-child" options in config files or command line
* more reliable auto-refresh
* performance optimizations: caching results, avoid unnecessary video encoder re-initialization
* faster re-connection (skip keyboard re-configuration)
* better isolation of the virtual display process and child processes
* show performance statistics graphs on session info dialog (click to save)
* start with compression enabled, even for initial packet
* show more version and client information in logs and via "xpra info"
* client launcher improvements: prevent logging conflict, add version info
* large source layout cleanup, compilation warnings fixed


## [0.6.4] 2012-10-05
* fix bencoder to properly handle dicts with non-string keys
* fix swscale bug with windows that are too small by switch encoding
* fix locking of video encoder resizing leading to missing video frames
* fix crash with compression turned off: fix unicode encoding
* fix lack of locking sometimes causing errors with "xpra info"
* fix password file handling: exceptions and ignore carriage returns
* prevent races during setup and cleanup of network connections
* take shortcut if there is nothing to send


## [0.6.3] 2012-09-27
* fix memory leak in server after client disconnection
* fix launcher: clear socket timeout once connected and add missing options
* fix potential bug in network code (prevent disconnection)
* enable auto-refresh by default since we now use a lossy encoder by default


## [0.6.2] 2012-09-25
* fix missing key frames with x264/vpx: always reset the video encoder when we skip some frames (forces a new key frame)
* fix server crash on invalid keycodes (zero or negative)
* fix latency: isolate per-window latency statistics from each other
* fix latency: ensure we never record zero or even negative decode time
* fix refresh: server error was causing refresh requests to be ignored
* fix window options handling: using it for more than one value would fail
* fix video encoder/windows dimensions mismatch causing missing key frames
* fix damage options merge code (options were being squashed)
* ensure that small lossless regions do not cancel the auto-refresh timer
* restore protocol main packet compression and single chunk sending
* drop unnecessary OpenGL dependencies from some deb/rpm packages


## [0.6.1] 2012-09-14
* fix compress clipboard data (previous fix was ineffectual)
* fix missing damage data queue statistics (was causing latency issues)
* use memory aligned allocations for colourspace conversion


## [0.6.0] 2012-09-08
* fix launcher: don't block the UI whilst connecting, and use a lower timeout, fix icon lookup on *nix
* fix clipboard contents too big (was causing connection drops): try to compress them and just drop them if they are still too big
* x264 or vpx are now the default encodings (if available)
* compress rgb24 pixel data with zlib from the damage thread (rather than later in the network layer)
* better build environment detection
* experimental multi-user support (see --enable-sharing)
* better, more accurate "xpra info" statistics (per encoding, etc)
* tidy up main source directory
* simplify video encoders/decoders setup and cleanup code
* many debian build files updates
* remove 'nogil' switch (as 'nogil' is much faster)
* test all socket types with automated tests


## [0.5.4] 2012-09-08
* fix man page typo
* fix non bash login shell compatibility
* fix xpra screenshot argument parsing error handling
* fix video encoding mismatch when switching encoding
* fix ssh mode on OpenBSD


## [0.5.3] 2012-09-05
* zlib compatibility fix: use chunked decompression when supported (newer versions)


## [0.5.2] 2012-08-29
* fix xpra launcher icon lookup on *nix
* fix big clipboard packets causing disconnection: just drop them instead
* fix zlib compression in raw packet mode: ensure we always flush the buffer for each chunk
* force disconnection after irrecoverable network parsing error
* fix window refresh: do not skip all windows after a hidden one!
* Fedora 16 freshrpms spec file fix: build against rpmfusion despite more limited csc features


## [0.5.1] 2012-08-25
* fix xpra_launcher
* fix DPI issue with Xdummy: set virtual screen to 96dpi by default
* avoid looping forever doing maths on 'infinity' value
* fix incomplete cloning of attributes causing default values to be used for batch configuration
* damage data queue batch factor was being calculated but not used
* ensure we update the data we use for calculations (was always using zero value)
* ensure "send_bell" is initialized before use
* add missing path string in warning message
* fix test code compatibility with older xpra versions
* statistics shown for 'damage_packet_queue_pixels' were incorrect


## [0.5.0] 2012-08-20
* new packet encoder written in C (much faster and data is now smaller too)
* read provided /etc/xpra/xpra.conf and user's own ~/.xpra/xpra.conf
* support Xdummy out of the box on platforms with recent enough versions of Xorg (and not installed suid)
* pass dpi to server and allow clients to specify dpi on the command line
* fix xsettings endianness problems
* fix clipboard tokens sent twice on start
* new command line options and UI to disable notifications forwarding, cursors and bell
* MS Windows clients can now choose the remote clipboard they sync with ('clipboard', 'primary' or 'secondary')
* x264: adapt colourspace conversion, encoding speed and picture quality according to link and encoding/decoding performance
* automatically change video encoding: handle small region updates (ie: blinking cursor or spinner) without doing a full video frame refresh
* fairer window batching calculations, better performance over low latency links and bandwidth constrained links
* lower tcp socket connection timeout (10 seconds)
* better compression of cursor data
* log date and time with messages, better log messages (ie: "Ignoring ClientMessage..")
* send more client and server version information (python, gtk, etc)
* build cleanups: let distutils clean take care of removing all generated .c files
* code cleanups: move all win32 specific headers to win32 tree, fix vpx compilation warnings, whitespace, etc
* more reliable MS Windows build: detect missing/wrong DLLs and abort
* removed old "--no-randr" option
* drop compatibility with versions older than 0.3: we now assume the "raw_packets" feature is supported


## [0.4.2] 2012-08-16

* fix clipboard atom packing (was more noticeable with qt and Java applications)
* fix clipboard selection for non X11 clients: only 'multiple' codepath requires X11 bindings
* fix python3 build
* fix potential double free in x264 error path
* fix logging format error on "window dimensions have changed.." (parameter grouping was wrong)
* fix colour bleeding with x264 (ie: green on black text)
* remove incorrect and unnecessary callback to setup_xprops which may have caused the pulseaudio flag to use the wrong value
* delay 'check packet size' to allow the limit to be raised - important over slower links where it triggers more easily


## [0.4.1] 2012-07-31
* fix clipboard bugs
* fix batch delay calculations with multiple windows
* fix tests (update import statements)
* robustify cython version string parsing
* fix source files changed detection during build


## [0.4.0] 2012-07-23
* fix client application resizing its own window
* fix window dimensions hints not applied
* fix memleak in x264 cleanup code
* fix xpra command exit code (more complete fix)
* fix latency bottleneck in processing of damage requests
* fix free uninitialized pointers in video decoder initialization error codepath
* fix x264 related crash when resizing windows to one pixel width or height
* fix accounting of client decode time: ignore figure in case of decoding error
* fix subversion build information detection on MS Windows
* fix some binary packages which were missing some menu icons
* restore keyboard compatibility code for MS Windows and OSX clients
* use padded buffers to prevent colourspace conversion from reading random memory
* release Python's GIL during vpx and x264 compression and colourspace conversion
* better UI launcher: UI improvements, detect encodings, fix standalone/win32 usage, minimize window once the client has started
* "xpra stop" disconnects all potential clients cleanly before exiting
* x264 uses memory aligned buffer for better performance
* avoid vpx/x264 overhead for very small damage regions
* detect dead connection with ping packets: disconnect if echo not received
* force a full refresh when the encoding is changed
* more dynamic framerate performance adjustments, based on more metrics
* new menu option to toggle keyboard sync at runtime
* vpx/x264 runtime imports: detect broken installations and warn, but ignore when the codec is simply not installed
* enable environment debugging for damage batching via "XPRA_DEBUG_LATENCY" en## [] variable
* simplify build by using setup file to generate all constants
* text clients now ignore packets they are not meant to handle
* removed compression menu since the default is good enough
* "xpra info" reports all build version information
* report server pygtk/gtk versions and show them on session info dialog and "xpra info"
* ignore dependency issues during sdist/clean phase of build
* record more statistics (mostly latency) in test reports
* documentation and logging added to code, moved test code out of main packages
* better MS Windows installer graphics
* include distribution name in RPM version/filename
* CentOS 6 RPMs now depends on libvpx rather than a statically linked library
* CentOS static ffmpeg build with memalign for better performance
* debian: build with hardening features
* debian: don't record as modified the files we know we modify during debian build
* MS Windows build: allow user to set --without-vpx / --without-x264 in the batch file
* MS Windows build fix: simpler/cleaner build for vpx/x264's codec.pyd
* no longer bundle parti window manager


## [0.3.3] 2012-07-10
* do not try to free the empty x264/vpx buffers after a decompression failure
* fix xpra command exit code (zero) when no error occurred
* fix Xvfb deadlock on shutdown
* fix wrongly removing unix domain socket on startup failure
* fix wrongly killing Xvfb on startup failure
* fix race in network code and meta data packets
* ensure clients use raw_packets if the server supports it (fixes 'gibberish' compressed packet errors)
* fix screen resolution reported by the server
* fix maximum packet size check wrongly dropping valid connections
* honour the --no-tray command line argument
* detect Xvfb startup failures and avoid taking over other displays
* don't record invalid placeholder value for "server latency"
* fix missing "damage-sequence" packet for sequence zero
* fix window focus with some Tk based application (ie: git gui)
* prevent large clipboard packets from causing the connection to drop
* fix for connection with older clients and server without raw packet support and rgb24 encoding
* high latency fix: reduce batch delay when screen updates slow down
* non-US keyboard layout fix
* correctly calculate min_batch_delay shown in statistics via "xpra info"
* require x264-libs for x264 support on Fedora


## [0.3.2] 2012-06-04
* fix missing 'a' key using OS X clients
* fix debian packaging for xpra_launcher
* fix unicode decoding problems in window title
* fix latency issue


## [0.3.1] 2012-05-29
* fix DoS in network connections setup code
* fix for non-ascii characters in source file
* log remote IP or socket address
* more graceful disconnection of invalid clients
* updates to the man page and xpra command help page
* support running the automated tests against older versions
* "xpra info" to report the number of clients connected
* use xpra's own icon for its own windows (about and info dialogs)


## [0.3.0] 2012-05-20
* zero-copy network code, per packet compression
* fix race causing DoS in threaded network protocol setup
* fix vpx encoder memory leak
* fix vpx/x264 decoding: recover from frame failures
* fix small per-window memory leak in server
* per-window update batching auto-tuning, which is fairer
* windows update batching now takes into account the number of pixels rather than just the number of regions to update
* support --socket-dir option over ssh
* IP## [6] support using the syntax: ssh/::ffff:192.168.1.100/10 or tcp/::ffff:192.168.1.100/10000
* all commands now return a non-zero exit code in case of failure
* new "xpra info" command to report server statistics
* prettify some of the logging and error messages
* avoid doing most of the keyboard setup code when clients are in read-only mode
* Solaris build files
* automated regression and performance tests
* remove compatibility code for versions older than 0.1


## [0.2.0] 2012-04-20
* x264 and vpx video encoding support
* gtk3 and python 3 partial support (client only - no keyboard support)
* detect missing X11 server extensions and exit with error
* X11 server no longer listens on a TCP port
* clipboard fixes for Qt/KDE applications
* option for clients not to supply any keyboard mapping data (the server will no longer complain)
* show more system version information in session information dialog
* hide window decorations for openoffice splash screen (workaround)


## [0.1.0] 2012-03-21
* security: strict filtering of packet handlers until connection authenticated
* prevent DoS: limit number of concurrent connections attempting login 20
* prevent DoS: limit initial packet size (memory exhaustion: 32KB)
* mmap: options to place sockets in /tmp and share mmap area across users via unix groups
* remove large amount of compatibility code for older versions
* fix for Mac OS X clients sending hexadecimal keysyms
* fix for clipboard sharing and some applications (ie: Qt)
* notifications systems with dbus: re-connect if needed
* notifications: try not to interfere with existing notification services
* mmap: check for protected file access and ignore rather than error out (oops)
* clipboard: handle empty data rather than timing out
* spurious warnings: remove many harmless stacktraces/error messages
* detect and discard broken windows with invalid atoms, avoids vfb + xpra crash
* unpress keys all keys on start (if any)
* fix screen size check: also check vertical size is sufficient
* fix for invisible 0 by 0 windows: restore a minimum size
* fix for window dimensions causing enless resizing or missing window contents
* toggle cursors, bell and notifications by telling the server not to bother sending them, saves bandwidth
* build/deploy: don't modify file in source tree, generate it at build time only
* add missing GPL2 license file to show in about dialog
* Python 2.5: workarounds to restore support
* turn off compression over local connections (when mmap is enabled)
* Android fixes: locking, maximize, focus, window placement, handle rotation, partial non-soft keyboard support
* clients can specify maximum refresh rate and screen update batching options


## [0.0.7.36] 2012-02-09
* fix clipboard bug which was causing Java applications to crash
* ensure we always properly disconnect previous client when new connection is accepted
* avoid warnings with Java applications, focus errors, etc


## [0.0.7.35] 2012-02-01
* ssh password input fix
* osx dock_menu fixed
* ability to take screenshots ("xpra screenshot")
* report server version ("xpra version")
* slave windows (drop down menus, etc) now move with their parent window
* show more session statistics: damage regions per second
* posix clients no longer interfere with the GTK/X11 main loop
* ignore missing properties when they are changed, and report correct source of the problem
* code style cleanups and improvements


## [0.0.7.34] 2012-01-19
* security: restrict access to run-xpra script (chmod)
* security: cursor data sent to the client was too big (exposing server memory)
* fix thread leak - properly this time, SIGUSR1 now dumps all threads
* off-by-one keyboard mapping error could cause modifiers to be lost
* pure python/cython method for finding modifier mappings (faster and more reliable)
* retry socket read/write after temporary error EINTR
* avoid warnings when asked to refresh windows which are now hidden
* auto-refresh was using an incorrect window size
* logging formatting fixes (only shown with logging on)
* hide picture encoding menu when mmap in use (since it is then ignored)


## [0.0.7.33] 2012-01-13
* readonly command line option
* correctly stop all network related threads on disconnection
* faster pixel data transfers for large areas via mmap
* fix auto-refresh jpeg quality
* fix on-the-fly change of pixel encoding
* fix potential exhaustion of mmap area
* fix potential race in packet compression setup code
* keyboard: better modifiers detection, synchronization of capslock and numlock
* keyboard: support all modifiers correctly with and without keyboard-sync option


## [0.0.7.32] 2011-12-08
* bug fix: disconnection could leave the server (and X11 server) in a broken state due to threaded UI calls
* bug fix: don't remove window focus when just any connection is lost, only when the real client goes away
* bug fix: initial windows should get focus (partial fix)
* bug fix: correctly clear focus when a window goes away
* support key repeat latency workaround without needing raw keycodes (OS X and MS Windows)
* command line switch to enable client side key repeat: "--no-keyboard-sync" (for high latency/jitter links)
* session info dialog: shows realtime connection and server details
* menu entry in system tray to raise all managed windows
* key mappings: try harder to unpress all keys before setting the new keymap
* key mappings: try to reset modifier keys as well as regular keys
* key mappings: apply keymap using Cython code rather than execing xmodmap
* key mappings: fire change callbacks only once when all the work is done
* use dbus for tray notifications if available, preferred to pynotify
* show full version information in about dialog


## [0.0.7.31] 2011-11-28
* threaded server for much lower latency
* fast memory mapped transfers for local connections
* adaptive damage batching, fixes window refresh
* xpra "detach" command
* fixed system tray for Ubuntu clients
* fixed maximized windows on Ubuntu clients


## [0.0.7.30] 2011-11-01
* fix for update batching causing screen corruption
* fix AttributeError jpegquality: make PIL (aka python-imaging) truly optional
* fix for jitter compensation code being a little bit too trigger-happy


## [0.0.7.29] 2011-10-25
* fix partial packets on boundary causing connection to drop
* clipboard support on MS Windows
* support ubuntu's appindicator (yet another system tray implementation)
* improve disconnection diagnostic messages
* scale cursor down to the client's default size
* better handling of right click on system tray icon
* posix: detect when there is no DISPLAY and error out
* remove harmless warnings about missing properties on startup


## [0.0.7.28] 2011-10-18
* much more efficient and backwards compatible network code, prevents a CPU bottleneck on the client
* forwarding of system notifications, system bell and custom cursors
* system tray menu to make it easier to change settings and disconnect
* automatically resize Xdummy to match the client's screen size whenever it changes
* PNG image compression support
* JPEG and PNG compression are now optional, only available if the Python Imaging Library is installed
* scale window icons before sending if they are too big
* fixed keyboard mapping for OSX and MS Windows clients
* compensate for line jitter causing keys to repeat
* fixed cython warnings, unused variables, etc


## [0.0.7.27] 2011-09-20
* compatibility fix for python 2.4 (remove "with" statement)
* slow down updates from windows that refresh continuously


## [0.0.7.26] 2011-09-20
* minor changes to support the Android client (work in progress)
* allow keyboard shortcuts to be specified, default is meta+shift+F4 to quit (disconnects client)
* clear modifiers when applying new keymaps to prevent timeouts
* reduce context switching in the network read loop code
* try harder to close connections cleanly
* removed some unused code, fixed some old test code


## [0.0.7.25] 2011-08-31
* Proper keymap and modifiers support


## [0.0.7.24] 2011-08-15
* Use raw keycodes whenever possible, should fix keymapping issues for all Unix-like clients
* Keyboard fixes for AltGr and special keys for non Unix-like clients


v0.0.7.23-2 2011-07-27
* More keymap fixes..


## [0.0.7.23] 2011-07-20
* Try to use setxkbmap before xkbcomp to setup the matching keyboard layout
* Handle keyval level (shifted keys) explicitly, should fix missing key mappings
* More generic option for setting window titles
* Exit if the server dies


## [0.0.7.22] 2011-06-02
* minor fixes: jpeg, man page, etc


## [0.0.7.21] 2011-05-24
  New features:
* Adaptive JPEG mode (bandwidth constrained)
* Use an existing display
* Disable randr


## [0.0.7.20] 2011-05-04
* more reliable fix for keyboard mapping issues


## [0.0.7.19] 2011-04-25
* xrandr support when running against Xdummy, screen resizes on demand
* fixes for keyboard mapping issues: multiple keycodes for the same key


v0.0.7.18-2 2011-04-04
* Fix for older distros (like CentOS) with old versions of pycairo


## [0.0.7.18] 2011-03-28
* Fix jpeg compression on MS Windows
* Add ability to disable clipboard code
* Updated man page


## [0.0.7.17] 2011-04-04
* Honour the pulseaudio flag on client


## [0.0.7.16] 2010-08-25
* Merged upstream changes


## [0.0.7.15] 2010-07-01
* Add option to disable Pulseaudio forwarding as this can be a real network hog
* Use logging rather than print statements


## [0.0.7.13] 2010-05-04
* Ignore minor version differences in the future (must bump to 0.0.8 to cause incompatibility error)


## [0.0.7.12] 2010-03-13
* bump screen resolution


## [0.0.7.11] 2010-01-11
* first rpm spec file


## [v0.0.7.x] 2009
* Start of this fork
* Password file support
* Better OSX/win32 support
* JPEG compression
* Lots of small fixes


## [0.0.6] 2009-03-22
### Xpra New features:
* Clipboard sharing (with full X semantics).
* Icon support.
* Support for raw TCP sockets. Insecure if you don't know what
you are doing.

### Xpra Bug fixes:
* Xvfb doesn't support mouse wheels, so they still don't work in
xpra. But now xpra doesn't crash if you try.
* Running FSF Emacs under xpra no longer creates an infinite loop.
* The directory that xpra was launched from is now correctly
saved in ~/.xpra/run-xpra.
* Work around PyGtk weirdness that caused the server and client
to sometimes ignore control-C.
* The client correctly notices keyboard layout changes.
* The client no longer crashes on keymaps in which unnamed keys
are bound to modifiers.
* Workarounds are included for several buggy versions of Pyrex.

### Wimpiggy:
* Assume that EWMH-style icons have non-premultiplied alpha.

### Other:
* Add copyright comments to all source files.


## [0.0.5] 2008-11-02
This release primarily contains cleanups and bugfixes for xpra.

### General:
* Logging cleanup -- all logging now goes through the Python
logging framework instead of using raw 'prints'.  By default
debug logging is suppressed, but can be enabled in a fine- or
coarse-grained way.

### Xpra:
* Protocol changes; ## [0.0.5] clients can only be used with v0.0.5
servers, and vice-versa.  Use 'xpra upgrade' to upgrade old
servers without losing your session state.
* Man page now included.
### Important bug fixes:
* Qt apps formerly could not receive keyboard input due to a focus
handling bug; now fixed.
* Fedora's pygtk2 has mysterious local hacks that broke xpra;
a workaround is now included.
### UI improvements:
* 'xpra attach ssh:machine' now works out-of-the-box even if xpra
is not present in the remote machine's PATH, or requires
PYTHONPATH tweaks, or whatever.  (The server does still need to
be running on the remote machine, though, of course.)
* Commands that connect to a running xpra server ('attach', 'stop',
etc.) now can generally be used without specifying the name of
the server, assuming only one server is running.  (E.g., instead
of 'xpra attach :10', you can use 'xpra attach'; ditto for remote
hosts, you can now use plain 'xpra attach ssh:remote'.)
* Mouse scroll wheels now supported.
* 'xpra start' can now spawn child programs directly (--with-child)
and exit automatically when these children have exited
(--exit-with-children).
### Other:
* More robust strategy for handling window stacking order.
(Side-effect: the xpra client no longer requires you to be using
an EWMH-compliant window manager.)
* The xpra client no longer crashes when receiving an unknown key
event (e.g. a multimedia key).
* Very brief transient windows (e.g., tooltips) no longer create
persistent "litter" on the screen.
* Windows with non-empty X borders (e.g., xterm popup menus) are
now handled properly.
* Withdrawn windows no longer reappear after 'xpra upgrade'.

### Wimpiggy:
* Do not segfault when querying the tree structure of destroyed
windows.
* Other bugfixes.

### Parti:
* No changes.

## [0.0.4] 2008-04-04
### Xpra:
* Protocol changes break compatibility with 0.0.3, but:
* New command 'xpra upgrade', to restart/upgrade an xpra server
without losing any client state.  (Won't work when upgrading from
0.0.3, unfortunately, but you're covered going forward.)
* Fix bug that left stray busy-looping processes behind on server
when using ssh connections.
* Export window class/instance hints (patch from Ethan Blanton).
* Hack to make backspace key work (full support for keyboard maps
still TBD).
* Added discussion of xmove to README.xpra.

### Wimpiggy:
* Make compatible with current Pyrex releases (thanks to many
 people for reporting this).
* Work around X server bug #14648 (thanks to Ethan Blanton for help
 tracking this down).  This improves speed dramatically.
* Reverse-engineer X server lifetime rules for NameWindowPixmap,
 and handle it properly.  Also handle it lazily.  This fixes the
 bug where window contents stop updating.
* Avoid crashing when acknowledging damage against an
 already-closed window.
* Improve server extension checking (thanks to 'moreilcon' for the
 report).
* Remove spurious (and harmless) assertion messages when a window
 closes.
* Make manager selection handling fully ICCCM-compliant (in
 particular, we now pause properly while waiting for a previous
 window manager to exit).
* Make algorithm for classifying unmapped client windows fully
 correct.
* Reduce required version of Composite extension to 0.2.

### Parti:
* Remove a stale import that caused a crash at runtime (thanks to
 'astronouth7303' for the report).

### General:
* Error out build with useful error message if required packages
 are missing.

## Parti 0.0.3 2008-02-20
Massive refactoring occurred for this release.

### wimpiggy:
The WM backend parts of Parti have been split off into a
separate package known as wimpiggy.  As compared to the corresponding
code in 0.0.2, wimpiggy 0.0.3 adds:
* Compositing support
* Model/view separation for client windows (based on compositing
 support)
* Improved client hint support, including icon handling, strut
 handling, and more correct geometry handling.
* Keybinding support
* Event dispatching that doesn't leak memory
* Better interaction with already running window managers (i.e., a
 --replace switch as seen in metacity etc.)

### parti:
This package will eventually become the real window manager,
but for now is essentially a testbed for wimpiggy.

### xpra:
This is a new, independent program dependent on wimpiggy (which
is why wimpiggy had to be split out).  It implements 'screen for X' --
letting one run applications remotely that can be detached and then
re-attached without losing state.  This is the first release, but
while not perfect, it is substantially usable.

### general:
The test runner was hacked to share a single X/D-Bus session
across multiple tests.  This speeds up the test suite by a factor of
~3, but seems to be buggy and fragile and may be reverted in the
future.


## Parti 0.0.2 2007-10-26
This release adds a mostly comprehensive test suite, plus fixes a lot
of bugs.  Still only useful for experimentation and hacking.

'python setup.py sdist' sort of works now.


## Parti 0.0.1 2007-08-10
Initial release.

Contains basic window manager functionality, including a fair amount
of compliance to ICCCM/EWMH, focus handling, etc., and doesn't seem to
crash in basic testing.

Doesn't do much useful with this; only a simple placeholder layout
manager is included, and only skeleton of virtual desktop support is
yet written.
