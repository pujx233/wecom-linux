#include <windows.h>
#include <stdio.h>

static void pump(void)
{
    DWORD end = GetTickCount() + 300;
    MSG msg;
    do
    {
        while (PeekMessageW(&msg, NULL, 0, 0, PM_REMOVE))
        {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        Sleep(5);
    } while ((LONG)(end - GetTickCount()) > 0);
}

int main(void)
{
    HWND main, passive, foreground;
    WNDCLASSW cls = {0};
    UINT failures = 0;
    cls.hInstance = GetModuleHandleW(NULL);
    cls.lpfnWndProc = DefWindowProcW;
    cls.lpszClassName = L"NoActivateSelection";
    RegisterClassW(&cls);
    main = CreateWindowW(cls.lpszClassName, L"main", WS_OVERLAPPEDWINDOW | WS_VISIBLE,
                         50, 50, 400, 300, NULL, NULL, cls.hInstance, NULL);
    passive = CreateWindowExW(WS_EX_NOACTIVATE, cls.lpszClassName, L"passive", WS_POPUP | WS_VISIBLE,
                              500, 100, 100, 100, NULL, NULL, cls.hInstance, NULL);
    for (UINT action = 0; action < 2; ++action)
    {
        ShowWindow(main, SW_RESTORE);
        SetForegroundWindow(main);
        SetWindowPos(passive, main, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE);
        pump();
        ShowWindow(main, action ? SW_HIDE : SW_MINIMIZE);
        foreground = GetForegroundWindow();
        printf("automatic action=%u passive=%p foreground=%p\n", action, passive, foreground);
        if (foreground == passive) ++failures;
        pump();
    }
    SetActiveWindow(passive);
    if (GetActiveWindow() != passive) ++failures;
    DestroyWindow(passive);
    DestroyWindow(main);
    printf("failures=%u\n", failures);
    return !!failures;
}
