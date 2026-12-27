#define WIN32_LEAN_AND_MEAN
#define _WIN32_WINNT 0x0a00
#include <windows.h>
#include <windowsx.h>
#include <shellscalingapi.h>
#include <stdio.h>

static DWORD app_thread;
static HWND initial, caption, container, input_child;
static unsigned int initial_dpi_changes;
static unsigned int restore_commands, application_restores;
static UINT base_dpi = 192, previous_dpi;
static BOOL system_aware, external_caption, existing_window, with_caption;
static SIZE unexpected_client_size;
static struct
{
    UINT old_dpi, new_dpi, inside[3];
    RECT before, suggested, normal;
    UINT show;
    BOOL iconic, zoomed;
} changes[8];
static unsigned int change_count;

static int scale(int value)
{
    return system_aware ? value : MulDiv(value, GetDpiForWindow(initial), base_dpi);
}

static void layout(void)
{
    if (!container || !input_child || system_aware) return;
    SetWindowPos(container, NULL, scale(40), scale(40), scale(160), scale(130), SWP_NOZORDER | SWP_NOACTIVATE);
    SetWindowPos(input_child, NULL, scale(20), scale(20), scale(80), scale(60), SWP_NOZORDER | SWP_NOACTIVATE);
}

static LRESULT CALLBACK window_proc(HWND window, UINT msg, WPARAM wparam, LPARAM lparam)
{
    if (msg == WM_NCCALCSIZE) return 0;
    if (window == initial && msg == WM_SYSCOMMAND && (wparam & 0xfff0) == SC_RESTORE) restore_commands++;
    if (msg == WM_WINDOWPOSCHANGED && (external_caption || !system_aware) && window == initial && caption)
    {
        RECT rect;
        int margin = external_caption ? scale(16) : 0;
        GetWindowRect(initial, &rect);
        SetWindowPos(caption, NULL, rect.left - margin, rect.top - margin,
                     rect.right - rect.left + 2 * margin, scale(26) + margin, SWP_NOZORDER | SWP_NOACTIVATE);
    }
    if (msg == WM_DPICHANGED && window == initial)
    {
        RECT *suggested = (RECT *)lparam;
        ++initial_dpi_changes;
        if (!system_aware)
        {
            if (change_count < ARRAYSIZE(changes))
            {
                WINDOWPLACEMENT placement = {.length = sizeof(placement)};
                changes[change_count].old_dpi = previous_dpi;
                changes[change_count].new_dpi = LOWORD(wparam);
                changes[change_count].inside[0] = GetDpiForWindow(initial);
                changes[change_count].inside[1] = GetDpiForWindow(container);
                changes[change_count].inside[2] = GetDpiForWindow(input_child);
                GetWindowRect(initial, &changes[change_count].before);
                changes[change_count].suggested = *suggested;
                GetWindowPlacement(initial, &placement);
                changes[change_count].normal = placement.rcNormalPosition;
                changes[change_count].show = placement.showCmd;
                changes[change_count].iconic = IsIconic(initial);
                changes[change_count].zoomed = IsZoomed(initial);
                ++change_count;
            }
            previous_dpi = LOWORD(wparam);
            SetWindowPos(window, NULL, suggested->left, suggested->top,
                         suggested->right - suggested->left, suggested->bottom - suggested->top,
                         SWP_NOZORDER | SWP_NOACTIVATE);
            layout();
            return 0;
        }
    }
    if (msg == WM_SIZE && window == initial)
    {
        int width = LOWORD(lparam), height = HIWORD(lparam);

        if (existing_window && wparam == SIZE_RESTORED && !unexpected_client_size.cx &&
            (width != 440 || height != 340) && (system_aware || width != 220 || height != 170))
            unexpected_client_size = (SIZE){width, height};
        layout();
    }
    if (existing_window && (window == initial || window == input_child || (!system_aware && window == container)))
    {
        if (msg == WM_PAINT)
        {
            PAINTSTRUCT paint;
            COLORREF color = system_aware ? RGB(213, 43, 191) : window == initial ? RGB(23, 181, 61) :
                             window == container ? RGB(213, 43, 191) : RGB(41, 92, 215);
            HBRUSH brush = CreateSolidBrush(color);
            RECT button = {scale(130), scale(92), scale(250), scale(148)};

            if (!system_aware || window == input_child) GetClientRect(window, &button);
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
        if (command != 'n' && command != 's' && command != 'q' && command != 'x' &&
            command != 'm' && command != 'r' && command != 'p' && command != 'u')
            continue;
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
    if (!initial)
    {
        initial = window;
        previous_dpi = GetDpiForWindow(initial);
    }
    UpdateWindow(window);
    GetClientRect(window, &rect);
    printf("{\"monitor_dpi\":%u,\"window_dpi\":%u,\"client\":[%ld,%ld],\"xid\":%lu,"
           "\"initial_hwnd\":%llu,\"is_pm_v1\":%d,\"is_pm_v2\":%d,\"initial_dpi_changes\":%u}\n",
           x, GetDpiForWindow(window), rect.right, rect.bottom,
           (unsigned long)(ULONG_PTR)GetPropA(window, "__wine_x11_whole_window"),
           (unsigned long long)(UINT_PTR)initial,
           AreDpiAwarenessContextsEqual(GetWindowDpiAwarenessContext(window), DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE),
           AreDpiAwarenessContextsEqual(GetWindowDpiAwarenessContext(window),
                                       DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2),
           initial_dpi_changes);
    fflush(stdout);
    return window;
}

static BOOL report_existing_window(void)
{
    HMONITOR monitor;
    RECT rect, client;
    POINT pointer;
    UINT x, y, raw_x, raw_y;
    DPI_AWARENESS_CONTEXT context;
    BOOL ret;
    unsigned int i;
    WINDOWPLACEMENT placement = {.length = sizeof(placement)};

    GetWindowRect(initial, &rect);
    GetClientRect(initial, &client);
    context = SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    monitor = MonitorFromWindow(initial, MONITOR_DEFAULTTONEAREST);
    ret = SUCCEEDED(GetDpiForMonitor(monitor, MDT_EFFECTIVE_DPI, &x, &y));
    ret &= SUCCEEDED(GetDpiForMonitor(monitor, MDT_RAW_DPI, &raw_x, &raw_y));
    ret &= GetPhysicalCursorPos(&pointer);
    SetThreadDpiAwarenessContext(context);
    if (!ret) return FALSE;
    GetWindowPlacement(initial, &placement);
    printf("{\"iconic\":%d,\"zoomed\":%d,\"normal\":[%ld,%ld,%ld,%ld],\"show\":%u,"
           "\"monitor_dpi\":%u,\"window_dpi\":%u,\"client\":[%ld,%ld],\"position\":[%ld,%ld],"
           "\"border\":[%d,%d],\"pointer\":[%ld,%ld],"
           "\"xid\":%lu,\"frame\":%lu,\"caption\":%lu,\"initial_dpi_changes\":%u,"
           "\"hwnds\":[%llu,%llu,%llu],\"tree_dpi\":[%u,%u,%u],\"is_pm_v1\":%d,\"is_pm_v2\":%d,"
           "\"is_system_aware\":%d,\"restore_commands\":%u,\"application_restores\":%u,\"targets\":[",
           IsIconic(initial), IsZoomed(initial), placement.rcNormalPosition.left, placement.rcNormalPosition.top,
           placement.rcNormalPosition.right, placement.rcNormalPosition.bottom, placement.showCmd,
           x, GetDpiForWindow(initial), client.right, client.bottom, rect.left, rect.top,
           GetSystemMetricsForDpi(SM_CXSIZEFRAME, raw_x), GetSystemMetricsForDpi(SM_CYSIZEFRAME, raw_y),
           pointer.x, pointer.y,
           (unsigned long)(ULONG_PTR)GetPropA(initial, "__wine_x11_whole_window"),
           (unsigned long)(ULONG_PTR)GetPropA(initial, "__wine_x11_wm_window"),
           (unsigned long)(ULONG_PTR)GetPropA(caption, "__wine_x11_whole_window"), initial_dpi_changes,
           (unsigned long long)(UINT_PTR)initial, (unsigned long long)(UINT_PTR)container,
           (unsigned long long)(UINT_PTR)input_child,
           GetDpiForWindow(initial), GetDpiForWindow(container), GetDpiForWindow(input_child),
           AreDpiAwarenessContextsEqual(GetWindowDpiAwarenessContext(initial), DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE),
           AreDpiAwarenessContextsEqual(GetWindowDpiAwarenessContext(initial),
                                       DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2),
           AreDpiAwarenessContextsEqual(GetWindowDpiAwarenessContext(initial), DPI_AWARENESS_CONTEXT_SYSTEM_AWARE),
           restore_commands, application_restores);
    for (i = 0; i < (system_aware ? 2 : 3); i++)
    {
        HWND window = system_aware ? (i ? input_child : initial) : i == 0 ? initial : i == 1 ? container : input_child;
        RECT rect;
        POINT client, target;
        GetClientRect(window, &rect);
        client = system_aware ? (i ? (POINT){20, 20} : (POINT){146, 120}) :
                 (POINT){rect.right * (i == 2 ? 2 : 3) / 4, rect.bottom * (i == 2 ? 2 : 3) / 4};
        target = client;
        ClientToScreen(window, &target);
        printf("%s{\"client\":[%ld,%ld],\"screen\":[%ld,%ld]}", i ? "," : "", client.x, client.y, target.x, target.y);
    }
    printf("],\"changes\":[");
    for (i = 0; i < change_count; i++)
    {
        printf("%s{\"old_dpi\":%u,\"new_dpi\":%u,\"inside\":[%u,%u,%u],\"before\":[%ld,%ld,%ld,%ld],"
               "\"suggested\":[%ld,%ld,%ld,%ld],\"normal\":[%ld,%ld,%ld,%ld],\"show\":%u,\"iconic\":%d,\"zoomed\":%d}",
               i ? "," : "", changes[i].old_dpi, changes[i].new_dpi,
               changes[i].inside[0], changes[i].inside[1], changes[i].inside[2],
               changes[i].before.left, changes[i].before.top, changes[i].before.right, changes[i].before.bottom,
               changes[i].suggested.left, changes[i].suggested.top,
               changes[i].suggested.right, changes[i].suggested.bottom,
               changes[i].normal.left, changes[i].normal.top, changes[i].normal.right, changes[i].normal.bottom,
               changes[i].show, changes[i].iconic, changes[i].zoomed);
    }
    printf("],\"unexpected_client_size\":[%ld,%ld]}\n", unexpected_client_size.cx, unexpected_client_size.cy);
    fflush(stdout);
    return TRUE;
}

static BOOL create_existing_window(WNDCLASSW cls, BOOL fixed_caption)
{
    DPI_AWARENESS_CONTEXT previous = NULL;
    HRGN region;
    int margin = external_caption ? 16 : 0;

    initial = CreateWindowW(cls.lpszClassName, L"Existing DPI window",
                            WS_POPUP | WS_THICKFRAME | (system_aware ? 0 : WS_CLIPCHILDREN),
                            320, 200, 440, 340, NULL, NULL, cls.hInstance, NULL);
    if (!initial) return FALSE;
    previous_dpi = base_dpi = GetDpiForWindow(initial);
    if (system_aware)
    {
        region = CreateRoundRectRgn(0, 0, 440, 340, 24, 24);
        if (!SetWindowRgn(initial, region, TRUE)) DeleteObject(region);
    }
    if (system_aware) ShowWindow(initial, SW_SHOW);
    container = CreateWindowW(cls.lpszClassName, NULL, WS_CHILD | WS_VISIBLE | (system_aware ? 0 : WS_CLIPCHILDREN),
                              system_aware ? 160 : 40, system_aware ? 99 : 40, 160, system_aware ? 100 : 130,
                              initial, NULL, cls.hInstance, NULL);
    if (!container) return FALSE;
    input_child = CreateWindowW(cls.lpszClassName, NULL, WS_CHILD | WS_VISIBLE,
                                system_aware ? 10 : 20, system_aware ? 1 : 20,
                                system_aware ? 100 : 80, system_aware ? 75 : 60,
                                container, NULL, cls.hInstance, NULL);
    if (!input_child) return FALSE;
    if (!system_aware) ShowWindow(initial, SW_SHOW);
    layout();
    UpdateWindow(initial);
    if (!system_aware) UpdateWindow(container);
    UpdateWindow(input_child);
    if (!with_caption) return report_existing_window();

    cls.lpszClassName = L"DynamicDisplayDpiCaption";
    if (!RegisterClassW(&cls)) return FALSE;
    /* A PM caption that keeps its pixel size can be wider than its system-aware owner at low DPI. */
    if (fixed_caption) previous = SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    caption = CreateWindowExW(WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE, cls.lpszClassName,
                              L"Owned caption", WS_POPUP, 320 - margin, 200 - margin,
                              440 + 2 * margin, 26 + margin, initial, NULL, cls.hInstance, NULL);
    if (fixed_caption) SetThreadDpiAwarenessContext(previous);
    if (!caption || !SetLayeredWindowAttributes(caption, 0, 255, LWA_ALPHA)) return FALSE;
    ShowWindow(caption, SW_SHOWNOACTIVATE);
    UpdateWindow(caption);
    if (!GetPropA(initial, "__wine_x11_wm_window") ||
        GetPropA(initial, "__wine_x11_wm_window") != GetPropA(caption, "__wine_x11_wm_window")) return FALSE;
    return report_existing_window();
}

int main(int argc, char **argv)
{
    WNDCLASSW cls = {.lpfnWndProc = window_proc, .hInstance = GetModuleHandleW(NULL),
                     .lpszClassName = L"DynamicDisplayDpi", .hbrBackground = (HBRUSH)(COLOR_WINDOW + 1)};
    HWND current = NULL;
    HANDLE input;
    BOOL fixed_caption, pause_paint = FALSE;
    MSG msg;

    existing_window = argc == 2;
    fixed_caption = existing_window && !lstrcmpA(argv[1], "system-fixed-caption");
    with_caption = existing_window && lstrcmpA(argv[1], "pm-plain") && lstrcmpA(argv[1], "system-plain");
    external_caption = existing_window && (!lstrcmpA(argv[1], "system-outer") || !lstrcmpA(argv[1], "pm-outer"));
    system_aware = existing_window && (fixed_caption || !lstrcmpA(argv[1], "system") ||
                                       !lstrcmpA(argv[1], "system-outer") ||
                                       !lstrcmpA(argv[1], "system-plain"));
    if (!SetProcessDpiAwarenessContext(system_aware ? DPI_AWARENESS_CONTEXT_SYSTEM_AWARE :
                                                    DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)) return 1;
    if (existing_window && !system_aware) cls.hbrBackground = NULL;
    if (!RegisterClassW(&cls)) return 1;
    app_thread = GetCurrentThreadId();
    if (existing_window ? !create_existing_window(cls, fixed_caption) : !(initial = create_window())) return 2;
    if (!(input = CreateThread(NULL, 0, read_commands, NULL, 0, NULL))) return 3;
    /* Keep processing host notifications and test commands while the new buffer awaits WM_PAINT. */
    while (GetMessageW(&msg, NULL, pause_paint ? WM_PAINT + 1 : 0, pause_paint ? 0xffffffff : 0) > 0)
    {
        if (msg.hwnd || msg.message != WM_APP) DispatchMessageW(&msg);
        else if (msg.wParam == 'q') break;
        else if (existing_window)
        {
            if (msg.wParam == 'p') pause_paint = TRUE;
            if (msg.wParam == 'u') pause_paint = FALSE;
            if (msg.wParam == 'x') ShowWindow(initial, SW_MAXIMIZE);
            if (msg.wParam == 'm') ShowWindow(initial, SW_MINIMIZE);
            if (msg.wParam == 'r')
            {
                application_restores++;
                ShowWindow(initial, SW_RESTORE);
            }
            if (!report_existing_window()) return 4;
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
