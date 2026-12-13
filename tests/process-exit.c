/* Closing the owner's last job handle terminates its child inside the child's
 * TerminateProcess request. An independent observer must still receive replies. */
#include <windows.h>
#include <stdio.h>

static BOOL spawn(char *command, DWORD flags, PROCESS_INFORMATION *process)
{
    STARTUPINFOA startup = { .cb = sizeof(startup) };
    char path[MAX_PATH];
    DWORD length = GetModuleFileNameA(NULL, path, sizeof(path));

    return length && length < sizeof(path) &&
           CreateProcessA(path, command, NULL, NULL, TRUE, flags, NULL, NULL, &startup, process);
}

static int owner(void)
{
    HANDLE job = CreateJobObjectA(NULL, NULL), self = GetCurrentProcess(), handle;
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits = {0};
    PROCESS_INFORMATION child;
    char command[80];

    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    if (!job || !SetInformationJobObject(job, JobObjectExtendedLimitInformation, &limits, sizeof(limits)))
        return 2;
    if (!DuplicateHandle(self, self, self, &handle, PROCESS_TERMINATE, TRUE, 0)) return 3;
    snprintf(command, sizeof(command), "process-exit child %lu", (unsigned long)(ULONG_PTR)handle);
    if (!spawn(command, CREATE_SUSPENDED, &child)) return 4;
    if (!AssignProcessToJobObject(job, child.hProcess) || ResumeThread(child.hThread) == (DWORD)-1)
    {
        TerminateProcess(child.hProcess, 1);
        return 5;
    }
    /* Keep the sole job handle open until this process is terminated. */
    WaitForSingleObject(child.hProcess, 5000);
    return 6;
}

int main(int argc, char **argv)
{
    PROCESS_INFORMATION target;
    char command[] = "process-exit owner";
    DWORD result;

    if (argc == 3 && !strcmp(argv[1], "child"))
    {
        TerminateProcess((HANDLE)(ULONG_PTR)strtoul(argv[2], NULL, 10), 42);
        return 7;
    }
    if (argc == 2 && !strcmp(argv[1], "owner")) return owner();
    if (!spawn(command, 0, &target)) return 8;
    if (WaitForSingleObject(target.hProcess, 10000) != WAIT_OBJECT_0 ||
        !GetExitCodeProcess(target.hProcess, &result)) return 9;
    CloseHandle(target.hThread);
    CloseHandle(target.hProcess);
    printf("owner exit code %lu\n", result);
    return result == 42 ? 0 : 10;
}
