#define _WIN32_WINNT 0x0a00
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <string.h>

static HWND body, shadow;
static BOOL api_ok = TRUE;

static void position_shadow(void)
{
    RECT rect;

    if (!shadow) return;
    GetWindowRect(body, &rect);
    api_ok &= SetWindowPos(shadow, NULL, rect.left - 10, rect.top - 10,
                          rect.right - rect.left + 20, rect.bottom - rect.top + 20,
                          SWP_NOZORDER | SWP_NOACTIVATE);
}

static LRESULT CALLBACK procedure(HWND hwnd, UINT message, WPARAM wp, LPARAM lp)
{
    if (message == WM_NCCALCSIZE || message == WM_ERASEBKGND) return 0;
    if (message == WM_GETMINMAXINFO)
    {
        MINMAXINFO *limits = (MINMAXINFO *)lp;
        limits->ptMaxPosition.x = limits->ptMaxPosition.y = 0;
        limits->ptMaxSize.x = 1600;
        limits->ptMaxSize.y = 960;
        return 0;
    }
    if (message == WM_WINDOWPOSCHANGED && hwnd == body) position_shadow();
    if (message == WM_PAINT)
    {
        PAINTSTRUCT paint;
        HDC dc = BeginPaint(hwnd, &paint);
        HBRUSH brush = CreateSolidBrush(hwnd == body ? RGB(20, 180, 60) : RGB(40, 40, 40));

        FillRect(dc, &paint.rcPaint, brush);
        DeleteObject(brush);
        EndPaint(hwnd, &paint);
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
        while (PeekMessageA(&message, NULL, 0, 0, PM_REMOVE)) DispatchMessageA(&message);
        MsgWaitForMultipleObjects(0, NULL, FALSE, 5, QS_ALLINPUT);
    } while (GetTickCount() - start < 150);
}

static void state(const char *phase)
{
    RECT rect;
    HANDLE frame = GetPropA(body, "__wine_x11_wm_window");
    HANDLE whole = GetPropA(body, "__wine_x11_whole_window");

    GetWindowRect(body, &rect);
    printf("{\"phase\":\"%s\",\"rect\":[%ld,%ld,%ld,%ld],\"frame\":%llu,\"body\":%llu,"
           "\"visible\":%d,\"maximized\":%d,\"api_ok\":%d,\"shadow_frame\":%llu}\n", phase,
           rect.left, rect.top, rect.right, rect.bottom,
           (unsigned long long)(UINT_PTR)(frame ? frame : whole), (unsigned long long)(UINT_PTR)whole,
           IsWindowVisible(body), IsZoomed(body), api_ok,
           (unsigned long long)(UINT_PTR)GetPropA(shadow, "__wine_x11_wm_window"));
    fflush(stdout);
}

int main(int argc, char **argv)
{
    WNDCLASSA cls = {.lpfnWndProc = procedure, .lpszClassName = "FrameRemapBody"};
    char command[32], guard[8];

    if (argc != 3 || (strcmp(argv[1], "plain") && strcmp(argv[1], "shadow")) ||
        (strcmp(argv[2], "normal") && strcmp(argv[2], "initial-move") &&
         strcmp(argv[2], "pending-map") && strcmp(argv[2], "pending-map-clean") &&
         strcmp(argv[2], "pending-map-stale"))) return 1;
    if (!GetEnvironmentVariableA("WECOM_FRAME_REMAP_FIXTURE", guard, sizeof(guard)) || strcmp(guard, "1"))
        return 2;
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    if (!RegisterClassA(&cls)) return 3;
    cls.lpszClassName = "FrameRemapDecoration";
    if (!RegisterClassA(&cls)) return 3;
    if (!strncmp(argv[2], "pending-map", 11))
        body = CreateWindowExA(0, "FrameRemapBody", "Frame remap regression", WS_POPUP | WS_SYSMENU,
                               400, 300, 240, 160, NULL, NULL, NULL, NULL);
    else
        body = CreateWindowExA(0, "FrameRemapBody", "Frame remap regression",
                               WS_POPUP | WS_THICKFRAME | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX,
                               200, 180, 320, 240, NULL, NULL, NULL, NULL);
    if (!body) return 4;
    if (!strcmp(argv[1], "shadow") && strncmp(argv[2], "pending-map", 11))
    {
        shadow = CreateWindowExA(WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
                                 "FrameRemapDecoration", "Frame decoration", WS_POPUP,
                                 190, 170, 340, 260, body, NULL, NULL, NULL);
        if (!shadow || !SetLayeredWindowAttributes(shadow, 0, 180, LWA_ALPHA)) return 5;
    }
    if (!strcmp(argv[2], "initial-move"))
        api_ok &= SetWindowPos(body, NULL, 650, 320, 380, 280, SWP_NOZORDER | SWP_NOACTIVATE);
    if (strcmp(argv[2], "pending-map-clean") && strcmp(argv[2], "pending-map-stale"))
    {
        ShowWindow(body, SW_SHOW);
        UpdateWindow(body);
    }
    if (shadow)
    {
        ShowWindow(shadow, SW_SHOWNOACTIVATE);
        UpdateWindow(shadow);
    }
    if (strcmp(argv[2], "pending-map-stale")) pump();
    state("ready");
    while (fgets(command, sizeof(command), stdin))
    {
        command[strcspn(command, "\r\n")] = 0;
        if (!strcmp(command, "quit")) break;
        if (!strcmp(command, "attach"))
        {
            RECT rect;
            GetWindowRect(body, &rect);
            shadow = CreateWindowExA(WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
                "FrameRemapDecoration", "Frame decoration", WS_POPUP,
                rect.left - 10, rect.top - 10, rect.right - rect.left + 20, rect.bottom - rect.top + 20,
                body, NULL, NULL, NULL);
            api_ok &= shadow && SetLayeredWindowAttributes(shadow, 0, 180, LWA_ALPHA);
            ShowWindow(shadow, SW_SHOWNOACTIVATE);
            UpdateWindow(shadow);
        }
        else if (!strcmp(command, "hide")) ShowWindow(body, SW_HIDE);
        else if (!strcmp(command, "show"))
        {
            ShowWindow(body, SW_SHOW);
            UpdateWindow(body);
            if (shadow)
            {
                ShowWindow(shadow, SW_SHOWNOACTIVATE);
                UpdateWindow(shadow);
            }
        }
        else if (!strcmp(command, "move-pending"))
        {
            api_ok &= SetWindowPos(body, NULL, 420, 320, 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE);
            api_ok &= SetWindowPos(body, NULL, 400, 300, 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE);
        }
        else if (!strcmp(command, "move-hidden"))
            api_ok &= SetWindowPos(body, NULL, 650, 320, 380, 280, SWP_NOZORDER | SWP_NOACTIVATE);
        else if (!strcmp(command, "maximize")) ShowWindow(body, SW_MAXIMIZE);
        else if (!strcmp(command, "restore")) ShowWindow(body, SW_RESTORE);
        else if (strcmp(command, "dispatch")) return 6;
        pump();
        state(command);
    }
    DestroyWindow(body);
    return api_ok ? 0 : 7;
}
