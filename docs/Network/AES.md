# AES encryption

Use this option if you can securely share a key or a password with each client.\
Use [SSL](SSL.md) or [SSH](SSH.md) if the client needs to verify the identity of each server: here, anyone who has the key or password can also impersonate the server.

Everything is encrypted with `AES-256-GCM`, including the first packet sent by the client.
Each connection uses new keys, so the encryption key or password cannot be used to decrypt a connection that was recorded earlier.
Any data that was modified, replayed, or sent out of order closes the connection.

This requires the [python cryptography](https://pypi.python.org/pypi/cryptography) library, version 40 or later.

<div class="docs-section-heading" markdown="1">

## Using a key

</div>

Generate a key and copy it to each client securely:
```
openssl rand -hex 32 > ./key.txt
chmod 600 ./key.txt
```
Start a server:
```
xpra seamless --start=xterm \
     --bind-tcp=0.0.0.0:10000,encryption=AES,keyfile=./key.txt,auth=file,filename=./password.txt
```
Connect the client:
```
xpra attach "tcp://localhost:10000/?encryption=AES&keyfile=./key.txt"
```
The key must be random: a key made from a password can be guessed from a recorded connection, and xpra can't always detect it. [Use the password](#using-a-password) instead.

The key only protects the connection, [authentication](../Usage/Authentication.md) is still needed to identify each user.

<div class="docs-section-heading" markdown="1">

## Using a password

</div>

If there is no key, the password is used instead:
```
xpra seamless --start=xterm \
     --bind-tcp=0.0.0.0:10000,encryption=AES,auth=file,filename=./password.txt
```
```
xpra attach "tcp://localhost:10000/?encryption=AES"
```
The password cannot be guessed from a recorded connection: each guess requires a new connection to the server, or a client connecting to an attacker.
The [`ratelimit`](../Usage/Authentication.md) authentication module can be used to limit the number of guesses.

The server needs to know the password before the client sends its username, so this only works with the `password`, `file` and `env` authentication modules.
Other modules require a key.

<div class="docs-section-heading" markdown="1">

## Options

</div>

These options are part of each `bind` option, connection string or [link](#links):

| Option                               | Value                                                                                                       |
|--------------------------------------|-------------------------------------------------------------------------------------------------------------|
| `encryption`                         | `AES` is the only value supported, this can be omitted if there is a key                                    |
| `keyfile` (or `encryption-keyfile`)  | the file containing the key: 32 random bytes, encoded in hexadecimal or base64                              |
| `keydata` (or `encryption-keydata`)  | the key itself, other local users may be able to see it in the process list                                 |
| `padding`                            | hides the size of small packets, by rounding it up to a multiple of this value: `256` by default, `0` disables it |

The key can also be set using the `XPRA_ENCRYPTION_KEY` environment variable, but this does not enable encryption by itself.

Invalid options are always errors: the server will not start, and the client will not connect.
Both ends must have encryption enabled, there is no fallback to an unencrypted connection.

Encryption can be used with `tcp`, `ws`, `ssl`, `wss`, `vsock` and local sockets, but not with `ssh`, `quic`, `rfb` or `rdp`.

<div class="docs-section-heading" markdown="1">

## Links

</div>

Links also support `encryption`, `keydata` and `padding`, ie: `xpra+tcp://host:10000/?encryption=AES&keydata=...`\
Use a hexadecimal key: the `+` found in some base64 keys has a different meaning in links.\
Links can't use `keyfile`, and they can't enable encryption with `attach-urls=strict`: these links are refused.

<div class="docs-section-heading" markdown="1">

## Web browsers

</div>

The [HTML5 client](https://github.com/Xpra-org/xpra-html5) can use the same keys and passwords, from its connection form or using parameters, ie: `http://localhost:10000/?encryption=AES&key=...`\
This only works with pages loaded from `https` or `localhost`, and requires Chrome 133, Firefox 130, Safari 17 or later.\
The server's web pages are not encrypted: use [SSL](SSL.md) if the network is not trusted.

<details markdown="1">
  <summary>Upgrading from an earlier version</summary>

This is not compatible with the encryption used in earlier versions: both ends must be upgraded, including the HTML5 client.

* the `--encryption`, `--tcp-encryption`, `--encryption-keyfile` and `--tcp-encryption-keyfile` options have been removed, use the options of each connection instead. The configuration files that still use them must be updated
* `AES-CBC`, `AES-CFB`, `AES-CTR` and `AES-GCM` are no longer valid, use `AES`
* keys must be random: replace the keys made using `uuidgen` and text passwords
* the `XPRA_CRYPTO_*` and `XPRA_ENCRYPT_FIRST_PACKET` environment variables are no longer used
</details>

<details markdown="1">
  <summary>Limitations</summary>

* anyone with the key or password can impersonate the server
* `padding` does not hide when packets are sent, or the size of larger packets such as screen updates
* clients that do not have the key cannot use an encrypted local socket: `ssh` connections, printer forwarding and commands like `xpra info :10`
* the web server does not use this encryption for its pages, only for the websocket connections
* the [proxy server](../Usage/Proxy-Server.md) handles encrypted connections in its own process, without switching to the user's `uid` and `gid`. Encryption is not end-to-end: each side of the proxy is encrypted separately
* use `keyfile` rather than `keydata` in the proxy's list of sessions
* sockets created by systemd can't be encrypted
* [CPace](https://datatracker.ietf.org/doc/draft-irtf-cfrg-cpace/), which is used for passwords, is not a final standard yet: both ends will have to be upgraded together if it changes
</details>

<details markdown="1">
  <summary>Debugging</summary>

The server shows which sockets are encrypted when it starts:
```
listening on tcp at 0.0.0.0:10000 with AES encryption using a key
```

To verify that a client's connection is encrypted:
```
xpra info | grep connection.encryption
```

To enable debugging, use the `-d crypto` [debug logging](../Usage/Logging.md) option.
</details>

<details markdown="1">
  <summary>Technical details</summary>

* the handshake is [`Noise_NNpsk0_25519_AESGCM_SHA256`](https://noiseprotocol.org/noise.html), using the key as pre-shared key, with empty payloads. The prologue is `xpra-secure-channel-1` followed by the mode byte
* with a password, the pre-shared key is the first 32 bytes of the key obtained from a [`CPACE-X25519-SHA512`](https://datatracker.ietf.org/doc/draft-irtf-cfrg-cpace/21/) exchange, in initiator-responder mode with empty associated data. The channel identifier is `lv_cat("xpra-client", "xpra-server")`

The client starts, and sends nothing else until the handshake has completed:

| Mode     | Client                                                     | Server                        | Client                         | Server                         |
|----------|------------------------------------------------------------|-------------------------------|--------------------------------|--------------------------------|
| key      | `0x01`, first Noise message (48 bytes)                     | second Noise message (48 bytes) |                                |                                |
| password | `0x02`, session id (16 bytes), CPace public key (32 bytes) | CPace public key (32 bytes)   | first Noise message (48 bytes) | second Noise message (48 bytes) |

Each [packet chunk](Protocol.md) is then encrypted, including its header, and sent with a new header:
* the new header has the flags set to `0x02`, a compression level and chunk index of `0`, and the size of the encrypted data that follows. It is authenticated as associated data
* the plaintext is the original 8-byte header, its payload, then any number of padding bytes, which are ignored
* each direction uses its own key and nonce, and calls the Noise `Rekey()` function before a message if at least 2^20 messages or 2^32 bytes of encrypted data have been sent since the previous one. The nonce is not reset
</details>
