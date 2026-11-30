"""Browser-extension channel (path B): local bridge + HTTP client + driver.

``bridge`` is the replaceable transport half (HTTP polling today, Native
Messaging in PROD-02). ``client`` speaks to it; ``elementrpa.drivers.extension``
turns library targets into commands.
"""

from __future__ import annotations

from elementrpa.extension.bridge import (
    DEFAULT_PORT,
    DEFAULT_TOKEN,
    Bridge,
    BridgeError,
    BridgeTimeout,
)

__all__ = [
    "DEFAULT_PORT",
    "DEFAULT_TOKEN",
    "Bridge",
    "BridgeError",
    "BridgeTimeout",
]
