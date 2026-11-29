"""Dev utility: capture a top-level window to BMP via PrintWindow (no deps).

    python poc/capture_bmp.py "窗口标题" out.bmp
"""

from __future__ import annotations

import ctypes
import struct
import sys
from ctypes import wintypes

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


def capture(title: str, out_path: str) -> int:
    user32.FindWindowW.restype = wintypes.HWND
    hwnd = user32.FindWindowW(None, title)
    if not hwnd:
        print(f"window not found: {title!r}")
        return 1

    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    width = rect.right - rect.left
    height = rect.bottom - rect.top
    if width <= 0 or height <= 0:
        print(f"invalid window size: {width}x{height}")
        return 1

    hdc_window = user32.GetWindowDC(hwnd)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_window)
    hbitmap = gdi32.CreateCompatibleBitmap(hdc_window, width, height)
    gdi32.SelectObject(hdc_mem, hbitmap)
    user32.PrintWindow(hwnd, hdc_mem, 2)  # PW_RENDERFULLCONTENT

    header = BITMAPINFOHEADER()
    header.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    header.biWidth = width
    header.biHeight = -height  # top-down
    header.biPlanes = 1
    header.biBitCount = 32
    header.biCompression = 0

    buffer = ctypes.create_string_buffer(width * height * 4)
    gdi32.GetDIBits(hdc_mem, hbitmap, 0, height, buffer, ctypes.byref(header), 0)

    # Build a 24-bit bottom-up BMP straight from the BGRA buffer.
    row_size = (width * 3 + 3) & ~3
    view = memoryview(buffer).cast("B")
    pixels = bytearray(row_size * height)
    for y in range(height):
        src = y * width * 4
        dst = (height - 1 - y) * row_size
        pixels[dst : dst + width * 3 : 3] = view[src : src + width * 4 : 4]
        pixels[dst + 1 : dst + width * 3 : 3] = view[src + 1 : src + width * 4 : 4]
        pixels[dst + 2 : dst + width * 3 : 3] = view[src + 2 : src + width * 4 : 4]

    file_size = 14 + 40 + len(pixels)
    with open(out_path, "wb") as handle:
        handle.write(b"BM")
        handle.write(struct.pack("<IHHI", file_size, 0, 0, 54))
        handle.write(
            struct.pack("<IiiHHIIiiII", 40, width, height, 1, 24, 0, len(pixels), 2835, 2835, 0, 0)
        )
        handle.write(bytes(pixels))

    gdi32.DeleteObject(hbitmap)
    gdi32.DeleteDC(hdc_mem)
    user32.ReleaseDC(hwnd, hdc_window)
    print(f"captured {width}x{height} -> {out_path}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 3:
        raise SystemExit("usage: capture_bmp.py <title> <out.bmp>")
    raise SystemExit(capture(sys.argv[1], sys.argv[2]))
