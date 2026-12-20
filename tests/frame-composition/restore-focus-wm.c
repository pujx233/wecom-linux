#include <X11/Xlib.h>
#include <X11/Xatom.h>
#include <X11/Xutil.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static Atom protocols, take_focus, wm_state, change_state, active, net_state, hidden;
static Window root, helper, minimized;
static Display *display;

static void set_wm_state(Window window, long value)
{
    long data[] = {value, None};
    XChangeProperty(display, window, wm_state, wm_state, 32, PropModeReplace, (unsigned char *)data, 2);
}

static void state(Window window, long value)
{
    set_wm_state(window, value);
    /* An EWMH manager distinguishes minimization from an off-workspace IconicState. */
    if (!hidden) return;
    XChangeProperty(display, window, net_state, XA_ATOM, 32, PropModeReplace,
                    (unsigned char *)&hidden, value == IconicState ? 1 : 0);
}

static void focus(Window window, Time time)
{
    XEvent event = {0};
    event.xclient.type = ClientMessage;
    event.xclient.window = window;
    event.xclient.message_type = protocols;
    event.xclient.format = 32;
    event.xclient.data.l[0] = take_focus;
    event.xclient.data.l[1] = time;
    XSendEvent(display, window, False, NoEventMask, &event);
    XChangeProperty(display, root, active, XA_WINDOW, 32, PropModeReplace, (unsigned char *)&window, 1);
}

int main(void)
{
    XEvent event;
    Atom supported, check, states[3];
    Window manager;
    int host_restore = !!getenv("WECOM_QA_HOST_RESTORE"), iconifies = 0;

    display = XOpenDisplay(NULL);
    if (!display) return 2;
    root = DefaultRootWindow(display);
    protocols = XInternAtom(display, "WM_PROTOCOLS", False);
    take_focus = XInternAtom(display, "WM_TAKE_FOCUS", False);
    wm_state = XInternAtom(display, "WM_STATE", False);
    change_state = XInternAtom(display, "WM_CHANGE_STATE", False);
    active = XInternAtom(display, "_NET_ACTIVE_WINDOW", False);
    net_state = XInternAtom(display, "_NET_WM_STATE", False);
    if (!getenv("WECOM_QA_NO_HIDDEN")) hidden = XInternAtom(display, "_NET_WM_STATE_HIDDEN", False);
    supported = XInternAtom(display, "_NET_SUPPORTED", False);
    check = XInternAtom(display, "_NET_SUPPORTING_WM_CHECK", False);
    manager = XCreateSimpleWindow(display, root, 0, 0, 1, 1, 0, 0, 0);
    states[0] = active; states[1] = net_state; states[2] = hidden;
    XChangeProperty(display, root, supported, XA_ATOM, 32, PropModeReplace, (unsigned char *)states, hidden ? 3 : 2);
    XChangeProperty(display, root, check, XA_WINDOW, 32, PropModeReplace, (unsigned char *)&manager, 1);
    XChangeProperty(display, manager, check, XA_WINDOW, 32, PropModeReplace, (unsigned char *)&manager, 1);
    XSelectInput(display, root, SubstructureRedirectMask | SubstructureNotifyMask);
    XSync(display, False);
    puts("ready"); fflush(stdout);
    for (;;)
    {
        XNextEvent(display, &event);
        if (event.type == MapRequest)
        {
            Window window = event.xmaprequest.window;
            char *name = NULL;
            if (XFetchName(display, window, &name) && name)
            {
                if (!strcmp(name, "restore focus helper")) helper = window;
                XFree(name);
            }
            XMapWindow(display, window);
            state(window, NormalState);
            focus(window, CurrentTime);
        }
        else if (event.type == ConfigureRequest)
        {
            XConfigureRequestEvent *request = &event.xconfigurerequest;
            XWindowChanges changes = {.x = request->x, .y = request->y, .width = request->width,
                .height = request->height, .border_width = request->border_width,
                .sibling = request->above, .stack_mode = request->detail};
            XConfigureWindow(display, request->window, request->value_mask, &changes);
        }
        else if (event.type == ClientMessage && event.xclient.message_type == change_state &&
                 event.xclient.data.l[0] == IconicState)
        {
            minimized = event.xclient.window;
            if (!helper) return 3;
            if (host_restore)
            {
                if (++iconifies > 1)
                {
                    fprintf(stderr, "Unexpected WM_CHANGE_STATE during host restore\n");
                    return 4;
                }
                XUnmapWindow(display, minimized);
            }
            /* A stale request received while minimizing must not steal focus back. */
            focus(minimized, CurrentTime);
            state(minimized, IconicState);
            focus(helper, CurrentTime);
        }
        else if (event.type == ClientMessage && event.xclient.message_type == active)
        {
            Window window = event.xclient.window;
            if (window == minimized)
            {
                if (host_restore)
                {
                    /* A taskbar activation can clear HIDDEN before MapNotify and WM_STATE. */
                    XEvent notify;
                    XSelectInput(display, window, PropertyChangeMask);
                    XChangeProperty(display, window, net_state, XA_ATOM, 32, PropModeReplace, NULL, 0);
                    XMapWindow(display, window);
                    set_wm_state(window, NormalState);
                    /* A taskbar activation carries a server timestamp newer than the helper's. */
                    XWindowEvent(display, window, PropertyChangeMask, &notify);
                    XSelectInput(display, window, NoEventMask);
                    focus(window, notify.xproperty.time);
                    puts("restore-hidden-before-state");
                }
                else
                {
                    /* Global-active WMs send TAKE_FOCUS before the restore state acknowledgement. */
                    focus(window, CurrentTime);
                    state(window, NormalState);
                    puts("restore-focus-before-state");
                }
                minimized = None;
                fflush(stdout);
            }
        }
        XFlush(display);
    }
}
