#define WIN32_LEAN_AND_MEAN
#define COBJMACROS
#include <windows.h>
#include <ole2.h>
#include <shellapi.h>
#include <shlobj.h>
#include <stdio.h>
#include <wchar.h>

static const WCHAR *expected_file, *expected_text;

static HRESULT WINAPI query(IDropTarget *target, REFIID iid, void **out)
{
    *out = NULL;
    if (!IsEqualIID(iid, &IID_IUnknown) && !IsEqualIID(iid, &IID_IDropTarget)) return E_NOINTERFACE;
    *out = target;
    IDropTarget_AddRef(target);
    return S_OK;
}

static ULONG WINAPI retain(IDropTarget *target) { (void)target; return 2; }
static ULONG WINAPI release(IDropTarget *target) { (void)target; return 1; }

/* Wine has already imported the X selection when it calls DragEnter. Read both formats to catch duplicates. */
static HRESULT WINAPI enter(IDropTarget *target, IDataObject *object, DWORD keys, POINTL pos, DWORD *effect)
{
    FORMATETC text = {CF_UNICODETEXT, NULL, DVASPECT_CONTENT, -1, TYMED_HGLOBAL};
    FORMATETC files = {CF_HDROP, NULL, DVASPECT_CONTENT, -1, TYMED_HGLOBAL};
    STGMEDIUM medium;
    WCHAR path[MAX_PATH];
    const WCHAR *str;

    (void)target; (void)keys; (void)pos;
    *effect = DROPEFFECT_COPY;
    if (SUCCEEDED(IDataObject_GetData(object, &text, &medium)))
    {
        str = GlobalLock(medium.hGlobal);
        puts(str && !wcscmp(str, expected_text) ? "text" : "bad text");
        if (str) GlobalUnlock(medium.hGlobal);
        ReleaseStgMedium(&medium);
    }
    if (SUCCEEDED(IDataObject_GetData(object, &files, &medium)))
    {
        puts(DragQueryFileW(medium.hGlobal, 0, path, MAX_PATH) && !wcscmp(path, expected_file)
             ? "file" : "bad file");
        ReleaseStgMedium(&medium);
    }
    PostQuitMessage(0);
    return S_OK;
}

static HRESULT WINAPI over(IDropTarget *target, DWORD keys, POINTL pos, DWORD *effect)
{
    (void)target; (void)keys; (void)pos; (void)effect;
    return S_OK;
}

static HRESULT WINAPI leave(IDropTarget *target) { (void)target; return S_OK; }

static int drag_target(void)
{
    static IDropTargetVtbl vtable = {query, retain, release, enter, over, leave, enter};
    static IDropTarget target = {&vtable};
    HWND window;
    MSG msg;

    if (FAILED(OleInitialize(NULL))) return 2;
    window = CreateWindowW(L"STATIC", L"Drop target", WS_POPUP | WS_VISIBLE,
                           100, 100, 240, 160, NULL, NULL, NULL, NULL);
    if (!window || FAILED(RegisterDragDrop(window, &target))) return 3;
    printf("%lu\n", (unsigned long)(ULONG_PTR)GetPropW(window, L"__wine_x11_whole_window"));
    fflush(stdout);
    SetTimer(window, 1, 3000, NULL);
    while (GetMessageW(&msg, NULL, 0, 0) > 0)
    {
        if (msg.message == WM_TIMER && msg.hwnd == window && msg.wParam == 1)
        {
            puts("no DragEnter");
            break;
        }
        DispatchMessageW(&msg);
    }
    RevokeDragDrop(window);
    DestroyWindow(window);
    OleUninitialize();
    return 0;
}

int wmain(int argc, WCHAR **argv)
{
    BOOL text, ansi;
    SIZE_T size;
    HGLOBAL memory;
    void *data;
    HWND window;
    HANDLE ready;
    DWORD started;
    MSG message;
    int i;

    if (argc == 4 && !wcscmp(argv[1], L"xdnd"))
    {
        expected_file = argv[2];
        expected_text = argv[3];
        return drag_target();
    }
    if (argc < 5) return 2;
    text = !wcscmp(argv[1], L"text");
    ansi = !wcscmp(argv[1], L"ansi");
    if (!text && !ansi && wcscmp(argv[1], L"unicode")) return 2;
    size = text ? (wcslen(argv[4]) + 1) * sizeof(WCHAR) : sizeof(DROPFILES);
    if (!text)
    {
        size += ansi ? 1 : sizeof(WCHAR);
        for (i = 4; i < argc; i++)
            size += ansi ? (SIZE_T)WideCharToMultiByte(CP_ACP, 0, argv[i], -1, NULL, 0, NULL, NULL)
                         : (wcslen(argv[i]) + 1) * sizeof(WCHAR);
    }
    memory = GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT, size);
    if (!memory || !(data = GlobalLock(memory))) return 3;
    if (text) memcpy(data, argv[4], size);
    else
    {
        DROPFILES *drop = data;
        char *ptr = (char *)(drop + 1);
        drop->pFiles = sizeof(*drop);
        drop->fWide = !ansi;
        for (i = 4; i < argc; i++)
        {
            if (ansi)
                ptr += WideCharToMultiByte(CP_ACP, 0, argv[i], -1, ptr, size - (ptr - (char *)data), NULL, NULL);
            else
            {
                SIZE_T length = (wcslen(argv[i]) + 1) * sizeof(WCHAR);
                memcpy(ptr, argv[i], length);
                ptr += length;
            }
        }
    }
    GlobalUnlock(memory);
    window = CreateWindowExW(0, L"STATIC", L"Clipboard regression", 0, 0, 0, 0, 0, HWND_MESSAGE, NULL, NULL, NULL);
    if (!window || !OpenClipboard(window)) return 4;
    if (!EmptyClipboard() || !SetClipboardData(text ? CF_UNICODETEXT : CF_HDROP, memory)) return 5;
    CloseClipboard();
    ready = CreateFileW(argv[2], GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (ready == INVALID_HANDLE_VALUE) return 6;
    CloseHandle(ready);
    started = GetTickCount();
    while (GetFileAttributesW(argv[3]) == INVALID_FILE_ATTRIBUTES)
    {
        if (GetTickCount() - started > 30000) return 7;
        while (PeekMessageW(&message, NULL, 0, 0, PM_REMOVE))
        {
            TranslateMessage(&message);
            DispatchMessageW(&message);
        }
        Sleep(10);
    }
    DestroyWindow(window);
    return 0;
}
