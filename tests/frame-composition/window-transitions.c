/* Observe Win32 state while the controller checks the corresponding native frame. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <assert.h>
#include <stdio.h>
#include <string.h>

static const DWORD task_style = WS_POPUP | WS_THICKFRAME | WS_SYSMENU | WS_MAXIMIZEBOX | WS_MINIMIZEBOX;
static RECT work[2];
static BOOL track_size;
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
    if (msg == WM_SIZE && track_size) ++size_changes;
    return DefWindowProcW(hwnd, msg, wp, lp);
}

static BOOL CALLBACK monitor(HMONITOR id, HDC dc, LPRECT rect, LPARAM param)
{
    MONITORINFO info = {.cbSize = sizeof(info)};
    assert(GetMonitorInfoW(id, &info));
    work[!(info.dwFlags & MONITORINFOF_PRIMARY)] = info.rcWork;
    return TRUE;
}

static void restack(void)
{
    HWND a = CreateWindowW(L"WeWorkWindow", L"A", task_style | WS_VISIBLE, 120, 150, 480, 400, 0, 0, 0, 0);
    pump(400);
    HWND b = CreateWindowW(L"WeWorkWindow", L"B", task_style | WS_VISIBLE, 260, 250, 480, 400, 0, 0, 0, 0);
    assert(a && b);
    pump(650);
    printf("frames %p %p\n", GetPropA(a, "__wine_x11_wm_window"), GetPropA(b, "__wine_x11_wm_window"));
    for (int i = 0; i < 5; i++) {
        HWND top = i % 2 ? a : b;
        if (i) assert(SetWindowPos(top, HWND_TOP, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE));
        pump(300);
        HWND first = GetTopWindow(NULL);
        while (first && first != a && first != b) first = GetWindow(first, GW_HWNDNEXT);
        assert(first == top && GetForegroundWindow() == b);
        char step[] = "top0";
        step[3] += i;
        checkpoint(step);
    }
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
    else if (!strcmp(argv[1], "scale")) change_scale();
    else if (!strcmp(argv[1], "capture")) capture(FALSE);
    else if (!strcmp(argv[1], "capture-deadline")) capture(TRUE);
    else return 1;
    return 0;
}
