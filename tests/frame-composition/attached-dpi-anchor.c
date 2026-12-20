#define WIN32_LEAN_AND_MEAN
#define _WIN32_WINNT 0x0a00
#include <windows.h>
#include <shellscalingapi.h>
#include <stdio.h>
#include <string.h>

static HWND owner, shadow;
static RECT target;
static BOOL refreshing, entered, child_probe, child_refreshed, owner_returned;
static unsigned int callback_depth, owner_callbacks, shadow_callbacks;

static UINT monitor_dpi(void)
{
    DPI_AWARENESS_CONTEXT previous;
    HMONITOR monitor;
    UINT x = 0, y = 0;

    previous = SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    monitor = MonitorFromWindow(owner, MONITOR_DEFAULTTOPRIMARY);
    if (FAILED(GetDpiForMonitor(monitor, MDT_EFFECTIVE_DPI, &x, &y))) ExitProcess(10);
    SetThreadDpiAwarenessContext(previous);
    return x;
}

static unsigned long long property(HWND hwnd, const char *name)
{
    return (unsigned long long)(UINT_PTR)GetPropA(hwnd, name);
}

static void state(const char *phase)
{
    RECT body, layer;

    GetWindowRect(owner, &body);
    GetWindowRect(shadow, &layer);
    printf("{\"phase\":\"%s\",\"owner_rect\":[%ld,%ld,%ld,%ld],\"shadow_rect\":[%ld,%ld,%ld,%ld],"
           "\"target\":[%ld,%ld,%ld,%ld],\"frame\":%llu,\"body\":%llu,\"shadow\":%llu,"
           "\"shadow_frame\":%llu,\"callback_depth\":%u,\"owner_returned\":%d,\"child_refreshed\":%d,"
           "\"owner_callbacks\":%u,\"shadow_callbacks\":%u,\"monitor_dpi\":%u,\"window_dpi\":%u,"
           "\"shadow_dpi\":%u,\"system_aware\":%d}\n", phase,
           body.left, body.top, body.right, body.bottom, layer.left, layer.top, layer.right, layer.bottom,
           target.left, target.top, target.right, target.bottom,
           property(owner, "__wine_x11_wm_window"), property(owner, "__wine_x11_whole_window"),
           property(shadow, "__wine_x11_whole_window"), property(shadow, "__wine_x11_wm_window"),
           callback_depth, owner_returned, child_refreshed, owner_callbacks, shadow_callbacks,
           monitor_dpi(), GetDpiForWindow(owner), GetDpiForWindow(shadow),
           AreDpiAwarenessContextsEqual(GetWindowDpiAwarenessContext(owner), DPI_AWARENESS_CONTEXT_SYSTEM_AWARE));
    fflush(stdout);
}

static void pump(HWND filter)
{
    MSG message;

    while (PeekMessageA(&message, filter, 0, 0, PM_REMOVE))
    {
        TranslateMessage(&message);
        DispatchMessageA(&message);
    }
}

static BOOL until(HWND filter, const BOOL *done)
{
    DWORD start = GetTickCount();

    do
    {
        pump(filter);
        if (*done) return TRUE;
        MsgWaitForMultipleObjects(0, NULL, FALSE, 10, QS_ALLINPUT);
    } while (GetTickCount() - start < 8000);
    return FALSE;
}

static BOOL command_is(const char *expected)
{
    char command[48];

    if (!fgets(command, sizeof(command), stdin)) return FALSE;
    command[strcspn(command, "\r\n")] = 0;
    return !strcmp(command, expected);
}

static LRESULT CALLBACK procedure(HWND hwnd, UINT message, WPARAM wp, LPARAM lp)
{
    if (message == WM_NCCALCSIZE || message == WM_ERASEBKGND) return 0;
    if (message == WM_PAINT)
    {
        PAINTSTRUCT paint;
        RECT rect;
        HBRUSH brush = CreateSolidBrush(hwnd == owner ? RGB(48, 176, 96) : RGB(40, 80, 220));

        BeginPaint(hwnd, &paint);
        GetClientRect(hwnd, &rect);
        FillRect(paint.hdc, &rect, brush);
        DeleteObject(brush);
        EndPaint(hwnd, &paint);
        return 0;
    }
    if (message == WM_WINDOWPOSCHANGED)
    {
        WINDOWPOS *position = (WINDOWPOS *)lp;

        if (hwnd == shadow)
        {
            shadow_callbacks++;
            if (child_probe && (position->flags & SWP_FRAMECHANGED)) child_refreshed = TRUE;
        }
        if (hwnd == owner)
        {
            owner_callbacks++;
            if (refreshing && !entered && (position->flags & SWP_FRAMECHANGED) && monitor_dpi() == 96)
            {
                entered = TRUE;
                callback_depth++;
                GetWindowRect(owner, &target);
                InflateRect(&target, 36, 36);
                if (!SetWindowPos(shadow, NULL, target.left, target.top, target.right - target.left,
                                  target.bottom - target.top, SWP_NOZORDER | SWP_NOACTIVATE)) ExitProcess(7);
                state("pending");
                if (!command_is("child-dpi")) ExitProcess(8);
                child_probe = TRUE;
                if (!until(shadow, &child_refreshed)) ExitProcess(9);
                state("child-dpi");
                if (!command_is("commit")) ExitProcess(8);
                callback_depth--;
            }
        }
    }
    return DefWindowProcA(hwnd, message, wp, lp);
}

int main(void)
{
    WNDCLASSA cls = {.lpfnWndProc = procedure, .lpszClassName = "AttachedDpiAnchorOwner"};
    char command[48], enabled[2];

    if (GetEnvironmentVariableA("WECOM_ATTACHED_DPI_ANCHOR_FIXTURE", enabled, sizeof(enabled)) != 1 ||
        strcmp(enabled, "1")) return 77;
    if (!SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_SYSTEM_AWARE)) return 2;
    if (!RegisterClassA(&cls)) return 3;
    owner = CreateWindowExA(0, cls.lpszClassName, "Attached DPI owner", WS_POPUP | WS_THICKFRAME,
                            200, 200, 320, 240, NULL, NULL, NULL, NULL);
    if (!owner) return 4;
    ShowWindow(owner, SW_SHOW);
    UpdateWindow(owner);
    cls.lpszClassName = "AttachedDpiAnchorShadow";
    if (!RegisterClassA(&cls)) return 3;
    shadow = CreateWindowExA(WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
                             cls.lpszClassName, "Attached DPI shadow", WS_POPUP,
                             164, 164, 392, 312, owner, NULL, NULL, NULL);
    if (!shadow || !SetLayeredWindowAttributes(shadow, 0, 255, LWA_ALPHA)) return 5;
    ShowWindow(shadow, SW_SHOWNOACTIVATE);
    UpdateWindow(shadow);
    GetWindowRect(shadow, &target);
    pump(NULL);
    state("ready");
    while (fgets(command, sizeof(command), stdin))
    {
        command[strcspn(command, "\r\n")] = 0;
        if (!strcmp(command, "quit")) break;
        if (!strcmp(command, "refresh-owner"))
        {
            refreshing = TRUE;
            if (!until(owner, &entered)) return 6;
            refreshing = FALSE;
            owner_returned = TRUE;
            pump(NULL);
            state("committed");
        }
        else if (!strcmp(command, "detach"))
        {
            if (!SetWindowLongPtrA(shadow, GWLP_HWNDPARENT, 0)) return 12;
            if (!SetWindowPos(shadow, NULL, 0, 0, 0, 0,
                              SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)) return 13;
            pump(NULL);
            state("detach");
        }
        else if (!strcmp(command, "state"))
        {
            pump(NULL);
            state("state");
        }
        else return 11;
    }
    DestroyWindow(owner);
    return 0;
}
