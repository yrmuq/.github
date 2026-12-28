"""Ask the application to quit normally even on Xvfb without a window manager."""
import ctypes as c
import sys


class ClientMessage(c.Structure):
    _fields_ = [('type', c.c_int), ('serial', c.c_ulong), ('send_event', c.c_int),
                ('display', c.c_void_p), ('window', c.c_ulong), ('message_type', c.c_ulong),
                ('format', c.c_int), ('data', c.c_long * 5)]


x11 = c.CDLL('libX11.so.6')
x11.XOpenDisplay.restype = c.c_void_p
display = c.c_void_p(x11.XOpenDisplay(None))
if not display:
    sys.exit(1)
window = c.c_ulong(int(sys.argv[1], 16))
event = ClientMessage(type=33, display=display, window=window,
                      message_type=x11.XInternAtom(display, b'WM_PROTOCOLS', 0), format=32)
event.data[0] = x11.XInternAtom(display, b'WM_DELETE_WINDOW', 0)
sent = x11.XSendEvent(display, window, 0, c.c_long(0), c.byref(event))
x11.XSync(display, 0)
x11.XCloseDisplay(display)
sys.exit(0 if sent else 1)
