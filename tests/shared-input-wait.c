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
static HWND child;

static DWORD WINAPI worker(void *arg)
{
    MSG msg;
    child = CreateWindowW(L"STATIC", L"Worker", WS_CHILD | WS_VISIBLE, 10, 10, 60, 60, arg, NULL, NULL, NULL);
    CHECK(child);
    SetFocus(child);
    CHECK(GetFocus() == child);
    SetEvent(ready);
    CHECK(WaitForSingleObject(resume, 5000) == WAIT_OBJECT_0);
    while (GetMessageW(&msg, NULL, 0, 0) > 0)
    {
        if (msg.message == WM_KEYDOWN && msg.wParam == VK_F9)
        {
            SetEvent(delivered);
            break;
        }
        DispatchMessageW(&msg);
    }
    return 0;
}

static void wait_event(HANDLE event)
{
    MSG msg;
    DWORD ret;
    for (;;)
    {
        while (PeekMessageW(&msg, NULL, 0, 0, PM_REMOVE))
            DispatchMessageW(&msg);
        ret = MsgWaitForMultipleObjects(1, &event, FALSE, 2500, QS_ALLINPUT);
        if (ret == WAIT_OBJECT_0) return;
        CHECK(ret == WAIT_OBJECT_0 + 1);
    }
}
int main(void)
{
    HWND parent;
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
    SetForegroundWindow(parent);
    CHECK(SetCursorPos(330, 255));
    thread = CreateThread(NULL, 0, worker, parent, 0, NULL);
    CHECK(thread);
    wait_event(ready);
    CHECK(GetFocus() == child);
    CHECK(WindowFromPoint((POINT){330, 255}) == parent);
    key.ki.wVk = VK_F9;
    CHECK(SendInput(1, &key, sizeof(key)) == 1);
    /* The pending key must not prevent this driver event from being consumed. */
    SetCursor(cursor);
    puts("waiting while child holds keyboard input");
    start = GetTickCount();

    ret = MsgWaitForMultipleObjectsEx(0, NULL, 500, QS_POSTMESSAGE, MWMO_INPUTAVAILABLE);
    CHECK(ret == WAIT_TIMEOUT && GetTickCount() - start < 2500);
    CHECK(SetEvent(resume));
    wait_event(delivered);
    puts("key delivered");
    wait_event(thread);
    key.ki.dwFlags = KEYEVENTF_KEYUP;
    CHECK(SendInput(1, &key, sizeof(key)) == 1);
    CloseHandle(thread);
    CloseHandle(delivered);
    CloseHandle(resume);
    CloseHandle(ready);
    DestroyWindow(parent);
    return 0;
}
