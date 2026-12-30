#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2019 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import sys


def main() -> None:
    from multiprocessing import freeze_support
    freeze_support()

    os.environ["XPRA_REDIRECT_OUTPUT"] = "1"
    os.environ["XPRA_LOG_FILENAME"] = "Shadow.log"
    # os.environ["XPRA_ALL_DEBUG"] = "1"
    # os.environ["XPRA_NAMED_PIPE_UNRESTRICTED"] = "1"
    from xpra.platform import init, set_default_name
    set_default_name("Xpra-Shadow")
    init()

    from xpra.scripts.main import main as xpra_main
    args = sys.argv[:1] + [
        "shadow",
    ] + sys.argv[1:]
    from xpra.platform.win32 import get_commonappdata_dir
    if commonappdata := get_commonappdata_dir():
        ssl_cert = os.path.join(commonappdata, "Xpra", "cert.pem")
        ssl_key = os.path.join(commonappdata, "Xpra", "key.pem")
        if os.path.exists(ssl_cert) and os.path.exists(ssl_key):
            args += [f"--ssl-cert={ssl_cert}", f"--ssl-key={ssl_key}"]
    sys.exit(xpra_main(sys.argv[0], args))


if __name__ == "__main__":
    main()
