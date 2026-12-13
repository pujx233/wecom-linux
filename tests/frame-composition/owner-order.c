#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <string.h>

static HWND owner, popup, guard;

static unsigned int rank(HWND window)
{
    HWND current;
    unsigned int value = 0;
    for (current = GetTopWindow(NULL); current && current != window; current = GetWindow(current, GW_HWNDNEXT))
        value++;
    return value;
}

static void snapshot(const char *stage, BOOL result)
{
    HWND windows[] = {owner, popup, guard};
    const char *names[] = {"owner", "popup", "guard"};
    unsigned int i;
    printf("{\"stage\":\"%s\",\"operation_result\":%d,\"windows\":[", stage, result);
    for (i = 0; i < 3; i++)
    {
        HWND window = windows[i];
        printf("%s{\"name\":\"%s\",\"hwnd\":%llu,\"exstyle\":%lu,\"rank\":%u,\"owner\":%llu,"
               "\"previous\":%llu,\"next\":%llu}", i ? "," : "", names[i],
               (unsigned long long)(UINT_PTR)window, (unsigned long)GetWindowLongA(window, GWL_EXSTYLE),
               window ? rank(window) : 0, (unsigned long long)(UINT_PTR)GetWindow(window, GW_OWNER),
               (unsigned long long)(UINT_PTR)GetWindow(window, GW_HWNDPREV),
               (unsigned long long)(UINT_PTR)GetWindow(window, GW_HWNDNEXT));
    }
    puts("]}");
    fflush(stdout);
}

static LRESULT CALLBACK procedure(HWND window, UINT message, WPARAM wp, LPARAM lp)
{
    if (message == WM_NCCALCSIZE) return 0;
    if (message == WM_PAINT)
    {
        PAINTSTRUCT ps;
        BeginPaint(window, &ps);
        FillRect(ps.hdc, &ps.rcPaint, (HBRUSH)(COLOR_WINDOW + 1));
        EndPaint(window, &ps);
        return 0;
    }
    return DefWindowProcA(window, message, wp, lp);
}

static HWND create(const char *name, DWORD exstyle, HWND parent, int x)
{
    HWND window = CreateWindowExA(exstyle, "OwnerOrderPopup", name, WS_POPUP | WS_THICKFRAME,
                                  x, 200, 200, 200, parent, NULL, GetModuleHandleA(NULL), NULL);
    if (window)
    {
        ShowWindow(window, SW_SHOWNOACTIVATE);
        UpdateWindow(window);
    }
    return window;
}

int main(int argc, char **argv)
{
    WNDCLASSA wc = {0};
    UINT flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE;
    BOOL result, top_owner, adjacent, demote;
    const char *scenario;
    if (argc != 2) return 2;
    scenario = argv[1];
    top_owner = !strcmp(scenario, "topmost-owner");
    adjacent = !strcmp(scenario, "normal-adjacent");
    demote = adjacent || !strcmp(scenario, "normal-boundary");
    wc.lpfnWndProc = procedure;
    wc.hInstance = GetModuleHandleA(NULL);
    wc.lpszClassName = "OwnerOrderPopup";
    if (!RegisterClassA(&wc)) return 3;
    SetProcessDPIAware();
    if (!adjacent && !top_owner) guard = create("guard", WS_EX_TOPMOST, NULL, 900);
    owner = create("owner", top_owner ? WS_EX_TOPMOST : 0, NULL, 300);
    popup = create("popup", (demote || top_owner) ? WS_EX_TOPMOST : 0, owner, 350);
    if (top_owner) guard = create("guard", 0, NULL, 900);
    if (!owner || !popup || (!adjacent && !guard)) return 4;
    snapshot("created", TRUE);
    if (demote)
    {
        result = SetWindowPos(popup, HWND_NOTOPMOST, 0, 0, 0, 0, flags);
        snapshot("notopmost", result);
    }
    else
    {
        result = SetWindowPos(popup, HWND_TOP, 0, 0, 0, 0, flags);
        snapshot("top", result);
        result = SetWindowPos(popup, guard, 0, 0, 0, 0, flags);
        snapshot("insert-after-guard", result);
        result = SetWindowPos(popup, owner, 0, 0, 0, 0, flags);
        snapshot("insert-after-owner", result);
    }
    DestroyWindow(popup);
    DestroyWindow(owner);
    if (guard) DestroyWindow(guard);
    return 0;
}
