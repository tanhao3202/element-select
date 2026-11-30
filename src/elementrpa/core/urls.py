"""URL scope helpers shared by both browser channels (DESIGN.md §19.2).

The CDP driver and the extension driver must agree on what "this target belongs
to this page" means — otherwise the same element passes the guard on one channel
and is refused on the other.
"""

from __future__ import annotations

import re


def glob_to_regex(pattern: str) -> str:
    """Translate a shell-style glob into a JS-compatible anchored regex.

    ``fnmatch.translate`` is not used because it emits ``\\Z``, which
    JavaScript regex engines do not understand (Playwright compiles Python
    patterns in the page context).

    Args:
        pattern: Glob such as ``SO-*-003`` (``*`` any run, ``?`` one char).

    Returns:
        An anchored regular expression string.
    """
    parts: list[str] = []
    for char in pattern:
        if char == "*":
            parts.append(".*")
        elif char == "?":
            parts.append(".")
        else:
            parts.append(re.escape(char))
    return "^" + "".join(parts) + "$"


def url_matches(pattern: str, url: str) -> bool:
    """Return whether ``url`` falls inside the scope recorded by the picker.

    ``*`` / ``?`` in the pattern are treated as globs; otherwise the comparison
    is exact on ``scheme://host/path`` and also accepts deeper paths below it
    (``…/orders`` covers ``…/orders/42?tab=1``).

    Args:
        pattern: ``context.url_pattern`` value.
        url: The active page URL.

    Returns:
        True when the page is inside the target's scope.
    """
    if "*" in pattern or "?" in pattern:
        return re.fullmatch(glob_to_regex(pattern), url) is not None
    base = url.split("#", 1)[0].split("?", 1)[0]
    expected = pattern.rstrip("/")
    return base == expected or base.startswith(expected + "/")
