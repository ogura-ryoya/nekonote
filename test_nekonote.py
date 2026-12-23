"""python -m unittest で実行する。"""
import json
import os
import sys
import tempfile
import unittest

import neko_core as core
import neko_look as look
import neko_windows as windows


class Test(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def add(self, name, info, entry="tool.pyw", code=""):
        os.makedirs(os.path.join(self.dir, name))
        with open(os.path.join(self.dir, name, "tool.json"), "w", encoding="utf-8") as f:
            f.write(info if isinstance(info, str) else json.dumps(info))
        if entry:
            with open(os.path.join(self.dir, name, entry), "w", encoding="utf-8") as f:
                f.write(code)

    def test_real_tools(self):
        found, broken = core.find_tools()
        self.assertIn("ear_builder", [t["id"] for t in found])
        self.assertEqual(broken, [])

    def test_order_and_broken(self):
        self.add("b", {"name": "B", "description": "", "order": 1})
        self.add("a", {"name": "A", "description": "", "order": 2})
        self.add("bad_json", "{")
        self.add("no_entry", {"name": "X", "description": ""}, entry=None)
        os.makedirs(os.path.join(self.dir, "not_a_tool"))
        found, broken = core.find_tools(self.dir)
        self.assertEqual([t["id"] for t in found], ["b", "a"])
        self.assertEqual(broken, ["bad_json", "no_entry"])
        self.assertEqual(core.find_tools(os.path.join(self.dir, "none")), ([], []))

    def test_load_tool(self):
        """同じ名前の tool.pyw が 2 つあっても、混ざらないこと。壊れたツールは、直せば読めること。"""
        path = list(sys.path)
        self.addCleanup(lambda: sys.path.__setitem__(slice(None), path))
        for name in ("demo_a", "demo_b"):
            self.add(name, {"name": name, "description": ""}, code=f"import {name}_helper\nTool = {name}_helper.NAME\n")
            with open(os.path.join(self.dir, name, f"{name}_helper.py"), "w") as f:
                f.write(f"NAME = '{name}'\n")
        self.add("demo_c", {"name": "demo_c", "description": ""}, code="1 / 0")
        a, b, c = core.find_tools(self.dir)[0]
        self.assertEqual((core.load_tool(a), core.load_tool(b)), ("demo_a", "demo_b"))
        self.assertRaises(ZeroDivisionError, core.load_tool, c)
        with open(c["entry"], "w") as f:
            f.write("Tool = 'fixed'")
        self.assertEqual(core.load_tool(c), "fixed")

    def test_move_data(self):
        home, new = os.path.join(self.dir, "home"), os.path.join(self.dir, "new")
        self.assertEqual(core.data_dir(home), home)
        x = core.tool_data({"id": "x"}, home)
        with open(os.path.join(x, "settings.json"), "w") as f:
            f.write("1")
        core.move_data(new, ["x", "y"], home)
        self.assertEqual(core.data_dir(home), new)
        for base in (home, new):
            self.assertTrue(os.path.exists(os.path.join(base, "x", "settings.json")))
        self.assertEqual(core.tool_data({"id": "x"}, home), os.path.join(new, "x"))
        core.move_data(home, ["x"], home)
        self.assertEqual(core.data_dir(home), home)

    def test_last_tool(self):
        self.assertIsNone(core.last_tool(self.dir))
        core.remember_tool("x", self.dir)
        self.assertEqual(core.last_tool(self.dir), "x")

    def test_last_view(self):
        self.assertIsNone(core.last_view("a", self.dir))
        core.remember_tool("a", self.dir)
        core.remember_view("a", {"tab": 1}, self.dir)
        core.remember_view("b", {"tab": 0}, self.dir)
        self.assertEqual((core.last_view("a", self.dir), core.last_view("b", self.dir)), ({"tab": 1}, {"tab": 0}))
        self.assertEqual(core.last_tool(self.dir), "a")
        for bad in ("{", '{"views": 1}'):
            with open(os.path.join(self.dir, core.STATE), "w") as f:
                f.write(bad)
            self.assertIsNone(core.last_view("a", self.dir))
            core.remember_view("a", {"tab": 2}, self.dir)
            self.assertEqual(core.last_view("a", self.dir), {"tab": 2})

    def test_last_window(self):
        self.assertEqual(core.last_window(1.25, self.dir), (None, False))
        core.remember_tool("x", self.dir)
        core.remember_window({"box": [1, -2, 3, 4], "max": True, "zoom": 1.25}, self.dir)
        self.assertEqual(core.last_window(1.25, self.dir), ([1, -2, 3, 4], True))
        self.assertEqual(core.last_window(1.0, self.dir), (None, True))
        core.remember_tool("y", self.dir)
        self.assertEqual((core.last_tool(self.dir), core.last_window(1.25, self.dir)[1]), ("y", True))
        for bad in ("{", "[]", '{"window": {"box": "x"}}'):
            with open(os.path.join(self.dir, core.STATE), "w") as f:
                f.write(bad)
            self.assertEqual(core.last_window(1.25, self.dir), (None, False))
            core.remember_tool("z", self.dir)
            self.assertEqual(core.last_tool(self.dir), "z")

    def test_place_window(self):
        areas, frame = [(0, 0, 1920, 1140), (-1600, 0, 0, 860)], (20, 50, 10)

        def place(box=None, size=(1480, 900)):
            return core.place_window(areas, size, frame, box)
        self.assertEqual(place(), (210, 100, 1480, 900))
        self.assertEqual(place(size=(3000, 2000)), (-10, 0, 1920, 1100))  # 入りきらなければ、範囲いっぱいにする
        self.assertEqual(place([100, 50, 1000, 600]), (100, 50, 1000, 600))
        self.assertEqual(place([300, 400, 1000, 900]), (300, 200, 1000, 900))  # タスクバーに被るなら、上げる
        self.assertEqual(place([-1500, 20, 1000, 600]), (-1500, 20, 1000, 600))
        self.assertEqual(place([5000, 50, 1000, 600]), place())  # つながっていない画面

    def test_place_over(self):
        areas, frame = [(0, 0, 1920, 1140)], (20, 50, 10)
        self.assertEqual(core.place_over(areas, (200, 100, 1000, 800), (480, 350), frame), (450, 300, 480, 350))
        self.assertEqual(core.place_over(areas, (1500, 700, 400, 400), (980, 550), frame), (930, 550, 980, 550))
        self.assertEqual(core.place_over([], (0, 0, 100, 100), (300, 300), frame), (0, 0, 300, 300))

    def test_look(self):
        pixel = look.rounded(20, 20, 6, look.BACK, look.MAIN)
        self.assertLess(pixel(.5, .5)[1], .1)  # 角は透明
        self.assertEqual(pixel(10, 10), (look.rgb(look.BACK), 10.5))
        self.assertEqual(pixel(.5, 10)[0], look.rgb(look.MAIN))  # 縁
        for kind in ("on", "off", "part"):
            self.assertGreater(look.check(16, kind)(8, 8)[1], 1)

        def light(c):
            return sum(w * ((v / 255 / 12.92) if v <= 10 else ((v / 255 + .055) / 1.055) ** 2.4) for w, v in zip((.2126, .7152, .0722), look.rgb(c)))
        for text, back in ((look.TEXT, look.BACK), (look.SUB, look.RAISED), (look.OFF, look.DEEP), (look.MAIN, look.TINT), (look.ON_MAIN, look.MAIN),
                           (look.BAD, look.BAD_BACK), (look.WARN, look.WARN_BACK), (look.OLD, look.OLD_BACK), (look.NEW, look.NEW_BACK),
                           (look.TEXT, look.OLD_PART), (look.TEXT, look.NEW_PART)):
            a, b = sorted((light(text), light(back)))
            self.assertGreaterEqual((b + .05) / (a + .05), 4.5, (text, back))  # 読みやすい濃さの差があること

    def test_glyph(self):
        for name, code in look.ICONS.items():
            wide, tall, dots = windows.glyph(code, 20)
            self.assertEqual((wide, tall, len(dots)), (20, 20, 400), name)
            self.assertGreater(max(dots), 100, name)  # 何か描かれている

    def test_work_areas(self):
        areas = windows.work_areas()
        self.assertTrue(areas and all(a[0] < a[2] and a[1] < a[3] for a in areas))

    def test_taskbar_files(self):
        """タスクバーに固定したアイコンが使うファイルが、そろっていること。"""
        for path in (windows.ICON, windows.SCRIPT, windows.python_path()):
            self.assertTrue(os.path.isfile(path), path)

    def test_only_one(self):
        first = windows.only_one(self.dir)
        self.assertIsNotNone(first)
        self.assertIsNone(windows.only_one(self.dir))
        self.assertIsNotNone(windows.only_one(self.dir + "x"))


if __name__ == "__main__":
    unittest.main()
