"""Scripted, deterministic driver for CactusViewer.exe (DQ-02 contractual outputs).

Run by `cpp2rust-tools run-cases --bin migration/harness/surface/driver.cmd`: the case's args are
the script, the case's cwd is a fresh directory, APPDATA and LOCALAPPDATA are already redirected
into a fresh temp tree by run-cases. DEBUG_MODE (0 release, 1 debug) in the environment selects the
row's binary, bin/CactusViewer.<row>.exe.

  driver.cmd [--stage SRC[:DST]]... [--mkdir DIR]... [--config SRC] [--open PATH]
             [--size WxH] [--steps "step;step;..."]

  --stage   copy a file or tree from migration/corpus/generated/ into the cwd (default DST = basename)
  --mkdir   create an (empty) directory in the cwd
  --config  copy migration/corpus/generated/<SRC> to %APPDATA%\\CactusViewer\\config.json before launch
  --open    argv[1] of the application (relative paths are made absolute in the cwd); none = no argument
  --size    set the client area to WxH before the first step (the application default is 700x800)
  --steps   wait:MS | settle | key:NAME[+NAME...] | hold:NAME:MS | wheel:N | move:X,Y | click:X,Y |
            rclick:X,Y | dclick:X,Y | drag:X1,Y1,X2,Y2 | shot:NAME | clip:NAME | title | focus | close |
            savedialog:0:PATH (answer the Save As dialog with PATH, default file type) | wins (debug dump)
            (key names: a-z 0-9 left right up down home end pgup pgdn esc space enter tab delete f1-f12
            ctrl shift alt)

The application is started suspended and cvhook.dll (cvhook.c, built by build_hook.cmd into bin/) is
loaded into it before it runs. Screenshots are the swap chain's back buffer read at Present (GDI and
DWM capture do not see DXGI content when the session has no input desktop), and the cursor the
application reads (GetCursorPos, WindowFromPoint) is a virtual one the driver moves, so a run does
not depend on the real cursor, on window focus or on what else is on the desktop.

Outputs, all inside the cwd so that run-cases records them as files: out/shot-<NAME>.bmp (back
buffer = client area), out/clip-<NAME>.bmp (CF_BITMAP of the clipboard; a missing or empty bitmap
fails the case); out/config.json (the file the application left in %APPDATA%\\CactusViewer); files the application saved. stdout: one line per
`title` step, clipboard formats, and the final exit code.
Exit code: the application's exit code; 97 it did not close by itself and was killed; 98 it did not
create a window; 96 usage error; 94 the harness could not observe a scripted output (hook not
loaded, screenshot not delivered or blank, Save As dialog absent).
"""
import ctypes
import ctypes.wintypes as wt
import hashlib
import mmap
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

LRESULT = ctypes.c_ssize_t
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.GetDC.restype = wt.HDC
user32.GetDC.argtypes = [wt.HWND]
user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
user32.PrintWindow.argtypes = [wt.HWND, wt.HDC, wt.UINT]
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.OpenClipboard.argtypes = [wt.HWND]
user32.GetClipboardData.restype = wt.HANDLE
user32.GetClipboardData.argtypes = [wt.UINT]
user32.IsClipboardFormatAvailable.argtypes = [wt.UINT]
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateCompatibleBitmap.restype = wt.HBITMAP
gdi32.CreateCompatibleBitmap.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int]
gdi32.SelectObject.restype = wt.HGDIOBJ
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wt.HDC]
gdi32.GetDIBits.argtypes = [wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, ctypes.c_void_p, ctypes.c_void_p, wt.UINT]

WM_KEYDOWN, WM_KEYUP, WM_CLOSE = 0x100, 0x101, 0x10
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_LBUTTONDBLCLK = 0x200, 0x201, 0x202, 0x203
WM_RBUTTONDOWN, WM_RBUTTONUP, WM_MOUSEWHEEL = 0x204, 0x205, 0x20A
FRAME = 0.07  # seconds; the application polls input once per frame

VK = {"left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "home": 0x24, "end": 0x23, "pgup": 0x21,
      "pgdn": 0x22, "esc": 0x1B, "space": 0x20, "enter": 0x0D, "tab": 0x09, "delete": 0x2E,
      "ctrl": 0x11, "shift": 0x10, "alt": 0x12}
for _i in range(1, 13):
    VK["f%d" % _i] = 0x6F + _i
for _c in "abcdefghijklmnopqrstuvwxyz0123456789":
    VK[_c] = ord(_c.upper())


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                ("biClrImportant", wt.DWORD)]


def die(msg, code=96):
    sys.stderr.write("driver: %s\n" % msg)
    if APP is not None and APP.poll() is None:
        APP.kill()
    sys.exit(code)


def repo_root():
    return os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))


def find_window(pid):
    found = []
    cb_t = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def cb(h, _):
        p = wt.DWORD()
        user32.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid and user32.IsWindowVisible(h):
            cls = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(h, cls, 64)
            if cls.value == "CactusViewer":
                found.append(h)
        return True

    user32.EnumWindows(cb_t(cb), 0)
    return found[0] if found else None


def title(h):
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(h, buf, 512)
    return buf.value


def bmp_bytes(w, h, bgra_topdown):
    # 32-bit BI_RGB bottom-up file; alpha forced to 255 so the bytes carry only what is visible
    stride = w * 4
    rows = [bgra_topdown[y * stride:(y + 1) * stride] for y in range(h)]
    pix = bytearray(b"".join(reversed(rows)))
    pix[3::4] = b"\xff" * (len(pix) // 4)
    hdr = struct.pack("<2sIHHI", b"BM", 54 + len(pix), 0, 0, 54)
    info = struct.pack("<IiiHHIIiiII", 40, w, h, 1, 32, 0, len(pix), 2835, 2835, 0, 0)
    return hdr + info + bytes(pix)


class Shared(ctypes.Structure):
    """Layout of struct Shared in cvhook.c (named mapping Local\\cvhook-<pid>)."""
    _fields_ = [("ready", ctypes.c_long), ("iat", ctypes.c_long), ("cx", ctypes.c_long), ("cy", ctypes.c_long),
                ("req", ctypes.c_long), ("done", ctypes.c_long), ("status", ctypes.c_long),
                ("presents", ctypes.c_long), ("path", ctypes.c_wchar * 1024)]


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [("cb", wt.DWORD), ("lpReserved", wt.LPWSTR), ("lpDesktop", wt.LPWSTR), ("lpTitle", wt.LPWSTR),
                ("dwX", wt.DWORD), ("dwY", wt.DWORD), ("dwXSize", wt.DWORD), ("dwYSize", wt.DWORD),
                ("dwXCountChars", wt.DWORD), ("dwYCountChars", wt.DWORD), ("dwFillAttribute", wt.DWORD),
                ("dwFlags", wt.DWORD), ("wShowWindow", wt.WORD), ("cbReserved2", wt.WORD),
                ("lpReserved2", ctypes.c_void_p), ("hStdInput", wt.HANDLE), ("hStdOutput", wt.HANDLE),
                ("hStdError", wt.HANDLE)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wt.HANDLE), ("hThread", wt.HANDLE), ("dwProcessId", wt.DWORD), ("dwThreadId", wt.DWORD)]


kernel32.CreateProcessW.argtypes = [wt.LPCWSTR, wt.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wt.BOOL, wt.DWORD,
                                    ctypes.c_void_p, wt.LPCWSTR, ctypes.POINTER(STARTUPINFOW),
                                    ctypes.POINTER(PROCESS_INFORMATION)]
kernel32.VirtualAllocEx.restype = ctypes.c_void_p
kernel32.VirtualAllocEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wt.DWORD, wt.DWORD]
kernel32.WriteProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p]
kernel32.GetModuleHandleW.restype = wt.HMODULE
kernel32.GetProcAddress.restype = ctypes.c_void_p
kernel32.GetProcAddress.argtypes = [wt.HMODULE, ctypes.c_char_p]
kernel32.QueueUserAPC.argtypes = [ctypes.c_void_p, wt.HANDLE, ctypes.c_void_p]
kernel32.ResumeThread.argtypes = [wt.HANDLE]
kernel32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
kernel32.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
kernel32.TerminateProcess.argtypes = [wt.HANDLE, wt.UINT]
kernel32.CloseHandle.argtypes = [wt.HANDLE]

APP = None
WM_NULL = 0x0000


class AppExited(Exception):
    """The application ended (e.g. crashed) while the driver waited on it: recorded, not a driver failure."""


class App:
    """The application, started suspended with cvhook.dll queued to load before its entry point."""

    def __init__(self, cmd, cwd, dll):
        si = STARTUPINFOW()
        si.cb = ctypes.sizeof(si)
        pi = PROCESS_INFORMATION()
        line = ctypes.create_unicode_buffer(subprocess.list2cmdline(cmd))
        if not kernel32.CreateProcessW(cmd[0], line, None, None, False, 0x4, None, cwd, ctypes.byref(si), ctypes.byref(pi)):
            die("CreateProcess failed (%d)" % ctypes.get_last_error(), 94)
        self.handle, self.pid, self.returncode = pi.hProcess, pi.dwProcessId, None
        self.map = mmap.mmap(-1, ctypes.sizeof(Shared), tagname="Local\\cvhook-%d" % self.pid)
        self.shared = Shared.from_buffer(self.map)
        self.shared.cx = self.shared.cy = -10000  # outside the window until the script moves it
        path = ctypes.create_unicode_buffer(dll)
        size = ctypes.sizeof(path)
        remote = kernel32.VirtualAllocEx(self.handle, None, size, 0x3000, 0x04)
        load = kernel32.GetProcAddress(kernel32.GetModuleHandleW("kernel32.dll"), b"LoadLibraryW")
        if not (remote and kernel32.WriteProcessMemory(self.handle, remote, path, size, None)
                and kernel32.QueueUserAPC(load, pi.hThread, remote)):
            err = ctypes.get_last_error()
            self.kill()
            die("could not queue cvhook.dll (%d)" % err, 94)
        kernel32.ResumeThread(pi.hThread)
        kernel32.CloseHandle(pi.hThread)

    def poll(self):
        if self.returncode is None and kernel32.WaitForSingleObject(self.handle, 0) == 0:
            c = wt.DWORD()
            kernel32.GetExitCodeProcess(self.handle, ctypes.byref(c))
            self.returncode = c.value
        return self.returncode

    def wait(self, timeout):
        if kernel32.WaitForSingleObject(self.handle, int(timeout * 1000)) != 0:
            raise subprocess.TimeoutExpired("app", timeout)
        return self.poll()

    def kill(self):
        kernel32.TerminateProcess(self.handle, 1)
        kernel32.WaitForSingleObject(self.handle, 10000)

    def wait_hooks(self, limit=20.0):
        end = time.time() + limit
        while time.time() < end and self.shared.ready == 0 and self.poll() is None:
            time.sleep(0.02)
        return self.shared.ready, self.shared.iat


def capture(h):
    """Client-area pixels as BGRA top-down: the back buffer the application presents next."""
    s = APP.shared
    tmp = os.path.join(tempfile.gettempdir(), "cvhook-%d.raw" % APP.pid)
    s.path = tmp
    s.req = s.req + 1
    end = time.time() + 10
    while s.done != s.req:
        if APP.poll() is not None:
            raise AppExited()
        if time.time() > end:
            die("screenshot not delivered (no Present; %d presents so far)" % s.presents, 94)
        post(h, WM_NULL)  # wakes the message wait, so the application renders and presents a frame
        time.sleep(0.03)
    if s.status < 0:
        die("screenshot failed: HRESULT 0x%08X" % (s.status & 0xFFFFFFFF), 94)
    with open(tmp, "rb") as f:
        data = f.read()
    os.remove(tmp)
    magic, w, ht, fmt = struct.unpack_from("<4sIII", data)
    px = bytearray(data[16:16 + w * ht * 4])
    if magic != b"CVHK" or len(px) != w * ht * 4:
        die("screenshot file malformed", 94)
    if fmt in (28, 29):  # R8G8B8A8: swap to BGRA
        px[0::4], px[2::4] = px[2::4], px[0::4]
    elif fmt not in (87, 91):  # B8G8R8A8
        die("screenshot format %d not supported" % fmt, 94)
    return w, ht, bytes(px)


class BITMAP(ctypes.Structure):
    _fields_ = [("bmType", wt.LONG), ("bmWidth", wt.LONG), ("bmHeight", wt.LONG), ("bmWidthBytes", wt.LONG),
                ("bmPlanes", wt.WORD), ("bmBitsPixel", wt.WORD), ("bmBits", ctypes.c_void_p)]


gdi32.GetObjectW.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p]


def clipboard_bitmap():
    """(w, h, BGRA top-down) of the clipboard's CF_BITMAP, or a text saying why there is none."""
    for _ in range(20):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return "clipboard could not be opened"
    try:
        fmts, f = [], 0
        user32.EnumClipboardFormats.argtypes = [wt.UINT]
        while True:
            f = user32.EnumClipboardFormats(f)
            if not f:
                break
            fmts.append(f)
        print("clipboard formats=%s" % fmts)
        if not user32.IsClipboardFormatAvailable(2):  # CF_BITMAP
            return "formats=%s; no CF_BITMAP" % fmts
        hbm = user32.GetClipboardData(2)
        bm = BITMAP()
        if not hbm or not gdi32.GetObjectW(hbm, ctypes.sizeof(bm), ctypes.byref(bm)):
            return "formats=%s; CF_BITMAP handle is not a valid bitmap" % fmts
        w, h = bm.bmWidth, abs(bm.bmHeight)
        sdc = user32.GetDC(None)
        bi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0)
        buf = ctypes.create_string_buffer(w * h * 4)
        n = gdi32.GetDIBits(sdc, hbm, 0, h, buf, ctypes.byref(bi), 0)
        user32.ReleaseDC(None, sdc)
        if n != h:
            return "formats=%s; CF_BITMAP %dx%d pixels not readable" % (fmts, w, h)
        return w, h, buf.raw
    finally:
        user32.CloseClipboard()


def clear_clipboard():
    if user32.OpenClipboard(None):
        user32.EmptyClipboard()
        user32.CloseClipboard()


def lp(x, y):
    return ((y & 0xFFFF) << 16) | (x & 0xFFFF)


def post(h, msg, w=0, l=0):
    user32.PostMessageW(h, msg, w, l)


def press(h, chord, hold=0.0):
    names = chord.lower().split("+")
    for n in names:
        if n not in VK:
            die("unknown key %r" % n)
    for n in names:
        post(h, WM_KEYDOWN, VK[n], 0)
        time.sleep(FRAME)
    time.sleep(hold)
    for n in reversed(names):
        post(h, WM_KEYUP, VK[n], 0)
        time.sleep(FRAME)
    time.sleep(FRAME)


def warp(h, x, y, flags=0):
    """Move the virtual cursor (the application reads GetCursorPos) and tell the window about it."""
    APP.shared.cx, APP.shared.cy = x, y  # client coordinates; cvhook converts them for GetCursorPos
    post(h, WM_MOUSEMOVE, flags, lp(x, y))


def mouse(h, kind, x, y):
    warp(h, x, y)
    time.sleep(FRAME * 2)
    down, up = (WM_RBUTTONDOWN, WM_RBUTTONUP) if kind == "rclick" else (WM_LBUTTONDOWN, WM_LBUTTONUP)
    post(h, down, 1 if down == WM_LBUTTONDOWN else 2, lp(x, y))
    time.sleep(FRAME)
    post(h, up, 0, lp(x, y))
    time.sleep(FRAME)
    if kind == "dclick":
        post(h, WM_LBUTTONDBLCLK, 1, lp(x, y))
        time.sleep(FRAME)
        post(h, up, 0, lp(x, y))
        time.sleep(FRAME)


def drag(h, x1, y1, x2, y2):
    warp(h, x1, y1)
    time.sleep(FRAME * 2)
    post(h, WM_LBUTTONDOWN, 1, lp(x1, y1))
    time.sleep(FRAME * 2)
    n = 8
    for i in range(1, n + 1):
        warp(h, x1 + (x2 - x1) * i // n, y1 + (y2 - y1) * i // n, 1)
        time.sleep(FRAME)
    post(h, WM_LBUTTONUP, 0, lp(x2, y2))
    time.sleep(FRAME * 2)


def settle(h, limit=10.0):
    """Wait until four consecutive captures are identical and 1.2 s have passed (or `limit` seconds pass).

    The minimum covers a slow image load in the debug build, whose empty frames are identical too.
    """
    start = time.time()
    end = start + limit
    prev, same = None, 0
    while time.time() < end:
        d = hashlib.sha1(capture(h)[2]).digest()
        same = same + 1 if d == prev else 0
        prev = d
        if same >= 4 and time.time() - start >= 1.2:
            return True
        time.sleep(0.15)
    return False


def find_dialog(pid):
    found = []
    cb_t = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def cb(h, _):
        p = wt.DWORD()
        user32.GetWindowThreadProcessId(h, ctypes.byref(p))
        cls = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(h, cls, 64)
        if p.value == pid and cls.value == "#32770" and user32.IsWindowVisible(h):
            found.append(h)
        return True

    user32.EnumWindows(cb_t(cb), 0)
    return found[0] if found else None


def first_edit(dlg):
    found = []
    cb_t = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def cb(c, _):
        cls = ctypes.create_unicode_buffer(32)
        user32.GetClassNameW(c, cls, 32)
        if cls.value == "Edit" and not found:
            found.append(c)
        return True

    user32.EnumChildWindows(dlg, cb_t(cb), 0)
    return found[0] if found else None


def answer_save_dialog(pid, path, filter_index):
    """Type `path` into the common save dialog and accept it (IDOK)."""
    user32.SendMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    dlg = None
    for _ in range(300):  # 30 s: under load the debug build takes longer than 10 s to show the dialog
        dlg = find_dialog(pid)
        if dlg or APP.poll() is not None:
            break
        time.sleep(0.1)
    if APP.poll() is not None:
        raise AppExited()
    if not dlg:
        die("no save dialog appeared", 94)
    time.sleep(0.8)
    edit = first_edit(dlg)
    edit_parent = user32.GetParent(edit) if edit else 0
    if filter_index:
        combos = []
        cb_t = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

        def cb(c, _):
            cls = ctypes.create_unicode_buffer(32)
            user32.GetClassNameW(c, cls, 32)
            if cls.value == "ComboBox" and user32.IsWindowVisible(c) and c != edit_parent:
                combos.append(c)
            return True

        user32.EnumChildWindows(dlg, cb_t(cb), 0)
        if not combos:
            die("no file type list in the save dialog", 94)
        # arrow keys on the focused list, so the list itself notifies the dialog of the new file type
        combo = combos[0]
        me = kernel32.GetCurrentThreadId()
        them = user32.GetWindowThreadProcessId(combo, None)
        user32.AttachThreadInput(me, them, True)
        user32.SetFocus(combo)
        for _ in range(16):
            cur = user32.SendMessageW(combo, 0x0147, 0, 0)  # CB_GETCURSEL
            if cur == filter_index - 1:
                break
            key = VK["down"] if cur < filter_index - 1 else VK["up"]
            user32.SendMessageW(combo, WM_KEYDOWN, key, 0)
            user32.SendMessageW(combo, WM_KEYUP, key, 0)
            time.sleep(0.2)
        user32.AttachThreadInput(me, them, False)
        if user32.SendMessageW(combo, 0x0147, 0, 0) != filter_index - 1:
            die("could not select file type %d in the save dialog" % filter_index, 94)
        time.sleep(0.5)
    if edit:
        buf = ctypes.create_unicode_buffer(path)
        user32.SendMessageW(edit, 0x000C, 0, ctypes.addressof(buf))  # WM_SETTEXT
    time.sleep(0.3)
    ok = user32.GetDlgItem(dlg, 1)
    if ok:
        user32.PostMessageW(ok, 0x00F5, 0, 0)  # BM_CLICK on &Save
    else:
        post(dlg, 0x111, 1, 0)  # WM_COMMAND IDOK
    for _ in range(100):
        if not find_dialog(pid):
            break
        time.sleep(0.1)
    time.sleep(0.5)


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def main(argv):
    stage, mkdirs, config, opn, size, steps = [], [], None, None, None, ""
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("--stage", "--mkdir", "--config", "--open", "--size", "--steps"):
            if i + 1 >= len(argv):
                die("missing value for " + a)
            v = argv[i + 1]
            i += 2
            if a == "--stage":
                stage.append(v)
            elif a == "--mkdir":
                mkdirs.append(v)
            elif a == "--config":
                config = v
            elif a == "--open":
                opn = v
            elif a == "--size":
                size = tuple(int(x) for x in v.lower().split("x"))
            else:
                steps = v
        else:
            die("unknown argument " + a)
    root = repo_root()
    gen = os.path.join(root, "migration", "corpus", "generated")
    cwd = os.getcwd()
    for s in stage:
        src, _, dst = s.partition(":")
        sp = os.path.join(gen, src.replace("/", os.sep))
        dp = os.path.join(cwd, (dst or os.path.basename(src)).replace("/", os.sep))
        if os.path.isdir(sp):
            shutil.copytree(sp, dp)
        elif os.path.isfile(sp):
            os.makedirs(os.path.dirname(dp), exist_ok=True)
            shutil.copyfile(sp, dp)
        else:
            die("no such corpus path " + src)
    for d in mkdirs:
        os.makedirs(os.path.join(cwd, d), exist_ok=True)
    cfg_dir = os.path.join(os.environ["APPDATA"], "CactusViewer")
    os.makedirs(cfg_dir, exist_ok=True)
    if config:
        shutil.copyfile(os.path.join(gen, config.replace("/", os.sep)), os.path.join(cfg_dir, "config.json"))

    row = "debug" if os.environ.get("DEBUG_MODE") == "1" else "release"
    exe = os.path.join(root, "bin", "CactusViewer.%s.exe" % row)
    if not os.path.isfile(exe):
        die("missing " + exe)
    cmd = [exe]
    if opn is not None:
        cmd.append(opn if os.path.isabs(opn) else os.path.join(cwd, opn.replace("/", os.sep)))
    out = os.path.join(cwd, "out")
    dll = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bin", "cvhook.dll")
    if not os.path.isfile(dll):
        die("missing %s (run migration\\harness\\surface\\build_hook.cmd)" % dll)
    clear_clipboard()
    global APP
    proc = APP = App(cmd, cwd, dll)
    ready, iat = proc.wait_hooks()
    if proc.poll() is None and (ready != 1 or iat != 3):
        die("cvhook not active (ready=%d, imports patched=%d)" % (ready, iat), 94)
    h = None
    end = time.time() + 20
    while time.time() < end and h is None and proc.poll() is None:
        h = find_window(proc.pid)
        time.sleep(0.1)
    if h is None:
        if proc.poll() is not None:
            print("no window; application exited with %d" % proc.returncode)
            return proc.returncode & 0xFF
        proc.kill()
        print("no window")
        return 98
    user32.ShowWindow(h, 5)
    user32.SetForegroundWindow(h)
    time.sleep(0.5)
    if size:
        wr, cr = wt.RECT(), wt.RECT()
        user32.GetWindowRect(h, ctypes.byref(wr))
        user32.GetClientRect(h, ctypes.byref(cr))
        nw = (wr.right - wr.left) - (cr.right - cr.left) + size[0]
        nh = (wr.bottom - wr.top) - (cr.bottom - cr.top) + size[1]
        user32.SetWindowPos(h, None, wr.left, wr.top, nw, nh, 0x14)  # NOZORDER | NOACTIVATE
        time.sleep(0.3)
    closed, step = False, "(startup)"
    try:
        settle(h)
        for step in [s.strip() for s in steps.split(";") if s.strip()]:
            op, _, arg = step.partition(":")
            if proc.poll() is not None:
                print("application exited during step %s" % step)
                break
            if op == "wait":
                time.sleep(int(arg) / 1000.0)
            elif op == "settle":
                print("settled=%s" % settle(h))
            elif op == "focus":
                user32.SetForegroundWindow(h)
            elif op == "key":
                press(h, arg)
            elif op == "hold":
                k, _, ms = arg.partition(":")
                press(h, k, int(ms) / 1000.0)
            elif op == "wheel":
                post(h, WM_MOUSEWHEEL, ((int(arg) * 120) << 16) & 0xFFFFFFFF, 0)
                time.sleep(FRAME * 2)
            elif op == "move":
                x, y = (int(v) for v in arg.split(","))
                warp(h, x, y)
                time.sleep(FRAME * 3)
            elif op in ("click", "rclick", "dclick"):
                x, y = (int(v) for v in arg.split(","))
                mouse(h, op, x, y)
            elif op == "drag":
                drag(h, *[int(v) for v in arg.split(",")])
            elif op == "wins":
                cbt = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

                def top(hh, _):
                    p = wt.DWORD()
                    user32.GetWindowThreadProcessId(hh, ctypes.byref(p))
                    if p.value == proc.pid and user32.IsWindowVisible(hh):
                        cl = ctypes.create_unicode_buffer(64)
                        user32.GetClassNameW(hh, cl, 64)
                        print("window %s %r" % (cl.value, title(hh)))
                        if cl.value == "#32770":
                            def kid(c, _):
                                k = ctypes.create_unicode_buffer(64)
                                user32.GetClassNameW(c, k, 64)
                                print("  child %s id=%d %r visible=%s" % (k.value, user32.GetDlgCtrlID(c), title(c), bool(user32.IsWindowVisible(c))))
                                return True
                            user32.EnumChildWindows(hh, cbt(kid), 0)
                    return True

                user32.EnumWindows(cbt(top), 0)
            elif op == "savedialog":  # savedialog:<file type index, 0 = dialog default>:<name>
                idx, _, name = arg.partition(":")
                p = name if os.path.isabs(name) else os.path.join(cwd, name.replace("/", os.sep))
                answer_save_dialog(proc.pid, p, int(idx))
            elif op == "title":
                print("title=%s" % title(h))
            elif op == "shot":
                settle(h)
                w, ht, px = capture(h)
                if len(set(px[i:i + 3] for i in range(0, len(px), 4))) < 2:
                    die("screenshot %s is one uniform colour" % arg, 94)
                write(os.path.join(out, "shot-%s.bmp" % arg), bmp_bytes(w, ht, px))
            elif op == "clip":
                time.sleep(0.5)
                c = clipboard_bitmap()
                if isinstance(c, str):
                    die("clipboard %s holds no readable bitmap: %s" % (arg, c), 94)
                if c[0] <= 0 or c[1] <= 0:
                    die("clipboard %s bitmap is %dx%d" % (arg, c[0], c[1]), 94)
                write(os.path.join(out, "clip-%s.bmp" % arg), bmp_bytes(*c))
            elif op == "close":
                post(h, WM_CLOSE)
                closed = True
                break
            else:
                die("unknown step " + step)
    except AppExited:
        print("application exited during step %s" % step)
    if not closed and proc.poll() is None:
        post(h, WM_CLOSE)
    try:
        code = proc.wait(timeout=90)  # the debug CRT needs ~25 s to end the process after a save dialog
    except subprocess.TimeoutExpired:
        proc.kill()
        print("application did not close; killed")
        return 97
    cfg = os.path.join(cfg_dir, "config.json")
    if os.path.isfile(cfg):
        os.makedirs(out, exist_ok=True)
        shutil.copyfile(cfg, os.path.join(out, "config.json"))
    ppm = os.path.join(cwd, "save.ppm")  # debug output of the application, not contractual (DQ-02)
    if os.path.isfile(ppm):
        os.remove(ppm)
    print("exit=%d" % (code & 0xFFFFFFFF))
    return code & 0xFF if 0 <= code < 256 else 95


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
