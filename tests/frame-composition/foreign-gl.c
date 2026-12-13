/* The renderer learns about a foreign child resize between glFinish and SwapBuffers. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <GL/gl.h>
#include <stdio.h>
#include <stdlib.h>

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

static int render(HWND child)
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

int main(int argc, char **argv)
{
    WNDCLASSA wc = {.lpfnWndProc = proc, .lpszClassName = "ForeignGL"};
    HWND window, child;
    MSG msg;
    char path[MAX_PATH], cmd[MAX_PATH + 64];
    PROCESS_INFORMATION pi;
    STARTUPINFOA si = {.cb = sizeof(si)};
    DWORD result;
    SetProcessDPIAware();
    if (argc > 1) return render((HWND)(UINT_PTR)strtoul(argv[1], NULL, 16));
    if (!RegisterClassA(&wc)) return 5;
    window = CreateWindowA(wc.lpszClassName, "Foreign GL", WS_POPUP | WS_VISIBLE | WS_CLIPCHILDREN,
                           100, 100, 600, 440, NULL, NULL, NULL, NULL);
    child = CreateWindowA(wc.lpszClassName, "", WS_CHILD | WS_VISIBLE, 10, 10, 320, 220, window, NULL, NULL, NULL);
    if (!window || !child) return 6;
    GetModuleFileNameA(NULL, path, sizeof(path));
    snprintf(cmd, sizeof(cmd), "\"%s\" %lx", path, (unsigned long)(UINT_PTR)child);
    if (!CreateProcessA(path, cmd, NULL, NULL, TRUE, 0, NULL, NULL, &si, &pi)) return 7;
    CloseHandle(pi.hThread);
    while (MsgWaitForMultipleObjects(1, &pi.hProcess, FALSE, 15000, QS_ALLINPUT) == WAIT_OBJECT_0 + 1)
        while (PeekMessageA(&msg, NULL, 0, 0, PM_REMOVE)) DispatchMessageA(&msg);
    if (!GetExitCodeProcess(pi.hProcess, &result)) return 8;
    CloseHandle(pi.hProcess);
    DestroyWindow(window);
    return result;
}
