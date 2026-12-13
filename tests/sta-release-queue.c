/* Inject failures into the STA queue functions extracted from the patched combase source. */
#include <assert.h>
#include <stdio.h>
#include "wine/list.h"

struct apartment
{
    struct list proxies, deferred_proxies;
    int multi_threaded, being_destroyed, release_scheduled;
};

struct proxy_manager
{
    struct apartment *parent;
    struct list entry;
    int sorflags, freed;
};

static struct apartment apartment;
static int in_send, create_error, post_error, timer_error, posts, timers;
#define TRACE(...)
#define WARN(...)
#define EnterCriticalSection(cs)
#define LeaveCriticalSection(cs)
#define SORFP_NOLIFETIMEMGMT 1
#define ISMEX_SEND 1
#define ISMEX_REPLIED 8
#define TRUE 1
#define FALSE 0
#define FAILED(hr) ((hr) < 0)
#define com_get_current_apt() (&apartment)
#define InSendMessageEx(reserved) in_send
#define apartment_createwindowifneeded(apt) (create_error ? -1 : 0)
#define PostMessageW(...) (++posts, !post_error)
#define SetTimer(...) (timer_error ? 0 : ++timers)
#define KillTimer(...) (--timers)
#define CALLBACK
#define LRESULT long
#define HWND void *
#define UINT unsigned int
#define WPARAM unsigned long
#define LPARAM long
#define DM_EXECUTERPC 1
#define DM_HOSTOBJECT 2
#define DM_RELEASEPROXIES 3
#define WM_TIMER 0x113
#define rpc_execute_call(params)
#define DefWindowProcW(...) 0
#define apartment_hostobject(...) 0

static void proxy_manager_free(struct proxy_manager *proxy)
{
    assert(!proxy->freed && !in_send);
    proxy->freed = 1;
}

#include "sta-release.inc"

static void enqueue(struct proxy_manager *proxy)
{
    proxy->parent = &apartment;
    list_add_tail(&apartment.proxies, &proxy->entry);
    proxy_manager_destroy(proxy);
    assert(list_empty(&apartment.proxies) && !proxy->freed);
}

int main(void)
{
    struct proxy_manager proxies[6] = {0};
    int i;

    list_init(&apartment.proxies);
    list_init(&apartment.deferred_proxies);
    in_send = ISMEX_SEND;
    create_error = 1;
    enqueue(&proxies[0]);
    assert(!apartment.release_scheduled && !posts);
    create_error = 0;
    post_error = 1;
    enqueue(&proxies[1]);
    assert(!apartment.release_scheduled && posts == 1);
    post_error = 0;
    enqueue(&proxies[2]);
    assert(apartment.release_scheduled && posts == 2);
    timer_error = 1;
    apartment_wndproc(NULL, DM_RELEASEPROXIES, 0, 0);
    assert(!apartment.release_scheduled && !timers);
    timer_error = 0;
    enqueue(&proxies[3]);
    enqueue(&proxies[4]);
    assert(apartment.release_scheduled && posts == 3);
    apartment_wndproc(NULL, DM_RELEASEPROXIES, 0, 0);
    assert(timers == 1 && apartment.release_scheduled);
    in_send = 0;
    apartment_wndproc(NULL, WM_TIMER, DM_RELEASEPROXIES, 0);
    assert(!timers && !apartment.release_scheduled && list_empty(&apartment.deferred_proxies));
    for (i = 0; i < 5; i++) assert(proxies[i].freed);

    in_send = ISMEX_SEND;
    post_error = 1;
    enqueue(&proxies[5]);
    in_send = 0;
    apartment.being_destroyed = 1;
    apartment_release_deferred_proxies(&apartment);
    assert(proxies[5].freed && list_empty(&apartment.deferred_proxies));
    puts("PASS: STA window creation, PostMessageW and SetTimer failures, retry, shutdown");
    return 0;
}
