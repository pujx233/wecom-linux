"""Inspect native X11 input and activate fixture windows on their private display."""
import ctypes as C
import os
from contextlib import contextmanager


class Rectangle(C.Structure):
    _fields_ = [('x', C.c_short), ('y', C.c_short), ('width', C.c_ushort), ('height', C.c_ushort)]


x = C.CDLL('libX11.so.6')
shape = C.CDLL('libXext.so.6')
x.XOpenDisplay.argtypes = [C.c_char_p]
x.XOpenDisplay.restype = C.c_void_p
x.XCloseDisplay.argtypes = [C.c_void_p]
x.XFree.argtypes = [C.c_void_p]
x.XDefaultRootWindow.argtypes = [C.c_void_p]
x.XDefaultRootWindow.restype = C.c_ulong
x.XQueryPointer.argtypes = [C.c_void_p, C.c_ulong] + [C.c_void_p] * 7
x.XQueryTree.argtypes = [C.c_void_p, C.c_ulong, C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p]
shape.XShapeGetRectangles.argtypes = [C.c_void_p, C.c_ulong, C.c_int, C.c_void_p, C.c_void_p]
shape.XShapeGetRectangles.restype = C.POINTER(Rectangle)


@contextmanager
def connection(env):
    saved = os.environ.get('XAUTHORITY')
    os.environ['XAUTHORITY'] = env['XAUTHORITY']
    try:
        display = x.XOpenDisplay(env['DISPLAY'].encode())
    finally:
        if saved is None:
            os.environ.pop('XAUTHORITY')
        else:
            os.environ['XAUTHORITY'] = saved
    assert display
    try:
        yield display
    finally:
        x.XCloseDisplay(display)


def input_region(env, window):
    with connection(env) as display:
        count, ordering = C.c_int(), C.c_int()
        rectangles = shape.XShapeGetRectangles(display, window, 2, C.byref(count), C.byref(ordering))
        result = [[r.x, r.y, r.width, r.height] for r in rectangles[:count.value]]
        x.XFree(rectangles)
        return result


def child_windows(env, window):
    with connection(env) as display:
        root, parent, count = C.c_ulong(), C.c_ulong(), C.c_uint()
        children = C.POINTER(C.c_ulong)()
        assert x.XQueryTree(display, window, C.byref(root), C.byref(parent), C.byref(children), C.byref(count))
        result = list(children[:count.value])
        x.XFree(children)
        return result


def pointer_target(env):
    with connection(env) as display:
        root, child = C.c_ulong(), C.c_ulong()
        rx, ry, wx, wy, mask = C.c_int(), C.c_int(), C.c_int(), C.c_int(), C.c_uint()
        assert x.XQueryPointer(display, x.XDefaultRootWindow(display), C.byref(root), C.byref(child),
                               C.byref(rx), C.byref(ry), C.byref(wx), C.byref(wy), C.byref(mask))
        return {'point': [rx.value, ry.value], 'native_target': child.value}


def activate_window(env, window):
    class ClientMessage(C.Structure):
        _fields_ = [('type', C.c_int), ('serial', C.c_ulong), ('send_event', C.c_int),
                    ('display', C.c_void_p), ('window', C.c_ulong), ('message_type', C.c_ulong),
                    ('format', C.c_int), ('data', C.c_long * 5)]

    class Event(C.Union):
        _fields_ = [('client', ClientMessage), ('padding', C.c_long * 24)]

    x.XInternAtom.argtypes = [C.c_void_p, C.c_char_p, C.c_int]
    x.XInternAtom.restype = C.c_ulong
    x.XSendEvent.argtypes = [C.c_void_p, C.c_ulong, C.c_int, C.c_long, C.POINTER(Event)]
    x.XSync.argtypes = [C.c_void_p, C.c_int]
    with connection(env) as display:
        event = Event()
        event.client = ClientMessage(33, 0, True, display, window,
                                     x.XInternAtom(display, b'_NET_ACTIVE_WINDOW', False), 32,
                                     (C.c_long * 5)(2, 0, 0, 0, 0))
        assert x.XSendEvent(display, x.XDefaultRootWindow(display), False,
                            (1 << 19) | (1 << 20), C.byref(event))
        x.XSync(display, False)
