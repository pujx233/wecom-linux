#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>

int memfd_create(const char *name, unsigned int flags)
{
    static int (*original)(const char *, unsigned int);

    if (!strcmp(name, "wine-cef-image"))
    {
        errno = ENOMEM;
        return -1;
    }
    if (!original) original = dlsym(RTLD_NEXT, "memfd_create");
    return original(name, flags);
}

int posix_fallocate(int fd, off_t offset, off_t length)
{
    static int (*original)(int, off_t, off_t);
    struct stat info;

    if (!fstat(fd, &info) && !info.st_nlink && !(info.st_mode & 0222)) return ENOSPC;
    if (!original) original = dlsym(RTLD_NEXT, "posix_fallocate");
    return original(fd, offset, length);
}
