"""Windows にだけある機能：タスクバー、画面の範囲、窓の位置、二重起動の防止。"""
import contextlib
import ctypes
import hashlib
import os
import subprocess
import sys
import uuid
from ctypes import wintypes

APP_ID = "Nekonote.Nekonote"
NAME = "猫の手"
HERE = os.path.dirname(os.path.abspath(__file__))
ICON = os.path.join(HERE, "nekonote.ico")
SCRIPT = os.path.join(HERE, "nekonote.pyw")
COMMAND, ICON_PLACE, DISPLAY_NAME, ID = 2, 3, 4, 5  # 窓に付ける項目の番号

_I_STORE = "886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"


class _Guid(ctypes.Structure):
    _fields_ = [("data", ctypes.c_ubyte * 16)]

    def __init__(self, text):
        super().__init__((ctypes.c_ubyte * 16)(*uuid.UUID(text).bytes_le))


class _Key(ctypes.Structure):
    _fields_ = [("group", _Guid), ("number", wintypes.DWORD)]

    def __init__(self, number):
        super().__init__(_Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), number)


class _Value(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ushort), ("reserved", ctypes.c_ushort * 3),
                ("text", ctypes.c_wchar_p), ("rest", ctypes.c_void_p)]


def _call(obj, number, *args, result=ctypes.HRESULT):
    """COM の number 番目の機能を呼ぶ。失敗すると OSError になる。"""
    table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(result, ctypes.c_void_p, *(type(a) for a in args))(table[number])(obj, *args)


def _release(obj):
    if obj:
        _call(obj, 2, result=ctypes.c_ulong)


def _ref(x):
    return ctypes.cast(ctypes.pointer(x), ctypes.c_void_p)


def _set(store, values):
    for number, text in values:
        _call(store, 6, _ref(_Key(number)), _ref(_Value(31, text=text)))
    _call(store, 7)


def python_path():
    """黒い画面の出ない Python。"""
    path = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return path if os.path.isfile(path) else sys.executable


def name_process():
    """Python ではなく猫の手として、タスクバーに出す。窓を作る前に呼ぶ。"""
    try:
        ctypes.OleDLL("shell32").SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(APP_ID))
    except (AttributeError, OSError):
        pass


def name_window(handle):
    """開いている窓をそのままタスクバーに固定しても、次から猫の手が開くようにする。"""
    store = ctypes.c_void_p()
    try:
        ctypes.OleDLL("shell32").SHGetPropertyStoreForWindow(
            wintypes.HWND(handle), _ref(_Guid(_I_STORE)), _ref(store))
        _set(store, [(COMMAND, subprocess.list2cmdline([python_path(), SCRIPT])), (DISPLAY_NAME, NAME),
                     (ICON_PLACE, ICON + ",0"), (ID, APP_ID)])
    except (AttributeError, OSError):
        pass
    finally:
        _release(store)


class _Monitor(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("whole", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]


def work_areas():
    """タスクバーを除いた画面の範囲 (左, 上, 右, 下) の一覧。最初がメインの画面。"""
    user, found = ctypes.WinDLL("user32"), []
    kind = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HANDLE, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    user.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Monitor)]
    user.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.c_void_p, kind, wintypes.LPARAM]

    def add(handle, *_):
        info = _Monitor(size=ctypes.sizeof(_Monitor))
        if user.GetMonitorInfoW(handle, ctypes.byref(info)):
            r = info.work
            found.append((not info.flags & 1, (r.left, r.top, r.right, r.bottom)))
        return True

    user.EnumDisplayMonitors(None, None, kind(add), 0)
    return [area for _, area in sorted(found)]


def frame_size():
    """窓の枠の分の (幅, 高さ, 見えない縁の太さ)。"""
    get = ctypes.WinDLL("user32").GetSystemMetrics
    edge = get(32) + get(92)
    return edge * 2, edge * 2 + get(4), edge


def window_box(handle):
    """窓の (左, 上, 幅, 高さ)。枠も含む。"""
    r = wintypes.RECT()
    ctypes.WinDLL("user32").GetWindowRect(wintypes.HWND(handle), ctypes.byref(r))
    return r.left, r.top, r.right - r.left, r.bottom - r.top


class _Message(ctypes.Structure):
    _fields_ = [("more", ctypes.c_ssize_t), ("on", ctypes.c_size_t), ("number", wintypes.UINT), ("handle", ctypes.c_size_t)]


@contextlib.contextmanager
def move_dialog(place):
    """この中で開く、ファイルを選ぶ窓を、表示される直前に動かす。

    place((幅, 高さ)) は (左, 上, 幅, 高さ) を返す。動かせなくても、窓はいつもどおり開く。
    """
    user = ctypes.WinDLL("user32")
    kind = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, ctypes.c_size_t, ctypes.c_ssize_t)
    user.SetWindowsHookExW.argtypes = [ctypes.c_int, kind, wintypes.HINSTANCE, wintypes.DWORD]
    user.SetWindowsHookExW.restype = wintypes.HANDLE
    user.CallNextHookEx.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_size_t, ctypes.c_ssize_t]
    user.CallNextHookEx.restype = ctypes.c_ssize_t
    user.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]
    hooks = []

    def stop():
        while hooks:
            user.UnhookWindowsHookEx(hooks.pop())

    def called(code, same, pointer):
        try:
            m = ctypes.cast(pointer, ctypes.POINTER(_Message)).contents
            if hooks and code == 0 and m.number == 0x18 and m.on:  # 窓が見える直前（位置を決めるのは Windows が先に済ませている）
                handle, name = wintypes.HWND(m.handle), ctypes.create_unicode_buffer(16)
                user.GetClassNameW(handle, name, 16)
                if name.value == "#32770" and not user.GetWindowLongW(handle, -16) & 0x40000000:  # 中の部品は除く
                    stop()
                    now = window_box(m.handle)[2:]
                    x, y, *size = place(now)
                    user.SetWindowPos(handle, None, x, y, *size, 0x15 if tuple(size) == now else 0x14)
        except Exception:  # 位置を決められないだけなので、そのまま開く
            pass
        return user.CallNextHookEx(None, code, same, pointer)

    call = kind(called)
    hook = user.SetWindowsHookExW(4, call, None, ctypes.WinDLL("kernel32").GetCurrentThreadId())
    if hook:
        hooks.append(hook)
    try:
        yield
    finally:
        stop()


def dark_title(handle, back, text):
    """窓の上の帯の色を変える。古い Windows では変わらないだけで、そのまま使える。"""
    try:
        dwm = ctypes.WinDLL("dwmapi")
        for number, value in ((20, 1), *((n, int(c[5:7] + c[3:5] + c[1:3], 16)) for n, c in ((35, back), (36, text)))):
            dwm.DwmSetWindowAttribute(wintypes.HWND(handle), number, ctypes.byref(ctypes.c_int(value)), 4)
    except (AttributeError, OSError):
        pass


def only_one(key):
    """最初の 1 つなら、終わるまで持っておくものを返す。もう開いていれば None。"""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = wintypes.HANDLE
    name = "Nekonote-" + hashlib.sha256(os.path.normcase(key).encode()).hexdigest()[:16]
    handle = kernel.CreateMutexW(None, False, name)
    if handle and ctypes.get_last_error() == 183:
        kernel.CloseHandle(wintypes.HANDLE(handle))
        return None
    return handle or True


def bring_front():
    """もう開いている猫の手を、手前に出す。"""
    user = ctypes.WinDLL("user32")
    user.FindWindowW.restype = wintypes.HWND
    handle = wintypes.HWND(user.FindWindowW("TkTopLevel", NAME))
    if handle:
        if user.IsIconic(handle):
            user.ShowWindow(handle, 9)
        user.SetForegroundWindow(handle)


def next_frame():
    """画面が次に更新されるまで待つ。直後に描けば、描いている途中が画面に出にくい。"""
    try:
        ctypes.windll.dwmapi.DwmFlush()
    except (AttributeError, OSError):
        pass


@contextlib.contextmanager
def still(handle, inside):
    """中の処理が終わるまで、窓（handle）の見た目を今のまま止める。描き直しの途中を見せず、終わったら一度に切り替える。

    今の見た目を写した絵を窓の真上に重ね、中身（inside）を描かないようにして渡す。配置を変え終えたら、受け取った関数を
    呼ぶと中身を描き直せる。絵が画面に出るまで少しかかるので、その間に見えてしまわないように、描くのも止めておく。
    絵を重ねられないときは、何も止めずに処理を続ける。
    """
    cover, user = None, ctypes.windll.user32
    try:
        cover = _cover(handle)
    except (AttributeError, OSError):
        pass
    stopped = [bool(cover)]

    def draw():
        if stopped[0]:
            stopped[0] = False
            user.SendMessageW(wintypes.HWND(inside), 0x000B, 1, 0)
            user.RedrawWindow(wintypes.HWND(inside), None, None, 0x0085)  # 中の部品も含めて描き直す

    if cover:
        user.SendMessageW(wintypes.HWND(inside), 0x000B, 0, 0)
    try:
        yield draw
    finally:
        draw()
        if cover:
            window, bitmap = cover
            ctypes.windll.dwmapi.DwmFlush()  # 下の窓を描き終えてから、絵を外す
            user.DestroyWindow(wintypes.HWND(window))
            ctypes.windll.gdi32.DeleteObject(wintypes.HANDLE(bitmap))


def _cover(handle):
    """窓の中身を写した絵を真上に出し、(絵の窓, 絵) を返す。出せなければ None。"""
    user, gdi, handle = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32"), wintypes.HWND(handle)
    for f in (user.GetDCEx, user.CreateWindowExW, gdi.CreateCompatibleDC, gdi.CreateCompatibleBitmap, gdi.SelectObject):
        f.restype = ctypes.c_void_p
    box, corner = wintypes.RECT(), wintypes.POINT()
    if user.IsIconic(handle) or not user.IsWindowVisible(handle) or not user.GetClientRect(handle, ctypes.byref(box)):
        return None
    user.ClientToScreen(handle, ctypes.byref(corner))
    size = box.right, box.bottom
    screen = ctypes.c_void_p(user.GetDCEx(handle, None, 2))  # 窓の中身から写す。画面から写すと、次の表示まで待たされる
    memory = ctypes.c_void_p(gdi.CreateCompatibleDC(screen))
    bitmap = ctypes.c_void_p(gdi.CreateCompatibleBitmap(screen, *size))
    old = ctypes.c_void_p(gdi.SelectObject(memory, bitmap))
    copied = gdi.BitBlt(memory, 0, 0, *size, screen, 0, 0, 0x00CC0020)
    gdi.SelectObject(memory, old)
    gdi.DeleteDC(memory)
    user.ReleaseDC(handle, screen)
    window = copied and user.CreateWindowExW(
        0x08000080, "STATIC", None, 0x8800000E,  # 操作を受け取らず、タスクバーにも出ない、絵だけの窓
        corner.x, corner.y, *size, handle, None, None, None)
    if not window:
        gdi.DeleteObject(bitmap)
        return None
    window, on = ctypes.c_void_p(window), ctypes.c_int(1)
    ctypes.windll.dwmapi.DwmSetWindowAttribute(window, 3, ctypes.byref(on), 4)  # 出し入れの動きを付けない
    ctypes.windll.dwmapi.DwmSetWindowAttribute(window, 13, ctypes.byref(on), 4)  # 絵が入るまで見せない
    user.SendMessageW(window, 0x0172, 0, bitmap)
    user.ShowWindow(window, 4)
    user.UpdateWindow(window)
    ctypes.windll.dwmapi.DwmSetWindowAttribute(window, 13, ctypes.byref(ctypes.c_int(0)), 4)
    return window.value, bitmap.value


def glyph(code, size):
    """Windows に入っているアイコン用の文字を、(幅, 高さ, 濃さの並び) で返す。使えなければ None。"""
    try:
        user, gdi, P = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32"), ctypes.c_void_p
    except (AttributeError, OSError):
        return None
    for f in (gdi.CreateCompatibleDC, gdi.CreateFontW, gdi.CreateDIBSection, gdi.SelectObject):
        f.restype = P

    class Head(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("width", wintypes.LONG), ("height", wintypes.LONG), ("planes", wintypes.WORD),
                    ("bits", wintypes.WORD), ("rest", wintypes.DWORD * 6), ("colors", wintypes.DWORD * 3)]

    head, bits = Head(40, size, -size, 1, 32), P()
    memory = P(gdi.CreateCompatibleDC(None))
    bitmap = P(gdi.CreateDIBSection(memory, ctypes.byref(head), 0, ctypes.byref(bits), None, 0))
    first, out = P(gdi.SelectObject(memory, bitmap)), None
    gdi.SetTextColor(memory, 0xFFFFFF)
    gdi.SetBkMode(memory, 1)
    for name in ("Segoe Fluent Icons", "Segoe MDL2 Assets"):  # Windows 11 と 10
        font = P(gdi.CreateFontW(-size, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, name))
        old, real = P(gdi.SelectObject(memory, font)), ctypes.create_unicode_buffer(64)
        gdi.GetTextFaceW(memory, 64, real)
        if real.value == name:  # ないときは、別の文字に置き換えられている
            box = wintypes.RECT(0, 0, size, size)
            user.DrawTextW(memory, chr(code), 1, ctypes.byref(box), 0x25)
            gdi.GdiFlush()
            out = size, size, ctypes.string_at(bits, size * size * 4)[::4]
        gdi.SelectObject(memory, old)
        gdi.DeleteObject(font)
        if out:
            break
    gdi.SelectObject(memory, first)
    gdi.DeleteObject(bitmap)
    gdi.DeleteDC(memory)
    return out
