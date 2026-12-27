# Socket

<div class="docs-section-heading" markdown="1">

## Overview

</div>

The Socket subsystem handles the transport connection between an Xpra client
and server.

On POSIX, local socket filenames outside the session directory use the format
`HOSTNAME-DISPLAY`. To keep these Unix domain socket paths short, Xpra rewrites
hostnames longer than 48 characters or containing characters outside ASCII
letters, digits, `.`, `_`, and `-`. It replaces those characters with `_`, keeps
up to 39 characters, and appends `-` and the first eight hexadecimal digits of
the original hostname's SHA-256 digest.
