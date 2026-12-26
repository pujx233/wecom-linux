#include <windef.h>
#include <winbase.h>
#include <ntuser.h>
#include "ime-update.h"

_Static_assert(WM_WINE_DESTROYWINDOW == 0x80000000u, "Unexpected Wine internal message base");
_Static_assert(WM_WINE_IME_UPDATE == WM_IME_UPDATE_TEST, "WM_WINE_IME_UPDATE changed");
_Static_assert(NtUserImeDriverCall == IME_DRIVER_CALL_TEST, "NtUserImeDriverCall changed");
_Static_assert(WINE_IME_TO_ASCII_EX == 0, "Unexpected Wine IME call base");
_Static_assert(WINE_IME_POST_UPDATE == IME_POST_UPDATE_TEST, "WINE_IME_POST_UPDATE changed");
