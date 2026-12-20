#include <windows.h>
#include <commctrl.h>
#include <shobjidl.h>
#include <shlobj.h>
#include <stdio.h>
#include <wchar.h>

static IFileOpenDialog *dialog;
static const WCHAR *names;
static const WCHAR *place;
static WCHAR directory[MAX_PATH];
static UINT expected, failures, checks;
static HWND dialog_hwnd;
static const WCHAR *expected_names[2];

static void check(BOOL value, const char *name)
{
    ++checks;
    if (!value) { ++failures; printf("FAIL %s error=%lu\n", name, GetLastError()); }
}

static void query(void)
{
    IShellItemArray *items = NULL;
    IShellItem *item = NULL;
    DWORD count = 0;
    HRESULT hr = dialog->GetSelectedItems(&items);
    check(hr == S_OK && items, "GetSelectedItems");
    if (items)
    {
        check(items->GetCount(&count) == S_OK && count == expected, "selection count");
        for (DWORD i = 0; i < count; ++i)
        {
            WCHAR *path = NULL;
            items->GetItemAt(i, &item);
            check(item && item->GetDisplayName(SIGDN_FILESYSPATH, &path) == S_OK, "selection path");
            if (path)
            {
                WCHAR wanted[MAX_PATH];
                wsprintfW(wanted, L"%s\\%s", place ? place : directory, expected_names[i]);
                check(GetFileAttributesW(path) != INVALID_FILE_ATTRIBUTES, "existing file");
                check(!lstrcmpiW(path, wanted), "exact selected path");
            }
            CoTaskMemFree(path);
            if (item) item->Release();
        }
        items->Release();
    }
    item = NULL;
    check(dialog->GetCurrentSelection(&item) == S_OK && item, "GetCurrentSelection");
    if (item) item->Release();
}

static BOOL CALLBACK find_dialog(HWND hwnd, LPARAM)
{
    WCHAR cls[32];
    GetClassNameW(hwnd, cls, ARRAYSIZE(cls));
    if (!wcscmp(cls, L"#32770") && IsWindowVisible(hwnd)) dialog_hwnd = hwnd;
    return TRUE;
}

static BOOL CALLBACK select_place(HWND hwnd, LPARAM)
{
    WCHAR cls[32], text[MAX_PATH];
    if (!GetClassNameW(hwnd, cls, ARRAYSIZE(cls)) || wcscmp(cls, WC_TREEVIEWW)) return TRUE;

    TVITEMW item = {};
    item.mask = TVIF_TEXT;
    item.pszText = text;
    item.cchTextMax = ARRAYSIZE(text);
    for (item.hItem = TreeView_GetRoot(hwnd); item.hItem; item.hItem = TreeView_GetNextSibling(hwnd, item.hItem))
    {
        if (TreeView_GetItem(hwnd, &item) && !wcscmp(text, wcsrchr(place, L'\\') + 1))
        {
            check(TreeView_SelectItem(hwnd, item.hItem), "select XDG navigation root");
            return FALSE;
        }
    }
    return TRUE;
}

static void CALLBACK edit(HWND, UINT, UINT_PTR timer, DWORD)
{
    EnumThreadWindows(GetCurrentThreadId(), find_dialog, 0);
    if (!dialog_hwnd) return;
    KillTimer(NULL, timer);
    check(dialog_hwnd != NULL, "dialog created");
    if (!dialog_hwnd) { dialog->Close(E_ABORT); return; }
    if (place) EnumChildWindows(dialog_hwnd, select_place, 0);
    check(SetDlgItemTextW(dialog_hwnd, 0x480, names), "filename edit");
    query();
    PostMessageW(dialog_hwnd, WM_COMMAND, IDOK, 0);
}

static void check_place(int csidl, const WCHAR *wanted)
{
    PIDLIST_ABSOLUTE pidl = NULL;
    WCHAR path[MAX_PATH];

    check(SHGetSpecialFolderLocation(NULL, csidl, &pidl) == S_OK, "get shell place");
    if (!pidl) return;
    check(SHGetPathFromIDListW(pidl, path) && !lstrcmpiW(path, wanted), "shell place path");
    CoTaskMemFree(pidl);
}

int wmain(int argc, WCHAR **argv)
{
    if (argc != 6) return 2;
    setvbuf(stdout, NULL, _IONBF, 0);
    CoInitialize(NULL);
    check_place(CSIDL_PERSONAL, argv[2]);
    check_place(CSIDL_DESKTOP, argv[3]);
    lstrcpynW(directory, argv[1], ARRAYSIZE(directory));
    WCHAR absolute[MAX_PATH];
    wsprintfW(absolute, L"%s\\first.txt", directory);
    const WCHAR *cases[] = {L"first.txt", L"second file.txt", L"\"first.txt\" \"second file.txt\"",
                             absolute, L"中文 文件.txt", L"sub\\inner.txt"};
    for (UINT i = 0; i < ARRAYSIZE(cases); ++i)
    {
        IShellItem *folder = NULL;
        dialog = NULL;
        check(CoCreateInstance(CLSID_FileOpenDialog, NULL, CLSCTX_INPROC_SERVER,
                               IID_IFileOpenDialog, (void **)&dialog) == S_OK, "create");
        check(SHCreateItemFromParsingName(directory, NULL, IID_IShellItem, (void **)&folder) == S_OK,
              "initial folder");
        if (!folder) return 2;
        dialog->SetFolder(folder);
        folder->Release();
        dialog->SetOptions(FOS_FILEMUSTEXIST | FOS_ALLOWMULTISELECT);
        place = i < 2 ? argv[4 + i] : NULL;
        names = cases[i];
        expected = i == 2 ? 2 : 1;
        expected_names[0] = i == 1 ? L"second file.txt" : i == 4 ? L"中文 文件.txt" :
                            i == 5 ? L"sub\\inner.txt" : L"first.txt";
        expected_names[1] = L"second file.txt";
        dialog_hwnd = NULL;
        SetTimer(NULL, 0, 700, edit);
        check(dialog->Show(NULL) == S_OK, "Show");
        query();
        dialog->Release();
    }
    printf("checks=%u failures=%u\n", checks, failures);
    CoUninitialize();
    return !!failures;
}
