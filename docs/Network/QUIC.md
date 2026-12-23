# QUIC Transport

See also [network](README.md)

***

<div class="docs-section-heading" markdown="1">

## Overview

</div>

QUIC is a new low-latency encrypted transport protocol, built on top of UDP.

<div class="docs-section-heading" markdown="1">

## Packaging

</div>
The [xpra.org RPM repositories](https://github.com/Xpra-org/xpra/wiki/Download) include the dependencies required
for running QUIC servers and clients for most distributions, namely `aioquic` and its dependencies.

QUIC requires `aioquic` 1.x, version 1.9.0 or later, which itself requires `cryptography` version 48 or later.
With older versions, xpra refuses to create QUIC sockets.

---

Some distributions (ie: [RHEL 8 / 9](https://github.com/Xpra-org/xpra/issues/4670)) may lack some of the dependencies,
in which case you may need to install them using pip:
```shell
pip3.XX install certifi pyOpenSSL cryptography
```
(be aware that these packages will not receive security updates from your package manager)

<div class="docs-section-heading" markdown="1">

## SSL Options

</div>
SSL encryption is built into the QUIC protocol, so you need to provide the same
configuration options as [SSL](SSL.md).

The certificates given with `ssl-ca-certs` or `ssl-ca-data` are the only ones trusted, as with SSL,
but a server certificate issued by a CA cannot be pinned on its own: specify its root CA instead.
Self-signed certificates can be used directly.

QUIC servers cannot verify client certificates: with `ssl-client-verify-mode=required`,
the server refuses to listen on its QUIC sockets. Use `--bind-ssl` or `--bind-wss` for those clients,
or set `ssl-client-verify-mode=none` on the QUIC socket and use [authentication](../Usage/Authentication.md) instead:
`--bind-quic=0.0.0.0:10000,ssl-client-verify-mode=none,auth=...`

<div class="docs-section-heading" markdown="1">

## Notes

</div>
* QUIC is UDP based, you need to open the UDP port of your choosing on your firewall.
* [some tuning](https://github.com/Xpra-org/xpra/issues/3376#issuecomment-1311271256) may be needed
* xpra version 5.0 or later is required
* the client supports both plain quic URIs (ie: `xpra attach quic://HOST:port/`) and WebTransport connections (ie: `xpra attach wt://HOST:port/`)
