"""Drivers: browser (CDP/Playwright), desktop (UIA), image (template matching)."""

from elementrpa.drivers.browser import BrowserCollection, BrowserDriver, BrowserHandle
from elementrpa.drivers.desktop import ControlNode, DesktopDriver, WindowInfo
from elementrpa.drivers.image import ImageDriver, ImageHandle

__all__ = [
    "BrowserCollection",
    "BrowserDriver",
    "BrowserHandle",
    "ControlNode",
    "DesktopDriver",
    "ImageDriver",
    "ImageHandle",
    "WindowInfo",
]
