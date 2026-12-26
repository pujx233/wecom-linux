/* A private Xvfb tray manager. Reply to a layout request only when instructed. */
#include <stdio.h>
#include <unistd.h>
#include <X11/Xlib.h>

static Display *display;
static Window root;

struct slot
{
    Window socket, plug;
    int x;
};

static void dock(struct slot *slot, int x)
{
    Atom opcode = XInternAtom(display, "_NET_SYSTEM_TRAY_OPCODE", False);
    XSetWindowAttributes attr = {.override_redirect = True};
    XEvent event;

    alarm(5);
    do XNextEvent(display, &event);
    while (event.type != ClientMessage || event.xclient.message_type != opcode || event.xclient.data.l[1]);
    alarm(0);
    slot->plug = event.xclient.data.l[2];
    slot->x = x;
    slot->socket = XCreateWindow(display, root, x, 10, 16, 16, 0, CopyFromParent, InputOutput,
                                 CopyFromParent, CWOverrideRedirect, &attr);
    XAddToSaveSet(display, slot->plug);
    XReparentWindow(display, slot->plug, slot->socket, 0, 0);
    XResizeWindow(display, slot->plug, 16, 16);
    XMapWindow(display, slot->plug);
    XMapWindow(display, slot->socket);
    XSync(display, False);
}

static void click(const struct slot *slot, unsigned int button)
{
    XEvent event = {.xbutton = {.type = ButtonRelease, .window = slot->plug, .root = root, .button = button,
                               .same_screen = True, .x_root = slot->x, .y_root = 10}};
    XSendEvent(display, slot->plug, False, NoEventMask, &event);
}

static void await_request(const struct slot *slot)
{
    XEvent event;
    alarm(5);
    XWindowEvent(display, slot->socket, StructureNotifyMask, &event);
    if (event.type != ConfigureNotify || !event.xconfigure.send_event) _exit(2);
    alarm(0);
}

int main(void)
{
    struct slot first, second;
    XEvent event = {0};
    Window manager;
    Atom selection;
    int command;

    if (!(display = XOpenDisplay(NULL))) return 1;
    root = DefaultRootWindow(display);
    selection = XInternAtom(display, "_NET_SYSTEM_TRAY_S0", False);
    if (XGetSelectionOwner(display, selection)) return 1;
    manager = XCreateSimpleWindow(display, root, 0, 0, 1, 1, 0, 0, 0);
    XSetSelectionOwner(display, selection, manager, CurrentTime);
    event.xclient.type = ClientMessage;
    event.xclient.window = root;
    event.xclient.message_type = XInternAtom(display, "MANAGER", False);
    event.xclient.format = 32;
    event.xclient.data.l[1] = selection;
    event.xclient.data.l[2] = manager;
    XSendEvent(display, root, False, StructureNotifyMask, &event);
    dock(&first, 100);
    dock(&second, 200);
    while ((command = getchar()) != EOF)
    {
        switch (command)
        {
        case 'b': /* No allocation change. The second icon must still respond. */
            click(&first, Button3);
            click(&first, Button2);
            click(&first, Button3);
            click(&second, Button1);
            await_request(&first);
            break;
        case 'm':
            click(&first, Button3);
            await_request(&first);
            first.x = 300;
            XMoveWindow(display, first.socket, first.x, 10);
            break;
        case 'd':
            click(&first, Button3);
            await_request(&first);
            break;
        case 'r':
            dock(&first, 400);
            click(&second, Button3);
            await_request(&second);
            break;
        default: return 1;
        }
        XFlush(display);
        putchar(command);
        fflush(stdout);
    }
    XCloseDisplay(display);
    return 0;
}
