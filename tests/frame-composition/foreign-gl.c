/* Render into another process's GL child across a resize or a change in frame ownership. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <GL/gl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static HWND caption, initial_paint;
enum { SAMPLE_RED, SAMPLE_GREEN, SAMPLE_BLUE, SAMPLE_YELLOW, SAMPLE_ATTACHED, SAMPLE_READY,
       SAMPLE_HIDDEN, SAMPLE_RESTORED };
static const char *const phases[] = {"red", "green", "blue", "yellow", "attached", "ready", "hidden", "restored"};
static LRESULT CALLBACK proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp);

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

static LRESULT CALLBACK proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp)
{
    if (msg == WM_ERASEBKGND) return 1;
    if (msg == WM_PAINT)
    {
        PAINTSTRUCT ps;
        HDC dc;
        if (hwnd != initial_paint)
        {
            ValidateRect(hwnd, NULL);
            return 0;
        }
        dc = BeginPaint(hwnd, &ps);
        FillRect(dc, &ps.rcPaint, GetStockObject(WHITE_BRUSH));
        EndPaint(hwnd, &ps);
        return 0;
    }
    if (msg == WM_APP)
    {
        if (lp) return SetWindowPos((HWND)wp, NULL, 11, 10, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOZORDER);
        return SetWindowPos((HWND)wp, NULL, 0, 0, 480, 360, SWP_NOMOVE | SWP_NOACTIVATE | SWP_NOZORDER);
    }
    if (msg == WM_APP + 1)
    {
        if ((UINT_PTR)lp >= ARRAYSIZE(phases)) return FALSE;
        if (lp == SAMPLE_ATTACHED)
        {
            SetActiveWindow(hwnd);
            if (!SetWindowPos(hwnd, NULL, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE)) return FALSE;
            if (!(caption = create_title(hwnd))) return FALSE;
        }
        if (lp == SAMPLE_HIDDEN) ShowWindow(hwnd, SW_HIDE);
        if (lp == SAMPLE_RESTORED) ShowWindow(hwnd, SW_SHOW);
        printf("sample %s %lu %lu %lu\n", phases[lp],
               (unsigned long)(UINT_PTR)GetPropA(hwnd, "__wine_x11_whole_window"),
               (unsigned long)(UINT_PTR)GetPropA(hwnd, "__wine_x11_wm_window"),
               caption ? (unsigned long)(UINT_PTR)GetPropA(caption, "__wine_x11_whole_window") : 0);
        fflush(stdout);
        return TRUE;
    }
    return DefWindowProcA(hwnd, msg, wp, lp);
}

/* Only the renderer waits for the external observer. Keep the owner pumping X11 events. */
static BOOL sample(HWND child, int phase)
{
    return SendMessageA(GetParent(child), WM_APP + 1, (WPARAM)child, phase) && getchar() != EOF;
}

static int render(HWND child, BOOL popup, BOOL late, BOOL move_child)
{
    PIXELFORMATDESCRIPTOR pfd = {.nSize = sizeof(pfd), .nVersion = 1,
        .dwFlags = PFD_DRAW_TO_WINDOW | PFD_SUPPORT_OPENGL | PFD_DOUBLEBUFFER,
        .iPixelType = PFD_TYPE_RGBA, .cColorBits = 24};
    HDC dc = GetDC(child);
    HGLRC rc;
    int format = ChoosePixelFormat(dc, &pfd);
    if (!format || !SetPixelFormat(dc, format, &pfd)) return 2;
    if (!(rc = wglCreateContext(dc)) || !wglMakeCurrent(dc, rc)) return 3;
    if (popup && !sample(child, SAMPLE_READY)) return 9;
    for (int i = SAMPLE_RED; i <= SAMPLE_BLUE; i++)
    {
        glClearColor(i == SAMPLE_RED, i == SAMPLE_GREEN, i == SAMPLE_BLUE, 1);
        glClear(GL_COLOR_BUFFER_BIT);
        glFinish();
        if (!popup && i == SAMPLE_GREEN && !SendMessageA(GetParent(child), WM_APP, (WPARAM)child, FALSE)) return 11;
        if (!SwapBuffers(dc)) return 4;
        GdiFlush();
        if (popup)
        {
            if (!sample(child, i)) return 9;
            if (i == SAMPLE_RED && late)
            {
                if (!sample(child, SAMPLE_ATTACHED)) return 10;
                if (move_child && !SendMessageA(GetParent(child), WM_APP, (WPARAM)child, TRUE)) return 11;
            }
            continue;
        }
        HDC readback = GetDC(child);
        printf("frame %d %lx %lx\n", i, GetPixel(readback, 100, 100), GetPixel(readback, i ? 442 : 285, i ? 315 : 186));
        ReleaseDC(child, readback);
        fflush(stdout);
    }
    if (late && !move_child)
    {
        if (!sample(child, SAMPLE_HIDDEN) || !sample(child, SAMPLE_RESTORED)) return 12;
        glClearColor(1, 1, 0, 1);
        glClear(GL_COLOR_BUFFER_BIT);
        if (!SwapBuffers(dc) || !sample(child, SAMPLE_YELLOW)) return 13;
    }
    wglMakeCurrent(NULL, NULL);
    wglDeleteContext(rc);
    ReleaseDC(child, dc);
    return 0;
}

int main(int argc, char **argv)
{
    WNDCLASSA wc = {.lpfnWndProc = proc, .lpszClassName = "ForeignGL"};
    HWND window, child;
    MSG msg;
    char path[MAX_PATH], cmd[MAX_PATH + 64];
    PROCESS_INFORMATION pi;
    STARTUPINFOA si = {.cb = sizeof(si)};
    DWORD result;
    const char *mode = argc > 1 ? argv[1] : "resize";
    BOOL popup = strcmp(mode, "resize") != 0;
    BOOL late = popup && strcmp(mode, "active") != 0;
    SetProcessDPIAware();
    if (argc == 3) return render((HWND)(UINT_PTR)strtoul(argv[2], NULL, 16), popup, late, !strcmp(mode, "move"));
    if (!RegisterClassA(&wc)) return 5;
    window = CreateWindowA(wc.lpszClassName, "Foreign GL", WS_POPUP | WS_VISIBLE | WS_CLIPCHILDREN,
                           100, 100, 600, 440, NULL, NULL, NULL, NULL);
    if (popup && window)
        window = CreateWindowA(wc.lpszClassName, "Fixed popup", WS_POPUP | WS_CLIPCHILDREN,
                               120, 120, 540, 400, window, NULL, NULL, NULL);
    /* A fixed ARGB popup is not mapped until its first real paint. */
    if (popup && window)
    {
        initial_paint = window;
        ShowWindow(window, late ? SW_SHOWNOACTIVATE : SW_SHOW);
        if (!RedrawWindow(window, NULL, NULL, RDW_INVALIDATE | RDW_UPDATENOW)) return 6;
        initial_paint = NULL;
    }
    child = CreateWindowA(wc.lpszClassName, "", WS_CHILD | WS_VISIBLE, 10, 10, 320, 220, window, NULL, NULL, NULL);
    if (!window || !child || (popup && !late && !(caption = create_title(window)))) return 6;
    GetModuleFileNameA(NULL, path, sizeof(path));
    snprintf(cmd, sizeof(cmd), "\"%s\" %s %lx", path, mode, (unsigned long)(UINT_PTR)child);
    if (!CreateProcessA(path, cmd, NULL, NULL, TRUE, 0, NULL, NULL, &si, &pi)) return 7;
    CloseHandle(pi.hThread);
    while (MsgWaitForMultipleObjects(1, &pi.hProcess, FALSE, 15000, QS_ALLINPUT) == WAIT_OBJECT_0 + 1)
        while (PeekMessageA(&msg, NULL, 0, 0, PM_REMOVE)) DispatchMessageA(&msg);
    if (!GetExitCodeProcess(pi.hProcess, &result)) return 8;
    CloseHandle(pi.hProcess);
    DestroyWindow(window);
    return result;
}
