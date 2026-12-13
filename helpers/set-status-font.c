#include <windows.h>

void mainCRTStartup(void)
{
    static NONCLIENTMETRICSW metrics = {.cbSize = sizeof(metrics)};
    static const char success[] = "StatusFont set to Source Han Sans CN. Restart WeCom to apply.\n";
    static const char failure[] = "Unable to set StatusFont.\n";
    DWORD written;
    BOOL ok;

    ok = SystemParametersInfoW(SPI_GETNONCLIENTMETRICS, sizeof(metrics), &metrics, 0);
    if (ok) {
        lstrcpyW(metrics.lfStatusFont.lfFaceName, L"Source Han Sans CN");
        metrics.lfStatusFont.lfCharSet = DEFAULT_CHARSET;
        ok = SystemParametersInfoW(SPI_SETNONCLIENTMETRICS, sizeof(metrics), &metrics,
                                   SPIF_UPDATEINIFILE | SPIF_SENDCHANGE);
    }
    WriteFile(GetStdHandle(ok ? STD_OUTPUT_HANDLE : STD_ERROR_HANDLE),
              ok ? success : failure,
              ok ? sizeof(success) - 1 : sizeof(failure) - 1, &written, NULL);
    ExitProcess(ok ? 0 : 1);
}
