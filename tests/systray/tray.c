#define _WIN32_WINNT 0x0601
#include <windows.h>
#include <shellapi.h>
#include <stdio.h>
#include <string.h>

static HWND window;
static NOTIFYICONDATAW data;

static HICON make_icon(unsigned size, BOOL transparent)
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
    for (i = 0; i < size * size; i++) pixels[i] = size == 1 || transparent ? 0 : 0xff336699;
    memset(mask, transparent ? 255 : 0, sizeof(mask));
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
                data.hBalloonIcon = icon = make_icon(32, FALSE);
            }
            if (!strcmp(stage, "notify-tray")) data.dwInfoFlags = NIIF_USER;
            if (!strcmp(stage, "add-notify"))
            {
                operation = NIM_ADD;
                data.uFlags |= NIF_ICON | NIF_TIP | NIF_MESSAGE;
                data.hIcon = icon = make_icon(64, FALSE);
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
        else if (!strcmp(stage, "add") || !strcmp(stage, "normal")) icon = make_icon(64, FALSE);
        else if (!strcmp(stage, "small")) icon = make_icon(32, FALSE);
        else if (!strcmp(stage, "black")) icon = make_icon(1, FALSE);
        else if (!strcmp(stage, "transparent")) icon = make_icon(1, TRUE);
        else if (!strcmp(stage, "tip")) data.uFlags = NIF_TIP;
        if (data.uFlags & NIF_ICON) data.hIcon = icon;
        ok = Shell_NotifyIconW(operation, &data);
        if (icon) DestroyIcon(icon);
        printf("{\"stage\":\"%s\",\"ok\":%d}\n", stage, ok);
        fflush(stdout);
        return 0;
    }
    if (message == WM_APP + 2)
    {
        printf("{\"stage\":\"callback\",\"wparam\":%lu,\"lparam\":%lu}\n",
               (unsigned long)wparam, (unsigned long)lparam);
        fflush(stdout);
        return 0;
    }
    if (message == WM_APP + 1)
    {
        Shell_NotifyIconW(NIM_DELETE, &data);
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
    window = CreateWindowW(cls.lpszClassName, L"Tray regression", WS_OVERLAPPEDWINDOW,
                           0, 0, 100, 100, NULL, NULL, cls.hInstance, NULL);
    if (!window) return 3;
    data.cbSize = sizeof(data);
    data.hWnd = window;
    data.uID = 71;
    data.uCallbackMessage = WM_APP + 2;
    lstrcpyW(data.szTip, L"Tray regression");
    printf("{\"stage\":\"ready\",\"bits\":%u}\n", (unsigned)sizeof(void *) * 8);
    fflush(stdout);
    worker = CreateThread(NULL, 0, commands, NULL, 0, NULL);
    if (!worker) return 4;
    CloseHandle(worker);
    while (GetMessageW(&message, NULL, 0, 0) > 0)
    {
        TranslateMessage(&message);
        DispatchMessageW(&message);
    }
    return 0;
}
