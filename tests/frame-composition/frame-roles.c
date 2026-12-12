#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>

static HWND owner, content, peer;
static unsigned sequence;
static BOOL visual_ok;
static BOOL input_only;
static DWORD expected_exstyle;
static unsigned int owner_presses, content_presses, peer_presses;

static void rebuild_visual(void)
{
    BITMAPINFO info = {0};
    RECT rect;
    POINT source = {0}, destination;
    BLENDFUNCTION blend = {AC_SRC_OVER, 0, 255, AC_SRC_ALPHA};
    HDC screen = GetDC(NULL), memory = CreateCompatibleDC(screen);
    HBITMAP bitmap, previous;
    DWORD *pixels;
    SIZE size;
    int i;

    GetWindowRect(content, &rect);
    destination.x = rect.left;
    destination.y = rect.top;
    size.cx = rect.right - rect.left;
    size.cy = rect.bottom - rect.top;
    info.bmiHeader.biSize = sizeof(info.bmiHeader);
    info.bmiHeader.biWidth = size.cx;
    info.bmiHeader.biHeight = -size.cy;
    info.bmiHeader.biPlanes = 1;
    info.bmiHeader.biBitCount = 32;
    info.bmiHeader.biCompression = BI_RGB;
    bitmap = CreateDIBSection(screen, &info, DIB_RGB_COLORS, (void **)&pixels, NULL, 0);
    previous = SelectObject(memory, bitmap);
    for (i = 0; i < size.cx * size.cy; ++i) pixels[i] = 0xff0000ff;
    SetWindowLongA(content, GWL_EXSTYLE, GetWindowLongA(content, GWL_EXSTYLE) | WS_EX_LAYERED);
    expected_exstyle |= WS_EX_LAYERED;
    visual_ok = UpdateLayeredWindow(content, screen, &destination, &size, memory, &source, 0, &blend, ULW_ALPHA);
    SelectObject(memory, previous);
    DeleteObject(bitmap);
    DeleteDC(memory);
    ReleaseDC(NULL, screen);
}

static LRESULT CALLBACK proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp)
{
    if (msg == WM_NCCREATE)
        SetWindowLongPtrA(hwnd, GWLP_USERDATA, (LONG_PTR)((CREATESTRUCTA *)lp)->lpCreateParams);
    if (msg == WM_NCCALCSIZE) return 0;
    if (msg == WM_NCHITTEST && input_only) return HTCLIENT;
    if (msg == WM_LBUTTONDOWN)
    {
        if (hwnd == owner) owner_presses++;
        if (hwnd == content) content_presses++;
        if (hwnd == peer) peer_presses++;
        return 0;
    }
    if (msg == WM_PAINT)
    {
        PAINTSTRUCT ps;
        HDC dc = BeginPaint(hwnd, &ps);
        HBRUSH brush = CreateSolidBrush((COLORREF)GetWindowLongPtrA(hwnd, GWLP_USERDATA));
        FillRect(dc, &ps.rcPaint, brush);
        DeleteObject(brush);
        EndPaint(hwnd, &ps);
        return 0;
    }
    if (msg == WM_APP)
    {
        char *command = (char *)lp;
        if (!strcmp(command, "normal"))
        {
            SetWindowPos(content, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE);
            expected_exstyle &= ~WS_EX_TOPMOST;
        }
        else if (!strcmp(command, "promote"))
        {
            SetWindowPos(content, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE);
            expected_exstyle |= WS_EX_TOPMOST;
        }
        else if (!strcmp(command, "resize"))
            SetWindowPos(content, NULL, 0, 0, 200, 200, SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE);
        else if (!strcmp(command, "hide")) ShowWindow(content, SW_HIDE);
        else if (!strcmp(command, "show")) ShowWindow(content, SW_SHOWNOACTIVATE);
        else if (!strcmp(command, "paint"))
        {
            InvalidateRect(content, NULL, FALSE);
            UpdateWindow(content);
        }
        else if (!strcmp(command, "childify"))
        {
            DWORD style = GetWindowLongA(content, GWL_STYLE);
            SetWindowLongA(content, GWL_STYLE, (style & ~WS_POPUP) | WS_CHILD);
            SetParent(content, owner);
            SetWindowPos(content, NULL, 0, 0, 0, 0,
                         SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED);
        }
        else if (!strcmp(command, "restore-top"))
        {
            DWORD style = GetWindowLongA(content, GWL_STYLE);
            SetParent(content, NULL);
            SetWindowLongA(content, GWL_STYLE, (style & ~WS_CHILD) | WS_POPUP);
            SetWindowLongPtrA(content, GWLP_HWNDPARENT, (LONG_PTR)owner);
            SetWindowPos(content, NULL, 400, 300, 200, 200,
                         SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED);
            ShowWindow(content, SW_SHOWNOACTIVATE);
            UpdateWindow(content);
        }
        else if (!strcmp(command, "visual-rebuild")) rebuild_visual();
        else if (!strcmp(command, "activate") || !strcmp(command, "activate-peer"))
        {
            HWND target = !strcmp(command, "activate") ? owner : peer;
            SetForegroundWindow(target);
            SetWindowPos(target, HWND_TOP, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE);
        }
        else if (!strcmp(command, "destroy"))
        {
            DestroyWindow(content);
            content = NULL;
        }
        else if (!strcmp(command, "reowner") || !strcmp(command, "unown"))
        {
            SetWindowLongPtrA(content, GWLP_HWNDPARENT, !strcmp(command, "reowner") ? (LONG_PTR)peer : 0);
            SetWindowPos(content, NULL, 0, 0, 0, 0,
                         SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED);
        }
        else if (!strcmp(command, "state"))
        {
            RECT rect = {0};
            POINT origin = {0};
            if (content) GetWindowRect(content, &rect);
            ClientToScreen(owner, &origin);
            printf("{\"sequence\":%u,\"owner_frame\":%lu,\"frame\":%lu,\"body\":%lu,\"exstyle\":%lu,"
                   "\"width\":%ld,\"height\":%ld,\"owner_hwnd\":%llu,\"peer_hwnd\":%llu,"
                   "\"peer_frame\":%lu,\"owner_relation\":%llu,\"parent_relation\":%llu,"
                   "\"style\":%lu,\"visible\":%d,\"alive\":%d,\"content_hwnd\":%llu,\"visual_ok\":%d,"
                   "\"expected_exstyle\":%lu,\"owner_presses\":%u,\"content_presses\":%u,\"peer_presses\":%u,"
                   "\"rect\":[%ld,%ld,%ld,%ld],\"owner_client_origin\":[%ld,%ld],\"desktop_hwnd\":%llu}\n",
                   sequence, (unsigned long)(ULONG_PTR)GetPropA(owner, "__wine_x11_wm_window"),
                   (unsigned long)(ULONG_PTR)GetPropA(content, "__wine_x11_wm_window"),
                   (unsigned long)(ULONG_PTR)GetPropA(content, "__wine_x11_whole_window"),
                   (unsigned long)GetWindowLongA(content, GWL_EXSTYLE),
                   rect.right - rect.left, rect.bottom - rect.top,
                   (unsigned long long)(UINT_PTR)owner, (unsigned long long)(UINT_PTR)peer,
                   (unsigned long)(ULONG_PTR)GetPropA(peer, "__wine_x11_wm_window"),
                   (unsigned long long)(UINT_PTR)GetWindow(content, GW_OWNER),
                   (unsigned long long)(UINT_PTR)GetAncestor(content, GA_PARENT),
                   (unsigned long)GetWindowLongA(content, GWL_STYLE), IsWindowVisible(content), IsWindow(content),
                   (unsigned long long)(UINT_PTR)content, visual_ok, (unsigned long)expected_exstyle,
                   owner_presses, content_presses, peer_presses, rect.left, rect.top, rect.right, rect.bottom,
                   origin.x, origin.y, (unsigned long long)(UINT_PTR)GetDesktopWindow());
            fflush(stdout);
        }
        else if (!strcmp(command, "peer"))
        {
            ShowWindow(peer, SW_SHOW);
            SetWindowPos(peer, HWND_TOP, 400, 300, 200, 200, SWP_NOACTIVATE);
            UpdateWindow(peer);
        }
        else if (!strcmp(command, "quit")) PostQuitMessage(0);
        else
        {
            DWORD ex = WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE;
            DWORD style = WS_POPUP;
            int size = !strcmp(command, "zero") ? 0 : 200;
            BOOL decoration = !strcmp(command, "decoration");
            if (content) DestroyWindow(content);
            ShowWindow(peer, SW_HIDE);
            const char *class_name = decoration ? "FrameRoleDecoration" : "FrameRoleContent";
            if (decoration || !strcmp(command, "content") || !strcmp(command, "managed") ||
                !strcmp(command, "undeclared") || !strcmp(command, "prefix")) style |= WS_THICKFRAME;
            if (!strcmp(command, "undeclared") || !strcmp(command, "unmanaged") || !strcmp(command, "managed"))
                class_name = "FrameRolePopup";
            if (!strcmp(command, "prefix")) class_name = "FrameRoleContentExtra";
            if (!strcmp(command, "child")) style = WS_CHILD;
            if (!strcmp(command, "topmost")) ex |= WS_EX_TOPMOST;
            if (!strcmp(command, "managed")) ex &= ~WS_EX_LAYERED;
            expected_exstyle = ex;
            visual_ok = FALSE;
            content = CreateWindowExA(ex, class_name, command,
                                      style, 400, 300, size, size, owner, NULL, GetModuleHandleA(NULL),
                                      (void *)(ULONG_PTR)RGB(0, 0, 255));
            expected_exstyle = GetWindowLongA(content, GWL_EXSTYLE);
            if (ex & WS_EX_LAYERED) SetLayeredWindowAttributes(content, 0, 255, LWA_ALPHA);
            ShowWindow(content, SW_SHOWNOACTIVATE);
            UpdateWindow(content);
            ++sequence;
        }
        free(command);
        return 0;
    }
    return DefWindowProcA(hwnd, msg, wp, lp);
}
static DWORD WINAPI commands(void *unused)
{
    char line[40];
    (void)unused;
    while (fgets(line, sizeof(line), stdin))
    {
        line[strcspn(line, "\r\n")] = 0;
        char *copy = strdup(line);
        if (!PostMessageA(owner, WM_APP, 0, (LPARAM)copy)) { free(copy); break; }
        if (!strcmp(line, "quit")) break;
    }
    return 0;
}
int main(int argc, char **argv)
{
    WNDCLASSA wc = {0};
    MSG msg;
    input_only = argc == 2 && !strcmp(argv[1], "input");
    SetProcessDPIAware();
    wc.lpfnWndProc = proc;
    wc.hInstance = GetModuleHandleA(NULL);
    wc.lpszClassName = "FrameRoleContent";
    RegisterClassA(&wc);
    wc.lpszClassName = "FrameRoleDecoration";
    RegisterClassA(&wc);
    wc.lpszClassName = "FrameRolePopup";
    RegisterClassA(&wc);
    wc.lpszClassName = "FrameRoleContentExtra";
    RegisterClassA(&wc);
    owner = CreateWindowExA(0, "FrameRoleContent", "frame owner", WS_POPUP | WS_THICKFRAME,
                            300, 200, 640, 500, NULL, NULL, wc.hInstance, (void *)(ULONG_PTR)RGB(255, 255, 255));
    peer = CreateWindowExA(0, "FrameRoleContent", "unrelated peer", WS_POPUP | WS_THICKFRAME,
                           400, 300, 200, 200, NULL, NULL, wc.hInstance, (void *)(ULONG_PTR)RGB(255, 0, 0));
    ShowWindow(owner, SW_SHOW);
    UpdateWindow(owner);
    puts("{\"ready\":true}"); fflush(stdout);
    CreateThread(NULL, 0, commands, NULL, 0, NULL);
    while (GetMessageA(&msg, NULL, 0, 0) > 0) { TranslateMessage(&msg); DispatchMessageA(&msg); }
    return 0;
}
