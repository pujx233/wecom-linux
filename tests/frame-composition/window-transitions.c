/* Observe Win32 state while the controller checks the corresponding native frame. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <assert.h>
#include <stdio.h>
#include <string.h>

static const DWORD task_style = WS_POPUP | WS_THICKFRAME | WS_SYSMENU | WS_MAXIMIZEBOX | WS_MINIMIZEBOX;
static RECT work[2], displays[2];
static BOOL track_size;
static HWND cancel_restack;
static HWND closed_window;
static int size_changes;

static void pump(DWORD ms)
{
    MSG msg;
    DWORD start = GetTickCount();
    do {
        while (PeekMessageW(&msg, NULL, 0, 0, PM_REMOVE)) {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        Sleep(5);
    } while (GetTickCount() - start < ms);
}

static void checkpoint(const char *name)
{
    DWORD start = GetTickCount();
    printf("check %s\n", name);
    fflush(stdout);
    while (GetFileAttributesA(name) == INVALID_FILE_ATTRIBUTES) {
        assert(GetTickCount() - start < 30000);
        pump(20);
    }
}

static LRESULT CALLBACK procedure(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp)
{
    if (msg == WM_NCCALCSIZE) return 0;
    if (msg == WM_CLOSE) closed_window = hwnd;
    if (msg == WM_WINDOWPOSCHANGING && hwnd == cancel_restack) {
        WINDOWPOS *pos = (WINDOWPOS *)lp;
        assert(!(pos->flags & SWP_NOZORDER));
        pos->flags |= SWP_NOZORDER;
        cancel_restack = NULL;
    }
    if (msg == WM_SIZE && track_size) ++size_changes;
    return DefWindowProcW(hwnd, msg, wp, lp);
}

static BOOL CALLBACK monitor(HMONITOR id, HDC dc, LPRECT rect, LPARAM param)
{
    MONITORINFO info = {.cbSize = sizeof(info)};
    assert(GetMonitorInfoW(id, &info));
    work[!(info.dwFlags & MONITORINFOF_PRIMARY)] = info.rcWork;
    displays[!(info.dwFlags & MONITORINFOF_PRIMARY)] = info.rcMonitor;
    return TRUE;
}

struct stack_step {
    const char *name;
    HWND target, after;
    const char *order; /* Native frames, top to bottom. */
    UINT flags;
    int x, y, width, height;
    enum { NORMAL, CANCEL, REPEAT } action;
};

static void run_steps(HWND a, HWND b, HWND c, const struct stack_step *steps, unsigned count)
{
    HWND windows[] = {a, b, c};
    char active = 0, previous[4] = {0};
    printf("frames %p %p %p", GetPropA(a, "__wine_x11_whole_window"),
           GetPropA(a, "__wine_x11_wm_window"), GetPropA(b, "__wine_x11_wm_window"));
    if (c) printf(" %p", GetPropA(c, "__wine_x11_wm_window"));
    printf("\n");
    for (unsigned i = 0; i < count; ++i) {
        const struct stack_step *step = &steps[i];
        BOOL keep_order = (step->flags & SWP_NOZORDER) || step->action == CANCEL;
        BOOL topmost = !keep_order && step->after == HWND_TOPMOST;
        RECT rect;
        char order[4] = {0};
        int n = 0, index = -1;

        if (!step->target) {
            /* Each group starts with the newly created window in front. Later activations come from the WM. */
            active = step->order[0];
            if (i) printf("activate %c\n", active);
        } else {
            if (step->action == CANCEL) cancel_restack = step->target;
            if (step->action == REPEAT) assert(GetWindow(step->after, GW_HWNDNEXT) == step->target);
            assert(SetWindowPos(step->target, step->after, step->x, step->y,
                                step->width, step->height, step->flags | SWP_NOACTIVATE));
            assert(!cancel_restack);
        }
        pump(300);
        assert(GetWindowRect(a, &rect));
        if (!c)
            assert(rect.left == step->x && rect.top == step->y && rect.right - rect.left == step->width &&
                   rect.bottom - rect.top == step->height);
        for (HWND w = GetTopWindow(NULL); w; w = GetWindow(w, GW_HWNDNEXT)) {
            if (w != a && w != b && w != c) continue;
            assert(n < 3);
            if (w == step->target) index = n;
            order[n++] = w == a ? 'A' : w == b ? 'B' : 'C';
        }
        printf("win32 %s %s\n", step->name, order);
        assert(GetForegroundWindow() == windows[active - 'A'] && n == (c ? 3 : 2));
        assert(!!(GetWindowLongW(b, GWL_EXSTYLE) & WS_EX_TOPMOST) == topmost);
        /* A WM activation can leave the Win32 order unchanged. Check the requested insertion itself. */
        if (!i) assert(!strcmp(order, step->order));
        else if (step->target) {
            assert(index >= 0);
            if (keep_order || step->after == HWND_NOTOPMOST) assert(!strcmp(order, previous));
            else if (step->after == HWND_TOP || topmost) assert(!index);
            else if (step->after == HWND_BOTTOM) assert(index == n - 1);
            else assert(index && windows[order[index - 1] - 'A'] == step->after);
        }
        memcpy(previous, order, sizeof(order));
        printf("stack %s %c %d %ld %ld %ld %ld\n", step->order, active, topmost,
               rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top);
        checkpoint(step->name);
    }
}

static void restack(void)
{
    HWND a = CreateWindowW(L"WeWorkWindow", L"A", task_style | WS_VISIBLE, 120, 150, 480, 400, 0, 0, 0, 0);
    pump(400);
    HWND b = CreateWindowW(L"WeWorkWindow", L"B", task_style | WS_VISIBLE, 260, 250, 480, 400, 0, 0, 0, 0);
    assert(a && b);
    const UINT stack = SWP_NOMOVE | SWP_NOSIZE, refresh = stack | SWP_NOZORDER | SWP_FRAMECHANGED;
    const struct stack_step pair[] = {
        {"initial", NULL, NULL, "BA", 0, 120, 150, 480, 400},
        {"move", a, NULL, "BA", SWP_NOSIZE | SWP_NOZORDER, 130, 150, 480, 400},
        {"refresh", a, NULL, "BA", refresh, 130, 150, 480, 400},
        {"move-raise", a, HWND_TOP, "AB", SWP_NOSIZE, 140, 150, 480, 400},
        {"raise-b", b, HWND_TOP, "BA", stack, 140, 150, 480, 400},
        {"resize-raise", a, HWND_TOP, "AB", SWP_NOMOVE, 140, 150, 530, 420},
        {"lower", a, b, "BA", stack, 140, 150, 530, 420},
        {"raise-a", a, HWND_TOP, "AB", stack, 140, 150, 530, 420},
        {"move-lower", a, b, "BA", SWP_NOSIZE, 175, 150, 530, 420},
        {"raise-again", a, HWND_TOP, "AB", stack, 175, 150, 530, 420},
        {"bottom", a, HWND_BOTTOM, "BA", stack, 175, 150, 530, 420},
        /* Hidden desktop windows may separate B and A after HWND_BOTTOM. */
        {"adjacent", a, b, "BA", stack, 175, 150, 530, 420},
        /* The WM raises A while Win32 still lists B first. Unpinning an ordinary B must leave A in front. */
        {"host-a", NULL, NULL, "AB", 0, 175, 150, 530, 420},
        {"keep-b", b, HWND_NOTOPMOST, "AB", stack | SWP_NOZORDER, 175, 150, 530, 420},
        {"cancel-pin", b, HWND_TOPMOST, "AB", stack, 175, 150, 530, 420, CANCEL},
        {"ordinary-b", b, HWND_NOTOPMOST, "AB", stack, 175, 150, 530, 420},
        {"ordinary-again", b, HWND_NOTOPMOST, "AB", stack, 175, 150, 530, 420},
        {"pin-b", b, HWND_TOPMOST, "BA", stack, 175, 150, 530, 420},
        {"unpin-b", b, HWND_NOTOPMOST, "BA", stack, 175, 150, 530, 420},
    };
    run_steps(a, b, NULL, pair, ARRAYSIZE(pair));
    HWND c = CreateWindowW(L"WeWorkWindow", L"C", task_style | WS_VISIBLE, 330, 300, 480, 400, 0, 0, 0, 0);
    assert(c);
    const struct stack_step triple[] = {
        {"third", NULL, NULL, "CBA"},
        {"activate-a", NULL, NULL, "ACB"},
        {"passive", a, b, "ACB", refresh},
        {"cancel", b, HWND_TOP, "ACB", stack, .action = CANCEL},
        {"bottom-c", c, HWND_BOTTOM, "ABC", stack},
        {"top-c", c, HWND_TOP, "CAB", stack},
        {"c-after-b", c, b, "ABC", stack},
        {"c-after-a", c, a, "ACB", stack},
        {"a-after-b", a, b, "CBA", stack, .action = REPEAT},
    };
    run_steps(a, b, c, triple, ARRAYSIZE(triple));
    DestroyWindow(c);
    DestroyWindow(b);
    DestroyWindow(a);
}

static void placement(BOOL meeting)
{
    RECT rect, saved;
    const int width = 600, height = 460;
    EnumDisplayMonitors(0, NULL, monitor, 0);
    assert(!IsRectEmpty(&work[1]));
    int x = (work[0].left + work[0].right - width) / 2;
    int y = (work[0].top + work[0].bottom - height) / 2;
    HWND root = CreateWindowW(L"WeWorkWindow", L"Source", WS_OVERLAPPEDWINDOW | WS_VISIBLE,
                             work[1].left + 90, work[1].top + 80, 550, 450, 0, 0, 0, 0);
    pump(500);
    assert(SetForegroundWindow(root));
    HWND win = CreateWindowW(L"Qt5158QWindowIcon", L"Meeting", task_style, x, y, width, height, 0, 0, 0, 0);
    assert(win && GetForegroundWindow() == root);
    SetWindowPos(win, HWND_TOP, x, y, width, height, SWP_NOACTIVATE | SWP_SHOWWINDOW);
    pump(500);
    assert(GetWindowRect(win, &rect));
    printf("first %ld %ld\n", rect.left, rect.top);
    assert(rect.left == (work[meeting].left + work[meeting].right - width) / 2);
    assert(rect.top == (work[meeting].top + work[meeting].bottom - height) / 2);
    SetWindowPos(win, HWND_TOP, x, y, width, height, SWP_NOACTIVATE);
    pump(350);
    assert(GetWindowRect(win, &saved) && saved.left == x && saved.top == y);
    ShowWindow(win, SW_HIDE);
    pump(300);
    assert(!IsWindowVisible(win) && SetForegroundWindow(root));
    SetWindowPos(win, NULL, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE | SWP_NOZORDER | SWP_SHOWWINDOW);
    pump(500);
    assert(IsWindowVisible(win) && GetWindowRect(win, &rect));
    printf("reshown %ld %ld\n", rect.left, rect.top);
    assert(EqualRect(&saved, &rect));
    DestroyWindow(win);
    DestroyWindow(root);
}

static void change_scale(void)
{
    const SIZE sizes[] = {{2172, 1300}, {1000, 720}};
    HWND win = CreateWindowW(L"WeWorkWindow", L"Scale", task_style | WS_VISIBLE, 596, 280, 2172, 1328, 0, 0, 0, 0);
    assert(win);
    pump(750);
    for (int i = 0; i < 2; i++) {
        RECT before, after;
        checkpoint(i ? "small100" : "large100");
        pump(800);
        assert(GetDpiForWindow(win) == 192);
        SetWindowPos(win, NULL, 596, 281, sizes[i].cx, sizes[i].cy, SWP_NOACTIVATE | SWP_NOZORDER);
        pump(600);
        assert(GetWindowRect(win, &before));
        assert(before.right - before.left == sizes[i].cx && before.bottom - before.top == sizes[i].cy);
        size_changes = 0;
        track_size = TRUE;
        checkpoint(i ? "small200" : "large200");
        pump(1200);
        track_size = FALSE;
        assert(GetWindowRect(win, &after));
        printf("restored %ldx%ld WM_SIZE=%d\n", after.right - after.left, after.bottom - after.top, size_changes);
        assert(GetDpiForWindow(win) == 192 && !IsZoomed(win) && !IsIconic(win));
        assert(after.right - after.left == sizes[i].cx && after.bottom - after.top == sizes[i].cy);
        assert(!size_changes);
    }
    DestroyWindow(win);
}

static DWORD WINAPI read_desktop(void *output)
{
    const RECT *rect = output;
    HDC screen = GetDC(NULL), target = CreateCompatibleDC(screen);
    int width = rect ? rect->right - rect->left : GetSystemMetrics(SM_CXVIRTUALSCREEN);
    int height = rect ? rect->bottom - rect->top : GetSystemMetrics(SM_CYVIRTUALSCREEN);
    HBITMAP bitmap = CreateCompatibleBitmap(screen, width, height);
    HGDIOBJ old = SelectObject(target, bitmap);
    assert(old && bitmap);
    BOOL result = BitBlt(target, 0, 0, width, height, screen, rect ? rect->left : 0, rect ? rect->top : 0,
                         SRCCOPY | CAPTUREBLT);
    SelectObject(target, old);
    DeleteObject(bitmap);
    DeleteDC(target);
    ReleaseDC(NULL, screen);
    return result;
}

static void read_on_worker(RECT *output)
{
    DWORD result;
    HANDLE thread = CreateThread(NULL, 0, read_desktop, output, 0, NULL);
    assert(thread && WaitForSingleObject(thread, 5000) == WAIT_OBJECT_0);
    assert(GetExitCodeThread(thread, &result) && !result);
    CloseHandle(thread);
}

static HWND create_overlay_tool(const WCHAR *name, HWND shot, DWORD ex_style)
{
    /* These owned top-level tools have no WS_POPUP bit. CreateWindow adds a caption automatically. */
    const DWORD style = WS_CLIPSIBLINGS | WS_CLIPCHILDREN | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX;
    WNDCLASSW wc = {.lpfnWndProc = procedure, .lpszClassName = name};
    assert(RegisterClassW(&wc));
    HWND hwnd = CreateWindowExW(ex_style | WS_EX_TOPMOST, name, L"Tool", style, 0, 0, 320, 320, shot, 0, 0, 0);
    assert(hwnd && SetWindowLongW(hwnd, GWL_STYLE, style));
    assert(GetWindow(hwnd, GW_OWNER) == shot && GetAncestor(hwnd, GA_ROOTOWNER) == hwnd);
    return hwnd;
}

static void overlay_toolbar(HWND shot)
{
    const int width = 940, height = 88;
    int edge = GetSystemMetrics(SM_CXSCREEN);
    RECT rect;
    assert(SetCursorPos(edge + 518, 700));
    pump(100);
    HWND tool = create_overlay_tool(L"WXworkWindow - SnapshotToolbarWindow", shot, 0);
    assert(SetWindowPos(tool, NULL, edge - 422, 726, width, height, SWP_NOACTIVATE | SWP_NOZORDER));
    ShowWindow(tool, SW_SHOW);
    pump(100);
    assert(GetWindowRect(tool, &rect) && rect.left == edge && rect.top == 726);
    assert(rect.right - rect.left == width && rect.bottom - rect.top == height);
    assert(SetCursorPos(edge + 30, 750));
    pump(100);
    HWND panel = create_overlay_tool(L"WXworkWindow", shot, WS_EX_TOOLWINDOW);
    assert(SetWindowPos(panel, NULL, edge - 420, 838, 742, 88, SWP_NOACTIVATE | SWP_NOZORDER));
    ShowWindow(panel, SW_SHOW);
    pump(200);
    assert(GetWindowRect(panel, &rect) && rect.left == edge && rect.right == edge + 742 && rect.top == 838);
    /* The selector takes focus again while both owned windows stay open. */
    for (int i = 0; i < 3; ++i) {
        HWND from = i == 1 ? panel : tool;
        assert(SetForegroundWindow(from));
        SetFocus(from);
        pump(40);
        if (!i) SetFocus(shot);
        else if (i == 1) assert(SetForegroundWindow(shot));
        else assert(SetWindowPos(shot, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE));
        pump(100);
        assert(GetForegroundWindow() == shot);
        assert(WindowFromPoint((POINT){edge + 340, 750}) == tool);
        assert(WindowFromPoint((POINT){edge + 340, 880}) == panel);
    }
    printf("overlay-tools %d %p %p\n", edge, GetPropA(tool, "__wine_x11_whole_window"),
           GetPropA(panel, "__wine_x11_whole_window"));
    checkpoint("tool-hit");
    DestroyWindow(panel);
    assert(SetCursorPos(edge - 30, 700));
    pump(100);
    assert(SetWindowPos(tool, NULL, edge - 140, 720, 0, 0, SWP_NOACTIVATE | SWP_NOZORDER | SWP_NOSIZE));
    assert(GetWindowRect(tool, &rect) && rect.right == edge && rect.top == 720);
    assert(SetWindowPos(tool, NULL, edge + 60, 740, width, height, SWP_NOACTIVATE | SWP_NOZORDER));
    assert(GetWindowRect(tool, &rect) && rect.left == edge + 60 && rect.top == 740);
    assert(GetWindowRect(shot, &rect) && rect.left == 0 && rect.right == GetSystemMetrics(SM_CXVIRTUALSCREEN));
    DestroyWindow(tool);
}

static void overlay(const char *action)
{
    WNDCLASSW wc = {.lpfnWndProc = procedure, .lpszClassName = L"SnapshotWnd"};
    int width = GetSystemMetrics(SM_CXVIRTUALSCREEN), height = GetSystemMetrics(SM_CYVIRTUALSCREEN);
    HWND main = CreateWindowW(L"WeWorkWindow", L"MainWnd", WS_OVERLAPPEDWINDOW | WS_VISIBLE,
                              50, 50, 550, 450, 0, 0, 0, 0);
    assert(main && RegisterClassW(&wc));
    pump(100);
    assert(EnumDisplayMonitors(NULL, NULL, monitor, 0));
    if (!strcmp(action, "worker")) read_on_worker(NULL);
    else {
        BOOL ready = read_desktop(!strcmp(action, "partial") ? &displays[0] : NULL);
        assert(!!ready == !strcmp(action, "ready"));
        if (!strcmp(action, "stale")) pump(100);
        if (!strcmp(action, "renew")) assert(!read_desktop(&displays[0]));
    }
    HWND shot = CreateWindowW(L"SnapshotWnd", L"MainWnd", WS_POPUP, 0, 0, width, height, NULL, 0, 0, 0);
    assert(shot && SetWindowPos(shot, HWND_TOPMOST, 0, 0, width, height, SWP_SHOWWINDOW));
    pump(150);
    printf("overlay %s closed=%d\n", action, closed_window == shot);
    if (!strcmp(action, "cancel") || !strcmp(action, "failed") || !strcmp(action, "revoked")) {
        assert(closed_window == shot && !IsWindow(shot));
        /* Repeating the gesture immediately must start a fresh request. */
        assert(!read_desktop(NULL));
        shot = CreateWindowW(L"SnapshotWnd", L"MainWnd", WS_POPUP, 0, 0, width, height, NULL, 0, 0, 0);
        pump(150);
        assert(shot && closed_window == shot && !IsWindow(shot));
    } else {
        assert(!closed_window && IsWindowVisible(shot));
        if (!strcmp(action, "ready")) overlay_toolbar(shot);
        DestroyWindow(shot);
    }
    assert(IsWindowVisible(main));
    DestroyWindow(main);
}

static void share(const char *action)
{
    WNDCLASSW wc = {.lpfnWndProc = procedure, .lpszClassName = L"Qt5158QWindowToolSaveBits"};
    const RECT *area = &displays[1];
    HWND tracker = NULL;
    assert(RegisterClassW(&wc) && EnumDisplayMonitors(NULL, NULL, monitor, 0));
    assert(!IsRectEmpty(area));
    if (strcmp(action, "preview")) {
        tracker = CreateWindowW(L"Qt5158QWindowIcon", L"screen_share_tracker", WS_POPUP | WS_VISIBLE,
                                area->left, area->top, area->right - area->left, area->bottom - area->top,
                                NULL, 0, 0, 0);
        assert(tracker);
    }
    HWND owner = !strcmp(action, "owned") ? tracker : NULL;
    HWND toolbar = CreateWindowW(wc.lpszClassName, L"共享工具栏", WS_POPUP | WS_VISIBLE,
                                 100, 60, 400, 86, owner, 0, 0, 0);
    const WCHAR *title = !strcmp(action, "duplicate") ? L"共享工具栏" : L"Other";
    HWND other = CreateWindowW(wc.lpszClassName, title, WS_POPUP | WS_VISIBLE, 100, 200, 150, 86, NULL, 0, 0, 0);
    assert(toolbar && other);
    pump(100);
    read_on_worker(!strcmp(action, "mismatch") ? &displays[0] : &displays[1]);
    pump(150);
    printf("share %s closed=%d\n", action, closed_window == toolbar);
    if (!strcmp(action, "cancel") || !strcmp(action, "revoked")) {
        assert(closed_window == toolbar && !IsWindow(toolbar));
    } else {
        assert(!closed_window && IsWindowVisible(toolbar));
        DestroyWindow(toolbar);
    }
    assert(IsWindowVisible(other) && (!tracker || IsWindowVisible(tracker)));
    DestroyWindow(other);
    if (tracker) DestroyWindow(tracker);
}

static void capture(BOOL deadline)
{
    HDC screen = GetDC(NULL), target = CreateCompatibleDC(screen);
    int width = GetSystemMetrics(SM_CXSCREEN), height = GetSystemMetrics(SM_CYSCREEN);
    HBITMAP bitmap = CreateCompatibleBitmap(screen, width, height);
    HGDIOBJ old = SelectObject(target, bitmap);
    assert(old && bitmap);
    if (deadline) {
        ULONGLONG start = GetTickCount64(), elapsed;
        assert(!BitBlt(target, 0, 0, width, height, screen, 0, 0, SRCCOPY | CAPTUREBLT));
        elapsed = GetTickCount64() - start;
        printf("partial frame expired after %llu ms\n", (unsigned long long)elapsed);
        assert(elapsed >= 44000 && elapsed < 55000);
        /* A rapid retry must not reopen the chooser. An idle burst can start a new session. */
        assert(!BitBlt(target, 0, 0, width, height, screen, 0, 0, SRCCOPY | CAPTUREBLT));
        Sleep(2200);
        for (int i = 0; i < 2; ++i) {
            assert(BitBlt(target, 0, 0, width, height, screen, 0, 0, SRCCOPY | CAPTUREBLT));
            assert(GetPixel(target, width - 1, height - 1) == RGB(17, 34, 51));
        }
    } else {
        for (int i = 0; i < 5; i++) {
            assert(!BitBlt(target, 0, 0, width, height, screen, 0, 0, SRCCOPY | CAPTUREBLT));
            GdiFlush();
        }
        checkpoint("reaped");
    }
    SelectObject(target, old);
    DeleteObject(bitmap);
    DeleteDC(target);
    ReleaseDC(NULL, screen);
}

int main(int argc, char **argv)
{
    WNDCLASSW wc = {.lpfnWndProc = procedure, .lpszClassName = L"WeWorkWindow",
                    .hbrBackground = (HBRUSH)(COLOR_WINDOW + 1)};
    assert(argc == 2);
    SetErrorMode(SEM_NOGPFAULTERRORBOX);
    setvbuf(stdout, NULL, _IONBF, 0);
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    assert(RegisterClassW(&wc));
    wc.lpszClassName = L"Qt5158QWindowIcon";
    assert(RegisterClassW(&wc));
    if (!strcmp(argv[1], "stack")) restack();
    else if (!strcmp(argv[1], "meeting")) placement(TRUE);
    else if (!strcmp(argv[1], "other")) placement(FALSE);
    else if (!strncmp(argv[1], "overlay-", 8)) overlay(argv[1] + 8);
    else if (!strncmp(argv[1], "share-", 6)) share(argv[1] + 6);
    else if (!strcmp(argv[1], "scale")) change_scale();
    else if (!strcmp(argv[1], "capture")) capture(FALSE);
    else if (!strcmp(argv[1], "capture-deadline")) capture(TRUE);
    else return 1;
    return 0;
}
