#define _WIN32_WINNT 0x0a00
#include <windows.h>
#include <stdio.h>
#include <string.h>

static HWND window;
static RECT normal_rect = {180, 150, 980, 650};
static BOOL layout_on_size, in_layout;

static void state(const char *event)
{
    RECT rect;
    MONITORINFO info = {.cbSize = sizeof(info)};
    GetWindowRect(window, &rect);
    GetMonitorInfoA(MonitorFromWindow(window, MONITOR_DEFAULTTONEAREST), &info);
    printf("{\"event\":\"%s\",\"hwnd\":%lu,\"body\":%lu,\"frame\":%lu,"
           "\"style\":%lu,\"maximized\":%d,\"minimized\":%d,\"rect\":[%ld,%ld,%ld,%ld],"
           "\"monitor\":[%ld,%ld,%ld,%ld],\"work\":[%ld,%ld,%ld,%ld],"
           "\"normal\":[%ld,%ld,%ld,%ld]}\n", event,
           (unsigned long)(ULONG_PTR)window,
           (unsigned long)(ULONG_PTR)GetPropA(window, "__wine_x11_whole_window"),
           (unsigned long)(ULONG_PTR)GetPropA(window, "__wine_x11_wm_window"),
           (DWORD)GetWindowLongA(window, GWL_STYLE), IsZoomed(window), IsIconic(window),
           rect.left, rect.top, rect.right, rect.bottom,
           info.rcMonitor.left, info.rcMonitor.top, info.rcMonitor.right, info.rcMonitor.bottom,
           info.rcWork.left, info.rcWork.top, info.rcWork.right, info.rcWork.bottom,
           normal_rect.left, normal_rect.top, normal_rect.right, normal_rect.bottom);
    fflush(stdout);
}

static LRESULT CALLBACK procedure(HWND hwnd, UINT message, WPARAM wparam, LPARAM lparam)
{
    if (message == WM_NCCALCSIZE) return 0;
    if (message == WM_GETMINMAXINFO)
    {
        MONITORINFO info = {.cbSize = sizeof(info)};
        MINMAXINFO *limits = (void *)lparam;
        GetMonitorInfoA(MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST), &info);
        limits->ptMaxPosition.x = info.rcWork.left - info.rcMonitor.left;
        limits->ptMaxPosition.y = info.rcWork.top - info.rcMonitor.top;
        limits->ptMaxSize.x = info.rcWork.right - info.rcWork.left;
        limits->ptMaxSize.y = info.rcWork.bottom - info.rcWork.top;
        return 0;
    }
    if (message == WM_PAINT)
    {
        PAINTSTRUCT paint;
        HDC dc = BeginPaint(hwnd, &paint);
        FillRect(dc, &paint.rcPaint, (HBRUSH)(COLOR_WINDOW + 1));
        EndPaint(hwnd, &paint);
        return 0;
    }
    if (message == WM_SIZE && layout_on_size && !in_layout)
    {
        RECT rect;
        in_layout = TRUE;
        GetWindowRect(hwnd, &rect);
        SetWindowPos(hwnd, NULL, rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top,
                     SWP_NOACTIVATE | SWP_NOZORDER);
        in_layout = FALSE;
    }
    if (message == WM_SYSCOMMAND)
    {
        printf("{\"event\":\"syscommand\",\"command\":%u}\n", (unsigned)(wparam & 0xfff0));
        fflush(stdout);
    }
    if (message == WM_APP)
    {
        if (wparam == 's') state("state");
        else if (wparam == 'm') ShowWindow(hwnd, SW_MAXIMIZE);
        else if (wparam == 'h') ShowWindow(hwnd, SW_HIDE);
        else if (wparam == 'i') ShowWindow(hwnd, SW_MINIMIZE);
        else if (wparam == 'r') ShowWindow(hwnd, SW_RESTORE);
        else if (wparam == 'a') ShowWindow(hwnd, SW_SHOWNOACTIVATE);
        else if (wparam == 'g')
        {
            RECT rect;
            GetWindowRect(hwnd, &rect);
            SetWindowPos(hwnd, NULL, rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top,
                         SWP_NOACTIVATE | SWP_NOZORDER);
        }
        else if (wparam == 'q') PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcA(hwnd, message, wparam, lparam);
}

static DWORD WINAPI commands(void *unused)
{
    char line[64];
    (void)unused;
    while (fgets(line, sizeof(line), stdin)) PostMessageA(window, WM_APP, line[0], 0);
    return 0;
}

int main(int argc, char **argv)
{
    WNDCLASSA cls = {.lpfnWndProc = procedure, .hInstance = GetModuleHandleA(NULL),
                    .lpszClassName = "WeComStateIssueRegression"};
    DWORD style = WS_THICKFRAME | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX |
                  WS_CLIPCHILDREN | WS_CLIPSIBLINGS;
    MSG message;
    const char *mode = argc > 1 ? argv[1] : "normal";
    layout_on_size = strstr(mode, "callback") != NULL;
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    if (!strcmp(mode, "workarea-max"))
    {
        MONITORINFO info = {.cbSize = sizeof(info)};
        GetMonitorInfoA(MonitorFromPoint((POINT){0, 0}, MONITOR_DEFAULTTOPRIMARY), &info);
        normal_rect = info.rcWork;
    }
    RegisterClassA(&cls);
    if (!strcmp(mode, "create-max")) style |= WS_MAXIMIZE;
    window = CreateWindowExA(0, cls.lpszClassName, "Window state regression", style,
                             normal_rect.left, normal_rect.top, normal_rect.right - normal_rect.left,
                             normal_rect.bottom - normal_rect.top, NULL, NULL, cls.hInstance, NULL);
    if (!window) return 2;
    SetWindowLongA(window, GWL_STYLE, GetWindowLongA(window, GWL_STYLE) & ~WS_CAPTION);
    SetWindowPos(window, NULL, 0, 0, 0, 0,
                 SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOZORDER | SWP_FRAMECHANGED);
    if (!strcmp(mode, "style-max")) SetWindowLongA(window, GWL_STYLE, style | WS_MAXIMIZE);
    if (!strncmp(mode, "placement-max", 13))
    {
        WINDOWPLACEMENT placement = {.length = sizeof(placement)};
        GetWindowPlacement(window, &placement);
        placement.showCmd = SW_SHOWMAXIMIZED;
        SetWindowPlacement(window, &placement);
    }
    else ShowWindow(window, !strncmp(mode, "show-max", 8) || !strcmp(mode, "workarea-max") ? SW_MAXIMIZE : SW_SHOW);
    if (strstr(mode, "layout"))
    {
        RECT rect;
        GetWindowRect(window, &rect);
        SetWindowPos(window, NULL, rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top,
                     SWP_NOACTIVATE | SWP_NOZORDER);
    }
    UpdateWindow(window);
    state("ready");
    CloseHandle(CreateThread(NULL, 0, commands, NULL, 0, NULL));
    while (GetMessageA(&message, NULL, 0, 0) > 0)
    {
        TranslateMessage(&message);
        DispatchMessageA(&message);
    }
    DestroyWindow(window);
    return 0;
}
