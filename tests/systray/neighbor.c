/* Add another XEmbed icon until the test closes stdin. */
#include <stdio.h>
#include <X11/Xlib.h>
#include <X11/Xutil.h>

int main(void)
{
    Display *display = XOpenDisplay(NULL);
    XClassHint hint = {"neighbor", "TrayNeighbor"};
    unsigned long info[] = {0, 1}; /* XEMBED_MAPPED */
    XEvent event = {0};
    Window manager, plug;
    Atom atom;

    if (!display) return 1;
    atom = XInternAtom(display, "_NET_SYSTEM_TRAY_S0", False);
    if (!(manager = XGetSelectionOwner(display, atom))) return 1;
    plug = XCreateSimpleWindow(display, DefaultRootWindow(display), 0, 0, 1, 1, 0, 0, 0x00cc00);
    XSetClassHint(display, plug, &hint);
    atom = XInternAtom(display, "_XEMBED_INFO", False);
    XChangeProperty(display, plug, atom, atom, 32, PropModeReplace, (unsigned char *)info, 2);
    event.xclient.type = ClientMessage;
    event.xclient.window = manager;
    event.xclient.message_type = XInternAtom(display, "_NET_SYSTEM_TRAY_OPCODE", False);
    event.xclient.format = 32;
    event.xclient.data.l[2] = plug; /* SYSTEM_TRAY_REQUEST_DOCK */
    XSendEvent(display, manager, False, NoEventMask, &event);
    XFlush(display);
    getchar();
    XCloseDisplay(display);
    return 0;
}
