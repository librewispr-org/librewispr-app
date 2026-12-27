"""For the tools that need another keyboard layout on a Mac."""
import ctypes

from sotto.desktop import macos


def choose(name):
    """Choose a keyboard layout, by the last part of its name. False if this Mac doesn't have it. It takes a moment."""
    c, p = macos._load()[0], ctypes.c_void_p
    c.CFStringCreateWithCString.restype, c.CFStringCreateWithCString.argtypes = p, [p, ctypes.c_char_p, ctypes.c_uint32]
    c.CFDictionaryCreate.restype, c.CFDictionaryCreate.argtypes = p, [p, ctypes.POINTER(p), ctypes.POINTER(p), ctypes.c_long, p, p]
    c.TISCreateInputSourceList.restype, c.TISCreateInputSourceList.argtypes = p, [p, ctypes.c_ubyte]
    c.CFArrayGetCount.restype, c.CFArrayGetCount.argtypes = ctypes.c_long, [p]
    c.CFArrayGetValueAtIndex.restype, c.CFArrayGetValueAtIndex.argtypes = p, [p, ctypes.c_long]
    c.TISEnableInputSource.argtypes = c.TISSelectInputSource.argtypes = [p]
    key, value = p.in_dll(c, "kTISPropertyInputSourceID"), p(c.CFStringCreateWithCString(None, f"com.apple.keylayout.{name}".encode(), 0x08000100))
    found = c.TISCreateInputSourceList(c.CFDictionaryCreate(None, ctypes.byref(key), ctypes.byref(value), 1, ctypes.addressof(ctypes.c_char.in_dll(c, "kCFTypeDictionaryKeyCallBacks")), ctypes.addressof(ctypes.c_char.in_dll(c, "kCFTypeDictionaryValueCallBacks"))), 1)
    if not found or not c.CFArrayGetCount(found):
        return False
    source = c.CFArrayGetValueAtIndex(found, 0)
    return not c.TISEnableInputSource(source) and not c.TISSelectInputSource(source)
