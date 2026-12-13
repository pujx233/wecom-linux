/* Passive decoration input is a driver role; application styles remain unchanged. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <string.h>

struct entry
{
    const char *name;
    HWND window;
    DWORD expected_exstyle;
    unsigned int presses;
    unsigned int show_messages, position_messages, repeat_shows, repeat_positions;
};

static struct entry entries[8];
static HWND controller;
static const DWORD layered = WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE;

static unsigned int rank(HWND window)
{
    HWND current;
    unsigned int value = 0;
    for (current = GetTopWindow(NULL); current && current != window; current = GetWindow(current, GW_HWNDNEXT))
        value++;
    return value;
}

static void repeat_show(unsigned int index)
{
    struct entry *entry = entries + index;
    unsigned int i;
    entry->repeat_shows = entry->repeat_positions = 0;
    for (i = 0; i < 2; i++)
    {
        unsigned int shows, positions;
        SetWindowPos(entry->window, HWND_BOTTOM, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE);
        shows = entry->show_messages;
        positions = entry->position_messages;
        ShowWindow(entry->window, SW_SHOWNA);
        entry->repeat_shows += entry->show_messages - shows;
        entry->repeat_positions += entry->position_messages - positions;
    }
}

static void report(void)
{
    unsigned int i;
    printf("{\"windows\":[");
    for (i = 0; i < 8; i++)
    {
        struct entry *entry = entries + i;
        RECT rect;
        POINT margin;
        GetWindowRect(entry->window, &rect);
        /* A shadow extends 36 px past its owner. Probe the exposed margin independently of X11. */
        margin.x = rect.left + 20;
        margin.y = (rect.top + rect.bottom) / 2;
        printf("%s{\"name\":\"%s\",\"body\":%lu,\"frame\":%lu,\"owner\":%llu,"
               "\"exstyle\":%lu,\"expected_exstyle\":%lu,\"presses\":%u,\"visible\":%d,"
               "\"margin_hit\":%d,\"rank\":%u,\"repeat_shows\":%u,\"repeat_positions\":%u,"
               "\"rect\":[%ld,%ld,%ld,%ld]}", i ? "," : "", entry->name,
               (unsigned long)(ULONG_PTR)GetPropA(entry->window, "__wine_x11_whole_window"),
               (unsigned long)(ULONG_PTR)GetPropA(entry->window, "__wine_x11_wm_window"),
               (unsigned long long)(UINT_PTR)GetWindow(entry->window, GW_OWNER),
               (unsigned long)GetWindowLongA(entry->window, GWL_EXSTYLE),
               (unsigned long)entry->expected_exstyle, entry->presses, IsWindowVisible(entry->window),
               WindowFromPoint(margin) == entry->window, rank(entry->window), entry->repeat_shows, entry->repeat_positions,
               rect.left, rect.top, rect.right, rect.bottom);
    }
    puts("]}");
    fflush(stdout);
}

static void attach(HWND owner)
{
    RECT rect;
    SetWindowLongPtrA(entries[2].window, GWLP_HWNDPARENT, (LONG_PTR)owner);
    if (owner) GetWindowRect(owner, &rect);
    else SetRect(&rect, 720, 160, 1000, 380);
    SetWindowPos(entries[2].window, HWND_TOP, rect.left - 36, rect.top - 36,
                 rect.right - rect.left + 72, rect.bottom - rect.top + 72,
                 SWP_NOACTIVATE | SWP_FRAMECHANGED);
}

static LRESULT CALLBACK procedure(HWND window, UINT message, WPARAM wp, LPARAM lp)
{
    if (message == WM_NCCREATE)
        SetWindowLongPtrA(window, GWLP_USERDATA, (LONG_PTR)((CREATESTRUCTA *)lp)->lpCreateParams);
    if (message == WM_NCCALCSIZE) return 0;
    if (message == WM_SHOWWINDOW || message == WM_WINDOWPOSCHANGING)
    {
        unsigned int index = (unsigned int)GetWindowLongPtrA(window, GWLP_USERDATA) - 1;
        if (index < 8)
        {
            if (message == WM_SHOWWINDOW) entries[index].show_messages++;
            else entries[index].position_messages++;
        }
    }
    if (message == WM_PAINT)
    {
        PAINTSTRUCT ps;
        BeginPaint(window, &ps);
        FillRect(ps.hdc, &ps.rcPaint, (HBRUSH)(COLOR_WINDOW + 1));
        EndPaint(window, &ps);
        return 0;
    }
    if (message == WM_LBUTTONDOWN)
    {
        unsigned int index = (unsigned int)GetWindowLongPtrA(window, GWLP_USERDATA) - 1;
        if (index < 8) entries[index].presses++;
        return 0;
    }
    if (window == controller && message == WM_APP)
    {
        if (wp == 'q') { PostQuitMessage(0); return 0; }
        if (wp == 'h') ShowWindow(entries[2].window, SW_HIDE);
        if (wp == 'v') ShowWindow(entries[2].window, SW_SHOWNOACTIVATE);
        if (wp == 'p') { InvalidateRect(entries[2].window, NULL, FALSE); UpdateWindow(entries[2].window); }
        if (wp == 'o') attach(entries[3].window);
        if (wp == 'u') attach(NULL);
        if (wp == 'r') attach(entries[1].window);
        if (wp == 'd') repeat_show(2);
        if (wp == 'c') repeat_show(5);
        if (wp == 'a' || wp == 'b' || wp == 'n')
        {
            HWND target = entries[wp == 'a' ? 1 : wp == 'b' ? 3 : 7].window;
            SetForegroundWindow(target);
            SetWindowPos(target, HWND_TOP, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE);
        }
        report();
        return 0;
    }
    return DefWindowProcA(window, message, wp, lp);
}

static BOOL create(unsigned int index, const char *name, const char *cls, HWND owner, DWORD exstyle,
                   DWORD style, int x, int y, int width, int height)
{
    HWND window = CreateWindowExA(exstyle, cls, name, style, x, y, width, height, owner, NULL,
                                  GetModuleHandleA(NULL), (void *)(UINT_PTR)(index + 1));
    if (!window) return FALSE;
    entries[index].name = name;
    entries[index].window = window;
    entries[index].expected_exstyle = GetWindowLongA(window, GWL_EXSTYLE);
    if (exstyle & WS_EX_LAYERED)
        if (!SetLayeredWindowAttributes(window, 0, 160, LWA_ALPHA)) return FALSE;
    ShowWindow(window, index == 0 ? SW_SHOW : SW_SHOWNOACTIVATE);
    UpdateWindow(window);
    return TRUE;
}

static DWORD WINAPI commands(void *unused)
{
    char line[32];
    (void)unused;
    while (fgets(line, sizeof(line), stdin))
    {
        if (!PostMessageA(controller, WM_APP, line[0], 0) || line[0] == 'q') break;
    }
    return 0;
}

int main(void)
{
    const char *classes[] = {"PrivateBackdrop", "WeWorkWindow", "ImagePreview", "PerryShadowWnd",
                             "InteractiveOverlay", "PerryShadowWndExtra"};
    WNDCLASSA cls = {.lpfnWndProc = procedure, .hInstance = GetModuleHandleA(NULL)};
    MSG message;
    HANDLE thread;
    unsigned int i;
    if (!SetProcessDPIAware()) return 2;
    for (i = 0; i < sizeof(classes) / sizeof(*classes); i++)
    {
        cls.lpszClassName = classes[i];
        if (!RegisterClassA(&cls)) return 2;
    }
    if (!create(0, "backdrop", classes[0], NULL, 0, WS_POPUP | WS_THICKFRAME, 0, 0, 1280, 800)) return 3;
    if (!create(1, "main", classes[1], NULL, 0, WS_POPUP | WS_THICKFRAME, 160, 160, 440, 340)) return 3;
    controller = entries[1].window;
    if (!create(2, "main-shadow", classes[3], controller, layered, WS_POPUP, 124, 124, 512, 412)) return 3;
    if (!create(3, "preview", classes[2], NULL, 0, WS_POPUP | WS_THICKFRAME, 720, 160, 280, 220)) return 3;
    if (!create(4, "preview-shadow", classes[3], entries[3].window, layered,
                 WS_POPUP, 684, 124, 352, 292)) return 3;
    if (!create(5, "content", classes[4], controller, layered, WS_POPUP, 180, 180, 120, 60)) return 3;
    if (!create(6, "class-prefix", classes[5], controller, layered, WS_POPUP, 180, 260, 120, 60)) return 3;
    if (!create(7, "unowned", classes[3], NULL, layered | WS_EX_TOPMOST, WS_POPUP | WS_THICKFRAME,
                 1080, 160, 120, 120)) return 3;
    SetForegroundWindow(controller);
    if (!(thread = CreateThread(NULL, 0, commands, NULL, 0, NULL))) return 4;
    CloseHandle(thread);
    report();
    while (GetMessageA(&message, NULL, 0, 0) > 0) DispatchMessageA(&message);
    return 0;
}
