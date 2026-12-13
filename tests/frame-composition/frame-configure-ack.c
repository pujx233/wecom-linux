#define _WIN32_WINNT 0x0a00
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <string.h>

static HWND window;
static unsigned int dpi_changes, position_changes;

static void snapshot(const char *phase)
{
    RECT rect, client;
    GetWindowRect(window, &rect);
    GetClientRect(window, &client);
    printf("{\"phase\":\"%s\",\"rect\":[%ld,%ld,%ld,%ld],\"frame\":%llu,\"body\":%llu,"
           "\"dpi_changes\":%u,\"position_changes\":%u,\"dpi\":%u,\"client\":[%ld,%ld]}\n", phase,
           rect.left, rect.top, rect.right, rect.bottom,
           (unsigned long long)(UINT_PTR)GetPropA(window, "__wine_x11_wm_window"),
           (unsigned long long)(UINT_PTR)GetPropA(window, "__wine_x11_whole_window"),
           dpi_changes, position_changes, GetDpiForWindow(window), client.right, client.bottom);
    fflush(stdout);
}

static LRESULT CALLBACK procedure(HWND hwnd, UINT message, WPARAM wp, LPARAM lp)
{
    if (message == WM_DPICHANGED) dpi_changes++;
    if (message == WM_WINDOWPOSCHANGED) position_changes++;
    if (message == WM_APP)
    {
        snapshot("state");
        return 0;
    }
    if (message == WM_APP + 1)
    {
        if (!SetWindowPos(hwnd, NULL, 100, 100, 19, 13, SWP_NOACTIVATE | SWP_NOZORDER)) ExitProcess(6);
        snapshot("resize");
        return 0;
    }
    if (message == WM_CLOSE)
    {
        DestroyWindow(hwnd);
        return 0;
    }
    if (message == WM_DESTROY)
    {
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcA(hwnd, message, wp, lp);
}

static DWORD WINAPI commands(void *unused)
{
    char command[16];
    (void)unused;
    while (fgets(command, sizeof(command), stdin))
    {
        if (!strcmp(command, "state\n")) PostMessageA(window, WM_APP, 0, 0);
        else if (!strcmp(command, "resize\n")) PostMessageA(window, WM_APP + 1, 0, 0);
        else if (!strcmp(command, "quit\n"))
        {
            PostMessageA(window, WM_CLOSE, 0, 0);
            return 0;
        }
    }
    return 0;
}

int main(void)
{
    WNDCLASSA cls = {.lpfnWndProc = procedure, .lpszClassName = "FrameConfigureAckFixture"};
    MSG message;
    HANDLE thread;
    char enabled[2];

    if (GetEnvironmentVariableA("WECOM_FRAME_CONFIGURE_ACK_FIXTURE", enabled, sizeof(enabled)) != 1 ||
        strcmp(enabled, "1")) return 77;
    if (!SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)) return 2;
    if (!RegisterClassA(&cls)) return 3;
    window = CreateWindowExA(WS_EX_APPWINDOW, cls.lpszClassName, "Frame configure acknowledgement fixture",
                             WS_POPUP, 100, 100, 1, 1, NULL, NULL, NULL, NULL);
    if (!window) return 4;
    ShowWindow(window, SW_SHOWNOACTIVATE);
    UpdateWindow(window);
    thread = CreateThread(NULL, 0, commands, NULL, 0, NULL);
    if (!thread) return 5;
    CloseHandle(thread);
    snapshot("ready");
    while (GetMessageA(&message, NULL, 0, 0) > 0) DispatchMessageA(&message);
    return 0;
}
