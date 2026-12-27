#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <string.h>

static const char title_class[] = "MoveRaceTitle";
static HWND owner, title, peer;
static HANDLE resume_event;
static POINT initial = {200, 200}, target = {500, 300};
static BOOL drag_style;

enum { PAUSE_OWNER = WM_APP, MOVE_TITLE, LOWER_TITLE, QUERY_STATE };

static void start_thread(LPTHREAD_START_ROUTINE run, void *arg)
{
    HANDLE thread = CreateThread(NULL, 0, run, arg, 0, NULL);
    if (!thread) ExitProcess(7);
    CloseHandle(thread);
}

static void state(const char *event)
{
    RECT parent = {0}, child = {0};
    if (!GetWindowRect(owner, &parent) || (title && !GetWindowRect(title, &child))) ExitProcess(6);
    printf("{\"event\":\"%s\",\"owner\":[%ld,%ld,%ld,%ld],\"title_rect\":[%ld,%ld,%ld,%ld],"
           "\"style\":%lu,\"body\":%lu,\"title\":%lu,\"peer\":%lu,\"frame\":%lu,\"title_frame\":%lu}\n", event,
           parent.left, parent.top, parent.right, parent.bottom, child.left, child.top, child.right, child.bottom,
           (DWORD)GetWindowLongA(owner, GWL_STYLE),
           (unsigned long)(ULONG_PTR)GetPropA(owner, "__wine_x11_whole_window"),
           title ? (unsigned long)(ULONG_PTR)GetPropA(title, "__wine_x11_whole_window") : 0,
           peer ? (unsigned long)(ULONG_PTR)GetPropA(peer, "__wine_x11_whole_window") : 0,
           (unsigned long)(ULONG_PTR)GetPropA(owner, "__wine_x11_wm_window"),
           title ? (unsigned long)(ULONG_PTR)GetPropA(title, "__wine_x11_wm_window") : 0);
}

static void pause_at(const char *event)
{
    state(event);
    if (WaitForSingleObject(resume_event, 10000) != WAIT_OBJECT_0) ExitProcess(4);
}

static HWND create_title(const POINT *pos, int width)
{
    HWND hwnd = CreateWindowExA(WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
                                title_class, "synthetic title", WS_POPUP,
                                pos->x, pos->y, width, 32, owner, NULL, GetModuleHandleA(NULL), NULL);
    if (!hwnd || !SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA)) ExitProcess(3);
    ShowWindow(hwnd, SW_SHOWNOACTIVATE);
    UpdateWindow(hwnd);
    return hwnd;
}

static LRESULT CALLBACK proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp)
{
    if (msg == WM_NCCALCSIZE) return 0;
    if (drag_style && hwnd == owner)
    {
        static BOOL hovered;
        if (msg == WM_NCHITTEST) return HTCAPTION;
        if (msg == WM_NCMOUSEMOVE && !hovered)
        {
            hovered = TRUE;
            state("hovered");
        }
        if (msg == WM_NCLBUTTONDOWN) state("pressed");
        if (msg == WM_ENTERSIZEMOVE)
        {
            DWORD style = GetWindowLongA(owner, GWL_STYLE);
            if (!SetWindowLongA(owner, GWL_STYLE, style & ~WS_THICKFRAME) ||
                !SetWindowPos(owner, NULL, 0, 0, 0, 0,
                              SWP_FRAMECHANGED | SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE))
                ExitProcess(8);
            state("entered");
        }
        if (msg == WM_EXITSIZEMOVE) state("exited");
    }
    if (msg == WM_PAINT)
    {
        ValidateRect(hwnd, NULL);
        return 0;
    }
    if (msg == PAUSE_OWNER)
    {
        if (wp && !SetWindowPos(owner, NULL, target.x, target.y, 600, 400,
                                (UINT)wp | SWP_NOZORDER | SWP_NOACTIVATE)) ExitProcess(5);
        /* Do not pump ConfigureNotify or pending caption layout while the second thread reacts. */
        pause_at("paused");
        state("resumed");
        return 0;
    }
    if (msg == MOVE_TITLE)
    {
        if (!SetWindowPos(title, HWND_TOP, target.x, target.y, (int)wp, 32, (UINT)lp | SWP_NOACTIVATE)) ExitProcess(5);
        state("moved");
        return 0;
    }
    if (msg == LOWER_TITLE)
    {
        if (!peer) peer = create_title(&target, 100);
        if (!SetWindowPos(title, peer, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)) ExitProcess(5);
        state("lowered");
        return 0;
    }
    if (msg == WM_WINDOWPOSCHANGED && hwnd == title && peer &&
        !(((WINDOWPOS *)lp)->flags & (SWP_NOSIZE | SWP_NOZORDER)))
    {
        /* A sibling can request layout before this transaction finishes. */
        if (!SetWindowPos(peer, NULL, 0, 0, 102, 32, SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE)) ExitProcess(5);
        pause_at("resizing");
        if (!SetWindowPos(title, NULL, 0, 0, 460, 32, SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE)) ExitProcess(5);
    }
    if (msg == QUERY_STATE)
    {
        state(hwnd == owner ? "owner-state" : "title-state");
        return 0;
    }
    if (msg == WM_DESTROY)
    {
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcA(hwnd, msg, wp, lp);
}

static DWORD WINAPI title_thread(void *arg)
{
    const POINT *pos = arg;
    WNDCLASSA wc = {0};
    MSG msg;
    wc.lpfnWndProc = proc;
    wc.hInstance = GetModuleHandleA(NULL);
    wc.lpszClassName = title_class;
    if (!RegisterClassA(&wc)) ExitProcess(2);
    title = create_title(pos, 500);
    state("ready");
    while (GetMessageA(&msg, NULL, 0, 0) > 0)
    {
        TranslateMessage(&msg);
        DispatchMessageA(&msg);
    }
    return 0;
}

static DWORD WINAPI commands(void *unused)
{
    char line[80];
    (void)unused;
    while (fgets(line, sizeof(line), stdin))
    {
        line[strcspn(line, "\r\n")] = 0;
        if (!strcmp(line, "pause")) PostMessageA(owner, PAUSE_OWNER, 0, 0);
        else if (!strcmp(line, "move-owner")) PostMessageA(owner, PAUSE_OWNER, SWP_NOSIZE, 0);
        else if (!strcmp(line, "resize-owner")) PostMessageA(owner, PAUSE_OWNER, SWP_NOMOVE, 0);
        else if (!strcmp(line, "resume")) SetEvent(resume_event);
        else if (!strcmp(line, "create")) start_thread(title_thread, &target);
        else if (!strcmp(line, "move")) PostMessageA(title, MOVE_TITLE, 500, SWP_NOZORDER);
        else if (!strcmp(line, "resize")) PostMessageA(title, MOVE_TITLE, 600, SWP_NOZORDER);
        else if (!strcmp(line, "lower")) PostMessageA(title, LOWER_TITLE, 0, 0);
        else if (!strcmp(line, "raise")) PostMessageA(title, MOVE_TITLE, 420, 0);
        else if (!strcmp(line, "owner-state")) PostMessageA(owner, QUERY_STATE, 0, 0);
        else if (!strcmp(line, "title-state")) PostMessageA(title, QUERY_STATE, 0, 0);
        else if (!strcmp(line, "quit"))
        {
            SetEvent(resume_event);
            if (title) PostMessageA(title, WM_CLOSE, 0, 0);
            PostMessageA(owner, WM_CLOSE, 0, 0);
            break;
        }
    }
    return 0;
}

int main(int argc, char **argv)
{
    WNDCLASSA wc = {0};
    MSG msg;
    drag_style = argc == 2 && !strcmp(argv[1], "drag-style");
    if (argc > 2 || (argc == 2 && !drag_style && strcmp(argv[1], "defer-title"))) return 1;
    setvbuf(stdout, NULL, _IONBF, 0);
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    resume_event = CreateEventA(NULL, FALSE, FALSE, NULL);
    wc.lpfnWndProc = proc;
    wc.hInstance = GetModuleHandleA(NULL);
    wc.lpszClassName = "MoveRaceOwner";
    if (!resume_event || !RegisterClassA(&wc)) return 2;
    owner = CreateWindowExA(0, wc.lpszClassName, "synthetic owner", WS_POPUP | WS_THICKFRAME,
                            initial.x, initial.y, 500, 400, NULL, NULL, wc.hInstance, NULL);
    if (!owner) return 3;
    ShowWindow(owner, SW_SHOW);
    UpdateWindow(owner);
    if (argc == 2 && !drag_style) state("owner-ready");
    else start_thread(title_thread, &initial);
    start_thread(commands, NULL);
    while (GetMessageA(&msg, NULL, 0, 0) > 0)
    {
        TranslateMessage(&msg);
        DispatchMessageA(&msg);
    }
    return 0;
}
