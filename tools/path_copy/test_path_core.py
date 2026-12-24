"""python -m unittest で実行する。"""
import unittest

import path_core as core


def mark(paths):
    """名前が「フ」で始まるものをフォルダ、「？」で始まるものをわからないものとして、印を付ける。"""
    return [p + {"フ": "\\", "？": "?"}.get(p.rsplit("\\", 1)[1][:1], "") for p in paths]


def tidy(text):
    collector = core.Collector()
    collector.mark = mark
    paths = collector.copied(text, False, 0)
    return None if paths is None else core.arrange(paths)


def quoted(*paths):
    return "\r\n".join(f'"{p}"' for p in paths)


class Test(unittest.TestCase):
    def check(self, paths, *lines):
        self.assertEqual(tidy(quoted(*paths)), "\r\n".join(lines))

    def test_one(self):
        self.check([r"C:\仮\資料\一覧 表.xlsx"], "C:\\仮\\資料\\", "・一覧 表.xlsx")
        self.check([r"C:\a.txt"], "C:\\", "・a.txt")
        self.check([r"C:\仮\フ"], "C:\\仮\\フ\\")
        self.check([r"C:\仮\？"], r"C:\仮\？")  # わからなければ、フォルダともファイルとも決めない
        self.check(["C:\\"], "C:\\")

    def test_folder_first(self):
        """どの階層でも、フォルダを先に並べること。"""
        self.check([r"C:\仮\一覧.xlsx", r"C:\仮\議事録.docx", r"C:\仮\写真\外観.png", r"C:\仮\フ", r"C:\仮\写真\フ2", r"C:\仮\フ\1.txt"],
                   "C:\\仮\\", "・フ\\", r"・フ\1.txt", "・写真\\フ2\\", r"・写真\外観.png", "・一覧.xlsx", "・議事録.docx")

    def test_unknown(self):
        """わからないものが混ざったら、名前だけの順にすること。ほかのドライブには影響しないこと。"""
        self.check([r"C:\仮\フ", r"C:\仮\a", r"C:\仮\？", r"D:\フ", r"D:\a"], "C:\\仮\\", "・？", "・a", "・フ\\", "", "D:\\", "・フ\\", "・a")

    def test_folder_and_inside(self):
        self.check([r"C:\仮\フ", r"C:\仮\フ\見積.xlsx"], "C:\\仮\\", "・フ\\", r"・フ\見積.xlsx")

    def test_similar_names(self):
        """名前の途中までが同じでも、フォルダの区切りで分けること。"""
        self.check([r"C:\仮\資料1\a.txt", r"C:\仮\資料2\a.txt"], "C:\\仮\\", r"・資料1\a.txt", r"・資料2\a.txt")

    def test_drive_root(self):
        self.check([r"C:\a.txt", r"C:\b.txt"], "C:\\", "・a.txt", "・b.txt")

    def test_groups(self):
        """ドライブごとにまとめ、「・」のあるまとまりの前後だけを空けること。選んだ順は関係ないこと。"""
        a, b, c, d, e = r"C:\仮\資料\見積.xlsx", r"C:\仮\写真\外観.png", r"D:\仮\議事録.docx", r"E:\仮\フ1", r"F:\フ2"
        first, second, last = ["C:\\仮\\", r"・資料\見積.xlsx", r"・写真\外観.png"], ["D:\\仮\\", "・議事録.docx"], ["E:\\仮\\フ1\\", "F:\\フ2\\"]
        self.check([e, c, b, d, a], *first, "", *second, "", *last)
        self.assertEqual(core.arrange([*mark([d, e]), a, b]), "\r\n".join([*last, "", *first]))
        self.check(["C:\\", "D:\\"], "C:\\", "D:\\")

    def test_network(self):
        r"""\\サーバー\共有 が違えば分けること。大文字と小文字の違いでは分けないこと。ドライブよりあとに並べること。"""
        self.check([r"\\server\one\仮\a.txt", r"\\SERVER\one\仮\b.txt", r"\\server\two\c.txt", r"c:\仮\d.txt", r"C:\仮\e.txt"],
                   "c:\\仮\\", "・d.txt", "・e.txt", "", "\\\\server\\one\\仮\\", "・a.txt", "・b.txt", "", "\\\\server\\two\\", "・c.txt")

    def test_lines(self):
        """並べ替わっても、どの行がどのパスかが合っていること。"""
        paths = [r"C:\仮\a.txt", "D:\\b\\", r"C:\仮\c.txt"]
        self.assertEqual(core.lines(paths), [("C:\\仮\\", None), ("・a.txt", paths[0]), ("・c.txt", paths[2]), ("", None), ("D:\\b\\", paths[1])])

    def test_by_name(self):
        """数字は大きさで比べ、同じフォルダのものは離れないこと。"""
        paths = ["C:\\仮\\" + n for n in ("一覧10\\a.txt", "資料\\c\\1.txt", "資料\\b.txt", "資料2\\", "資料2\\a.txt", "一覧2.txt", "一覧10.txt")]
        paths += [r"D:\a.txt", r"\\a\one\1.txt"]
        self.assertEqual(core.by_name(paths[::-1]), paths)

    def test_added(self):
        """名前順のところは名前順に入れ、手で並べ替えたところは最後に足すこと。"""
        a, b, c, d, e = r"C:\a", r"C:\b", r"C:\c", r"D:\d", r"D:\e"
        for kept, new, answer in (([b], [a], [a, b]), ([a, c], [b], [a, b, c]), ([d], [a], [a, d]), ([c, a], [b], [c, a, b]),
                                  ([c, a, e], [d, b], [c, a, b, d, e]), ([e, b], [a, d], [d, e, a, b]), ([], [b, a], [a, b])):
            self.assertEqual(core.added(kept, new), answer, (kept, new))

    def test_moved(self):
        a, b, c, d, e = r"C:\仮\a", r"C:\仮\b", r"C:\仮\c", r"D:\仮\d", r"E:\仮\e"
        paths = [a, d, b, e, c]
        for path, to, whole, answer in ((a, 0, False, [a, b, c, d, e]), (a, 1, False, [a, b, c, d, e]), (a, 2, False, [b, a, c, d, e]),
                                        (a, 3, False, [b, c, a, d, e]), (c, 0, False, [c, a, b, d, e]), (b, 3, True, [d, e, a, b, c]),
                                        (e, 0, True, [e, a, b, c, d]), (d, 1, True, [a, b, c, d, e])):
            self.assertEqual(core.moved(paths, path, to, whole), answer, (path, to, whole))
        self.assertEqual(paths, [a, d, b, e, c])

    def test_ordered(self):
        """並べ替えている間に足したり外したりしても、なくなったり戻ったりしないこと。"""
        self.assertEqual(core.ordered(["a", "b", "c", "d"], ["c", "x", "a"]), ["c", "a", "b", "d"])

    def test_other_text(self):
        """パスのコピーではない文字には、手を出さないこと。"""
        for text in ("", "メモ", '"メモ"', r"C:\仮\a.txt", '"C:\\仮\\a.txt" を見て', '"C:\\a.txt"\r\nメモ', '"C:\\a.txt"\r\n\r\n"C:\\b.txt"',
                     '"C:\\a.txt" "C:\\b.txt"'):
            self.assertIsNone(tidy(text), text)

    def test_twice(self):
        """整えたあとの文字を、もう一度整えようとしないこと。"""
        for paths in ([r"C:\a\b"], [r"C:\a\b", r"C:\a\c"], [r"C:\a", r"D:\a"]):
            self.assertIsNone(tidy(tidy(quoted(*paths))))

    def test_toggle(self):
        A, B, C = "C:\\a", "C:\\b", "C:\\c"
        for kept, paths, answer in (([], [A, B], [A, B]), ([A], [B], [A, B]), ([A, B], ["C:\\A?"], [B]), (["C:\\a\\", B], [A], [B]), ([A, B], [B, A], []),
                                    ([A], [A, C, C, B], [A, B, C])):
            self.assertEqual(core.toggle(kept, paths), answer)


class CollectorTest(unittest.TestCase):
    A, B, C = r"C:\仮\資料\a.txt", r"C:\仮\写真\b.png", r"D:\c.txt"

    def setUp(self):
        self.c, self.now = core.Collector(), 0

    def press(self, *paths, seconds=1, repeat=False):
        """押して離すまでをまねる。知らせた文字を返す。"""
        told, end = [], self.now + seconds
        self.text = core.arrange(self.c.copied(quoted(*paths), True, self.now))
        while self.now < end:
            self.now += 0.03
            if repeat:
                self.text = core.arrange(self.c.copied(quoted(*paths), True, self.now))
            if (kept := self.c.check(True, self.now)) is not None:
                told.append(self.c.keep(kept))
        self.assertIsNone(self.c.check(False, self.now))
        self.assertFalse(self.c.pressing)
        self.now += 0.03
        return told

    def test_long_adds_and_removes(self):
        self.assertEqual(self.press(self.A), ["＋1 個　合計 1 個"])
        self.assertEqual(self.press(self.B, self.C), ["＋2 個　合計 3 個"])
        self.assertEqual(self.press(self.A), ["−1 個　合計 2 個"])
        self.assertEqual(self.c.kept, [self.B, self.C])
        self.assertEqual(self.press(self.B, self.C), ["−2 個　合計 0 個"])
        self.assertEqual(self.press(self.B), ["＋1 個　合計 1 個"])

    def test_mixed_only_adds(self):
        """入っているものと、いないものを一緒に選んだら、外さないこと。"""
        self.press(self.A)
        self.assertEqual(self.press(self.A, self.B), ["＋1 個　合計 2 個"])

    def test_short_is_separate(self):
        """短く押しても、別のものをコピーしても、まとめたものは変わらないこと。"""
        self.press(self.A)
        self.assertEqual(self.press(self.B, seconds=0.1), [])
        self.assertEqual(self.text, core.arrange([self.B]))
        self.assertIsNone(self.c.copied("メモ", False, self.now))
        self.assertEqual(self.c.kept, [self.A])
        self.assertEqual(self.press(self.B), ["＋1 個　合計 2 個"])

    def test_repeat(self):
        """押している間に何度コピーされても、1 回だけ足すこと。足した形も保つこと。"""
        self.press(self.A)
        self.assertEqual(self.press(self.B, repeat=True), ["＋1 個　合計 2 個"])
        self.assertEqual(self.text, core.arrange([self.A, self.B]))
        self.press(self.A)
        self.assertEqual(self.press(self.B, repeat=True), ["−1 個　合計 0 個"])
        self.assertEqual(self.text, core.arrange([self.B]))

    def test_menu(self):
        """右クリックのメニューからなど、キーを押していないときは、まとめないこと。"""
        self.c.copied(quoted(self.B), False, self.now)
        self.assertIsNone(self.c.check(False, self.now + 1))
        self.assertEqual(self.c.kept, [])


if __name__ == "__main__":
    unittest.main()
