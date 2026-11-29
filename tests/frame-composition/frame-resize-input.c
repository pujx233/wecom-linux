#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <windowsx.h>
#include <stdio.h>

static HWND owner;
static DWORD hook_flags;
static unsigned int hook_presses;

static LRESULT CALLBACK mouse_hook(int code, WPARAM wp, LPARAM lp)
{
    if (code == HC_ACTION && wp == WM_LBUTTONDOWN)
    {
        const MSLLHOOKSTRUCT *event = (const MSLLHOOKSTRUCT *)lp;

        hook_flags = event->flags;
        hook_presses++;
    }
    return CallNextHookEx(NULL, code, wp, lp);
}

static void record(const char *event, HWND hwnd, unsigned int hit)
{
    RECT rect;
    GetWindowRect(hwnd, &rect);
    printf("{\"event\":\"%s\",\"owner\":%s,\"hit\":%u,\"rect\":[%ld,%ld,%ld,%ld],"
           "\"hook_flags\":%lu,\"hook_presses\":%u}\n",
           event, hwnd == owner ? "true" : "false", hit, rect.left, rect.top, rect.right, rect.bottom,
           hook_flags, hook_presses);
    fflush(stdout);
}

static void update_shape(HWND hwnd)
{
    RECT rect;
    GetWindowRect(hwnd, &rect);
    HRGN shape = CreateRoundRectRgn(0, 0, rect.right - rect.left, rect.bottom - rect.top, 24, 24);
    if (!SetWindowRgn(hwnd, shape, TRUE)) DeleteObject(shape);
}

static LRESULT CALLBACK window_proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp)
{
    if (msg == WM_NCCALCSIZE) return 0;
    if (msg == WM_NCHITTEST)
    {
        RECT rect;
        LONG x = GET_X_LPARAM(lp), y = GET_Y_LPARAM(lp);
        GetWindowRect(hwnd, &rect);
        if (hwnd != owner) return x >= rect.left + 80 && x < rect.left + 150 ? HTCLIENT : HTCAPTION;
        if (x < rect.left + 7 && y < rect.top + 7) return HTTOPLEFT;
        if (x >= rect.right - 7 && y < rect.top + 7) return HTTOPRIGHT;
        if (x < rect.left + 7 && y >= rect.bottom - 7) return HTBOTTOMLEFT;
        if (x >= rect.right - 7 && y >= rect.bottom - 7) return HTBOTTOMRIGHT;
        return HTCLIENT;
    }
    if (msg == WM_LBUTTONDOWN || msg == WM_NCLBUTTONDOWN)
    {
        record("press", hwnd, msg == WM_LBUTTONDOWN ? HTCLIENT : wp);
        /* Keep the same geometry while probing each corner. */
        return 0;
    }
    if (msg == WM_DESTROY && hwnd == owner)
    {
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(hwnd, msg, wp, lp);
}

int main(void)
{
    WNDCLASSW cls = {.lpfnWndProc = window_proc, .hInstance = GetModuleHandleW(NULL),
                     .hbrBackground = (HBRUSH)(COLOR_WINDOW + 1), .lpszClassName = L"ResizeInputOwner"};
    HWND caption;
    HHOOK hook;
    MSG msg;

    if (!SetProcessDPIAware() || !RegisterClassW(&cls)) return 2;
    cls.lpszClassName = L"ResizeInputCaption";
    if (!RegisterClassW(&cls)) return 2;
    owner = CreateWindowW(L"ResizeInputOwner", L"resize input fixture", WS_POPUP | WS_THICKFRAME,
                          320, 200, 440, 340, NULL, NULL, cls.hInstance, NULL);
    if (!owner) return 2;
    update_shape(owner);
    ShowWindow(owner, SW_SHOW);
    UpdateWindow(owner);
    caption = CreateWindowExW(WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE, cls.lpszClassName,
                              L"attached caption", WS_POPUP, 320, 200, 440, 26, owner, NULL, cls.hInstance, NULL);
    if (!caption || !SetLayeredWindowAttributes(caption, 0, 255, LWA_ALPHA)) return 2;
    ShowWindow(caption, SW_SHOWNOACTIVATE);
    UpdateWindow(caption);
    if (!GetPropA(owner, "__wine_x11_wm_window") ||
        GetPropA(owner, "__wine_x11_wm_window") != GetPropA(caption, "__wine_x11_wm_window")) return 2;
    if (!(hook = SetWindowsHookExW(WH_MOUSE_LL, mouse_hook, cls.hInstance, 0))) return 2;
    record("ready", owner, 0);
    while (GetMessageW(&msg, NULL, 0, 0) > 0) DispatchMessageW(&msg);
    UnhookWindowsHookEx(hook);
    return 0;
}
