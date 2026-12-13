#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <string.h>

static HWND window, owner, shadow;
static BOOL plain, resizable, aligning;

static void align_shadow(void)
{
    RECT rect;
    if (!shadow || aligning) return;
    aligning = TRUE;
    GetWindowRect(window, &rect);
    SetWindowPos(shadow, NULL, rect.left - 10, rect.top - 10,
                 rect.right - rect.left + 20, rect.bottom - rect.top + 20,
                 SWP_NOZORDER | SWP_NOACTIVATE);
    aligning = FALSE;
}

static LRESULT CALLBACK proc(HWND hwnd, UINT message, WPARAM wp, LPARAM lp)
{
    if (message == WM_NCCALCSIZE || message == WM_ERASEBKGND) return 0;
    if (message == WM_PAINT)
    {
        PAINTSTRUCT paint;
        HDC dc = BeginPaint(hwnd, &paint);
        HBRUSH brush = CreateSolidBrush(hwnd == window ? RGB(48, 176, 96) : RGB(64, 64, 64));
        FillRect(dc, &paint.rcPaint, brush);
        DeleteObject(brush);
        EndPaint(hwnd, &paint);
        return 0;
    }
    if (message == WM_SIZE && hwnd == window && resizable) align_shadow();
    return DefWindowProcA(hwnd, message, wp, lp);
}

static void pump(void)
{
    MSG message;
    DWORD start = GetTickCount();
    do
    {
        while (PeekMessageA(&message, NULL, 0, 0, PM_REMOVE)) DispatchMessageA(&message);
        Sleep(1);
    } while (GetTickCount() - start < 300);
}

static void state(const char *phase)
{
    RECT rect;
    WINDOWPLACEMENT placement = {.length = sizeof(placement)};
    GetWindowRect(window, &rect);
    GetWindowPlacement(window, &placement);
    printf("{\"phase\":\"%s\",\"hwnd\":%llu,\"owner\":%llu,\"body\":%llu,\"frame\":%llu,"
           "\"shadow_body\":%llu,\"shadow_frame\":%llu,\"rect\":[%ld,%ld,%ld,%ld],"
           "\"normal_rect\":[%ld,%ld,%ld,%ld],\"visible\":%d,\"maximized\":%d}\n", phase,
           (unsigned long long)(UINT_PTR)window,
           (unsigned long long)(UINT_PTR)GetWindow(window, GW_OWNER),
           (unsigned long long)(UINT_PTR)GetPropA(window, "__wine_x11_whole_window"),
           (unsigned long long)(UINT_PTR)GetPropA(window, "__wine_x11_wm_window"),
           (unsigned long long)(UINT_PTR)GetPropA(shadow, "__wine_x11_whole_window"),
           (unsigned long long)(UINT_PTR)GetPropA(shadow, "__wine_x11_wm_window"),
           rect.left, rect.top, rect.right, rect.bottom,
           placement.rcNormalPosition.left, placement.rcNormalPosition.top,
           placement.rcNormalPosition.right, placement.rcNormalPosition.bottom,
           IsWindowVisible(window), IsZoomed(window));
    fflush(stdout);
}

int main(int argc, char **argv)
{
    WNDCLASSA cls = {.lpfnWndProc = proc, .lpszClassName = "RemapPositionBody"};
    DWORD style = WS_POPUP | WS_SYSMENU;
    char command[32];
    int i;
    for (i = 1; i < argc; i++)
    {
        if (!strcmp(argv[i], "--plain")) plain = TRUE;
        if (!strcmp(argv[i], "--resizable")) resizable = TRUE;
    }
    if (resizable) style |= WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX;
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    if (!RegisterClassA(&cls)) return 2;
    cls.lpszClassName = "RemapPositionShadow";
    if (!RegisterClassA(&cls)) return 2;
    if (!plain)
    {
        owner = CreateWindowExA(0, "RemapPositionBody", "Owner", WS_POPUP | WS_THICKFRAME,
                                200, 150, 1000, 700, NULL, NULL, NULL, NULL);
        if (!owner) return 3;
        ShowWindow(owner, SW_SHOW);
        UpdateWindow(owner);
    }
    window = CreateWindowExA(0, "RemapPositionBody", "Remap position", style,
                             400, 300, 240, 160, owner, NULL, NULL, NULL);
    if (!window) return 3;
    if (!plain)
    {
        shadow = CreateWindowExA(WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
                                 "RemapPositionShadow", "", WS_POPUP, 390, 290, 260, 180,
                                 window, NULL, NULL, NULL);
        if (!shadow) return 3;
        SetLayeredWindowAttributes(shadow, 0, 255, LWA_ALPHA);
    }
    ShowWindow(window, SW_SHOW);
    if (shadow) ShowWindow(shadow, SW_SHOWNOACTIVATE);
    UpdateWindow(window);
    if (shadow) UpdateWindow(shadow);
    pump();
    state("ready");
    while (fgets(command, sizeof(command), stdin))
    {
        command[strcspn(command, "\r\n")] = 0;
        if (!strcmp(command, "quit")) break;
        if (!strcmp(command, "hide")) ShowWindow(window, SW_HIDE);
        else if (!strcmp(command, "show"))
        {
            ShowWindow(window, SW_SHOW);
            if (shadow) ShowWindow(shadow, SW_SHOWNOACTIVATE);
            InvalidateRect(window, NULL, FALSE);
            UpdateWindow(window);
            if (shadow) UpdateWindow(shadow);
        }
        else if (!strcmp(command, "move"))
        {
            SetWindowPos(window, NULL, 650, 420, 0, 0,
                         SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE);
            align_shadow();
        }
        else if (!strcmp(command, "maximize")) ShowWindow(window, SW_MAXIMIZE);
        else if (!strcmp(command, "restore")) ShowWindow(window, SW_RESTORE);
        else if (!strcmp(command, "state")) { }
        else return 4;
        pump();
        state(command);
    }
    if (shadow) DestroyWindow(shadow);
    DestroyWindow(window);
    if (owner) DestroyWindow(owner);
    return 0;
}
