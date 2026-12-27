/* A WM may acknowledge MAX state before it publishes the allocated geometry. */
#include <X11/Xlib.h>
#include <X11/Xatom.h>
#include <X11/Xutil.h>
#include <X11/extensions/sync.h>
#include <sys/select.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

struct window
{
    Window id;
    Atom states[32];
    int count, normal_x, normal_y, normal_width, normal_height;
};

static Display *display;
static Window root, target;
static Atom net_state, max_horz, max_vert, wm_state, active, protocols, take_focus, sync_counter, ping;
static struct window windows[64];
static int window_count, max_requests, state_requests, config_requests, max_geometry_pending, geometry_ping_ack;
static int release_map;

static int xerror(Display *connection, XErrorEvent *error)
{
    if (error->error_code != BadWindow)
    {
        char text[128];
        XGetErrorText(connection, error->error_code, text, sizeof(text));
        fprintf(stderr, "X11 error %s request %u/%u\n", text, error->request_code, error->minor_code);
        exit(20);
    }
    return 0;
}

static int has_state(const struct window *window, Atom atom)
{
    int i;
    for (i = 0; i < window->count; i++) if (window->states[i] == atom) return 1;
    return 0;
}

static void set_state(struct window *window, Atom atom, int enabled)
{
    int i;
    for (i = 0; i < window->count; i++) if (window->states[i] == atom) break;
    if (enabled && i == window->count)
    {
        if (window->count == 32) exit(21);
        window->states[window->count++] = atom;
    }
    else if (!enabled && i < window->count) window->states[i] = window->states[--window->count];
}

static void save_normal(struct window *window)
{
    XWindowAttributes attrs;
    Window child;

    if (!XGetWindowAttributes(display, window->id, &attrs)) return;
    XTranslateCoordinates(display, window->id, root, 0, 0, &window->normal_x, &window->normal_y, &child);
    window->normal_width = attrs.width;
    window->normal_height = attrs.height;
}

static struct window *lookup(Window id)
{
    struct window *window;
    Atom type;
    int format, i;
    unsigned long count, remaining;
    unsigned char *data = NULL;

    for (i = 0; i < window_count; i++) if (windows[i].id == id) return windows + i;
    if (window_count == 64) exit(22);
    window = windows + window_count++;
    *window = (struct window){.id = id};
    save_normal(window);
    if (!XGetWindowProperty(display, id, net_state, 0, 32, False, XA_ATOM,
                            &type, &format, &count, &remaining, &data) && type == XA_ATOM && format == 32)
    {
        window->count = count;
        memcpy(window->states, data, count * sizeof(Atom));
    }
    if (data) XFree(data);
    return window;
}

static void handle(XEvent *event)
{
    if (event->type == DestroyNotify)
    {
        int i;
        for (i = 0; i < window_count; i++)
        {
            if (windows[i].id != event->xdestroywindow.window) continue;
            windows[i] = windows[--window_count];
            break;
        }
    }
    else if (event->type == MapRequest)
    {
        Window id = event->xmaprequest.window;
        long state[] = {NormalState, None};
        XEvent focus = {0};

        lookup(id);
        XMapWindow(display, id);
        XChangeProperty(display, id, wm_state, wm_state, 32, PropModeReplace, (unsigned char *)state, 2);
        XChangeProperty(display, root, active, XA_WINDOW, 32, PropModeReplace, (unsigned char *)&id, 1);
        focus.xclient.type = ClientMessage;
        focus.xclient.window = id;
        focus.xclient.message_type = protocols;
        focus.xclient.format = 32;
        focus.xclient.data.l[0] = take_focus;
        focus.xclient.data.l[1] = CurrentTime;
        XSendEvent(display, id, False, NoEventMask, &focus);
    }
    else if (event->type == ConfigureRequest)
    {
        XConfigureRequestEvent *request = &event->xconfigurerequest;
        XWindowChanges changes = {.x = request->x, .y = request->y, .width = request->width,
            .height = request->height, .border_width = request->border_width,
            .sibling = request->above, .stack_mode = request->detail};
        struct window *window = lookup(request->window);

        if (request->window == target && (request->value_mask & (CWX | CWY | CWWidth | CWHeight)))
            config_requests++;
        XConfigureWindow(display, request->window, request->value_mask, &changes);
        if (!has_state(window, max_vert)) save_normal(window);
    }
    else if (event->type == ClientMessage && event->xclient.message_type == protocols &&
             event->xclient.data.l[0] == (long)ping && event->xclient.data.l[1] == 1 &&
             event->xclient.data.l[2] == (long)target)
        geometry_ping_ack = 1;
    else if (event->type == ClientMessage && event->xclient.message_type == net_state)
    {
        XClientMessageEvent *request = &event->xclient;
        struct window *window = lookup(request->window);
        int was_maximized = has_state(window, max_vert), i;

        if (request->window == target)
        {
            state_requests++;
            if (request->data.l[0] == 1 && (request->data.l[1] == (long)max_vert ||
                request->data.l[1] == (long)max_horz || request->data.l[2] == (long)max_vert ||
                request->data.l[2] == (long)max_horz)) max_requests++;
        }
        for (i = 1; i <= 2; i++)
        {
            Atom atom = request->data.l[i];
            if (atom) set_state(window, atom, request->data.l[0] == 2 ? !has_state(window, atom) : request->data.l[0]);
        }
        if (!was_maximized && has_state(window, max_vert))
        {
            save_normal(window);
            max_geometry_pending = 1;
        }
        else if (was_maximized && !has_state(window, max_vert))
            XMoveResizeWindow(display, window->id, window->normal_x, window->normal_y,
                              window->normal_width, window->normal_height);
        XChangeProperty(display, window->id, net_state, XA_ATOM, 32, PropModeReplace,
                        (unsigned char *)window->states, window->count);
    }
    XFlush(display);
}

/* Keep MapRequest queued until Win32 has already requested maximization. */
static Bool dispatchable(Display *connection, XEvent *event, XPointer arg)
{
    (void)connection;
    (void)arg;
    return event->type != MapRequest || release_map;
}

static void drain(void)
{
    XEvent event;
    XSync(display, False);
    while (XCheckIfEvent(display, &event, dispatchable, NULL)) handle(&event);
    XSync(display, False);
}

static unsigned long frame_opacity(void)
{
    Atom type;
    int format;
    unsigned long count, remaining, opacity = 0xffffffff;
    unsigned char *data = NULL;
    Atom property = XInternAtom(display, "_NET_WM_WINDOW_OPACITY", False);

    if (XGetWindowProperty(display, target, property, 0, 1, False, XA_CARDINAL,
                           &type, &format, &count, &remaining, &data)) exit(28);
    if (type != None)
    {
        if (type != XA_CARDINAL || format != 32 || count != 1) exit(29);
        opacity = *(unsigned long *)data & 0xffffffff;
    }
    if (data) XFree(data);
    return opacity;
}

static unsigned long long frame_counter(void)
{
    Atom type;
    int format;
    unsigned long count, remaining;
    unsigned char *data = NULL;
    XSyncValue value;
    unsigned long long result;

    if (XGetWindowProperty(display, target, sync_counter, 0, 2, False, XA_CARDINAL,
                           &type, &format, &count, &remaining, &data) ||
        type != XA_CARDINAL || format != 32 || count != 2) exit(26);
    if (!XSyncQueryCounter(display, ((unsigned long *)data)[1], &value)) exit(27);
    result = ((unsigned long long)(unsigned int)XSyncValueHigh32(value) << 32) | XSyncValueLow32(value);
    XFree(data);
    return result;
}

static int command(char *line)
{
    struct window *window;
    XWindowAttributes attrs;
    Window child;
    int x, y;

    line[strcspn(line, "\r\n")] = 0;
    drain();
    if (!strcmp(line, "quit")) return 0;
    if (!strncmp(line, "target ", 7))
    {
        target = strtoul(line + 7, NULL, 0);
        save_normal(lookup(target));
        max_requests = state_requests = config_requests = 0;
        geometry_ping_ack = 0;
    }
    else if (!strcmp(line, "release-map"))
    {
        release_map = 1;
        drain();
    }
    else if (!strcmp(line, "intermediate-geometry"))
        XMoveResizeWindow(display, target, 0, 0, 1592, 952);
    else if (!strcmp(line, "max-geometry"))
    {
        XEvent event = {0};

        XMoveResizeWindow(display, target, 0, 0, 1600, 960);
        max_geometry_pending = 0;
        /* The pong fences processing of the preceding native ConfigureNotify on Wine's X connection. */
        event.xclient.type = ClientMessage;
        event.xclient.window = target;
        event.xclient.message_type = protocols;
        event.xclient.format = 32;
        event.xclient.data.l[0] = ping;
        event.xclient.data.l[1] = 1;
        event.xclient.data.l[2] = target;
        XSendEvent(display, target, False, NoEventMask, &event);
    }
    else if (strcmp(line, "stats")) exit(23);
    XSync(display, False);
    if (!target) exit(24);
    window = lookup(target);
    if (!XGetWindowAttributes(display, target, &attrs)) exit(25);
    XTranslateCoordinates(display, target, root, 0, 0, &x, &y, &child);
    printf("{\"command\":\"%s\",\"rect\":[%d,%d,%d,%d],\"maximized\":%d,"
           "\"mapped\":%d,\"opacity\":%lu,"
           "\"max_requests\":%d,\"state_requests\":%d,\"config_requests\":%d,"
           "\"max_geometry_pending\":%d,\"geometry_ping_ack\":%d,\"frame_counter\":%llu}\n",
           line, x, y, x + attrs.width, y + attrs.height, has_state(window, max_vert),
           attrs.map_state == IsViewable, frame_opacity(),
           max_requests, state_requests, config_requests, max_geometry_pending, geometry_ping_ack, frame_counter());
    fflush(stdout);
    return 1;
}

int main(void)
{
    Atom supported, check, workarea, atoms[10];
    Window manager;
    unsigned long area[] = {0, 0, 1600, 960};
    const char *names[] = {"_NET_WM_STATE", "_NET_WM_STATE_MAXIMIZED_HORZ", "_NET_WM_STATE_MAXIMIZED_VERT",
        "_NET_WM_STATE_FULLSCREEN", "_NET_WM_STATE_ABOVE", "_NET_WM_STATE_SKIP_TASKBAR",
        "_NET_WM_STATE_SKIP_PAGER", "_KDE_NET_WM_STATE_SKIP_SWITCHER", "_NET_ACTIVE_WINDOW", "_NET_WM_FRAME_DRAWN"};
    unsigned int i;

    display = XOpenDisplay(NULL);
    if (!display) return 2;
    XSetErrorHandler(xerror);
    root = DefaultRootWindow(display);
    for (i = 0; i < sizeof(names) / sizeof(*names); i++) atoms[i] = XInternAtom(display, names[i], False);
    net_state = atoms[0]; max_horz = atoms[1]; max_vert = atoms[2]; active = atoms[8];
    wm_state = XInternAtom(display, "WM_STATE", False);
    protocols = XInternAtom(display, "WM_PROTOCOLS", False);
    take_focus = XInternAtom(display, "WM_TAKE_FOCUS", False);
    sync_counter = XInternAtom(display, "_NET_WM_SYNC_REQUEST_COUNTER", False);
    ping = XInternAtom(display, "_NET_WM_PING", False);
    supported = XInternAtom(display, "_NET_SUPPORTED", False);
    check = XInternAtom(display, "_NET_SUPPORTING_WM_CHECK", False);
    workarea = XInternAtom(display, "_NET_WORKAREA", False);
    manager = XCreateSimpleWindow(display, root, 0, 0, 1, 1, 0, 0, 0);
    XChangeProperty(display, root, supported, XA_ATOM, 32, PropModeReplace,
                    (unsigned char *)atoms, sizeof(names) / sizeof(*names));
    XChangeProperty(display, root, check, XA_WINDOW, 32, PropModeReplace, (unsigned char *)&manager, 1);
    XChangeProperty(display, manager, check, XA_WINDOW, 32, PropModeReplace, (unsigned char *)&manager, 1);
    XChangeProperty(display, root, workarea, XA_CARDINAL, 32, PropModeReplace, (unsigned char *)area, 4);
    XSelectInput(display, root, SubstructureRedirectMask | SubstructureNotifyMask);
    XSync(display, False);
    setvbuf(stdin, NULL, _IONBF, 0);
    puts("ready"); fflush(stdout);
    for (;;)
    {
        fd_set reads;
        char line[64];
        int fd = ConnectionNumber(display);

        drain();
        FD_ZERO(&reads);
        FD_SET(fd, &reads);
        FD_SET(STDIN_FILENO, &reads);
        if (select(fd + 1, &reads, NULL, NULL, NULL) < 0) return 3;
        if (FD_ISSET(STDIN_FILENO, &reads))
            if (!fgets(line, sizeof(line), stdin) || !command(line)) break;
    }
    XCloseDisplay(display);
    return 0;
}
