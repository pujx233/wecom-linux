#define WIN32_LEAN_AND_MEAN
#define _WIN32_WINNT 0x0a00
#include <windows.h>
#include <shellscalingapi.h>
#include <stdio.h>
#include <string.h>

static HWND window;
static HANDLE command_ready, command_consumed;
static CRITICAL_SECTION command_lock;
static char pending_command[80];
static BOOL held;
static unsigned int pump_rounds, dispatches, dpi_messages, positions, sizes;
static const int initial_width = 2160, initial_height = 1502;

static void report(const char *phase, BOOL result)
{
    RECT rect, client;
    MONITORINFO info = {.cbSize = sizeof(info)};
    DPI_AWARENESS_CONTEXT context;
    HMONITOR monitor;
    UINT x = 0, y = 0;
    HRESULT hr;

    GetWindowRect(window, &rect);
    GetClientRect(window, &client);
    context = SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    monitor = MonitorFromWindow(window, MONITOR_DEFAULTTONEAREST);
    GetMonitorInfoW(monitor, &info);
    hr = GetDpiForMonitor(monitor, MDT_EFFECTIVE_DPI, &x, &y);
    SetThreadDpiAwarenessContext(context);
    printf("{\"phase\":\"%s\",\"result\":%s,\"held\":%s,\"pump_rounds\":%u,\"dispatches\":%u,"
           "\"dpi_messages\":%u,\"positions\":%u,\"sizes\":%u,\"tick\":%llu,\"hwnd\":%llu,"
           "\"frame\":%lu,\"body\":%lu,\"rect\":[%ld,%ld,%ld,%ld],\"client\":[%ld,%ld],"
           "\"window_dpi\":%u,\"effective_monitor_dpi\":[%u,%u],\"dpi_query_ok\":%s,"
           "\"monitor\":[%ld,%ld,%ld,%ld],\"virtual\":[%d,%d,%d,%d],\"system_aware\":%s}\n",
           phase, result ? "true" : "false", held ? "true" : "false", pump_rounds, dispatches,
           dpi_messages, positions, sizes, GetTickCount64(), (unsigned long long)(UINT_PTR)window,
           (unsigned long)(ULONG_PTR)GetPropA(window, "__wine_x11_wm_window"),
           (unsigned long)(ULONG_PTR)GetPropA(window, "__wine_x11_whole_window"),
           rect.left, rect.top, rect.right, rect.bottom, client.right, client.bottom,
           GetDpiForWindow(window), x, y, SUCCEEDED(hr) ? "true" : "false",
           info.rcMonitor.left, info.rcMonitor.top, info.rcMonitor.right, info.rcMonitor.bottom,
           GetSystemMetrics(SM_XVIRTUALSCREEN), GetSystemMetrics(SM_YVIRTUALSCREEN),
           GetSystemMetrics(SM_CXVIRTUALSCREEN), GetSystemMetrics(SM_CYVIRTUALSCREEN),
           AreDpiAwarenessContextsEqual(GetWindowDpiAwarenessContext(window),
                                       DPI_AWARENESS_CONTEXT_SYSTEM_AWARE) ? "true" : "false");
    fflush(stdout);
}

static BOOL set_region(void)
{
    RECT client;
    HRGN region;

    if (!GetClientRect(window, &client)) return FALSE;
    region = CreateRoundRectRgn(0, 0, client.right, client.bottom, 24, 24);
    if (!region) return FALSE;
    if (SetWindowRgn(window, region, TRUE)) return TRUE;
    DeleteObject(region);
    return FALSE;
}

static LRESULT CALLBACK window_proc(HWND hwnd, UINT msg, WPARAM wparam, LPARAM lparam)
{
    if (msg == WM_NCCALCSIZE) return 0;
    if (msg == WM_DPICHANGED) ++dpi_messages;
    if (msg == WM_WINDOWPOSCHANGED) ++positions;
    if (msg == WM_SIZE) ++sizes;
    if (msg == WM_PAINT)
    {
        PAINTSTRUCT paint;
        RECT client;
        HBRUSH brush = CreateSolidBrush(RGB(32, 128, 208));

        GetClientRect(hwnd, &client);
        FillRect(BeginPaint(hwnd, &paint), &client, brush);
        EndPaint(hwnd, &paint);
        DeleteObject(brush);
        return 0;
    }
    return DefWindowProcW(hwnd, msg, wparam, lparam);
}

static BOOL CALLBACK secondary_monitor(HMONITOR monitor, HDC dc, RECT *rect, LPARAM data)
{
    MONITORINFO info = {.cbSize = sizeof(info)};

    (void)dc;
    (void)rect;
    GetMonitorInfoW(monitor, &info);
    if (info.dwFlags & MONITORINFOF_PRIMARY) return TRUE;
    *(RECT *)data = info.rcMonitor;
    return FALSE;
}

static BOOL move_secondary(void)
{
    RECT monitor = {0}, rect;
    DPI_AWARENESS_CONTEXT context;
    HMONITOR target;
    UINT dpi_x = 0, dpi_y = 0;
    int x, y;

    EnumDisplayMonitors(NULL, NULL, secondary_monitor, (LPARAM)&monitor);
    if (IsRectEmpty(&monitor) || !GetWindowRect(window, &rect)) return FALSE;
    target = MonitorFromRect(&monitor, MONITOR_DEFAULTTONULL);
    context = SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    GetDpiForMonitor(target, MDT_EFFECTIVE_DPI, &dpi_x, &dpi_y);
    SetThreadDpiAwarenessContext(context);
    if (!dpi_x || !dpi_y) return FALSE;
    x = monitor.left + MulDiv(1022, GetDpiForWindow(window), dpi_x);
    y = monitor.top + MulDiv(662, GetDpiForWindow(window), dpi_y);
    return SetWindowPos(window, NULL, x, y, initial_width, initial_height, SWP_NOZORDER | SWP_NOACTIVATE);
}

static DWORD WINAPI read_commands(void *unused)
{
    char text[80];

    (void)unused;
    for (;;)
    {
        BOOL eof = !fgets(text, sizeof(text), stdin);

        if (eof) strcpy(text, "quit");
        text[strcspn(text, "\r\n")] = 0;
        EnterCriticalSection(&command_lock);
        strcpy(pending_command, text);
        LeaveCriticalSection(&command_lock);
        SetEvent(command_ready);
        WaitForSingleObject(command_consumed, INFINITE);
        if (eof || !strcmp(text, "quit")) break;
    }
    return 0;
}

int main(void)
{
    WNDCLASSW cls = {.lpfnWndProc = window_proc, .hInstance = GetModuleHandleW(NULL),
                    .lpszClassName = L"StateRefreshDpi"};
    HANDLE reader;
    BOOL running = TRUE;

    if (FAILED(SetProcessDpiAwareness(PROCESS_SYSTEM_DPI_AWARE)) || !RegisterClassW(&cls)) return 1;
    InitializeCriticalSection(&command_lock);
    command_ready = CreateEventW(NULL, FALSE, FALSE, NULL);
    command_consumed = CreateEventW(NULL, FALSE, FALSE, NULL);
    if (!command_ready || !command_consumed) return 2;
    window = CreateWindowW(cls.lpszClassName, L"State refresh DPI", WS_POPUP | WS_THICKFRAME,
                           840, 310, initial_width, initial_height, NULL, NULL, cls.hInstance, NULL);
    if (!window || !set_region()) return 3;
    ShowWindow(window, SW_SHOW);
    UpdateWindow(window);
    report("ready", TRUE);
    reader = CreateThread(NULL, 0, read_commands, NULL, 0, NULL);
    if (!reader) return 4;
    while (running)
    {
        DWORD wait = held ? WaitForSingleObject(command_ready, INFINITE) :
                           MsgWaitForMultipleObjects(1, &command_ready, FALSE, INFINITE, QS_ALLINPUT);

        if (wait == WAIT_OBJECT_0)
        {
            char command[80];
            BOOL ret = TRUE;

            EnterCriticalSection(&command_lock);
            strcpy(command, pending_command);
            LeaveCriticalSection(&command_lock);
            if (!strcmp(command, "hold")) held = TRUE;
            else if (!strcmp(command, "resume")) held = FALSE;
            else if (!strcmp(command, "move")) ret = move_secondary();
            else if (!strcmp(command, "refresh"))
                ret = SetWindowPos(window, NULL, 0, 0, 0, 0,
                                   SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED);
            else if (!strcmp(command, "region")) ret = set_region();
            else if (!strcmp(command, "quit")) running = FALSE;
            else if (strcmp(command, "snapshot")) ret = FALSE;
            report(command, ret);
            SetEvent(command_consumed);
        }
        else if (!held && wait == WAIT_OBJECT_0 + 1)
        {
            MSG msg;

            ++pump_rounds;
            while (PeekMessageW(&msg, NULL, 0, 0, PM_REMOVE))
            {
                ++dispatches;
                TranslateMessage(&msg);
                DispatchMessageW(&msg);
            }
        }
        else return 5;
    }
    DestroyWindow(window);
    WaitForSingleObject(reader, 2000);
    CloseHandle(reader);
    CloseHandle(command_ready);
    CloseHandle(command_consumed);
    DeleteCriticalSection(&command_lock);
    return 0;
}
