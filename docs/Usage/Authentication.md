# Authentication

Xpra's authentication modules can be useful for:
* securing socket connections
* making the unix domain socket accessible to other users safely
* using the [proxy server](Proxy-Server.md)

For more information on the different types of connections, see [network](../Network/README.md). For more generic security information, please see [security considerations](Security.md)

SSL mode can also be used for authentication using certificates (see #1252)

When using [SSH](../Network/SSH.md) to connect to a server, [encryption](../Network/Encryption.md) and authentication can be skipped: by default the unix domain sockets used by ssh do not use authentication.

***

<div class="docs-section-heading" markdown="1">

## Server Syntax

</div>

The examples below use `-d auth` to help with debugging. This logs authentication data and should not be used
in production, see [logging categories](Logging.md#logging-categories).

Starting with version 6.5, options for individual authentication modules are specified using brackets:
`auth=MODULE(option=value,...)`. \
ie for starting a [seamless](Seamless.md) server with a `TCP` socket protected by a password stored in a `file`:
```shell
xpra seamless --start=xterm -d auth
     --bind-tcp=0.0.0.0:10000,auth=file(filename=password.txt)
```
Multiple sockets can use different authentication modules, and those modules can more easily be chained:
```shell
xpra seamless --start=xterm -d auth \
     --bind-tcp=0.0.0.0:10000,auth=hosts,auth=file(filename=password.txt) \
     --bind-tcp=0.0.0.0:10001,auth=sys
```
This is the recommended syntax, and the only one that is unambiguous:
* the brackets delimit the module's options, so their values can contain `,` and `=` characters,
which is common for command lines, paths and uris
* the options belong to the module they follow, which matters when chaining several modules on a single socket

The older `auth=MODULE:option=value` and `auth=MODULE,option=value` forms are still accepted.
The latter makes the option a *socket* option, which is then given to **every** authentication module
used by that socket - so it cannot be used to give different values to two chained modules.

### Chaining authentication modules

Xpra runs the modules in the order listed on the socket and requires every check to pass. Each module
can issue its own challenges. A chain can combine account checks with connection checks such as `hosts`
or `ratelimit`.

Modules that verify an account do so independently. For example, `pam` checks the username it
selected when the connection started, while `oauth` with token introspection can take its username from
a provider claim. Both checks can pass for different accounts. A username learned by one module stays
with that module.

To require multiple factors for the **same account**, configure each factor to verify a credential bound
to that account. For example, `keycloak(match-username=yes)` requires the provider's `preferred_username`
to exactly match the username selected by the Keycloak module at connection setup. Configure any other
account check in that chain to select the same account. When modules use different backends, check how
each one maps usernames to accounts, including case, domains and realms.

For `email` or `sms`, a server-side lookup keyed by that username can send the code to the account's registered
address or phone number. In prompt mode the code verifies access to the destination entered by the client.

On a proxy, also check which module supplies the [session mapping](#session-lookup-and-the-proxy-server).

### Server Authentication Modules
Xpra supports many authentication modules.
Some of these modules require extra [dependencies](../Build/Dependencies.md).
<details markdown="1">
  <summary>server authentication modules</summary>

| Module                                                                                           | Result                                                                                  | Purpose                                                                             |
|--------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------|
| [allow](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/allow.py)                         | always allows the user to login, the username used is the one supplied by the client    | dangerous / only for testing                                                        |
| [none](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/none.py)                           | always allows the user to login, the username used is the one the server is running as  | dangerous / only for testing                                                        |
| [fail](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/fail.py)                           | always fails authentication, no password required                                       | useful for testing                                                                  |
| [reject](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/reject.py)                       | always fails authentication, pretends to ask for a password                             | useful for testing                                                                  |
| [env](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/env.py)                             | matches against an environment variable (`XPRA_PASSWORD` by default)                    | alternative to file module                                                          |
| [password](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/password.py)                   | matches against a password given as a module option, ie: `auth=password(value=mysecret)` | alternative to file module                                                          |
| [multifile](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/multifile.py)                 | matches usernames and passwords against an authentication file                          | proxy: see password-file below                                                      |
| [file](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/file.py)                           | compares the password against the contents of a password file, see password-file below  | simple password authentication                                                      |
| [scram](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/scram.py)                         | SCRAM authentication using `python-scramp`                                              | supports plaintext files and SCRAM stored-key records                               |
| [pam](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/pam.py)                             | linux PAM authentication                                                                | Linux system authentication                                                         |
| [win32](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/win32.py)                         | win32security authentication                                                            | MS Windows system authentication                                                    |
| `sys`                                                                                            | system authentication                                                                   | virtual module which will choose win32 or pam authentication automatically          |
| [sqlite](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/sqlite.py)                       | sqlite database authentication                                                          | [#1488](https://github.com/Xpra-org/xpra/issues/1488#issuecomment-765477498)        |
| [sql](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/sql.py)                             | sqlalchemy database authentication                                                      | [#2288](https://github.com/Xpra-org/xpra/issues/2288)                               |
| [mysql](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/mysql.py)                         | MySQL database authentication                                                           | [#2287](https://github.com/Xpra-org/xpra/issues/2287)                               |
| [capability](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/capability.py)               | matches values in the capabilities supplied by the client                               | [#3575](https://github.com/Xpra-org/xpra/issues/3575#issuecomment-1183292333)       |
| [peercred](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/peercred.py)                   | `SO_PEERCRED` authentication                                                            | [#1524](https://github.com/Xpra-org/xpra/issues/issues/1524)                        |
| [hosts](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/hosts.py)                         | [TCP Wrapper](https://en.wikipedia.org/wiki/TCP_Wrapper)                                | [#1730](https://github.com/Xpra-org/xpra/issues/issues/1730#issuecomment-765492022) |
| [ratelimit](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/ratelimit.py)                 | delays then rejects clients that keep failing to authenticate                            | brute force protection, chain it before a real authentication module                |
| [exec](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/exec.py)                           | Delegates to an external command                                                        | [#1690](https://github.com/Xpra-org/xpra/issues/1690)                               |
| [kerberos-password](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/kerberos_password.py) | Uses kerberos to authenticate a username + password                                     | [#1691](https://github.com/Xpra-org/xpra/issues/1691)                               |
| [kerberos-token](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/kerberos_token.py)       | Uses a kerberos ticket to authenticate a client                                         | [#1691](https://github.com/Xpra-org/xpra/issues/1691)                               |
| [gss](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/gss.py)                             | Uses a GSS ticket to authenticate a client                                              | [#1691](https://github.com/Xpra-org/xpra/issues/1691)                               |
| [oauth](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/oauth.py)                         | Uses an OAuth2 Bearer token from websocket HTTP headers or client capabilities          | validates a static token or token introspection endpoint                            |
| [keycloak](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/keycloak.py)                   | Uses a keycloak token to authenticate a client                                          | [#3334](https://github.com/Xpra-org/xpra/issues/3334)                               |
| [ldap](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/ldap.py)                           | Uses ldap via [python-ldap](https://www.python-ldap.org/en/latest/)                     | [#1791](https://github.com/Xpra-org/xpra/issues/1791)                               |
| [ldap3](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/ldap3.py)                         | Uses ldap via [python-ldap3](https://github.com/cannatag/ldap3)                         | [#1791](https://github.com/Xpra-org/xpra/issues/1791)                               |
| [u2f](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/u2f.py)                             | [Universal 2nd Factor](https://en.wikipedia.org/wiki/Universal_2nd_Factor)              | [#1789](https://github.com/Xpra-org/xpra/issues/1789)                               |
| [fido2](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/fido2.py)                         | [FIDO Alliance](https://en.wikipedia.org/wiki/FIDO_Alliance)                            | [#1789](https://github.com/Xpra-org/xpra/issues/4516)                               |
| [otp](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/otp.py)                             | One Time Password                                                                       | [pyotp](https://github.com/pyauth/pyotp)                                            |
| [otpscreen](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/otpscreen.py)                 | Generates a one-time secret and shows it in a local GUI dialog for the user to type     | local secondary-channel confirmation (distinct from `otp`)                          |
| [email](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/email.py)                         | Sends a short-lived verification code by SMTP                                          | fixed, prompted, SQL/command lookup, or username-derived destination                 |
| [sms](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/sms.py)                             | Sends a short-lived verification code by SMS, through an HTTP API                      | fixed, prompted, or SQL/command lookup phone number; any provider (ie: Brevo)       |
| [notify](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/notify.py)                       | Asks the current user(s) of the session to allow the connection, using a notification   | shadow servers: the desktop user, seamless servers: the connected clients, MS Windows: tray balloon |
| [http-header](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/http_header.py)             | validate websocket http headers                                                         | [#4438](https://github.com/Xpra-org/xpra/issues/4438)                               |
</details>

### Exec authentication commands

The `exec` module splits its configured `command` into arguments before expanding these substitutions:

| Substitution | Value |
|--------------|-------|
| `${auth_dialog}` | Path to Xpra's authentication dialog |
| `${info}` | Description of the connection |
| `${timeout}` | Configured authentication timeout |
| `${username}` | Username, preserved verbatim |
| `${prompt}` | Authentication prompt |
| `${display}` | Configured display |
| `${http_headers}` | WebSocket HTTP headers, JSON-encoded and then base64-encoded |
| `${password}` | Client's decoded challenge response, when `require-challenge=yes` |

The expanded command is passed to `subprocess.Popen` as an argument sequence with `shell=False`. A substitution
therefore remains one argument: whitespace, quotes and shell metacharacters in a username or password do not create
new arguments and are not interpreted by a shell. In particular, `${username}` is not filtered or normalized;
helpers receive the same username that Xpra is authenticating.

This protection does not extend to an interpreter selected by the administrator or to the helper's own argument
grammar. Do not interpolate peer-controlled values into `sh -c`, `cmd /c`, PowerShell code, `eval`, or an equivalent
interpreter. When a helper treats leading hyphens as options, use its end-of-options marker before a positional
substitution where supported, for example `helper -- ${username}`. Avoid putting `${password}` on a command line when
the helper can read it through a less exposed channel.

On MS Windows, do not use a `.bat` or `.cmd` file as the helper when it receives peer-controlled substitutions.
Windows may run batch files through the command processor even though Xpra uses `shell=False`, and Python may not
escape those arguments for command-processor syntax. Use a native `.exe` helper instead. See Python's
[`subprocess` security considerations](https://docs.python.org/3/library/subprocess.html#security-considerations).

### Trusted reverse-proxy header authentication

The `http-header` module is intended for use behind an authenticating reverse proxy. It treats the configured
HTTP header as an assertion made by that proxy, not as a credential that Xpra can verify independently.
For example:

```shell
xpra seamless --bind-tcp='127.0.0.1:14500,auth=http-header(property=X-Xpra-Authenticated,value=yes)'
```

This is safe only when all of the following are true:

* clients cannot connect to the Xpra listener without going through the trusted proxy;
* the proxy removes any client-supplied copy of the authentication header and sets its own value only after
  authenticating and authorizing the request;
* access to the proxy-to-Xpra connection is restricted, preferably using a Unix domain socket with suitable
  permissions, or otherwise with loopback or firewall rules appropriate to the local threat model.

Binding to loopback prevents remote clients from bypassing the proxy, but does not protect against untrusted local
users. TLS protects the proxy-to-Xpra traffic in transit, but server-side TLS alone does not prove that the peer is
the trusted proxy.

The default test, `X-Forwarded-Proto: https`, only asserts the original request scheme. It does not identify a user
or prove that the proxy authenticated one. Use it as authentication only when the proxy exposes that route solely
to authorized users. If a client can reach the Xpra listener directly, it can supply the expected header itself.

<details markdown="1">
  <summary>more examples</summary>

* `XPRA_PASSWORD=mysecret xpra seamless --bind-tcp=0.0.0.0:10000,auth=env`
* `SOME_OTHER_ENV_VAR_NAME=mysecret xpra seamless --bind-tcp=0.0.0.0:10000,auth=env(name=SOME_OTHER_ENV_VAR_NAME)`
* `xpra seamless --bind-tcp=0.0.0.0:10000,auth=password(value=mysecret)`
* `xpra seamless --bind-tcp=0.0.0.0:10000,auth=file(filename=/path/to/mypasswordfile.txt)`
* `xpra seamless --bind-tcp=0.0.0.0:10000,auth=sqlite(filename=/path/to/userlist.sdb)`
* `xpra seamless --bind-tcp=0.0.0.0:10000,auth=ratelimit,auth=otpscreen(mode=alphanumeric,count=8,timeout=60)`
* `xpra shadow --bind-tcp=0.0.0.0:10000,auth=notify(timeout=20)`

Beware when mixing environment variables and password files as the latter may contain a trailing newline character whereas the former often do not.

The `otpscreen` module accepts the following options: `mode` (`digits`, `alpha` or `alphanumeric`, default `digits`), `count` (number of characters in the generated secret, default `6`), `timeout` (how long the code is valid, in seconds, default `120`), and `display` (which display to open the dialog on, default `auto` which reuses the server's saved `DISPLAY` / `WAYLAND_DISPLAY`).
The dialog shows the address of the client that is connecting: do not give out the code if you don't recognize it.
Every connection opens a new dialog with a new code, so the number of guesses is not limited: chain the `ratelimit` module **before** `otpscreen`, as in the example above, so that clients that keep sending the wrong code are rejected before another dialog is opened.
Clients that disconnect without sending a code are not counted as failures and can still open dialogs, and local clients are never rate limited (see _rate limiting_ below).

The `notify` module asks the current user(s) of the session to allow the connection, and waits for an answer.
On Linux and other dbus platforms, it sends a notification with `Allow` and `Deny` actions to the notification service on the server's session bus.
With shadow servers, this is the notification service of the desktop being shadowed, so the user sitting in front of it is asked.
With seamless servers, this is the server's own notification forwarder, so the request is shown by the clients currently connected (if they have notifications enabled).
The connection is rejected if the request is denied or dismissed, or if the notification service does not support actions.
On MS Windows, the request is shown as a balloon notification on the server's system tray icon, and clicking it opens a confirmation dialog.
The connection is rejected if there is no system tray icon to attach the notification to, if another request is already pending, or if the dialog is answered `No`.
On all platforms, the connection is also rejected if nobody answers within `timeout` seconds (default `30`).
</details>

<details markdown="1">
  <summary>email verification</summary>

The `email` module sends a one-time code by SMTP and asks the client to enter it.
Chain it **after** primary authentication to require both checks. For example, using an existing TLS certificate:

```shell
xpra seamless --start=xterm \
  --bind-ssl='0.0.0.0:14500,auth=ratelimit,auth=pam,auth=email(mode=fixed,address=alice@example.com,smtp-host=smtp.example.com,from=xpra@example.com)' \
  --ssl-cert=/path/to/server-cert.pem --ssl-key=/path/to/server-key.pem
xpra attach ssl://server.example.com:14500/ --challenge-handlers=prompt,prompt
```

Use TLS, SSH, or another protected Xpra connection: an HMAC challenge does not encrypt the connection,
and a short numeric code can be guessed offline from a captured exchange.

Address selection is explicit; invalid configuration or a failed lookup rejects authentication without a fallback:

| Options | Destination |
|---------|-------------|
| `mode=fixed,address=alice@example.com` | A preconfigured mailbox; `fixed` is the default mode. |
| `mode=prompt` | Ask for a complete email address, then send the code. |
| `mode=prompt,address=@example.com` | Ask only for the local part and append `@example.com`; `\@example.com` is also accepted. |
| `mode=lookup,lookup=sql,uri=sqlite:////path/to/users.db` | Look up the login username in a database. |
| `mode=lookup,lookup=exec,command=/usr/local/bin/xpra-email-lookup` | Run a helper to look up the login username. |
| `mode=derived,address=@example.com` | Append the domain to the login username without asking for an address. |

Prompt mode accepts the entered mailbox without matching it to the login account. It proves access to that mailbox;
use fixed, lookup, or derived addresses when the destination must be administrator controlled.
One ASCII mailbox is accepted. Address lists, display names, quoted local parts, whitespace, and control characters are rejected.
Internationalized domains can be configured using their ASCII IDNA form; SMTPUTF8 local parts are not supported.

For prompt mode after a password check, configure three client handlers:

```shell
xpra attach ssl://server.example.com:14500/ --challenge-handlers=prompt,prompt,prompt
```

These answer the password, address, and code challenges in order, using the existing password dialogs, which hide typed text.
Current Python clients register four prompt handlers by default, but explicit configuration also works with older clients
that support successive challenges. Saved URI, file, or environment passwords are tried according to the configured handler order;
use explicit handlers to prevent an unused saved password from being submitted as an email address or code.
Address collection requires the client's `xor` digest; code verification requires an HMAC digest.

SMTP configuration:

| Option | Default | Purpose |
|--------|---------|---------|
| `smtp-host` | required | SMTP relay hostname. |
| `from` | required | Sender mailbox, also used as the SMTP envelope sender. |
| `smtp-security` | `starttls` | Required STARTTLS, implicit `tls`, or explicitly selected `plain` for a trusted relay. |
| `smtp-port` | `587` / `465` / `25` | Default depends on `smtp-security`. |
| `smtp-timeout` | `10` | Timeout in seconds for SMTP socket operations. |
| `smtp-username` | empty | Optional SMTP login; requires `smtp-password-file`. |
| `smtp-password-file` | empty | UTF-8 password file, resolved relative to the server's startup directory. One trailing line ending is removed. |
| `digits` | `6` | Numeric code length, from 6 to 12 digits, including leading zeroes. |
| `timeout` | `120` | Code lifetime in seconds, starting after the relay accepts the message. |

By default, TLS verifies the relay certificate and hostname using the system trust store and never falls back to plaintext.
For an authenticated relay, append `smtp-username=sender,smtp-password-file=/path/to/smtp-password` to the module options.
Restrict access to the password file. SMTP acceptance does not guarantee inbox delivery.

Configure SMTP TLS through the following **auth module options**, which apply to both `smtp-security=tls` and `starttls`:

| Option | Default | Purpose |
|--------|---------|---------|
| `smtp-ssl-ca-certs` | system trust | Additional trusted CA or self-signed certificate in a PEM file, or an OpenSSL hashed CA directory. `default` keeps system trust. |
| `smtp-ssl-ca-data` | empty | Additional trusted certificate data: PEM text, or DER encoded as hex or base64. |
| `smtp-ssl-cert` | empty | Client certificate chain in PEM format; it may also contain the private key. |
| `smtp-ssl-key` | empty | Separate client private key file; requires `smtp-ssl-cert`. |
| `smtp-ssl-key-password-file` | empty | UTF-8 password file for an encrypted client key; requires `smtp-ssl-cert`. One trailing line ending is removed. |
| `smtp-ssl-server-verify-mode` | `required` | Certificate verification: `required`, `optional` (equivalent to `required` for a TLS client), or `none`. |
| `smtp-ssl-check-hostname` | `yes` | Match the relay certificate against `smtp-host`. Defaults to `no` if verification is explicitly set to `none`. |
| `smtp-ssl-protocol` | `TLS` | Protocol name accepted by Xpra's SSL parser, such as `TLS`, `TLS_CLIENT`, or `TLSv1_2`. |
| `smtp-ssl-ciphers` | Python defaults | OpenSSL cipher selection string for TLS 1.2 and earlier; TLS 1.3 cipher suites are unaffected. |
| `smtp-ssl-verify-flags` | Python defaults | Replace certificate verification flags, using names such as `X509_STRICT` or `X509_PARTIAL_CHAIN`. |
| `smtp-ssl-options` | Python defaults | Add OpenSSL option flags, such as `NO_COMPRESSION` or `NO_RENEGOTIATION`, retaining the default options. |

These settings affect only the SMTP connection. SSL options on the listening socket and global Xpra SSL options do not configure SMTP.
Certificate, key, and password file paths are resolved relative to the server's startup directory.
For lists of verification or option flags inside `email(...)`, use `+` as the separator, for example
`smtp-ssl-verify-flags=X509_STRICT+X509_PARTIAL_CHAIN`; commas would separate auth module options.
Unknown SMTP SSL options and SSL options combined with `smtp-security=plain` are rejected.

To trust a self-signed relay certificate while retaining certificate and hostname verification, add its public certificate:

```text
email(address=alice@example.com,smtp-host=mail.example.com,from=xpra@example.com,smtp-security=tls,smtp-ssl-ca-certs=/path/to/smtp-cert.pem)
```

For a relay signed by a private CA, use the CA certificate instead. The relay certificate must match `smtp-host`.
This loads trust for the SMTP connection without changing the system trust store or setting `SSL_CERT_FILE` for the whole process.
`smtp-ssl-check-hostname=no` disables only hostname matching; certificate verification remains enabled.
`smtp-ssl-server-verify-mode=none` disables certificate verification and hostname matching; combining it with explicit
`smtp-ssl-check-hostname=yes` is rejected. Client certificates do not replace SMTP username/password login if the relay requires it.

SQL lookup requires optional `SQLAlchemy` and the database's driver. `query` defaults to
`SELECT email FROM users WHERE username=:username`; the username is a bound parameter, never interpolated SQL.
The query must return exactly one row with one nonempty address. The module neither creates nor migrates tables.
Configure connection/query timeouts through the database driver, and use an account with read-only access.
For example, a SQLite database can contain `users(username TEXT PRIMARY KEY, email TEXT NOT NULL)`.

Exec lookup splits `command` into arguments without using a shell, then appends the login username as one argument.
The helper must exit successfully and write exactly one UTF-8 address, optionally followed by one line ending, to stdout.
Output is limited to 4 KiB; stderr is discarded. `lookup-timeout=10` limits reading and waiting for the helper, which is killed
and reaped on timeout. Use an absolute executable path and quote arguments within the command as needed. For example:

```python
#!/usr/bin/env python3
import sys

addresses = {"alice": "alice@example.com", "bob": "bob@example.net"}
address = addresses.get(sys.argv[1])
if not address:
    raise SystemExit(1)
print(address)
```

There is one code attempt per connection. Incorrect or expired codes disconnect the client; reconnecting requests a fresh code.
The existing server challenge deadline (normally 120 seconds) and client dialog timeout can shorten the usable lifetime;
increasing `timeout` alone does not extend those deadlines. Disconnecting invalidates pending challenges.
This module does not supply proxy session routing; retain an authentication module that authorizes the target account/session.

Send attempts are limited to one per mailbox per 60 seconds and five per peer IP per 300 seconds, including failed deliveries.
Limits are shared across connections and sockets within one server process, include loopback IPs, and reset on restart.
At most 10,000 mailbox/IP keys are retained; expired entries are pruned, and new keys are rejected when storage is full.
These send limits complement the `ratelimit` module, which tracks authentication failures.
</details>

<details markdown="1">
  <summary>SMS verification</summary>

The `sms` module sends a one-time code by SMS and asks the client to enter it.
It shares the challenge flow, code rules, timeouts, lookups and send limits of the `email` module:
chain it **after** primary authentication, over a protected connection, and see the email verification section above for the details.
The code is delivered by an HTTPS request to the SMS provider's API, which is described using generic options
so that any provider can be used. For example, with [Brevo](https://developers.brevo.com/docs/transactional-sms-endpoints):

```shell
xpra seamless --start=xterm \
  --bind-ssl='0.0.0.0:14500,auth=ratelimit,auth=pam,auth=sms(number=+33680065433,url=https://api.brevo.com/v3/transactionalSMS/send,headers-file=/etc/xpra/brevo-headers,from=Xpra)' \
  --ssl-cert=/path/to/server-cert.pem --ssl-key=/path/to/server-key.pem
xpra attach ssl://server.example.com:14500/ --challenge-handlers=prompt,prompt
```

With `/etc/xpra/brevo-headers` containing the API key, readable only by the server:
```text
api-key: xkeysib-...
```

Phone number selection:

| Options | Destination |
|---------|-------------|
| `mode=fixed,number=+33680065433` | A preconfigured number; `fixed` is the default mode. |
| `mode=prompt` | Ask for a number in international format: `+33 6 80 06 54 33` or `0033680065433`. |
| `mode=prompt,country=+33` | Also accept national numbers: one leading `0` is removed and the country code is prepended. |
| `mode=lookup,lookup=sql,uri=sqlite:////path/to/users.db` | Look up the login username in a database, the default query is `SELECT phone FROM users WHERE username=:username`. |
| `mode=lookup,lookup=exec,command=/usr/local/bin/xpra-phone-lookup` | Run a helper to look up the login username. |

Numbers are normalized to [E.164](https://en.wikipedia.org/wiki/E.164): spaces, dashes, dots and parentheses are removed,
a leading `00` is replaced with `+`, and the result must be `+` followed by 7 to 15 digits.
As with email, prompt mode only proves that the user can receive messages on the number they enter.

HTTP request options:

| Option | Default | Purpose |
|--------|---------|---------|
| `url` | required | Provider endpoint. Must use `https`, unless `http-insecure=yes` is set, ie: for a local gateway. Credentials are not allowed in the URL. |
| `method` | `POST` | `POST`, `PUT` or `GET`. `GET` requests have no body: use placeholders in the `url` query string instead. |
| `body-format` | `json` | `json` or `form`: sets the `Content-Type` and how values are escaped. |
| `body-file` | Brevo JSON body | Request body template, required for `form`. The default is `{"sender": "{from}", "recipient": "{to_digits}", "content": "{message}"}`. |
| `headers-file` | empty | Extra request headers, one `Name: value` per line; `#` starts a comment. Re-read for every message, so keys can be rotated. |
| `from` | empty | Sender name or number, up to 15 letters, digits, spaces, `.`, `+` or `-`. Providers may restrict this further. |
| `message` | `Your Xpra verification code is {code}` | Message text, which must include `{code}` and not exceed 160 characters. Commas would separate auth module options. |
| `http-timeout` | `10` | Timeout in seconds for the HTTP request. |
| `http-ssl-*` | system trust | Same options as the email module's `smtp-ssl-*` options, ie: `http-ssl-ca-certs=/path/to/ca.pem`. |

These placeholders can be used in the `url` and body templates:

| Placeholder | Value |
|-------------|-------|
| `{to}` | Phone number in E.164 format, ie: `+33680065433` |
| `{to_digits}` | The same number without the `+`, ie: `33680065433` |
| `{from}` | The `from` option |
| `{message}` | The rendered `message` text |
| `{code}` | The verification code alone |

Values are escaped for where they are inserted: URL encoding in the `url`, JSON string escaping in `json` bodies
(so placeholders belong inside JSON strings), and form encoding in `form` bodies.
A placeholder in a value is never expanded again. The templates are rendered at startup to catch invalid JSON.

Any `2xx` response status is accepted. Error statuses, timeouts and connection failures reject authentication
and are not shown to the client. Redirects are never followed, as `urllib` would send the headers, including API keys,
to the new location. The usual `https_proxy` environment variables are honoured.
Keep API keys in `headers-file`, not on the command line, and restrict access to that file.

For a provider which uses form encoding and basic authentication, such as Twilio:
```text
sms(mode=prompt,url=https://api.twilio.com/2010-04-01/Accounts/ACXXX/Messages.json,body-format=form,body-file=/etc/xpra/sms-body,headers-file=/etc/xpra/sms-headers,from=+15550100199)
```
With `/etc/xpra/sms-body` containing `To={to}&From={from}&Body={message}`,
and `/etc/xpra/sms-headers` containing `Authorization: Basic <base64 of account-sid:auth-token>`.
</details>

<details markdown="1">
  <summary>rate limiting</summary>

The `ratelimit` module protects a socket against brute force attacks: it records how many times each client IP address has recently failed to authenticate, delays the ones that keep failing, and eventually rejects them outright.

It does not authenticate anyone by itself - it is a gate that must be **chained before a real authentication module**, and it must be listed **first** so that a blocked address is turned away before the server even sends it a challenge:
```shell
xpra start --bind-tcp=0.0.0.0:10000 \
  --tcp-auth=ratelimit(max-failures=3,window=60,ipv6-prefix=64) \
  --tcp-auth=password(value=mysecret)
```

| Option         | Default | Purpose                                                                                          |
|----------------|---------|--------------------------------------------------------------------------------------------------|
| `max-failures` | `5`     | how many failures within the window are allowed before the client is rejected                    |
| `window`       | `60`    | how long a failure is remembered, in seconds                                                     |
| `delay`        | `1`     | delay added after the first failure, doubling with each one; `0` disables the delay              |
| `max-delay`    | `8`     | upper limit for that delay, in seconds                                                           |
| `ipv4-prefix`  | `32`    | group IPv4 addresses by prefix, ie: `24` counts a whole `/24` together                           |
| `ipv6-prefix`  | `128`   | group IPv6 addresses by prefix - **`64` is recommended**, see below                              |
| `max-tracked`  | `10000` | how many addresses to remember at most                                                           |

Once `max-failures` is reached, the client is rejected until the window expires: the rejected attempts are not counted again, so a legitimate user who gets locked out always recovers after `window` seconds.

An attacker usually controls an entire IPv6 subnet, so limiting each individual IPv6 address (the default) is easily bypassed by picking a new one for each attempt - use `ipv6-prefix=64` to count a whole `/64` together.

Loopback addresses, unix domain sockets and named pipes are never rate limited.
</details>

<details markdown="1">
  <summary>syntax for older versions</summary>

The syntax with older versions used a dedicated switch for each socket type:
* `--auth=MODULE` for unix domain sockets and named pipes
* `--tcp-auth=MODULE` for TCP sockets
* `--vsock-auth=MODULE` for vsock (#983)
etc

For more information on the different socket types, see [network examples](../Network)
</details>

***

<div class="docs-section-heading" markdown="1">

## Client Syntax

</div>

By default, `challenge-handlers=all` which means that the python client will try all authentication handlers available until one succeeds.
If the server is configured with multiple authentications modules for the same socket, the client will do the same.

### Basic examples
Authenticating as username `foo` with password `bar` using the URI:
```shell
xpra attach tcp://foo:bar@host:port/
```
For a more secure option, storing the password value in a file, with debugging enabled:
```shell
echo -n "foo" > ./password.txt
xpra attach tcp://host:port/ --challenge-handlers=file:filename=./password.txt --debug auth
```

<details markdown="1">
  <summary>client challenge handlers</summary>

| Module                                                                              | Behaviour and options                                                                                    |
|-------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------|
| [env](https://github.com/Xpra-org/xpra/blob/master/xpra/challenge/env.py)           | `name` specifies the environment variable containing the password<br/>defaults to `XPRA_PASSWORD`        |
| [file](https://github.com/Xpra-org/xpra/blob/master/xpra/challenge/file.py)         | `filename` specifies the file containing the passowrd                                                    |
| [scram](https://github.com/Xpra-org/xpra/blob/master/xpra/challenge/scram.py)       | SCRAM password proof handler using `python-scramp`; `legacy-sha1=yes` enables SCRAM-SHA-1                |
| [gss](https://github.com/Xpra-org/xpra/blob/master/xpra/challenge/gss.py)           | use `gss-services` to specify the name of the security context                                           |
| [kerberos](https://github.com/Xpra-org/xpra/blob/master/xpra/challenge/kerberos.py) | `kerberos-services` specifies the valid kerberos services to connect to<br/>the wildcard `*` may be used |
| [prompt](https://github.com/Xpra-org/xpra/blob/master/xpra/challenge/prompt.py)     | GUI clients should see a dialog, console users a text prompt                                             |
| [u2f](https://github.com/Xpra-org/xpra/blob/master/xpra/challenge/u2f.py)           | `APP_ID` specifies the u2f authentication application ID                                                 |
| [fido2](https://github.com/Xpra-org/xpra/blob/master/xpra/challenge/fido2.py)       | `APP_ID` specifies the FIDO2 authentication application ID                                               |
| [uri](https://github.com/Xpra-org/xpra/blob/master/xpra/challenge/uri.py)           | Uses values parsed from the connection string, ie: `tcp://foo:bar@host`                                  |
</details>

***

### Password File

The `file`, `multifile` and `scram` server modules require a regular UTF-8 file.
They reject a symlink at the final path component and files larger than 1 MiB by default.
Set `XPRA_MAX_PASSWORD_FILE_SIZE` in the server environment to change the limit in bytes.

* with the `file` module, the password-file contains a single password, the whole file is the password (including any trailing newline characters). To write a password to a file without the trailing newline character, you can use `echo -n "thepassword" > password.txt`
* with `multifile`, the password-file contains a list of authentication values, see [proxy server](Proxy-Server.md) - this module is deprecated in favour of the `sqlite` module which is much easier to configure

### Usernames
The username can be specified:
* in the connection files you can save from the launcher
* in the client connection string
<details markdown="1">
  <summary>tcp example</summary>

```shell
xpra attach tcp://username:password@host:port/
```
</details>

Since this is a URI, special characters in the username or password have to be percent-encoded,
ie: `%2F` for `/`, `%3F` for `?`, `%23` for `#` and `%25` for `%`.
To use the password `a/b%`: `tcp://username:a%2Fb%25@host:port/`.

When an authentication module is used to secure a single session, many modules will completely ignore the username part, and it can be omitted from the connection string.
This [can be overriden for some modules](https://github.com/Xpra-org/xpra/issues/4294).
<details markdown="1">
  <summary>example: specifying the password only</summary>

for connecting to the `TCP` socket and specifying the password only:
```shell
xpra attach tcp://:password@host:port/
```
Since the username is ignored, it can also be replaced with any string of your liking, ie using `foobar` here:
```shell
xpra attach tcp://foobar:password@host:port/
```
</details>

Only the following modules will make use of both the username and password to authenticate against their respective backend: `kerberos-password`, `ldap`, `ldap3`, `sys` (`pam` and `win32`), `sqlite`, `sql`, `mysql`, `multifile` and `u2f`.
In this case, using an invalid username will cause the authentication to fail.

The username is usually more relevant when authenticating against a [proxy server](Proxy-Server.md) (see authentication details there).


***

<div class="docs-section-heading" markdown="1">

## Session lookup and the proxy server

</div>

The [proxy server](Proxy-Server.md) needs more than a yes/no answer from authentication: it also needs to know **which xpra sessions** the authenticated client may reach, and **as which uid/gid** to spawn (or connect to) the proxy instance.

Today, that lookup is bundled into the authentication module via the `get_sessions()` method on `SysAuthenticatorBase`, which returns a 5-tuple:

```
(uid, gid, displays, env_options, session_options)
```

* `uid`, `gid`: the system identity the proxy instance runs as
* `displays`: the list of display names the user may attach to (e.g. `[":10", ":11"]`)
* `env_options`: extra environment variables applied to the proxy instance process
* `session_options`: extra session-level options passed to the proxy instance

Once the authentication chain passes, the proxy queries the configured registry with each authenticator in
chain order and uses the first session mapping returned. Check which mapping each module can supply when
configuring a multi-user proxy. That mapping determines which sessions the client can reach and, when the
proxy runs as root, the uid/gid for the proxy instance.
[Proxy session lookup implementation](https://github.com/Xpra-org/xpra/blob/master/xpra/server/proxy/server.py)

The default implementation in `SysAuthenticatorBase.get_sessions()` performs a `DotXpra` socket-directory scan for the authenticated `uid`, listing every live xpra socket owned by the user. **Most modules use this default** (`pam`, `ldap`, `ldap3`, `password`, `peercred`, `keycloak`, `kerberos-*`, `gss`, `u2f`, `fido2`, `otp`, `otpscreen`, `notify`, `capability`, `env`, `exec`, `hosts`, `http-header`, `allow`, `none`, `win32`, `file`).

Three families override it to return data they already store per user:

| Module      | Source of session data                                                                                                  |
|-------------|-------------------------------------------------------------------------------------------------------------------------|
| `multifile` | Extra columns in the password file (see the `multifile` format in [Proxy-Server.md](Proxy-Server.md))                   |
| `sqlite`    | Columns `uid, gid, displays, env_options, session_options` of the `users` table (see `xpra/auth/sqlauthbase.py` schema) |
| `sql`       | Same schema, via SQLAlchemy                                                                                             |
| `mysql`     | Same schema, against MySQL                                                                                              |

The `fail` and `reject` modules deny authentication outright and therefore never reach session lookup.

### The `--session-registry` proxy option

The proxy server lets you pick the session registry independently of the authenticator with `--session-registry=NAME[(opt=val,...)]` (default `auth`):

| Registry    | Behaviour                                                                                                            |
|-------------|----------------------------------------------------------------------------------------------------------------------|
| `auth`      | Delegates to `authenticator.get_sessions()` — the historical behaviour. `multifile`/`sql*` setups need no changes.   |
| `socket`    | Performs a `DotXpra` socket-directory scan for the authenticated uid — pairs any authenticator with socket discovery. |
| `multifile` | Reads `username\|password\|uid\|gid\|displays\|env\|session_options` from a file (`filename` option). Lookup is by username. |
| `sqlite`    | Looks up `(uid, gid, displays, env_options, session_options)` from the `users` table of an sqlite database (`filename` option). |
| `sql`       | Same schema, via SQLAlchemy (`uri` option).                                                                           |
| `mysql`     | Same schema, against MySQL (`uri` option).                                                                            |
| `live`      | Runtime map of sessions populated by xpra servers that dial out to the proxy at startup with `--register=URI`. See below. |

Example: use `pam` to authenticate but read the per-user session mapping from an sqlite file:

```shell
xpra proxy --bind-tcp=0.0.0.0:14500,auth=pam --session-registry=sqlite(filename=/etc/xpra/users.sdb)
```

Registry modules live under [`xpra/server/session_registry/`](https://github.com/Xpra-org/xpra/tree/master/xpra/server/session_registry).

### The `live` backend and `--register`

A server can announce itself to a proxy at startup with the `--register=URI` option (repeatable). For each URI the server dials the proxy, authenticates as a client, and sends a hello packet carrying `request=register` along with its `uuid`, `session-name` and `display`.

The proxy refuses `register` requests unless the socket they arrive on was bound with `register=on`.
Anyone who can register can impersonate any registered session: the clients that ask for it are connected to the impersonator instead,
which then receives everything they send (keystrokes, clipboard, files, etc.) and can show them any window it likes.
So the servers must have their own socket, with credentials the clients do not have, and `register` must not be enabled on the sockets the clients use:

```shell
# proxy side: clients connect to port 14500, servers register on port 14501 using their own password:
xpra proxy --session-registry=live \
    --bind-tcp=0.0.0.0:14500,auth=pam \
    "--bind-tcp=0.0.0.0:14501,auth=password(value=server-secret),register=on"

# server side (--session-name names the registered session):
xpra seamless --start=xterm --session-name=demo --register=tcp://:server-secret@proxy.example.com:14501/
```

Ideally, the registration socket should only be reachable from the servers' network.

The proxy exposes the registered sessions under the `registered` key in `xpra info`.

#### Limitation: every client can reach every registered session

The proxy does not restrict which registered session a client can reach:
every client that can log in to the proxy can reach every registered session, whichever user it logged in as.

A session that must not be shared has to authenticate the clients itself:
the server's own authentication options apply to the connections the proxy hands over to it
(ie: `--tcp-auth` for a `tcp://` registration).
The clients then authenticate twice, first with the proxy and then with the server.
The password from the connection string is only used for the first one, the client prompts for the second one,
unless it is given another challenge handler, ie: `--challenge-handlers=uri --challenge-handlers=uri` sends the same password to both.

#### Picking a session from the client

To address a specific registered session, name it in the connection string:

```shell
xpra attach tcp://proxy.example.com:14500/demo
```

When exactly one session is registered, `xpra attach tcp://proxy.example.com:14500/` is enough — the proxy auto-selects it.

By default the name is matched against each registered session's `session-name` (and then its `uuid` and its registered displays). The match policy can be changed on the proxy with the `lookup-by` option (`session-name`, `uuid` or `display`).

The proxy never dials out — it only ever accepts inbound connections, which makes it usable in front of NAT-ed servers. After each client is brokered, the server re-registers automatically so the slot stays warm for the next one.


***

<div class="docs-section-heading" markdown="1">

## Development Documentation

</div>
<details markdown="1">
  <summary>Authentication Process</summary>

The steps below assume that the client and server have been configured to use authentication:
* if the server is not configured for authentication, the client connection should be accepted and a warning will be printed
* if the client is not configured for authentication, a password dialog may show up, and the connection will fail with an authentication error if the correct value is not supplied
* if multiple authentication modules are specified, the client may bring up multiple authentication dialogs
* how the client handles the challenges sent by the server can be configured using the `challenge-handlers` option, by default the client will try the following handlers in the specified order: `uri` (whatever password may have been specified in the connection string), `file` (if the `password-file` option was used), `env` (if the environment variable is present), `scram`, `kerberos`, `gss`, `fido2`, `u2f` and finally `prompt` (four times, for chained authentication modules).
  The wire format of the challenge and of the responses is specified in the [porting authentication guide](../Porting/Authentication.md)
</details>
<details markdown="1">
  <summary>module and platform specific notes</summary>

* this information applies to all clients except the HTML5 client: regular GUI clients as well as command line clients like `xpra info`
* each authentication module specifies the type of password hashing it supports (usually [HMAC](https://en.wikipedia.org/wiki/Hash-based_message_authentication_code))
* some authentication modules (`pam`, `win32`, `kerberos-password`, `ldap` and `ldap3`) require the actual password to be sent across to perform the authentication on the server - they therefore use the weak `xor` hashing, which is insecure
* you must use [encryption](../Network/Encryption.md) to be able to use `xor` hashing so that the password is protected during the exchange: the system will refuse to send a `xor` hashed password unencrypted
* encryption is processed before authentication: [AES](../Network/AES.md) encryption can use the password of the `password`, `file` and `env` modules
* when used over TCP sockets, password authentication is vulnerable to man-in-the-middle attacks where an attacker could intercept the initial exchange and use the stolen authentication challenge response to access the session, [encryption](../Network/Encryption.md) prevents that
* the client does not verify the authenticity of the server, use [SSL](../Network/SSL.md) or [SSH](../Network/SSH.md) for this. With [AES](../Network/AES.md) encryption, the client only verifies that the server has the same key or password
* enabling `auth` [debug logging](Logging.md) may leak some authentication information
* if you are concerned about security, use [SSH](../Network/SSH.md) as transport instead

For more information on packets, see [network](../Network/README.md).
</details>
<details markdown="1">
  <summary>Writing a new authentication module</summary>

A new server-side authentication module is a Python file in [`xpra/auth/`](https://github.com/Xpra-org/xpra/tree/master/xpra/auth) that defines a class named `Authenticator`. Two base classes are provided:

* [`SysAuthenticatorBase`](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/sys_auth_base.py) — the minimal base. Use this when the username does not need to map to a local system account (e.g. token-based or capability-based authenticators).
* `SysAuthenticator` (in the same file) — extends the base by loading the local `pwd` entry for `self.username` on POSIX. Use this when the module is tied to system users (`pam`, `peercred`, `exec`, etc.).

The methods most commonly overridden:

| Method                                  | Default                                                                                                  | When to override                                                                                                       |
|-----------------------------------------|----------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------|
| `requires_challenge()`                  | returns `True`                                                                                           | Return `False` for modules that authenticate out of band (e.g. `peercred`, `hosts`, `http-header`).                    |
| `get_challenge(digests)`                | Generates a salt and chooses the strongest compatible digest                                             | Override when the module requires a named non-HMAC digest or custom challenge payload.                                 |
| `get_next_challenge()`                  | returns `()`                                                                                             | Override for multi-step challenge protocols. Return `(challenge, digest, prompt)` while another client response is needed. |
| `get_passwords()` / `get_password()`    | `get_passwords` returns `(get_password(),)`; `get_password` returns `""`                                 | Override one of them to provide the expected password(s) — used by HMAC challenge verification.                        |
| `do_authenticate(caps)`                 | Validates the challenge response and calls `authenticate_check`                                          | Override for non-HMAC flows (e.g. challenge/response over a different transport, third-party token verification).      |
| `authenticate_hmac(caps)`               | Verifies the HMAC challenge against `get_passwords()` results                                            | Override if you need to perform extra checks after a successful HMAC match.                                            |
| `get_uid()` / `get_gid()`               | `NotImplementedError`                                                                                    | Always override. Return the uid/gid the proxy instance should run as. Use `parse_uid` / `parse_gid` from `common.py`.  |
| `get_sessions()`                        | Performs a `DotXpra` socket scan for the authenticated uid                                               | Leave alone unless your backend stores per-user session metadata (see [`multifile`](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/multifile.py) and [`sqlauthbase.py`](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/sqlauthbase.py) for examples). |

Helpers in [`xpra/auth/common.py`](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/common.py):

* `SessionData` — the `(uid, gid, displays, env_options, session_options)` 5-tuple returned by `get_sessions()`
* `parse_uid(v)` / `parse_gid(v)` — accept either a numeric string or a username/group name, with safe defaults
* `get_auth_exec_env(display="auto")` — environment dictionary suitable for spawning helper processes (used by `exec` and `otpscreen`)

[`auth_helper.get_auth_module()`](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/auth_helper.py) parses
`auth=NAME(opt=value,...)` and loads the authenticator class. The server constructs each authenticator at the
start of authentication and passes the current `hello` capabilities whenever it calls `authenticate(caps)`.

Multi-step authenticators keep their state on the `Authenticator` instance. After `authenticate(caps)` succeeds, the server calls `get_next_challenge()`: return `()` when the authenticator is complete, or return `(challenge_bytes, digest_name, prompt)` to send another `challenge` packet. The next client response arrives in `caps["challenge_response"]` and is processed by the same authenticator.

Three optional callbacks are called on the authenticators of a connection, if they are defined:

| Callback          | Called when                                                                                                         |
|-------------------|---------------------------------------------------------------------------------------------------------------------|
| `auth_failed()`   | any module in the chain rejected the client - an authenticator only ever sees its own result, this is how it can find out that a *later* module failed |
| `auth_succeeded()`| every module in the chain has passed                                                                                |
| `cleanup()`       | the authenticators are discarded (on success *and* on failure), to free up any resources                            |

A new `Authenticator` is instantiated for every connection, so a module that needs to remember something across connections (like [`ratelimit`](https://github.com/Xpra-org/xpra/blob/master/xpra/auth/ratelimit.py), which counts the failures of each client IP) must keep that state at the class level and protect it with a lock: `verify_auth` runs in a separate thread for each connection.

</details>
<details markdown="1">
  <summary>Writing a new client challenge handler</summary>

A new client-side challenge handler is a Python file in [`xpra/challenge/`](https://github.com/Xpra-org/xpra/tree/master/xpra/challenge) that defines a class named `Handler` implementing `AuthenticationHandler`.

| Method                    | Default                                      | When to override                                                                                       |
|---------------------------|----------------------------------------------|--------------------------------------------------------------------------------------------------------|
| `get_digests()`           | abstract                                     | Return the digest names handled by this module, or `()` for generic password handlers.                 |
| `handle(challenge, digest, prompt)` | abstract                            | Return the response bytes/value for the server challenge, or a false value if the handler cannot answer. |
| `is_done()`               | returns `True`                               | Return `False` for multi-step handlers that must keep state and handle the next challenge packet.      |

For multi-step handlers, keep protocol state on the handler instance. When `handle()` returns a response and `is_done()` is `False`, the client keeps that handler at the front of the handler list so the next server challenge is routed back to it.

</details>
<details markdown="1">
  <summary>Salt handling is important</summary>

* [64-bit entropy is nowhere near enough against a serious attacker](https://crypto.stackexchange.com/a/34162/48758): _If you want to defend against rainbow tables, salts are inevitable, because you need a full rainbow table per unique salt, which is computationally and storage-wise intense_
* [SHA-512 w/ per User Salts is Not Enough](https://blog.mozilla.org/security/2011/05/10/sha-512-w-per-user-salts-is-not-enough/): _In the event the hash was disclosed or the database was compromised, the attacker will already have one of the two values (i.e. the salt), used to construct the hash_
* [about hmac](https://news.ycombinator.com/item?id=1998198): _Those people should know that HMAC is as easy to precompute as naked SHA1 is; you can "rainbow-table" `HMAC_*` and we did get it wrong before...
</details>
