#include <X11/Xlib.h>
#include <X11/Xatom.h>
#include <X11/Xutil.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/select.h>
#include <unistd.h>

static Display *display;
static Window root, whole, frame, anchor;
static Atom net_state, attention, active, client_list, wm_state, net_name, visible_name, utf8;
static unsigned int message_count, error_count, barrier_requested;
static char barrier_name[64];
static struct { Window target; long action, source; int synthetic; } messages[128];

static int xerror(Display *connection, XErrorEvent *error)
{
    char text[128];

    XGetErrorText(connection, error->error_code, text, sizeof(text));
    fprintf(stderr, "X error %s request=%u/%u resource=%lu\n", text, error->request_code,
            error->minor_code, error->resourceid);
    error_count++;
    return 0;
}

static unsigned long *property(Window window, Atom atom, unsigned long *count)
{
    Atom type;
    int format;
    unsigned long remaining;
    unsigned char *data = NULL;

    *count = 0;
    if (!window) return NULL;
    if (XGetWindowProperty(display, window, atom, 0, 4096, False, AnyPropertyType,
                           &type, &format, count, &remaining, &data) || format != 32)
    {
        if (data) XFree(data);
        *count = 0;
        return NULL;
    }
    return (unsigned long *)data;
}

static int contains(Window window, Atom atom, unsigned long value)
{
    unsigned long i, count, *values = property(window, atom, &count);
    int result = 0;

    for (i = 0; i < count; i++) if (values[i] == value) result = 1;
    if (values) XFree(values);
    return result;
}

static unsigned long first(Window window, Atom atom)
{
    unsigned long count, *values = property(window, atom, &count);
    unsigned long result = count ? values[0] : 0;

    if (values) XFree(values);
    return result;
}

static void begin_barrier(void)
{
    snprintf(barrier_name, sizeof(barrier_name), "Flash attention anchor %u", ++barrier_requested);
    XStoreName(display, anchor, barrier_name);
    XChangeProperty(display, anchor, net_name, utf8, 8, PropModeReplace,
                    (unsigned char *)barrier_name, strlen(barrier_name));
    XFlush(display);
}

static unsigned int seen_barrier(void)
{
    Atom type;
    int format;
    unsigned long count, remaining;
    unsigned char *data = NULL;
    unsigned int seen = 0;

    if (!XGetWindowProperty(display, anchor, visible_name, 0, 64, False, AnyPropertyType,
                            &type, &format, &count, &remaining, &data) && format == 8 && data &&
        count == strlen(barrier_name) && !memcmp(data, barrier_name, count)) seen = barrier_requested;
    if (data) XFree(data);
    return seen;
}

static void drain(void)
{
    XEvent event;

    XSync(display, False);
    while (XPending(display))
    {
        XNextEvent(display, &event);
        if (event.type != ClientMessage || event.xclient.message_type != net_state ||
            (event.xclient.data.l[1] != (long)attention && event.xclient.data.l[2] != (long)attention)) continue;
        if (message_count == 128) exit(10);
        messages[message_count].target = event.xclient.window;
        messages[message_count].action = event.xclient.data.l[0];
        messages[message_count].source = event.xclient.data.l[3];
        messages[message_count].synthetic = event.xclient.send_event;
        message_count++;
    }
}

static void chain(Window window)
{
    Window tree_root, parent, *children;
    unsigned int count, n = 0;

    printf("[");
    while (window && n < 10)
    {
        printf("%s%lu", n++ ? "," : "", window);
        if (window == root) break;
        if (!XQueryTree(display, window, &tree_root, &parent, &children, &count)) break;
        if (children) XFree(children);
        window = parent;
    }
    printf("]");
}

static int urgent(Window window)
{
    XWMHints *hints = window ? XGetWMHints(display, window) : NULL;
    int value = hints && (hints->flags & XUrgencyHint);

    if (hints) XFree(hints);
    return value;
}

static void snapshot(const char *phase)
{
    unsigned long count, i, *clients;
    Window focus;
    int revert;

    drain();
    XGetInputFocus(display, &focus, &revert);
    printf("{\"phase\":\"%s\",\"root\":%lu,\"anchor\":%lu,\"active\":%lu,\"focus\":%lu,"
           "\"whole\":%lu,\"frame\":%lu,\"anchor_managed\":%d,\"whole_managed\":%d,\"frame_managed\":%d,"
           "\"whole_attention\":%d,\"frame_attention\":%d,\"whole_wm_state\":%lu,\"frame_wm_state\":%lu,"
           "\"frame_urgent\":%d,\"whole_urgent\":%d,"
           "\"barrier_requested\":%u,\"barrier_seen\":%u,\"x_errors\":%u,\"whole_chain\":",
           phase, root, anchor, first(root, active), focus, whole, frame,
           contains(root, client_list, anchor), contains(root, client_list, whole),
           contains(root, client_list, frame), contains(whole, net_state, attention),
           contains(frame, net_state, attention), first(whole, wm_state), first(frame, wm_state),
           urgent(frame), urgent(whole), barrier_requested, seen_barrier(), error_count);
    chain(whole);
    printf(",\"frame_chain\":");
    chain(frame);
    printf(",\"clients\":[");
    clients = property(root, client_list, &count);
    for (i = 0; i < count; i++) printf("%s%lu", i ? "," : "", clients[i]);
    if (clients) XFree(clients);
    printf("],\"messages\":[");
    for (i = 0; i < message_count; i++)
        printf("%s{\"target\":%lu,\"action\":%ld,\"source\":%ld,\"synthetic\":%d}", i ? "," : "",
               messages[i].target, messages[i].action, messages[i].source, messages[i].synthetic);
    puts("]}");
    fflush(stdout);
}

static void request(Window window, long action, long mask)
{
    XEvent event = {0};

    event.xclient = (XClientMessageEvent){.type = ClientMessage, .display = display, .window = window,
        .message_type = net_state, .format = 32};
    event.xclient.data.l[0] = action;
    event.xclient.data.l[1] = attention;
    event.xclient.data.l[3] = 1;
    if (!XSendEvent(display, root, False, mask, &event)) exit(11);
    begin_barrier();
}

int main(void)
{
    char command[96];

    display = XOpenDisplay(NULL);
    if (!display) return 2;
    XSetErrorHandler(xerror);
    root = DefaultRootWindow(display);
    net_state = XInternAtom(display, "_NET_WM_STATE", False);
    attention = XInternAtom(display, "_NET_WM_STATE_DEMANDS_ATTENTION", False);
    active = XInternAtom(display, "_NET_ACTIVE_WINDOW", False);
    client_list = XInternAtom(display, "_NET_CLIENT_LIST", False);
    wm_state = XInternAtom(display, "WM_STATE", False);
    net_name = XInternAtom(display, "_NET_WM_NAME", False);
    visible_name = XInternAtom(display, "_NET_WM_VISIBLE_NAME", False);
    utf8 = XInternAtom(display, "UTF8_STRING", False);
    XSelectInput(display, root, SubstructureNotifyMask);
    anchor = XCreateSimpleWindow(display, root, 900, 180, 240, 160, 0, 0, 0);
    XStoreName(display, anchor, "Flash attention native anchor");
    XMapWindow(display, anchor);
    XFlush(display);
    setvbuf(stdin, NULL, _IONBF, 0);
    puts("{\"phase\":\"ready\"}");
    fflush(stdout);
    for (;;)
    {
        fd_set reads;
        int fd = ConnectionNumber(display);
        char role[16], operation[16], mask[16];
        Window owner;

        drain();
        FD_ZERO(&reads);
        FD_SET(fd, &reads);
        FD_SET(STDIN_FILENO, &reads);
        if (select(fd + 1, &reads, NULL, NULL, NULL) < 0) return 3;
        if (!FD_ISSET(STDIN_FILENO, &reads)) continue;
        if (!fgets(command, sizeof(command), stdin)) break;
        command[strcspn(command, "\r\n")] = 0;
        if (!strcmp(command, "quit")) break;
        if (!strncmp(command, "target ", 7))
        {
            if (sscanf(command, "target %lu %lu", &whole, &frame) != 2) return 4;
            message_count = 0;
        }
        else if (!strcmp(command, "focus") || !strcmp(command, "activate"))
        {
            XEvent event = {0};
            Window target = !strcmp(command, "focus") ? anchor : frame;

            event.xclient = (XClientMessageEvent){.type = ClientMessage, .display = display, .window = target,
                .message_type = active, .format = 32};
            event.xclient.data.l[0] = 2;
            XSendEvent(display, root, False, SubstructureNotifyMask | SubstructureRedirectMask, &event);
            if (target == anchor) XSetInputFocus(display, anchor, RevertToPointerRoot, CurrentTime);
            begin_barrier();
        }
        else if (sscanf(command, "focus-owner %lu", &owner) == 1)
        {
            XSetInputFocus(display, owner, RevertToPointerRoot, CurrentTime);
            begin_barrier();
        }
        else if (!strcmp(command, "barrier")) begin_barrier();
        else if (!strncmp(command, "request ", 8))
        {
            if (sscanf(command, "request %15s %15s %15s", role, operation, mask) != 3 ||
                (strcmp(role, "whole") && strcmp(role, "frame")) ||
                (strcmp(operation, "add") && strcmp(operation, "remove")) ||
                (strcmp(mask, "notify") && strcmp(mask, "both"))) return 5;
            request(!strcmp(role, "whole") ? whole : frame, !strcmp(operation, "add") ? 1 : 0,
                    SubstructureNotifyMask | (!strcmp(mask, "both") ? SubstructureRedirectMask : 0));
        }
        else if (strcmp(command, "state")) return 6;
        snapshot(command);
    }
    XDestroyWindow(display, anchor);
    XCloseDisplay(display);
    return error_count ? 7 : 0;
}
