#define WIN32_LEAN_AND_MEAN
#define COBJMACROS
#include <windows.h>
#include <shobjidl.h>
#include <shlobj.h>
#include <shlguid.h>
#include <shellapi.h>
#include <stdio.h>
#include <string.h>

static IFileDialog *dialog;
static IShellItem *initial_folder;
static IFileDialogEvents observer;
static unsigned int ticks, accepted, selection_changed, type_changed, folder_changed, veto;
static unsigned int observer_accepted, observer_types, overwrite_attempts;
static DWORD calling_thread;
static BOOL callbacks_valid = TRUE, close_requested, custom;
static enum { CLOSE_NONE, CLOSE_TYPE, CLOSE_FOLDER_CHANGING, CLOSE_OVERWRITE, CLOSE_FILE_OK } close_on;
static BOOL closed_in_callback;
static BOOL quit_requested, fallback_requested;
static BOOL view_requested, view_late, view_close, view_reuse, view_acquired, require_initial_folder;
static BOOL view_on_ok, save_navigation, folder_veto, folder_redirect;
static BOOL initial_redirect, selection_redirect, overwrite_veto;
static unsigned int navigation_step, folder_attempts;
static WCHAR navigation_directory[32768];
static HRESULT close_result = E_ABORT;
static WCHAR view_directory[32768];
static void query_view(IFileDialog *dlg);

static void text_json(const WCHAR *text)
{
    char utf8[32768];
    unsigned char *p;
    WideCharToMultiByte(CP_UTF8, 0, text, -1, utf8, sizeof(utf8), NULL, NULL);
    putchar('"');
    for (p = (unsigned char *)utf8; *p; p++)
    {
        if (*p == '"' || *p == '\\') putchar('\\');
        if (*p < 32) printf("\\u%04x", *p);
        else putchar(*p);
    }
    putchar('"');
}

static void check_callback(IFileDialog *dlg)
{
    IOleWindow *window;
    HWND hwnd;
    callbacks_valid = callbacks_valid && !closed_in_callback && calling_thread == GetCurrentThreadId();
    if (SUCCEEDED(IFileDialog_QueryInterface(dlg, &IID_IOleWindow, (void **)&window)))
    {
        callbacks_valid = callbacks_valid && SUCCEEDED(IOleWindow_GetWindow(window, &hwnd)) && IsWindow(hwnd);
        IOleWindow_Release(window);
    }
    else callbacks_valid = FALSE;
}

static void close_from_callback(IFileDialog *dlg)
{
    closed_in_callback = TRUE;
    if (FAILED(IFileDialog_Close(dlg, close_result))) callbacks_valid = FALSE;
}

static HRESULT WINAPI events_query(IFileDialogEvents *iface, REFIID iid, void **out)
{
    *out = NULL;
    if (!IsEqualGUID(iid, &IID_IUnknown) && !IsEqualGUID(iid, &IID_IFileDialogEvents)) return E_NOINTERFACE;
    *out = iface;
    return S_OK;
}
static ULONG WINAPI events_ref(IFileDialogEvents *iface) { return 2; }

static BOOL in_navigation_directory(IFileDialog *dlg, SIGDN format)
{
    IShellItem *folder;
    WCHAR *path;
    BOOL match = FALSE;

    if (FAILED(IFileDialog_GetFolder(dlg, &folder))) return FALSE;
    if (SUCCEEDED(IShellItem_GetDisplayName(folder, format, &path)))
    {
        match = !lstrcmpiW(path, navigation_directory);
        CoTaskMemFree(path);
    }
    IShellItem_Release(folder);
    return match;
}

static HRESULT WINAPI events_ok(IFileDialogEvents *iface, IFileDialog *dlg)
{
    IShellItem *item = NULL;
    check_callback(dlg);
    if (iface == &observer)
    {
        observer_accepted++;
        if (closed_in_callback) IFileDialog_Close(dlg, E_FAIL);
        return S_OK;
    }
    accepted++;
    if (save_navigation)
    {
        WCHAR *name = NULL;
        IFileDialog_GetFileName(dlg, &name);
        callbacks_valid = callbacks_valid && in_navigation_directory(dlg, SIGDN_DESKTOPABSOLUTEPARSING) &&
                          name && !lstrcmpW(name, L"中文报告.txt");
        CoTaskMemFree(name);
    }
    else callbacks_valid = callbacks_valid && SUCCEEDED(IFileDialog_GetCurrentSelection(dlg, &item));
    if (item) IShellItem_Release(item);
    if (view_on_ok) query_view(dlg);
    if (close_on == CLOSE_FILE_OK) close_from_callback(dlg);
    return veto && accepted == 1 ? S_FALSE : S_OK;
}

static HRESULT redirect_folder(IFileDialog *dlg)
{
    IShellItem *target;
    HRESULT hr;
    if (initial_folder) return IFileDialog_SetFolder(dlg, initial_folder);
    hr = SHCreateItemFromParsingName(navigation_directory, NULL, &IID_IShellItem, (void **)&target);
    if (FAILED(hr)) return hr;
    hr = IFileDialog_SetFolder(dlg, target);
    IShellItem_Release(target);
    return hr;
}

static HRESULT WINAPI events_changing(IFileDialogEvents *iface, IFileDialog *dlg, IShellItem *folder)
{
    check_callback(dlg);
    if (close_on == CLOSE_FOLDER_CHANGING) close_from_callback(dlg);
    if (folder_veto && !folder_attempts++) return S_FALSE;
    if (folder_redirect && !folder_attempts++) return redirect_folder(dlg);
    if (selection_redirect && selection_changed)
    {
        IShellItem *item;
        /* SetFolder changed the active directory before the new portal response. */
        if (SUCCEEDED(IFileDialog_GetCurrentSelection(dlg, &item)))
        {
            fprintf(stderr, "Previous selection survived SetFolder\n");
            callbacks_valid = FALSE;
            IShellItem_Release(item);
        }
    }
    return S_OK;
}

static void query_view(IFileDialog *dlg)
{
    IServiceProvider *service;
    IShellBrowser *browser;
    IShellItem *folder;
    WCHAR *path;

    if (FAILED(IFileDialog_QueryInterface(dlg, &IID_IServiceProvider, (void **)&service))) return;
    if (SUCCEEDED(IServiceProvider_QueryService(service, &SID_STopLevelBrowser, &IID_IShellBrowser,
                                               (void **)&browser)))
    {
        view_acquired = TRUE;
        IShellBrowser_Release(browser);
        if (SUCCEEDED(IFileDialog_GetFolder(dlg, &folder)))
        {
            if (SUCCEEDED(IShellItem_GetDisplayName(folder, SIGDN_FILESYSPATH, &path)))
            {
                lstrcpynW(view_directory, path, ARRAYSIZE(view_directory));
                CoTaskMemFree(path);
            }
            IShellItem_Release(folder);
        }
    }
    IServiceProvider_Release(service);
}

static HRESULT WINAPI events_folder(IFileDialogEvents *iface, IFileDialog *dlg)
{
    if (iface == &observer) return S_OK;
    folder_changed++;
    check_callback(dlg);
    if (initial_redirect && folder_changed == 1 && FAILED(redirect_folder(dlg))) callbacks_valid = FALSE;
    if (view_requested && (!view_late || selection_changed) && (!view_on_ok || accepted)) query_view(dlg);
    if (view_close) IFileDialog_Close(dlg, close_result);
    return S_OK;
}
static HRESULT WINAPI events_selection(IFileDialogEvents *iface, IFileDialog *dlg)
{
    if (iface == &observer) return S_OK;
    selection_changed++;
    check_callback(dlg);
    if (selection_redirect && selection_changed == 1 && FAILED(redirect_folder(dlg))) callbacks_valid = FALSE;
    if (require_initial_folder && folder_changed < 2) callbacks_valid = FALSE;
    if (view_requested && view_late) query_view(dlg);
    return S_OK;
}
static HRESULT WINAPI events_share(IFileDialogEvents *iface, IFileDialog *dlg, IShellItem *item,
                                   FDE_SHAREVIOLATION_RESPONSE *response)
{
    *response = FDESVR_DEFAULT;
    return S_OK;
}
static HRESULT WINAPI events_type(IFileDialogEvents *iface, IFileDialog *dlg)
{
    if (initial_redirect && !in_navigation_directory(dlg, SIGDN_FILESYSPATH)) callbacks_valid = FALSE;
    if (iface == &observer)
    {
        observer_types++;
        return S_OK;
    }
    type_changed++;
    check_callback(dlg);
    /* The first notification initializes the dialog, the second reports the portal's selection. */
    if (close_on == CLOSE_TYPE && type_changed == 2) close_from_callback(dlg);
    return S_OK;
}
static HRESULT WINAPI events_overwrite(IFileDialogEvents *iface, IFileDialog *dlg, IShellItem *item,
                                       FDE_OVERWRITE_RESPONSE *response)
{
    *response = FDEOR_ACCEPT;
    if (overwrite_veto && iface != &observer && ++overwrite_attempts == 1) *response = FDEOR_REFUSE;
    if (close_on == CLOSE_OVERWRITE)
    {
        check_callback(dlg);
        close_from_callback(dlg);
    }
    return S_OK;
}
static IFileDialogEventsVtbl events_vtbl = {
    events_query, events_ref, events_ref, events_ok, events_changing, events_folder, events_selection,
    events_share, events_type, events_overwrite
};

static void select_save_directory(void)
{
    IServiceProvider *service;
    IShellBrowser *browser;
    IShellView *view;
    PIDLIST_ABSOLUTE pidl;
    IOleWindow *window;
    HWND hwnd;
    BOOL submit = FALSE;

    if (!navigation_step && SUCCEEDED(IFileDialog_QueryInterface(dialog, &IID_IServiceProvider, (void **)&service)))
    {
        if (SUCCEEDED(IServiceProvider_QueryService(service, &SID_STopLevelBrowser,
                                                    &IID_IShellBrowser, (void **)&browser)))
        {
            if (SUCCEEDED(IShellBrowser_QueryActiveShellView(browser, &view)))
            {
                if ((pidl = ILCreateFromPathW(navigation_directory)))
                {
                    submit = SUCCEEDED(IShellView_SelectItem(view, ILFindLastID(pidl), SVSI_SELECT | SVSI_FOCUSED));
                    ILFree(pidl);
                }
                IShellView_Release(view);
            }
            IShellBrowser_Release(browser);
        }
        IServiceProvider_Release(service);
    }
    else if (navigation_step == 1) submit = in_navigation_directory(dialog, SIGDN_FILESYSPATH);
    if (submit && SUCCEEDED(IFileDialog_QueryInterface(dialog, &IID_IOleWindow, (void **)&window)))
    {
        if (SUCCEEDED(IOleWindow_GetWindow(window, &hwnd)) && GetDlgItem(hwnd, IDOK))
        {
            navigation_step++;
            PostMessageW(hwnd, WM_COMMAND, MAKEWPARAM(IDOK, BN_CLICKED), (LPARAM)GetDlgItem(hwnd, IDOK));
        }
        IOleWindow_Release(window);
    }
}

static LRESULT CALLBACK proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp)
{
    if (msg == WM_TIMER)
    {
        ticks++;
        if (save_navigation && ticks >= 5 && navigation_step < 2) select_save_directory();
        if (save_navigation && ticks == 120) IFileDialog_Close(dialog, E_ABORT);
        if ((close_requested || custom || fallback_requested) && ticks == 10) IFileDialog_Close(dialog, E_ABORT);
        if (quit_requested && ticks == 10) PostQuitMessage(37);
        return 0;
    }
    return DefWindowProcW(hwnd, msg, wp, lp);
}

static int check_manager(const char *mode)
{
    WCHAR directory[32768], first[32768], second[32768];
    PIDLIST_ABSOLUTE parent, items[2];
    PCUITEMID_CHILD children[2];
    HRESULT hr;
    GetEnvironmentVariableW(L"WECOM_QA_FILES", directory, ARRAYSIZE(directory));
    swprintf(first, ARRAYSIZE(first), L"%ls\\文件 空格'引号$().txt", directory);
    swprintf(second, ARRAYSIZE(second), L"%ls\\第二个.LOG", directory);
    if (!strcmp(mode, "manager-dir") || !strncmp(mode, "document-", 9))
    {
        SHELLEXECUTEINFOW exec = {.cbSize = sizeof(exec), .fMask = SEE_MASK_FLAG_NO_UI,
                                 .lpVerb = L"open", .lpFile = directory, .nShow = SW_SHOW};
        if (!strncmp(mode, "document-", 9))
        {
            swprintf(first, ARRAYSIZE(first), L"%ls\\示例 01.%hs", directory, mode + 9);
            exec.lpFile = first;
        }
        hr = ShellExecuteExW(&exec) ? S_OK : E_FAIL;
    }
    else if (!strcmp(mode, "manager-explorer"))
    {
        WCHAR parameters[32768];
        swprintf(parameters, ARRAYSIZE(parameters), L"/select,\"%ls\"", first);
        hr = (UINT_PTR)ShellExecuteW(NULL, L"open", L"explorer.exe", parameters, NULL, SW_SHOW) > 32 ? S_OK : E_FAIL;
    }
    else
    {
        hr = SHParseDisplayName(first, NULL, &items[0], 0, NULL);
        if (FAILED(hr)) return 3;
        if (!strcmp(mode, "manager-one")) hr = SHOpenFolderAndSelectItems(items[0], 0, NULL, 0);
        else
        {
            hr = SHParseDisplayName(directory, NULL, &parent, 0, NULL);
            if (FAILED(hr)) return 3;
            hr = SHParseDisplayName(second, NULL, &items[1], 0, NULL);
            if (FAILED(hr)) return 3;
            children[0] = ILFindLastID(items[0]);
            children[1] = ILFindLastID(items[1]);
            hr = SHOpenFolderAndSelectItems(parent, 2, children, 0);
            ILFree(items[1]);
            ILFree(parent);
        }
        ILFree(items[0]);
    }
    printf("{\"hr\":%lu}\n", (DWORD)hr);
    return FAILED(hr);
}

int main(int argc, char **argv)
{
    IFileDialogEvents events = {&events_vtbl};
    IFileOpenDialog *open;
    IShellItemArray *results;
    IShellItem *folder, *item;
    WCHAR directory[32768], *path;
    COMDLG_FILTERSPEC filters[] = {{L"文本文件", L"*.txt;*.log"}, {L"所有文件", L"*.*"}};
    WNDCLASSW cls = {.lpfnWndProc = proc, .lpszClassName = L"NativeDialogProbe"};
    FILEOPENDIALOGOPTIONS options;
    HWND owner;
    HRESULT hr;
    DWORD cookie, observer_cookie = 0, count = 0, i;
    const char *mode = argc > 1 ? argv[1] : "open";
    BOOL readonly = !strcmp(mode, "save-readonly");
    BOOL unsupported_save = !strcmp(mode, "save-unsupported");
    BOOL filter_save = !strncmp(mode, "save-filter", 11);
    BOOL save = !strcmp(mode, "save") || !strncmp(mode, "save-", 5) || !strncmp(mode, "overwrite-", 10);
    BOOL reuse_custom = !strcmp(mode, "reuse-custom");
    BOOL reuse_setfolder = !strcmp(mode, "reuse-setfolder");
    BOOL reuse = !strcmp(mode, "reuse") || reuse_custom || reuse_setfolder;
    BOOL same_folder = !strcmp(mode, "selection-redirect-same");
    BOOL to_parent = same_folder || !strcmp(mode, "selection-redirect-parent");
    BOOL multi_veto = !strcmp(mode, "multi-veto");
    BOOL multi_close = !strcmp(mode, "multi-close");
    BOOL stale_result = FALSE;
    unsigned int quit_code = 0;
    MSG message;

    save_navigation = !strcmp(mode, "save-shell-navigation");
    veto = multi_veto || !strcmp(mode, "veto") || !strcmp(mode, "save-veto") || !strcmp(mode, "view-ok-veto");
    folder_veto = !strcmp(mode, "folder-veto");
    folder_redirect = !strcmp(mode, "folder-redirect");
    initial_redirect = !strcmp(mode, "initial-redirect");
    selection_redirect = to_parent || !strcmp(mode, "selection-redirect");
    overwrite_veto = !strcmp(mode, "overwrite-veto");
    if (multi_close || !strcmp(mode, "ok-close"))
    {
        close_on = CLOSE_FILE_OK;
        if (!multi_close) close_result = S_OK;
    }
    close_requested = !strcmp(mode, "close") || !strcmp(mode, "slow-close");
    if (!strcmp(mode, "type-close")) close_on = CLOSE_TYPE;
    if (!strcmp(mode, "folder-changing-close")) close_on = CLOSE_FOLDER_CHANGING;
    if (!strcmp(mode, "overwrite-close")) close_on = CLOSE_OVERWRITE;
    custom = !strcmp(mode, "custom");
    quit_requested = !strcmp(mode, "quit");
    require_initial_folder = !strcmp(mode, "open");
    view_requested = !strncmp(mode, "view-", 5);
    view_late = !strcmp(mode, "view-late");
    view_on_ok = !strcmp(mode, "view-ok") || !strcmp(mode, "view-ok-veto");
    if (!strcmp(mode, "view-close-notimpl")) close_result = E_NOTIMPL;
    view_close = !strcmp(mode, "view-close") || close_result == E_NOTIMPL;
    view_reuse = !strcmp(mode, "view-reuse");
    fallback_requested = unsupported_save || !strcmp(mode, "unavailable") || (view_requested && !view_close);
    calling_thread = GetCurrentThreadId();
    CoInitializeEx(NULL, COINIT_APARTMENTTHREADED);
    if (!strncmp(mode, "manager-", 8) || !strncmp(mode, "document-", 9)) return check_manager(mode);
    RegisterClassW(&cls);
    owner = CreateWindowW(cls.lpszClassName, L"原生文件选择测试", WS_OVERLAPPEDWINDOW | WS_VISIBLE,
                          300, 180, 400, 200, NULL, NULL, NULL, NULL);
    hr = CoCreateInstance(save ? &CLSID_FileSaveDialog : &CLSID_FileOpenDialog, NULL, CLSCTX_INPROC_SERVER,
                          &IID_IFileDialog, (void **)&dialog);
    if (FAILED(hr)) return 2;
    IFileDialog_GetOptions(dialog, &options);
    if (!save) options |= FOS_FORCEFILESYSTEM | FOS_ALLOWMULTISELECT;
    if (unsupported_save || !strcmp(mode, "folder")) options |= FOS_PICKFOLDERS;
    IFileDialog_SetOptions(dialog, options);
    if (filter_save)
    {
        filters[0].pszSpec = L"*.txt";
        filters[1].pszName = L"日志文件";
        filters[1].pszSpec = L"*.log";
    }
    IFileDialog_SetFileTypes(dialog, 2, filters);
    /* Keep the initial type on redirect so the portal cannot supply a second notification. */
    IFileDialog_SetFileTypeIndex(dialog, filter_save || initial_redirect ? 1 : 2);
    IFileDialog_SetTitle(dialog, L"选择文件/文件夹 — 中文标题");
    IFileDialog_SetOkButtonLabel(dialog, L"选择");
    if (save)
    {
        IFileDialog_SetFileName(dialog, L"中文报告.txt");
        if (strcmp(mode, "save-filter-no-default")) IFileDialog_SetDefaultExtension(dialog, L"txt");
    }
    if (custom)
    {
        IFileDialogCustomize *controls;
        IFileDialog_QueryInterface(dialog, &IID_IFileDialogCustomize, (void **)&controls);
        IFileDialogCustomize_AddCheckButton(controls, 100, L"自定义控件", TRUE);
        IFileDialogCustomize_Release(controls);
    }
    if (GetEnvironmentVariableW(L"WECOM_QA_FILES", directory, ARRAYSIZE(directory)) &&
        SUCCEEDED(SHCreateItemFromParsingName(directory, NULL, &IID_IShellItem, (void **)&folder)))
    {
        if (to_parent) lstrcpyW(navigation_directory, directory);
        else if (save_navigation || reuse_setfolder || folder_redirect || initial_redirect || selection_redirect)
            swprintf(navigation_directory, ARRAYSIZE(navigation_directory), L"%ls\\子目录", directory);
        if (save_navigation)
        {
            /* Same order as a caller adding folder options after supplying a suggested filename. */
            IFileDialog_SetOptions(dialog, options | FOS_FORCEFILESYSTEM | FOS_PICKFOLDERS);
        }
        IFileDialog_SetFolder(dialog, folder);
        if (same_folder) initial_folder = folder;
        else IShellItem_Release(folder);
    }
    IFileDialog_Advise(dialog, &events, &cookie);
    if (multi_veto || multi_close || overwrite_veto || initial_redirect)
    {
        observer.lpVtbl = &events_vtbl;
        if (FAILED(IFileDialog_Advise(dialog, &observer, &observer_cookie))) return 8;
    }
    if (readonly)
    {
        wcscat(directory, L"\\readonly.txt");
        SetFileAttributesW(directory, FILE_ATTRIBUTE_READONLY);
    }
    SetTimer(owner, 1, 50, NULL);
    hr = IFileDialog_Show(dialog, owner);
    if (initial_folder) IShellItem_Release(initial_folder);
    if (readonly) SetFileAttributesW(directory, FILE_ATTRIBUTE_NORMAL);
    if (view_reuse)
    {
        if (hr != E_ABORT || !view_acquired) return 5;
        view_requested = fallback_requested = FALSE;
        ticks = 0;
        hr = IFileDialog_Show(dialog, owner);
    }
    if (close_on != CLOSE_NONE && !closed_in_callback) callbacks_valid = FALSE;
    if (closed_in_callback || (view_requested && FAILED(hr)))
    {
        stale_result = SUCCEEDED(IFileDialog_GetResult(dialog, &item));
        if (stale_result) IShellItem_Release(item);
    }
    if (reuse)
    {
        if (FAILED(hr)) return 4;
        if (reuse_setfolder)
        {
            if (FAILED(SHCreateItemFromParsingName(navigation_directory, NULL, &IID_IShellItem, (void **)&folder)))
                return 6;
            hr = IFileDialog_SetFolder(dialog, folder);
            IShellItem_Release(folder);
            if (FAILED(hr)) return 7;
        }
        if (reuse_custom)
        {
            IFileDialogCustomize *controls;
            IFileDialog_QueryInterface(dialog, &IID_IFileDialogCustomize, (void **)&controls);
            IFileDialogCustomize_AddCheckButton(controls, 100, L"自定义控件", TRUE);
            IFileDialogCustomize_Release(controls);
            custom = TRUE;
            ticks = 0;
        }
        hr = IFileDialog_Show(dialog, owner);
        stale_result = SUCCEEDED(IFileDialog_GetResult(dialog, &item));
        if (stale_result) IShellItem_Release(item);
    }
    if (quit_requested && PeekMessageW(&message, NULL, WM_QUIT, WM_QUIT, PM_REMOVE)) quit_code = message.wParam;
    KillTimer(owner, 1);
    printf("{\"hr\":%lu,\"ticks\":%u,\"accepted\":%u,\"selection_changed\":%u,\"folder_changed\":%u,"
           "\"type_changed\":%u,\"callbacks_valid\":%s,\"owner_enabled\":%s,\"paths\":[",
           (DWORD)hr, ticks, accepted, selection_changed, folder_changed, type_changed,
           callbacks_valid ? "true" : "false", IsWindowEnabled(owner) ? "true" : "false");
    if (SUCCEEDED(hr))
    {
        if (save)
        {
            if (SUCCEEDED(IFileDialog_GetResult(dialog, &item)))
            {
                IShellItem_GetDisplayName(item, SIGDN_FILESYSPATH, &path);
                text_json(path);
                CoTaskMemFree(path);
                IShellItem_Release(item);
                count = 1;
            }
        }
        else
        {
            IFileDialog_QueryInterface(dialog, &IID_IFileOpenDialog, (void **)&open);
            if (SUCCEEDED(IFileOpenDialog_GetResults(open, &results)))
            {
                if (closed_in_callback) stale_result = TRUE;
                IShellItemArray_GetCount(results, &count);
                for (i = 0; i < count; i++)
                {
                    IShellItemArray_GetItemAt(results, i, &item);
                    IShellItem_GetDisplayName(item, SIGDN_FILESYSPATH, &path);
                    if (i) putchar(',');
                    text_json(path);
                    CoTaskMemFree(path);
                    IShellItem_Release(item);
                }
                IShellItemArray_Release(results);
            }
            IFileOpenDialog_Release(open);
        }
    }
    printf("],\"observer_accepted\":%u,\"observer_types\":%u,\"overwrite_attempts\":%u,",
           observer_accepted, observer_types, overwrite_attempts);
    printf("\"count\":%lu,\"quit_code\":%u,\"stale_result\":%s,\"view_acquired\":%s,\"view_directory\":",
           count, quit_code,
           stale_result ? "true" : "false", view_acquired ? "true" : "false");
    text_json(view_directory);
    puts("}");
    if (observer_cookie) IFileDialog_Unadvise(dialog, observer_cookie);
    IFileDialog_Unadvise(dialog, cookie);
    IFileDialog_Release(dialog);
    DestroyWindow(owner);
    CoUninitialize();
    return 0;
}
