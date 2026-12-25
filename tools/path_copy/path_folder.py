"""エクスプローラーで何も選んでいないとき、開いているフォルダの場所を聞く。中身は見ない。"""
import contextlib
import ctypes
import uuid
from ctypes import wintypes

P, H = ctypes.c_void_p, wintypes.HWND
EXPLORER = "CabinetWClass"  # エクスプローラーのウィンドウ。デスクトップは含まない
TAB = "ShellTabWindowClass"
LISTS = ("DirectUIHWND", "SHELLDLL_DefView", "SysTreeView32")  # 文字を入力する欄ではないところ
SELECTED = 1
ONE_THREAD = 2  # ウィンドウの番号を聞くには、この形で始める必要がある

user = ctypes.WinDLL("user32")
ole = ctypes.WinDLL("ole32")
shell = ctypes.WinDLL("shell32")
user.GetForegroundWindow.restype = H
user.FindWindowExW.restype, user.FindWindowExW.argtypes = H, [H, H, wintypes.LPCWSTR, wintypes.LPCWSTR]
user.GetClassNameW.argtypes = [H, wintypes.LPWSTR, ctypes.c_int]
user.GetWindowThreadProcessId.argtypes = [H, P]
user.GetGUIThreadInfo.argtypes = [wintypes.DWORD, P]
ole.CoInitializeEx.argtypes = [P, wintypes.DWORD]
ole.CoCreateInstance.restype, ole.CoCreateInstance.argtypes = ctypes.HRESULT, [P, P, wintypes.DWORD, P, P]
ole.CoTaskMemFree.restype, ole.CoTaskMemFree.argtypes = None, [P]
shell.SHGetPathFromIDListEx.argtypes = [P, wintypes.LPWSTR, wintypes.DWORD, ctypes.c_int]


def _id(text):
    return ctypes.create_string_buffer(uuid.UUID(text).bytes_le, 16)


SHELL_WINDOWS = _id("9BA05972-F6A8-11CF-A442-00A0C90A8F39")
I_SHELL_WINDOWS = _id("85CB6900-4D95-11CF-960C-0080C7F4EE85")
I_SERVICES = _id("6D5140C1-7436-11CE-8034-00AA006009FA")
TOP_BROWSER = _id("4C96BE40-915C-11CF-99D3-00AA004AE837")
I_BROWSER = _id("000214E2-0000-0000-C000-000000000046")
I_FOLDER_VIEW = _id("CDE725B0-CCC9-4519-917E-325D72FAB4CE")
I_FOLDER = _id("1AC3D9F0-175C-11D1-95BE-00609797EA4F")


class _Variant(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_ushort), ("space", ctypes.c_ushort * 3), ("number", ctypes.c_longlong), ("rest", P)]


class _Focus(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("flags", wintypes.DWORD), ("active", H), ("focus", H), ("capture", H),
                ("menu", H), ("move", H), ("caret", H), ("place", wintypes.RECT)]


def _call(thing, number, *args):
    """thing の number 番目の働きを呼ぶ。失敗は OSError になる。"""
    table = ctypes.cast(ctypes.cast(thing, ctypes.POINTER(P))[0], ctypes.POINTER(P))
    ctypes.WINFUNCTYPE(ctypes.HRESULT, P, *[type(a) if isinstance(a, ctypes.Structure) else P for a in args])(table[number])(
        thing, *args)


@contextlib.contextmanager
def _got(thing, number, *args):
    """最後の引数で受け取る働きを呼び、使い終わったら返す。"""
    found = P()
    _call(thing, number, *args, ctypes.byref(found))
    if not found:
        raise OSError("受け取れない")
    try:
        yield found
    finally:
        _release(found)


def _release(thing):
    table = ctypes.cast(ctypes.cast(thing, ctypes.POINTER(P))[0], ctypes.POINTER(P))
    ctypes.WINFUNCTYPE(ctypes.c_ulong, P)(table[2])(thing)


def _class(window):
    name = ctypes.create_unicode_buffer(256)
    user.GetClassNameW(window, name, 256)
    return name.value


def in_front():
    """一番手前がエクスプローラーで、文字の入力中でなければ、そのウィンドウ。違えば None。"""
    window = user.GetForegroundWindow()
    if not window or _class(window) != EXPLORER:
        return None
    focus = _Focus(size=ctypes.sizeof(_Focus))
    if not user.GetGUIThreadInfo(user.GetWindowThreadProcessId(window, None), ctypes.byref(focus)):
        return None
    return window if focus.focus and _class(focus.focus) in LISTS else None


def opened(window):
    """window の今見えているタブで、何も選んでいなければ、開いているフォルダのパス。選んでいる、パスがないなどなら None。

    返事を待つので、裏のプログラムの窓とは別のスレッドで呼ぶ。
    """
    tab = user.FindWindowExW(window, None, TAB, None)  # 見えているタブが一番上にある
    if not tab or ole.CoInitializeEx(None, ONE_THREAD) < 0:
        return None
    try:
        return _opened(tab)
    except OSError:
        return None
    finally:
        ole.CoUninitialize()


def _opened(tab):
    windows, count = P(), ctypes.c_long()
    ole.CoCreateInstance(SHELL_WINDOWS, None, 4, I_SHELL_WINDOWS, ctypes.byref(windows))
    try:
        _call(windows, 7, ctypes.byref(count))
        for n in range(count.value):
            with contextlib.suppress(OSError):  # 閉じている途中のものなどは飛ばす
                with (_got(windows, 8, _Variant(kind=3, number=n)) as item, _got(item, 0, I_SERVICES) as services,
                      _got(services, 3, TOP_BROWSER, I_BROWSER) as browser):
                    at = H()
                    _call(browser, 3, ctypes.byref(at))
                    if at.value == tab:
                        return _folder(browser)
    finally:
        _release(windows)
    return None


def _folder(browser):
    with _got(browser, 15) as shown, _got(shown, 0, I_FOLDER_VIEW) as view:
        selected = ctypes.c_int()
        _call(view, 7, SELECTED, ctypes.byref(selected))
        if selected.value:
            return None
        with _got(view, 5, I_FOLDER) as folder, _got_list(folder) as place:
            path = ctypes.create_unicode_buffer(32768)
            return path.value if shell.SHGetPathFromIDListEx(place, path, len(path), 0) and path.value else None


@contextlib.contextmanager
def _got_list(folder):
    place = P()
    _call(folder, 5, ctypes.byref(place))
    try:
        yield place
    finally:
        ole.CoTaskMemFree(place)
