/* Surface-driver helper injected into the application under test (C++ or Rust build alike).
 *
 * The comparison host runs in a session without an input desktop (e.g. a disconnected remote
 * session): GDI and DWM capture (PrintWindow, BitBlt) do not see DXGI content there, and the real
 * cursor cannot be read or moved. This DLL makes both deterministic and independent of the session:
 *
 * - Screenshots: IDXGISwapChain::Present is hooked (vtable of the DXGI swap chain class). When the
 *   driver asks for a capture, the back buffer about to be presented is copied to a staging texture
 *   and written to the file the driver named: "CVHK", u32 width, u32 height, u32 DXGI format,
 *   then width*4 bytes per row, top-down.
 * - Cursor: the main module's imports of user32!GetCursorPos and user32!WindowFromPoint are
 *   patched. GetCursorPos returns the virtual cursor the driver sets, in client coordinates of the
 *   application's main window (so it does not depend on where the window was placed); WindowFromPoint returns the
 *   application's main window for a point inside it that another process' window would cover.
 *
 * Driver and DLL share the named mapping Local\cvhook-<pid> (struct Shared below). The driver
 * creates it before the process runs and loads the DLL with an APC on the suspended main thread.
 * Nothing here writes into the application's state: the capture only reads the back buffer.
 */
#define WIN32_LEAN_AND_MEAN
#define COBJMACROS
#define CINTERFACE
#include <windows.h>
#include <d3d11.h>
#include <dxgi.h>

#pragma comment(lib, "d3d11.lib")
#pragma comment(lib, "dxguid.lib")
#pragma comment(lib, "user32.lib")

typedef struct Shared {
    volatile LONG ready;      /* 1 hooks installed, -1 Present hook failed */
    volatile LONG iat;        /* bit 0 GetCursorPos patched, bit 1 WindowFromPoint patched */
    volatile LONG cx, cy;     /* virtual cursor, client coordinates of the main window */
    volatile LONG req, done;  /* capture request / completion sequence numbers */
    volatile LONG status;     /* HRESULT of the last capture */
    volatile LONG presents;   /* Present calls seen */
    WCHAR path[1024];         /* capture output file */
} Shared;

static Shared *S;
typedef HRESULT(STDMETHODCALLTYPE *PresentFn)(IDXGISwapChain *, UINT, UINT);
typedef BOOL(WINAPI *GetCursorPosFn)(LPPOINT);
typedef HWND(WINAPI *WindowFromPointFn)(POINT);
static PresentFn o_present;
static WindowFromPointFn o_window_from_point;

static HRESULT write_capture(IDXGISwapChain *sc) {
    ID3D11Texture2D *bb = NULL, *st = NULL;
    ID3D11Device *dev = NULL;
    ID3D11DeviceContext *ctx = NULL;
    D3D11_TEXTURE2D_DESC d;
    D3D11_MAPPED_SUBRESOURCE m;
    HANDLE f = INVALID_HANDLE_VALUE;
    HRESULT hr = IDXGISwapChain_GetBuffer(sc, 0, &IID_ID3D11Texture2D, (void **)&bb);
    if (FAILED(hr)) goto out;
    ID3D11Texture2D_GetDesc(bb, &d);
    ID3D11Texture2D_GetDevice(bb, &dev);
    ID3D11Device_GetImmediateContext(dev, &ctx);
    d.MipLevels = 1;
    d.ArraySize = 1;
    d.SampleDesc.Count = 1;
    d.SampleDesc.Quality = 0;
    d.Usage = D3D11_USAGE_STAGING;
    d.BindFlags = 0;
    d.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    d.MiscFlags = 0;
    hr = ID3D11Device_CreateTexture2D(dev, &d, NULL, &st);
    if (FAILED(hr)) goto out;
    ID3D11DeviceContext_CopyResource(ctx, (ID3D11Resource *)st, (ID3D11Resource *)bb);
    hr = ID3D11DeviceContext_Map(ctx, (ID3D11Resource *)st, 0, D3D11_MAP_READ, 0, &m);
    if (FAILED(hr)) goto out;
    f = CreateFileW(S->path, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (f == INVALID_HANDLE_VALUE) {
        hr = HRESULT_FROM_WIN32(GetLastError());
    } else {
        DWORD hdr[4] = {0x4B485643u /* "CVHK" */, d.Width, d.Height, (DWORD)d.Format}, n;
        UINT y;
        WriteFile(f, hdr, sizeof hdr, &n, NULL);
        for (y = 0; y < d.Height; y++)
            WriteFile(f, (BYTE *)m.pData + (SIZE_T)y * m.RowPitch, d.Width * 4, &n, NULL);
        CloseHandle(f);
    }
    ID3D11DeviceContext_Unmap(ctx, (ID3D11Resource *)st, 0);
out:
    if (st) ID3D11Texture2D_Release(st);
    if (ctx) ID3D11DeviceContext_Release(ctx);
    if (dev) ID3D11Device_Release(dev);
    if (bb) ID3D11Texture2D_Release(bb);
    return hr;
}

static HRESULT STDMETHODCALLTYPE hk_present(IDXGISwapChain *sc, UINT sync, UINT flags) {
    LONG req = S->req;
    InterlockedIncrement(&S->presents);
    if (req != S->done) {
        S->status = write_capture(sc);
        InterlockedExchange(&S->done, req);
    }
    return o_present(sc, sync, flags);
}

static HWND main_window(void) {
    HWND h = NULL;
    DWORD pid;
    while ((h = FindWindowExW(NULL, h, L"CactusViewer", NULL)) != NULL) {
        GetWindowThreadProcessId(h, &pid);
        if (pid == GetCurrentProcessId()) return h;
    }
    return NULL;
}

static BOOL WINAPI hk_get_cursor_pos(LPPOINT p) {
    HWND m = main_window();
    if (!p) {
        SetLastError(ERROR_INVALID_PARAMETER);
        return FALSE;
    }
    p->x = S->cx;
    p->y = S->cy;
    if (m) ClientToScreen(m, p);
    return TRUE;
}

static HWND WINAPI hk_window_from_point(POINT pt) {
    HWND h = o_window_from_point(pt), m = main_window();
    DWORD pid = 0;
    RECT r;
    if (h) GetWindowThreadProcessId(h, &pid);
    if (m && pid != GetCurrentProcessId() && GetWindowRect(m, &r) && PtInRect(&r, pt)) return m;
    return h;
}

static int patch_import(HMODULE mod, const char *dll, void *original, void *hook) {
    BYTE *base = (BYTE *)mod;
    IMAGE_NT_HEADERS *nt = (IMAGE_NT_HEADERS *)(base + ((IMAGE_DOS_HEADER *)base)->e_lfanew);
    IMAGE_DATA_DIRECTORY dir = nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT];
    IMAGE_IMPORT_DESCRIPTOR *imp;
    int patched = 0;
    if (!dir.VirtualAddress) return 0;
    for (imp = (IMAGE_IMPORT_DESCRIPTOR *)(base + dir.VirtualAddress); imp->Name; imp++) {
        IMAGE_THUNK_DATA *t;
        if (lstrcmpiA((char *)(base + imp->Name), dll) != 0) continue;
        for (t = (IMAGE_THUNK_DATA *)(base + imp->FirstThunk); t->u1.Function; t++) {
            if ((void *)t->u1.Function == original) {
                DWORD old;
                VirtualProtect(&t->u1.Function, sizeof(void *), PAGE_READWRITE, &old);
                t->u1.Function = (ULONG_PTR)hook;
                VirtualProtect(&t->u1.Function, sizeof(void *), old, &old);
                patched = 1;
            }
        }
    }
    return patched;
}

static LRESULT CALLBACK dummy_proc(HWND h, UINT m, WPARAM w, LPARAM l) { return DefWindowProcW(h, m, w, l); }

static DWORD WINAPI hook_present(LPVOID unused) {
    WNDCLASSW wc = {0};
    DXGI_SWAP_CHAIN_DESC sd = {0};
    IDXGISwapChain *sc = NULL;
    ID3D11Device *dev = NULL;
    ID3D11DeviceContext *ctx = NULL;
    HWND w;
    HRESULT hr;
    (void)unused;
    wc.lpfnWndProc = dummy_proc;
    wc.hInstance = GetModuleHandleW(NULL);
    wc.lpszClassName = L"cvhook-dummy";
    RegisterClassW(&wc);
    w = CreateWindowExW(0, wc.lpszClassName, L"", WS_OVERLAPPED, 0, 0, 16, 16, NULL, NULL, wc.hInstance, NULL);
    sd.BufferCount = 1;
    sd.BufferDesc.Width = 16;
    sd.BufferDesc.Height = 16;
    sd.BufferDesc.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
    sd.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
    sd.OutputWindow = w;
    sd.SampleDesc.Count = 1;
    sd.Windowed = TRUE;
    sd.SwapEffect = DXGI_SWAP_EFFECT_DISCARD;
    hr = D3D11CreateDeviceAndSwapChain(NULL, D3D_DRIVER_TYPE_HARDWARE, NULL, 0, NULL, 0, D3D11_SDK_VERSION, &sd, &sc, &dev, NULL, &ctx);
    if (FAILED(hr))
        hr = D3D11CreateDeviceAndSwapChain(NULL, D3D_DRIVER_TYPE_WARP, NULL, 0, NULL, 0, D3D11_SDK_VERSION, &sd, &sc, &dev, NULL, &ctx);
    if (SUCCEEDED(hr)) {
        void **vt = *(void ***)sc;
        DWORD old;
        o_present = (PresentFn)vt[8];
        VirtualProtect(&vt[8], sizeof(void *), PAGE_READWRITE, &old);
        vt[8] = (void *)hk_present;
        VirtualProtect(&vt[8], sizeof(void *), old, &old);
        IDXGISwapChain_Release(sc);
        ID3D11DeviceContext_Release(ctx);
        ID3D11Device_Release(dev);
    }
    if (w) DestroyWindow(w);
    UnregisterClassW(wc.lpszClassName, wc.hInstance);
    InterlockedExchange(&S->ready, SUCCEEDED(hr) ? 1 : -1);
    return 0;
}

BOOL WINAPI DllMain(HINSTANCE inst, DWORD reason, LPVOID reserved) {
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        WCHAR name[64];
        HANDLE map, th;
        HMODULE u32 = GetModuleHandleW(L"user32.dll");
        HMODULE exe = GetModuleHandleW(NULL);
        LONG iat = 0;
        DisableThreadLibraryCalls(inst);
        wsprintfW(name, L"Local\\cvhook-%lu", GetCurrentProcessId());
        map = CreateFileMappingW(INVALID_HANDLE_VALUE, NULL, PAGE_READWRITE, 0, sizeof(Shared), name);
        if (!map) return FALSE;
        S = (Shared *)MapViewOfFile(map, FILE_MAP_ALL_ACCESS, 0, 0, sizeof(Shared));
        if (!S) return FALSE;
        o_window_from_point = (WindowFromPointFn)GetProcAddress(u32, "WindowFromPoint");
        if (patch_import(exe, "user32.dll", (void *)GetProcAddress(u32, "GetCursorPos"), (void *)hk_get_cursor_pos)) iat |= 1;
        if (patch_import(exe, "user32.dll", (void *)o_window_from_point, (void *)hk_window_from_point)) iat |= 2;
        S->iat = iat;
        th = CreateThread(NULL, 0, hook_present, NULL, 0, NULL);
        if (th) CloseHandle(th);
    }
    return TRUE;
}
