# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from collections.abc import Sequence

Scaling = tuple[int, int | float]
DEFAULT_SCALING_OPTIONS = (1, 10), (1, 5), (1, 4), (1, 3), (1, 2), (2, 3), (1, 1)


def is_stale_render_size(window_size: tuple[int, int], render_size: tuple[int, int],
                         options: Sequence[Scaling] = DEFAULT_SCALING_OPTIONS) -> bool:
    """
    No scaling option can bring the window size down to a render size this small,
    so it must be for a previous window size, ie: 1x1 for a window that is now 360x380.
    """
    min_ratio = min(num / den for num, den in options)
    (ww, wh), (rw, rh) = window_size, render_size
    return rw < ww * min_ratio or rh < wh * min_ratio
