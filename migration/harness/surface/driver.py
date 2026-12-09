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
            shot:noisy* is captured but written to the system temp dir, not recorded
            (key names: a-z 0-9 left right up down home end pgup pgdn esc space enter tab delete f1-f12
            ctrl shift alt)

Outputs, all inside the cwd so that run-cases records them as files: out/shot-<NAME>.bmp (client
area), out/clip-<NAME>.bmp (CF_BITMAP of the clipboard), out/config.json (the file the application
left in %APPDATA%\\CactusViewer). stdout: one line per `title` step and the final exit code.
Exit code: the application's exit code; 97 it did not close by itself and was killed; 98 it did not
create a window; 96 usage error.
"""
import ctypes
import ctypes.wintypes as wt
import hashlib
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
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


def capture(h):
    """Client-area pixels as BGRA top-down (PrintWindow, so other windows never leak in)."""
    wr, cr = wt.RECT(), wt.RECT()
    user32.GetWindowRect(h, ctypes.byref(wr))
    pt = wt.POINT(0, 0)
    user32.ClientToScreen(h, ctypes.byref(pt))
    user32.GetClientRect(h, ctypes.byref(cr))
    ww, wh = wr.right - wr.left, wr.bottom - wr.top
    cw, ch = cr.right - cr.left, cr.bottom - cr.top
    ox, oy = pt.x - wr.left, pt.y - wr.top
    sdc = user32.GetDC(None)
    mdc = gdi32.CreateCompatibleDC(sdc)
    bmp = gdi32.CreateCompatibleBitmap(sdc, ww, wh)
    old = gdi32.SelectObject(mdc, bmp)
    user32.PrintWindow(h, mdc, 2)  # PW_RENDERFULLCONTENT
    gdi32.SelectObject(mdc, old)
    bi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), ww, -wh, 1, 32, 0)
    buf = ctypes.create_string_buffer(ww * wh * 4)
    gdi32.GetDIBits(mdc, bmp, 0, wh, buf, ctypes.byref(bi), 0)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mdc)
    user32.ReleaseDC(None, sdc)
    raw = buf.raw
    rows = [raw[(oy + y) * ww * 4 + ox * 4:(oy + y) * ww * 4 + (ox + cw) * 4] for y in range(ch)]
    return cw, ch, b"".join(rows)


def clipboard_bitmap():
    for _ in range(20):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return None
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
            return None
        hbm = user32.GetClipboardData(2)
        if not hbm:
            return None
        sdc = user32.GetDC(None)
        bi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), 0, 0, 1, 32, 0)
        gdi32.GetDIBits(sdc, hbm, 0, 0, None, ctypes.byref(bi), 0)
        w, h = bi.biWidth, abs(bi.biHeight)
        bi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0)
        buf = ctypes.create_string_buffer(w * h * 4)
        gdi32.GetDIBits(sdc, hbm, 0, h, buf, ctypes.byref(bi), 0)
        user32.ReleaseDC(None, sdc)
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
    """Move the real cursor (the application reads GetCursorPos) and tell the window about it."""
    pt = wt.POINT(x, y)
    user32.ClientToScreen(h, ctypes.byref(pt))
    user32.SetCursorPos(pt.x, pt.y)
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
    """Wait until three consecutive captures are identical (or `limit` seconds pass)."""
    end = time.time() + limit
    prev, same = None, 0
    while time.time() < end:
        d = hashlib.sha1(capture(h)[2]).digest()
        same = same + 1 if d == prev else 0
        prev = d
        if same >= 3:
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
    for _ in range(100):
        dlg = find_dialog(pid)
        if dlg:
            break
        time.sleep(0.1)
    if not dlg:
        print("no save dialog appeared")
        return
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
        if combos:
            combo = combos[0]
            user32.SendMessageW(combo, 0x014E, filter_index - 1, 0)  # CB_SETCURSEL
            cid = user32.GetDlgCtrlID(combo)
            user32.SendMessageW(user32.GetParent(combo), 0x111, (1 << 16) | (cid & 0xFFFF), combo)  # CBN_SELCHANGE
            time.sleep(0.5)
        else:
            print("no file type combo")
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
    clear_clipboard()
    user32.SetCursorPos(0, 0)  # the real cursor survives between runs; hovering the GUI bar at startup changes the saved config
    proc = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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
    settle(h)
    closed = False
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
            # shots named noisy* vary between runs of the C++ (animation, fullscreen, GPU): taken
            # and written outside the cwd, so they are not part of the recorded observation
            noisy = arg.startswith("noisy")
            base = (os.environ.get("CV_NOISY_DIR") or tempfile.gettempdir()) if noisy else out
            write(os.path.join(base, "shot-%s.bmp" % arg), bmp_bytes(w, ht, px))
            if noisy:
                print("shot %s: %dx%d (pixels not recorded)" % (arg, w, ht))
        elif op == "clip":
            time.sleep(0.5)
            c = clipboard_bitmap()
            if c is None:
                print("clip %s: no bitmap" % arg)
            else:
                write(os.path.join(out, "clip-%s.bmp" % arg), bmp_bytes(*c))
        elif op == "close":
            post(h, WM_CLOSE)
            closed = True
            break
        else:
            die("unknown step " + step)
    if not closed and proc.poll() is None:
        post(h, WM_CLOSE)
    try:
        code = proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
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
    sys.exit(main(sys.argv[1:]))
