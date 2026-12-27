#define _WIN32_WINNT 0x0a00
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <string.h>

static HWND owner, target;
static BOOL flash_result;

static LRESULT CALLBACK procedure(HWND hwnd, UINT message, WPARAM wp, LPARAM lp)
{
    if (message == WM_NCCALCSIZE) return 0;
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
    } while (GetTickCount() - start < 100);
}

static unsigned long long property(HWND hwnd, const char *name)
{
    return (unsigned long long)(UINT_PTR)GetPropA(hwnd, name);
}

static void state(const char *phase)
{
    unsigned long long whole = property(target, "__wine_x11_whole_window");
    unsigned long long wm = property(target, "__wine_x11_wm_window");
    unsigned long long owner_whole = property(owner, "__wine_x11_whole_window");
    unsigned long long owner_wm = property(owner, "__wine_x11_wm_window");

    printf("{\"phase\":\"%s\",\"hwnd\":%llu,\"whole\":%llu,\"wm\":%llu,\"frame\":%llu,"
           "\"owner_hwnd\":%llu,\"owner_whole\":%llu,\"owner_frame\":%llu,\"foreground\":%llu,"
           "\"flash_result\":%d,\"visible\":%d}\n", phase,
           (unsigned long long)(UINT_PTR)target, whole, wm, wm ? wm : whole,
           (unsigned long long)(UINT_PTR)owner, owner_whole, owner_wm ? owner_wm : owner_whole,
           (unsigned long long)(UINT_PTR)GetForegroundWindow(), flash_result, IsWindowVisible(target));
    fflush(stdout);
}

int main(int argc, char **argv)
{
    WNDCLASSA cls = {.lpfnWndProc = procedure, .lpszClassName = "FlashAttentionOwner"};
    char command[32], guard[8];
    BOOL attached;

    if (argc != 2 || (strcmp(argv[1], "owner") && strcmp(argv[1], "attached"))) return 1;
    if (!GetEnvironmentVariableA("WECOM_FLASH_ATTENTION_FIXTURE", guard, sizeof(guard)) || strcmp(guard, "1"))
        return 2;
    attached = !strcmp(argv[1], "attached");
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    if (!RegisterClassA(&cls)) return 3;
    owner = CreateWindowExA(0, cls.lpszClassName, "FlashWindowEx owner",
                            WS_POPUP | WS_THICKFRAME | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX,
                            200, 180, 320, 240, NULL, NULL, NULL, NULL);
    if (!owner) return 4;
    ShowWindow(owner, SW_SHOWNOACTIVATE);
    UpdateWindow(owner);
    target = owner;
    if (attached)
    {
        cls.lpszClassName = "FlashAttentionAttachment";
        if (!RegisterClassA(&cls)) return 3;
        target = CreateWindowExA(WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
                                 cls.lpszClassName, "FlashWindowEx attached tool window",
                                 WS_POPUP | WS_THICKFRAME, 220, 200, 200, 160, owner, NULL, NULL, NULL);
        if (!target || !SetLayeredWindowAttributes(target, 0, 255, LWA_ALPHA)) return 5;
        ShowWindow(target, SW_SHOWNOACTIVATE);
        UpdateWindow(target);
    }
    pump();
    state("ready");
    while (fgets(command, sizeof(command), stdin))
    {
        FLASHWINFO flash = {.cbSize = sizeof(flash), .hwnd = target, .uCount = 1, .dwTimeout = 60000};

        command[strcspn(command, "\r\n")] = 0;
        if (!strcmp(command, "quit")) break;
        if (!strcmp(command, "foreground")) SetForegroundWindow(owner);
        else if (strcmp(command, "dispatch"))
        {
            if (!strcmp(command, "flash")) flash.dwFlags = FLASHW_TRAY;
            else if (!strcmp(command, "all")) flash.dwFlags = FLASHW_ALL | FLASHW_TIMERNOFG;
            else if (!strcmp(command, "caption")) flash.dwFlags = FLASHW_CAPTION;
            else if (!strcmp(command, "stop")) flash.dwFlags = FLASHW_STOP;
            else return 6;
            flash_result = FlashWindowEx(&flash);
        }
        pump();
        state(command);
    }
    if (target != owner) DestroyWindow(target);
    DestroyWindow(owner);
    return 0;
}
