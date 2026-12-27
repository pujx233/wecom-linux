#define _WIN32_WINNT 0x0a00
#define COBJMACROS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <shobjidl.h>
#include <stdio.h>
#include <string.h>

static HWND window, peer;
static HDC source_dc;
static ITaskbarList *taskbar;
static const char *operation;
static BOOL defer_restore, refreshed, succeeded = TRUE;
static unsigned int callbacks, restore_commands, deferred_max_commands;
static DWORD api_error;

static void state(const char *phase)
{
    RECT rect, client;
    HANDLE native = GetPropA(window, "__wine_x11_wm_window");

    if (!native) native = GetPropA(window, "__wine_x11_whole_window");
    GetWindowRect(window, &rect);
    GetClientRect(window, &client);
    printf("{\"phase\":\"%s\",", phase);
    if (peer)
        printf("\"peer\":%llu,\"below_peer\":%d,",
               (unsigned long long)(UINT_PTR)GetPropA(peer, "__wine_x11_wm_window"),
               GetWindow(window, GW_HWNDPREV) == peer);
    printf("\"rect\":[%ld,%ld,%ld,%ld],\"client\":[%ld,%ld,%ld,%ld],"
           "\"maximized\":%d,\"native\":%llu,\"callbacks\":%u,\"restore_commands\":%u,"
           "\"deferred_max_commands\":%u,\"api_ok\":%d,\"api_error\":%lu}\n",
           rect.left, rect.top, rect.right, rect.bottom, client.left, client.top, client.right, client.bottom,
           IsZoomed(window), (unsigned long long)(UINT_PTR)native, callbacks, restore_commands,
           deferred_max_commands, succeeded, api_error);
    fflush(stdout);
}

static void pump(void)
{
    DWORD start = GetTickCount();
    MSG message;
    unsigned int count = 0;

    do
    {
        /* A deliberately deferred restore may keep a host-state notification queued. */
        while (count < 128 && PeekMessageA(&message, NULL, 0, 0, PM_REMOVE))
        {
            count++;
            DispatchMessageA(&message);
        }
        MsgWaitForMultipleObjects(0, NULL, FALSE, 5, QS_ALLINPUT);
    } while (count < 128 && GetTickCount() - start < 150);
}

static BOOL draw(POINT *destination, SIZE *size)
{
    BLENDFUNCTION blend = {AC_SRC_OVER, 0, 255, AC_SRC_ALPHA};
    POINT source = {0, 0};
    BOOL result = UpdateLayeredWindow(window, NULL, destination, size, source_dc, &source, 0, &blend, ULW_ALPHA);

    if (!result) api_error = GetLastError();
    return result;
}

static void refresh(void)
{
    RECT rect;
    POINT destination;
    SIZE size;
    HRESULT result;

    if (!strcmp(operation, "layered")) succeeded &= draw(NULL, NULL);
    else if (!strcmp(operation, "layered-same"))
    {
        GetWindowRect(window, &rect);
        destination.x = rect.left;
        destination.y = rect.top;
        size.cx = rect.right - rect.left;
        size.cy = rect.bottom - rect.top;
        succeeded &= draw(&destination, &size);
    }
    else
    {
        if (!strcmp(operation, "taskbar-add")) result = ITaskbarList_AddTab(taskbar, window);
        else result = ITaskbarList_DeleteTab(taskbar, window);
        if (FAILED(result)) api_error = result;
        succeeded &= SUCCEEDED(result);
    }
}

static LRESULT CALLBACK procedure(HWND hwnd, UINT message, WPARAM wp, LPARAM lp)
{
    if (message == WM_NCCALCSIZE) return 0;
    if (message == WM_SYSCOMMAND && (wp & 0xfff0) == SC_RESTORE) restore_commands++;
    if (message == WM_SYSCOMMAND && (wp & 0xfff0) == SC_MAXIMIZE && !strcmp(operation, "accept-max"))
    {
        deferred_max_commands++;
        return 0;
    }
    if (message == WM_GETMINMAXINFO)
    {
        MINMAXINFO *limits = (MINMAXINFO *)lp;
        limits->ptMaxPosition.x = limits->ptMaxPosition.y = 0;
        limits->ptMaxSize.x = 1600;
        limits->ptMaxSize.y = 960;
        return 0;
    }
    if (message == WM_SYSCOMMAND && (wp & 0xfff0) == SC_RESTORE && defer_restore)
    {
        /* An application may defer the default restore while its own layout callback is running. */
        callbacks++;
        if (!refreshed)
        {
            char command[32];

            refreshed = TRUE;
            state("callback");
            if (!fgets(command, sizeof(command), stdin) || strcmp(command, "continue\n")) ExitProcess(8);
            pump();
            state("before-refresh");
            refresh();
            pump();
            state("refreshed");
        }
        return 0;
    }
    return DefWindowProcA(hwnd, message, wp, lp);
}

int main(int argc, char **argv)
{
    WNDCLASSA cls = {.lpfnWndProc = procedure, .lpszClassName = "StateRefreshFixture"};
    BITMAPINFO info = {.bmiHeader = {.biSize = sizeof(BITMAPINFOHEADER), .biWidth = 1600, .biHeight = -1000,
                                   .biPlanes = 1, .biBitCount = 32, .biCompression = BI_RGB}};
    HBITMAP bitmap, previous;
    unsigned int *pixels;
    char command[32], guard[8];
    unsigned int i;
    HRESULT result;

    if (argc != 2 || (strcmp(argv[1], "layered") && strcmp(argv[1], "layered-same") &&
                     strcmp(argv[1], "taskbar-add") && strcmp(argv[1], "taskbar-delete") &&
                     strcmp(argv[1], "accept-max"))) return 1;
    if (!GetEnvironmentVariableA("WECOM_STATE_REFRESH_FIXTURE", guard, sizeof(guard)) || strcmp(guard, "1"))
        return 2;
    operation = argv[1];
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    if (!RegisterClassA(&cls)) return 3;
    if (FAILED(CoInitializeEx(NULL, COINIT_APARTMENTTHREADED))) return 4;
    result = CoCreateInstance(&CLSID_TaskbarList, NULL, CLSCTX_INPROC_SERVER, &IID_ITaskbarList, (void **)&taskbar);
    if (FAILED(result) || FAILED(ITaskbarList_HrInit(taskbar))) return 5;
    source_dc = CreateCompatibleDC(NULL);
    bitmap = CreateDIBSection(source_dc, &info, DIB_RGB_COLORS, (void **)&pixels, NULL, 0);
    if (!bitmap) return 6;
    previous = SelectObject(source_dc, bitmap);
    for (i = 0; i < 1600 * 1000; i++) pixels[i] = 0xff90c0e0;
    window = CreateWindowExA(WS_EX_LAYERED, cls.lpszClassName, "State refresh regression",
                             WS_POPUP | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_SYSMENU,
                             200, 180, 320, 240, NULL, NULL, NULL, NULL);
    if (!window || !draw(NULL, NULL)) return 7;
    ShowWindow(window, SW_SHOW);
    pump();
    state("ready");
    while (fgets(command, sizeof(command), stdin))
    {
        command[strcspn(command, "\r\n")] = 0;
        if (!strcmp(command, "quit")) break;
        if (!strcmp(command, "maximize")) ShowWindow(window, SW_MAXIMIZE);
        else if (!strcmp(command, "prepare-taskbar"))
        {
            if (!strcmp(operation, "taskbar-add")) result = ITaskbarList_DeleteTab(taskbar, window);
            else result = ITaskbarList_AddTab(taskbar, window);
            if (FAILED(result)) api_error = result;
            succeeded &= SUCCEEDED(result);
        }
        else if (!strcmp(command, "arm")) defer_restore = TRUE;
        else if (!strcmp(command, "dispatch")) {}
        else if (!strcmp(command, "peer"))
        {
            peer = CreateWindowA(cls.lpszClassName, "Peer", WS_VISIBLE | WS_POPUP | WS_THICKFRAME |
                                 WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_SYSMENU,
                                 200, 180, 320, 240, NULL, NULL, NULL, NULL);
            if (!peer) return 11;
        }
        else if (!strcmp(command, "below-peer"))
            succeeded &= SetWindowPos(window, peer, 0, 0, 0, 0, SWP_NOACTIVATE | SWP_NOMOVE | SWP_NOSIZE);
        else if (!strcmp(command, "accept-max"))
        {
            SetWindowLongPtrA(window, GWL_STYLE, GetWindowLongPtrA(window, GWL_STYLE) | WS_MAXIMIZE);
            state(command);
            continue;
        }
        else if (!strcmp(command, "frame-refresh"))
            succeeded &= SetWindowPos(window, NULL, 0, 0, 0, 0, SWP_FRAMECHANGED | SWP_NOMOVE | SWP_NOSIZE |
                                      SWP_NOZORDER | SWP_NOACTIVATE);
        else if (!strcmp(command, "layered-refresh")) succeeded &= draw(NULL, NULL);
        else if (!strcmp(command, "attributes-refresh"))
        {
            if (!SetLayeredWindowAttributes(window, 0, 255, LWA_ALPHA))
            {
                api_error = GetLastError();
                succeeded = FALSE;
            }
        }
        else if (!strcmp(command, "finish"))
        {
            defer_restore = FALSE;
            ShowWindow(window, SW_RESTORE);
        }
        else if (!strcmp(command, "geometry"))
        {
            POINT destination = {780, 360};
            SIZE size = {360, 260};
            succeeded &= draw(&destination, &size);
        }
        else return 9;
        pump();
        state(command);
    }
    if (peer) DestroyWindow(peer);
    DestroyWindow(window);
    SelectObject(source_dc, previous);
    DeleteObject(bitmap);
    DeleteDC(source_dc);
    ITaskbarList_Release(taskbar);
    CoUninitialize();
    return succeeded ? 0 : 10;
}
