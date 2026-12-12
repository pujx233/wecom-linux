/* Cross-process STA release while the host destroys a foreign child window. */
#define COBJMACROS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <ole2.h>
#include <shlwapi.h>
#include <stdio.h>

#define CHECK(test)                                                                                            \
    do                                                                                                         \
    {                                                                                                          \
        if (!(test))                                                                                           \
        {                                                                                                      \
            fprintf(stderr, "failed line %d: %s (error %lu)\n", __LINE__, #test, GetLastError());              \
            ExitProcess(2);                                                                                    \
        }                                                                                                      \
    } while (0)
static LONG refs = 1;
static IUnknown *proxy;
static BOOL child_ready, nested, posted, shutdown_after_release;
static DWORD child_tid;

static ULONG WINAPI addref(IUnknown *iface)
{
    (void)iface;
    return InterlockedIncrement(&refs);
}

static ULONG WINAPI release(IUnknown *iface)
{
    (void)iface;
    ULONG count = InterlockedDecrement(&refs);
    if (count == 1 && child_tid && !shutdown_after_release) CHECK(PostThreadMessageW(child_tid, WM_QUIT, 0, 0));
    return count;
}

static HRESULT WINAPI query(IUnknown *iface, REFIID iid, void **out)
{
    *out = NULL;
    if (!IsEqualIID(iid, &IID_IUnknown)) return E_NOINTERFACE;
    *out = iface;
    addref(iface);
    return S_OK;
}

static IUnknownVtbl vtbl = {query, addref, release};
static IUnknown object = {&vtbl};

static LRESULT CALLBACK proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp)
{
    if (msg == WM_APP) child_ready = TRUE;
    if (proxy && msg == (posted ? WM_APP + 1 : WM_DESTROY))
    {
        DWORD sent = InSendMessageEx(NULL);
        printf("release flags=%lu\n", sent);
        CHECK(sent == (posted ? ISMEX_NOSEND : ISMEX_SEND));
        IUnknown_Release(proxy);
        proxy = NULL;
        puts("proxy released");
        if (nested)
        {
            MSG pending;
            while (PeekMessageW(&pending, NULL, 0, 0, PM_REMOVE))
                DispatchMessageW(&pending);
        }
        if (shutdown_after_release) PostQuitMessage(0);
    }
    return DefWindowProcW(hwnd, msg, wp, lp);
}

int wmain(int argc, WCHAR **argv)
{
    WNDCLASSW cls = {.lpfnWndProc = proc, .lpszClassName = L"MailCloseTest"};
    IStream *stream;
    HWND window;
    MSG msg;
    HRESULT hr;
    setbuf(stdout, NULL);
    CHECK(argc == 2 || argc == 4);
    nested = !wcscmp(argv[1], L"nested");
    posted = !wcscmp(argv[1], L"posted");
    shutdown_after_release = !wcscmp(argv[1], L"shutdown");
    CHECK(nested || posted || shutdown_after_release || !wcscmp(argv[1], L"sync"));
    CHECK(SUCCEEDED(CoInitializeEx(NULL, COINIT_APARTMENTTHREADED)));
    CHECK(RegisterClassW(&cls));
    if (argc == 4)
    {
        HWND parent = (HWND)(UINT_PTR)wcstoul(argv[2], NULL, 10);
        CHECK(SUCCEEDED(SHCreateStreamOnFileW(argv[3], STGM_READ, &stream)));
        hr = CoUnmarshalInterface(stream, &IID_IUnknown, (void **)&proxy);
        printf("unmarshal %08lx\n", hr);
        CHECK(SUCCEEDED(hr));
        IStream_Release(stream);
        window = CreateWindowW(cls.lpszClassName, NULL, WS_CHILD | WS_VISIBLE, 0, 0, 90, 50, parent, NULL, NULL,
                               NULL);
        CHECK(window);
        if (posted)
            CHECK(PostMessageW(window, WM_APP + 1, 0, 0));
        else
            CHECK(PostMessageW(parent, WM_APP, 0, 0));
        /* In the pumping modes the parent posts WM_QUIT only once the remote
         * references are gone. Apartment shutdown must not mask a missed release. */
        while (GetMessageW(&msg, NULL, 0, 0) > 0)
            DispatchMessageW(&msg);
        CHECK(!proxy);
        puts("child done");
    }
    else
    {
        WCHAR self[MAX_PATH], args[3 * MAX_PATH], dir[MAX_PATH], path[MAX_PATH];
        STARTUPINFOW si = {.cb = sizeof(si)};
        PROCESS_INFORMATION pi;
        DWORD result, exit_code;
        window = CreateWindowW(cls.lpszClassName, L"Host", WS_OVERLAPPEDWINDOW | WS_VISIBLE, 90, 90, 400, 220,
                               NULL, NULL, NULL, NULL);
        CHECK(window);
        CHECK(GetTempPathW(MAX_PATH, dir) && GetTempFileNameW(dir, L"STA", 0, path));
        CHECK(SUCCEEDED(SHCreateStreamOnFileW(path, STGM_CREATE | STGM_WRITE, &stream)));
        hr = CoMarshalInterface(stream, &IID_IUnknown, &object, MSHCTX_LOCAL, NULL, MSHLFLAGS_NORMAL);
        printf("marshal %08lx refs=%ld\n", hr, refs);
        CHECK(SUCCEEDED(hr) && refs > 1);
        IStream_Release(stream);
        CHECK(GetModuleFileNameW(NULL, self, MAX_PATH));
        swprintf(args, ARRAYSIZE(args), L"\"%ls\" %ls %lu \"%ls\"", self, argv[1], (DWORD)(UINT_PTR)window,
                 path);
        CHECK(CreateProcessW(NULL, args, NULL, NULL, FALSE, 0, NULL, NULL, &si, &pi));
        child_tid = pi.dwThreadId;
        for (;;)
        {
            while (PeekMessageW(&msg, NULL, 0, 0, PM_REMOVE))
                DispatchMessageW(&msg);
            if (child_ready)
            {
                child_ready = FALSE;
                puts("destroying parent");
                CHECK(DestroyWindow(window));
                printf("destroy returned refs=%ld\n", refs);
            }
            result = MsgWaitForMultipleObjects(1, &pi.hProcess, FALSE, 5000, QS_ALLINPUT);
            if (result == WAIT_OBJECT_0) break;
            CHECK(result == WAIT_OBJECT_0 + 1);
        }
        CHECK(GetExitCodeProcess(pi.hProcess, &exit_code) && !exit_code);
        printf("final refs=%ld\n", refs);
        CHECK(refs == 1);
        CloseHandle(pi.hThread);
        CloseHandle(pi.hProcess);
        CHECK(DeleteFileW(path));
    }
    CoUninitialize();
    return 0;
}
