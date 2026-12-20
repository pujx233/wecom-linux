"""Wait for the Win32 owner and the X11 focus to agree in the private test display."""
import ctypes
import os
import time
from unittest.mock import patch


def await_focus(env, app, response, command):
    xlib = ctypes.CDLL('libX11.so.6')
    xlib.XOpenDisplay.restype = ctypes.c_void_p
    xlib.XGetInputFocus.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int)]
    xlib.XCloseDisplay.argtypes = [ctypes.c_void_p]
    with patch.dict(os.environ, XAUTHORITY=env['XAUTHORITY']):
        display = xlib.XOpenDisplay(env['DISPLAY'].encode())
    assert display
    try:
        focus, revert = ctypes.c_ulong(), ctypes.c_int()
        # Wait for the WM to finish the previous activation before sampling
        # the menu. A Win32 foreground change can precede the X focus event.
        end = time.monotonic() + 2
        samples = 0
        while True:
            app.stdin.write(command)
            state = response()
            xlib.XGetInputFocus(display, ctypes.byref(focus), ctypes.byref(revert))
            # A framed top-level may focus its client or the outer frame.
            # The menu must hold focus itself.
            match = focus.value and focus.value in (state['xid'], state.get('whole'))
            samples = samples + 1 if match else 0
            if samples == 5:
                return state, focus.value
            if time.monotonic() >= end:
                raise TimeoutError(f'Unstable X focus after {samples} samples: {state}, focus={focus.value}')
            time.sleep(0.03)
    finally:
        xlib.XCloseDisplay(display)
