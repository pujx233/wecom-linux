/* Render into another process's child across a resize or a change in frame ownership. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <GL/gl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static HWND caption, initial_paint;
enum { SAMPLE_RED, SAMPLE_GREEN, SAMPLE_BLUE, SAMPLE_YELLOW, SAMPLE_ATTACHED, SAMPLE_READY,
       SAMPLE_HIDDEN, SAMPLE_RESTORED, SAMPLE_EXPANDED, SAMPLE_READ, SAMPLE_BLACK,
       SAMPLE_PARTIAL, SAMPLE_MASKED, SAMPLE_INTERMEDIATE, SAMPLE_MARKED, SAMPLE_REVEALED };
static const char *const phases[] = {
    "red", "green", "blue", "yellow", "attached", "ready", "hidden", "restored", "expanded", "read", "black",
    "partial", "masked", "intermediate", "marked", "revealed"
};
static LRESULT CALLBACK proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp);

static BOOL round_body(HWND hwnd, int width, int height)
{
    HRGN mask = CreateRoundRectRgn(0, 0, width + 1, height + 1, 24, 24);
    if (!mask) return FALSE;
    if (SetWindowRgn(hwnd, mask, TRUE)) return TRUE;
    DeleteObject(mask);
    return FALSE;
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
        if (lp == SAMPLE_PARTIAL &&
            !SetWindowPos(hwnd, NULL, 0, 0, 400, 260, SWP_NOACTIVATE | SWP_NOMOVE | SWP_NOZORDER)) return FALSE;
        if ((lp == SAMPLE_EXPANDED || lp == SAMPLE_MASKED) &&
            !SetWindowPos(hwnd, NULL, 0, 0, 540, 400, SWP_NOACTIVATE | SWP_NOMOVE | SWP_NOZORDER)) return FALSE;
        if (lp == SAMPLE_INTERMEDIATE && !round_body(hwnd, 400, 260)) return FALSE;
        if (lp == SAMPLE_REVEALED && !round_body(hwnd, 540, 400)) return FALSE;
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

static BOOL paint_gdi(HWND child, const RECT *rect, COLORREF color, BOOL attach)
{
    HDC dc = GetDC(child);
    BOOL ready, painted;
    if (!dc) return FALSE;
    ready = !attach || sample(child, SAMPLE_ATTACHED);
    SetDCBrushColor(dc, color);
    painted = ready && FillRect(dc, rect, GetStockObject(DC_BRUSH));
    return ReleaseDC(child, dc) && painted;
}

/* The cross-process renderer waits at each stage, including after the owner expands.
 * The two stripes overlap in the corner. Whichever is painted last must win. */
static int render_stripes(HWND child, BOOL bottom_first, BOOL masked, BOOL stepped)
{
    const RECT old = {0, 0, 260, 180}, full = {0, 0, 540, 400};
    const RECT right = {260, 0, 540, 400}, bottom = {0, 180, 540, 400};
    const RECT marker = {96, 72, 144, 126}, new_marker = {315, 96, 325, 105};
    const RECT edge = {254, 86, 260, 95};
    BOOL dark_edge = !masked && !bottom_first;
    COLORREF background = dark_edge ? GetSysColor(COLOR_WINDOW) : RGB(255, 0, 0);

    if (dark_edge)
    {
        printf("background %u %u %u\n", GetRValue(background), GetGValue(background), GetBValue(background));
        fflush(stdout);
    }

    if (!sample(child, SAMPLE_READY)) return 14;
    if (!paint_gdi(child, &old, background, FALSE)) return 20;
    /* A dark detail on an otherwise light window must never fill the new area. */
    if (dark_edge && !paint_gdi(child, &edge, RGB(32, 32, 32), FALSE)) return 26;
    /* Changing the mask must not clear content inside the old shape. */
    if (masked && !paint_gdi(child, &marker, RGB(255, 255, 0), FALSE)) return 25;
    if (!sample(child, SAMPLE_RED)) return 20;
    /* The old rounded mask can survive two native resizes before the application replaces it. */
    if (masked)
    {
        if (!sample(child, SAMPLE_PARTIAL) || !sample(child, SAMPLE_MASKED)) return 21;
        if (stepped)
        {
            if (!sample(child, SAMPLE_INTERMEDIATE)) return 21;
            /* This write is inside the first reveal but outside the original shape. */
            if (!paint_gdi(child, &new_marker, RGB(0, 255, 255), FALSE)) return 27;
            if (!sample(child, SAMPLE_MARKED)) return 21;
        }
        if (!sample(child, SAMPLE_REVEALED)) return 21;
    }
    else if (!sample(child, SAMPLE_EXPANDED)) return 21;
    if (!paint_gdi(child, bottom_first ? &bottom : &right, RGB(0, 0, 0), FALSE) ||
        !sample(child, SAMPLE_BLACK)) return 22;
    if (!paint_gdi(child, bottom_first ? &right : &bottom, RGB(0, 255, 0), FALSE) ||
        !sample(child, SAMPLE_GREEN)) return 23;
    if (!paint_gdi(child, &full, RGB(0, 0, 255), FALSE) || !sample(child, SAMPLE_BLUE)) return 24;
    return 0;
}

/* The owner expands before the renderer paints. No swap or title upload follows the GDI write. */
static int render_gdi(HWND child, BOOL late)
{
    static const COLORREF colors[] = {RGB(255, 0, 0), RGB(0, 255, 0), RGB(0, 0, 255)};
    /* Narrower than the child's offset, so damage in child coordinates would miss the sample. */
    RECT rect = {298, 8, 304, 102};
    HDC dc;

    if (!sample(child, SAMPLE_READY) || !sample(child, SAMPLE_EXPANDED)) return 14;
    for (int i = SAMPLE_RED; i <= SAMPLE_BLUE; i++)
    {
        if (!paint_gdi(child, &rect, colors[i], late && i == SAMPLE_RED)) return 16;
        if (!sample(child, i)) return 17;
    }
    if (!(dc = GetDC(child)) || GetPixel(dc, 300, 100) != colors[SAMPLE_BLUE] || !ReleaseDC(child, dc)) return 18;
    if (!sample(child, SAMPLE_READ)) return 19;
    return 0;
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
    BOOL stepped = !strcmp(mode, "gdi-mask-steps");
    BOOL masked = stepped || !strcmp(mode, "gdi-mask");
    BOOL stripes = masked || !strcmp(mode, "gdi-right") || !strcmp(mode, "gdi-bottom");
    BOOL rgb = stripes || !strcmp(mode, "gdi") || !strcmp(mode, "rgb");
    BOOL gdi = stripes || !strcmp(mode, "gdi") || !strcmp(mode, "gdi-late");
    BOOL late = popup && !rgb && strcmp(mode, "active") != 0;
    SetProcessDPIAware();
    if (argc == 3)
    {
        child = (HWND)(UINT_PTR)strtoul(argv[2], NULL, 16);
        if (stripes) return render_stripes(child, !strcmp(mode, "gdi-bottom"), masked, stepped);
        return gdi ? render_gdi(child, late) : render(child, popup, late, !strcmp(mode, "move"));
    }
    /* The stripe fixtures draw their own contents. Only the red variants declare a class brush. */
    if (stripes && strcmp(mode, "gdi-right") && !(wc.hbrBackground = CreateSolidBrush(RGB(255, 0, 0)))) return 5;
    if (!RegisterClassA(&wc)) return 5;
    window = CreateWindowA(wc.lpszClassName, "Foreign GL", WS_POPUP | WS_VISIBLE | WS_CLIPCHILDREN,
                           100, 100, 600, 440, NULL, NULL, NULL, NULL);
    if (popup && window)
        window = CreateWindowA(wc.lpszClassName, "Fixed popup", WS_POPUP | WS_CLIPCHILDREN,
                               120, 120, gdi ? 260 : 540, stripes ? 180 : 400,
                               rgb ? NULL : window, NULL, NULL, NULL);
    /* A fixed ARGB popup is not mapped until its first real paint. */
    if (popup && window)
    {
        if (masked && !round_body(window, 260, 180)) return 6;
        initial_paint = window;
        ShowWindow(window, late ? SW_SHOWNOACTIVATE : SW_SHOW);
        if (!RedrawWindow(window, NULL, NULL, RDW_INVALIDATE | RDW_UPDATENOW)) return 6;
        initial_paint = NULL;
    }
    child = CreateWindowA(wc.lpszClassName, "", WS_CHILD | WS_VISIBLE, stripes ? 0 : 10, stripes ? 0 : 10,
                          stripes ? 540 : 320, stripes ? 400 : 220, window, NULL, NULL, NULL);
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
