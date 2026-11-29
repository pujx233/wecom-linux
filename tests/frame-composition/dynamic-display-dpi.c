#define WIN32_LEAN_AND_MEAN
#define _WIN32_WINNT 0x0a00
#include <windows.h>
#include <windowsx.h>
#include <shellscalingapi.h>
#include <stdio.h>

static DWORD app_thread;
static HWND initial, caption, input_child;
static unsigned int initial_dpi_changes;
static BOOL system_aware;

static LRESULT CALLBACK window_proc(HWND window, UINT msg, WPARAM wparam, LPARAM lparam)
{
    if (msg == WM_NCCALCSIZE) return 0;
    if (msg == WM_DPICHANGED && window == initial) ++initial_dpi_changes;
    if (system_aware && (window == initial || window == input_child))
    {
        if (msg == WM_PAINT)
        {
            PAINTSTRUCT paint;
            HBRUSH brush = CreateSolidBrush(RGB(213, 43, 191));
            RECT button = {130, 92, 250, 148};

            if (window == input_child) GetClientRect(window, &button);
            FillRect(BeginPaint(window, &paint), &button, brush);
            EndPaint(window, &paint);
            DeleteObject(brush);
            return 0;
        }
        if (msg == WM_LBUTTONUP)
        {
            POINT cursor;

            GetCursorPos(&cursor);
            ScreenToClient(window, &cursor);
            printf("{\"click\":[%d,%d],\"cursor\":[%ld,%ld]}\n",
                   GET_X_LPARAM(lparam), GET_Y_LPARAM(lparam), cursor.x, cursor.y);
            fflush(stdout);
        }
    }
    return DefWindowProcW(window, msg, wparam, lparam);
}

static DWORD WINAPI read_commands(void *unused)
{
    int command;

    (void)unused;
    while ((command = getchar()) != EOF)
    {
        if (command != 'n' && command != 's' && command != 'q') continue;
        if (!PostThreadMessageW(app_thread, WM_APP, command, 0) || command == 'q') break;
    }
    return 0;
}

static HWND create_window(void)
{
    HMONITOR monitor = MonitorFromPoint((POINT){70, 70}, MONITOR_DEFAULTTOPRIMARY);
    HWND window;
    UINT x, y;
    RECT rect;

    if (FAILED(GetDpiForMonitor(monitor, MDT_EFFECTIVE_DPI, &x, &y))) return NULL;
    window = CreateWindowExW(0, L"DynamicDisplayDpi", L"Dynamic display DPI", WS_POPUP | WS_CAPTION | WS_VISIBLE,
                            70, 70, MulDiv(962, x, 96), MulDiv(642, y, 96), NULL, NULL, GetModuleHandleW(NULL), NULL);
    if (!window) return NULL;
    UpdateWindow(window);
    GetClientRect(window, &rect);
    printf("{\"monitor_dpi\":%u,\"window_dpi\":%u,\"client\":[%ld,%ld],\"xid\":%lu,"
           "\"initial_dpi_changes\":%u}\n", x, GetDpiForWindow(window), rect.right, rect.bottom,
           (unsigned long)(ULONG_PTR)GetPropA(window, "__wine_x11_whole_window"), initial_dpi_changes);
    fflush(stdout);
    return window;
}

static BOOL report_system_window(void)
{
    HMONITOR monitor;
    RECT rect, client;
    POINT pointer;
    UINT x, y;
    DPI_AWARENESS_CONTEXT context;
    BOOL ret;

    GetWindowRect(initial, &rect);
    GetClientRect(initial, &client);
    context = SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    monitor = MonitorFromWindow(initial, MONITOR_DEFAULTTONEAREST);
    ret = SUCCEEDED(GetDpiForMonitor(monitor, MDT_EFFECTIVE_DPI, &x, &y));
    ret &= GetPhysicalCursorPos(&pointer);
    SetThreadDpiAwarenessContext(context);
    if (!ret) return FALSE;
    printf("{\"monitor_dpi\":%u,\"window_dpi\":%u,\"client\":[%ld,%ld],\"position\":[%ld,%ld],"
           "\"pointer\":[%ld,%ld],\"xid\":%lu,\"frame\":%lu,\"caption\":%lu,\"initial_dpi_changes\":%u}\n",
           x, GetDpiForWindow(initial), client.right, client.bottom, rect.left, rect.top, pointer.x, pointer.y,
           (unsigned long)(ULONG_PTR)GetPropA(initial, "__wine_x11_whole_window"),
           (unsigned long)(ULONG_PTR)GetPropA(initial, "__wine_x11_wm_window"),
           (unsigned long)(ULONG_PTR)GetPropA(caption, "__wine_x11_whole_window"), initial_dpi_changes);
    fflush(stdout);
    return TRUE;
}

static BOOL create_system_window(WNDCLASSW cls)
{
    HRGN region;
    HWND container;

    initial = CreateWindowW(cls.lpszClassName, L"Existing DPI window", WS_POPUP | WS_THICKFRAME,
                            320, 200, 440, 340, NULL, NULL, cls.hInstance, NULL);
    if (!initial) return FALSE;
    region = CreateRoundRectRgn(0, 0, 440, 340, 24, 24);
    if (!SetWindowRgn(initial, region, TRUE)) DeleteObject(region);
    ShowWindow(initial, SW_SHOW);
    container = CreateWindowW(cls.lpszClassName, NULL, WS_CHILD | WS_VISIBLE, 160, 99, 160, 100,
                              initial, NULL, cls.hInstance, NULL);
    if (!container) return FALSE;
    input_child = CreateWindowW(cls.lpszClassName, NULL, WS_CHILD | WS_VISIBLE, 10, 1, 100, 75,
                                container, NULL, cls.hInstance, NULL);
    if (!input_child) return FALSE;
    UpdateWindow(initial);
    UpdateWindow(input_child);

    cls.lpszClassName = L"DynamicDisplayDpiCaption";
    if (!RegisterClassW(&cls)) return FALSE;
    caption = CreateWindowExW(WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE, cls.lpszClassName,
                              L"Owned caption", WS_POPUP, 320, 200, 440, 26, initial, NULL, cls.hInstance, NULL);
    if (!caption || !SetLayeredWindowAttributes(caption, 0, 255, LWA_ALPHA)) return FALSE;
    ShowWindow(caption, SW_SHOWNOACTIVATE);
    UpdateWindow(caption);
    if (!GetPropA(initial, "__wine_x11_wm_window") ||
        GetPropA(initial, "__wine_x11_wm_window") != GetPropA(caption, "__wine_x11_wm_window")) return FALSE;
    return report_system_window();
}

int main(int argc, char **argv)
{
    WNDCLASSW cls = {.lpfnWndProc = window_proc, .hInstance = GetModuleHandleW(NULL),
                     .lpszClassName = L"DynamicDisplayDpi", .hbrBackground = (HBRUSH)(COLOR_WINDOW + 1)};
    HWND current = NULL;
    HANDLE input;
    MSG msg;

    system_aware = argc == 2 && !lstrcmpA(argv[1], "system");
    if (!SetProcessDpiAwarenessContext(system_aware ? DPI_AWARENESS_CONTEXT_SYSTEM_AWARE :
                                                    DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)) return 1;
    if (!RegisterClassW(&cls)) return 1;
    app_thread = GetCurrentThreadId();
    if (system_aware ? !create_system_window(cls) : !(initial = create_window())) return 2;
    if (!(input = CreateThread(NULL, 0, read_commands, NULL, 0, NULL))) return 3;
    while (GetMessageW(&msg, NULL, 0, 0) > 0)
    {
        if (msg.hwnd || msg.message != WM_APP) DispatchMessageW(&msg);
        else if (msg.wParam == 'q') break;
        else if (system_aware)
        {
            if (!report_system_window()) return 4;
        }
        else if (msg.wParam == 'n')
        {
            if (current) DestroyWindow(current);
            if (!(current = create_window())) return 4;
        }
    }
    CloseHandle(input);
    return 0;
}
