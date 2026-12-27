#define _WIN32_WINNT 0x0601
#include <windows.h>
#include <shellapi.h>
#include <imm.h>
#include <stdio.h>
#include <string.h>

/* Wine exports this IMM entry point, which MinGW omits from imm.h. */
BOOL WINAPI ImmProcessKey(HWND, HKL, UINT, LPARAM, DWORD);

static HWND window;
static NOTIFYICONDATAW data;
static BOOL poll_cursor;
static enum { MENU_NONE, MENU_NORMAL, MENU_BEFORE_FOREGROUND } open_menu;
static HWND menu, peer;

static unsigned long whole_window(HWND hwnd)
{
    return (unsigned long)(ULONG_PTR)GetPropW(hwnd, L"__wine_x11_whole_window");
}

static unsigned long native_window(HWND hwnd)
{
    HANDLE frame = GetPropW(hwnd, L"__wine_x11_wm_window");
    return frame ? (unsigned long)(ULONG_PTR)frame : whole_window(hwnd);
}

enum icon_style { ICON_SOLID, ICON_TRANSPARENT, ICON_STRIPES };

static HICON make_icon(unsigned size, enum icon_style style)
{
    BITMAPINFO info = {0};
    ICONINFO icon = {0};
    HICON result;
    DWORD *pixels;
    BYTE mask[512];
    unsigned i;

    info.bmiHeader.biSize = sizeof(info.bmiHeader);
    info.bmiHeader.biWidth = size;
    info.bmiHeader.biHeight = -(LONG)size;
    info.bmiHeader.biPlanes = 1;
    info.bmiHeader.biBitCount = 32;
    icon.fIcon = TRUE;
    icon.hbmColor = CreateDIBSection(NULL, &info, DIB_RGB_COLORS, (void **)&pixels, NULL, 0);
    if (!icon.hbmColor) return NULL;
    for (i = 0; i < size * size; i++)
    {
        unsigned x = i % size, y = i / size, edge = size / 8;
        if (style == ICON_STRIPES)
        {
            if (x < edge || y < edge || x >= size - edge || y >= size - edge) pixels[i] = 0;
            else if (y < edge + 2) pixels[i] = 0x4000ee99; /* 25% alpha */
            else pixels[i] = x % 2 ? 0xffee0099 : 0xff00ee99;
        }
        else pixels[i] = size == 1 || style == ICON_TRANSPARENT ? 0 : 0xff336699;
    }
    memset(mask, style == ICON_TRANSPARENT ? 255 : 0, sizeof(mask));
    icon.hbmMask = CreateBitmap(size, size, 1, 1, mask);
    result = CreateIconIndirect(&icon);
    DeleteObject(icon.hbmColor);
    DeleteObject(icon.hbmMask);
    return result;
}

static LRESULT CALLBACK procedure(HWND hwnd, UINT message, WPARAM wparam, LPARAM lparam)
{
    if (message == WM_APP)
    {
        const char *stage = (const char *)lparam;
        DWORD operation = NIM_MODIFY;
        HICON icon = NULL;
        BOOL ok;

        if (!strcmp(stage, "minimize-alone"))
        {
            /* Bare Xvfb has no WM to deactivate the only task on minimization. */
            ShowWindow(hwnd, SW_SHOWMINNOACTIVE);
            SetActiveWindow(NULL);
            open_menu = MENU_BEFORE_FOREGROUND;
            printf("{\"stage\":\"minimize-alone\",\"minimized\":%d}\n", !!IsIconic(hwnd));
            fflush(stdout);
            return 0;
        }
        if (!strcmp(stage, "minimize") || !strcmp(stage, "state"))
        {
            if (!strcmp(stage, "minimize"))
            {
                ShowWindow(hwnd, SW_SHOWMINNOACTIVE);
                if (!peer)
                    peer = CreateWindowW(L"STATIC", L"Foreground", WS_OVERLAPPEDWINDOW | WS_VISIBLE,
                                         400, 250, 180, 90, NULL, NULL, GetModuleHandleW(NULL), NULL);
                SetForegroundWindow(peer);
            }
            printf("{\"stage\":\"state\",\"minimized\":%d,\"peer_foreground\":%d,\"xid\":%lu,\"whole\":%lu}\n",
                   !!IsIconic(hwnd), peer && GetForegroundWindow() == peer, native_window(peer), whole_window(peer));
            fflush(stdout);
            return 0;
        }
        if (!strcmp(stage, "edit"))
        {
            HIMC context;
            HKL layout = GetKeyboardLayout(0);
            BOOL composing, idle;

            ShowWindow(hwnd, SW_RESTORE);
            SetForegroundWindow(hwnd);
            SetFocus(hwnd);
            ImmAssociateContextEx(hwnd, NULL, IACE_DEFAULT);
            context = ImmGetContext(hwnd);
            composing = context && ImmSetCompositionStringW(context, SCS_SETSTR, L"a", sizeof(WCHAR), NULL, 0)
                        && ImmProcessKey(hwnd, layout, VK_ESCAPE, 0x10001, 0);
            idle = context && ImmNotifyIME(context, NI_COMPOSITIONSTR, CPS_CANCEL, 0)
                   && !ImmProcessKey(hwnd, layout, VK_ESCAPE, 0x10001, 0);
            printf("{\"stage\":\"edit\",\"layout\":%u,\"composing\":%d,\"idle\":%d}\n",
                   HIWORD(layout), composing, idle);
            if (context) ImmReleaseContext(hwnd, context);
            fflush(stdout);
            return 0;
        }
        if (!strcmp(stage, "editor"))
        {
            printf("{\"stage\":\"editor\",\"xid\":%lu,\"whole\":%lu,\"focused\":%d}\n",
                   native_window(hwnd), whole_window(hwnd), GetFocus() == hwnd);
            fflush(stdout);
            return 0;
        }
        if (!strcmp(stage, "standalone"))
        {
            HWND tray = FindWindowW(L"Shell_TrayWnd", NULL);
            HWND child = FindWindowExW(tray, NULL, L"__wine_tray_icon", NULL);
            RECT rc = {0};
            BOOL visible = tray && IsWindowVisible(child) && GetWindowRect(child, &rc);

            open_menu = MENU_NORMAL;
            printf("{\"stage\":\"standalone\",\"visible\":%d,\"x\":%ld,\"y\":%ld}\n",
                   visible, (rc.left + rc.right) / 2, (rc.top + rc.bottom) / 2);
            fflush(stdout);
            return 0;
        }
        if (!strcmp(stage, "arm"))
        {
            open_menu = MENU_NORMAL;
            puts("{\"stage\":\"arm\"}");
            fflush(stdout);
            return 0;
        }
        if (!strcmp(stage, "menu"))
        {
            printf("{\"stage\":\"menu\",\"xid\":%lu,\"minimized\":%d,\"foreground\":%d,\"focused\":%d}\n",
                   native_window(menu), !!IsIconic(hwnd), GetForegroundWindow() == hwnd, GetFocus() == hwnd);
            fflush(stdout);
            return 0;
        }
        if (!strcmp(stage, "poll"))
        {
            poll_cursor = TRUE;
            puts("{\"stage\":\"poll\"}");
            fflush(stdout);
            return 0;
        }
        data.uFlags = NIF_ICON | NIF_TIP | NIF_MESSAGE;
        data.hBalloonIcon = NULL;
        if (!strcmp(stage, "add") || !strcmp(stage, "readd")) operation = NIM_ADD;
        if (!strcmp(stage, "delete")) operation = NIM_DELETE;
        if (!strncmp(stage, "notify", 6) || !strcmp(stage, "add-notify") || !strcmp(stage, "cancel"))
        {
            data.uFlags = NIF_INFO;
            data.uTimeout = !strcmp(stage, "notify-long") ? 60000 : 1;
            data.dwInfoFlags = NIIF_INFO;
            lstrcpyW(data.szInfoTitle, L"\x901a\x77e5 <title>");
            lstrcpyW(data.szInfo, L"\x4e2d\x6587 <tag> & text");
            if (!strcmp(stage, "cancel")) data.szInfo[0] = 0;
            if (!strcmp(stage, "notify-warning")) data.dwInfoFlags = NIIF_WARNING;
            if (!strcmp(stage, "notify-error")) data.dwInfoFlags = NIIF_ERROR;
            if (!strcmp(stage, "notify-custom"))
            {
                data.dwInfoFlags = NIIF_USER | NIIF_NOSOUND;
                data.hBalloonIcon = icon = make_icon(32, ICON_SOLID);
            }
            if (!strcmp(stage, "notify-tray")) data.dwInfoFlags = NIIF_USER;
            if (!strcmp(stage, "add-notify"))
            {
                operation = NIM_ADD;
                data.uFlags |= NIF_ICON | NIF_TIP | NIF_MESSAGE;
                data.hIcon = icon = make_icon(64, ICON_SOLID);
            }
        }
        else if (!strcmp(stage, "version4"))
        {
            operation = NIM_SETVERSION;
            data.uFlags = 0;
            data.uVersion = NOTIFYICON_VERSION_4;
        }
        else if (!strcmp(stage, "hide") || !strcmp(stage, "show"))
        {
            data.uFlags = NIF_STATE;
            data.dwStateMask = NIS_HIDDEN;
            data.dwState = !strcmp(stage, "hide") ? NIS_HIDDEN : 0;
        }
        else if (!strcmp(stage, "add") || !strcmp(stage, "normal")) icon = make_icon(64, ICON_SOLID);
        else if (!strcmp(stage, "small")) icon = make_icon(32, ICON_SOLID);
        else if (!strcmp(stage, "black")) icon = make_icon(1, ICON_SOLID);
        else if (!strcmp(stage, "transparent")) icon = make_icon(1, ICON_TRANSPARENT);
        else if (!strcmp(stage, "stripes16")) icon = make_icon(16, ICON_STRIPES);
        else if (!strcmp(stage, "stripes32")) icon = make_icon(32, ICON_STRIPES);
        else if (!strcmp(stage, "tip"))
        {
            data.uFlags = NIF_TIP;
            lstrcpyW(data.szTip, L"Tray updated");
        }
        if (operation == NIM_ADD) lstrcpyW(data.szTip, L"Tray regression");
        if (data.uFlags & NIF_ICON) data.hIcon = icon;
        if (!strcmp(stage, "add-peer") || !strcmp(stage, "delete-peer"))
        {
            NOTIFYICONDATAW other = data;
            other.uID++;
            if (!strcmp(stage, "add-peer"))
            {
                other.hIcon = icon = make_icon(64, ICON_SOLID);
                ok = Shell_NotifyIconW(NIM_ADD, &other);
            }
            else ok = Shell_NotifyIconW(NIM_DELETE, &other);
        }
        else ok = Shell_NotifyIconW(operation, &data);
        if (icon) DestroyIcon(icon);
        printf("{\"stage\":\"%s\",\"ok\":%d}\n", stage, ok);
        fflush(stdout);
        return 0;
    }
    if (message == WM_APP + 2)
    {
        POINT point;
        if (!GetCursorPos(&point)) return 0;
        if (open_menu && LOWORD(lparam) == WM_RBUTTONDOWN)
        {
            BOOL late = open_menu == MENU_BEFORE_FOREGROUND;

            open_menu = MENU_NONE;
            menu = CreateWindowExW(WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST, L"STATIC", L"Tray menu",
                                   WS_POPUP, point.x, point.y, 120, 110, hwnd, NULL, GetModuleHandleW(NULL), NULL);
            if (!late) SetForegroundWindow(hwnd);
            ShowWindow(menu, SW_SHOWNOACTIVATE);
            if (late) SetForegroundWindow(hwnd);
        }
        printf("{\"stage\":\"callback\",\"wparam\":%lu,\"lparam\":%lu,\"x\":%ld,\"y\":%ld}\n",
               (unsigned long)wparam, (unsigned long)lparam, point.x, point.y);
        fflush(stdout);
        if (poll_cursor && LOWORD(lparam) == WM_RBUTTONUP)
        {
            DWORD start = GetTickCount();
            POINT current = point;
            poll_cursor = FALSE;
            /* Menus can poll without draining the thread's hardware message queue. */
            while (GetTickCount() - start < 1500)
            {
                Sleep(10);
                if (GetCursorPos(&current) && (current.x != point.x || current.y != point.y)) break;
            }
            printf("{\"stage\":\"polled\",\"x\":%ld,\"y\":%ld}\n", current.x, current.y);
            fflush(stdout);
        }
        return 0;
    }
    if (message == WM_APP + 1)
    {
        Shell_NotifyIconW(NIM_DELETE, &data);
        if (menu) DestroyWindow(menu);
        if (peer) DestroyWindow(peer);
        DestroyWindow(hwnd);
        return 0;
    }
    if (message == WM_DESTROY) { PostQuitMessage(0); return 0; }
    return DefWindowProcW(hwnd, message, wparam, lparam);
}

static DWORD WINAPI commands(void *unused)
{
    char line[80];
    (void)unused;
    while (fgets(line, sizeof(line), stdin))
    {
        line[strcspn(line, "\r\n")] = 0;
        if (!strcmp(line, "quit")) break;
        if (!strcmp(line, "move"))
        {
            SetCursorPos(400 + sizeof(void *) * 8, 267);
            continue;
        }
        SendMessageW(window, WM_APP, 0, (LPARAM)line);
    }
    PostMessageW(window, WM_APP + 1, 0, 0);
    return 0;
}

int main(void)
{
    WNDCLASSW cls = {0};
    MSG message;
    HANDLE worker;

    cls.lpszClassName = L"WeComTrayRegression";
    cls.lpfnWndProc = procedure;
    cls.hInstance = GetModuleHandleW(NULL);
    if (!RegisterClassW(&cls)) return 2;
    /* Leave the upper left corner free for Explorer's standalone tray. */
    window = CreateWindowW(cls.lpszClassName, L"Tray regression", WS_OVERLAPPEDWINDOW,
                           200, 150, 100, 100, NULL, NULL, cls.hInstance, NULL);
    if (!window) return 3;
    ImmAssociateContext(window, NULL);
    data.cbSize = sizeof(data);
    data.hWnd = window;
    data.uID = 71;
    data.uCallbackMessage = WM_APP + 2;
    printf("{\"stage\":\"ready\",\"bits\":%u}\n", (unsigned)sizeof(void *) * 8);
    fflush(stdout);
    worker = CreateThread(NULL, 0, commands, NULL, 0, NULL);
    if (!worker) return 4;
    CloseHandle(worker);
    while (GetMessageW(&message, NULL, 0, 0) > 0)
    {
        if (menu && message.message == WM_KEYDOWN && message.wParam == VK_PROCESSKEY)
        {
            puts("{\"stage\":\"processkey\"}");
            fflush(stdout);
            continue;
        }
        if (menu && message.message == WM_KEYDOWN && message.wParam == VK_ESCAPE)
        {
            BOOL owner = message.hwnd == window;
            BOOL focused = GetForegroundWindow() == window && GetFocus() == window;
            if (owner && DestroyWindow(menu)) menu = NULL;
            printf("{\"stage\":\"escaped\",\"owner\":%d,\"focused\":%d,\"closed\":%d,\"minimized\":%d}\n",
                   owner, focused, !menu, !!IsIconic(window));
            fflush(stdout);
            continue;
        }
        TranslateMessage(&message);
        DispatchMessageW(&message);
    }
    return 0;
}
