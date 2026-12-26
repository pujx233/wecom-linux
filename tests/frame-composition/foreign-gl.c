/* The renderer learns about a foreign child resize between glFinish and SwapBuffers. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <GL/gl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static LRESULT CALLBACK proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp)
{
    if (msg == WM_ERASEBKGND) return 1;
    if (msg == WM_PAINT) { ValidateRect(hwnd, NULL); return 0; }
    if (msg == WM_APP)
    {
        SetWindowPos((HWND)wp, NULL, 0, 0, 480, 360, SWP_NOMOVE | SWP_NOACTIVATE | SWP_NOZORDER);
        return 0;
    }
    return DefWindowProcA(hwnd, msg, wp, lp);
}

static int render(HWND child, BOOL popup)
{
    PIXELFORMATDESCRIPTOR pfd = {.nSize = sizeof(pfd), .nVersion = 1,
        .dwFlags = PFD_DRAW_TO_WINDOW | PFD_SUPPORT_OPENGL | PFD_DOUBLEBUFFER,
        .iPixelType = PFD_TYPE_RGBA, .cColorBits = 24};
    HDC dc = GetDC(child);
    HGLRC rc;
    int format = ChoosePixelFormat(dc, &pfd);
    if (!format || !SetPixelFormat(dc, format, &pfd)) return 2;
    if (!(rc = wglCreateContext(dc)) || !wglMakeCurrent(dc, rc)) return 3;
    for (int i = 0; i < 3; i++)
    {
        glClearColor(i == 0, i == 1, i == 2, 1);
        glClear(GL_COLOR_BUFFER_BIT);
        glFinish();
        if (i == 1) SendMessageA(GetParent(child), WM_APP, (WPARAM)child, 0);
        if (!SwapBuffers(dc)) return 4;
        GdiFlush();
        Sleep(80);
        if (popup) continue;
        HDC readback = GetDC(child);
        printf("frame %d %lx %lx\n", i, GetPixel(readback, 100, 100), GetPixel(readback, i ? 442 : 285, i ? 315 : 186));
        ReleaseDC(child, readback);
        fflush(stdout);
    }
    wglMakeCurrent(NULL, NULL);
    wglDeleteContext(rc);
    ReleaseDC(child, dc);
    return 0;
}

/* The title is still translucent when the GPU process presents a new frame below it. */
static HWND create_title(HWND owner)
{
    WNDCLASSA wc = {.lpfnWndProc = proc, .lpszClassName = "TitleBarWindow"};
    BITMAPINFO info = {.bmiHeader = {.biSize = sizeof(BITMAPINFOHEADER), .biWidth = 540, .biHeight = -28,
                                     .biPlanes = 1, .biBitCount = 32}};
    BLENDFUNCTION blend = {AC_SRC_OVER, 0, 255, AC_SRC_ALPHA};
    POINT origin = {0, 0};
    SIZE size = {540, 28};
    RECT rect;
    HWND title;
    HDC dc;
    HBITMAP bitmap, old;
    void *pixels;

    if (!RegisterClassA(&wc) || !GetWindowRect(owner, &rect)) return NULL;
    title = CreateWindowExA(WS_EX_LAYERED | WS_EX_TOOLWINDOW, wc.lpszClassName, "", WS_POPUP,
                            rect.left, rect.top, size.cx, size.cy, owner, NULL, NULL, NULL);
    if (!title || !(dc = CreateCompatibleDC(NULL))) return NULL;
    bitmap = CreateDIBSection(dc, &info, DIB_RGB_COLORS, &pixels, NULL, 0);
    if (!bitmap)
    {
        DeleteDC(dc);
        return NULL;
    }
    memset(pixels, 1, size.cx * size.cy * 4);
    old = SelectObject(dc, bitmap);
    if (!UpdateLayeredWindow(title, NULL, NULL, &size, dc, &origin, 0, &blend, ULW_ALPHA)) title = NULL;
    SelectObject(dc, old);
    DeleteObject(bitmap);
    DeleteDC(dc);
    if (title) ShowWindow(title, SW_SHOWNOACTIVATE);
    return title;
}

int main(int argc, char **argv)
{
    WNDCLASSA wc = {.lpfnWndProc = proc, .lpszClassName = "ForeignGL"};
    HWND window, child, title = NULL;
    MSG msg;
    char path[MAX_PATH], cmd[MAX_PATH + 64];
    PROCESS_INFORMATION pi;
    STARTUPINFOA si = {.cb = sizeof(si)};
    DWORD result;
    SetProcessDPIAware();
    BOOL popup = argc == 2 && !strcmp(argv[1], "popup");
    if (argc > 1 && !popup) return render((HWND)(UINT_PTR)strtoul(argv[1], NULL, 16), argc == 3);
    if (!RegisterClassA(&wc)) return 5;
    window = CreateWindowA(wc.lpszClassName, "Foreign GL", WS_POPUP | WS_VISIBLE | WS_CLIPCHILDREN,
                           100, 100, 600, 440, NULL, NULL, NULL, NULL);
    if (popup && window)
        window = CreateWindowA(wc.lpszClassName, "Fixed popup", WS_POPUP | WS_VISIBLE | WS_CLIPCHILDREN,
                               120, 120, 540, 400, window, NULL, NULL, NULL);
    child = CreateWindowA(wc.lpszClassName, "", WS_CHILD | WS_VISIBLE, 10, 10, 320, 220, window, NULL, NULL, NULL);
    if (!window || !child || (popup && !(title = create_title(window)))) return 6;
    GetModuleFileNameA(NULL, path, sizeof(path));
    snprintf(cmd, sizeof(cmd), "\"%s\" %lx%s", path, (unsigned long)(UINT_PTR)child, popup ? " popup" : "");
    if (!CreateProcessA(path, cmd, NULL, NULL, TRUE, 0, NULL, NULL, &si, &pi)) return 7;
    CloseHandle(pi.hThread);
    while (MsgWaitForMultipleObjects(1, &pi.hProcess, FALSE, 15000, QS_ALLINPUT) == WAIT_OBJECT_0 + 1)
        while (PeekMessageA(&msg, NULL, 0, 0, PM_REMOVE)) DispatchMessageA(&msg);
    if (!GetExitCodeProcess(pi.hProcess, &result)) return 8;
    CloseHandle(pi.hProcess);
    if (popup && !result)
    {
        printf("popup %lu %lu\n", (unsigned long)(UINT_PTR)GetPropA(window, "__wine_x11_whole_window"),
               (unsigned long)(UINT_PTR)GetPropA(title, "__wine_x11_whole_window"));
        fflush(stdout);
        getchar();
    }
    DestroyWindow(window);
    return result;
}
