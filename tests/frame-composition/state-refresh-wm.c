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
    Window id;
    Atom states[32];
    int count, normal_x, normal_y, normal_width, normal_height, map_ack_pending;
};

static Display *display;
static Window root, target;
static const unsigned long area[] = {0, 0, 1600, 960};
static Atom net_state, max_horz, max_vert, wm_state, active, protocols, take_focus;
static Atom skip_taskbar, skip_pager, skip_switcher;
static struct window windows[64];
static int window_count, max_requests, state_requests, config_requests, hold_map_ack;
static enum { DPI_OFF, DPI_MOVE, DPI_HOLD, DPI_EVEN, DPI_BOUNDS, DPI_DIRECT_BOUNDS, DPI_MOVE_RESIZE } dpi_constraint;
static int dpi_held, dpi_requests;
static int dpi_requested_width, dpi_requested_height;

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

static void publish(struct window *window)
{
    XChangeProperty(display, window->id, net_state, XA_ATOM, 32, PropModeReplace,
                    (unsigned char *)window->states, window->count);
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

static void configure_normal(struct window *window)
{
    XMoveResizeWindow(display, window->id, window->normal_x, window->normal_y,
                      window->normal_width, window->normal_height);
}

static void report_geometry(const XWindowAttributes *attrs, int width, int height)
{
    XEvent reply = {0};
    reply.xconfigure = (XConfigureEvent){.type = ConfigureNotify, .display = display,
        .event = target, .window = target, .x = attrs->x, .y = attrs->y,
        .width = width, .height = height, .border_width = attrs->border_width};
    XSendEvent(display, target, False, StructureNotifyMask, &reply);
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

        struct window *window = lookup(id);

        XMapWindow(display, id);
        if (hold_map_ack) window->map_ack_pending = 1;
        else XChangeProperty(display, id, wm_state, wm_state, 32, PropModeReplace, (unsigned char *)state, 2);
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
        XWindowAttributes before;

        if (!XGetWindowAttributes(display, request->window, &before)) return;

        if (request->window == target && (request->value_mask & (CWX | CWY | CWWidth | CWHeight)))
            config_requests++;
        if (request->window == target && (request->value_mask & (CWWidth | CWHeight)) && dpi_constraint != DPI_OFF)
        {
            dpi_requests++;
            dpi_requested_width = changes.width;
            dpi_requested_height = changes.height;
            fprintf(stderr, "DPI request %d: %dx%d, allocated %dx%d, constraint %d\n",
                    dpi_requests, changes.width, changes.height, before.width, before.height, dpi_constraint);
            if (dpi_requests == 1 && dpi_constraint != DPI_DIRECT_BOUNDS)
            {
                if (dpi_constraint == DPI_MOVE_RESIZE)
                {
                    /* Both events arrive after the allocation has changed. */
                    XGrabServer(display);
                    XMoveWindow(display, target, before.x + 1, before.y);
                    XResizeWindow(display, target, changes.width, changes.height);
                    XUngrabServer(display);
                }
                else if (dpi_constraint == DPI_MOVE)
                    XMoveWindow(display, target, before.x + 1, before.y);
                else
                    /* Mutter can report the target without changing the X drawable. */
                    report_geometry(&before, changes.width, changes.height);
                XFlush(display);
                return;
            }
            if (dpi_constraint == DPI_HOLD && !dpi_held)
            {
                dpi_held = 1;
                XFlush(display);
                return;
            }
            if (dpi_constraint == DPI_EVEN && (request->value_mask & CWWidth)) changes.width &= ~1;
            if (dpi_constraint == DPI_BOUNDS || dpi_constraint == DPI_DIRECT_BOUNDS)
            {
                if ((request->value_mask & CWWidth) && changes.width < 260) changes.width = 260;
                if ((request->value_mask & CWHeight) && changes.height < 190) changes.height = 190;
            }
            fprintf(stderr, "DPI allocation %dx%d\n", changes.width, changes.height);
        }
        XConfigureWindow(display, request->window, request->value_mask, &changes);
        if (request->window == target &&
            (((request->value_mask & CWWidth) && changes.width != request->width) ||
             ((request->value_mask & CWHeight) && changes.height != request->height) ||
             ((request->value_mask & (CWWidth | CWHeight)) &&
              (!(request->value_mask & CWWidth) || changes.width == before.width) &&
              (!(request->value_mask & CWHeight) || changes.height == before.height) &&
              (!(request->value_mask & CWX) || changes.x == before.x) &&
              (!(request->value_mask & CWY) || changes.y == before.y))))
        {
            XWindowAttributes attrs;
            if (!XGetWindowAttributes(display, target, &attrs)) exit(26);
            report_geometry(&attrs, attrs.width, attrs.height);
        }
        if (!has_state(window, max_vert)) save_normal(window);
    }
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
            XMoveResizeWindow(display, window->id, 0, 0, 1600, 960);
        }
        else if (was_maximized && !has_state(window, max_vert)) configure_normal(window);
        publish(window);
        if (request->window == target)
            fprintf(stderr, "state action=%ld atom=%lu/%lu max_requests=%d\n",
                    request->data.l[0], request->data.l[1], request->data.l[2], max_requests);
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
    XWindowAttributes attrs;
    Window child;
    int x, y, width, height;

    line[strcspn(line, "\r\n")] = 0;
    drain();
    if (!strcmp(line, "quit")) return 0;
    if (!strcmp(line, "hold-map") || !strcmp(line, "map-ack"))
    {
        int i;
        long state[] = {NormalState, None};

        hold_map_ack = !strcmp(line, "hold-map");
        if (!hold_map_ack)
        {
            for (i = 0; i < window_count; i++)
            {
                if (!windows[i].map_ack_pending) continue;
                XChangeProperty(display, windows[i].id, wm_state, wm_state, 32, PropModeReplace,
                                (unsigned char *)state, 2);
                windows[i].map_ack_pending = 0;
            }
        }
        XSync(display, False);
        printf("{\"command\":\"%s\"}\n", line);
        fflush(stdout);
        return 1;
    }
    if (!strncmp(line, "stack ", 6))
    {
        Window peer = strtoul(line + 6, NULL, 0), root_return, parent, *children;
        unsigned int target_pos, peer_pos, count;

        if (!XQueryTree(display, root, &root_return, &parent, &children, &count)) exit(26);
        for (target_pos = 0; target_pos < count; target_pos++) if (children[target_pos] == target) break;
        for (peer_pos = 0; peer_pos < count; peer_pos++) if (children[peer_pos] == peer) break;
        XFree(children);
        if (target_pos == count || peer_pos == count) exit(26);
        printf("{\"command\":\"%s\",\"below_peer\":%d}\n", line, target_pos < peer_pos);
        fflush(stdout);
        return 1;
    }
    if (!strncmp(line, "lower ", 6))
    {
        Window peer = strtoul(line + 6, NULL, 0);

        if (!lookup(peer)->map_ack_pending) exit(27);
        XLowerWindow(display, peer);
    }
    else if (!strncmp(line, "target ", 7))
    {
        target = strtoul(line + 7, NULL, 0);
        window = lookup(target);
        save_normal(window);
        max_requests = state_requests = config_requests = 0;
        dpi_constraint = DPI_OFF;
        dpi_held = dpi_requests = 0;
        dpi_requested_width = dpi_requested_height = 0;
    }
    else if (!strcmp(line, "host-max"))
    {
        window = lookup(target);
        save_normal(window);
        set_state(window, max_vert, 1);
        set_state(window, max_horz, 1);
        publish(window);
        XMoveResizeWindow(display, target, 0, 0, 1600, 960);
    }
    else if (!strcmp(line, "first-resource"))
    {
        /* Process the work area change with the first Xft.dpi already visible. */
        Atom workarea = XInternAtom(display, "_GTK_WORKAREAS_D0", False);
        const char resource[] = "Xft.dpi: 96\n";
        XGrabServer(display);
        XChangeProperty(display, root, workarea, XA_CARDINAL, 32, PropModeReplace, (const unsigned char *)area, 4);
        XChangeProperty(display, root, XA_RESOURCE_MANAGER, XA_STRING, 8, PropModeReplace,
                        (const unsigned char *)resource, sizeof(resource) - 1);
        XUngrabServer(display);
    }
    else if (!strncmp(line, "dpi-", 4))
    {
        if (!strcmp(line, "dpi-hold")) dpi_constraint = DPI_HOLD;
        else if (!strcmp(line, "dpi-old")) dpi_constraint = DPI_MOVE;
        else if (!strcmp(line, "dpi-even")) dpi_constraint = DPI_EVEN;
        else if (!strcmp(line, "dpi-move-resize")) dpi_constraint = DPI_MOVE_RESIZE;
        else if (!strcmp(line, "dpi-bounds")) dpi_constraint = DPI_BOUNDS;
        else if (!strcmp(line, "dpi-direct-bounds")) dpi_constraint = DPI_DIRECT_BOUNDS;
        else exit(23);
        dpi_held = dpi_requests = dpi_requested_width = dpi_requested_height = 0;
    }
    else if (!strcmp(line, "reset")) max_requests = state_requests = config_requests = 0;
    else if (!strncmp(line, "geometry ", 9))
    {
        if (sscanf(line + 9, "%d %d %d %d", &x, &y, &width, &height) != 4 || width <= 0 || height <= 0)
            exit(23);
        XMoveResizeWindow(display, target, x, y, width, height);
    }
    else if (!strcmp(line, "state"))
    {
        window = lookup(target);
        set_state(window, max_vert, 0);
        set_state(window, max_horz, 0);
        publish(window);
    }
    else if (strcmp(line, "stats")) exit(23);
    XSync(display, False);
    if (!target) exit(24);
    window = lookup(target);
    if (!XGetWindowAttributes(display, target, &attrs)) exit(25);
    XTranslateCoordinates(display, target, root, 0, 0, &x, &y, &child);
    printf("{\"command\":\"%s\",\"rect\":[%d,%d,%d,%d],\"maximized\":%d,"
           "\"max_requests\":%d,\"state_requests\":%d,\"config_requests\":%d,"
           "\"skip_taskbar\":%d,\"skip_pager\":%d,\"skip_switcher\":%d,"
           "\"dpi_held\":%d,\"dpi_requests\":%d,\"dpi_requested\":[%d,%d]}\n",
           line, x, y, x + attrs.width, y + attrs.height, has_state(window, max_vert),
           max_requests, state_requests, config_requests, has_state(window, skip_taskbar),
           has_state(window, skip_pager), has_state(window, skip_switcher), dpi_held, dpi_requests,
           dpi_requested_width, dpi_requested_height);
    fflush(stdout);
    return 1;
}

int main(int argc, char **argv)
{
    Atom supported, check, workarea, atoms[16];
    Window manager;
    const char *names[] = {"_NET_WM_STATE", "_NET_WM_STATE_MAXIMIZED_HORZ", "_NET_WM_STATE_MAXIMIZED_VERT",
        "_NET_WM_STATE_FULLSCREEN", "_NET_WM_STATE_ABOVE", "_NET_WM_STATE_SKIP_TASKBAR",
        "_NET_WM_STATE_SKIP_PAGER", "_KDE_NET_WM_STATE_SKIP_SWITCHER", "_NET_ACTIVE_WINDOW", "_NET_WM_FRAME_DRAWN"};
    unsigned int i, supported_count = sizeof(names) / sizeof(*names) - 1;

    if (argc == 2 && !strcmp(argv[1], "--extended-sync")) supported_count++;
    else if (argc != 1) return 1;

    display = XOpenDisplay(NULL);
    if (!display) return 2;
    XSetErrorHandler(xerror);
    root = DefaultRootWindow(display);
    for (i = 0; i < supported_count; i++) atoms[i] = XInternAtom(display, names[i], False);
    net_state = atoms[0]; max_horz = atoms[1]; max_vert = atoms[2]; active = atoms[8];
    skip_taskbar = atoms[5]; skip_pager = atoms[6]; skip_switcher = atoms[7];
    wm_state = XInternAtom(display, "WM_STATE", False);
    protocols = XInternAtom(display, "WM_PROTOCOLS", False);
    take_focus = XInternAtom(display, "WM_TAKE_FOCUS", False);
    supported = XInternAtom(display, "_NET_SUPPORTED", False);
    check = XInternAtom(display, "_NET_SUPPORTING_WM_CHECK", False);
    workarea = XInternAtom(display, "_NET_WORKAREA", False);
    manager = XCreateSimpleWindow(display, root, 0, 0, 1, 1, 0, 0, 0);
    XChangeProperty(display, root, supported, XA_ATOM, 32, PropModeReplace,
                    (unsigned char *)atoms, supported_count);
    XChangeProperty(display, root, check, XA_WINDOW, 32, PropModeReplace, (unsigned char *)&manager, 1);
    XChangeProperty(display, manager, check, XA_WINDOW, 32, PropModeReplace, (unsigned char *)&manager, 1);
    XChangeProperty(display, root, workarea, XA_CARDINAL, 32, PropModeReplace, (const unsigned char *)area, 4);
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
        {
            if (!fgets(line, sizeof(line), stdin) || !command(line)) break;
        }
    }
    XCloseDisplay(display);
    return 0;
}
