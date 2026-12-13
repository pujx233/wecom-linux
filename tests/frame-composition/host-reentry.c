#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <string.h>

static HWND window;
static BOOL armed, entered, application_request, adjust_request, frame_refresh;

static void state(const char *phase)
{
    RECT rect;
    HANDLE native = GetPropA(window, "__wine_x11_wm_window");
    if (!native) native = GetPropA(window, "__wine_x11_whole_window");
    GetWindowRect(window, &rect);
    printf("{\"phase\":\"%s\",\"rect\":[%ld,%ld,%ld,%ld],\"native\":%llu}\n", phase,
           rect.left, rect.top, rect.right, rect.bottom,
           (unsigned long long)(UINT_PTR)native);
    fflush(stdout);
}

static void pump(void)
{
    MSG message;
    DWORD start = GetTickCount();
    do
    {
        while (PeekMessageA(&message, NULL, 0, 0, PM_REMOVE)) DispatchMessageA(&message);
        Sleep(5);
    } while (GetTickCount() - start < 300);
}

static void resume(void)
{
    char command[32];
    if (!fgets(command, sizeof(command), stdin) || strcmp(command, "continue\n")) ExitProcess(8);
}

static LRESULT CALLBACK proc(HWND hwnd, UINT message, WPARAM wp, LPARAM lp)
{
    if (message == WM_NCCALCSIZE) return 0;
    if (message == WM_WINDOWPOSCHANGING && armed && !entered)
    {
        entered = TRUE;
        state("callback");
        resume();
        pump();
        state("reentered");
        resume();
        if (frame_refresh && !SetWindowPos(hwnd, NULL, 0, 0, 0, 0,
                                           SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER |
                                           SWP_NOACTIVATE | SWP_FRAMECHANGED)) ExitProcess(10);
        if (application_request && !SetWindowPos(hwnd, NULL, 800, 400, 0, 0,
                                                SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)) ExitProcess(9);
        if (adjust_request)
        {
            WINDOWPOS *pos = (WINDOWPOS *)lp;
            pos->x = 800;
            pos->y = 400;
        }
    }
    return DefWindowProcA(hwnd, message, wp, lp);
}

int main(int argc, char **argv)
{
    WNDCLASSA cls = {.lpfnWndProc = proc, .lpszClassName = "HostReentryFixture"};
    char command[32], guard[8];

    if (argc != 2 || (strcmp(argv[1], "host") && strcmp(argv[1], "frame") &&
                     strcmp(argv[1], "application") && strcmp(argv[1], "adjust")))
        return 1;
    if (!GetEnvironmentVariableA("WECOM_HOST_REENTRY_FIXTURE", guard, sizeof(guard)) || strcmp(guard, "1"))
        return 2;
    application_request = !strcmp(argv[1], "application");
    adjust_request = !strcmp(argv[1], "adjust");
    frame_refresh = !strcmp(argv[1], "frame");
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    if (!RegisterClassA(&cls)) return 3;
    window = CreateWindowExA(0, cls.lpszClassName, "Host configure reentry", WS_POPUP | WS_THICKFRAME,
                             200, 200, 320, 240, NULL, NULL, NULL, NULL);
    if (!window) return 4;
    ShowWindow(window, SW_SHOW);
    pump();
    state("ready");
    while (fgets(command, sizeof(command), stdin))
    {
        command[strcspn(command, "\r\n")] = 0;
        if (!strcmp(command, "quit")) break;
        if (!strcmp(command, "arm")) armed = TRUE;
        else if (!strcmp(command, "dispatch")) pump();
        else return 5;
        state(command);
    }
    DestroyWindow(window);
    return 0;
}
