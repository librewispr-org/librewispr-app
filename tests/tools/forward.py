"""A window of another program, in front. macOS and Windows leave the keyboard with whoever has it when one program starts another, so the words of a test went to a third one."""
import sys


def bring(desktop, program, title, pump, seconds=25) -> bool:
    """program: what Popen gave back. title: a piece of the window's, which can't be asked for on macOS. A program that starts another one for its window is only known by that. pump(seconds, until) lets the app go on meanwhile."""
    def there() -> bool:
        front = desktop.focused() or {}
        return front.get("pid") == program.pid or sys.platform != "darwin" and bool(title) and title in front.get("title", "")

    def ask() -> bool:
        if there():
            return True
        if sys.platform == "darwin":
            import AppKit
            import ApplicationServices as AX
            if app := AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(program.pid):
                app.activateWithOptions_(2)  # also over others. Since macOS 14 only if the one in front agrees
            AX.AXUIElementSetAttributeValue(AX.AXUIElementCreateApplication(program.pid), "AXFrontmost", True)  # and this with the permission that pressing keys needs anyway
        elif sys.platform == "win32" and (found := next((w["id"] for w in desktop.windows() if title in w["title"]), 0)):
            desktop.to_front(found)
        return pump(0.5, there)
    return pump(seconds, ask)
