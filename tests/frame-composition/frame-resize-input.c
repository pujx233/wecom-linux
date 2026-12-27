#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <windowsx.h>
#include <stdio.h>

static HWND owner, caption, shadow, backdrop;
static unsigned int client_presses, caption_presses, shadow_presses, enters, exits;
static unsigned int backdrop_presses, nc_presses, size_commands, pressed_size_commands;
static UINT cursor_hit, button_hit;
static BOOL reject_resize;
static UINT constraint, corrections;
static const DWORD shadow_exstyle = WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE;

static void record(const char *event)
{
    RECT rect;
    GetWindowRect(owner, &rect);
    printf("{\"event\":\"%s\",\"rect\":[%ld,%ld,%ld,%ld],\"frame\":%lu,\"body\":%lu,"
           "\"caption\":%lu,\"shadow\":%lu,\"shadow_exstyle\":%lu,\"expected_shadow_exstyle\":%lu,"
           "\"shadow_presses\":%u,"
           "\"client_presses\":%u,\"caption_presses\":%u,\"enters\":%u,\"exits\":%u,"
           "\"backdrop_presses\":%u,\"nc_presses\":%u,\"size_commands\":%u,\"pressed_size_commands\":%u,"
           "\"corrections\":%u,\"cursor_hit\":%u,\"button_hit\":%u,\"button_down\":%d,\"border\":[%d,%d]}\n",
           event, rect.left, rect.top, rect.right, rect.bottom,
           (unsigned long)(ULONG_PTR)GetPropA(owner, "__wine_x11_wm_window"),
           (unsigned long)(ULONG_PTR)GetPropA(owner, "__wine_x11_whole_window"),
           (unsigned long)(ULONG_PTR)GetPropA(caption, "__wine_x11_whole_window"),
           (unsigned long)(ULONG_PTR)GetPropA(shadow, "__wine_x11_whole_window"),
           (unsigned long)GetWindowLongW(shadow, GWL_EXSTYLE), (unsigned long)shadow_exstyle, shadow_presses,
           client_presses, caption_presses, enters, exits,
           backdrop_presses, nc_presses, size_commands, pressed_size_commands,
           corrections, cursor_hit, button_hit, !!(GetKeyState(VK_LBUTTON) & 0x8000),
           GetSystemMetricsForDpi(SM_CXSIZEFRAME, GetDpiForWindow(owner)),
           GetSystemMetricsForDpi(SM_CYSIZEFRAME, GetDpiForWindow(owner)));
    fflush(stdout);
}

static void layout(void)
{
    RECT rect;
    HRGN shape;
    GetWindowRect(owner, &rect);
    shape = CreateRoundRectRgn(0, 0, rect.right - rect.left, rect.bottom - rect.top, 24, 24);
    if (!shape || !SetWindowRgn(owner, shape, TRUE))
    {
        if (shape) DeleteObject(shape);
        fputs("Failed to apply the rounded body region\n", stderr);
        ExitProcess(3);
    }
    if (caption) SetWindowPos(caption, NULL, rect.left, rect.top, rect.right - rect.left, 28,
                              SWP_NOACTIVATE | SWP_NOZORDER);
    if (shadow) SetWindowPos(shadow, NULL, rect.left - 36, rect.top - 36,
                             rect.right - rect.left + 72, rect.bottom - rect.top + 72,
                             SWP_NOACTIVATE | SWP_NOZORDER);
}

static LRESULT CALLBACK window_proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp)
{
    if (msg == WM_NCCALCSIZE) return 0;
    if (msg == WM_NCHITTEST)
    {
        RECT rect;
        GetWindowRect(hwnd, &rect);
        if (hwnd == caption && GET_X_LPARAM(lp) < rect.right - 60) return HTCAPTION;
        /* Content supplies no resize hits; the native decoration owns its outside border. */
        return HTCLIENT;
    }
    if (hwnd == owner && msg == WM_WINDOWPOSCHANGING && constraint)
    {
        WINDOWPOS *pos = (WINDOWPOS *)lp;
        if (!(pos->flags & SWP_NOSIZE))
        {
            if (constraint == 'w' && pos->cx < 440) { pos->cx = 440; corrections++; }
            if (constraint == 'h' && pos->cy < 340) { pos->cy = 340; corrections++; }
        }
    }
    if (hwnd == owner && msg == WM_WINDOWPOSCHANGED) layout();
    if (hwnd == owner && msg == WM_ENTERSIZEMOVE) enters++;
    if (hwnd == owner && msg == WM_EXITSIZEMOVE) exits++;
    if (hwnd == owner && msg == WM_SETCURSOR) cursor_hit = LOWORD(lp);
    if (hwnd == owner && msg == WM_NCLBUTTONDOWN)
    {
        nc_presses++;
        button_hit = wp;
    }
    if (hwnd == owner && msg == WM_SYSCOMMAND && (wp & 0xfff0) == SC_SIZE)
    {
        size_commands++;
        if (GetKeyState(VK_LBUTTON) & 0x8000) pressed_size_commands++;
        if (reject_resize) return 0;
    }
    if (msg == WM_LBUTTONDOWN)
    {
        if (hwnd == owner) client_presses++;
        if (hwnd == caption) caption_presses++;
        if (hwnd == shadow) shadow_presses++;
        if (hwnd == backdrop) backdrop_presses++;
        return 0;
    }
    if (hwnd == owner && msg == WM_APP)
    {
        if (wp == 'r')
        {
            constraint = 0;
            SetWindowPos(owner, NULL, 320, 200, 440, 340, SWP_NOZORDER | SWP_NOACTIVATE);
        }
        if (wp == 'w' || wp == 'h') constraint = wp;
        if (wp == 'q') PostQuitMessage(0);
        if (wp == 'v') reject_resize = TRUE;
        if (wp == 'a')
        {
            reject_resize = FALSE;
            SetForegroundWindow(owner);
            SetWindowPos(owner, HWND_TOP, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE);
        }
        record("state");
        return 0;
    }
    return DefWindowProcW(hwnd, msg, wp, lp);
}

static DWORD WINAPI commands(void *unused)
{
    char line[32];
    while (fgets(line, sizeof(line), stdin)) PostMessageA(owner, WM_APP, line[0], 0);
    (void)unused;
    return 0;
}

int main(void)
{
    WNDCLASSW cls = {.lpfnWndProc = window_proc, .hInstance = GetModuleHandleW(NULL),
                     .hbrBackground = (HBRUSH)(COLOR_WINDOW + 1), .lpszClassName = L"ResizeInputOwner"};
    HANDLE thread;
    MSG msg;

    if (!SetProcessDPIAware() || !RegisterClassW(&cls)) return 2;
    cls.lpszClassName = L"ResizeInputCaption";
    if (!RegisterClassW(&cls)) return 2;
    cls.lpszClassName = L"ResizeInputShadow";
    if (!RegisterClassW(&cls)) return 2;
    cls.lpszClassName = L"ResizeInputBackdrop";
    if (!RegisterClassW(&cls)) return 2;
    backdrop = CreateWindowW(L"ResizeInputBackdrop", L"shadow input target", WS_POPUP,
                             100, 80, 1000, 800, NULL, NULL, cls.hInstance, NULL);
    if (!backdrop) return 2;
    ShowWindow(backdrop, SW_SHOW);
    owner = CreateWindowW(L"ResizeInputOwner", L"native border resize", WS_POPUP | WS_THICKFRAME,
                          320, 200, 440, 340, NULL, NULL, cls.hInstance, NULL);
    if (!owner) return 2;
    shadow = CreateWindowExW(shadow_exstyle,
                             L"ResizeInputShadow", L"decoration", WS_POPUP, 284, 164, 512, 412,
                             owner, NULL, cls.hInstance, NULL);
    caption = CreateWindowExW(WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
                              L"ResizeInputCaption", L"caption", WS_POPUP, 320, 200, 440, 28,
                              owner, NULL, cls.hInstance, NULL);
    if (!shadow || !caption || !SetLayeredWindowAttributes(shadow, 0, 80, LWA_ALPHA) ||
        !SetLayeredWindowAttributes(caption, 0, 255, LWA_ALPHA)) return 2;
    layout();
    ShowWindow(owner, SW_SHOW);
    ShowWindow(shadow, SW_SHOWNOACTIVATE);
    ShowWindow(caption, SW_SHOWNOACTIVATE);
    UpdateWindow(owner);
    UpdateWindow(shadow);
    UpdateWindow(caption);
    UpdateWindow(backdrop);
    SetForegroundWindow(owner);
    SetFocus(owner);
    if (!(thread = CreateThread(NULL, 0, commands, NULL, 0, NULL))) return 2;
    CloseHandle(thread);
    record("ready");
    while (GetMessageW(&msg, NULL, 0, 0) > 0) DispatchMessageW(&msg);
    return 0;
}
