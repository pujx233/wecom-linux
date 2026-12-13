/* The embedded chat and search editors can share a window and an input context. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <imm.h>
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "ime-update.h"

static int ends, committed;

static LRESULT CALLBACK procedure(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp)
{
    if (msg == WM_IME_ENDCOMPOSITION) ends++;
    if (msg == WM_IME_COMPOSITION && (lp & GCS_RESULTSTR)) {
        WCHAR text[16];
        HIMC context = ImmGetContext(hwnd);
        LONG len = ImmGetCompositionStringW(context, GCS_RESULTSTR, text, sizeof(text));
        ImmReleaseContext(hwnd, context);
        for (int i = 0; i < len / 2; i++) printf("char %x\n", text[i]);
        committed += len / 2;
    }
    if (msg == WM_NCCALCSIZE) return 0;
    return DefWindowProcW(hwnd, msg, wp, lp);
}

static void pump(DWORD ms)
{
    DWORD start = GetTickCount();
    MSG msg;
    do {
        while (PeekMessageW(&msg, NULL, 0, 0, PM_REMOVE)) {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        Sleep(5);
    } while (GetTickCount() - start < ms);
}

static void check(HWND win, HIMC context, BOOL cancelled)
{
    WCHAR text[8] = {0};
    HIMC current = ImmGetContext(win);
    LONG len = ImmGetCompositionStringW(context, GCS_COMPSTR, text, sizeof(text));
    printf("focus=%d same_context=%d bytes=%ld ends=%d\n", GetFocus() == win, current == context, len, ends);
    assert(current == context && GetFocus() == win && !committed);
    assert(cancelled ? !len && ends == 1 : len == 6 && !wcscmp(text, L"pin") && !ends);
    ImmReleaseContext(win, current);
}

static void set_point(HWND win, HIMC context, int x, int y)
{
    COMPOSITIONFORM form = {CFS_POINT, {x, y}, {0}};
    assert(CreateCaret(win, NULL, 1, 35) && SetCaretPos(x, y) && ShowCaret(win));
    assert(ImmSetCompositionWindow(context, &form));
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    BOOL edit = !strcmp(argv[1], "edit"), live = !strcmp(argv[1], "rime");
    WNDCLASSW wc = {.lpfnWndProc = procedure, .lpszClassName = L"WeWorkWindow",
                    .hbrBackground = (HBRUSH)(COLOR_WINDOW + 1)};
    setvbuf(stdout, NULL, _IONBF, 0);
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    assert(RegisterClassW(&wc));
    HWND root = CreateWindowW(wc.lpszClassName, L"Caret", WS_VISIBLE | WS_POPUP | WS_THICKFRAME | WS_SYSMENU |
                              WS_MAXIMIZEBOX | WS_MINIMIZEBOX, 596, 280, 1200, 900, 0, 0, 0, 0);
    HWND win = edit ? CreateWindowW(L"EDIT", L"", WS_CHILD | WS_VISIBLE | WS_TABSTOP | WS_BORDER,
                                   20, 20, 250, 80, root, 0, 0, 0) : root;
    pump(400);
    assert(win && SetForegroundWindow(root));
    SetFocus(win);
    if (!live) ActivateKeyboardLayout((HKL)(UINT_PTR)0xe0010409, 0);
    ImmAssociateContextEx(win, 0, IACE_DEFAULT);
    pump(150);
    HIMC context = ImmGetContext(win);
    ImmSetOpenStatus(context, TRUE);
    if (!edit) set_point(win, context, 224, 56);
    if (live) {
        printf("ready %p\n", GetPropA(root, "__wine_x11_wm_window"));
        DWORD start = GetTickCount();
        while (committed < 2 && GetTickCount() - start < 30000) pump(20);
        assert(committed == 2);
    } else {
        struct {
            UINT cursor_pos, hkl, comp_len, result_len;
            WCHAR buffer[4];
        } update = {3, 0xe0010409, 4, 0, L"pin"};
        SendNotifyMessageW(win, WM_IME_UPDATE_TEST, (WPARAM)root, (LPARAM)&update);
        pump(200);
        check(win, context, FALSE);
        BYTE keys[256];
        assert(GetKeyboardState(keys));
        keys[VK_LBUTTON] = 0x80;
        assert(SetKeyboardState(keys));
        if (edit) {
            SendMessageW(win, WM_SETFONT, (WPARAM)GetStockObject(DEFAULT_GUI_FONT), TRUE);
            check(win, context, FALSE);
        } else {
            for (int i = 0; i < 2; i++) {
                assert(DestroyCaret());
                check(win, context, FALSE);
                set_point(win, context, i ? 485 : 224, i ? 320 : 56);
                check(win, context, i && !strcmp(argv[1], "transfer"));
            }
        }
        keys[VK_LBUTTON] = 0;
        SetKeyboardState(keys);
    }
    ImmReleaseContext(win, context);
    DestroyWindow(root);
    return 0;
}
