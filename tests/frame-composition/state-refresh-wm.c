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
static Atom net_state, max_horz, max_vert, wm_state, active, protocols, take_focus;
static Atom skip_taskbar, skip_pager, skip_switcher;
static struct window windows[64];
static int window_count, max_requests, state_requests, config_requests, hold_map_ack;
static int dpi_old_ack, dpi_constraint, dpi_hold_neighbor, dpi_held, dpi_requests;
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
        if (request->window == target && (request->value_mask & (CWWidth | CWHeight)) &&
            (dpi_old_ack || dpi_constraint || dpi_hold_neighbor))
        {
            XWindowAttributes attrs;

            dpi_requests++;
            dpi_requested_width = changes.width;
            dpi_requested_height = changes.height;
            if (!XGetWindowAttributes(display, target, &attrs)) exit(26);
            fprintf(stderr, "DPI request %dx%d, allocated %dx%d, old-ack %d, constraint %d, hold %d\n",
                    changes.width, changes.height, attrs.width, attrs.height,
                    dpi_old_ack, dpi_constraint, dpi_hold_neighbor);
            if (dpi_old_ack)
            {
                dpi_old_ack = 0;
                /* A real ConfigureNotify at the old allocation precedes the DPI resize. */
                XMoveWindow(display, target, attrs.x + 1, attrs.y);
                XFlush(display);
                return;
            }
            if (dpi_hold_neighbor)
            {
                dpi_hold_neighbor = 0;
                dpi_held = 1;
                XFlush(display);
                return;
            }
            if (dpi_constraint == 1 && (request->value_mask & CWWidth)) changes.width &= ~1;
            if (dpi_constraint == 2)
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
            XEvent reply = {0};

            /* A resize request needs an acknowledgement even when the allocation is unchanged. */
            if (!XGetWindowAttributes(display, target, &attrs)) exit(26);
            reply.xconfigure.type = ConfigureNotify;
            reply.xconfigure.display = display;
            reply.xconfigure.event = reply.xconfigure.window = target;
            reply.xconfigure.x = attrs.x;
            reply.xconfigure.y = attrs.y;
            reply.xconfigure.width = attrs.width;
            reply.xconfigure.height = attrs.height;
            reply.xconfigure.border_width = attrs.border_width;
            XSendEvent(display, target, False, StructureNotifyMask, &reply);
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
    if (!strncmp(line, "target ", 7))
    {
        target = strtoul(line + 7, NULL, 0);
        window = lookup(target);
        save_normal(window);
        max_requests = state_requests = config_requests = 0;
        dpi_old_ack = dpi_constraint = dpi_hold_neighbor = dpi_held = dpi_requests = 0;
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
    else if (!strcmp(line, "dpi-old") || !strcmp(line, "dpi-even") ||
             !strcmp(line, "dpi-bounds") || !strcmp(line, "dpi-hold"))
    {
        dpi_old_ack = 1;
        dpi_constraint = !strcmp(line, "dpi-even") ? 1 : !strcmp(line, "dpi-bounds") ? 2 : 0;
        dpi_hold_neighbor = !strcmp(line, "dpi-hold");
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
    unsigned long area[] = {0, 0, 1600, 960};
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
        {
            if (!fgets(line, sizeof(line), stdin) || !command(line)) break;
        }
    }
    XCloseDisplay(display);
    return 0;
}
