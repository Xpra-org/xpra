# This file is part of Xpra.
# Copyright (C) 2025 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import sys
import ssl
from hashlib import sha256
from typing import Any

from xpra.exit_codes import ExitCode
from xpra.net.tls.common import KEY_FILENAME, CERT_FILENAME, SSL_ATTRIBUTES, get_ssl_logger
from xpra.os_util import is_admin, OSX, WIN32
from xpra.config import InitExit
from xpra.util.parsing import TRUE_OPTIONS
from xpra.util.env import osexpand, envbool
from xpra.util.io import umask_context
from xpra.util.str_fn import std, Ellipsizer

KEY_SIZE = 4096
KEY_DAYS = 3650
KEY_SUBJ = "/C=US/ST=Denial/L=Springfield/O=Dis/CN=localhost"
PEM_CERTIFICATE_BEGIN = b"-----BEGIN CERTIFICATE-----"
PEM_CERTIFICATE_END = b"-----END CERTIFICATE-----"


def extract_certificates(data: bytes, max_size: int = 0, max_certificates: int = 0) -> bytes:
    """Return only canonical PEM certificate blocks from *data*."""
    if max_size and len(data) > max_size:
        raise ValueError(f"certificate data is too large: {len(data)} bytes, maximum is {max_size}")
    certificates: list[bytes] = []
    offset = 0
    while True:
        begin = data.find(PEM_CERTIFICATE_BEGIN, offset)
        if begin < 0:
            break
        end = data.find(PEM_CERTIFICATE_END, begin + len(PEM_CERTIFICATE_BEGIN))
        if end < 0:
            raise ValueError("unterminated PEM certificate block")
        end += len(PEM_CERTIFICATE_END)
        pem = data[begin:end]
        try:
            der = ssl.PEM_cert_to_DER_cert(pem.decode("ascii"))
        except ValueError as e:
            raise ValueError("invalid PEM certificate block") from e
        if not der:
            raise ValueError("empty PEM certificate block")
        certificates.append(ssl.DER_cert_to_PEM_cert(der).encode("ascii"))
        if max_certificates and len(certificates) > max_certificates:
            raise ValueError(f"too many certificates: maximum is {max_certificates}")
        offset = end
    if not certificates:
        raise ValueError("no PEM certificate blocks found")
    return b"".join(certificates)


def validate_certificates(data: bytes, max_size: int = 0, max_certificates: int = 0) -> bytes:
    certificates = extract_certificates(data, max_size, max_certificates)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    try:
        context.load_verify_locations(cadata=certificates.decode("ascii"))
    except ssl.SSLError as e:
        raise ValueError("invalid X.509 certificate data") from e
    return certificates


def certificate_der(data: bytes) -> bytes:
    """Return the first certificate in a PEM bundle as DER data."""
    certificates = extract_certificates(data)
    end = certificates.find(PEM_CERTIFICATE_END) + len(PEM_CERTIFICATE_END)
    return ssl.PEM_cert_to_DER_cert(certificates[:end].decode("ascii"))


def certificate_digest(data: bytes) -> bytes:
    """Return the SHA-256 digest of the first certificate in a PEM bundle."""
    return sha256(certificate_der(data)).digest()


def load_certificates(filename: str) -> bytes:
    from xpra.util.io import load_binary_file
    return extract_certificates(load_binary_file(filename))


def find_ssl_cert(filename: str = CERT_FILENAME) -> str:
    log = get_ssl_logger()
    # try to locate the cert file from known locations
    from xpra.platform.paths import get_ssl_cert_dirs  # pylint: disable=import-outside-toplevel
    dirs = get_ssl_cert_dirs()
    log(f"find_ssl_cert({filename}) get_ssl_cert_dirs()={dirs}")
    for d in dirs:
        p = osexpand(d)
        if not os.path.exists(p):
            log(f"ssl cert dir {p!r} does not exist")
            continue
        f = os.path.join(p, filename)
        if not os.path.exists(f):
            log(f"ssl cert {f!r} does not exist")
            continue
        if not os.path.isfile(f):
            log.warn(f"Warning: {f!r} is not a file")
            continue
        if not os.access(f, os.R_OK):
            log.info(f"SSL certificate file {f!r} is not accessible")
            continue
        log(f"found ssl cert {f!r}")
        return os.path.abspath(f)
    return ""


def load_ssl_options(server_hostname: str, port: int) -> dict[str, bool | str]:
    log = get_ssl_logger()
    f = find_ssl_config_file(server_hostname, port, "options")
    options: dict[str, bool | str] = {}
    if f:
        try:
            with open(f, encoding="utf8") as fd:
                for line in fd.readlines():
                    line = line.rstrip("\n\r")
                    if not line or line.startswith("#"):
                        continue
                    parts = line.split("=", 1)
                    if len(parts) != 2:
                        continue
                    k, v = parts
                    if k not in SSL_ATTRIBUTES:
                        log("Warning: unknown SSL attribute %r in %r", k, f)
                        continue
                    # some options use boolean values, convert them back:
                    options[k] = (v.lower() in TRUE_OPTIONS) if k in ("check-hostname",) else v
        except OSError as e:
            log.warn("Warning: failed to read %r: %s", f, e)
    if options.get("check-hostname") is False and options.get("ca-certs", "default") in ("", "default") \
            and not options.get("ca-data"):
        # older versions saved `check-hostname=False` on its own when the user chose to "connect anyway",
        # which accepted any certificate from the system's certificate authorities, for any name.
        # It now comes with the certificate accepted, so the user will be asked again:
        log.warn("Warning: ignoring 'check-hostname=False' without a certificate in %r", f)
        options.pop("check-hostname")
    log("load_ssl_options%s=%s (from %r)", (server_hostname, port), options, f)
    return options


def save_ssl_options(server_hostname: str, port, options: dict) -> str:
    log = get_ssl_logger()
    boptions = b"\n".join(("{}={}".format(k.replace("_", "-"), v)).encode("latin1") for k, v in options.items())
    boptions += b"\n"
    f = save_ssl_config_file(server_hostname, port,
                             "options", "configuration options", boptions)
    log("save_ssl_options%s saved to %r", (server_hostname, port, options), f)
    return f


def find_ssl_config_file(hostname: str, port=443, filename=CERT_FILENAME) -> str:
    return do_find_ssl_config_file(hostname, port, filename) or do_find_ssl_config_file(hostname, 0, filename)


def do_find_ssl_config_file(server_hostname: str, port=443, filename=CERT_FILENAME) -> str:
    log = get_ssl_logger()
    from xpra.platform.paths import get_ssl_hosts_config_dirs
    dirs = get_ssl_hosts_config_dirs()
    host_dirname = std(server_hostname, extras="-.:#_")
    if port:
        host_dirname += f"_{port}"
    host_dirs = [os.path.join(osexpand(d), host_dirname) for d in dirs]
    log(f"looking for {filename!r} in {host_dirs}")
    for d in host_dirs:
        f = os.path.join(d, filename)
        if os.path.exists(f):
            log(f"found {f}")
            return os.path.abspath(f)
    return ""


def save_ssl_config_file(server_hostname: str, port=443,
                         filename=CERT_FILENAME, fileinfo="certificate", filedata=b"") -> str:
    log = get_ssl_logger()
    from xpra.platform.paths import get_ssl_hosts_config_dirs
    dirs = get_ssl_hosts_config_dirs()
    host_dirname = std(server_hostname, extras="-.:#_")
    if port:
        host_dirname += f"_{port}"
    host_dirs = [os.path.join(osexpand(d), host_dirname) for d in dirs]
    log(f"save_ssl_config_file%s dirs={dirs}, host_dirname={host_dirname}, host_dirs={host_dirs}",
        (server_hostname, port, filename, fileinfo, Ellipsizer(filedata)), )
    # if there is an existing host config dir, try to use it:
    for d in [x for x in host_dirs if os.path.exists(x)]:
        f = os.path.join(d, filename)
        try:
            with open(f, "wb") as fd:
                fd.write(filedata)
            log.info(f"saved SSL {fileinfo} to {f!r}")
            return f
        except OSError:
            log(f"failed to save SSL {fileinfo} to {f!r}", exc_info=True)
    # try to create a host config dir:
    for d in host_dirs:
        folders = os.path.normpath(d).split(os.sep)
        # we have to be careful and create the 'ssl' dir with 0o700 permissions
        # but any directory above that can use 0o755
        try:
            ssl_dir_index = len(folders) - 1
            while ssl_dir_index > 0 and folders[ssl_dir_index] != "ssl":
                ssl_dir_index -= 1
            if ssl_dir_index > 1:
                folder = folders[0]
                parent = os.path.join(folder, *folders[1:ssl_dir_index - 1])
                ssl_dir = os.path.join(folder, *folders[1:ssl_dir_index])
                os.makedirs(parent, exist_ok=True)
                os.makedirs(ssl_dir, mode=0o700, exist_ok=True)
            os.makedirs(d, mode=0o700)
            f = os.path.join(d, filename)
            with open(f, "wb") as fd:
                fd.write(filedata)
            log.info(f"saved SSL {fileinfo} to {f!r}")
            return f
        except OSError:
            log(f"failed to save cert data to {d!r}", exc_info=True)
    return ""


def get_gen_ssl_cert_dir() -> str:
    if is_admin():
        # running as root, use global location:
        if OSX:
            xpra_dir = "/Library/Application Support/Xpra"
        elif WIN32:
            from xpra.platform.win32.paths import get_program_data_dir
            xpra_dir = os.path.join(get_program_data_dir(), "Xpra")
        else:
            prefix = "" if sys.prefix == "/usr" else sys.prefix
            xpra_dir = f"{prefix}/etc/xpra"
        ssldir = f"{xpra_dir}/ssl"
        if not os.path.exists(xpra_dir):
            os.mkdir(ssldir, 0o777)
        if not os.path.exists(ssldir):
            os.mkdir(ssldir, 0o777)
        return ssldir
    from xpra.platform.paths import get_ssl_cert_dirs
    dirs = [d for d in get_ssl_cert_dirs() if d not in ("./", "/etc", "/usr") and not d.startswith(("/etc/", "/usr/"))]
    # use the first writeable one:
    log = get_ssl_logger()
    log(f"testing ssl dirs: {dirs}")
    for sdir in dirs:
        ssldir = osexpand(sdir)
        if os.path.exists(ssldir) and os.path.isdir(ssldir) and os.access(ssldir, os.W_OK):
            log(f"found writeable ssl dir {ssldir!r}")
            return ssldir
    # we may have to create the parent directories:
    log("no existing ssl dir found, trying to create one")
    for sdir in dirs:
        ssldir = osexpand(sdir)
        head = ssldir
        create_dirs = []
        while head:
            head, tail = os.path.split(head)        #ie: "/home/user/.config/xpra", "ssl"
            log(f"{head=}, {tail=}")
            if tail:
                create_dirs.append(tail)
            else:
                break
            if tail.find("xpra") >= 0:
                # don't create directories above our one
                break
        if create_dirs and head:
            while create_dirs:
                tail = create_dirs.pop()
                head = os.path.join(head, tail)
                try:
                    os.mkdir(head, 0o777)
                except OSError as e:
                    log(f"failed to create {head!r} for {ssldir!r}: {e}")
                    continue
            log(f"created {ssldir!r}")
            return ssldir
    raise RuntimeError("unable to locate or create an ssl certificate directory")


def gen_ssl_cert() -> tuple[str, str]:
    log = get_ssl_logger()
    keypath = find_ssl_cert(KEY_FILENAME)
    certpath = find_ssl_cert(CERT_FILENAME)
    if keypath and certpath:
        log.info("found an existing SSL certificate:")
        log.info(f" {keypath!r}")
        log.info(f" {certpath!r}")
        return keypath, certpath
    from shutil import which
    # noinspection PyDeprecation
    openssl = which("openssl") or os.environ.get("OPENSSL", "")
    if not openssl:
        raise InitExit(ExitCode.SSL_FAILURE, "cannot find openssl executable")
    ssldir = get_gen_ssl_cert_dir()
    keypath = f"{ssldir}/{KEY_FILENAME}"
    certpath = f"{ssldir}/{CERT_FILENAME}"
    cmd = [
        openssl,
        "req", "-new",
        "-newkey", f"rsa:{KEY_SIZE}",
        "-days", f"{KEY_DAYS}",
        "-nodes", "-x509",
        "-subj", KEY_SUBJ,
        "-keyout", keypath,
        "-out", certpath,
    ]
    if envbool("XPRA_SSL_ALT_LOCALHOST", True):
        cmd += ["-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1"]
    openssl_config = ""
    creationflags = 0
    if WIN32:
        from xpra.platform.paths import get_app_dir
        from subprocess import CREATE_NO_WINDOW
        creationflags = CREATE_NO_WINDOW
        openssl_config = os.path.join(get_app_dir(), "etc", "ssl", "openssl.cnf")
    if openssl_config and os.path.exists(openssl_config):
        cmd += ["-config", openssl_config]
    log.info("generating a new SSL certificate:")
    log.info(f" {keypath!r}")
    log.info(f" {certpath!r}")
    log(f"openssl command: {cmd}")
    from subprocess import Popen
    with umask_context(0o022):
        with Popen(cmd, creationflags=creationflags) as p:
            exit_code = p.wait()
    if exit_code != 0:
        raise InitExit(ExitCode.FAILURE, f"openssl command returned {exit_code}")
    return keypath, certpath


def strip_cert(data: bytes) -> bytes:
    BEGIN = b"-----BEGIN CERTIFICATE-----"
    if data.find(BEGIN) >= 0:
        data = BEGIN + data.split(BEGIN, 1)[1]
    END = b"-----END CERTIFICATE-----"
    if data.find(END) > 0:
        data = data.split(END, 1)[0] + END + b"\n"
    return data


def get_ssl_attributes(opts, server_side: bool = True, overrides: dict | None = None) -> dict[str, Any]:
    args: dict[str, Any] = {
        "server-side": server_side,
    }
    for attr in SSL_ATTRIBUTES:
        v = (overrides or {}).get(attr)
        if v is None and opts:
            fn = attr.replace("-", "_")
            ssl_attr = f"ssl_{fn}"  # ie: "ssl_ca_certs"
            v = getattr(opts, ssl_attr)
        args[attr] = v
    return args
