/* Exercise STA proxy lifetime and dispatch across window teardown. */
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
#define WM_DROP_DISPATCH_WINDOW (WM_APP + 2)

static LONG refs = 1;
static IUnknown *proxy;
static const WCHAR class_name[] = L"MailCloseTest";
static HANDLE thread_ready;
static HWND thread_window;
static BOOL child_ready, nested, posted, shutdown_after_release, inline_shutdown, same_process;
static DWORD child_tid, owner_tid;

static ULONG WINAPI addref(IUnknown *iface)
{
    (void)iface;
    return InterlockedIncrement(&refs);
}

static ULONG WINAPI release(IUnknown *iface)
{
    (void)iface;
    ULONG count = InterlockedDecrement(&refs);
    CHECK(GetCurrentThreadId() == owner_tid);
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
    if (msg == WM_DROP_DISPATCH_WINDOW)
    {
        HWND target = NULL;

        /* Remove only this test STA's dispatch window, leaving its object registered. */
        while ((target = FindWindowExW(HWND_MESSAGE, target, L"OleMainThreadWndClass", NULL)))
            if (GetWindowThreadProcessId(target, NULL) == GetCurrentThreadId()) return DestroyWindow(target);
        return FALSE;
    }
    if (msg == WM_APP) child_ready = TRUE;
    if (msg == (posted || same_process ? WM_APP + 1 : WM_DESTROY) && proxy)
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
        if (inline_shutdown)
        {
            APTTYPE type;
            APTTYPEQUALIFIER qualifier;

            /* The sender cannot pump posted RPCs until this window procedure returns. */
            CoUninitialize();
            CHECK(CoGetApartmentType(&type, &qualifier) == CO_E_NOTINITIALIZED);
        }
        if (shutdown_after_release) PostQuitMessage(0);
    }
    return DefWindowProcW(hwnd, msg, wp, lp);
}

static void pump_until_release(void)
{
    MSG msg;

    /* Only the owner may stop the pumping modes after the remote references are gone. */
    while (GetMessageW(&msg, NULL, 0, 0) > 0)
        DispatchMessageW(&msg);
    CHECK(!proxy);
}

static DWORD WINAPI thread_sta(void *stream)
{
    CHECK(SUCCEEDED(CoInitializeEx(NULL, COINIT_APARTMENTTHREADED)));
    CHECK(SUCCEEDED(CoGetInterfaceAndReleaseStream(stream, &IID_IUnknown, (void **)&proxy)));
    thread_window = CreateWindowW(class_name, NULL, 0, 0, 0, 0, 0, HWND_MESSAGE, NULL, NULL, NULL);
    CHECK(thread_window && SetEvent(thread_ready));
    pump_until_release();
    return 0;
}

static void check_window_release(HWND parent, IStream *stream)
{
    HWND window;
    HRESULT hr = CoGetInterfaceAndReleaseStream(stream, &IID_IUnknown, (void **)&proxy);

    printf("unmarshal %08lx\n", hr);
    CHECK(SUCCEEDED(hr));
    window = CreateWindowW(class_name, NULL, WS_CHILD | WS_VISIBLE, 0, 0, 90, 50, parent, NULL, NULL, NULL);
    CHECK(window);
    if (posted)
        CHECK(PostMessageW(window, WM_APP + 1, 0, 0));
    else
        CHECK(PostMessageW(parent, WM_APP, 0, 0));
    pump_until_release();
    puts("child done");
}

static void check_dispatch_failure(HWND parent, IStream *stream)
{
    IStream *remote;
    HRESULT hr;

    CHECK(CoGetInterfaceAndReleaseStream(stream, &IID_IStream, (void **)&remote) == S_OK);
    CHECK(IStream_Commit(remote, 0) == S_OK);
    CHECK(SendMessageW(parent, WM_DROP_DISPATCH_WINDOW, 0, 0));
    hr = IStream_Commit(remote, 0);
    printf("dispatch after window removal %08lx\n", hr);
    CHECK(hr == HRESULT_FROM_WIN32(ERROR_INVALID_WINDOW_HANDLE));
    IStream_Release(remote);
}

int wmain(int argc, WCHAR **argv)
{
    WNDCLASSW cls = {.lpfnWndProc = proc, .lpszClassName = class_name};
    IStream *stream;
    HWND window;
    MSG msg;
    HRESULT hr;
    BOOL dispatch_failure;

    setbuf(stdout, NULL);
    CHECK(argc == 2 || argc == 4);
    dispatch_failure = !wcscmp(argv[1], L"dispatch-failure");
    nested = !wcscmp(argv[1], L"nested");
    posted = !wcscmp(argv[1], L"posted");
    same_process = !wcscmp(argv[1], L"thread-inline-shutdown");
    inline_shutdown = same_process || !wcscmp(argv[1], L"inline-shutdown");
    shutdown_after_release = inline_shutdown || !wcscmp(argv[1], L"shutdown");
    CHECK(dispatch_failure || nested || posted || shutdown_after_release || !wcscmp(argv[1], L"sync"));
    CHECK(SUCCEEDED(CoInitializeEx(NULL, COINIT_APARTMENTTHREADED)));
    owner_tid = GetCurrentThreadId();
    CHECK(RegisterClassW(&cls));
    if (same_process)
    {
        HANDLE thread;
        DWORD index;

        /* A local STA bypasses the RPC server and dispatches directly to the owner window. */
        CHECK(SUCCEEDED(CoMarshalInterThreadInterfaceInStream(&IID_IUnknown, &object, &stream)) && refs > 1);
        thread_ready = CreateEventW(NULL, TRUE, FALSE, NULL);
        CHECK(thread_ready);
        thread = CreateThread(NULL, 0, thread_sta, stream, 0, NULL);
        CHECK(thread);
        CHECK(CoWaitForMultipleHandles(0, 5000, 1, &thread_ready, &index) == S_OK);
        CHECK(SendMessageTimeoutW(thread_window, WM_APP + 1, 0, 0, SMTO_NORMAL, 3000, NULL));
        CHECK(WaitForSingleObject(thread, 5000) == WAIT_OBJECT_0);
        CloseHandle(thread);
        CloseHandle(thread_ready);
    }
    else if (argc == 4)
    {
        HWND parent = (HWND)(UINT_PTR)wcstoul(argv[2], NULL, 10);
        CHECK(SUCCEEDED(SHCreateStreamOnFileW(argv[3], STGM_READ, &stream)));
        if (dispatch_failure) check_dispatch_failure(parent, stream);
        else check_window_release(parent, stream);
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
        if (dispatch_failure)
        {
            IStream *local;
            CHECK(CreateStreamOnHGlobal(NULL, TRUE, &local) == S_OK);
            CHECK(CoMarshalInterface(stream, &IID_IStream, (IUnknown *)local, MSHCTX_LOCAL, NULL,
                                     MSHLFLAGS_NORMAL) == S_OK);
            IStream_Release(local);
        }
        else
        {
            hr = CoMarshalInterface(stream, &IID_IUnknown, &object, MSHCTX_LOCAL, NULL, MSHLFLAGS_NORMAL);
            printf("marshal %08lx refs=%ld\n", hr, refs);
            CHECK(SUCCEEDED(hr) && refs > 1);
        }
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
        CloseHandle(pi.hThread);
        CloseHandle(pi.hProcess);
        CHECK(DeleteFileW(path));
    }
    if (argc == 2 && !dispatch_failure)
    {
        printf("final refs=%ld\n", refs);
        CHECK(refs == 1);
    }
    if (argc != 4 || !inline_shutdown) CoUninitialize();
    return 0;
}
