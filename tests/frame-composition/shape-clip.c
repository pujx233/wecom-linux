#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <string.h>

static HWND body, overlay, shadow, clicked;
static POINT click;
static BOOL move_in_callback;
static COLORREF color = RGB(0, 255, 0);

static LRESULT CALLBACK procedure(HWND hwnd, UINT message, WPARAM wp, LPARAM lp)
{
    if (message == WM_NCCALCSIZE || message == WM_ERASEBKGND) return 0;
    if (message == WM_WINDOWPOSCHANGED && hwnd == body && move_in_callback)
    {
        RECT r;
        move_in_callback = FALSE;
        GetWindowRect(body, &r);
        if (!SetWindowPos(overlay, NULL, r.left + 1, r.top + 1, 0, 0,
                          SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)) ExitProcess(23);
    }
    if (message == WM_LBUTTONDOWN)
    {
        clicked = hwnd;
        click = (POINT){(short)LOWORD(lp), (short)HIWORD(lp)};
    }
    if (message == WM_PAINT)
    {
        PAINTSTRUCT ps;
        HDC dc = BeginPaint(hwnd, &ps);
        SetDCBrushColor(dc, hwnd == body ? color : RGB(255, 0, 0));
        FillRect(dc, &ps.rcPaint, GetStockObject(DC_BRUSH));
        EndPaint(hwnd, &ps);
        return 0;
    }
    return DefWindowProcW(hwnd, message, wp, lp);
}

static DWORD WINAPI flush_worker(void *arg)
{
    MSG message;

    /* A thread without windows can flush another thread's dirty surface. */
    (void)arg;
    return PeekMessageW(&message, NULL, WM_APP, WM_APP, PM_NOREMOVE);
}

static void pump(void)
{
    DWORD start = GetTickCount();
    MSG message;
    do
    {
        while (PeekMessageW(&message, NULL, 0, 0, PM_REMOVE)) DispatchMessageW(&message);
        Sleep(1);
    } while (GetTickCount() - start < 200);
}

/* Only the three buttons follow the uploaded width. The left edge stays at x=0. */
static void draw_buttons(DWORD *pixels, int width)
{
    int x, y;
    for (y = 8; y < 16; y++)
    {
        DWORD *row = pixels + y * 322;
        memset(row + 292, 0, 30 * sizeof(*row));
        for (x = width - 28; x < width; x += 10)
            row[x] = row[x + 1] = row[x + 2] = row[x + 3] = 0xffff0000;
    }
}

static void state(const char *phase, DWORD error)
{
    RECT rect, title;
    POINT button;
    GetWindowRect(body, &rect);
    GetWindowRect(overlay, &title);
    button = (POINT){rect.left + 10, rect.top + 12};
    printf("{\"phase\":\"%s\",\"body\":%llu,\"frame\":%llu,\"overlay\":%llu,\"shadow\":%llu,"
           "\"dpi\":%u,\"hit\":%d,\"clicked\":%d,\"click\":[%ld,%ld],"
           "\"owner_frame\":%llu,\"offset\":[%ld,%ld],\"size\":[%ld,%ld],\"error\":%lu}\n", phase,
           (unsigned long long)(UINT_PTR)GetPropW(body, L"__wine_x11_whole_window"),
           (unsigned long long)(UINT_PTR)GetPropW(body, L"__wine_x11_wm_window"),
           (unsigned long long)(UINT_PTR)GetPropW(overlay, L"__wine_x11_whole_window"),
           shadow ? (unsigned long long)(UINT_PTR)GetPropW(shadow, L"__wine_x11_whole_window") : 0,
           GetDpiForWindow(overlay), WindowFromPoint(button) == overlay, clicked == overlay, click.x, click.y,
           (unsigned long long)(UINT_PTR)GetPropW(overlay, L"__wine_x11_wm_window"),
           title.left - rect.left, title.top - rect.top, title.right - title.left, title.bottom - title.top, error);
    fflush(stdout);
    clicked = NULL;
}

static BOOL body_step(const char *phase, const RECT *initial)
{
    RECT current;
    char command[16];

    pump();
    GetWindowRect(body, &current);
    printf("{\"phase\":\"%s\",\"body\":%llu,\"frame\":%llu,\"unchanged\":%d}\n", phase,
           (unsigned long long)(UINT_PTR)GetPropW(body, L"__wine_x11_whole_window"),
           (unsigned long long)(UINT_PTR)GetPropW(body, L"__wine_x11_wm_window"), EqualRect(initial, &current));
    fflush(stdout);
    return fgets(command, sizeof(command), stdin) && !strncmp(command, "next", 4);
}

static BOOL set_region(HWND window, HRGN region)
{
    if (!SetWindowRgn(window, region, TRUE))
    {
        if (region) DeleteObject(region);
        return FALSE;
    }
    return TRUE;
}

static BOOL shrink_body_region(void)
{
    HRGN region = CreateRectRgn(0, 0, 160, 240);
    return region && set_region(body, region);
}

/* An independent popup has no frame or caption to restore its bounding mask. */
static BOOL check_popup(void)
{
    const UINT flags = SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE;
    RECT initial, empty;
    HRGN region;

    body = CreateWindowExW(WS_EX_NOACTIVATE, L"ShapeClipBody", L"Clipped popup", WS_POPUP,
                           80, 80, 96, 64, NULL, NULL, NULL, NULL);
    if (!body) return FALSE;
    ShowWindow(body, SW_SHOWNOACTIVATE);
    GetWindowRect(body, &initial);
    empty = (RECT){initial.left, initial.top, initial.left, initial.top};
    if (!(region = CreateRectRgn(0, 0, 48, 64)) || !set_region(body, region) ||
        !body_step("popup-clipped", &initial)) return FALSE;
    if (!SetWindowPos(body, NULL, 0, 0, 0, 0, flags) || !body_step("popup-empty", &empty)) return FALSE;
    if (!SetWindowPos(body, NULL, 0, 0, 96, 64, flags) || !body_step("popup-restored", &initial)) return FALSE;
    return DestroyWindow(body);
}

static BOOL set_title_owner(HWND previous, HWND owner)
{
    return (HWND)SetWindowLongPtrW(overlay, GWLP_HWNDPARENT, (LONG_PTR)owner) == previous &&
           GetWindow(overlay, GW_OWNER) == owner &&
           SetWindowPos(overlay, HWND_TOP, 0, 0, 0, 0, SWP_NOACTIVATE | SWP_NOMOVE | SWP_NOSIZE);
}

/* Run before creating any owned HWND. All changes preserve the Win32 body rectangle. */
static BOOL check_body_border(void)
{
    const UINT flags = SWP_FRAMECHANGED | SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE;
    DWORD style = GetWindowLongW(body, GWL_STYLE);
    RECT initial;

    GetWindowRect(body, &initial);
    if (!body_step("body-initial", &initial)) return FALSE;
    SetWindowLongW(body, GWL_STYLE, style & ~WS_THICKFRAME);
    if (!SetWindowPos(body, NULL, 0, 0, 0, 0, flags) || !body_step("body-remove", &initial)) return FALSE;

    /* With no resize strip, the frame must follow changes to the body's bounding shape alone. */
    if (!shrink_body_region() || !body_step("body-shrink", &initial) || !set_region(body, NULL) ||
        !body_step("body-expand", &initial)) return FALSE;

    /* Drop the GDI surface, but keep the native window. No new mask is uploaded on show. */
    if (!shrink_body_region() || !body_step("before-hide", &initial)) return FALSE;
    ShowWindow(body, SW_HIDE);
    if (!set_region(body, NULL)) return FALSE;
    ShowWindow(body, SW_SHOW);
    UpdateWindow(body);
    if (!body_step("after-show", &initial)) return FALSE;

    SetWindowLongW(body, GWL_STYLE, style);
    if (!SetWindowPos(body, NULL, 0, 0, 0, 0, flags) || !body_step("body-restore", &initial)) return FALSE;
    if (!SetWindowPos(body, NULL, 0, 0, 0, 0, flags) || !body_step("body-unchanged", &initial)) return FALSE;
    if (!shrink_body_region() || !body_step("resize-strip", &initial) ||
        !set_region(body, NULL) || !body_step("resize-restore", &initial)) return FALSE;

    /* SetWindowRgn rebuilds the input while disabled. Enabling alone must restore the resize band. */
    EnableWindow(body, FALSE);
    if (IsWindowEnabled(body) || !shrink_body_region() || !body_step("disabled-clip", &initial)) return FALSE;
    EnableWindow(body, TRUE);
    return IsWindowEnabled(body) && body_step("reenabled-clip", &initial) && set_region(body, NULL);
}

int main(int argc, char **argv)
{
    BOOL caption = argc == 2 && !strcmp(argv[1], "caption");
    WNDCLASSW cls = {.lpfnWndProc = procedure, .lpszClassName = L"ShapeClipBody"};
    BITMAPINFO info = {.bmiHeader = {.biSize = sizeof(BITMAPINFOHEADER), .biWidth = 322, .biHeight = -34,
                                   .biPlanes = 1, .biBitCount = 32, .biCompression = BI_RGB}};
    BLENDFUNCTION blend = {AC_SRC_OVER, 0, 255, AC_SRC_ALPHA};
    DWORD ex = WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE;
    SIZE size = {320, 32};
    POINT position, origin = {0};
    HDC dc, worker_dc = NULL;
    HWND original, hidden = NULL;
    HBITMAP bitmap, previous;
    DWORD *pixels;
    int x, y;
    RECT rect;
    char command[32];

    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    if (!RegisterClassW(&cls)) return 2;
    cls.lpszClassName = L"TitleBarWindow";
    if (!RegisterClassW(&cls)) return 2;
    cls.lpszClassName = L"PerryShadowWnd";
    if (!RegisterClassW(&cls)) return 2;
    if (!caption && !check_popup()) return 36;
    body = CreateWindowExW(0, L"ShapeClipBody", L"Window shape composition", WS_POPUP | WS_THICKFRAME,
                           400, 300, 320, 240, NULL, NULL, NULL, NULL);
    if (!body) return 3;
    original = body;
    ShowWindow(body, SW_SHOW);
    UpdateWindow(body);
    pump();
    if (!caption && !check_body_border()) return 26;
    GetWindowRect(body, &rect);
    position = (POINT){rect.left, rect.top};
    if (caption)
    {
        shadow = CreateWindowExW(ex, L"PerryShadowWnd", L"", WS_POPUP, rect.left - 23, rect.top - 23,
                                 366, 286, body, NULL, NULL, NULL);
        if (!shadow || !SetLayeredWindowAttributes(shadow, 0, 255, LWA_ALPHA)) return 3;
        ShowWindow(shadow, SW_SHOWNOACTIVATE);
    }
    overlay = CreateWindowExW(ex, L"TitleBarWindow", L"", WS_POPUP, position.x, position.y,
                              size.cx, size.cy, body, NULL, NULL, NULL);
    if (!overlay) return 3;
    dc = CreateCompatibleDC(NULL);
    bitmap = CreateDIBSection(dc, &info, DIB_RGB_COLORS, (void **)&pixels, NULL, 0);
    if (!dc || !bitmap) return 4;
    for (y = 0; y < 34; y++)
        for (x = 0; x < 322; x++)
            pixels[y * 322 + x] = x < 16 ? 0xffff0000 : !caption || x >= 80 ? 0 :
                                  x < 64 ? 0x01010101 : 0x80800000;
    previous = SelectObject(dc, bitmap);
    if (caption)
    {
        /* The title can extend into both holes of the body's rounded region. */
        pixels[319] = pixels[320] = pixels[321] = 0x01010101;
        draw_buttons(pixels, size.cx);
        blend.SourceConstantAlpha = 128;
    }
    if (!UpdateLayeredWindow(overlay, NULL, &position, &size, dc, &origin, 0, &blend, ULW_ALPHA)) return 5;
    ShowWindow(overlay, SW_SHOWNOACTIVATE);
    pump();
    state("ready", 0);
    while (fgets(command, sizeof(command), stdin))
    {
        DWORD error = 0;
        UPDATELAYEREDWINDOWINFO update = {.cbSize = sizeof(update), .psize = &size, .hdcSrc = dc,
                                          .pptSrc = &origin, .pblend = &blend, .dwFlags = ULW_ALPHA};
        command[strcspn(command, "\r\n")] = 0;
        if (!strcmp(command, "quit")) break;
        if (!strcmp(command, "worker-flush"))
        {
            HANDLE worker;
            DWORD result;

            SetWindowLongW(body, GWL_EXSTYLE, GetWindowLongW(body, GWL_EXSTYLE) | WS_EX_LAYERED);
            if (!SetLayeredWindowAttributes(body, RGB(0, 0, 0), 255, LWA_COLORKEY)) return 39;
            pump();
            worker_dc = GetDC(body);
            if (!worker_dc || !PatBlt(worker_dc, 80, 80, 8, 32, BLACKNESS)) return 39;
            worker = CreateThread(NULL, 0, flush_worker, NULL, 0, NULL);
            if (!worker || WaitForSingleObject(worker, 2000) != WAIT_OBJECT_0 ||
                !GetExitCodeThread(worker, &result) || result) return 40;
            CloseHandle(worker);
            /* Check the new mask before ReleaseDC or the main message loop can flush it. */
            state(command, 0);
            continue;
        }
        if (!strcmp(command, "move"))
        {
            POINT dest = {position.x + 1, position.y + 1};
            if (!UpdateLayeredWindow(overlay, NULL, &dest, NULL, NULL, NULL, 0, NULL, 0)) return 18;
        }
        else if (!strcmp(command, "clear-alpha") || !strcmp(command, "restore-alpha"))
        {
            HDC window_dc = GetDC(overlay);
            blend.SourceConstantAlpha = !strcmp(command, "clear-alpha") ? 0 : 128;
            if (!window_dc || !UpdateLayeredWindow(overlay, NULL, NULL, &size, window_dc, &origin, 0,
                                                    &blend, ULW_ALPHA)) return 24;
            ReleaseDC(overlay, window_dc);
        }
        else if (!strcmp(command, "tint") || !strcmp(command, "opaque"))
        {
            BOOL opaque = !strcmp(command, "opaque");
            pixels[8 * 322 + 10] = opaque ? 0xffff0000 : 0xff0000ff;
            blend.SourceConstantAlpha = opaque ? 255 : 128;
            if (!UpdateLayeredWindowIndirect(overlay, &update)) return 19;
        }
        else if (!strcmp(command, "failed"))
        {
            POINT past_edge = {3, 0};
            BLENDFUNCTION faint = {AC_SRC_OVER, 0, 64, AC_SRC_ALPHA};
            if (UpdateLayeredWindow(overlay, NULL, NULL, &size, dc, &past_edge, 0, &faint, ULW_ALPHA)) return 20;
        }
        else if (!strcmp(command, "hidden-title"))
        {
            RECT title;
            if (!GetWindowRect(overlay, &title)) return 37;
            hidden = CreateWindowExW(ex, L"TitleBarWindow", L"", WS_POPUP, title.left, title.top,
                                     size.cx, size.cy, body, NULL, NULL, NULL);
            if (!hidden || IsWindowVisible(hidden) ||
                GetPropW(hidden, L"__wine_x11_wm_window") != GetPropW(body, L"__wine_x11_wm_window")) return 37;
        }
        else if (!strcmp(command, "destroy-hidden"))
        {
            if (!DestroyWindow(hidden)) return 38;
        }
        else if (!strcmp(command, "shrink"))
        {
            if (!shrink_body_region()) return 29;
        }
        else if (!strcmp(command, "rounded") || !strcmp(command, "rectangular") || !strcmp(command, "repaint"))
        {
            if (strcmp(command, "repaint"))
            {
                HRGN region = NULL;
                if (!strcmp(command, "rounded") && !(region = CreateRoundRectRgn(0, 0, 321, 241, 32, 32))) return 28;
                if (!set_region(body, region)) return 29;
            }
            InvalidateRect(body, NULL, FALSE);
            UpdateWindow(body);
        }
        else if (!strcmp(command, "narrow-body") || !strcmp(command, "wide-body"))
        {
            int width = !strcmp(command, "narrow-body") ? 300 : 320;
            if (!SetWindowPos(body, NULL, 0, 0, width, 240,
                              SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE)) return 35;
        }
        else if (!strcmp(command, "empty-title") || !strcmp(command, "flat-title") ||
                 !strcmp(command, "restore-title"))
        {
            int width = !strcmp(command, "empty-title") ? 0 : size.cx;
            int height = !strcmp(command, "restore-title") ? size.cy : 0;
            if (!SetWindowPos(overlay, NULL, 0, 0, width, height,
                              SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE)) return 32;
        }
        else if (!strcmp(command, "clip-title") || !strcmp(command, "unclip-title"))
        {
            HRGN region = NULL;
            if (!strcmp(command, "clip-title") && !(region = CreateRectRgn(8, 0, size.cx, size.cy))) return 33;
            if (!set_region(overlay, region)) return 34;
        }
        else if (!strcmp(command, "dirty-edge"))
        {
            SIZE wide = {322, 32};
            RECT dirty = {321, 8, 322, 9};
            DWORD *row = pixels + 8 * 322;
            update.psize = &wide;
            update.prcDirty = &dirty;
            /* Only the last pixel is dirty. Poison its neighbours and a distant left pixel. */
            row[4] = row[320] = row[321] = row[322 + 321] = 0xff0000ff;
            if (!UpdateLayeredWindowIndirect(overlay, &update)) return 26;
            row[4] = 0xffff0000;
            row[320] = row[321] = row[322 + 321] = 0;
        }
        else if (!strcmp(command, "fade"))
        {
            RECT dirty = {0, 0, 1, 1};
            update.prcDirty = &dirty;
            blend.SourceConstantAlpha = 128;
            /* A global alpha change must reuse the old source outside the dirty rectangle. */
            pixels[8 * 322 + 4] = 0xff0000ff;
            if (!UpdateLayeredWindowIndirect(overlay, &update)) return 9;
            pixels[8 * 322 + 4] = 0xffff0000;
        }
        else if (!strcmp(command, "small") || !strcmp(command, "mixed-dpi"))
        {
            DPI_AWARENESS_CONTEXT context = NULL;
            SIZE small = {319, 31};
            HBITMAP dib;
            DWORD *small_pixels;
            update.psize = &small;
            update.dwFlags |= ULW_EX_NORESIZE;
            if (UpdateLayeredWindowIndirect(overlay, &update) || GetLastError() != ERROR_INCORRECT_SIZE) return 15;
            info.bmiHeader.biWidth = small.cx;
            info.bmiHeader.biHeight = -small.cy;
            dib = CreateDIBSection(dc, &info, DIB_RGB_COLORS, (void **)&small_pixels, NULL, 0);
            if (!dib || !SelectObject(dc, dib)) return 10;
            for (x = 0; x < small.cx * small.cy; x++) small_pixels[x] = 0xffff0000;
            if (!strcmp(command, "mixed-dpi"))
            {
                context = SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_UNAWARE);
                if (!context || GetDpiForSystem() != 96) return 21;
            }
            blend.SourceConstantAlpha = 255;
            if (!UpdateLayeredWindow(overlay, NULL, &position, &small, dc, &origin, 0, &blend, ULW_ALPHA))
            {
                error = GetLastError();
                if (!error) error = ERROR_GEN_FAILURE;
            }
            if (context && !SetThreadDpiAwarenessContext(context)) return 22;
            SelectObject(dc, bitmap);
            DeleteObject(dib);
        }
        else if (!strcmp(command, "remove-border"))
        {
            SetWindowLongW(body, GWL_STYLE, GetWindowLongW(body, GWL_STYLE) & ~WS_THICKFRAME);
            if (!SetWindowPos(body, NULL, 0, 0, 321, 240, SWP_FRAMECHANGED | SWP_NOMOVE | SWP_NOZORDER)) return 11;
        }
        else if (!strcmp(command, "restore-border") || !strcmp(command, "borderless"))
        {
            DWORD style = GetWindowLongW(body, GWL_STYLE);
            SetWindowLongW(body, GWL_STYLE, !strcmp(command, "borderless") ?
                           style & ~WS_THICKFRAME : style | WS_THICKFRAME);
            if (!SetWindowPos(body, NULL, 0, 0, 0, 0,
                              SWP_FRAMECHANGED | SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER)) return 14;
        }
        else if (!strcmp(command, "resize-callback"))
        {
            move_in_callback = TRUE;
            if (!SetWindowPos(body, NULL, 0, 0, 321, 240, SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE) ||
                move_in_callback) return 25;
        }
        else if (!strcmp(command, "new-owner"))
        {
            HWND other = CreateWindowExW(0, L"ShapeClipBody", L"Second body", WS_POPUP | WS_THICKFRAME,
                                         840, 300, 320, 240, NULL, NULL, NULL, NULL);
            if (!other) return 12;
            ShowWindow(other, SW_SHOW);
            pump();
            if (!set_title_owner(body, other)) return 13;
            body = other;
        }
        else if (!strcmp(command, "detach"))
        {
            if (!set_title_owner(body, NULL)) return 30;
        }
        else if (!strcmp(command, "reattach"))
        {
            if (!set_title_owner(NULL, body)) return 31;
        }
        else if (!strcmp(command, "fullscreen"))
        {
            if (!SetWindowPos(body, NULL, 0, 0, GetSystemMetrics(SM_CXSCREEN), GetSystemMetrics(SM_CYSCREEN),
                              SWP_NOZORDER | SWP_NOACTIVATE)) return 16;
        }
        else if (!strcmp(command, "restore"))
        {
            if (!SetWindowPos(body, NULL, rect.left, rect.top, 320, 240, SWP_NOZORDER | SWP_NOACTIVATE)) return 17;
        }
        else if (strcmp(command, "click"))
        {
            color = color == RGB(0, 255, 0) ? RGB(0, 0, 255) : RGB(0, 255, 0);
            InvalidateRect(body, NULL, FALSE);
            UpdateWindow(body);
            if (caption && strcmp(command, "body-only"))
            {
                /* WeCom lays out its title once, then uploads a separately rounded bitmap.
                 * Neither a repeated upload nor a reappearing shadow may move the frame. */
                int offset = color == RGB(0, 255, 0) ? 1 : 2;
                POINT dest = {rect.left - offset, rect.top - offset};
                SIZE rounded = {size.cx + offset, size.cy + offset};
                pump();
                ShowWindow(shadow, SW_HIDE);
                if (!SetWindowPos(shadow, NULL, rect.left - 22 - offset, rect.top - 22 - offset,
                                  365 + offset, 285 + offset, SWP_NOZORDER | SWP_NOACTIVATE | SWP_SHOWWINDOW)) return 6;
                if (!IsWindowVisible(shadow)) return 7;
                blend.SourceConstantAlpha = 255;
                draw_buttons(pixels, rounded.cx);
                if (!UpdateLayeredWindow(overlay, NULL, &dest, &rounded, dc, &origin, 0, &blend, ULW_ALPHA)) return 8;
                draw_buttons(pixels, size.cx);
            }
        }
        pump();
        state(command, error);
    }
    if (worker_dc) ReleaseDC(body, worker_dc);
    SelectObject(dc, previous);
    DeleteObject(bitmap);
    DeleteDC(dc);
    DestroyWindow(body);
    if (original != body) DestroyWindow(original);
    return 0;
}
