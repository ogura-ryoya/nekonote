"""マウスの近くに、短い文字を少しの間だけ出す。操作中の窓からは、手前の座を奪わない。"""
import ctypes
from ctypes import wintypes

BACK, TEXT = "#4f5561", "#eceef2"  # neko_look の EDGE と TEXT。裏で動く側を軽くするため、読み込まずに写している
FONT, SHOW = "Yu Gothic UI", 1200  # 出しておく時間（ミリ秒）
WM_PAINT, WM_TIMER = 0xF, 0x113

P, H, I, U = ctypes.c_void_p, wintypes.HWND, ctypes.c_int, wintypes.UINT
PROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, H, U, wintypes.WPARAM, wintypes.LPARAM)


class WindowClass(ctypes.Structure):
    _fields_ = [("style", U), ("proc", PROC), ("extra", I), ("extra2", I), ("module", P),
                ("icon", P), ("cursor", P), ("back", P), ("menu", wintypes.LPCWSTR), ("name", wintypes.LPCWSTR)]


class _Paint(ctypes.Structure):
    _fields_ = [("dc", P), ("erase", wintypes.BOOL), ("rect", wintypes.RECT), ("rest", ctypes.c_byte * 40)]


class _Monitor(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("all", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]


def _load(name, **functions):
    library = ctypes.WinDLL(name)
    for key, (result, *args) in functions.items():
        function = getattr(library, key)
        function.restype, function.argtypes = result, args
    return library


user = _load("user32", DefWindowProcW=(ctypes.c_ssize_t, H, U, wintypes.WPARAM, wintypes.LPARAM), RegisterClassW=(wintypes.ATOM, P),
             CreateWindowExW=(H, wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, I, I, I, I, H, P, P, P),
             BeginPaint=(P, H, P), EndPaint=(I, H, P), GetClientRect=(I, H, P), FillRect=(I, P, P, P),
             DrawTextW=(I, P, wintypes.LPCWSTR, I, P, U), GetDC=(P, H), ReleaseDC=(I, H, P), GetCursorPos=(I, P),
             MonitorFromPoint=(P, wintypes.POINT, wintypes.DWORD), GetMonitorInfoW=(I, P, P),
             SetWindowPos=(I, H, H, I, I, I, I, U), ShowWindow=(I, H, I), InvalidateRect=(I, H, P, I),
             SetTimer=(P, H, P, U, P), KillTimer=(I, H, P))
gdi = _load("gdi32", CreateSolidBrush=(P, wintypes.DWORD), SelectObject=(P, P, P), DeleteObject=(I, P), SetBkMode=(I, P, I),
            SetTextColor=(wintypes.DWORD, P, wintypes.DWORD),
            CreateFontW=(P, I, I, I, I, I, *[wintypes.DWORD] * 8, wintypes.LPCWSTR))


def use_real_pixels():
    """拡大率の違う画面でも、文字をくっきり出す。窓を作る前に呼ぶ。"""
    try:
        ctypes.WinDLL("user32").SetProcessDpiAwarenessContext(P(-4))
    except AttributeError:
        pass


def _color(text):
    return int(text[5:7] + text[3:5] + text[1:3], 16)


def place(cursor, size, area, gap):
    """マウスの右下に出す位置。画面からはみ出すときは、反対側に出す。"""
    x, y = cursor[0] + gap, cursor[1] + gap
    if x + size[0] > area[2]:
        x = cursor[0] - gap - size[0]
    if y + size[1] > area[3]:
        y = cursor[1] - gap - size[1]
    return max(area[0], x), max(area[1], y)


class Tip:
    def __init__(self, name, module):
        self.text, self.font = "", None
        self.proc = PROC(self._receive)  # 持っておかないと消えてしまう
        user.RegisterClassW(ctypes.byref(WindowClass(proc=self.proc, module=module, name=name)))
        # 手前に出す、マウスを通す、一覧に出さない、選ばれない
        self.window = user.CreateWindowExW(0x8 | 0x20 | 0x80 | 0x80000 | 0x8000000, name, "", 0x80000000, 0, 0, 0, 0, None, None, module, None)
        user.SetLayeredWindowAttributes(H(self.window), 0, 255, 2)
        try:
            ctypes.WinDLL("dwmapi").DwmSetWindowAttribute(H(self.window), 33, ctypes.byref(I(3)), 4)  # 角を丸くする
        except OSError:
            pass

    def _receive(self, window, message, w, l):
        if message == WM_TIMER:
            user.KillTimer(window, 1)
            user.ShowWindow(window, 0)
            return 0
        if message == WM_PAINT:
            self._paint(window)
            return 0
        return user.DefWindowProcW(window, message, w, l)

    def _paint(self, window):
        paint, box = _Paint(), wintypes.RECT()
        dc = user.BeginPaint(window, ctypes.byref(paint))
        user.GetClientRect(window, ctypes.byref(box))
        brush = gdi.CreateSolidBrush(_color(BACK))
        user.FillRect(dc, ctypes.byref(box), brush)
        gdi.DeleteObject(brush)
        before = gdi.SelectObject(dc, self.font)
        gdi.SetBkMode(dc, 1)
        gdi.SetTextColor(dc, _color(TEXT))
        user.DrawTextW(dc, self.text, -1, ctypes.byref(box), 0x1 | 0x4 | 0x20)  # 真ん中に 1 行で
        gdi.SelectObject(dc, before)
        user.EndPaint(window, ctypes.byref(paint))

    def show(self, text):
        self.text = text
        cursor, info = wintypes.POINT(), _Monitor(size=ctypes.sizeof(_Monitor))
        user.GetCursorPos(ctypes.byref(cursor))
        monitor = user.MonitorFromPoint(cursor, 2)
        user.GetMonitorInfoW(monitor, ctypes.byref(info))
        across, down = U(96), U(96)
        ctypes.WinDLL("shcore").GetDpiForMonitor(P(monitor), 0, ctypes.byref(across), ctypes.byref(down))
        zoom = across.value / 96
        if self.font:
            gdi.DeleteObject(self.font)
        self.font = gdi.CreateFontW(-round(14 * zoom), 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, FONT)
        box, dc = wintypes.RECT(), user.GetDC(self.window)
        before = gdi.SelectObject(dc, self.font)
        user.DrawTextW(dc, text, -1, ctypes.byref(box), 0x20 | 0x400)  # 大きさを測るだけ
        gdi.SelectObject(dc, before)
        user.ReleaseDC(self.window, dc)
        size = box.right + round(24 * zoom), box.bottom + round(12 * zoom)
        work = info.work
        x, y = place((cursor.x, cursor.y), size, (work.left, work.top, work.right, work.bottom), round(16 * zoom))
        user.SetWindowPos(self.window, H(-1), x, y, *size, 0x10 | 0x40)  # 選ばずに出す
        user.InvalidateRect(self.window, None, True)
        user.SetTimer(self.window, 1, SHOW, None)
