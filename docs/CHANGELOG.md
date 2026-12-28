# Changelog

## [7.0.4] 2026-12-24
* 🔧 Platforms, build and packaging:
  * [make the macOS network permission dialog describe Xpra's local network access](https://github.com/Xpra-org/xpra/commit/915c487df0bb3c5533da7c66589e66932f91b241)
  * [fix PyOpenGL builds with older setuptools](https://github.com/Xpra-org/xpra/commit/41c456acd60c66619796b35eed947f66b7742288)
  * [add the missing RDP build switch](https://github.com/Xpra-org/xpra/commit/5d5ae424f9dac4bc54ee4bf496d2d3c5e070db6f)
  * [fix CUDA kernel builds with glibc 2.44 and libstdc++ 16](https://github.com/Xpra-org/xpra/commit/b026c6c396635f2a2e48516b46e8547aa31c8e87)
  * [include the PangoCairo typelib in macOS builds](https://github.com/Xpra-org/xpra/commit/5e30682284ce90243bc82b084e8fcda53cffe38e)
  * [bundle the OpenJPH codec library on macOS](https://github.com/Xpra-org/xpra/commit/1bc72081c3e4a55bf1ef3ae04378d665649693b4)
  * [fix the cryptography module name used by the build](https://github.com/Xpra-org/xpra/commit/2ce7409e734dae875f08d68a185e86dbd1cf3ee9)
  * [fix Cython build failures in control, scaling and X11 geometry](https://github.com/Xpra-org/xpra/commit/b4688887dd62c2aea90bf86c436d223b6f682e46)
  * [use the built-in size_t type in Cython code](https://github.com/Xpra-org/xpra/commit/2e16a9c19df7f6bed1e1723372cc3e8565e0cc6c)
  * [require Cython 3.0.6 or later for builds](https://github.com/Xpra-org/xpra/commit/d6202d535d02efab0fa6be046ed925251c81ae68)
* 🌈 Encodings:
  * [filter unavailable hardware video encoders](https://github.com/Xpra-org/xpra/commit/704d1cb27734e74b4769a73da702c04cf2b59eb2)
  * [validate native image geometry and buffer boundaries before conversion or decoding](https://github.com/Xpra-org/xpra/commit/a0450f8aef39b3a9eb514874ab2b1bbf10147ed3)
  * [correct libva VP8 and VP9 decoding and validate VP9 headers](https://github.com/Xpra-org/xpra/commit/4becc3446e55a37d86e64991d5eb24493bef38a2)
  * [correct libva H.264 reference frames and validate bitstream headers](https://github.com/Xpra-org/xpra/commit/15784466c3baed3d74c9c790af3c08a9d80c867e)
  * [make the VideoToolbox decoder available to the macOS client](https://github.com/Xpra-org/xpra/commit/abffc5556c1d501a0109467eeb4d260545e668b0)
  * [reject out-of-order frames in libva decoding and identify frames delayed by x264](https://github.com/Xpra-org/xpra/commit/f1487a39e87339abf3a3cdd3c53b9720c40cc8b5)
  * [limit x264 output delay to two frames](https://github.com/Xpra-org/xpra/commit/9e72ef47677ad8a5e5e3d2ef7766ae822919f4be)
  * [prevent an infinite loop when scrolling images taller than 16383 pixels](https://github.com/Xpra-org/xpra/commit/26995b91e2fcbfaac3bc5b07f8713ceb053708f0)
  * [avoid a V4L2 buffer overflow when a driver changes the frame size](https://github.com/Xpra-org/xpra/commit/5ca64bcb7399490509e427d9948a77854b409c89)
  * [handle failure to open an x264 encoder without crashing](https://github.com/Xpra-org/xpra/commit/c731a781ae7f3fc7195a53ea5fc17722b60f3a72)
  * [disable AMF B-frames to allow low-latency encoding](https://github.com/Xpra-org/xpra/commit/26d57c80a7ea47466a9c6eab9a245d3d59176d3e)
  * [report delayed in-order VPL and Media Foundation frames to the client](https://github.com/Xpra-org/xpra/commit/56a4acea8b4864403903a6ae10c75f96a830db5f)
  * [check allocation of the Cython color conversion output buffer](https://github.com/Xpra-org/xpra/commit/0d755162e9272aecb99f3f7b3985fbba586e839d)
  * [free AMF property names when a call fails](https://github.com/Xpra-org/xpra/commit/5d17c26656e54b739b664654553f4a5343483e79)
  * [propagate AMF string conversion errors](https://github.com/Xpra-org/xpra/commit/000c3c157348e4ac904d59162ad6f6c2c247dbc7)
  * [propagate errors when importing the pycairo C API](https://github.com/Xpra-org/xpra/commit/fc658db4a808b29dddcb9e50b100144a3597fb61)
  * [free WebP pixel buffers when decoding fails](https://github.com/Xpra-org/xpra/commit/9e7fd64afe0e14d6ec3ac8725d0ae9979560f6b5)
  * [release JPEG decompression resources on every path](https://github.com/Xpra-org/xpra/commit/a1613d7b118879f8fd568e0ebe5470509111369e)
  * [validate the rowstride and size of each image plane](https://github.com/Xpra-org/xpra/commit/f5d5cac80eb62f054249625cffa5e4b487264c85)
  * [fix YUV420P to RGB conversion for odd plane sizes](https://github.com/Xpra-org/xpra/commit/6210f3d2e7eea53a8fc5e99450d7080d5b0a16e6)
  * [fix WebP encoding with empty options](https://github.com/Xpra-org/xpra/commit/a5425c859fc913383ad2b3ba57ff5c28c57ae8b0)
  * [validate each V4L2 image plane size](https://github.com/Xpra-org/xpra/commit/e033cafad17350a6eaa58c190cdad205e55863ef)
  * [handle systems with 16 or more DRM devices](https://github.com/Xpra-org/xpra/commit/2d39b86fd8da36eb656f441d13b8ab534a699d28)
  * [report video decoder state errors instead of acknowledging unpainted frames](https://github.com/Xpra-org/xpra/commit/aeb35b97e3eadad2cf6f8287f86d0758f2b56018)
* Security and feature controls:
  * [fix module names used to block disabled client and server features](https://github.com/Xpra-org/xpra/commit/49f25fa8954293e940964ac0c8f7e8d031f15d79)
  * [restore new user notifications when the notification subsystem is enabled](https://github.com/Xpra-org/xpra/commit/292950de08df4c730370bccd5b2d6b7a8341f1f2)
  * [honor `start-new-commands=no` for `run` and `exec` requests](https://github.com/Xpra-org/xpra/commit/58a5db2021c3eb7f5c6188310cc2395d95fc3ec0) [and for `start-env`](https://github.com/Xpra-org/xpra/commit/620a99414090ccda6c24fb9851b9b029f8515bf3)
  * [honor `open-files=no` and `open-url=no` for data responses](https://github.com/Xpra-org/xpra/commit/7d43d0e408a8740c46be8cc9b7840858f56c0585) [and hide "Open on server" when disallowed](https://github.com/Xpra-org/xpra/commit/04c122142084456259f85b16f269e9a2e2901167)
  * [honor `lock=no` when detaching clients](https://github.com/Xpra-org/xpra/commit/0c77b85714740d28a67378c9102ab67417369ec8)
  * [fix `toggle-feature` for subsystems using an `enabled` attribute](https://github.com/Xpra-org/xpra/commit/5a093ea7a35da4d8da81fce1820ad6053acb5dd7) [and for Cython builds](https://github.com/Xpra-org/xpra/commit/799e8271fb7553a7e0598635ffe402cc36e3cf1f)
  * [prevent control requests from enabling disabled `start-new-commands` or `client-shutdown` features](https://github.com/Xpra-org/xpra/commit/0339218e51f3578d095c717c8a51cbbef0701f5c)
  * [deny printing in `readonly` mode](https://github.com/Xpra-org/xpra/commit/f438ba22317501f98556f6bdbd904ce4a7afa805) [and honor `readonly` for `hello` requests](https://github.com/Xpra-org/xpra/commit/f5c68e5cf949a73031b2950b5a6d68286f41f125)
  * [apply the `env` option after preparing the session environment](https://github.com/Xpra-org/xpra/commit/00c208820b3dabbaaeebf4877bc2db701832fcff)
  * [fix SSH password authentication](https://github.com/Xpra-org/xpra/commit/844a27b3853e23162cd2ced0a47d211f3fe60036)
  * [honor per-socket SSH authentication settings](https://github.com/Xpra-org/xpra/commit/d3bdf0e1b9aa9ffbadbd56ee125d9d5da2ce23e1)
  * [accept encoded PEM certificates in `ssl-ca-data`](https://github.com/Xpra-org/xpra/commit/63ee477d8edf88136e299ef96198bade70830eb3)
  * [reject invalid `ssl-ca-data` instead of trusting system CAs](https://github.com/Xpra-org/xpra/commit/263d7e3620671b2ba35c687a9034a2800c2e5d0b)
  * [parse QUIC `ssl-ca-certs` paths the same way as TLS paths](https://github.com/Xpra-org/xpra/commit/df704803c4ee5d0abf0f971f5f558f4ef15d28d1)
  * [honor `ssl-ca-data` for QUIC connections](https://github.com/Xpra-org/xpra/commit/6968c60ae411115389e124d816fdbed7f311f5c2)
  * [refuse QUIC listeners when client certificate verification is required](https://github.com/Xpra-org/xpra/commit/5e70b0d79c8fcad82c6ca966d84bd8f728171e75)
  * [accept auto for set-lock and set-sharing control requests](https://github.com/Xpra-org/xpra/commit/34670337a7bfeedb361ae021d7b2cb3d5d4318aa)
  * [report the new value after set-sharing](https://github.com/Xpra-org/xpra/commit/9cb9084fa0ffbf004104eae699e6fcf80d290a63)
  * [send clients the correct lock state](https://github.com/Xpra-org/xpra/commit/62d148e592537b5d959da826bb582fc94d909eb1)
  * [show useful errors for invalid control arguments](https://github.com/Xpra-org/xpra/commit/557570211491be30456aefd1abc0968eb5c2c1e2)
  * [identify missing client UUIDs and skip clients without audio in audio controls](https://github.com/Xpra-org/xpra/commit/0f49a98a18bfe7fce3b800f671fc72f8101c7f34)
  * [fix SQL authentication and database management tools](https://github.com/Xpra-org/xpra/commit/f05fd28e07483e89ee97fedab8815f35cecf47bc)
  * [fix Kerberos and GSS authentication command line tests and their exit status](https://github.com/Xpra-org/xpra/commit/b07662276cbef9610a839366f90933512d69bc8a)
* Network and proxy:
  * [usernames and passwords in connection URIs can be percent-encoded](https://github.com/Xpra-org/xpra/issues/5260) - this may break existing URIs: a `%` followed by two hexadecimal digits must now be written as `%25`
  * [send the correct permission error when refusing a proxy server registration](https://github.com/Xpra-org/xpra/commit/d5ede996bc6256543a5596d4cf25dc22b44c6bd2)
  * [adopt handed over connections before routing registration packets to the server](https://github.com/Xpra-org/xpra/commit/baaaa9b356cd8a2e8e1e8570a3719aae1b73923d)
  * [count QUIC WebSocket and WebTransport streams towards the connection limit](https://github.com/Xpra-org/xpra/commit/e2cb65530a28c98c8e432c69f8c532fb745caaa4)
  * [release the connection slot when handing a connection to the HTTP server](https://github.com/Xpra-org/xpra/commit/2a01dc9780a2fb153fab8bf0b26c82312ab97985)
  * [fix IPv6 address matching in `ip_match`](https://github.com/Xpra-org/xpra/commit/c266c0bd5491a6dd32e3c1613e0f691b5bb4c05d)
  * [redirect HTTP directory requests to their URL path instead of a filesystem path](https://github.com/Xpra-org/xpra/commit/8433d721cd46f2c65c144ea8e802957aa3f00934)
  * [report disabled IPv4 system settings as false](https://github.com/Xpra-org/xpra/commit/79513ccc4c8e1fce54f6a3d8e4788eca69b6b469)
  * [apply QUIC listener socket options to each WebSocket and WebTransport connection](https://github.com/Xpra-org/xpra/commit/6124c218e63d380ac5e98a9554cc05cbe2187d83)
  * [keep HTTP headers separate for each connection](https://github.com/Xpra-org/xpra/commit/6d40d15c5f95322d9ba0882d49cba4475645f234)
  * [shorten long mDNS instance names so services can be published](https://github.com/Xpra-org/xpra/commit/99b6be6d43cbac64f2d2e9efe539e93700f969c5)
  * [accept RFB challenge responses followed immediately by more client data](https://github.com/Xpra-org/xpra/commit/737cb666867d02e17b9bc9d40c55f8cf9bc3a6ba)
  * [fix formatting of UPnP and proxy messages](https://github.com/Xpra-org/xpra/commit/2aa3792867c81d8289b66f2e034220ca7cd07ed2)
  * [close VSOCK connections and file descriptors reliably](https://github.com/Xpra-org/xpra/commit/3a348e0a142200a76552557356670ccfc222bf01)
  * [preserve the case of SSH host aliases in display URLs](https://github.com/Xpra-org/xpra/commit/a60462363d2978f68b94583be6dd0220f3909187)
  * [free rencodeplus buffers when packet encoding fails](https://github.com/Xpra-org/xpra/commit/0930c9f6fb16dfc5759aa2fb759e4be23f66cfdb)
* D-Bus:
  * [include the client UUID in Event signals](https://github.com/Xpra-org/xpra/commit/82af6fd54b8ebb12c6d7860663f6f77b52f2b733)
  * [allow `ToggleFeature` to turn features off](https://github.com/Xpra-org/xpra/commit/6ce9e4971700cf6a6900dab0f5f510b2cda63d57)
* Windows:
  * [detect print job start failures that previously left the client waiting](https://github.com/Xpra-org/xpra/commit/40d1d0f75c565436b2ef684da33492c6d75e2aa5)
  * [handle OpenGL context creation and painting failures](https://github.com/Xpra-org/xpra/commit/8512eec03e519535c44ccbadaa7854f164078f4c)
  * [release GDI bitmaps when screen capture fails](https://github.com/Xpra-org/xpra/commit/e0377cf6dde17affb83fbff10705beeffe115d1c)
  * [exclude Xpra windows from Windows shadow sessions](https://github.com/Xpra-org/xpra/commit/38add269025efc4ab9306bf8f45c9e2a51d3b020)
  * [find the taskbar so Show Desktop works and shadow sessions skip it](https://github.com/Xpra-org/xpra/commit/3d8b61682b09a89033486e1a12700c3a7cb7fea2)
* X11 and GTK:
  * [fix a memory leak when setting the X11 keymap](https://github.com/Xpra-org/xpra/commit/7fbf195e5948fa5871116520d8c3009c32e4bf58)
  * [allow window filters to encounter X11 properties with unknown types](https://github.com/Xpra-org/xpra/commit/2c8d9a3e6597cd5845465a8062a1873af30c381b)
  * [correct error messages for X11 keyboard rules files](https://github.com/Xpra-org/xpra/commit/40f443d1f6d722a144f2ba1af74929a250e6993a)
  * [answer X11 clipboard requests even when owner targets are invalid](https://github.com/Xpra-org/xpra/commit/2e66a573fc7097d88dad823895fcee5ce1ef641b)
  * [fix memory leaks when configuring X11 RandR](https://github.com/Xpra-org/xpra/commit/a8012419436c409064ba59512604eaf4df7395e0)
  * [fix a memory leak when reading an X11 window class](https://github.com/Xpra-org/xpra/commit/7775ac38c0bc2af8f22f3a101d4513a5d274e0dd)
  * [fix the XSettings command line tool](https://github.com/Xpra-org/xpra/commit/9ae9358deafc2ca827a201b7b2240d33e823cf4d)
  * [detect new XSettings managers reliably](https://github.com/Xpra-org/xpra/commit/35093a0e7b17ea8ea75c8af8ea2854a4763b7df4)
  * [honor X11 aspect ratio size hints](https://github.com/Xpra-org/xpra/commit/fecda92223b98ff8c0a6c93753d648684ab8ff59)
  * [avoid GTK clipboard crashes when no owner or target is available](https://github.com/Xpra-org/xpra/commit/b362c3f1192ef738104be28735dad864ad5da62d)
  * [free X11 property data on every path](https://github.com/Xpra-org/xpra/commit/e23a2a2955918b3190767257126ab0aab4d9ec26)
* Client and interface:
  * [parse resolutions written with a comma separator](https://github.com/Xpra-org/xpra/commit/ca492e7e6d78bdd4b84434c8db35d31595d031f6)
  * [sort names containing dashes or decimals correctly](https://github.com/Xpra-org/xpra/commit/3c4c9f665492d9846264edebe005a7263304f41f)
  * [handle an empty hostname in connection arguments](https://github.com/Xpra-org/xpra/commit/b97e18e5a6833582ff2932fb8527b6f97c280d0d)
  * [support encrypted connection links with v7 AES options](https://github.com/Xpra-org/xpra/commit/191632aa820dc4327702b452685c2e4e1988f195)
  * [open launcher links that include a URL path](https://github.com/Xpra-org/xpra/commit/17657a03fc4919c28c5cbf26dafa693dee6b2df3)
  * [honor cursors enabled by the server after connection](https://github.com/Xpra-org/xpra/commit/23093e0d51ff9878b392e53ddd2d75801d34aa3f)
  * [release the webcam color converter after startup fails](https://github.com/Xpra-org/xpra/commit/d185074b2585d2ae1b35dca99f519bc12fc6aa07)
  * [preserve tray menu preferences when server settings change](https://github.com/Xpra-org/xpra/commit/d43799d1ab5476da1407e6fe76dc607247464b4c)
* Capture and graphics:
  * [report failed macOS screen captures without using a missing image](https://github.com/Xpra-org/xpra/commit/cc6f8f4aa3a65d7531362e050f9b49adf4e40752)
  * [use the shared CUDA copy function for Linux NvFBC capture](https://github.com/Xpra-org/xpra/commit/b4aed780d8d98b0e2261880a1c4010ae0ba5a903)
  * [fix Windows NvFBC captures away from the origin or with padded rows](https://github.com/Xpra-org/xpra/commit/cd48ed8203ccc7c1d90a8f07ee0051ea45fb8286)
  * [avoid using a Linux NvFBC capture session after closing it](https://github.com/Xpra-org/xpra/commit/aeb6008de5d6b7cb4450d331f93d18a92b7c36b1)
  * [preserve Linux NvFBC driver error messages](https://github.com/Xpra-org/xpra/commit/3ad8d2599b43e4e27546469c708c213cf1165f3e)
  * [show why a platform OpenGL context could not be imported](https://github.com/Xpra-org/xpra/commit/317ff6425e23e9ef99b337a4da99be6880ab6a2f)
  * [restore GLX contexts with PyOpenGL 4](https://github.com/Xpra-org/xpra/commit/633150b1ddbe943ec71f5cffc832b0749306d4c2)
* Maintenance:
  * [adapt disabled-feature tests when legacy compatibility is disabled](https://github.com/Xpra-org/xpra/commit/2663420309c8e0828cbfac6460c9741af56e522d)
  * [skip the Wayland module check when its backend is not built](https://github.com/Xpra-org/xpra/commit/15bb9e7c23c17edf8b6f700f344527375a5e418d)
  * [make the network settings test work with Cythonized modules](https://github.com/Xpra-org/xpra/commit/8e912a5f55bc37a4a2e1ca65809433373cb56d4e)
  * [show the correct extra text in `--delay-tray` help](https://github.com/Xpra-org/xpra/commit/2cdf5e4a7eb07067198cd2abfa1cf10e3a0f773d)
  * [install a supported aioquic version for CI tests](https://github.com/Xpra-org/xpra/commit/24f5e78fdd853a31aa42ca108f5db495bdfebbc7)
  * [skip QUIC trust anchor tests when aioquic is too old](https://github.com/Xpra-org/xpra/commit/5b748a54c561802c6e87eb9eecdeb80d5f7cffb5)
  * [supply credentials for `auth=allow` in the server socket test](https://github.com/Xpra-org/xpra/commit/d7aad04bb918e10a429273ab0f6f22f584556026)
  * [fix the QUIC listener test's `InitExit` import](https://github.com/Xpra-org/xpra/commit/f723e478f619910a190a89e0ccf14d726a78200f)
  * [adapt QUIC listener and trust anchor tests to the 7.x APIs and Cythonized classes](https://github.com/Xpra-org/xpra/commit/96d6f6fbdd3338fb489f6da7fc16f8c151647080)
  * [run QUIC version tests with Cythonized modules](https://github.com/Xpra-org/xpra/commit/dedf86829c107166b48cebb015c4ce82f456e0b1)
  * [use the decoder output colorspace in the RGB roundtrip test](https://github.com/Xpra-org/xpra/commit/ff7b3860a6f400cd4a0e89917fcb8c6d9d0a2c84)
  * [verify decoded data in the compression wrapper test](https://github.com/Xpra-org/xpra/commit/23e647a22b0a09c98d59696853260991d19fedb4)

## [7.0.3] 2026-12-21
* 🔧 Platforms, build and packaging:
  * [require Pillow for the GTK RPM and fix directory matching during installation](https://github.com/Xpra-org/xpra/commit/114c19ab9ef0f1ea6f124b0c35300ce8185df9ae)
  * [fix Python 3.15 traceback logging under seccomp](https://github.com/Xpra-org/xpra/commit/ea0ba1e0da7ab2c61cfaad99ce709901297090fa) [and preload `re` and `sysconfig` before filtering](https://github.com/Xpra-org/xpra/commit/45d102a1ab696714a6ff2b81c12b9cb37f71a0f8)
  * [validate the uinput device version before converting it in the udev helper](https://github.com/Xpra-org/xpra/commit/ce1d98410dbf6d380ea2d0422a068a2b5838df52)
* RPM repository updates:
  * [PyOpenGL 4.0.0](https://github.com/Xpra-org/xpra/commit/866a21cbccdb2ba2e946792b5558c25d3a15c57c)
  * [2026-12-09 libyuv snapshot](https://github.com/Xpra-org/xpra/commit/8c6804862520fde0fddf6eff6cab299e0b1eb81d)
  * [aioquic 1.9.3](https://github.com/Xpra-org/xpra/commit/43d4d7da2ec4582e92f4dd4229a4168ca94baa6f)
  * [fido2 2.3.0](https://github.com/Xpra-org/xpra/commit/506d1dd106c4c8033d36901c183465b8847960dc)
  * [pip 26.3.1](https://github.com/Xpra-org/xpra/commit/4df16ced7d590282a9da496c7b8bca5f18f284f2)
  * [pynvml 13.620.70](https://github.com/Xpra-org/xpra/commit/a758ca58ccb5cb82fd2a76b515bee1ebb92137cb)
  * [cryptography 51.0.1](https://github.com/Xpra-org/xpra/commit/0efb4e265842ebf72654929b231f03a583e27b35)
  * [PyYAML 6.0.5](https://github.com/Xpra-org/xpra/commit/4f1801a11bdc8e77c9c832dd125c3b63dcdad70b)
  * [pylsqpack 1.2.0](https://github.com/Xpra-org/xpra/commit/bbd79e53f2c877529ec9f27ca170093dc17e0175)
  * [aioquic 1.10.0](https://github.com/Xpra-org/xpra/commit/eac44662f2f6cf5e3b393c04b1366644bb24e306)
  * [python3-gobject 3.58.2](https://github.com/Xpra-org/xpra/commit/b0bf03bcee5a4142113f1041a2f5d8ea3a3c3791)
* 🌈 Encodings:
  * [`libva h264` decoder crash with some specific versions / hardware](https://github.com/Xpra-org/xpra/commit/37f0df9a3e61e837fcbf7adf91eecf06a6cafca9)
  * [`libva h264` encoder errors with i965 driver](https://github.com/Xpra-org/xpra/commit/ef23e33bd2e8057ed5b4b9edb140ee2c49486e83)
  * [`libva vp8` encoder crash on iHD](https://github.com/Xpra-org/xpra/commit/2378fa52fd289bbc34f2db3636e0c9b87bda08fb)
  * [use the selected DRM render node for oneVPL H.264 encoding on Linux](https://github.com/Xpra-org/xpra/commit/c0358a6ff0376549e4e564665c02b9754a1fc5f6)
  * [stop advertizing dead decoders](https://github.com/Xpra-org/xpra/commit/19a76dc5cac55c79e13b179f8a3b20793a55527f)
  * [CI OOM failures](https://github.com/Xpra-org/xpra/commit/cdd09ac045f7fe979bf81db935b0d8055f8d17a0)
* MS Windows client:
  * [empty images on clipboard](https://github.com/Xpra-org/xpra/commit/0a4ce2c4074810e95f79bb184eac2377f0266e2b)
  * [`GDI` renderer does not paint transparent windows at all](https://github.com/Xpra-org/xpra/commit/893602a68b19019d87fedf2e01bc100807662463)
  * [popup menus and tooltips could steal focus from their parent windows](https://github.com/Xpra-org/xpra/commit/14827d3ffc5f52acdafed46c74f6b86ec0424a7c)
  * [don't enlarge windows to the system minimum size](https://github.com/Xpra-org/xpra/commit/b22ccf1e50b239d153e32786daa0db906f3058bb)
  * [remove the edges of undecorated windows](https://github.com/Xpra-org/xpra/commit/5282f197cbb39f5579d54f5312b5bdb8befdd926)
* Security:
  * [send only certificates during TLS upgrades, excluding private keys from certificate data](https://github.com/Xpra-org/xpra/commit/a52d23d582c8cc0091cc27d7b7bf23b723a29024)
  * [pin the presented certificate after accepting a TLS hostname mismatch and warn when it changes](https://github.com/Xpra-org/xpra/commit/26350707e443935624cb497a83c2ac79b95bc5e6)
  * [prevent users from binding to privileged ports via proxy starts](https://github.com/Xpra-org/xpra/commit/267fcc066c7c1f01137b2454596f279a3f22c4d6)
  * [also validate automatic ports against minimum port contraints](https://github.com/Xpra-org/xpra/commit/9e8f7006d330ffce9249028ba7486172163c153f)
  * [prevent clients from abusing `source`, `source-start` or `sessions-dir` via proxy starts](https://github.com/Xpra-org/xpra/commit/5eb9f428c2e87560ffb627a8e7170c9523686a3c)
  * [discard clipboard targets carrying serialized objects](https://github.com/Xpra-org/xpra/commit/65cb9a5c8e5749b6a1b91f341643d05b02c7b6be)
  * [make it possible to disable hardening](https://github.com/Xpra-org/xpra/commit/9b1994df5cc47dc12808b90e267b37533ce482c7)
  * [refuse root session upgrades with `--uid` or `--gid`](https://github.com/Xpra-org/xpra/commit/d467177750b4b88d28e42b047fede987c129e1e0)
  * [drop root privileges permanently before session setup and restrict privileged proxy starts](https://github.com/Xpra-org/xpra/commit/dd7682aba0d07bee07ad5f8783d0756327a88f53)
  * [protect proxy and session paths across privilege boundaries](https://github.com/Xpra-org/xpra/commit/43ea8744894d686cc3700b12c7f0609a8a0c2ceb)
  * [apply clipboard target restrictions to eager clipboard data too](https://github.com/Xpra-org/xpra/commit/906a2006fd4b838bccbfe8cdbd4374db9a8cb5f2)
  * [check image dimensions and notification icon sizes before decoding](https://github.com/Xpra-org/xpra/commit/f8fe8fd8aa0d4983b3e15bae24f25a198fe7049b)
  * [limit SSH reads and wait times before authentication](https://github.com/Xpra-org/xpra/commit/77d28faf5b0d7d241d86725c6e3b8cb9fd7033be)
  * [limit packet sizes and concurrent handshakes before authentication](https://github.com/Xpra-org/xpra/commit/95c41f16420e4ce395582f64c7486d4879d9cf4c) [and cap local Unix socket connections too](https://github.com/Xpra-org/xpra/commit/4d39b3af73e732e67bc60d0158dad2f072abcf31)
  * [honor per-socket options for unauthenticated hello requests](https://github.com/Xpra-org/xpra/commit/a6370f36654be457e25c4fe0c6c6f4d68b8504b6)
  * [send an Xpra-specific machine identifier to peers](https://github.com/Xpra-org/xpra/commit/7a82892e5e59fe68d208c94aee6df80e4320c555)
  * [redact connection passwords from prompts, session information, and logs](https://github.com/Xpra-org/xpra/commit/69cc1cc9803d6e535b4b2cd047f1763caa91085a)
* Authentication:
  * [check ownership and size when loading FIDO2 and U2F public key files for root-run servers](https://github.com/Xpra-org/xpra/commit/ff58c9936809afb54c8ef2bd72bef6798ccce26c)
  * [escape usernames in LDAP bind names](https://github.com/Xpra-org/xpra/commit/b9f0e8c862c2bf7ed7dbaac783c7fdda89bb3314)
  * [require verified LDAPS, set network timeouts, and use the authenticated local account for session ownership](https://github.com/Xpra-org/xpra/commit/8926cfec4cbd374644b72c5d7b833669a6189101)
  * [require verified LDAPS and a configured bind principal for `ldap3`, and use the authenticated local account for session ownership](https://github.com/Xpra-org/xpra/commit/8b075e9ab4c0685ad061819681f26fa66a5403a9)
  * [use the authenticated local account for Kerberos password sessions](https://github.com/Xpra-org/xpra/commit/f60f1b16ed64d8ab04ab37489d48dcdafbd50b93)
  * [verify the GSS principal and use the authenticated local account for session ownership](https://github.com/Xpra-org/xpra/commit/c0460df9c0fdda8628a3916ece31a084d570246a)
  * [verify the Kerberos ticket principal and use the authenticated local account for session ownership](https://github.com/Xpra-org/xpra/commit/017619bc6e408330c69a19037b2e5b0c5f099c03)
  * [compare OAuth bearer tokens as bytes](https://github.com/Xpra-org/xpra/commit/26bc291944d9ef31e62316052e730fb0b57215be)
  * [validate OAuth introspection endpoints and token claims, and redact authenticator settings from server info](https://github.com/Xpra-org/xpra/commit/e53824bedada1793e31c3de148d5b65601571d22)
  * [bind Keycloak authorization to the provider identity and local account, and require encrypted transport](https://github.com/Xpra-org/xpra/commit/707c93ea858c01ddf9683fb9e46407fa03a2c13d)
  * [pass the full username to the configured `exec` authentication helper as one argument](https://github.com/Xpra-org/xpra/commit/babf51b07398b7a6f2314af546dd53e54681871b)
  * [schedule authentication fallback on the main thread](https://github.com/Xpra-org/xpra/commit/ce4539baf71dde6f6f6031cd5b2acede74aa5d9f)
  * [avoid accepting clients that disconnected during authentication](https://github.com/Xpra-org/xpra/commit/a0ec51758af1ca93e069434b537d8d1895052842) [and stop authentication work after disconnect](https://github.com/Xpra-org/xpra/commit/ab55e74029e7bc330f1746c9c207e2aee74b4ef6)
  * [run password proof verification for missing accounts to reduce login timing differences](https://github.com/Xpra-org/xpra/commit/a94828bc591a6fa9b8171ff81577638c017181bf)
  * [apply the original listener's authentication settings when a connection upgrades to SSH](https://github.com/Xpra-org/xpra/commit/d3dd7357fc1dbf88f1f86d4a61a5e41507e53e8b)
* Proxy:
  * [allow root proxies to start non-root sessions without reading user configuration as root or launching system daemons](https://github.com/Xpra-org/xpra/commit/7e2005eac357f3770e876002a03cd7f575f07b05)
  * [ignore session start overrides containing control characters](https://github.com/Xpra-org/xpra/commit/eb59671385fc60a0f865a1910261b59d6b934f2e)
  * [accept server registrations only on sockets with `register=on`](https://github.com/Xpra-org/xpra/commit/d42936f1bb25001076dbeb5f75598dc5d2b998be) [and fix the registration test setup](https://github.com/Xpra-org/xpra/commit/24347f9b7e8cd0eb3d0dec1ebb3df5ff602bf5ed)
  * [document that every client of a `live` proxy can reach every registered session](https://github.com/Xpra-org/xpra/commit/dfec515d48e8ad8257efe8cb977880536d3bd0ee)
  * [prevent client timeouts when the proxy loses the session handover packet](https://github.com/Xpra-org/xpra/commit/837a5a38807f8f1069462b09f6369c39a51b2743)
  * [log why the proxy refused or ended a server registration](https://github.com/Xpra-org/xpra/commit/d05a7434bb195842b5a7118af3a0025ab75abfdd)
  * [prevent the login timeout from dropping registered sessions](https://github.com/Xpra-org/xpra/commit/2e688fba256951de7f9b5f4b14e8381e16abc2e0)
  * [preserve the proxy socket directory owner when correcting its group](https://github.com/Xpra-org/xpra/commit/3059f6be6c05ebc18c3f4c0aca3523a180bf17f1)
* HTTP:
  * [limit POST request body sizes](https://github.com/Xpra-org/xpra/commit/c63dd545d0f0f90742913abc7dd22f642796ef34)
  * [limit the combined size of the request line and headers](https://github.com/Xpra-org/xpra/commit/f5d1ddcf3172ea50e146b1b70829368a4d4b07e1)
  * [compare Digest authentication responses as bytes](https://github.com/Xpra-org/xpra/commit/582e0bc247a8516c966e60190559eed136c777c9)
  * [compare Basic authentication credentials in constant time](https://github.com/Xpra-org/xpra/commit/df4644e93d0b15d23170d2f4a13bb7bd6589e005)
  * [reject overlong `Content-Length` values](https://github.com/Xpra-org/xpra/commit/58691c177edca41be86e3e1dd2cfe44c305e41f4)
  * [reduce CPU use when compressing files on demand by defaulting to gzip level 1](https://github.com/Xpra-org/xpra/commit/37d6c7abfddda3b6bd6d21af86ec5f41540e1a7c)
  * [show the URL path in directory listing titles](https://github.com/Xpra-org/xpra/commit/0f107c10b3ed71b9e90ff7bbfbc4c6820edc481e)
  * [escape control characters in HTTP request logs](https://github.com/Xpra-org/xpra/commit/17434d552ca61715d37233c4467e7dbf1265c90f) [and fix the malformed-request logging test](https://github.com/Xpra-org/xpra/commit/060ea432569bb85ddf4e820d8628014d01261606)
* WebSocket:
  * [limit frame sizes and reduce copying when reassembling fragmented messages](https://github.com/Xpra-org/xpra/commit/33348ca8c636915648dc052b7d63c2a6a79400ba)
  * [reply to pings](https://github.com/Xpra-org/xpra/commit/966ef53c664320254927f759d96b5a8e61eda910) [and stop replying after protocol cleanup](https://github.com/Xpra-org/xpra/commit/246f6c341d3e3921113d8c627a4147cad4b5cb97)
  * [limit small frames between Xpra packets](https://github.com/Xpra-org/xpra/commit/0efdce9adeeee4a6d2ddc4e33231a254dac3576a) [and count each frame once across partial reads](https://github.com/Xpra-org/xpra/commit/49b66f3cd8a44e069e349fc519aedd4662b5f2c9)
  * [test control frames between message fragments](https://github.com/Xpra-org/xpra/commit/33b7208aaff494fe96c9e95432953962eabb4b73)
  * [report a protocol error for unexpected continuation frames](https://github.com/Xpra-org/xpra/commit/842c0eded3cacb3626eca8f4284570c6b05ef966)
  * [limit the size of the upgrade response the client reads](https://github.com/Xpra-org/xpra/commit/5bfeb27acc42bb00d6f2131e8df892996869a1ea)
* QUIC and HTTP/3:
  * [release blocked readers when a connection closes](https://github.com/Xpra-org/xpra/commit/d83938bacaf9eb2341e03c1880552b58e869de2a)
  * [reject unsupported WebSocket subprotocols before starting a session](https://github.com/Xpra-org/xpra/commit/308f6b599ea2acd3906fb10d31bd3f93d1f40333)
  * [return HTTP 400 for requests with invalid UTF-8 headers](https://github.com/Xpra-org/xpra/commit/94945e50fac17af0a6a3187d0a68a82f9e18fdbf)
  * [send lowercase HTTP/3 response header names](https://github.com/Xpra-org/xpra/commit/8d63df6b7dfeef1deded0b6b970d7a2cb473a2ee)
  * [return HTTP 404 when a file cannot be read](https://github.com/Xpra-org/xpra/commit/b8f617b33caf9239067c05eaaa58265946119ff2)
  * [format `Last-Modified` as an HTTP date over QUIC](https://github.com/Xpra-org/xpra/commit/880875b9b6370f760c9aa4f8728e28ed9a545192)
  * [limit concurrent WebSocket and WebTransport sessions per QUIC connection](https://github.com/Xpra-org/xpra/commit/cb1f64c5efc87e52e9abe620a6d6a83b7e998adf)
  * [release stream handlers and sessions when their streams end](https://github.com/Xpra-org/xpra/commit/20114737f87d9f7fcdf54d6ae2be1337622443e7)
* VNC (RFB):
  * [limit clipboard messages, framebuffer rectangles, and Tight decompression](https://github.com/Xpra-org/xpra/commit/3b9cd888dd95f85d93cd86d48810fb066b2bc2df)
  * [allow direct `bind-rfb` connections when `rfb-upgrade` is disabled](https://github.com/Xpra-org/xpra/commit/af6c75ca45ad763cdbb759842937a79136540e1a)
  * [run authentication modules that do not use a challenge](https://github.com/Xpra-org/xpra/commit/962282c50159fb6ce90ed5a0e0f169cb2813dd9f)
  * [use the authentication modules configured for the incoming socket](https://github.com/Xpra-org/xpra/commit/302874e5198104e352500bab956be59621336c40)
  * [reject unsupported authentication configurations even with Python optimizations enabled](https://github.com/Xpra-org/xpra/commit/be54b0267acc1d98d0c7fa53094210523af3fbaa)
  * [restore VNC password logins by accepting responses without a client salt](https://github.com/Xpra-org/xpra/commit/6d55e41a85814b039984fd24c7fdbfa5bb2d24b5)
  * [send authentication errors to clients before disconnecting](https://github.com/Xpra-org/xpra/commit/d10fb8448c03d421463562eef3fc5c8099428c14)
* Major:
  * [virtual monitors misconfigured for negative coordinates](https://github.com/Xpra-org/xpra/commit/81c25153f315b549b0ad1ec236773839b102b998)
  * [only export per-monitor workareas if the monitors match the client's](https://github.com/Xpra-org/xpra/commit/6229c15f762007071ed6818deb368b23d63619ce)
  * [pycups clients fail to exit due to printer polling](https://github.com/Xpra-org/xpra/commit/433a221fc57b6ead6f663b2ed8f6915b023a3f69)
  * [desktop servers fail to start due to GSettings deadlock](https://github.com/Xpra-org/xpra/commit/37284cfb3d7097ebd1a06e23d25f20780cd67e10)
  * [focus / shape / workspace not applied or cleared](https://github.com/Xpra-org/xpra/commit/128781cc812a88a3e93a199e2defee959bf6ab89)
  * [restore workspace when re-connecting](https://github.com/Xpra-org/xpra/commit/29f97bf5b64d5f7f357b7557f255514a5baa1724)
  * [off-by-one sign checks for opaque regions](https://github.com/Xpra-org/xpra/commit/eb03ba680bbb0b2af6d649f008e041ee39c38f27)
    [and normalize region coordinates and dimensions before native calls](https://github.com/Xpra-org/xpra/commit/e56075b48f6be3005ea4f17d8731fc570160651c)
  * [prevent X11 clients from disconnecting when sending XI2 device details to servers using `xi` or `uinput`](https://github.com/Xpra-org/xpra/commit/ce4385005653bc91ab074c9f5c2dbbaca1715e33)
* Minor:
  * [skip X11 focus-state writes when removing the focused window](https://github.com/Xpra-org/xpra/commit/447557d1e3d216b519f5f0ae6086d05e4086e8a0)
  * [refresh rate parsing always returned 0](https://github.com/Xpra-org/xpra/commit/d19ee57f0581303821d74720bdd4362c33055f94) [+ improve tests](https://github.com/Xpra-org/xpra/commit/39d1de47bb20f510f6c82c76c3284640d99a19d8) [+ fixup](https://github.com/Xpra-org/xpra/commit/7c0aba7fe95f23f4eeca8effb6bdeb4a305e5ecf)
  * [try harder to find a valid render size or scaling value](https://github.com/Xpra-org/xpra/commit/a2b1936d0dc4dc680696546b3525f01723b87fd5)
  * [ignore the render size of stale configure packets](https://github.com/Xpra-org/xpra/commit/81a41d33ef42e9a7404afd4f39502062e4c5d0a9)
  * [reconnect to a restarted dbus notification service](https://github.com/Xpra-org/xpra/commit/141cdc0647853829b82e8c090b060739a89bb12e)
  * [don't report a failed monitor layout as applied](https://github.com/Xpra-org/xpra/commit/adcd2f1e81fd5081b072135bf06e99c172403af5)
  * [add a Swedish translation](https://github.com/Xpra-org/xpra/commit/eb1f7b93d1eacb130bde4f09357a5c7e5b755cbc)
  * [close inherited file descriptors in one range when daemonizing](https://github.com/Xpra-org/xpra/commit/a203b371d665d4b8e35be293068844380798eb07)
  * [preserve nested dictionary entries when printing](https://github.com/Xpra-org/xpra/commit/3972a793eacb6e24568ac5f26c7d4d729c02bbe4)
* Maintenance:
  * [fix type checks for the autostart dialog exit status and WebSocket opcode errors](https://github.com/Xpra-org/xpra/commit/b1359be3e2ac7f65d30ccf6589628d401fd8ba63)
  * [exercise the real configure-property handler in Wayland window tests](https://github.com/Xpra-org/xpra/commit/e5ca7a7e73e55ab572d68ac6dba4831864e88201)
  * [fix connection accounting in SSL tests](https://github.com/Xpra-org/xpra/commit/5c63a619d3999c5c2607e840bf301ed1f387eafd)
  * [extend backport verification to existing callers and lifecycle tests](https://github.com/Xpra-org/xpra/commit/600da578aa6f17ce768cf5bf7d0fd263883b77e4)
  * [fix a missing mock import in the authentication tests](https://github.com/Xpra-org/xpra/commit/7dd25312c77391fb9e9af6edb1c1be777d2658fc)

## [7.0.2] 2026-12-06
* 🔧 Platforms, build and packaging:
  * [fix YUYV conversion builds with older libyuv](https://github.com/Xpra-org/xpra/commit/ce009034b92c0a2b4f56a289ab4b36c96bce901a)
  * [Ubuntu Jammy build failures due to dangling symlink](https://github.com/Xpra-org/xpra/commit/9af9151e04db1887016f2b2a039fd92363894c26)
  * [RPM python-packaging 26.4](https://github.com/Xpra-org/xpra/commit/2c2ae579cea94d78424274826d70c58c62f2b69a)
  * [RPM python-aioquic 1.9.2](https://github.com/Xpra-org/xpra/commit/d4c11b257dc4dc497cbfda5a2c65bfab69fe10d9)
* MS Windows client:
  * [don't map windows while applying the tool-window style](https://github.com/Xpra-org/xpra/commit/49bc30fb4dd41b4add5f95b50aa892918a1298ba)
  * [only make owned dialogs tool windows](https://github.com/Xpra-org/xpra/commit/a7c30ebd1e77cd2b24cf3272a7863e010d6020c9)
  * [clear `WS_EX_APPWINDOW` for tool windows](https://github.com/Xpra-org/xpra/commit/c4222f4d26f982dbdddb0f3d132a2b814fb87cf6)
  * [capture the mouse while a button is held](https://github.com/Xpra-org/xpra/commit/de59cbaba39e82f6a814a0c6766afb95f27d6d9d)
  * [ensure we initialize the platform code](https://github.com/Xpra-org/xpra/commit/23a34c2adc61601febccdc2712badbc632f36bb0)
  * [group the taskbar buttons by application](https://github.com/Xpra-org/xpra/commit/2e5c5dac710e101acb6a9a4c310f0f784ee2f3cc)
  * [stuck buttons](https://github.com/Xpra-org/xpra/commit/ff235b7858f8372e9713dc60f1b6d79ccdac5772)
* xauth:
  * [pass the cookie on stdin](https://github.com/Xpra-org/xpra/commit/8fa90f3980174048937373178bbf48d672f25570)
  * [don't log the cookie](https://github.com/Xpra-org/xpra/commit/c66cd5467976ec651f66fe215fd778cab8567955)
  * [always require a cookie](https://github.com/Xpra-org/xpra/commit/bc55935a63b5d51b184b7e44930fdd7c4eb94b5a)
  * [use a cookie with `xvfb` subcommand](https://github.com/Xpra-org/xpra/commit/134ccec045a60d90df9886c47ac2835ef5a93e01)
* NVENC:
  * [stop init failures from piling up cleanup threads](https://github.com/Xpra-org/xpra/commit/a201314053085ce0bbf9aeea667fd173500acd9d)
  * [context cleanup race condition](https://github.com/Xpra-org/xpra/commit/62b19fe0f7258a5efe9b70cf843b20c06fb44358)
  * [context leak with client connections](https://github.com/Xpra-org/xpra/commit/b4855934fd3e7633115cdcde1cca67d476fb4db4)
  * [small memory leak](https://github.com/Xpra-org/xpra/commit/25cd78f57d43f50e49dd9cd8c6c8b32be81a22f8)
  * [module init leaked a session](https://github.com/Xpra-org/xpra/commit/73d8e9289cf69d62d61a31f4a3a91bcdee8971fe)
* Major:
  * [remote start failures when specifying some backends](https://github.com/Xpra-org/xpra/commit/73d8d389eb4e597889436b92bed95469c87fab9e)
  * [avoid synthetic drags on stationary clicks](https://github.com/Xpra-org/xpra/commit/591b42fc77dffded02d04195e51e9761c9a6b60d)
  * [avoid losing packet formatter wakeups](https://github.com/Xpra-org/xpra/commit/d2dead926a768045217c74f17cac983129d44ce0)
  * [error releasing buttons on client disconnection](https://github.com/Xpra-org/xpra/commit/355cb707811b954e8f411877ace839c1f84fb5d5)
* Minor:
  * [avoid `None` values in window properties](https://github.com/Xpra-org/xpra/commit/db2e7cc30f39a1d400b3c921103ecdbca53b1f43)
  * [allow pointer input on the root window](https://github.com/Xpra-org/xpra/commit/b7074256fa16ceb1748c6d88599981b30afc0c3a)
  * [keep the geometry notifications of each window separate](https://github.com/Xpra-org/xpra/commit/9a62f9cce1fdb4a9c76f5c1eceafe70102c43524)
  * [don't error out on empty bind values](https://github.com/Xpra-org/xpra/commit/f75a1ca5ddb404ceceac0a3de65f8ea08544fdff)
  * [fix xpra info with desktop and monitor servers](https://github.com/Xpra-org/xpra/commit/b940e2c7c698255b4252ddf196a8f0e6e6215911)
* Cosmetic:
  * [kill test files that hang, so CI reports them](https://github.com/Xpra-org/xpra/commit/1ba4b6b4f692968763dd77c1ec303ca9d0c4ae6b)
  * [build the CI tests without pytorch](https://github.com/Xpra-org/xpra/commit/6452548b59d5272e75291c0fbcf1eb827083ad4e)
  * [don't add window grouping refs twice](https://github.com/Xpra-org/xpra/commit/98f85bf5b722acc0e1e17f0e68447124af442171)
  * [flaky unit test](https://github.com/Xpra-org/xpra/commit/a2a34cea57099164c5ad17c0b1109d7d9b99d841)

## [7.0.1] 2026-11-30
* 🔧 Platforms, build and packaging:
  * [the codec package depended on unavailable OpenJPH library versions on Debian Forky and Sid](https://github.com/Xpra-org/xpra/commit/5cf7aeb44a6d948391fa2dc3c95f3e3ce70fa9a8) [and Ubuntu Noble](https://github.com/Xpra-org/xpra/commit/d1683afb6f8c129674fa29202fbff4ded95bc768)
  * [`libvpl` is only available for `x86_64` RPM builds](https://github.com/Xpra-org/xpra/commit/57cfe768d13f165c77ab674500988be420cd2374)
* RPM repository updates:
  * [aioquic 1.9.1](https://github.com/Xpra-org/xpra/commit/bba04e829edfd2c839295ce74ac3bcd43e1fd84e)
  * [pylsqpack 1.1.2](https://github.com/Xpra-org/xpra/commit/4b15dd3a6ba264dda4a2ff74172ad67b2c5a9181), [1.1.3](https://github.com/Xpra-org/xpra/commit/d6748ed9a7051250752e3377edc65593184eeadd)
  * [NumPy 2.5.5](https://github.com/Xpra-org/xpra/commit/1d4e60e358011c67bddb629387a8fa4a12f07083)
  * [TorchVision 0.29.2](https://github.com/Xpra-org/xpra/commit/9607adc0444dd7c0fe60c883e5ec060660756b22)
  * [2026-11-18 libyuv snapshot](https://github.com/Xpra-org/xpra/commit/cccf57b9e3d6111418a1afd878c1ee8b02deb020)
  * [pip 26.3](https://github.com/Xpra-org/xpra/commit/3b96b4d04270ef276279ca8da6e1656144d8f4d2)
  * [setuptools 84.2.1](https://github.com/Xpra-org/xpra/commit/4b59b4ad76074e746e56a1b5615c54b9cbebd1f8)
  * [dbus-python 1.5.1](https://github.com/Xpra-org/xpra/commit/24c8f0192c5c8adf434c5f6b866ba628cf5e8e1d)
  * [PyYAML 6.0.4](https://github.com/Xpra-org/xpra/commit/dc3ce26037be6b683794958059ee7a73e1422651)
  * [Cython 3.3.2](https://github.com/Xpra-org/xpra/commit/581998bd839cdd011aaf2304f512fbf0ddb239b0)
* MS Windows client:
  * [windows appeared in the wrong place on desktops with monitors left of or above the primary display](https://github.com/Xpra-org/xpra/commit/7834044daa8b38d0fc96e40665a399c7ef8e68e1), [and application-initiated moves and resizes started from the wrong position](https://github.com/Xpra-org/xpra/commit/8d48004d0423f805c07c98d9f47a81cfaeddf69c)
  * [window frames and content areas were the wrong size on monitors with a different DPI from the system DPI](https://github.com/Xpra-org/xpra/commit/cdf184bf2e73b6f275252144ac3fbb15e1dc1de5)
  * [windows could be sized or positioned incorrectly on very large desktops](https://github.com/Xpra-org/xpra/commit/bc3856100a6681fc71c22bd67c145b554a3f8eb0)
  * [changing desktop scaling could size windows incorrectly](https://github.com/Xpra-org/xpra/commit/36b15e854308f85edbcefc50f4c51711c0c1f2b6) [and try to resize minimized windows](https://github.com/Xpra-org/xpra/commit/9ea71854de8fffcf63431b9fd3a42f4cd4a95197)
  * [maximized windows rendered at the old size and the server could still see them as maximized after restore](https://github.com/Xpra-org/xpra/commit/0f982f26f397d4da66bce868ae6491884b7061d0)
  * [windows restored from the taskbar could remain unmapped on the server](https://github.com/Xpra-org/xpra/commit/5c9ec83d6a026a1defc1dcaac0fa3cdbf0339802)
  * [the pointer was trapped inside open menus, making submenus unreachable](https://github.com/Xpra-org/xpra/commit/4a7b45f0f5959e90bb42b1604fe5094ecbf6a65b), [and open menus could linger after switching applications](https://github.com/Xpra-org/xpra/commit/bbc6297915eb05cb04aa66b0561daa8de49089f7)
  * [clicking a window marked to stay inactive could steal focus](https://github.com/Xpra-org/xpra/commit/4008c2a785009e02a7b04ba6821e9314150b993f)
  * [unchanged window stacking following lock + unlock](https://github.com/Xpra-org/xpra/commit/1e2053e66da8188d92cfa05431b0a3c652e92180)
  * [errors processing logon / logoff events](https://github.com/Xpra-org/xpra/commit/59d20c973fc4cae8e584c1ba29bac92a2808f068)
  * [test path fixup](https://github.com/Xpra-org/xpra/commit/ccf349d5d6d443c2642d98496df5188c01c80c89)
* Client and desktop integration:
  * [clients ignored server changes to bells, cursors, webcam, clipboard and its direction, bandwidth limits and whether they could start commands](https://github.com/Xpra-org/xpra/commit/1a49fe0245f3ca867a498d161e3d690dfbbe6b17), [and the Monitors menu and session info kept showing the initial display capabilities](https://github.com/Xpra-org/xpra/commit/cf3644d2b7e0513dbae08e5da98ce9a14c26199b)
  * [the application launch menu could show stale entries on MS Windows and macOS](https://github.com/Xpra-org/xpra/commit/ec47738e6734546d9ab49e7768566e145bfde68f)
  * [cursor hotspots outside the image bounds could cause errors](https://github.com/Xpra-org/xpra/commit/c43f57dbe1e35b25f91d750c110fd565e1a11e34)
  * [the session start dialog could mishandle unset option values](https://github.com/Xpra-org/xpra/commit/0520dc635c88f8e7f7a79adc72946f65232c5150)
  * [forwarded tray icons reported stale geometry after display scaling changed](https://github.com/Xpra-org/xpra/commit/070683d9be5990af7288ecab9064bb24daf557e1), [and server resize requests for tray icons caused errors](https://github.com/Xpra-org/xpra/commit/b8064c8b1feb3296bc02bf5126858dd43814822e)
  * [the X11 desktop work area was offset when a monitor sat left of or above the primary display](https://github.com/Xpra-org/xpra/commit/befa84b85dac648242953bffa02dc932bfe3c9fa)
  * [application window icons were missing when the desktop entry matched only by `StartupWMClass`](https://github.com/Xpra-org/xpra/commit/d3dbfb2c1cfc065b0a477a8196e9bc380cbf400c)
  * [a failed signal watcher shutdown request could leave an open file and trigger a Python resource warning](https://github.com/Xpra-org/xpra/commit/8df0bac994cfbffe287197f585dae220d0976709)
* Major:
  * [lost server termination signals during a log write](https://github.com/Xpra-org/xpra/commit/e1279b7ee68a0c701b13746fe1f2ce812fcedc0a)
  * [NumLock for unshifted keypad navigation](https://github.com/Xpra-org/xpra/commit/f8eb8be6aaca37481a9060a333e774761f97a9f8)
  * [do clamp OpenGL window size](https://github.com/Xpra-org/xpra/commit/8dd8a73c3e8c31170eedf4a20b275c8b4b346c90)
* 🖧 Network:
  * [cap the per-client send backlog to prevent a memory DoS](https://github.com/Xpra-org/xpra/commit/ba0745bff850172746e79dc60c09777cd356fac4)
  * [QUIC connections were incompatible with aioquic 1.9 and could fail to fall back when datagrams were unavailable](https://github.com/Xpra-org/xpra/commit/408481eab12e236759d685a2c6a666389ddf1d7f), [with required dependencies missing from some packaged builds](https://github.com/Xpra-org/xpra/commit/2b72e164d5f770ac81601083101e67828d134fc7)
  * [clients could reconnect after an intentional detach or shutdown because the disconnect reason never arrived](https://github.com/Xpra-org/xpra/commit/190f09edd995aa94f8886930f6b3512bdb7713e0)
  * [malformed packets could consume excessive memory or raise unhandled errors](https://github.com/Xpra-org/xpra/commit/aad356486b8f6d60f4043c0ab1d800b459396f8f)
  * [packets with missing fields could raise unhandled errors](https://github.com/Xpra-org/xpra/commit/b7fae3f044c7a42751229ec8f3e244e5becc7bb4)
  * [peers could send protocol-internal packet types over the network](https://github.com/Xpra-org/xpra/commit/2bf17ec76dad9103bb84dc14ae730b78289337f6)
  * [clients could send microphone audio using codecs the server had not advertised](https://github.com/Xpra-org/xpra/commit/e7d625df93abcf5f99703d1828f9f8ea695211a8)
* Proxy Server:
  * [connections to older clients, including HTML5, could time out despite receiving ping replies](https://github.com/Xpra-org/xpra/commit/fcef78ca3e3fd39c58d466c9a8fda238a85e15a0) [+ fixup](https://github.com/Xpra-org/xpra/commit/2ab4d62c59269c9849b9d2b9a061fc9e03e4437d)
  * [expose platform info](https://github.com/Xpra-org/xpra/commit/0e478f86f4c2657ff78c7242a22dcff1a706c81a)
  * [could stop detecting late or missing ping replies after receiving its first reply](https://github.com/Xpra-org/xpra/commit/84fef36b705c1f43329f29b9eff816d23d355545)
  * [only use the legacy display attribute if it is valid](https://github.com/Xpra-org/xpra/commit/1d9aa5f95a5711216b2fd746f2d9874c69b1860c)
  * [only select an unambiguous proxy display automatically](https://github.com/Xpra-org/xpra/commit/3e835dc0856c8896953db21ffa0e5fa17ea7fdf9)
* 🌈 Encodings:
  * [vp8 and vp9 encoding could read past the end of scaled video buffers with odd dimensions](https://github.com/Xpra-org/xpra/commit/db840722f61adf0090ad88f12dc3b56a7cfbc9d1) [+ test fixup](https://github.com/Xpra-org/xpra/commit/f4bca807cbf35792e3514e485ced9c6f46ee6ba1)
  * [vp8 and vp9 streams kept using the old bandwidth limit until encoding quality changed](https://github.com/Xpra-org/xpra/commit/5132a5eaab538c2227616029eeabf1bc6c0acb97)
  * [vp9 crash with older libvpx versions](https://github.com/Xpra-org/xpra/commit/4ea5643e8fc11fbf708a36c04ca6bab9002bf5b8)
  * [accept YUV444P input in the jpeg encoder](https://github.com/Xpra-org/xpra/commit/b5be17d8091e00914ec07905e8b741f5c7b408be)
  * [fix nvjpeg encoder specs](https://github.com/Xpra-org/xpra/commit/7590e4ffb5f1e73beab0f1e82c382446e433fe5c)
  * [drop the nvfbc YUV capture modes](https://github.com/Xpra-org/xpra/commit/dd42d84165f388eb2448f92b740b3e2a5670bb53)
  * [build the nvdec decoder again](https://github.com/Xpra-org/xpra/commit/399cb2ed10253ed40889c71d60a90fdd5c0764bd)
  * [don't enable pixel compression attributes from network capabilities](https://github.com/Xpra-org/xpra/commit/240f42993c2bdb50fbcb2a9037d970313fe2cd78)
* Color Range synchronization:
  * [honour full range in libyuv NV12 to RGB](https://github.com/Xpra-org/xpra/commit/5f92a22bb00fb6159f9526ec9962d9ad4e59614e), [YUYV to BGRX](https://github.com/Xpra-org/xpra/commit/e3a4e7674f875f2381a0d02b72ebfed753c7ca0f), [YUV420P to XBGR](https://github.com/Xpra-org/xpra/commit/befce198924bffb4ba538a5bd173fdc1ae90e16b), [BGRX and RGBX to NV12](https://github.com/Xpra-org/xpra/commit/b66da7411501ba08f369cd5d5cad6e8eee67a862)
  * [honour studio range in jpeg YUV decoding](https://github.com/Xpra-org/xpra/commit/269b22bfaa4a1702fb9ef78c0406d2269d9aa814)
  * [paint studio range jpeg via a range aware csc](https://github.com/Xpra-org/xpra/commit/cd07844cff8a0ac6da758a24b7b63a3a7b6c5152)
  * [unused libyuv RGB24 mode is actually BGR](https://github.com/Xpra-org/xpra/commit/d1d06cf7fad91ac8d2d2e9208dc83091b4272a02)
  * [tag the colour range of webcam YUV frames](https://github.com/Xpra-org/xpra/commit/a300e3724eb6204e539b61fa282f66fe842cc974)
  * [request studio range YUV for the virtual webcam](https://github.com/Xpra-org/xpra/commit/23b143e4e0ee14fcea840689450836f8c637d806)
  * [signal the colour range in vpl encoded streams](https://github.com/Xpra-org/xpra/commit/a299599619f2b1203970249097cc4b57b050fb83)
  * [always signal the colour range for libva vp8 and vp9](https://github.com/Xpra-org/xpra/commit/437a7ff84ac841009b2db87cdacd8784ebf6d3b1)
  * [only convert studio range jpeg via csc when a csc module can handle it](https://github.com/Xpra-org/xpra/commit/a2e3c92bf3fd16d58674d3603d4d67f4bc108e5d)
* Testing:
  * [client display tests could segfault on OpenBSD](https://github.com/Xpra-org/xpra/commit/4135d32e20532fd9ac52a2fef5cc5102623cd8bc)
  * [modal popup tests failed after the window positioning changes](https://github.com/Xpra-org/xpra/commit/bddb8bb80bc74022d7a4b95ba41f04443053a037)
  * [dump the python stack of tests that crash in native code](https://github.com/Xpra-org/xpra/commit/7d2dfbe9f6c00b11d75776116157e50680d7ee1e)
  * [find the GdkPixbuf and GLib libraries on OpenBSD](https://github.com/Xpra-org/xpra/commit/30ac50262cea89619d4effbb2b785e9d1816810b)
* Cosmetic:
  * [outdated comment](https://github.com/Xpra-org/xpra/commit/c5bc2e61cca39fcb7bdba675545422d7a37ad08a)

## [7.0] 2026-11-16
* 🔧 Platforms, build and packaging:
  * [new macOS event API](https://github.com/Xpra-org/xpra/issues/2955)
  * [new macOS screen capture backend](https://github.com/Xpra-org/xpra/issues/1872)
  * [setup scripts for pycuda](https://github.com/Xpra-org/xpra/issues/2400)
  * [automatic RPM package scripts](https://github.com/Xpra-org/xpra/issues/4920)
  * [MS Windows session lock prevented OpenGL acceleration](https://github.com/Xpra-org/xpra/issues/1138)
  * [MS Windows OpenGL module](https://github.com/Xpra-org/xpra/issues/4954)
  * [MSYS2 switch to UCRT64](https://github.com/Xpra-org/xpra/issues/5095)
  * [stable, native MS Windows client backend](https://github.com/Xpra-org/xpra/issues/921)
  * [new kitty terminal rendering backend](https://github.com/Xpra-org/xpra/pull/5012)
  * [macOS notarization](https://github.com/Xpra-org/xpra/issues/2441)
  * [podman pods: `xpra-apps`](https://github.com/Xpra-org/xpra/commit/2aeb864c2e1acbbe4296c7782308556190ac9790), [AlmaLinux and RockyLinux](https://github.com/Xpra-org/xpra/commit/f28a411956b91f73788064f783765e4a1a508b65)
  * [podman 'secure' pod](https://github.com/Xpra-org/xpra/commit/87ca4280d67a4b53f39331cac66f7daa015a37a7), [seccomp and landlock in containers](https://github.com/Xpra-org/xpra/commit/e312555101e68385a768f2fd4d04a08e9421e100)
  * [openh264 as a private library](https://github.com/Xpra-org/xpra/issues/4626)
* 🖧 Network:
  * [WSL transport](https://github.com/Xpra-org/xpra/issues/5101)
  * [zero copy network reception](https://github.com/Xpra-org/xpra/issues/4873)
  * [optional AsyncSSH client backend](https://github.com/Xpra-org/xpra/commit/fd89a3dc5589ede85884d747b878a52bd41780f1)
  * [proxy registration](https://github.com/Xpra-org/xpra/issues/2125)
  * [automatic session proxying](https://github.com/Xpra-org/xpra/issues/4902)
  * [simplified mDNS for multiple addresses](https://github.com/Xpra-org/xpra/issues/3045)
  * [use `TCP_INFO` to drive batch delay](https://github.com/Xpra-org/xpra/issues/2421)
  * [`asyncio` loop exit fix](https://github.com/Xpra-org/xpra/pull/4891)
  * [longer session connection timeout for ssh sessions](https://github.com/Xpra-org/xpra/issues/4904)
  * [serialized SSL socket access](https://github.com/Xpra-org/xpra/issues/4919)
  * [`ProxyJump` support with paramiko ssh backend](https://github.com/Xpra-org/xpra/commit/2167c90e98555d4d62d62924fdb868eba5f96888)
  * [support remote UNC named-pipe URLs](https://github.com/Xpra-org/xpra/issues/1454)
  * [much improved RFB support](https://github.com/Xpra-org/xpra/issues/4933)
  * [prefixed packets](https://github.com/Xpra-org/xpra/issues/4972)
  * [document current protocol](https://github.com/Xpra-org/xpra/issues/4999)
  * [protocol versioning](https://github.com/Xpra-org/xpra/issues/5015)
  * [easier `vsock` connections, endpoints exposed via mDNS](https://github.com/Xpra-org/xpra/issues/4924)
  * [attach to sessions by name](https://github.com/Xpra-org/xpra/issues/4922)
  * [`attach-urls` option](https://github.com/Xpra-org/xpra/issues/4951)
  * [start sessions via ssh to ssh](https://github.com/Xpra-org/xpra/issues/3638)
  * [paramiko ssh agent forwarding handler](https://github.com/Xpra-org/xpra/issues/4353)
  * [basic RDP handling](https://github.com/Xpra-org/xpra/issues/4476)
* 🛡️ Security:
  * [unexpected image formats could reach Pillow through window, icon, webcam and MS Windows clipboard data](https://github.com/Xpra-org/xpra/commit/01b3a5bfa4eb32fc30b498ad47b0831d1eba589d)
  * [unnecessary GdkPixbuf image decoders exposed to untrusted image data](https://github.com/Xpra-org/xpra/commit/d1cdcdc656c01bc4dcd811dcd299c0f9999862b8)
  * [stricter peer data validation](https://github.com/Xpra-org/xpra/issues/5084)
  * [validate notifications](https://github.com/Xpra-org/xpra/issues/5085)
  * [SMS 2FA](https://github.com/Xpra-org/xpra/issues/5078), [email 2FA](https://github.com/Xpra-org/xpra/issues/5076)
  * [`seccomp` hardening](https://github.com/Xpra-org/xpra/issues/622)
  * [`landlock` support](https://github.com/Xpra-org/xpra/issues/4960)
  * [process level protections: prevent ptrace / core dumps](https://github.com/Xpra-org/xpra/issues/4958)
  * [honour encodings restrictions in all subsystems](https://github.com/Xpra-org/xpra/issues/4943)
  * [restrict Gdk Pixbuf loaders](https://github.com/Xpra-org/xpra/issues/5092)
  * [codec hardening](https://github.com/Xpra-org/xpra/issues/4967)
  * [http digest authentication](https://github.com/Xpra-org/xpra/issues/4914)
  * [`scram` authentication](https://github.com/Xpra-org/xpra/issues/1771)
  * [http origin validation](https://github.com/Xpra-org/xpra/issues/4957)
  * [rate-limit authentication requests](https://github.com/Xpra-org/xpra/issues/4959)
  * [mmap tightening](https://github.com/Xpra-org/xpra/issues/4987)
  * [`OAuth` authentication](https://github.com/Xpra-org/xpra/issues/4915)
  * [`notify` authentication](https://github.com/Xpra-org/xpra/issues/1799)
  * [macOS and MS Windows process hardening](https://github.com/Xpra-org/xpra/issues/4962)
  * [file transfer hardening](https://github.com/Xpra-org/xpra/issues/2990)
* 🌈 Encodings:
  * [explicit image wrapper locking](https://github.com/Xpra-org/xpra/issues/5024)
  * [`zstd` stream compression](https://github.com/Xpra-org/xpra/issues/4946)
  * [`oneVPL` codecs](https://github.com/Xpra-org/xpra/pull/4886)
  * [`libde265` encoder](https://github.com/Xpra-org/xpra/issues/4464)
  * [`libva` encoder](https://github.com/Xpra-org/xpra/issues/4628) [and decoder](https://github.com/Xpra-org/xpra/issues/4907)
  * [`openjph` codecs](https://github.com/Xpra-org/xpra/issues/4929)
  * [macOS `VideoToolbox` encoder](https://github.com/Xpra-org/xpra/issues/4908) [and decoder](https://github.com/Xpra-org/xpra/issues/4930)
  * [MSWindows `MediaFoundation` encoder](https://github.com/Xpra-org/xpra/issues/4916)
  * [MS Windows `DXGI` screen capture](https://github.com/Xpra-org/xpra/issues/4910)
  * [`AMF` encoder tuning](https://github.com/Xpra-org/xpra/issues/4520)
  * [native MS Windows DirectShow webcam backend](https://github.com/Xpra-org/xpra/issues/3336)
  * [native macOS CoreMedia webcam backend](https://github.com/Xpra-org/xpra/issues/1231)
  * [`YUV422` support with `vp9`](https://github.com/Xpra-org/xpra/issues/4928)
  * [tune encoders using window content-type](https://github.com/Xpra-org/xpra/issues/4998)
  * [colorspace synchronization in video bitstream](https://github.com/Xpra-org/xpra/issues/4926)
  * [paint YUV420P10](https://github.com/Xpra-org/xpra/issues/4993)
  * [convert SVG icons to PNG](https://github.com/Xpra-org/xpra/issues/3199)
  * [remove GStreamer video codecs](https://github.com/Xpra-org/xpra/issues/4936)
  * [`dav1d` AV1 decoder, including 10-bit](https://github.com/Xpra-org/xpra/issues/4465)
  * [10-bit support for `aom` and `vp9`](https://github.com/Xpra-org/xpra/issues/909)
  * [`openh264` threading and quality / speed tuning](https://github.com/Xpra-org/xpra/issues/3734)
  * [re-enable `scroll` encoding](https://github.com/Xpra-org/xpra/issues/4596)
  * [match more x264 tunes to content-types](https://github.com/Xpra-org/xpra/issues/2838)
  * [lossless grayscale `avif`](https://github.com/Xpra-org/xpra/commit/101fe6225985e369b4a139c58b62c1822b4293c9)
  * [remove opencv webcam backend](https://github.com/Xpra-org/xpra/commit/9d6112fb2e7a436de60cbd53564bec1aa13843d7)
* NVENC / CUDA:
  * [arm64 support on MSWindows](https://github.com/Xpra-org/xpra/issues/5040)
  * [`nvdec` `h264` video decoding](https://github.com/Xpra-org/xpra/issues/3703)
  * [split colorspace selection from encoder](https://github.com/Xpra-org/xpra/issues/2050)
  * [suspend + resume handling](https://github.com/Xpra-org/xpra/issues/538)
  * [remove deprecated presets](https://github.com/Xpra-org/xpra/issues/3873)
  * [NV12 box scaling filter](https://github.com/Xpra-org/xpra/commit/4d45b52b16d8016fb36119b30fc84967ff929c2f)
* 📋 Clipboard:
  * [rate limiting](https://github.com/Xpra-org/xpra/issues/2404)
  * [send multiple formats per message](https://github.com/Xpra-org/xpra/issues/4228)
  * [loop detection](https://github.com/Xpra-org/xpra/issues/5014)
  * [macOS and MS Windows clients `PRIMARY` synchronization](https://github.com/Xpra-org/xpra/issues/2985)
  * [avoid unnecessary macOS JPEG targets and safely convert transparent clipboard images](https://github.com/snyh/xpra/commit/f03b19c9b745)
  * [support for URIs on MS Windows](https://github.com/Xpra-org/xpra/issues/4917)
  * [macOS support for more images, PDF, etc](https://github.com/Xpra-org/xpra/issues/2807)
  * [WebP, BMP, RTF and structured UTF-8 formats](https://github.com/Xpra-org/xpra/issues/2944)
  * [`CF_HTML` support on MS Windows](https://github.com/Xpra-org/xpra/issues/4925)
* 🔊 Audio:
  * [available signal](https://github.com/Xpra-org/xpra/issues/2325)
  * [keepalive](https://github.com/Xpra-org/xpra/issues/4913)
  * [`audio-sink=pipewire`](https://github.com/Xpra-org/xpra/issues/4545)
  * [sink and device options in system tray, saved](https://github.com/Xpra-org/xpra/issues/2003)
  * [follow changes to the system audio device on macOS](https://github.com/Xpra-org/xpra/issues/5049)
  * [use loopback for MS Windows shadow server audio capture](https://github.com/Xpra-org/xpra/issues/1205)
* *️⃣ Keyboard:
  * [dismiss stuck popup windows with `Control+Escape`](https://github.com/Xpra-org/xpra/commit/09b2c437be04c1822a7f80463274e7c9ac6f77cf)
  * [untranslated keyboard](https://github.com/Xpra-org/xpra/issues/1172)
  * [keymap handling improvements](https://github.com/Xpra-org/xpra/issues/4963) [and on-demand keysym mapping](https://github.com/Xpra-org/xpra/issues/5057)
  * [correct MS Windows keyboard layout mapping](https://github.com/Xpra-org/xpra/issues/2561)
  * [MS Windows native client: keyboard shortcuts](https://github.com/Xpra-org/xpra/commit/74f8442fd422cfc864acec6cdf835089a36b151b), [system menu](https://github.com/Xpra-org/xpra/commit/c5095ec897b7d2e85273e8eb49fc94ef401ae74d), [grabs](https://github.com/Xpra-org/xpra/commit/7b75aec1933f5b0bd79fca748ff839aa265c751f), [dark title bar](https://github.com/Xpra-org/xpra/issues/5062)
  * [tray menu entries for key combinations intercepted locally](https://github.com/Xpra-org/xpra/issues/4994)
* Wayland:
  * [Wayland sessions could be misdetected after startup environment changes](https://github.com/Xpra-org/xpra/commit/a109b77cac3b7b93b13deb12ee367affee106b56)
  * [client keyboard layout and variant lists accepted invalid or excessive entries](https://github.com/Xpra-org/xpra/commit/830feefe13bf1123e217098b24d3f362c040474b)
  * [`dmabuf` image wrapper and GPU support for applications](https://github.com/Xpra-org/xpra/issues/4877)
  * [scaled subsurfaces](https://github.com/Xpra-org/xpra/issues/4878)
  * [per-window and per-monitor colourspace metadata](https://github.com/Xpra-org/xpra/issues/1155)
  * [Wayland clients can capture the outputs](https://github.com/Xpra-org/xpra/issues/5066)
  * [`wlroots` 0.20 support](https://github.com/Xpra-org/xpra/issues/5065)
  * [proper cursor support](https://github.com/Xpra-org/xpra/commit/b8cb24ddccb272f2b90cb33b4ec8198bb57aa872)
  * [install the client's keymap](https://github.com/Xpra-org/xpra/commit/ac732233d6867a7cf62217b186e756d6fc92bbf0), [including every client's layout](https://github.com/Xpra-org/xpra/commit/6b79cb2db5a7e89200249c189c20df4360e84cdb)
  * [expose content types, opaque regions and client PIDs](https://github.com/Xpra-org/xpra/commit/8a3a5f79a3eca5a9f638303ae16466924e1881ae)
  * [normalized scroll events](https://github.com/Xpra-org/xpra/commit/9d0ec89ab8b53477f29c2dcbed38dcbb95dfc45e)
  * [popups follow their parent when it is repositioned](https://github.com/Xpra-org/xpra/commit/3522a623f85433d53322ea9af934d43cc7220a66)
  * [bell forwarding via `xdg-system-bell`](https://github.com/Xpra-org/xpra/commit/0f70919bf9687ffc2a0f19bf959a3d9c2ebb4a4d)
  * [window shapes](https://github.com/Xpra-org/xpra/commit/0d685538255e1c81699e43cde92a267f81fd124a)
  * [frame callback pacing](https://github.com/Xpra-org/xpra/commit/32f423fe6cceeaee1cb12e3f5c6361c5453dc9e1), [video encodings for opaque buffers](https://github.com/Xpra-org/xpra/commit/d95058b0916913fe6ae5296fb702f66d833898b0)
  * [native clipboard support](https://github.com/Xpra-org/xpra/commit/fe34cb1aa4c08d005da1b75cab7f3b11d4be0cb3)
  * [automatic display assignment](https://github.com/Xpra-org/xpra/commit/4171b93a163fc4256e79f10a78f0a520d2d1c914), [GTK-free Wayland servers](https://github.com/Xpra-org/xpra/commit/9f299e877b476318576aad093cfdb73becd3d3b9)
  * [`xpra-server-wayland` packages for Ubuntu Resolute and Debian Sid](https://github.com/Xpra-org/xpra/commit/cf7bf967864758ffd6a5a0cb6ba07614a52f326b), [package split](https://github.com/Xpra-org/xpra/pull/5013)
* ✨ Features:
  * [`sharing=combine`: give each client its own area of the virtual display](https://github.com/Xpra-org/xpra/issues/1369)
  * [`sharing=sync`](https://github.com/Xpra-org/xpra/issues/4990) [and focus synchronization](https://github.com/Xpra-org/xpra/issues/4991)
  * [`expand` server for MS Windows](https://github.com/Xpra-org/xpra/issues/4911)
  * [virtual monitors for MS Windows shadow servers](https://github.com/Xpra-org/xpra/issues/4909)
  * [`shadow-device` using parsec virtual displays](https://github.com/Xpra-org/xpra/issues/2756)
  * [attention request forwarding](https://github.com/Xpra-org/xpra/issues/5041)
  * [`gsettings` synchronization](https://github.com/Xpra-org/xpra/issues/3683)
  * [native `pipewire` frame capture](https://github.com/Xpra-org/xpra/issues/4937)
  * [synchronize window stacking order](https://github.com/Xpra-org/xpra/issues/4992)
  * [better VNC client support](https://github.com/Xpra-org/xpra/issues/3256) [including rate control](https://github.com/Xpra-org/xpra/issues/1949)
  * [basic bash shell completion](https://github.com/Xpra-org/xpra/issues/2375)
  * [localized menus and dialogs](https://github.com/Xpra-org/xpra/issues/4934)
  * [fully modular subsystems](https://github.com/Xpra-org/xpra/issues/4885), [also for client](https://github.com/Xpra-org/xpra/issues/4948)
  * [GTK-free shadow servers](https://github.com/Xpra-org/xpra/issues/4654)
  * [monitor relative coordinates](https://github.com/Xpra-org/xpra/issues/4971)
  * [per-client readonly sessions](https://github.com/Xpra-org/xpra/issues/3468)
  * [`dbus=wait`](https://github.com/Xpra-org/xpra/commit/e6966f68f77f4fdc9aad17e6caec4ce9f28c065b) [and `dbus=keep` options](https://github.com/Xpra-org/xpra/commit/e4a13430bc991160b025a5b1bab3cfe590ec3508)
  * [replace dbus notifications](https://github.com/Xpra-org/xpra/commit/c19c1b0adb58602144a73a8c33f7b11aa3126a17)
  * [`mmap` option accepts a list of paths](https://github.com/Xpra-org/xpra/commit/7d20d91d6aa0cce7dbaf3bef4d2b6793c18736c5)
  * [`_GTK_WORKAREAS`](https://github.com/Xpra-org/xpra/issues/2957)
  * [full size cursors on MS Windows](https://github.com/Xpra-org/xpra/issues/3104)
  * [macOS shadow cursor](https://github.com/Xpra-org/xpra/commit/7555b606bd701a451932a6fe617959cbb67f76f7), [RFB cursor](https://github.com/Xpra-org/xpra/commit/c289c7d0c62d6afd5471c3b6b6ce53c84df7136b)
* Fixes:
  * [avoid repeated pointer position updates when the pointer is unchanged](https://github.com/snyh/xpra/commit/9796f5f672c7)
  * [prevent stale focus and mapped state after server-requested minimization](https://github.com/snyh/xpra/commit/c70414f3fbc9)
  * [ordered `conf.d` files](https://github.com/Xpra-org/xpra/issues/5032)
  * [do not map new windows whilst the MS Windows client session is locked](https://github.com/Xpra-org/xpra/issues/1138)
  * [macOS global menu no longer causes sticky refresh issues](https://github.com/Xpra-org/xpra/issues/4978)
* Testing:
  * [client-server "loopback" tests](https://github.com/Xpra-org/xpra/issues/2357)
  * [improved test coverage](https://github.com/Xpra-org/xpra/issues/2873)
  * [codec benchmarks](https://github.com/Xpra-org/xpra/issues/2046) [and signal-to-noise tests](https://github.com/Xpra-org/xpra/issues/3818)
  * [container smoke tests](https://github.com/Xpra-org/xpra/issues/4383)
  * [client pixel and window integration tests](https://github.com/Xpra-org/xpra/issues/5016)
  * [Wayland client integration tests](https://github.com/Xpra-org/xpra/commit/a81ee40f90702986efe9ea78433def097e78f1e0)
  * [stricter type annotations](https://github.com/Xpra-org/xpra/issues/4977)

## [6.5] 2026-05-06
* 🔧 Platforms, build and packaging:
  * [use `wasapi2` on MS Windows](https://github.com/Xpra-org/xpra/issues/4735)
  * [support for Linux Mint in install scripts](https://github.com/Xpra-org/xpra/issues/4727)
  * [fix cursor scaling on MS Windows](https://github.com/Xpra-org/xpra/pull/4857)
  * [macOS notarization preparation](https://github.com/Xpra-org/xpra/issues/2441)
  * [PoC native MS Windows client backend](https://github.com/Xpra-org/xpra/issues/921)
  * [add `printing` build option on MS Windows](https://github.com/Xpra-org/xpra/pull/4809)
  * [`ArchLinux` setup support](https://github.com/Xpra-org/xpra/pull/4737/)
  * [remove `libspng` codecs](https://github.com/Xpra-org/xpra/issues/4791)
* 🖧 Network:
  * [re-enable `ssl-protocol=TLS_CLIENT` by default](https://github.com/Xpra-org/xpra/issues/4660)
  * [per authentication module options](https://github.com/Xpra-org/xpra/issues/3791)
  * [re-connect fails for seamless remote ssh start](https://github.com/Xpra-org/xpra/pull/4738)
  * [http error pages overrides](https://github.com/Xpra-org/xpra/issues/4732)
  * [expose http headers to authentication modules](https://github.com/Xpra-org/xpra/issues/4755)
  * [client support for WebTransport connections](https://github.com/Xpra-org/xpra/issues/4306)
  * [handle X11 buffered reads without timers](https://github.com/Xpra-org/xpra/issues/4655)
* ⚡ OpenGL:
  * [Catmull-Rom bicubic scaling shader](https://github.com/Xpra-org/xpra/pull/4819)
  * [sigmoid upscaling and anti-ringing upscale shader](https://github.com/Xpra-org/xpra/pull/4826)
  * [MS Windows can use OpenGL for opaque-region-covered alpha windows](https://github.com/Xpra-org/xpra/pull/4821)
  * [fix `NV12` shader](https://github.com/Xpra-org/xpra/pull/4835)
  * [support `YUV420P16` natively](https://github.com/Xpra-org/xpra/issues/4621)
  * [faster client startup with `opengl=nocheck`](https://github.com/Xpra-org/xpra/issues/4768)
* 🌈 Encodings:
  * [`MediaFoundation` hardware video decoder for MS Windows](https://github.com/Xpra-org/xpra/pull/4860)
  * [pre-process screen updates with filters (ie: `pytorch`)](https://github.com/Xpra-org/xpra/issues/4776)
  * [prefer AV1](https://github.com/Xpra-org/xpra/pull/4854)
  * [NVENC supports lossless mode with `hevc`](https://github.com/Xpra-org/xpra/pull/4850)
* 🕮 Documentation:
  * [network diagnostics](https://github.com/Xpra-org/xpra/issues/4740)
  * [subsystems](https://github.com/Xpra-org/xpra/issues/3981)
* ✨ Features:
  * [wayland backend](https://github.com/Xpra-org/xpra/issues/387)
  * [memory savings and optimizations](https://github.com/Xpra-org/xpra/issues/4880)
  * [wireshark dissector](https://github.com/Xpra-org/xpra/issues/1188)
  * [multiple content-types per window](https://github.com/Xpra-org/xpra/issues/4765)
  * [faster content-type detection](https://github.com/Xpra-org/xpra/issues/4818)
  * [content aware cairo upscaling filter](https://github.com/Xpra-org/xpra/pull/4806)
  * [session recording client and replay tool](https://github.com/Xpra-org/xpra/issues/4812)
  * [asynchronous initialization](https://github.com/Xpra-org/xpra/issues/4557)
  * [more specific content types](https://github.com/Xpra-org/xpra/issues/4765)
  * [notification forwarding fixes and improvements](https://github.com/Xpra-org/xpra/issues/4817)
  * [fido2 authentication module](https://github.com/Xpra-org/xpra/issues/4516)
  * [support `image/png` with Gtk clipboard backend (Wayland)](https://github.com/Xpra-org/xpra/pull/4717)
  * [monitor geometry syncing tools](https://github.com/Xpra-org/xpra/issues/4723)
  * [snap window resize to increment grid](https://github.com/Xpra-org/xpra/pull/4831)
  * [support free-threaded builds](https://github.com/Xpra-org/xpra/issues/4782)
  * [better unit test coverage](https://github.com/Xpra-org/xpra/issues/2873)
  * [`xpra top` GUI](https://github.com/Xpra-org/xpra/issues/4874)
* 📷 Webcam:
  * [window mode](https://github.com/Xpra-org/xpra/issues/4867)
  * [libcamera backend](https://github.com/Xpra-org/xpra/issues/3657)
* 💄 Cosmetic:
  * [honour MS Windows dark / light theme](https://github.com/Xpra-org/xpra/pull/4792)
  * [session info graph labels for HiDPI displays](https://github.com/Xpra-org/xpra/pull/4856)
  * [window encoders details in session info](https://github.com/Xpra-org/xpra/pull/4797)

## [6.4] 2025-09-29
* Platforms, build and packaging:
  * [major modularization](https://github.com/Xpra-org/xpra/issues/4523)
  * [Gtk-free server](https://github.com/Xpra-org/xpra/issues/3871)
  * [MacOS seamless X11 server](https://github.com/Xpra-org/xpra/issues/4659)
  * [faster unit tests](https://github.com/Xpra-org/xpra/issues/3680#issuecomment-3097000167)
  * [memory aligned allocations on MS Windows](https://github.com/Xpra-org/xpra/issues/4620)
  * [faster cython bindings](https://github.com/Xpra-org/xpra/issues/4617), [common utility module](https://github.com/Xpra-org/xpra/issues/4592)
  * [pulseaudio for containers](https://github.com/Xpra-org/xpra/issues/4615)
  * [remove `python-avahi` mDNS backend](https://github.com/Xpra-org/xpra/issues/4614)
  * [deprecate legacy features](https://github.com/Xpra-org/xpra/issues/4496)
* Encodings:
  * [nvenc AV1 encoder](https://github.com/Xpra-org/xpra/issues/4612)
  * [aom AV1 decoder](https://github.com/Xpra-org/xpra/issues/4618)
  * [handle 8-bit pixel depth with mmap transfers](https://github.com/Xpra-org/xpra/issues/4579)
  * [convert JpegXL background images for the html5 client](https://github.com/Xpra-org/xpra/issues/4590)
  * [encoder server redundancy](https://github.com/Xpra-org/xpra/issues/4577)
* Features:
  * [emulate middle click button](https://github.com/Xpra-org/xpra/issues/4608)
  * [make per-window menu more easily accessible](https://github.com/Xpra-org/xpra/issues/4542)
  * [record correct pid for daemonized processes](https://github.com/Xpra-org/xpra/issues/4499)
  * [configurable window grouping](https://github.com/Xpra-org/xpra/issues/4208)
  * [blend window border with OpenGL backend](https://github.com/Xpra-org/xpra/issues/4540)
  * [easier debug logging](https://github.com/Xpra-org/xpra/issues/4662) [and toggle](https://github.com/Xpra-org/xpra/issues/4666)
  * [`start-[child-]on-disconnect`](https://github.com/Xpra-org/xpra/issues/4671)
  * [dynamic child command substitutions](https://github.com/Xpra-org/xpra/issues/4672)
  * [prettier splash screen](https://github.com/Xpra-org/xpra/issues/4675)
  * [simple OTP screen authentication](https://github.com/Xpra-org/xpra/issues/4674)
  * [smarter `info` requests](https://github.com/Xpra-org/xpra/issues/4677)
  * [expose environment for launching client applications](https://github.com/Xpra-org/xpra/issues/4676)
* Network:
  * [stronger packet data types](https://github.com/Xpra-org/xpra/issues/4566)
  * [honour `IdentityFile` and `IdentitiesOnly` in ssh configs](https://github.com/Xpra-org/xpra/issues/4598)
  * [ssh host key verification for non-standard ports](https://github.com/Xpra-org/xpra/pull/4600)
* Configuration:
  * [configure refresh rate](https://github.com/Xpra-org/xpra/issues/3735#issuecomment-3209051804)
  * [`fakescreenfps` when supported](https://github.com/Xpra-org/xpra/commit/06b07ab582ae1f4066b3678ef2a165604d2c62e3)

## [6.3] 2025-03-23
* Platforms, build and packaging:
    * [rewritten MS Windows build script](https://github.com/Xpra-org/xpra/issues/4394)
    * [`RHEL` 10 and clones](https://github.com/Xpra-org/xpra/issues/4282)
    * [`weston` + `Xwayland` option for `xvfb`](https://github.com/Xpra-org/xpra/issues/4450)
    * [per-branch version check](https://github.com/Xpra-org/xpra/issues/4386)
    * [test tk client](https://github.com/Xpra-org/xpra/issues/4469)
    * [test pyglet client](https://github.com/Xpra-org/xpra/issues/4467)
    * [remove copyright end years](https://github.com/Xpra-org/xpra/issues/4455)
* Configuration:
    * [`xvfb` aliases](https://github.com/Xpra-org/xpra/issues/4456)
    * [configure `xvfb` dialog](https://github.com/Xpra-org/xpra/issues/4456)
    * [easily modify settings](https://github.com/Xpra-org/xpra/issues/4461)
* Encodings:
    * [AMD AMF encoder](https://github.com/Xpra-org/xpra/issues/511)
    * [encoder server](https://github.com/Xpra-org/xpra/issues/4483)
    * [avoid subsampling in lossless mode](https://github.com/Xpra-org/xpra/issues/4397)
* Features:
    * [server power events](https://github.com/Xpra-org/xpra/issues/4382)
    * [ibus keyboard layouts](https://github.com/Xpra-org/xpra/issues/4449)
    * [specify refresh rate range](https://github.com/Xpra-org/xpra/issues/3735)
    * [save selection in run dialog](https://github.com/Xpra-org/xpra/issues/4432)
    * [`OpenGL` `YUVA` support for `jpeg` with alpha](https://github.com/Xpra-org/xpra/issues/1765)
    * [correctly blend border with `OpenGL` renderer](https://github.com/Xpra-org/xpra/issues/4540)
* Network:
    * [bi-directional `mmap`](https://github.com/Xpra-org/xpra/issues/4491)
    * [`hyperv` connections](https://github.com/Xpra-org/xpra/issues/3666)
    * [`nginx` proxy documentation](https://github.com/Xpra-org/xpra/issues/4435)
    * [`http-header` authentication module](https://github.com/Xpra-org/xpra/issues/4438)
    * [option for trusting connections](https://github.com/Xpra-org/xpra/issues/4436)
    * [reusable authentication modules](https://github.com/Xpra-org/xpra/issues/4434)
    * [reusable control commands](https://github.com/Xpra-org/xpra/issues/4363)
    * [validate quic headers](https://github.com/Xpra-org/xpra/issues/3618)
    * [`AES` fixes](https://github.com/Xpra-org/xpra/issues/4375)
* Improvements:
    * [skip unused slow imports](https://github.com/Xpra-org/xpra/issues/4454)
    * [avoid loading `numpy` unnecessarily](https://github.com/Xpra-org/xpra/issues/4457)
    * [generic modules](https://github.com/Xpra-org/xpra/issues/4523)

## [6.2.0] 2024-10-09
* Platforms, build and packaging:
    * [pycuda for Fedora 41](https://github.com/Xpra-org/xpra/issues/4332)
    * [move `opengl` module to top level](https://github.com/Xpra-org/xpra/commit/111afa5e028bea7b006bb6cb820e4104af8ba4e9)
    * [re-enable cython csc module](https://github.com/Xpra-org/xpra/commit/b89ed18a344a30780b69a3288f8e741287e81e0e)
* Fixes:
    * [AES padding](https://github.com/Xpra-org/xpra/issues/4372)
* Features:
    * [PoC PyQt6 client](https://github.com/Xpra-org/xpra/issues/4314)
    * [`minimal` command line switch](https://github.com/Xpra-org/xpra/issues/3953)
    * [option to completely disable all of GStreamer](https://github.com/Xpra-org/xpra/issues/4330)
    * [strongly enforce disabled subsystems](https://github.com/Xpra-org/xpra/issues/4307)
    * [watch for start menu file changes reliably, on all platforms](https://github.com/Xpra-org/xpra/issues/3335)
    * [improve transient and permanent hardware codec failures differently](https://github.com/Xpra-org/xpra/issues/4348)
    * [continue to remove GTK](https://github.com/Xpra-org/xpra/issues/3871)
    * [guess initial server display resolution](https://github.com/Xpra-org/xpra/issues/4302)
* Network:
    * [multi-processing proxy server with SSL](https://github.com/Xpra-org/xpra/issues/4362)
    * [more control commands for proxy instances](https://github.com/Xpra-org/xpra/issues/4363)
    * [inline more data in network packets](https://github.com/Xpra-org/xpra/issues/4366)
    * [SSL setup made easy](https://github.com/Xpra-org/xpra/issues/4288)

## [6.1] 2024-07-18
* Platforms, build and packaging:
    * [RHEL 10 builds](https://github.com/Xpra-org/xpra/issues/4282)
    * make it easier to [setup a development environment](https://github.com/Xpra-org/xpra/issues/4244) and [to install the repositories](https://github.com/Xpra-org/xpra/issues/4245)
* Encodings:
    * [faster scaling of subsampled images without OpenGL](https://github.com/Xpra-org/xpra/issues/4209)
    * [zero-copy drawing without OpenGL](https://github.com/Xpra-org/xpra/issues/4270)
    * [scale YUV before converting to RGB](https://github.com/Xpra-org/xpra/issues/4209)
    * [full range video compression](https://github.com/Xpra-org/xpra/issues/3837)
    * [GPU checks from a containerized environment](https://github.com/Xpra-org/xpra/pull/4257)
    * [colorspace fixes](https://github.com/Xpra-org/xpra/issues/3837)
* Network:
    * [WebTransport server](https://github.com/Xpra-org/xpra/issues/3376#issuecomment-2198059166)
    * [QUIC fast-open](https://github.com/Xpra-org/xpra/commit/475531d9d4433fa8ac89d5d0ce96744d8519e56d)
* Features:
    * [handle display scaling correctly on more platforms](https://github.com/Xpra-org/xpra/issues/4205)
    * [use native file chooser on some platforms](https://github.com/Xpra-org/xpra/issues/4222)
    * [support custom window grouping](https://github.com/Xpra-org/xpra/issues/4208)
    * [optional username verification for authentication modules](https://github.com/Xpra-org/xpra/issues/4294)
    * [resize virtual display to a specific resolution only](https://github.com/Xpra-org/xpra/issues/4279)
    * [filter environment exposed to xvfb subcommand](https://github.com/Xpra-org/xpra/issues/4252)
* Cosmetic:
    * many type hints added
    * linter warnings fixed

## [6.0] 2024-04-25
* Platforms, build and packaging:
    * [build packages for multiple python targets](https://github.com/Xpra-org/xpra/issues/3945)
    * [require and take advantage of Python 3.10+](https://github.com/Xpra-org/xpra/issues/3930)
    * [cythonize everything](https://github.com/Xpra-org/xpra/issues/3978) and [build test on git push](https://github.com/Xpra-org/xpra/commit/85bb9cf53d599f8133acc7efd63e052b4308e139)
    * [workaround for distributions incompatible with CUDA](https://github.com/Xpra-org/xpra/issues/3808)
    * [add `xpra-client-gnome` package](https://github.com/Xpra-org/xpra/commit/8a5c240e579da02db710c4cc17517aee570ed875)
    * [use the system provided xxHash library](https://github.com/Xpra-org/xpra/issues/3929)
    * [riscv64 builds](https://github.com/Xpra-org/xpra/issues/3936)
    * [PEP 517: pyproject.toml](https://github.com/Xpra-org/xpra/issues/4085)
* Features:
    * [OpenGL core profile](https://github.com/Xpra-org/xpra/issues/2467)
    * [`xpra configure` tool](https://github.com/Xpra-org/xpra/issues/3964)
    * [faster `mmap`](https://github.com/Xpra-org/xpra/issues/4013)
    * [make it easier to disable almost everything](https://github.com/Xpra-org/xpra/issues/3953), [audio](https://github.com/Xpra-org/xpra/issues/3835) or [video](https://github.com/Xpra-org/xpra/issues/3952)
    * [remove legacy compatibility](https://github.com/Xpra-org/xpra/issues/3592)
    * [try harder to locate the correct xauth file](https://github.com/Xpra-org/xpra/issues/3917)
    * [honour MacOS backing scale factor with OpenGL](https://github.com/Xpra-org/xpra/commit/efe31046f9dc25587e572975cbdc150c5be721f1)
    * [workspace support for MS Windows 10](https://github.com/Xpra-org/xpra/issues/1442)
    * [readonly memoryviews](https://github.com/Xpra-org/xpra/issues/4110)
* Network:
    * [abstract sockets](https://github.com/Xpra-org/xpra/issues/4098)
    * [wait for local server sockets to become available](https://github.com/Xpra-org/xpra/commit/53c5032ad7216770ee6198802d0fbbcf0799cdc1)
    * [enable websocket upgrades without the html5 client](https://github.com/Xpra-org/xpra/issues/3932)
    * [update ssh agent to active user](https://github.com/Xpra-org/xpra/issues/3593)
    * [use libnm to access network information](https://github.com/Xpra-org/xpra/issues/3623)
    * [ssl auto upgrade](https://github.com/Xpra-org/xpra/issues/3313)
    * [honour `/etc/ssh/ssh_config`](https://github.com/Xpra-org/xpra/issues/4083)
    * [`xpra list-clients`](https://github.com/Xpra-org/xpra/issues/4082)
* Cosmetic:
    * silence warnings: [#4023](https://github.com/Xpra-org/xpra/issues/4023), [#2177](https://github.com/Xpra-org/xpra/issues/2177), [#3988](https://github.com/Xpra-org/xpra/issues/3988), [#4028](https://github.com/Xpra-org/xpra/issues/4028)
    * [easier call tracing](https://github.com/Xpra-org/xpra/issues/4125)
    * [PEP 8: code style](https://github.com/Xpra-org/xpra/issues/4086)
* Documentation:
    * [ivshmem](https://github.com/Xpra-org/xpra/blob/master/docs/Subsystems/MMAP.md#virtio-shmem)
    * [subsystems](https://github.com/Xpra-org/xpra/issues/3981)
    * [authentication handlers](https://github.com/Xpra-org/xpra/blob/master/docs/Usage/Authentication.md#client-syntax)
    * [record some SBOM data](https://github.com/Xpra-org/xpra/issues/4050)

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
	* [`clean` subcommand](https://github.com/Xpra-org/xpra/issues/3099)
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
	* [move all sessions to a subdirectory](https://github.com/Xpra-org/xpra/issues/3217)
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
* locally authenticated users can shut down proxy servers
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
* client window positioning and multiscreen support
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
* uinput virtual pointer device for supporting fine-grained scrolling
* connection strings now support the standard URI format protocol://host:port/
* rencode is now used by default for the initial packet
* skip sending audio packets when inactive
* improved support for non-us keyboard layouts with non-X11 clients
* better modifier key support on Mac OS
* clipboard support with GTK3
* displayfd command line option
* cosmetic system tray menu layout changes
* dbus service for the system-wide proxy server (stub)
* move mmap file to $XDG_RUNTIME_DIR (where applicable)
* password prompt dialog in client
* fixed memory leaks


## [2.1] 2017-07-24
* improve system-wide proxy server, logind support on, socket activation
* new authentication modules:
    * new posix peercred authentication module (used by system-wide proxy)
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
* MS Windows MSYS2 based build system with fully up-to-date libraries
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
* fix bug report tool window, so it can be used more than once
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
* fix some missing keys with `fr` keyboard layout (win32)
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
* OSX client two-way clipboard support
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
* performance: multithreaded x264 encoding and decoding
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
* refactoring: move features and components to submodules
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
* fix short-lived windows: avoid doing unnecessary work, avoid re-registering handlers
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
* `py2exe`, `ebuild` and `distutils` improvements: faster and cleaner builds, discarding unwanted modules
* OSX and MS Windows build updates: newer `py2app`, `gtk-mac-bundler`, `pywin32` and support libraries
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
* fix focus handling for applications setting `XWMHints.input` to False (ie: Java)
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
* remove incorrect and unnecessary callback to `setup_xprops` which may have caused the pulseaudio flag to use the wrong value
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
* fix race in network code and metadata packets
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
logging framework instead of using raw 'prints'.  By default,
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
