/* Keep painting separate from host state/geometry acknowledgement. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <string.h>

static HWND window, decoration;
static unsigned int callbacks, max_commands, restore_commands, paints;

static void state(const char *phase)
{
    RECT rect, client;
    GetWindowRect(window, &rect);
    GetClientRect(window, &client);
    printf("{\"phase\":\"%s\",\"rect\":[%ld,%ld,%ld,%ld],\"client\":[%ld,%ld,%ld,%ld],"
           "\"maximized\":%d,\"native\":%llu,\"decoration_native\":%llu,"
           "\"callbacks\":%u,\"max_commands\":%u,"
           "\"restore_commands\":%u,\"paints\":%u}\n", phase,
           rect.left, rect.top, rect.right, rect.bottom, client.left, client.top, client.right, client.bottom,
           IsZoomed(window), (unsigned long long)(UINT_PTR)GetPropA(window, "__wine_x11_wm_window"),
           (unsigned long long)(UINT_PTR)GetPropA(decoration, "__wine_x11_wm_window"),
           callbacks, max_commands, restore_commands, paints);
    fflush(stdout);
}

static LRESULT CALLBACK procedure(HWND hwnd, UINT message, WPARAM wp, LPARAM lp)
{
    /* The application redraws the whole body after any size change, including shrinking. */
    if (message == WM_NCCALCSIZE) return wp ? WVR_REDRAW : 0;
    if (message == WM_ERASEBKGND) return 1;
    if (message == WM_PAINT) return 0;
    if (message == WM_WINDOWPOSCHANGED && hwnd == window) callbacks++;
    if (message == WM_SYSCOMMAND)
    {
        if ((wp & 0xfff0) == SC_MAXIMIZE) max_commands++;
        if ((wp & 0xfff0) == SC_RESTORE) restore_commands++;
    }
    if (message == WM_GETMINMAXINFO)
    {
        MINMAXINFO *limits = (MINMAXINFO *)lp;
        limits->ptMaxPosition.x = limits->ptMaxPosition.y = 0;
        limits->ptMaxSize.x = 1600;
        limits->ptMaxSize.y = 960;
        return 0;
    }
    return DefWindowProcA(hwnd, message, wp, lp);
}

static void pump(void)
{
    MSG message;
    DWORD start = GetTickCount();
    do
    {
        /* Process native notifications and queued work while the application owns its paint. */
        while (PeekMessageA(&message, NULL, 0, WM_PAINT - 1, PM_REMOVE)) DispatchMessageA(&message);
        while (PeekMessageA(&message, NULL, WM_PAINT + 1, 0xffffffff, PM_REMOVE)) DispatchMessageA(&message);
        Sleep(1);
    } while (GetTickCount() - start < 100);
}

static void paint(void)
{
    PAINTSTRUCT ps;
    RECT rect;
    HBRUSH brush = CreateSolidBrush(RGB(48, 176, 96));
    InvalidateRect(window, NULL, FALSE);
    BeginPaint(window, &ps);
    GetClientRect(window, &rect);
    FillRect(ps.hdc, &rect, brush);
    DeleteObject(brush);
    EndPaint(window, &ps);
    GdiFlush();
    paints++;
}

int main(void)
{
    WNDCLASSA cls = {.lpfnWndProc = procedure, .lpszClassName = "PaintResumeFixture"};
    char command[32], guard[8];
    if (!GetEnvironmentVariableA("WECOM_PAINT_RESUME_FIXTURE", guard, sizeof(guard)) || strcmp(guard, "1"))
        return 2;
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    if (!RegisterClassA(&cls)) return 3;
    window = CreateWindowExA(0, cls.lpszClassName, "Paint resume regression",
                             WS_POPUP | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_SYSMENU,
                             200, 180, 320, 240, NULL, NULL, NULL, NULL);
    if (!window) return 4;
    ShowWindow(window, SW_SHOW);
    decoration = CreateWindowExA(WS_EX_LAYERED | WS_EX_TOOLWINDOW, cls.lpszClassName, "Paint decoration",
                                  WS_POPUP, 200, 180, 320, 20, window, NULL, NULL, NULL);
    if (!decoration) return 6;
    SetLayeredWindowAttributes(decoration, 0, 255, LWA_ALPHA);
    ShowWindow(decoration, SW_SHOWNOACTIVATE);
    paint();
    pump();
    state("ready");
    while (fgets(command, sizeof(command), stdin))
    {
        command[strcspn(command, "\r\n")] = 0;
        if (!strcmp(command, "quit")) break;
        if (!strcmp(command, "maximize"))
        {
            InvalidateRect(window, NULL, FALSE);
            ShowWindow(window, SW_MAXIMIZE);
        }
        else if (!strcmp(command, "paint")) paint();
        else if (!strcmp(command, "dispatch")) pump();
        else if (!strcmp(command, "paint-dispatch")) { paint(); pump(); }
        else if (!strcmp(command, "finish")) ShowWindow(window, SW_RESTORE);
        else return 5;
        state(command);
    }
    DestroyWindow(window);
    return 0;
}
