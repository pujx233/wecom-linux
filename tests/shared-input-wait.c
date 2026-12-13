/* One GUI thread holds a key event while its parent needs to dispatch a cursor update. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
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
static HANDLE ready, resume, delivered;
static HWND parent, child;

static void fail_wait(const char *phase, DWORD ret)
{
    DWORD error = GetLastError();
    fprintf(stderr, "%s: wait returned %lu", phase, ret);
    if (ret == WAIT_TIMEOUT) fprintf(stderr, " (timeout)");
    if (ret == WAIT_FAILED) fprintf(stderr, " (error %lu)", error);
    fprintf(stderr, ", foreground=%p parent=%p focus=%p child=%p\n",
            GetForegroundWindow(), parent, GetFocus(), child);
    ExitProcess(2);
}

static BOOL received_f9(const MSG *msg, BOOL worker_thread)
{
    if (msg->wParam != VK_F9 || (msg->message != WM_KEYDOWN && msg->message != WM_SYSKEYDOWN)) return FALSE;
    if (worker_thread && msg->hwnd == child && msg->message == WM_KEYDOWN) return TRUE;
    fprintf(stderr, "misrouted F9: %s received %s on %p, child=%p focus=%p foreground=%p\n",
            worker_thread ? "worker" : "parent", msg->message == WM_KEYDOWN ? "WM_KEYDOWN" : "WM_SYSKEYDOWN",
            msg->hwnd, child, GetFocus(), GetForegroundWindow());
    ExitProcess(2);
}

static DWORD WINAPI worker(void *arg)
{
    MSG msg;
    DWORD ret;
    child = CreateWindowW(L"STATIC", L"Worker", WS_CHILD | WS_VISIBLE, 10, 10, 60, 60, arg, NULL, NULL, NULL);
    CHECK(child);
    SetFocus(child);
    CHECK(GetFocus() == child);
    CHECK(SetEvent(ready));
    ret = WaitForSingleObject(resume, 5000);
    if (ret != WAIT_OBJECT_0) fail_wait("resume", ret);
    while (GetMessageW(&msg, NULL, 0, 0) > 0)
    {
        if (received_f9(&msg, TRUE))
        {
            CHECK(SetEvent(delivered));
            break;
        }
        DispatchMessageW(&msg);
    }
    return 0;
}

static void wait_event(HANDLE event, const char *phase)
{
    MSG msg;
    DWORD ret;
    for (;;)
    {
        while (PeekMessageW(&msg, NULL, 0, 0, PM_REMOVE))
        {
            received_f9(&msg, FALSE);
            DispatchMessageW(&msg);
        }
        ret = MsgWaitForMultipleObjects(1, &event, FALSE, 2500, QS_ALLINPUT);
        if (ret == WAIT_OBJECT_0) return;
        if (ret != WAIT_OBJECT_0 + 1) fail_wait(phase, ret);
    }
}
int main(void)
{
    HANDLE thread;
    INPUT key = {.type = INPUT_KEYBOARD};
    DWORD ret, start;
    WNDCLASSW wc = {.lpfnWndProc = DefWindowProcW, .lpszClassName = L"QueueTest"};
    HCURSOR cursor = LoadCursorW(NULL, MAKEINTRESOURCEW(32514));
    setbuf(stdout, NULL);
    ready = CreateEventW(NULL, TRUE, FALSE, NULL);
    resume = CreateEventW(NULL, TRUE, FALSE, NULL);
    delivered = CreateEventW(NULL, TRUE, FALSE, NULL);
    CHECK(ready && resume && delivered && cursor);
    CHECK(RegisterClassW(&wc));
    parent = CreateWindowW(wc.lpszClassName, L"Host", WS_OVERLAPPEDWINDOW | WS_VISIBLE, 90, 90, 500, 300, NULL,
                           NULL, NULL, NULL);
    CHECK(parent);
    CHECK(SetForegroundWindow(parent));
    CHECK(SetCursorPos(330, 255));
    thread = CreateThread(NULL, 0, worker, parent, 0, NULL);
    CHECK(thread);
    wait_event(ready, "worker ready");
    CHECK(WindowFromPoint((POINT){330, 255}) == parent);
    CHECK(GetForegroundWindow() == parent);
    CHECK(GetFocus() == child);
    key.ki.wVk = VK_F9;
    CHECK(SendInput(1, &key, sizeof(key)) == 1);
    /* The pending key must not prevent this driver event from being consumed. */
    SetCursor(cursor);
    puts("waiting while child holds keyboard input");
    start = GetTickCount();

    ret = MsgWaitForMultipleObjectsEx(0, NULL, 500, QS_POSTMESSAGE, MWMO_INPUTAVAILABLE);
    if (ret != WAIT_TIMEOUT) fail_wait("cursor update", ret);
    CHECK(GetTickCount() - start < 2500);
    CHECK(SetEvent(resume));
    wait_event(delivered, "F9 delivery");
    puts("key delivered");
    wait_event(thread, "worker exit");
    key.ki.dwFlags = KEYEVENTF_KEYUP;
    CHECK(SendInput(1, &key, sizeof(key)) == 1);
    CloseHandle(thread);
    CloseHandle(delivered);
    CloseHandle(resume);
    CloseHandle(ready);
    DestroyWindow(parent);
    return 0;
}
