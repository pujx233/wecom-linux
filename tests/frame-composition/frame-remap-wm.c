#include <X11/Xlib.h>
#include <X11/Xatom.h>
#include <X11/Xutil.h>
#include <sys/select.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

struct window
{
    Window id, container;
    int managed, maximized, maps, withdrawals, configs, requests;
    int normal_x, normal_y, normal_width, normal_height;
    int withdrawn_x, withdrawn_y;
    int withdrawn_from_x, withdrawn_from_y;
    int first_map_x, first_map_y, withdraw_configs;
    int mapping_held, held_count, held_origin_x, held_origin_y;
    struct { unsigned long mask; int x, y, width, height; } held_requests[64];
};

static Display *display;
static Window root, target, body;
static Atom net_state, max_horz, max_vert, wm_state, extents, request_extents, gtk_extents;
static Atom wm_protocols, ping_atom;
static struct window windows[64];
static unsigned int window_count;
static int hold_next_map;
static unsigned long ping_sent, ping_reply;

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

static int geometry(Window id, int *x, int *y, int *width, int *height)
{
    XWindowAttributes attrs;
    Window child;

    if (!XGetWindowAttributes(display, id, &attrs)) return 0;
    XTranslateCoordinates(display, id, root, 0, 0, x, y, &child);
    *width = attrs.width;
    *height = attrs.height;
    return 1;
}

static struct window *lookup(Window id)
{
    struct window *window;
    unsigned int i;

    for (i = 0; i < window_count; i++) if (windows[i].id == id) return windows + i;
    if (window_count == 64) exit(21);
    window = windows + window_count++;
    *window = (struct window){.id = id};
    geometry(id, &window->normal_x, &window->normal_y, &window->normal_width, &window->normal_height);
    XSelectInput(display, id, StructureNotifyMask);
    return window;
}

static void publish_extents(Window id)
{
    unsigned long values[] = {0, 0, 0, 0};

    XChangeProperty(display, id, extents, XA_CARDINAL, 32, PropModeReplace, (unsigned char *)values, 4);
}

static void read_gtk_extents(Window id, unsigned long values[4])
{
    Atom type;
    int format;
    unsigned long count, remaining;
    unsigned char *data = NULL;

    memset(values, 0, sizeof(*values) * 4);
    if (!XGetWindowProperty(display, id, gtk_extents, 0, 4, False, XA_CARDINAL,
                            &type, &format, &count, &remaining, &data) &&
        type == XA_CARDINAL && format == 32 && count == 4)
        memcpy(values, data, sizeof(*values) * 4);
    if (data) XFree(data);
}

static void configure_reply(struct window *window)
{
    XEvent event = {0};
    int x, y, width, height;

    geometry(window->id, &x, &y, &width, &height);
    event.xconfigure = (XConfigureEvent){.type = ConfigureNotify, .display = display,
        .event = window->id, .window = window->id, .x = x, .y = y, .width = width, .height = height};
    XSendEvent(display, window->id, False, StructureNotifyMask, &event);
    window->configs++;
}

static void place(struct window *window, int x, int y, int width, int height)
{
    if (window->managed)
    {
        XMoveResizeWindow(display, window->container, x, y, width, height);
        XMoveResizeWindow(display, window->id, 0, 0, width, height);
        /* WM_STATE can be held while ConfigureRequest keeps its own acknowledgement. */
        configure_reply(window);
    }
    else XMoveResizeWindow(display, window->id, x, y, width, height);
}

static void maximize(struct window *window)
{
    unsigned long ext[4];

    read_gtk_extents(window->id, ext);
    place(window, -(int)ext[0], -(int)ext[2], 1600 + ext[0] + ext[1], 960 + ext[2] + ext[3]);
}

static void map(struct window *window)
{
    XSetWindowAttributes attrs = {.override_redirect = True};
    long state[] = {NormalState, None};
    int x, y, width, height;

    geometry(window->id, &x, &y, &width, &height);
    window->mapping_held = hold_next_map;
    hold_next_map = 0;
    if (!window->maps)
    {
        window->first_map_x = x;
        window->first_map_y = y;
    }
    if (!window->container)
    {
        window->container = XCreateWindow(display, root, x, y,
            width, height, 0, CopyFromParent, InputOutput, CopyFromParent,
            CWOverrideRedirect, &attrs);
        XSelectInput(display, window->container, SubstructureRedirectMask | SubstructureNotifyMask);
    }
    XMoveResizeWindow(display, window->container,
        window->mapping_held ? 0 : x, window->mapping_held ? 0 : y, width, height);
    XReparentWindow(display, window->id, window->container, 0, 0);
    window->managed = 1;
    publish_extents(window->id);
    if (window->maximized) maximize(window);
    XMapWindow(display, window->id);
    XMapWindow(display, window->container);
    if (window->mapping_held)
        geometry(window->id, &window->held_origin_x, &window->held_origin_y, &width, &height);
    if (!window->mapping_held)
    {
        XChangeProperty(display, window->id, wm_state, wm_state, 32, PropModeReplace, (unsigned char *)state, 2);
        configure_reply(window);
    }
    window->maps++;
}

static void withdraw(struct window *window)
{
    int x, y, width, height;
    unsigned long values[4];

    geometry(window->id, &x, &y, &width, &height);
    read_gtk_extents(window->id, values);
    XDeleteProperty(display, window->id, wm_state);
    /* ReparentNotify carries the changed root position; no ConfigureNotify is sent while withdrawn. */
    XReparentWindow(display, window->id, root, x + values[0], y + values[2]);
    XUnmapWindow(display, window->container);
    window->managed = 0;
    window->withdrawals++;
    window->withdrawn_from_x = x;
    window->withdrawn_from_y = y;
    window->withdrawn_x = x + values[0];
    window->withdrawn_y = y + values[2];
    window->withdraw_configs = window->configs;
}

static void handle(XEvent *event)
{
    struct window *window;

    if (event->type == MapRequest) map(lookup(event->xmaprequest.window));
    else if (event->type == UnmapNotify)
    {
        unsigned int i;
        for (i = 0; i < window_count; i++)
            if (windows[i].id == event->xunmap.window && windows[i].managed) withdraw(windows + i);
    }
    else if (event->type == DestroyNotify)
    {
        unsigned int i;
        for (i = 0; i < window_count; i++)
        {
            if (windows[i].id != event->xdestroywindow.window) continue;
            if (windows[i].container) XDestroyWindow(display, windows[i].container);
            windows[i] = windows[--window_count];
            break;
        }
    }
    else if (event->type == ConfigureRequest)
    {
        XConfigureRequestEvent *request = &event->xconfigurerequest;
        int x, y, width, height;

        window = lookup(request->window);
        window->requests++;
        if (window->mapping_held && (request->value_mask & (CWX | CWY)))
        {
            int index = window->held_count++;
            if (index == 64) exit(26);
            window->held_requests[index].mask = request->value_mask;
            window->held_requests[index].x = request->x;
            window->held_requests[index].y = request->y;
            window->held_requests[index].width = request->width;
            window->held_requests[index].height = request->height;
        }
        geometry(window->id, &x, &y, &width, &height);
        if (request->value_mask & CWX) x = request->x;
        if (request->value_mask & CWY) y = request->y;
        if (request->value_mask & CWWidth) width = request->width;
        if (request->value_mask & CWHeight) height = request->height;
        place(window, x, y, width, height);
        if (!window->maximized)
        {
            window->normal_x = x; window->normal_y = y;
            window->normal_width = width; window->normal_height = height;
        }
    }
    else if (event->type == ClientMessage && event->xclient.message_type == request_extents)
        publish_extents(event->xclient.window);
    else if (event->type == ClientMessage && event->xclient.message_type == wm_protocols &&
             event->xclient.window == root && event->xclient.data.l[0] == (long)ping_atom)
        ping_reply = event->xclient.data.l[1];
    else if (event->type == ClientMessage && event->xclient.message_type == net_state)
    {
        XClientMessageEvent *request = &event->xclient;
        Atom states[] = {max_horz, max_vert};
        int enabled, x, y, width, height;

        if (request->data.l[1] != (long)max_horz && request->data.l[1] != (long)max_vert &&
            request->data.l[2] != (long)max_horz && request->data.l[2] != (long)max_vert) return;
        window = lookup(request->window);
        enabled = request->data.l[0] == 2 ? !window->maximized : request->data.l[0] == 1;
        if (enabled && !window->maximized)
        {
            geometry(window->id, &x, &y, &width, &height);
            window->normal_x = x; window->normal_y = y;
            window->normal_width = width; window->normal_height = height;
        }
        window->maximized = enabled;
        XChangeProperty(display, window->id, net_state, XA_ATOM, 32, PropModeReplace,
                        (unsigned char *)states, enabled ? 2 : 0);
        if (enabled) maximize(window);
        else place(window, window->normal_x, window->normal_y, window->normal_width, window->normal_height);
    }
    XFlush(display);
}

static void drain(void)
{
    XEvent event;

    XSync(display, False);
    while (XPending(display))
    {
        XNextEvent(display, &event);
        handle(&event);
    }
    XSync(display, False);
}

static int command(char *line)
{
    struct window *window;
    Window tree_root, parent, *children;
    unsigned int count;
    unsigned long values[4];
    int x, y, width, height, bx, by, bw, bh, move_x, move_y, move_width, move_height, i;

    line[strcspn(line, "\r\n")] = 0;
    drain();
    if (!strcmp(line, "quit")) return 0;
    if (!strcmp(line, "hold-map"))
    {
        hold_next_map = 1;
        target = body = 0;
        puts("{\"command\":\"hold-map\"}"); fflush(stdout);
        return 1;
    }
    if (!strncmp(line, "target ", 7))
    {
        if (sscanf(line, "target %lu %lu", &target, &body) != 2) exit(22);
    }
    else if (!strncmp(line, "host-move ", 10))
    {
        if (sscanf(line, "host-move %d %d %d %d", &move_x, &move_y, &move_width, &move_height) != 4 ||
            move_width <= 0 || move_height <= 0) exit(22);
        place(lookup(target), move_x, move_y, move_width, move_height);
    }
    else if (!strncmp(line, "host-config-pending ", 20))
    {
        if (sscanf(line, "host-config-pending %d %d %d %d", &move_x, &move_y,
                   &move_width, &move_height) != 4 || move_width <= 0 || move_height <= 0) exit(22);
        window = lookup(target);
        place(window, move_x, move_y, move_width, move_height);
    }
    else if (!strcmp(line, "ping"))
    {
        XEvent event = {0};
        event.xclient = (XClientMessageEvent){.type = ClientMessage, .display = display,
            .window = target, .message_type = wm_protocols, .format = 32};
        event.xclient.data.l[0] = ping_atom;
        event.xclient.data.l[1] = ++ping_sent;
        event.xclient.data.l[2] = target;
        XSendEvent(display, target, False, NoEventMask, &event);
        XFlush(display);
    }
    else if (!strcmp(line, "stale-config"))
    {
        XWindowChanges changes = {.stack_mode = Below};
        XConfigureWindow(display, target, CWStackMode, &changes);
        changes.stack_mode = Above;
        XConfigureWindow(display, target, CWStackMode, &changes);
        XSync(display, False);
    }
    else if (!strcmp(line, "release-map"))
    {
        long state[] = {NormalState, None};
        window = lookup(target);
        window->mapping_held = 0;
        XChangeProperty(display, target, wm_state, wm_state, 32, PropModeReplace, (unsigned char *)state, 2);
        configure_reply(window);
    }
    else if (strcmp(line, "stats")) exit(22);
    if (!target || !body) exit(23);
    window = lookup(target);
    read_gtk_extents(target, values);
    if (!geometry(target, &x, &y, &width, &height) || !geometry(body, &bx, &by, &bw, &bh)) exit(24);
    if (!XQueryTree(display, target, &tree_root, &parent, &children, &count)) exit(25);
    if (children) XFree(children);
    printf("{\"command\":\"%s\",\"frame_rect\":[%d,%d,%d,%d],\"body_rect\":[%d,%d,%d,%d],"
           "\"parent\":%lu,\"root\":%lu,\"managed\":%d,\"maximized\":%d,\"maps\":%d,"
           "\"withdrawals\":%d,\"configs\":%d,\"withdrawn_xy\":[%d,%d],"
           "\"gtk_extents\":[%lu,%lu,%lu,%lu],\"withdrawn_from_xy\":[%d,%d],"
           "\"first_map_xy\":[%d,%d],\"withdraw_configs\":%d,\"config_requests\":%d,"
           "\"mapping_held\":%d,\"held_map_origin\":[%d,%d],"
           "\"ping_sent\":%lu,\"ping_reply\":%lu,\"held_requests\":[",
           line, x, y, x + width, y + height, bx, by, bx + bw, by + bh, parent, root,
           window->managed, window->maximized, window->maps, window->withdrawals, window->configs,
           window->withdrawn_x, window->withdrawn_y, values[0], values[1], values[2], values[3],
           window->withdrawn_from_x, window->withdrawn_from_y, window->first_map_x, window->first_map_y,
           window->withdraw_configs, window->requests, window->mapping_held,
           window->held_origin_x, window->held_origin_y, ping_sent, ping_reply);
    for (i = 0; i < window->held_count; i++)
        printf("%s{\"mask\":%lu,\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d}",
            i ? "," : "", window->held_requests[i].mask, window->held_requests[i].x,
            window->held_requests[i].y, window->held_requests[i].width, window->held_requests[i].height);
    puts("]}");
    fflush(stdout);
    return 1;
}

int main(void)
{
    Atom supported, check, workarea, atoms[9];
    Window manager;
    unsigned long area[] = {0, 0, 1600, 960};
    const char *names[] = {"_NET_WM_STATE", "_NET_WM_STATE_MAXIMIZED_HORZ", "_NET_WM_STATE_MAXIMIZED_VERT",
        "_NET_FRAME_EXTENTS", "_NET_REQUEST_FRAME_EXTENTS", "_NET_WORKAREA", "_NET_SUPPORTED",
        "_NET_WM_STATE_FULLSCREEN", "_NET_WM_MOVERESIZE"};
    unsigned int i;

    display = XOpenDisplay(NULL);
    if (!display) return 2;
    XSetErrorHandler(xerror);
    root = DefaultRootWindow(display);
    for (i = 0; i < sizeof(names) / sizeof(*names); i++) atoms[i] = XInternAtom(display, names[i], False);
    net_state = atoms[0]; max_horz = atoms[1]; max_vert = atoms[2]; extents = atoms[3];
    request_extents = atoms[4]; workarea = atoms[5]; supported = atoms[6];
    wm_state = XInternAtom(display, "WM_STATE", False);
    gtk_extents = XInternAtom(display, "_GTK_FRAME_EXTENTS", False);
    wm_protocols = XInternAtom(display, "WM_PROTOCOLS", False);
    ping_atom = XInternAtom(display, "_NET_WM_PING", False);
    check = XInternAtom(display, "_NET_SUPPORTING_WM_CHECK", False);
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
        char line[80];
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
