#include <X11/Xlib.h>
#include <X11/Xatom.h>
#include <X11/Xutil.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/select.h>
#include <unistd.h>

static Display *display;
static Window root, target, body;
static Atom wm_state, client_list;
static unsigned long requests, fake_acks, real_acks;
static int armed, clamped = 1;

static int xerror(Display *connection, XErrorEvent *error)
{
    (void)connection;
    if (error->error_code != BadWindow) exit(20);
    return 0;
}

static void acknowledge(int synthetic)
{
    XWindowAttributes attributes;
    Window child;
    XEvent event = {0};
    int x, y;

    if (!XGetWindowAttributes(display, target, &attributes)) return;
    XTranslateCoordinates(display, target, root, 0, 0, &x, &y, &child);
    event.xconfigure = (XConfigureEvent){.type = ConfigureNotify, .display = display,
        .event = target, .window = target, .x = x, .y = y, .width = synthetic ? 2 : attributes.width,
        .height = synthetic ? 2 : attributes.height};
    XSendEvent(display, target, False, StructureNotifyMask, &event);
    if (synthetic) fake_acks++;
    else real_acks++;
}

static void handle(XEvent *event)
{
    if (event->type == MapRequest)
    {
        long state[] = {NormalState, None};
        Window id = event->xmaprequest.window;
        if (!target) target = id;
        XMapWindow(display, id);
        XChangeProperty(display, id, wm_state, wm_state, 32, PropModeReplace, (unsigned char *)state, 2);
        XChangeProperty(display, root, client_list, XA_WINDOW, 32, PropModeReplace, (unsigned char *)&id, 1);
        if (id == target) acknowledge(0);
    }
    else if (event->type == ConfigureRequest)
    {
        XConfigureRequestEvent *request = &event->xconfigurerequest;
        XWindowChanges changes = {.x = request->x, .y = request->y, .width = request->width,
            .height = request->height, .border_width = request->border_width,
            .sibling = request->above, .stack_mode = request->detail};
        if (request->window == target)
        {
            if (clamped) changes.width = changes.height = 1;
            requests++;
            XConfigureWindow(display, target, request->value_mask | CWWidth | CWHeight, &changes);
            acknowledge(armed);
        }
        else XConfigureWindow(display, request->window, request->value_mask, &changes);
    }
    XFlush(display);
}

static void drain(void)
{
    XEvent event;
    unsigned int count;
    XSync(display, False);
    for (count = 0; count < 128 && XPending(display); count++)
    {
        XNextEvent(display, &event);
        handle(&event);
    }
}

static void snapshot(const char *phase)
{
    XWindowAttributes frame_attributes = {0}, body_attributes = {0};
    if (target) XGetWindowAttributes(display, target, &frame_attributes);
    if (body) XGetWindowAttributes(display, body, &body_attributes);
    printf("{\"phase\":\"%s\",\"requests\":%lu,\"fake_acks\":%lu,\"real_acks\":%lu,\"armed\":%d,"
           "\"clamped\":%d,\"frame\":%lu,\"body\":%lu,\"frame_size\":[%d,%d],\"body_size\":[%d,%d],\"mapped\":%d}\n",
           phase, requests, fake_acks, real_acks, armed, clamped, target, body,
           frame_attributes.width, frame_attributes.height, body_attributes.width, body_attributes.height,
           frame_attributes.map_state == IsViewable && body_attributes.map_state == IsViewable);
    fflush(stdout);
}

int main(void)
{
    Atom supported, check;
    Window manager;

    if (!(display = XOpenDisplay(NULL))) return 2;
    XSetErrorHandler(xerror);
    root = DefaultRootWindow(display);
    wm_state = XInternAtom(display, "WM_STATE", False);
    client_list = XInternAtom(display, "_NET_CLIENT_LIST", False);
    supported = XInternAtom(display, "_NET_SUPPORTED", False);
    check = XInternAtom(display, "_NET_SUPPORTING_WM_CHECK", False);
    manager = XCreateSimpleWindow(display, root, 0, 0, 1, 1, 0, 0, 0);
    XChangeProperty(display, root, check, XA_WINDOW, 32, PropModeReplace, (unsigned char *)&manager, 1);
    XChangeProperty(display, manager, check, XA_WINDOW, 32, PropModeReplace, (unsigned char *)&manager, 1);
    XChangeProperty(display, root, supported, XA_ATOM, 32, PropModeReplace, (unsigned char *)&client_list, 1);
    XSelectInput(display, root, SubstructureRedirectMask | SubstructureNotifyMask);
    XSync(display, False);
    setvbuf(stdin, NULL, _IONBF, 0);
    puts("{\"phase\":\"ready\"}");
    fflush(stdout);
    for (;;)
    {
        fd_set reads;
        struct timeval immediate = {0};
        char command[96];
        int fd = ConnectionNumber(display);

        drain();
        FD_ZERO(&reads);
        FD_SET(fd, &reads);
        FD_SET(STDIN_FILENO, &reads);
        if (select(fd + 1, &reads, NULL, NULL, XPending(display) ? &immediate : NULL) < 0) return 3;
        if (!FD_ISSET(STDIN_FILENO, &reads)) continue;
        if (!fgets(command, sizeof(command), stdin)) break;
        command[strcspn(command, "\r\n")] = 0;
        if (!strcmp(command, "quit")) break;
        if (!strncmp(command, "target ", 7))
        {
            if (sscanf(command, "target %lu %lu", &target, &body) != 2) return 4;
            requests = fake_acks = real_acks = 0;
        }
        else if (!strcmp(command, "arm"))
        {
            armed = 1;
            acknowledge(1);
        }
        else if (!strcmp(command, "disarm"))
        {
            armed = 0;
            acknowledge(0);
        }
        else if (!strcmp(command, "release")) clamped = 0;
        else if (strcmp(command, "stats")) return 5;
        snapshot(command);
    }
    XCloseDisplay(display);
    return 0;
}
