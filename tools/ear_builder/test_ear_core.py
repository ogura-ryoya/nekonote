"""python -m unittest で実行する。"""
import copy
import itertools
import json
import os
import tempfile
import threading
import unittest

import ear_core as core
import make_sample
from make_sample import C

P = make_sample.PLACES
A, B_, LAST = P[0], P[1], P[5]  # LAST は、環境ごとの行がない拠点


def active(text, key=None):
    return [l.key + "=" + l.value for l in core.parse_props(text)
            if l.kind == "kv" and key in (None, l.key)]


def put_all(settings, folder):
    """すべての出力先を、folder の下に 1 個ずつ決める。"""
    for env, site, b in itertools.product(core.ENVS, core.SITES, settings["places"]):
        core.set_folder(settings, b, env, site, os.path.join(folder, env, site, b["name"]))


class Base(unittest.TestCase):
    def err(self, code, fn, *a, **k):
        with self.assertRaises(core.ToolError) as cm:
            fn(*a, **k)
        self.assertEqual(cm.exception.code, code)


class XmlTest(Base):
    def test_only_content_changes(self):
        src = '<a>\r\n <!-- <t>x</t> -->\r\n <t k="v>">\r\n  old\r\n </t>\r\n</a>'
        self.assertEqual(core.xml_set(src, "t", "a&<b"), src.replace("old", "a&amp;&lt;b"))

    def test_namespace_and_similar_names(self):
        self.assertEqual(core.xml_set("<a><n:t>1</n:t><tt>2</tt></a>", "t", "9"),
                         "<a><n:t>9</n:t><tt>2</tt></a>")

    def test_errors(self):
        self.err("E20", core.xml_set, "<a><!--<t>1</t>--></a>", "t", "x")
        self.err("E21", core.xml_set, "<a><t>1</t><t>2</t></a>", "t", "x")
        self.err("E26", core.xml_set, "<a><t>1</t><t>2</t></a>", "t", "x", 1, 2, ["1"])
        self.err("E26", core.xml_set, "<a><t>1</t><t>2</t><t>3</t></a>", "t", "x", 1, 2, ["2"])
        self.err("E22", core.xml_set, "<a><t/></a>", "t", "x")
        self.err("E24", core.xml_set, "<a><t><b>1</b></t></a>", "t", "x")
        self.err("E24", core.xml_set, "<a><t><![CDATA[1]]></t></a>", "t", "x")


    def test_same_tags(self):
        src = "<a><t>1</t><b/><!--<t>1</t>--><t>1</t><c><t><d>2</d></t></c><t><!--x--></t></a>"
        spots = core.xml_spots(src)
        self.assertEqual([(x["target"], x["nth"], x["of"], x["value"], bool(x["error"])) for x in spots],
                         [("t", 0, 4, "1", False), ("b", 0, 1, "", True), ("t", 1, 4, "1", False), ("d", 0, 1, "2", False), ("t", 3, 4, "", True)])
        self.assertEqual(src[spots[2]["start"]:spots[2]["end"]], "<t>1</t>")
        self.assertEqual(core.xml_set(src, "t", "9", 1, 4, ["1"]), src[:spots[2]["start"]] + "<t>9</t>" + src[spots[2]["end"]:])


class EncodingTest(Base):
    def test_detect(self):
        self.assertEqual(core.decode("あ".encode())[1], "utf-8")
        self.assertEqual(core.decode("拠点".encode("cp932"))[1], "cp932")
        self.assertEqual(core.decode(b"\xef\xbb\xbfa=1"), ("a=1", "utf-8-sig"))

    def test_mismatch(self):
        self.err("E12", core.decode, "<a>拠点</a>".encode("cp932"), True)
        self.err("E13", core.decode, b"\xff\xff\x81")
        self.err("E14", core.encode, "😀", "cp932")


def edit(text, *rules, place=A, env="検証", site="メイン"):
    """1 つのファイルを書き換えた結果。エラーがあれば止める。"""
    text, errors, notes = core.edit_text(text, rules, place, env, site)
    for e in errors.values():
        raise e
    return text, [x for said in notes.values() for _, x in said]


def put(text, key, value):
    return edit(text, {"type": "prop", "target": key, "value": value})[0]


def pick(text, rule, place, env, site, notes=None):
    text, said = edit(text, rule, place=place, env=env, site=site)
    if notes is not None:
        notes += said
    return text


class PropTest(Base):
    def test_set_keeps_format(self):
        self.assertEqual(put("#k=0\r\n k : 1\r\nz=2", "k", "9"), "#k=0\r\n k : 9\r\nz=2")

    def test_backslash_is_literal(self):
        self.assertEqual(put("k=1\n", "k", r"C\:\\x\1"), "k=" + r"C\:\\x\1" + "\n")

    def test_ascii_file_uses_unicode_escape(self):
        self.assertEqual(put("k=1", "k", "東"), "k=\\u6771")
        self.assertEqual(put("#あ\nk=1", "k", "東"), "#あ\nk=東")

    def test_errors(self):
        self.err("E31", put, "#k=1", "k", "2")
        self.err("E32", put, "k=1\nk=2", "k", "2")
        self.err("E30", put, "k=1\\\n k=2\n", "k", "2")
        self.err("E15", put, "k=1", "k", "a\nb")


class LineTest(Base):
    """押した行だけの値を変える。"""
    SRC = "# 説明\nk=1\nk=1\n#k=2\n# 別\nk=3\n"

    def rule(self, nth, value, src=None, **more):
        secs = core.sections(core.parse_props(src or self.SRC))
        return {"type": "prop", "target": "k", "value": value, "row": core.row_mark(secs, "k", nth), **more}

    def test_only_that_line(self):
        for nth, want in enumerate(("k=9\nk=1\n#k=2", "k=1\nk=9\n#k=2", "k=1\nk=1\n#k=9")):
            self.assertEqual(edit(self.SRC, self.rule(nth, "9"))[0], f"# 説明\n{want}\n# 別\nk=3\n")

    def test_several_lines(self):
        """先に変えた値がほかの行と同じになっても、取り違えない。"""
        got = edit(self.SRC, self.rule(0, "2"), self.rule(2, "3"), self.rule(3, "1"))[0]
        self.assertEqual(got, "# 説明\nk=2\nk=1\n#k=3\n# 別\nk=1\n")

    def test_follows(self):
        r = self.rule(3, "x{番号}")
        self.assertEqual(edit("new=0\nk=5\n" + self.SRC, r)[0], "new=0\nk=5\n" + self.SRC.replace("k=3", "kx=3").replace("kx=3", "k=x11"))
        other = self.SRC.replace("k=3", "k=x12")  # このツールで作った、ほかの拠点の EAR
        self.assertEqual(edit(other, r)[0], self.SRC.replace("k=3", "k=x11"))
        for changed in (self.SRC.replace("k=3", "k=4"), self.SRC.replace("別", "ほか")):
            self.err("E43", edit, changed, r)
        self.err("E43", edit, self.SRC.replace("k=1\n", "k=1\nk=1\n", 1), self.rule(1, "9"))  # 同じ行が増えて、決められない

    def test_with_pick(self):
        """同じキーの別々の行に、値を変えるのと、使う拠点を選ぶのを付けられる。"""
        src = "#拠点A\nk=1\n#拠点B\n#k=2\n"
        p = core.new_pick("a.properties", "k", core.sections(core.parse_props(src)))
        p["rows"][1].update(keep=False, when=[{"place": "拠点B", "env": "", "site": ""}])
        for rules in ((p, self.rule(0, "9", src)), (self.rule(0, "9", src), p)):
            self.assertEqual(edit(src, *rules), ("#拠点A\nk=9\n#拠点B\n#k=2\n", []))
            text, notes = edit(src, *rules, place=B_)
            self.assertEqual(text, "#拠点A\nk=9\n#拠点B\nk=2\n")
            self.assertIn("有効な行が 2 行", notes[0])


class PickTest(Base):
    """使う行を選ぶ。"""
    SRC = "# 説明1\nk=1\n# 説明2\n#k=2\n# 説明3\n#k=3\nz=0\n"

    def rule(self, text, key, *whens):
        rows = [core._row(*x) for x in core.key_rows(core.sections(core.parse_props(text)), key)]
        for row, when in zip(rows, whens):
            row["keep"] = when is None
            row["when"] = [{"place": p, "env": e, "site": s} for p, e, s in when or ()]
        return {"file": "a.properties", "type": "pick", "target": key, "rows": rows}

    def pick(self, text, rule, place=A, env="検証", site="メイン", notes=None):
        return pick(text, rule, place, env, site, notes)

    def test_conditions(self):
        r = self.rule(self.SRC, "k", [("拠点A", "", "")], [("拠点B", "本番", ""), ("拠点C", "", "")], [("拠点B", "検証", "メイン")])
        self.assertEqual(self.pick(self.SRC, r), self.SRC)
        self.assertEqual(active(self.pick(self.SRC, r, B_, "本番")), ["k=2", "z=0"])
        self.assertEqual(active(self.pick(self.SRC, r, P[2])), ["k=2", "z=0"])
        self.assertEqual(active(self.pick(self.SRC, r, B_)), ["k=3", "z=0"])
        notes = []
        self.assertEqual(active(self.pick(self.SRC, r, B_, "検証", "バックアップ", notes)), ["z=0"])
        self.assertIn("拠点Bの行がない", notes[0])

    def test_check(self):
        r = self.rule(self.SRC, "k", [("拠点A", "", "")], [("拠点A", "本番", "")], [("拠点B", "検証", "メイン")])
        got = core.check_rows(r["rows"], P[:3])
        self.assertEqual(got, {"none": ["拠点B・本番", "拠点B・検証・バックアップ", "拠点B・検証・デプロイ", "拠点C"], "dup": ["拠点A・本番"], "both": [], "empty": False})
        self.err("E46", self.pick, self.SRC, r, A, "本番")
        self.err("E45", self.pick, self.SRC, self.rule(self.SRC, "k"))
        self.assertTrue(core.check_rows(self.rule(self.SRC, "k")["rows"], P)["empty"])

    def test_deploy(self):
        """デプロイ用では、「デプロイ」の行を優先する。合うものがなければ、用途を問わない行を使う。"""
        r = self.rule(self.SRC, "k", [("", "本番", "")], [("", "検証", "")], [("", "", "デプロイ")])
        for env, usual in (("本番", "k=1"), ("検証", "k=2")):
            for site, want in (("メイン", usual), ("バックアップ", usual), ("デプロイ", "k=3")):
                self.assertEqual(active(self.pick(self.SRC, r, B_, env, site)), [want, "z=0"])
        self.assertEqual(core.check_rows(r["rows"], P), {"none": [], "dup": [], "both": [], "empty": False})
        r["rows"][2]["when"][0]["env"] = "本番"  # 本番のデプロイだけを分ける
        self.assertEqual(active(self.pick(self.SRC, r, A, "本番", "デプロイ")), ["k=3", "z=0"])
        self.assertEqual(active(self.pick(self.SRC, r, A, "検証", "デプロイ")), ["k=2", "z=0"])
        r = self.rule(self.SRC, "k", [("拠点A", "本番", "")], [("拠点A", "検証", "")], [("拠点B", "", "メイン")])
        self.assertEqual(active(self.pick(self.SRC, r, A, "本番", "デプロイ")), ["k=1", "z=0"])
        self.assertEqual(active(self.pick(self.SRC, r, A, "検証", "デプロイ")), ["k=2", "z=0"])
        self.assertEqual(active(self.pick(self.SRC, r, B_, "検証", "デプロイ")), ["z=0"])  # メインだけの行は使わない
        r = self.rule(self.SRC, "k", [("", "", "")], [("", "", "デプロイ")], [("", "本番", "デプロイ")])
        self.err("E46", self.pick, self.SRC, r, A, "本番", "デプロイ")
        self.assertEqual(core.check_rows(r["rows"], P)["dup"], ["全拠点・本番・デプロイ"])

    def test_use(self):
        """使う条件は、本番、検証、デプロイ、すべてから選ぶ。以前のメインなどの条件は、選び直すまで変わらない。"""
        w = {"place": "拠点A", "env": "本番", "site": "メイン"}
        self.assertEqual(core.use_of(w), "本番・メイン")
        for use, env, site in (("本番", "本番", ""), ("検証", "検証", ""), ("デプロイ", "", "デプロイ"), ("すべて", "", "")):
            core.set_use(w, use)
            self.assertEqual(w, {"place": "拠点A", "env": env, "site": site})
            self.assertEqual(core.use_of(w), "" if use == "すべて" else use)

    def test_missing_words(self):
        """足りないところも、使う条件と同じ言葉で知らせる。"""
        r = self.rule(self.SRC, "k", [("", "検証", "")], [("", "", "デプロイ")], None)
        self.assertEqual(core.check_rows(r["rows"], P)["none"], ["全拠点・本番"])

    def test_keep(self):
        r = self.rule(self.SRC, "k", None, [("拠点B", "", "")])
        self.assertEqual(active(self.pick(self.SRC, r, B_)), ["k=1", "k=2", "z=0"])
        self.assertEqual(active(self.pick(self.SRC, r, A)), ["k=1", "z=0"])

    def test_no_places(self):
        """拠点を自分で全部外した行は、いつもコメントになる。"""
        r = self.rule(self.SRC, "k", [], None, None)
        self.err("E45", self.pick, self.SRC, r)
        r["rows"][0]["never"] = True
        self.assertEqual(active(self.pick(self.SRC, r)), ["z=0"])
        self.assertFalse(core.check_rows(r["rows"], P)["empty"])

    def test_any_place(self):
        """拠点を問わず、本番か検証かだけで切り替える。"""
        r = self.rule(self.SRC, "k", [("", "本番", "")], [("", "検証", "")], None)
        for place in P:
            self.assertEqual(active(self.pick(self.SRC, r, place, "本番")), ["k=1", "z=0"])
            self.assertEqual(active(self.pick(self.SRC, r, place, "検証")), ["k=2", "z=0"])
        self.assertEqual(core.check_rows(r["rows"], P), {"none": [], "dup": [], "both": [], "empty": False})
        r["rows"][1]["when"][0]["env"] = ""
        self.assertEqual(core.check_rows(r["rows"], P)["dup"], ["全拠点・本番"])
        self.err("E46", self.pick, self.SRC, r, A, "本番")
        r["rows"][1]["when"] = []
        self.assertEqual(core.check_rows(r["rows"], P)["none"], ["全拠点・検証"])
        s = {**core.default_settings(), "rules": [r]}
        core.apply_places(s, P[:1], {"拠点A": "拠点A"})  # 拠点を減らしても、条件は残る
        self.assertEqual(r["rows"][0]["when"], [{"place": "", "env": "本番", "site": ""}])

    def test_two_headings(self):
        """見出しが違えば、同じキーの行が 1 つずつ有効になってよい。"""
        bar = make_sample.BAR
        src = f"{bar}\n# 共通\n{bar}\n#k=1\n{bar}\n# 本番\n{bar}\n#k=2\n"
        r = self.rule(src, "k", [("拠点A", "", "")], [("拠点A", "本番", "")])
        self.assertEqual(active(self.pick(src, r, A, "本番")), ["k=1", "k=2"])
        self.assertEqual(core.check_rows(r["rows"], [A])["both"], ["拠点A・本番"])

    def test_same_lines(self):
        """内容がまったく同じ行も、順番で見分ける。行がずれても追いかける。"""
        src = "#k=1\n#k=1\n"
        r = self.rule(src, "k", [("拠点A", "", "")], [("拠点B", "", "")])
        self.assertEqual(self.pick(src, r, B_), "#k=1\nk=1\n")
        self.assertEqual(self.pick("new=1\n" + src, r, A), "new=1\nk=1\n#k=1\n")

    def test_changed_lines(self):
        r = self.rule(self.SRC, "k", [("拠点A", "", "")], [("拠点B", "", "")])
        for changed in (self.SRC.replace("k=2", "k=9"), self.SRC + "# 説明4\n#k=4\n", self.SRC.replace("説明3", "説明9")):
            self.err("E43", self.pick, changed, r)
            r2 = {**r, "rows": core.fit_rows(copy.deepcopy(r), core.sections(core.parse_props(changed)))}
            self.assertEqual(active(self.pick(changed, r2)), ["k=1", "z=0"])
        # 同じ内容の行が増えたら、どれのことか決められないので空にする
        src = "#k=1\n#k=2\n"
        r = self.rule(src, "k", [("拠点A", "", "")], [("拠点B", "", "")])
        rows = core.fit_rows(r, core.sections(core.parse_props("#k=1\n#k=1\n#k=2\n")))
        self.assertEqual([[w["place"] for w in x["when"]] for x in rows], [[], [], ["拠点B"]])

    def test_blank_line_after_comment(self):
        src = "#古い説明\n\n#拠点A\n\nA=x\n\n#拠点B\n\n#A=y\n"
        self.assertEqual([[d for d, _ in e] for _, e in core.sections(core.parse_props(src))], [["拠点A", "拠点B"]])


class GuessTest(Base):
    def guess(self, text, key, places=P):
        rows = core.guess_rows(core.sections(core.parse_props(text)), key, places)
        return ["触らない" if r["keep"] else "、".join("・".join(filter(None, w.values())) for w in r["when"]) for r in rows]

    def test_code(self):
        self.assertEqual(self.guess("A=X11\n#A=X12\n#A=X13\n\n#拠点D\n#A=Z\n#不明\n#A=Q\n", "A"),
                         ["拠点A", "拠点B", "拠点C", "拠点D", ""])

    def test_heading_and_comment(self):
        got = self.guess(make_sample.by_name(), "env.id")
        self.assertEqual(got, [f"{b['name']}・{e}" for e in core.ENVS for b in P[:5]])
        self.assertEqual(self.guess(make_sample.by_name(), "shared.id"), [b["name"] for b in P])
        self.assertEqual(self.guess("#拠点A用 本番 メイン\n#k=1\n#拠点A・拠点B 検証\n#k=2\n", "k"),
                         ["拠点A・本番", "拠点A・検証、拠点B・検証"])

    def test_other_heading_is_left(self):
        bar = make_sample.BAR
        src = f"{bar}\n# ほか\n{bar}\n#説明\nk=x\n{bar}\n# 拠点\n{bar}\n#k=X11\n#k=X12\n#k=X13\n"
        self.assertEqual(self.guess(src, "k"), ["触らない", "拠点A", "拠点B", "拠点C"])

    def test_only_env(self):
        """拠点が書かれておらず、環境だけで分かれているとき。"""
        self.assertEqual(self.guess("#本番用\nk=1\n#検証用\n#k=2\n#説明\n#k=3\n", "k"), ["本番", "検証", ""])
        self.assertEqual(self.guess("#本番用\nk=1\n#本番用\n#k=2\n", "k"), ["", ""])
        self.assertEqual(self.guess("#本番 A\nk=1\n#本番 B\n#k=2\n#検証\n#k=3\n", "k"), ["", "", "検証"])
        self.assertEqual([r for r in core.detect({"a.properties": "#本番\nk=1\n#検証\n#k=2\n".encode()}, A, P)], [])

    def test_deploy(self):
        self.assertEqual(self.guess("#本番用\nk=1\n#検証用\n#k=2\n#デプロイ用\n#k=3\n", "k"), ["本番", "検証", "デプロイ"])
        self.assertEqual(self.guess("#拠点A デプロイ先\nk=1\n#拠点B デプロイ先\n#k=2\n", "k"), ["拠点A", "拠点B"])  # どの行にもある言葉は、印とみなさない

        self.assertEqual(self.guess("#拠点A 本番\n#k=1\n#拠点A デプロイ\n#k=2\n", "k"), ["拠点A・本番", "拠点A・デプロイ"])
        # 本番のデプロイと検証のデプロイに分かれていると、1 つの「デプロイ」では表せないので、デプロイの行とはみなさない
        self.assertNotIn("デプロイ", "".join(self.guess("#本番\nk=1\n#検証\n#k=2\n#本番デプロイ\n#k=3\n#検証デプロイ\n#k=4\n", "k")))

    def test_unreadable(self):
        self.assertEqual(self.guess("#もも\nk=1\n#さくら\n#k=2\n", "k"), ["", ""])

    def test_similar_names(self):
        places = [{"name": n, "code": "", "alias": ""} for n in ("東", "東京", "南")]
        self.assertEqual(self.guess("#東\nk=1\n#東京\n#k=2\n#南\n#k=3\n", "k", places), ["東", "東京", "南"])

    def test_codes(self):
        self.assertFalse(core.has_code("8011", "11"))
        self.assertFalse(core.has_code("abc", ""))
        self.assertTrue(core.has_code("x-tk-y", "tk"))
        self.assertEqual(core.put_mark("a11/8011/11", "11"), "a{番号}/8011/{番号}")


class OldSettingsTest(Base):
    """以前の形の設定を引き継ぐ。"""

    def setUp(self):
        self.text = make_sample.by_name()
        self.titles = [t for t, _ in core.sections(core.parse_props(self.text))]
        self.groups = dict(zip(self.titles, ("共通", "本番", "検証")))

    def upgrade(self, text, *rules):
        s = {**core.default_settings(), "places": P, "rules": [{"file": "a.properties", **r} for r in rules]}
        self.assertTrue(core.upgrade_rules(s, {"a.properties": text.encode()}))
        self.assertFalse(core.upgrade_rules(s, {"a.properties": text.encode()}))
        return s["rules"]

    def test_by_name(self):
        parts = [{"type": "by_name", "target": "shared.id", "groups": {self.titles[0]: "共通"}},
                 {"type": "by_name", "target": "env.id", "groups": {t: self.groups[t] for t in self.titles[1:]}}]
        rules = self.upgrade(self.text, *parts)
        self.assertEqual(rules, self.upgrade(self.text, {"type": "by_name", "target": "", "groups": self.groups}))
        for env in core.ENVS:
            for i, b in enumerate(P, 1):
                text = self.text
                for r in rules:
                    text = pick(text, r, b, env, "メイン")
                self.assertEqual(active(text), [f"shared.id=共通-{i}"] + ([f"env.id={env}-{i}"] if i < 6 else []))

    def test_by_code(self):
        src = "A=X11\n#A=X12\n#A=X13\n#拠点F\n#A=Z\n"
        rule, = self.upgrade(src, {"type": "by_code", "target": "A"})
        self.assertEqual(active(pick(src, rule, P[5], "検証", "メイン")), ["A=Z"])

    def test_two_rules_for_one_key(self):
        bar = make_sample.BAR
        env = self.text[self.text.index("#====", self.text.index("shared.id=共通-6")):]
        src = f"{bar}\r\n# 共通\r\n{bar}\r\n" + "".join(f"{'' if b is A else '#'}env.id=X{b['code']}\r\n" for b in P) + "\r\n" + env
        rule, = self.upgrade(src, {"type": "by_code", "target": "env.id"},
                             {"type": "by_name", "target": "env.id", "groups": {t: self.groups[t] for t in self.titles[1:]}})
        self.assertEqual(active(pick(src, rule, B_, "本番", "メイン")), ["env.id=X12", "env.id=本番-2"])

    def test_cannot(self):
        s = {**core.default_settings(), "places": P, "rules": [{"file": "a.properties", "type": "by_code", "target": "none"}]}
        files = {"a.properties": b"A=1\n"}
        self.assertFalse(core.upgrade_rules(s, files))
        self.err("E44", core.plan, files, s, A, "検証", "メイン")

    def test_load(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "settings.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"version": 1, "places": P, "rules": [
                    {"file": "x", "type": "by_name", "target": "k", "groups": {"見出し": "共有"}}]}, f)
            core.keep_old(p)
            self.assertEqual(len(os.listdir(d)), 2)
            s = core.load_settings(p)
            self.assertEqual((s["places"], s["version"], s["rules"][0]["groups"]), (P, 2, {"見出し": "共通"}))
            core.save_settings(p, s)
            core.keep_old(p)
            with open(os.path.join(d, "settings-以前の形.json"), encoding="utf-8") as f:
                self.assertEqual(json.load(f)["version"], 1)


class PlacesTest(Base):
    def test_check(self):
        def one(name="x", code="1"):
            return {"name": name, "code": code, "alias": ""}
        core.check_places([one(), one("y", ""), one("z", "")])
        for bad in ([one("")], [one("a/b")], [one("a.")]):
            self.err("E05", core.check_places, bad)
        for bad in ([one(), one("X", "2")], [one(), one("y")]):
            self.err("E06", core.check_places, bad)

    def test_digits(self):
        self.assertEqual(core.digits("０1２a-あ ²①3"), "0123")
        for bad in ("１", "1a", "①"):
            self.err("E07", core.check_places, [{"name": "x", "code": bad, "alias": ""}])

    def test_old_mark(self):
        """以前の {コード} で登録した値も、{番号} として使えること。"""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "settings.json")
            rule = {"file": "a", "type": "prop", "target": "k", "value": "x/{コード}", "backup": "{コード}"}
            core.save_settings(p, {**core.default_settings(), "places": P, "rules": [rule, {**rule, "backup": None}]})
            one, two = core.load_settings(p)["rules"]
        self.assertEqual((one["value"], one["backup"], two["backup"]), ("x/{番号}", "{番号}", None))
        self.assertEqual(core.rule_value(one, B_, "メイン"), "x/12")
        self.assertEqual(core.rule_value(one, B_, "デプロイ"), "x/12")  # デプロイの値がない、前からの設定はメインと同じ
        self.assertEqual(core.rule_value({**one, "deploy": "d/{番号}"}, B_, "デプロイ"), "d/12")

    def test_rename_and_remove(self):
        rows = [{"when": [{"place": "拠点A"}, {"place": "拠点B"}]}, {"when": [{"place": "拠点B"}]}]
        s = {"places": P, "rules": [{"rows": rows}, {}], "outputs": [{"place": "拠点A"}, {"place": "拠点B"}]}
        core.apply_places(s, [{**A, "name": "拠点Z"}], {"拠点A": "拠点Z"})
        self.assertEqual([[w["place"] for w in r["when"]] for r in rows], [["拠点Z"], []])
        self.assertEqual(s["outputs"], [{"place": "拠点Z"}])


class OutputTest(unittest.TestCase):
    def setUp(self):
        self.s = {**core.default_settings(), "places": P, "base_ear": r"C:\x\base.ear"}
        put_all(self.s, r"C:\out")
        self.jobs = [("検証", "メイン", A), ("本番", "メイン", A), ("検証", "メイン", B_)]

    def path(self, i):
        env, site, place = self.jobs[i]
        return core.output_path(self.s, place, env, site)

    def put(self, i, folder):
        env, site, place = self.jobs[i]
        core.set_folder(self.s, place, env, site, folder)

    def codes(self):
        return {i: e.code for i, e in core.output_errors(self.s, self.jobs).items()}

    def test_own_folder(self):
        self.assertEqual(self.path(0), r"C:\out\検証\メイン\拠点A\base.ear")
        self.put(0, ' "D:/別/a/" ')
        self.assertEqual([self.path(i) for i in (0, 1)], [r"D:\別\a\base.ear", r"C:\out\本番\メイン\拠点A\base.ear"])
        count = len(self.s["outputs"])
        self.put(0, r"E:\b")
        self.assertEqual((self.path(0), len(self.s["outputs"])), (r"E:\b\base.ear", count))
        self.put(0, "  ")  # 消すと、まだ決めていない状態に戻る
        self.assertEqual((len(self.s["outputs"]), self.codes()), (count - 1, {0: "E72"}))
        with self.assertRaises(core.ToolError):
            self.path(0)

    def test_errors(self):
        self.assertEqual(self.codes(), {})
        for bad in ("a", r"\a", r"C:a", r"D:\a\base.ear"):
            self.put(0, bad)
            self.assertEqual(self.codes(), {0: "E81"}, bad)
        self.put(0, r"c:\OUT\本番\メイン\拠点A")
        self.assertEqual(self.codes(), {0: "E82", 1: "E82"})
        self.put(0, r"C:\x")
        self.assertEqual(self.codes(), {0: "E65"})
        self.s["outputs"] = []
        self.put(0, r"D:\a")
        self.assertEqual(self.codes(), {1: "E72", 2: "E72"})

    def test_save_and_load(self):
        self.put(0, r"D:\a")
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "settings.json")
            core.save_settings(p, self.s)
            self.assertEqual(core.load_settings(p), self.s)
            core.save_settings(p, {**self.s, "outputs": [{"env": "検証"}]})
            with self.assertRaises(core.ToolError):
                core.load_settings(p)
            old = {k: v for k, v in self.s.items() if k != "outputs"}  # 出力先を個別に決められなかったころの設定
            core.save_settings(p, old)
            self.assertEqual(core.load_settings(p)["outputs"], [])


    def test_old_folder(self):
        """以前の「まとめて入れるフォルダ」は、同じ場所のまま、1 個ずつの出力先になる。"""
        want = {self.path(i) for i in (1, 2)}
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "settings.json")
            own = [{"env": "検証", "site": "メイン", "place": "拠点A", "dir": r"D:\a"}]
            core.save_settings(p, {**self.s, "output_dir": "C:/out", "outputs": own})
            self.s = core.load_settings(p)
        self.assertNotIn("output_dir", self.s)
        self.assertEqual(len(self.s["outputs"]), 36)
        self.assertEqual((self.path(0), {self.path(i) for i in (1, 2)}), (r"D:\a\base.ear", want))
        self.assertEqual(self.codes(), {})


class DiffTest(Base):
    def test_changed_parts(self):
        self.assertEqual(core.changed_parts("p=AAA/11/BBB", "p=AAA/12/BBB"), ([(6, 8)], [(6, 8)]))
        self.assertEqual(core.changed_parts("#A=11", "A=11"), ([(0, 1)], []))
        self.assertEqual(core.changed_parts("k=ABC11", "k=ABC19"), ([(5, 7)], [(5, 7)]))
        self.assertEqual(core.changed_parts("k=a/11/b/11/c", "k=a/12/b/12/c"), ([(4, 6), (9, 11)], [(4, 6), (9, 11)]))
        self.assertEqual(core.changed_parts("k=11", "k=1111"), ([(2, 4)], [(2, 6)]))
        self.assertEqual(core.changed_parts("k=a.a", "k=a.a.a"), ([], [(5, 7)]))
        self.assertEqual(core.changed_parts("same", "same"), ([], []))
        long = "x," * 5000
        self.assertEqual(core.changed_parts(f"k={long}1", f"k=9{long[1:]}2"), ([(2, 10003)], [(2, 10003)]))

    def test_clip(self):
        self.assertEqual(core.clip("x" * core.LONG), "x" * core.LONG)
        self.assertLess(len(core.clip("x" * 99999)), core.LONG + 50)
        short = "a=1", "a=2", ([(2, 3)], [(2, 3)])
        self.assertEqual(core.clip_pair(*short), short)
        for at in (10, 5000, 99990):  # 違う部分がどこにあっても、画面に出る
            old, new = ("x," * 50000)[:at] + "11" + "y" * 9, ("x," * 50000)[:at] + "12" + "y" * 9
            a, b, (left, right) = core.clip_pair(old, new, core.changed_parts(old, new))
            self.assertLess(len(a), core.LONG + 10)
            self.assertEqual((a[slice(*left[0])], b[slice(*right[0])]), ("11", "12"))

    def test_describe_jobs(self):
        names = ["拠点A", "拠点B", "拠点C"]
        some = lambda *spots: {(e, s, n) for e, s, ns in spots for n in ns}
        for picks, text in (
                (set(), ""),
                (some(("検証", "メイン", names)), "検証・メイン 全拠点"),
                (some(("検証", "メイン", names[:2])), "検証・メイン 2 拠点"),
                (some(("本番", "メイン", names[1:2])), "本番・メイン 拠点B"),
                (some(*(("本番", s, names) for s in core.SITES)), "本番 全拠点"),
                (some(("本番", "メイン", names), ("本番", "バックアップ", names)), "本番・メイン 全拠点、本番・バックアップ 全拠点"),
                (some(("本番", "メイン", names), ("検証", "メイン", names[:1]), ("検証", "バックアップ", names[:2])), "本番 3 個、検証 3 個")):
            self.assertEqual(core.describe_jobs(names, picks), text)

    def test_clean_folder(self):
        self.assertEqual(core.clean_folder(' "C:\\a\\b\\" '), "C:\\a\\b")
        self.assertEqual(core.clean_folder("  "), "")


class FindTest(unittest.TestCase):
    def test_put_back(self):
        a, b, c, d = ({"n": n} for n in "abcd")
        for rules, before, after, want in (([a, c], [a], [c], "abc"), ([c, a], [a], [c], "cab"), ([c, d], [a], [c, d], "bcd"),
                                           ([d], [a], [c], "db"), ([], (), (), "b"), ([a, d], [], [a, d], "bad")):
            core.put_back(rules, b, before, after)
            self.assertEqual("".join(r["n"] for r in rules), want)

    def test_removed(self):
        """何個外して、どの順に付け直しても、元の並びに戻る。種類を変えて、別のものになってもよい。"""
        for out in itertools.permutations(range(5), 3):
            for back in itertools.permutations(out):
                rules = [{"n": n} for n in "abcde"]
                every, box = list(rules), core.Removed()
                for i in out:
                    box.drop(rules, every[i], [i, f"{i}の別の行"])
                for i in back:
                    box.add(rules, {"n": "abcde"[i]}, i)
                self.assertEqual("".join(r["n"] for r in rules), "abcde", (out, back))
                self.assertFalse(box.gone)
        rules = [{"n": "a"}, {"n": "c"}]
        core.Removed().add(rules, {"n": "b"}, "x", [rules[0]], [rules[1]])
        self.assertEqual([r["n"] for r in rules], ["a", "b", "c"])

    def test_find_all(self):
        lines = ["Key.a=1", "", "key.key=ｱ.key", "keyxa"]
        self.assertEqual(core.find_all(lines, "KEY"), [(0, 0, 3), (2, 0, 3), (2, 4, 7), (2, 10, 13), (3, 0, 3)])
        self.assertEqual(core.find_all(lines, "key."), [(0, 0, 4), (2, 0, 4)])  # 記号はそのままの文字として探す
        self.assertEqual(core.find_all(lines, ""), [])
        self.assertEqual(core.find_all(lines, "ない"), [])


class SaveTest(Base):
    def test_waits_while_file_is_in_use(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "settings.json")
            core.save_settings(p, core.default_settings())
            f = open(p, "rb")  # Windows では、開いている間は置き換えに失敗する
            threading.Timer(0.3, f.close).start()
            changed = core.default_settings()
            changed["base_ear"] = "x"
            core.save_settings(p, changed)
            self.assertEqual(core.load_settings(p), changed)
            self.assertEqual(os.listdir(d), ["settings.json"])


class EarTest(Base):
    def setUp(self):
        self.data = make_sample.build()
        self.files = core.config_files(self.data)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.s = core.default_settings()
        self.s["places"] = copy.deepcopy(P)
        self.s["base_ear"] = os.path.join(tmp.name, "base.ear")
        put_all(self.s, os.path.join(tmp.name, "output"))
        with open(self.s["base_ear"], "wb") as f:
            f.write(self.data)
        self.s["rules"] = core.detect(self.files, A, P)

    def test_detect(self):
        got = [(r["file"].split("/")[-1], r["type"], r["target"], r.get("value"), r.get("nth")) for r in self.s["rules"]]
        self.assertCountEqual(got, [
            ("sample.xml", "xml", "path", "AAA/{番号}/BBB", None),
            ("f.xml", "xml", "item", "aaa/{番号}", 0),
            ("f.xml", "xml", "item", "aaa/{番号}", 1),
            ("a.properties", "prop", "path", "CCC/{番号}/DDD", None),
            ("b.properties", "pick", "A", None, None),
            ("c.properties", "pick", "shared.id", None, None),
            ("c.properties", "pick", "env.id", None, None),
            ("d.properties", "prop", "id", "EEE-{番号}", None),
            ("lib.properties", "prop", "build", "{番号}", None),
        ])

    def test_guess_place(self):
        self.assertIs(core.guess_place(self.files, P), A)
        for b in P:
            made = core.read_bytes(core.create(self.data, self.files, self.s, b, "本番", "メイン"))
            self.assertIs(core.guess_place(core.config_files(made), P), b)
        self.assertIsNone(core.guess_place({"a.properties": b"x=1"}, P))
        self.assertIsNone(core.guess_place(self.files, []))

    def test_candidates(self):
        full, self.s["rules"] = self.s["rules"], []
        self.assertEqual(core.candidates(self.files, A, self.s), full)
        self.s["rules"] = copy.deepcopy(full[:5])
        self.assertEqual(core.candidates(self.files, A, self.s), full[5:])

    def test_no_code(self):
        self.s["places"][1]["code"] = ""
        self.err("E16", core.plan, self.files, self.s, self.s["places"][1], "検証", "メイン")

    def test_trial(self):
        text = core.decode(self.files[C + "a.properties"])[0]
        rules = [r for r in self.s["rules"] if r["file"].endswith("a.properties")]
        rules += [{"file": "", "type": "prop", "target": "none", "value": ""}, {**rules[0], "enabled": False, "value": "x"}]
        new, errors, _ = core.edit_text(text, rules, B_, "検証", "メイン")
        self.assertEqual((new, list(errors)), (text.replace("11/", "12/"), [1]))
        self.assertEqual(core.line_pairs("a\nb\nc\nd", "a\nx\nd"), (["a", "b", "c", "d"], ["a", "x", "", "d"]))

    def test_diff(self):
        """変わる行だけを、キーと一緒に返す。"""
        _, diff, _ = core.plan(self.files, self.s, B_, "検証", "メイン")
        picked = [d for d in diff if d[0].endswith("c.properties")]
        self.assertEqual(len(picked), 4)
        for _, old, new, key, _ in picked:
            self.assertEqual(old.lstrip("#"), new.lstrip("#"))
            self.assertNotEqual(old, new)
            self.assertTrue(new.lstrip("#").startswith(key))

    def test_all_places(self):
        self.s["rules"] = [r for r in self.s["rules"] if not core.is_library(r["file"])]
        self.s["rules"].append({"file": C + "d.properties", "type": "prop", "target": "site.url",
                                "value": "main-server", "backup": "backup-server", "deploy": "deploy-server"})
        paths = set()
        for env in core.ENVS:
            for site in core.SITES:
                for b in P:
                    p = core.create(self.data, self.files, self.s, b, env, site)
                    paths.add(p)
                    f = {k.split("/")[-1]: core.decode(v, k.endswith("xml"))[0]
                         for k, v in core.config_files(core.read_bytes(p)).items()}
                    self.assertIn(f"<path type=\"x\">AAA/{b['code']}/BBB</path>", f["sample.xml"])
                    self.assertIn("<port>8011</port>", f["sample.xml"])
                    self.assertEqual(active(f["b.properties"], "A"), [f"A={b['code']}"])
                    self.assertEqual(len(active(f["c.properties"])), 1 if b is LAST else 2)
                    self.assertIn({"メイン": "main", "バックアップ": "backup", "デプロイ": "deploy"}[site] + "-server", f["d.properties"])
        self.assertEqual(len(paths), 36)
        self.assertEqual(core.read_bytes(self.s["base_ear"]), self.data)

    def test_same_as_base(self):
        p = core.create(self.data, self.files, self.s, A, "検証", "メイン")
        self.assertEqual(core.compare(self.data, core.read_bytes(p)), [])

    def test_round_trip(self):
        """拠点Bを元にして拠点Aを作ると、最初の EAR と中身が一致する。"""
        made = core.read_bytes(core.create(self.data, self.files, self.s, B_, "本番", "メイン"))
        self.assertEqual(len(core.compare(self.data, made)), 7)
        back = core.create(made, core.config_files(made), self.s, A, "検証", "メイン")
        self.assertEqual(core.compare(self.data, core.read_bytes(back)), [])

    def test_diff_line(self):
        """「確認」の行から設定を開くための行番号が、元のファイルの行と合っている。"""
        diff = core.plan(self.files, self.s, B_, "本番", "メイン")[1]
        self.assertTrue(diff)
        for path, old, _, _, line in diff:
            text = core.decode(self.files[path], path.endswith(".xml"))[0]
            self.assertEqual(core.split_lines(text)[line].strip(), old)

    def test_missing_file_and_no_rules(self):
        self.s["rules"][0]["file"] = "none.xml"
        self.err("E64", core.plan, self.files, self.s, A, "検証", "メイン")
        self.s["rules"] = []
        self.err("E03", core.plan, self.files, self.s, A, "検証", "メイン")

    def test_settings_round_trip(self):
        p = os.path.join(os.path.dirname(self.s["base_ear"]), "settings.json")
        core.save_settings(p, self.s)
        self.assertEqual(core.load_settings(p), self.s)
        with open(p, "w") as f:
            f.write("{")
        self.err("E01", core.load_settings, p)


if __name__ == "__main__":
    unittest.main()
