#define _WIN32_WINNT 0x0a00
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <shellscalingapi.h>
#include <stdio.h>
#include <string.h>

static HWND body;
static BOOL api_ok = TRUE;
static unsigned int position_callbacks, moves, sizes;

static LRESULT CALLBACK procedure(HWND hwnd, UINT message, WPARAM wp, LPARAM lp)
{
    if (message == WM_NCCALCSIZE) return 0;
    if (message == WM_WINDOWPOSCHANGED) position_callbacks++;
    if (message == WM_MOVE) moves++;
    if (message == WM_SIZE) sizes++;
    return DefWindowProcA(hwnd, message, wp, lp);
}

static void pump(void)
{
    MSG message;
    DWORD start = GetTickCount();
    unsigned int count = 0;

    do
    {
        while (count < 128 && PeekMessageA(&message, NULL, 0, 0, PM_REMOVE))
        {
            count++;
            DispatchMessageA(&message);
        }
        if (count < 128) MsgWaitForMultipleObjects(0, NULL, FALSE, 5, QS_ALLINPUT);
    } while (count < 128 && GetTickCount() - start < 150);
}

static void state(const char *phase)
{
    DPI_AWARENESS_CONTEXT target_context = GetWindowDpiAwarenessContext(body);
    DPI_AWARENESS_CONTEXT previous = SetThreadDpiAwarenessContext(target_context);
    HANDLE whole = GetPropA(body, "__wine_x11_whole_window");
    HANDLE frame = GetPropA(body, "__wine_x11_wm_window");
    UINT default_x = 0, default_y = 0, raw_x = 0, raw_y = 0;
    HMONITOR monitor;
    RECT rect;

    api_ok &= GetWindowRect(body, &rect);
    SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    monitor = MonitorFromWindow(body, MONITOR_DEFAULTTONEAREST);
    api_ok &= SUCCEEDED(GetDpiForMonitor(monitor, MDT_EFFECTIVE_DPI, &default_x, &default_y));
    api_ok &= SUCCEEDED(GetDpiForMonitor(monitor, MDT_RAW_DPI, &raw_x, &raw_y));
    SetThreadDpiAwarenessContext(previous);
    printf("{\"phase\":\"%s\",\"rect\":[%ld,%ld,%ld,%ld],\"frame\":%llu,\"body\":%llu,"
           "\"window_dpi\":%u,\"monitor_default_dpi\":[%u,%u],\"monitor_raw_dpi\":[%u,%u],"
           "\"border\":[%d,%d],\"window_awareness\":%d,\"pump_awareness\":%d,\"position_callbacks\":%u,"
           "\"moves\":%u,\"sizes\":%u,\"api_ok\":%d}\n", phase,
           rect.left, rect.top, rect.right, rect.bottom,
           (unsigned long long)(UINT_PTR)(frame ? frame : whole), (unsigned long long)(UINT_PTR)whole,
           GetDpiForWindow(body), default_x, default_y, raw_x, raw_y,
           GetSystemMetricsForDpi(SM_CXSIZEFRAME, raw_x), GetSystemMetricsForDpi(SM_CYSIZEFRAME, raw_y),
           GetAwarenessFromDpiAwarenessContext(target_context),
           GetAwarenessFromDpiAwarenessContext(GetThreadDpiAwarenessContext()),
           position_callbacks, moves, sizes, api_ok);
    fflush(stdout);
}

int main(int argc, char **argv)
{
    WNDCLASSA cls = {.lpfnWndProc = procedure, .lpszClassName = "OddGeometryBody"};
    DPI_AWARENESS_CONTEXT context;
    char command[32], guard[8];

    if (argc != 2) return 1;
    if (!strcmp(argv[1], "unaware")) context = DPI_AWARENESS_CONTEXT_UNAWARE;
    else if (!strcmp(argv[1], "system")) context = DPI_AWARENESS_CONTEXT_SYSTEM_AWARE;
    else if (!strcmp(argv[1], "pm")) context = DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2;
    else return 1;
    if (!GetEnvironmentVariableA("WECOM_ODD_GEOMETRY_FIXTURE", guard, sizeof(guard)) || strcmp(guard, "1"))
        return 2;
    if (!SetProcessDpiAwarenessContext(context) || !RegisterClassA(&cls)) return 3;
    body = CreateWindowExA(0, cls.lpszClassName, "Odd host geometry regression",
                           WS_POPUP | WS_THICKFRAME | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX,
                           200, 180, 320, 240, NULL, NULL, NULL, NULL);
    if (!body) return 4;
    ShowWindow(body, SW_SHOW);
    UpdateWindow(body);
    pump();
    state("ready");
    while (fgets(command, sizeof(command), stdin))
    {
        command[strcspn(command, "\r\n")] = 0;
        if (!strcmp(command, "quit")) break;
        if (!strcmp(command, "pump-pm"))
            api_ok &= SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2) != NULL;
        else if (!strcmp(command, "app-move"))
        {
            DPI_AWARENESS_CONTEXT previous = SetThreadDpiAwarenessContext(GetWindowDpiAwarenessContext(body));
            api_ok &= SetWindowPos(body, NULL, 410, 230, 311, 257, SWP_NOZORDER | SWP_NOACTIVATE);
            SetThreadDpiAwarenessContext(previous);
        }
        else if (strcmp(command, "dispatch")) return 5;
        pump();
        state(command);
    }
    DestroyWindow(body);
    return api_ok ? 0 : 6;
}
