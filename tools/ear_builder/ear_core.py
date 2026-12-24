"""EAR の中の XML / Properties を拠点ごとに書き換える処理（画面なし）。

標準ライブラリだけで動き、通信はしない。元の EAR には書き込まない。
EAR の中のファイルは「app.war!/WEB-INF/classes/a.properties」の形で表す。
"""
import collections
import difflib
import io
import json
import os
import re
import shutil
import tempfile
import time
import xml.etree.ElementTree as ET
import zipfile
from xml.sax.saxutils import escape, unescape

CODE_MARK, OLD_MARK = "{番号}", "{コード}"  # 値の中の、拠点の番号に変わる部分。OLD_MARK は以前の書き方
ENVS = ("本番", "検証")
ALL_PLACES = "全拠点"  # 条件の拠点が空のとき（拠点を問わないとき）の呼び方
FIRST_ENV = "検証"  # ファイルの画面で、変更後に最初に表示するほう
SITES = ("メイン", "バックアップ", "デプロイ")
BACKUP, DEPLOY = SITES[1:]
USES = (*ENVS, DEPLOY)  # 使う条件で選ぶもの。空なら、すべてで使う
NO_TITLE = "（見出しなし）"
ARCHIVES = (".war", ".jar", ".rar", ".ear")
VERSION = 2

# ルールの種類
XML, PROP, PICK = "xml", "prop", "pick"
OLD_CODE, OLD_NAME = "by_code", "by_name"  # 以前の形。元の EAR を開いたときに PICK に直す


class ToolError(Exception):
    """番号付きのエラー。番号だけで相談できるようにする。"""

    def __init__(self, code, message):
        super().__init__(f"[{code}] {message}")
        self.code, self.message = code, message


# ---------------------------------------------------------------- 設定

def default_settings():
    return {
        "version": VERSION,
        "base_ear": "",
        "outputs": [],  # 出力先 {"env", "site", "place", "dir"}
        "places": [],  # 拠点 {"name": 名前, "code": 番号, "alias": 以前の設定にあった呼び名}
        "rules": [],
    }


def load_settings(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
        data["places"], data["rules"]  # 欠けていたら、空のまま上書きしないように止める
        merged = default_settings()
        merged.update(data)
        merged["version"] = VERSION
        if not isinstance(merged["rules"], list) or not isinstance(merged["places"], list) or not isinstance(merged["outputs"], list):
            raise ValueError
        for r in merged["rules"]:
            r["file"], r["type"]
            for k in ("value", "backup"):
                if r.get(k):
                    r[k] = r[k].replace(OLD_MARK, CODE_MARK)
            if "row" in r:
                r["row"]["head"], r["row"]["desc"], r["row"]["value"] + "", r["row"]["nth"] + r["row"]["of"]
            if "groups" in r:  # 以前の呼び名「共有」で保存した設定も使えるようにする
                r["groups"] = {t: "共通" if k == "共有" else k for t, k in r["groups"].items()}
            for row in r["rows"] if r["type"] == PICK else ():
                row["head"], row["desc"], row["value"], row["keep"]
                for w in row["when"]:
                    w["place"], w["env"], w["site"]
        for b in merged["places"]:
            b["name"], b["code"], b["alias"]
        for o in merged["outputs"]:
            o["env"], o["site"], o["place"], o["dir"] + ""
        _spread_folder(merged)
        return merged
    except (ValueError, TypeError, KeyError, AttributeError, UnicodeDecodeError) as e:
        raise ToolError("E01", "設定ファイルの形式が正しくありません。") from e


def _spread_folder(settings):
    """以前の「まとめて入れるフォルダ」を、1 個ずつの出力先に直す。個別に決めてあったものは、そのまま残す。"""
    folder = settings.pop("output_dir", "")
    if folder:
        for place in settings["places"]:
            for env in ENVS:
                for site in SITES:
                    if own_folder(settings, place, env, site) is None:
                        set_folder(settings, place, env, site, os.path.join(folder, env, site, place["name"]))


def keep_old(path):
    """以前の形の設定なら、直す前に控えを残す。控えがもうあれば何もしない。"""
    copy = os.path.join(os.path.dirname(path), "settings-以前の形.json")
    with open(path, encoding="utf-8-sig") as f:
        old = json.load(f).get("version") != VERSION
    if old and not os.path.exists(copy):
        shutil.copyfile(path, copy)


def digits(text):
    """番号に使える、半角の数字だけにする。全角の数字は半角に直し、ほかの文字は除く。"""
    return re.sub(r"[^0-9]", "", text.translate(str.maketrans("０１２３４５６７８９", "0123456789")))


def check_places(places):
    """拠点の一覧に問題があれば止める。名前はフォルダ名にも使う。"""
    names = [p["name"] for p in places]
    if any(not n or re.search(r'[\\/:*?"<>|]', n) or n[-1] == "." for n in names):
        raise ToolError("E05", '拠点の名前を入れてください。\\ / : * ? " < > | と、最後の「.」は使えません。')
    for p in places:
        if p["code"] != digits(p["code"]):
            raise ToolError("E07", f"{p['name']}の番号を、半角の数字だけにしてください。")
    for label, words in (("名前", [n.lower() for n in names]), ("番号", [p["code"] for p in places if p["code"]])):
        if len(set(words)) < len(words):
            raise ToolError("E06", f"同じ{label}の拠点が 2 つ以上あります。")


def apply_places(settings, places, renamed):
    """拠点の一覧を入れ替える。renamed は {前の名前: 新しい名前}。なくなった拠点の条件と出力先は外す。"""
    names = {p["name"] for p in places}
    settings["places"] = places
    for r in settings["rules"]:
        for row in r.get("rows", ()):
            for w in row["when"]:
                w["place"] = renamed.get(w["place"], w["place"])
            row["when"] = [w for w in row["when"] if w["place"] in names or not w["place"]]
    for o in settings["outputs"]:
        o["place"] = renamed.get(o["place"], "")
    settings["outputs"] = [o for o in settings["outputs"] if o["place"] in names]


def replace_file(tmp, path):
    """tmp を path に置き換える。

    Windows では、ウイルス対策や同期のソフトが直前のファイルを一瞬つかんでいて
    失敗することがあるため、少し待って繰り返す（合計で約 2 秒まで）。
    """
    for wait in (0.02, 0.05, 0.1, 0.2, 0.4, 0.6, 0.6, None):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


def save_settings(path, settings):
    folder = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(settings, f, ensure_ascii=False, indent=2)
        replace_file(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


# ---------------------------------------------------------------- 文字コード

_CP932 = {"shift_jis", "shift-jis", "sjis", "x-sjis", "windows-31j", "ms932", "cp932"}


def decode(raw, is_xml=False):
    """(文字列, 文字コード) を返す。元のバイト列に戻せないものは扱わない。"""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        raise ToolError("E10", "UTF-16 のファイルには対応していません。")
    tries = ["utf-8", "cp932"]
    if raw.startswith(b"\xef\xbb\xbf"):
        tries = ["utf-8-sig"]
    if is_xml:
        m = re.match(rb"(?:\xef\xbb\xbf)?<\?xml[^>]*?encoding\s*=\s*[\"']([\w.\-]+)", raw)
        name = m.group(1).decode("ascii").lower() if m else "utf-8"
        if name in _CP932:
            declared = "cp932"
        elif name in ("utf-8", "utf8"):
            declared = "utf-8"
        elif name in ("euc-jp", "euc_jp"):
            declared = "euc_jp"
        else:
            raise ToolError("E11", f"XML の文字コード「{name}」には対応していません。")
        if tries == ["utf-8-sig"] and declared != "utf-8":
            raise ToolError("E12", "XML に書かれた文字コードと、実際の文字コードが違います。")
        if tries != ["utf-8-sig"]:
            tries = [declared]
    for enc in tries:
        try:
            text = raw.decode(enc)
            if text.encode(enc) == raw:
                return text, enc
        except UnicodeError:
            pass
    if is_xml:
        raise ToolError("E12", "XML に書かれた文字コードと、実際の文字コードが違います。")
    raise ToolError("E13", "文字コードを判定できません（UTF-8 でも Shift_JIS でもありません）。")


def encode(text, enc):
    try:
        return text.encode(enc)
    except UnicodeEncodeError as e:
        raise ToolError("E14", "このファイルの文字コードでは保存できない文字が、新しい値に入っています。") from e


def _check_value(value):
    if "\n" in value or "\r" in value:
        raise ToolError("E15", "値に改行は使えません。")


# ---------------------------------------------------------------- XML

_ATTRS = r"(?:\s+[^\s=<>/]+\s*=\s*(?:\"[^\"]*\"|'[^']*'))*\s*"


def _mask_xml(text):
    """コメントなどを同じ長さの空白にする（位置をずらさないため）。"""
    return re.sub(r"<!--.*?-->|<!\[CDATA\[.*?\]\]>|<\?.*?\?>",
                  lambda m: re.sub(r"[^\r\n]", " ", m.group()), text, flags=re.S)


def xml_set(text, tag, value, nth=None, of=None, was=None):
    """tag の中身を value にする。同じタグが複数あるときは、nth（0 から）・of（数）・was（元の値の式の一覧）で決める。"""
    _check_value(value)
    masked = _mask_xml(text)
    opens = list(re.finditer(rf"<((?:[\w.\-]+:)?{re.escape(tag)}){_ATTRS}(/?)>", masked))
    if not opens:
        raise ToolError("E20", f"タグ <{tag}> が見つかりません。")
    if nth is None and len(opens) > 1:
        raise ToolError("E21", f"タグ <{tag}> が {len(opens)} 個あります。「変更内容」で、変えるタグを選んでください。")
    if nth is not None and len(opens) != of:
        raise ToolError("E26", f"タグ <{tag}> の数が、登録したときと変わっています。「変更内容」で選び直してください。")
    m = opens[nth or 0]
    if m.group(2):
        raise ToolError("E22", f"タグ <{tag}/> は中身のない書き方なので、書き換えられません。")
    close = re.compile(rf"</{re.escape(m.group(1))}\s*>").search(masked, m.end())
    if not close:
        raise ToolError("E23", f"タグ <{tag}> の終わりが見つかりません。")
    inner = text[m.end():close.start()]
    if "<" in inner:
        raise ToolError("E24", f"タグ <{tag}> の中に、別のタグやコメントが入っています。")
    core = inner.strip()
    lead = inner[:len(inner) - len(inner.lstrip())] if core else ""
    tail = inner[len(inner.rstrip()):] if core else ""
    if nth is not None and not any(re.fullmatch(w, unescape(core)) for w in was):
        raise ToolError("E26", f"{nth + 1} 番目のタグ <{tag}> の値が、登録したときと変わっています。「変更内容」で選び直してください。")
    if unescape(core) == value:
        return text
    result = text[:m.end()] + lead + escape(value) + tail + text[close.start():]
    if _parses(text) and not _parses(result):
        raise ToolError("E25", "書き換えると XML として正しくなくなるため、中止しました。")
    return result


def _parses(text):
    try:
        ET.fromstring(re.sub(r"^\ufeff?\s*<\?xml.*?\?>", "", text, count=1, flags=re.S))
        return True
    except ET.ParseError:
        return False


def xml_spots(text):
    """中が文字だけのタグの一覧。start と end は、文字列の中での範囲。error があるものは書き換えられない。"""
    masked = _mask_xml(text)
    counts, spots = {}, []
    for m in re.finditer(rf"<((?:[\w.\-]+:)?([\w.\-]+)){_ATTRS}(/?)>", masked):
        full, tag = m.group(1), m.group(2)
        nth = counts[tag] = counts.get(tag, -1) + 1
        spot = {"target": tag, "nth": nth, "start": m.start(), "end": m.end(), "value": "", "error": ""}
        if m.group(3):
            spot["error"] = "中身のない書き方のタグなので、変えられません。"
        else:
            stop = text.find("<", m.end())
            close = re.compile(rf"</{re.escape(full)}\s*>").match(text, stop) if stop >= 0 else None
            if close:
                spot["value"], spot["end"] = unescape(text[m.end():stop].strip()), close.end()
            elif masked[stop:stop + 1] == "<":
                continue  # 中に別のタグがあるもの
            else:
                spot["error"] = "タグの中にコメントなどが入っているので、変えられません。"
        spots.append(spot)
    for spot in spots:
        spot["of"] = counts[spot["target"]] + 1
    return spots


# ---------------------------------------------------------------- Properties

_ACTIVE = re.compile(r"^(\s*)((?:\\.|[^\s=:#!\\])(?:\\.|[^\s=:\\])*)(\s*[=:]\s*|\s+)(.*)$")
_COMMENTED = re.compile(r"^(\s*)([#!]+[ \t]*)([^\s=:#!]+)(\s*=\s*)(.*)$")
_RULER = re.compile(r"^\s*[#!]+\s*[=\-*#]{3,}\s*$")


class Line:
    """Properties の 1 行。kind は kv / off（コメントになった設定）/ comment / blank / cont。"""

    def __init__(self, raw, continued):
        self.body = raw.rstrip("\r\n")
        self.eol = raw[len(self.body):]
        self.key = self.value = None
        slashes = len(self.body) - len(self.body.rstrip("\\"))
        self.open = False
        if continued:
            self.kind = "cont"
            self.open = slashes % 2 == 1
            return
        if not self.body.strip():
            self.kind = "blank"
            return
        if self.body.lstrip()[0] in "#!":
            m = _COMMENTED.match(self.body)
            self.kind = "off" if m and not _RULER.match(self.body) else "comment"
        else:
            m = _ACTIVE.match(self.body)
            self.kind = "kv" if m else "comment"
            self.open = slashes % 2 == 1
        if m and self.kind in ("kv", "off"):
            self.key, self.value = m.group(m.lastindex - 2), m.group(m.lastindex)
            self.head = self.body[:len(self.body) - len(self.value)]
        self.long = slashes % 2 == 1

    def guard(self):
        if self.long:
            raise ToolError("E30", f"「{self.key}」は複数行にわたる値なので、書き換えられません。")

    def set_on(self, on):
        if on and self.kind == "off":
            self.guard()
            m = _COMMENTED.match(self.body)
            self.body = m.group(1) + self.body[m.end(2):]
            self.kind = "kv"
        elif not on and self.kind == "kv":
            self.guard()
            self.body = "#" + self.body
            self.kind = "off"


def split_lines(text):
    """改行を付けたまま、1 行ずつに分ける。"""
    return re.findall(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+", text)


def parse_props(text):
    lines, cont = [], False
    for raw in split_lines(text):
        ln = Line(raw, cont)
        cont = ln.open
        lines.append(ln)
    return lines


def join_props(lines):
    return "".join(ln.body + ln.eol for ln in lines)


def unescape_u(s):
    return re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), s)


def escape_u(s):
    """ASCII でない文字を、\\u3042 の形にする。"""
    return "".join(c if c.isascii() else "".join(
        "\\u%04x" % int.from_bytes(c.encode("utf-16-be")[i:i + 2], "big") for i in range(0, len(c.encode("utf-16-be")), 2)) for c in s)


def prop_line(lines, rule):
    """値を変えるルールが指す行。

    row（行の目印）があれば、見出し・説明・値で探し、行がずれても追いかける。なければ、そのキーの有効な 1 行。
    """
    key, row = rule["target"], rule.get("row")
    if row:
        rows = key_rows(sections(lines), key)
        good = [i for i, (title, desc, ln) in enumerate(rows) if (title, desc) == (row["head"], row["desc"])
                and any(re.fullmatch(p, ln.value) for p in known_values(rule, row["value"]))]
        if len(good) != 1:  # 同じ内容の行が複数あるときは、数が変わっていなければ順番で決める
            good = [i for i in good if i == row["nth"] and len(rows) == row["of"]]
        if not good:
            raise ToolError("E43", f"「{key}」の行が、登録したときと変わっています。「変更内容」でこのキーを開き、確かめてください。")
        return rows[good[0]][2]
    hits = [ln for ln in lines if ln.kind == "kv" and ln.key == key]
    if not hits:
        raise ToolError("E31", f"有効な設定「{key}」が見つかりません。")
    if len(hits) > 1:
        raise ToolError("E32", f"有効な設定「{key}」が {len(hits)} 個あります。「変更内容」で、変える行を選び直してください。")
    return hits[0]


def known_values(rule, was):
    """元の値とみなす形。元の EAR が、このツールで作ったほかの拠点のものでもよいように、登録した値の形も含める。"""
    return [re.escape(was)] + [re.escape(v).replace(re.escape(CODE_MARK), ".+") for v in (rule.get("value"), rule.get("backup"), rule.get("deploy")) if v]


def row_mark(secs, key, nth):
    """そのキーの nth 番目の行を、あとで見つけるための目印。"""
    rows = key_rows(secs, key)
    title, desc, ln = rows[nth]
    return {"head": title, "desc": desc, "value": ln.value, "nth": nth, "of": len(rows)}


def prop_values(text):
    """有効な行が 1 つだけのキーと値の一覧。"""
    found, counts = {}, {}
    for ln in parse_props(text):
        if ln.kind == "kv":
            counts[ln.key] = counts.get(ln.key, 0) + 1
            if not ln.long:
                found[ln.key] = ln.value
    return {k: v for k, v in found.items() if counts[k] == 1}


def _code(code):
    """番号を探す式。数字なら、前後に別の数字が続くものは含めない（8011 は 11 とみなさない）。"""
    return rf"(?<!\d){re.escape(code)}(?!\d)" if code.isdigit() else re.escape(code)


def has_code(value, code):
    return bool(code) and re.search(_code(code), value) is not None


def put_mark(value, code):
    """値の中の番号を {番号} に置き換える。"""
    return re.sub(_code(code), CODE_MARK, value) if code else value


def _codes_in(value, places):
    return [b["code"] for b in places if has_code(value, b["code"])]


def sections(lines):
    """見出し（罫線で挟まれたコメント）ごとに [(見出し, [(説明, [行])])] を返す。"""
    result, seen = [], {}
    title, entries, desc, rows = NO_TITLE, [], [], []
    gap = False  # 説明のあとに空行があったか

    def end_entry():
        nonlocal desc, rows
        if rows:
            entries.append((unescape_u(" ".join(desc)), rows))
        desc, rows = [], []

    def end_section():
        end_entry()
        if entries:
            seen[title] = seen.get(title, 0) + 1
            name = title if seen[title] == 1 else f"{title} ({seen[title]})"
            result.append((name, entries))

    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.kind == "comment" and _RULER.match(ln.body):
            j = i + 1
            while j < len(lines) and lines[j].kind in ("comment", "off") and not _RULER.match(lines[j].body):
                j += 1
            if i + 1 < j < len(lines) and _RULER.match(lines[j].body):
                end_section()
                title = unescape_u(" ".join(x.body.strip().lstrip("#!").strip() for x in lines[i + 1:j]))
                entries = []
                i = j + 1
                continue
            end_entry()
        elif ln.kind == "blank":
            if rows:
                end_entry()
            gap = True  # 説明と設定の間の空行は、つながっているとみなす
        elif ln.kind == "comment":
            if rows or gap:
                end_entry()
            gap = False
            desc.append(ln.body.strip().lstrip("#!").strip())
        elif ln.kind in ("kv", "off"):
            rows.append(ln)
        i += 1
    end_section()
    return result


def _names_in(desc, places):
    """説明コメントに書かれた拠点。「拠点AB」と書かれていれば「拠点A」には数えない。"""
    hits = [(b["alias"] or b["name"], b["name"]) for b in places if (b["alias"] or b["name"]) in desc]
    return [name for word, name in hits if not any(word != w and word in w for w, _ in hits)]


def _enough(n, places):
    """拠点ごとに並んでいるとみなせる数か。"""
    return n >= min(3, max(2, len(places)))


def guess_method(entries, places):
    """見出しの中で拠点を見分ける方法。違う番号が並んでいれば code、なければ name。"""
    codes = [x[0] for _, rows in entries for r in rows if len(x := _codes_in(r.value, places)) == 1]
    return "code" if _enough(len(set(codes)), places) and len(set(codes)) == len(codes) else "name"


def _owners(entries, places, method):
    """[(拠点名の一覧, [行])] を返す。"""
    if method == "name":
        return [(_names_in(desc, places), rows) for desc, rows in entries]
    by_code = {b["code"]: b["name"] for b in places}
    result = []
    for desc, rows in entries:
        codes = [_codes_in(r.value, places) for r in rows]
        single = {x[0] for x in codes if len(x) == 1}
        if desc and len(single) == 1 and all(len(x) <= 1 for x in codes):
            result.append(([by_code[single.pop()]], rows))  # 1 つの説明の下は、まとめて 1 つの拠点
        else:
            result += [([by_code[x[0]]] if len(x) == 1 else [], [r]) for r, x in zip(rows, codes)]
    return result


def _only(entries, key):
    """グループの中から、そのキーの行だけを取り出す。"""
    kept = [(desc, [r for r in rows if r.key == key]) for desc, rows in entries]
    return [(desc, rows) for desc, rows in kept if rows]


def _one_of(words, *texts):
    """texts を順に見て、words のうち 1 つだけが書かれていれば、それを返す。"""
    for text in texts:
        hits = [w for w in words if w in text]
        if hits:
            return hits[0] if len(hits) == 1 else ""
    return ""


def _row(title, desc, line, when=(), keep=False):
    """使う行を選ぶルールの 1 行分。when が空なら、いつもコメントにする。keep なら触らない。"""
    return {"head": title, "desc": desc, "value": line.value, "keep": keep, "when": list(when)}


def _ident(row):
    return row["head"], row["desc"], row["value"]


def _when(names, env="", site=""):
    return [{"place": n, "env": env, "site": site} for n in names]


def use_of(when):
    """条件の、拠点以外の部分を USES の言葉で返す。すべてで使うなら空。以前の形なら「本番・メイン」のような、USES にない言葉になる。"""
    return "・".join(x for x in (when["env"], when["site"]) if x)


def set_use(when, use):
    """条件の、拠点以外の部分を変える。use は USES のどれかか、空。"""
    when.update(env=use if use in ENVS else "", site=use if use == DEPLOY else "")


def key_rows(secs, key):
    """そのキーの行を、書かれた順に [(見出し, 説明, 行)] で返す。"""
    return [(title, desc, r) for title, entries in secs for desc, rows in entries for r in rows if r.key == key]


def by_key(secs):
    """sections の結果を、キーごとに {キー: [(見出し, [(説明, [行])])]} に分ける。"""
    out = {}
    for title, entries in secs:
        for desc, rows in entries:
            mine = {}
            for r in rows:
                mine.setdefault(r.key, []).append(r)
            for key, part in mine.items():
                parts = out.setdefault(key, [])
                if not parts or parts[-1][0] != title:
                    parts.append((title, []))
                parts[-1][1].append((desc, part))
    return out


def guess_rows(secs, key, places):
    """そのキーの行に、読み取れた拠点を仮に割り当てる。拠点が書かれていない見出しの中は、触らないことにする。

    拠点がどこにも書かれておらず、本番、検証、デプロイだけで行が分かれているときは、拠点を問わない条件にする。
    「デプロイ」は説明の文にも出やすい言葉なので、行のすぐ上の説明だけを見る。どの行にも書かれているときと、
    本番のデプロイと検証のデプロイに分かれているときは、デプロイの行とはみなさない。
    """
    parts, by_env, rows = [], [], key_rows(secs, key)
    envs = {_one_of(ENVS, title, desc) for title, desc, _ in rows if DEPLOY in desc}
    deploy = not all(DEPLOY in desc for _, desc, _ in rows) and not envs >= set(ENVS)
    for title, entries in secs:
        entries = _only(entries, key)
        if not entries:
            continue
        by_code = {b["code"]: b["name"] for b in places}
        names = {id(r): n for n, rows in _owners(entries, places, guess_method(entries, places)) for r in rows}
        part, reads = [], []
        for desc, rows in entries:
            env, site = ("", DEPLOY) if deploy and DEPLOY in desc else (_one_of(ENVS, title, desc), "")
            for r in rows:
                codes = _codes_in(r.value, places)
                found = names[id(r)] or _names_in(desc, places) or ([by_code[codes[0]]] if len(codes) == 1 else [])
                part.append(_row(title, desc, r, _when(found, env, site)))
                reads.append((env, site))
        parts.append(part)
        by_env.append(reads)
    if any(r["when"] for part in parts for r in part):
        for part in parts:
            if not any(r["when"] for r in part):
                for r in part:
                    r["keep"] = True
    elif len({x for reads in by_env for x in reads if any(x)}) > 1:
        for part, reads in zip(parts, by_env):
            for r, x in zip(part, reads):
                if any(x) and reads.count(x) == 1:
                    r["when"] = _when([""], *x)
    return [r for part in parts for r in part]


def new_pick(path, key, secs):
    """使う行を選ぶルールを、すべての行を触らない形で作る。"""
    return {"enabled": True, "file": path, "type": PICK, "target": key, "rows": [_row(*x, keep=True) for x in key_rows(secs, key)]}


def fit_rows(rule, secs):
    """元の EAR の行が変わったとき、今の行に合わせる。同じ行の割り当ては残し、新しい行は空にする。"""
    saved = {}
    for r in rule["rows"]:
        saved.setdefault(_ident(r), []).append(r)
    now = [_row(*x) for x in key_rows(secs, rule["target"])]
    count = collections.Counter(map(_ident, now))
    same = {k for k, rows in saved.items() if len(rows) == count[k]}  # 数が変わると、どれがどれか決められない
    return [saved[k].pop(0) if (k := _ident(r)) in same else r for r in now]


def is_current(rule, secs):
    """登録したときと、行の内容が同じか。場所がずれただけなら同じとみなす。"""
    return collections.Counter(map(_ident, rule["rows"])) == collections.Counter(
        _ident(_row(*x)) for x in key_rows(secs, rule["target"]))


def _hits(rows, place, env, site):
    """条件に合う行。デプロイ用では、「デプロイ」と決めた行が合えばそれだけにし、なければほかの行を使う。"""
    def fit(*sites):
        return [r for r in rows if not r["keep"] and any(
            w["place"] in ("", place) and w["env"] in ("", env) and w["site"] in sites for w in r["when"])]

    return site == DEPLOY and fit(site) or fit("", site)


def pick_lines(secs, rule, place, env, site):
    """使う行を選ぶルールの結果を ([(行, 有効にするか)], [(種類, 注意)]) で返す。触らない行は含まない。

    合う行がなければ、すべてコメントにする。注意の種類は none（有効な行がない）と many（有効な行が増えて複数になる）。
    """
    key = rule["target"]
    if not is_current(rule, secs):
        raise ToolError("E43", f"「{key}」の行が、登録したときと変わっています。「変更内容」でこのキーを開き、確かめてください。")
    if not has_rows(rule["rows"]):
        raise ToolError("E45", f"「{key}」の、どの行にも使う条件が付いていません。")
    hits = _hits(rule["rows"], place["name"], env, site)
    if any(n > 1 for n in collections.Counter(r["head"] for r in hits).values()):
        raise ToolError("E46", f"「{key}」で、{place['name']}・{env}・{site}に当てはまる行が 2 つ以上あります。")
    saved, out, left, before = {}, [], 0, 0
    for r in rule["rows"]:
        saved.setdefault(_ident(r), []).append(r)
    for x in key_rows(secs, key):
        r, ln = saved[_ident(_row(*x))].pop(0), x[2]
        before += ln.kind == "kv"
        if r["keep"]:
            left += ln.kind == "kv"
        else:
            on = any(r is h for h in hits)
            if on != (ln.kind == "kv"):
                ln.guard()
            out.append((ln, on))
    notes, after = [], left + len(hits)
    if not after:
        notes.append(("none", f"「{key}」に{place['name']}の行がないため、すべてコメントアウト"))
    elif left and after > max(1, before):
        notes.append(("many", f"「{key}」の有効な行が {after} 行になります。「そのまま」の行も有効なためです"))
    return out, notes


def has_rows(rows):
    """作成できるだけの条件が付いているか。拠点を自分で全部外した行（never）は、付いているとみなす。"""
    return any(not r["keep"] and (r["when"] or r.get("never")) for r in rows)


def _combos(place, pairs):
    """(環境, 用途) の集まりを、使う条件と同じ言葉でまとめる。"""
    pairs = set(pairs)
    if len(pairs) == len(ENVS) * len(SITES):
        return [place]
    out = []
    for e in ENVS:
        if all((e, s) in pairs for s in SITES if s != DEPLOY):
            out.append(f"{place}・{e}")
            pairs -= {(e, s) for s in SITES}
    if all((e, DEPLOY) in pairs for e in ENVS):
        out.append(f"{place}・{DEPLOY}")
        pairs -= {(e, DEPLOY) for e in ENVS}
    return out + [f"{place}・{e}・{s}" for e in ENVS for s in SITES if (e, s) in pairs]


def check_rows(rows, places):
    """割り当ての様子。none は行がない組み合わせ、dup は重なっている組み合わせ、
    both は違う見出しの行が一緒に有効になる組み合わせ、empty はどの行にも条件がないこと。"""
    out = {"none": [], "dup": [], "both": [], "empty": not has_rows(rows)}
    every = []
    for p in places:
        found = {"none": [], "dup": [], "both": []}
        every.append(found)
        for e in ENVS:
            for s in SITES:
                heads = collections.Counter(r["head"] for r in _hits(rows, p["name"], e, s))
                kind = "none" if not heads else "dup" if max(heads.values()) > 1 else "both" if len(heads) > 1 else ""
                if kind:
                    found[kind].append((e, s))
    for kind in ("none", "dup", "both"):
        if len(places) > 1 and all(f[kind] == every[0][kind] for f in every):  # どの拠点も同じなら、1 つにまとめる
            out[kind] = _combos(ALL_PLACES, every[0][kind]) if every[0][kind] else []
        else:
            out[kind] = [x for p, f in zip(places, every) if f[kind] for x in _combos(p["name"], f[kind])]
    return out


# ---------------------------------------------------------------- 以前の形の設定

def _split_old(secs, rule, places):
    """ファイル全体をまとめて扱う、一番古い形のルールを、キーごとに分ける。"""
    by_title = dict(secs)
    keys = []
    for title, kind in rule["groups"].items():
        if title not in by_title:
            raise ToolError("E50", f"見出し「{title}」が見つかりません。")
        if kind != "対象外":
            method = rule.get("by", {}).get(title) or guess_method(by_title[title], places)
            keys += [r.key for names, rows in _owners(by_title[title], places, method) if names for r in rows]
    return [{**rule, "target": key, "by": {}} for key in dict.fromkeys(keys)]


def _convert(secs, rule, places):
    """以前の「コードで切り替える」「グループ別に切り替える」を、使う行を選ぶ形にする。"""
    by_code = {b["code"]: b["name"] for b in places}
    out = []
    for title, entries in secs:
        entries = _only(entries, rule["target"])
        rows = [(desc, r) for desc, rs in entries for r in rs]
        if rule["type"] == OLD_CODE:
            codes = [_codes_in(r.value, places) for _, r in rows]
            keep, env = not any(len(c) == 1 for c in codes), ""
            names = [[by_code[c[0]]] if len(c) == 1 else [] if c else _names_in(desc, places)
                     for c, (desc, _) in zip(codes, rows)]
        else:
            kind = rule["groups"].get(title, "対象外")
            keep, env = kind == "対象外", kind if kind in ENVS else ""
            method = rule.get("by", {}).get(title) or guess_method(entries, places)
            found = {id(r): n for n, rs in _owners(entries, places, method) for r in rs}
            names = [found[id(r)] for _, r in rows]
        out += [_row(title, desc, r, _when(n, env) if len(n) == 1 and not keep else (), keep)
                for n, (desc, r) in zip(names, rows)]
    if not any(r["when"] for r in out):
        raise ToolError("E44", "以前の設定を引き継げません。")
    return {"enabled": rule.get("enabled", True), "file": rule["file"], "type": PICK, "target": rule["target"], "rows": out}


def upgrade_rules(settings, files):
    """以前の形のルールを、使う行を選ぶ形に直す。直せないものは、そのまま残す。変えたら True。"""
    rules, changed = [], False
    for r in settings["rules"]:
        parts = [r]
        if r["type"] in (OLD_CODE, OLD_NAME) and r["file"] in files:
            try:
                secs = sections(parse_props(decode(files[r["file"]])[0]))
                old = [r] if r.get("target") else _split_old(secs, r, settings["places"])
                parts = [_convert(secs, x, settings["places"]) for x in old] or [r]
            except ToolError:
                pass
        for new in parts:
            changed |= new is not r
            twin = next((x for x in rules if x["type"] == PICK == new["type"]
                         and (x["file"], x["target"]) == (new["file"], new["target"])), None)
            if not twin:
                rules.append(new)
            elif len(twin["rows"]) == len(new["rows"]):  # 同じキーを 2 つに分けて登録していたものは、1 つにまとめる
                if twin.get("enabled", True) == new.get("enabled", True):
                    twin["rows"] = [b if a["keep"] else a for a, b in zip(twin["rows"], new["rows"])]
                elif new.get("enabled", True):
                    twin.update(new)
    settings["rules"] = rules
    return changed


# ---------------------------------------------------------------- EAR

def _open(data):
    try:
        return zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise ToolError("E60", "EAR（または中の WAR / JAR）を開けません。壊れている可能性があります。") from e


def read_bytes(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError as e:
        raise ToolError("E61", "ファイルを開けません。場所と、ほかのソフトで使用中でないかを確認してください。") from e


def walk(data, prefix=""):
    """中のファイルをすべて (パス, 中身) で返す。WAR / JAR の中も見る。"""
    with _open(data) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            body = z.read(info)
            path = prefix + info.filename
            if info.filename.lower().endswith(ARCHIVES) and body[:2] == b"PK":
                yield from walk(body, path + "!/")
            else:
                yield path, body


def config_files(data):
    """EAR の中の XML と Properties を {パス: 中身} で返す。"""
    return {p: b for p, b in walk(data) if p.lower().endswith((".xml", ".properties"))}


def rewrite(data, changes):
    """changes の {パス: 新しい中身} だけを差し替えた EAR を返す。"""
    direct, nested = {}, {}
    for path, body in changes.items():
        head, sep, rest = path.partition("!/")
        if sep:
            nested.setdefault(head, {})[rest] = body
        else:
            direct[path] = body
    out, done = io.BytesIO(), set()
    with _open(data) as src, zipfile.ZipFile(out, "w") as dst:
        if any(re.fullmatch(r"META-INF/[^/]+\.SF", n, re.I) for n in src.namelist()):
            raise ToolError("E62", "電子署名付きのため、中身を書き換えると署名が無効になります。")
        dst.comment = src.comment
        for info in src.infolist():
            if not info.filename.isascii() and not info.flag_bits & 0x800:
                raise ToolError("E63", "EAR の中に、名前を正しく扱えないファイルがあります。")
            body, name = src.read(info), info.filename
            if name in direct:
                body = direct[name]
                done.add(name)
            elif name in nested:
                body = rewrite(body, nested[name])
                done.add(name)
            dst.writestr(info, body, compress_type=info.compress_type)
    if done != set(direct) | set(nested):
        raise ToolError("E64", "書き換えるファイルが EAR の中に見つかりません。")
    return out.getvalue()


def compare(a, b):
    """2 つの EAR の中身を比べ、違うファイルを [(パス, 違い)] で返す。"""
    left, right = dict(walk(a)), dict(walk(b))
    diff = []
    for p in sorted(left.keys() | right.keys()):
        if p not in right:
            diff.append((p, "1 つ目だけにある"))
        elif p not in left:
            diff.append((p, "2 つ目だけにある"))
        elif left[p] != right[p]:
            diff.append((p, "中身が違う"))
    return diff


# ---------------------------------------------------------------- 計画と作成

def rule_value(rule, place, site):
    value = rule.get("value", "")
    own = rule.get({BACKUP: "backup", DEPLOY: "deploy"}.get(site))  # なければメインと同じ
    if own is not None:
        value = own
    if CODE_MARK in value and not place["code"]:
        raise ToolError("E16", f"{place['name']}の番号が、拠点の一覧に入っていません。")
    return value.replace(CODE_MARK, place["code"])


def edit_text(text, rules, place, env, site):
    """1 つのファイルを書き換える。(変更後, {rules での番号: エラー}, {番号: [(種類, 注意)]})。エラーのものだけ飛ばす。

    Properties は、どの行のことかをすべて元の中身で決めてから、まとめて変える。先に変えた値で、次の行が探せなくなるのを防ぐ。
    """
    errors, notes, values, picks, lines = {}, {}, [], [], None
    for i, r in enumerate(rules):
        if not r.get("enabled", True):
            continue
        try:
            kind = r["type"]
            if kind == XML:
                text = xml_set(text, r["target"], rule_value(r, place, site), r.get("nth"), r.get("of"),
                               known_values(r, r.get("was", "")))
                continue
            if kind in (OLD_CODE, OLD_NAME):
                raise ToolError("E44", f"「{r.get('target', '')}」は以前の形のままです。「変更内容」で、使う行を選び直してください。")
            if kind not in (PROP, PICK):
                raise ToolError("E02", "設定に、知らない種類の変更があります。")
            if lines is None:
                lines = parse_props(text)
                secs = sections(lines)
            if kind == PICK:
                found, notes[i] = pick_lines(secs, r, place, env, site)
                picks += found
            else:
                ln, value = prop_line(lines, r), rule_value(r, place, site)
                _check_value(value)
                ln.guard()
                values.append((ln, value))
        except ToolError as e:
            errors[i] = e
    if lines is None:
        return text, errors, notes
    ascii_only = text.isascii()  # \u3042 形式のファイルなら、その形式に合わせる
    for ln, value in values:
        ln.body = ln.head + (escape_u(value) if ascii_only else value)
    for ln, on in picks:
        ln.set_on(on)
    return join_props(lines), errors, notes


def put_back(rules, rule, before, after):
    """外したルールを、元の場所に戻す。before と after は、外したときに前と後ろにあったルールの一覧（近い順）。"""
    at = {id(r): i for i, r in enumerate(rules)}
    spot = next((at[id(r)] + 1 for r in before if id(r) in at), None)
    if spot is None:
        spot = next((at[id(r)] for r in after if id(r) in at), len(rules))
    rules.insert(spot, rule)


class Removed:
    """登録を外したルールが、並びのどこにあったかを覚えておき、付け直したときに同じ場所へ戻す。"""

    def __init__(self):
        self.gone = {}  # {場所: [外したルール, 前にあったもの, 後ろにあったもの]}

    def drop(self, rules, rule, spots):
        """外す。spots は、付け直すときの手がかりになる場所（どれか 1 つを押せば、元に戻る）。"""
        full = list(rules)  # 先に外したものも元の場所にあるとみなして、前後を覚える。どの順に付け直してもよい
        for entry in {id(e): e for e in self.gone.values()}.values():
            if not any(r is entry[0] for r in full):
                put_back(full, *entry)
        at = next(i for i, r in enumerate(full) if r is rule)
        entry = [rule, full[:at][::-1], full[at + 1:]]
        for s in spots:
            self.gone.pop(s, None)
            self.gone[s] = entry
        del rules[next(i for i, r in enumerate(rules) if r is rule)]

    def add(self, rules, rule, spot, before=(), after=()):
        """登録する。外したことがなければ、before の次か after の前に入れる。"""
        entry = self.gone.get(spot)
        if not entry:
            return put_back(rules, rule, before, after)
        put_back(rules, rule, *entry[1:])
        self.gone = {k: e for k, e in self.gone.items() if e is not entry}
        for e in self.gone.values():  # 種類を変えて付け直したときは、新しいほうを目印にする
            e[1:] = [[rule if r is entry[0] else r for r in part] for part in e[1:]]


def find_all(lines, word):
    """word が見つかった場所をすべて (行, 始まり, 終わり) で返す。大文字と小文字は区別しない。"""
    if not word:
        return []
    return [(i, *m.span()) for i, line in enumerate(lines) for m in re.finditer(re.escape(word), line, re.IGNORECASE)]


def line_pairs(old, new):
    """変更前の行ごとに、変更後の行を並べる。変更後は、変更前と同じ数になる。"""
    a, b = ([x.rstrip("\r\n") for x in split_lines(t)] for t in (old, new))
    if len(a) == len(b):
        return a, b
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        out += (b[j1:j2] + [""] * (i2 - i1))[:i2 - i1]
    return a, out


def plan(files, settings, place, env, site):
    """({パス: 新しい中身}, [(パス, 変更前の行, 変更後の行, キー, 何行目か)], [(パス, キー, 注意)]) を返す。"""
    rules = [r for r in settings["rules"] if r.get("enabled", True)]
    if not rules:
        raise ToolError("E03", "書き換える場所が登録されていません。「変更内容」で登録してください。")
    by_file, texts, notes, errors = {}, {}, {}, {}
    for i, r in enumerate(rules):
        by_file.setdefault(r["file"], []).append(i)
    for path, mine in by_file.items():
        try:
            if path not in files:
                raise ToolError("E64", "EAR の中に、このファイルがありません。")
            old, enc = decode(files[path], path.lower().endswith(".xml"))
        except ToolError as e:
            errors[mine[0]] = e
            continue
        new, bad, said = edit_text(old, [rules[i] for i in mine], place, env, site)
        texts[path] = old, new, enc
        errors.update({mine[n]: e for n, e in bad.items()})
        notes.update({mine[n]: x for n, x in said.items()})
    if errors:
        first = min(errors)
        err = ToolError(errors[first].code, "")
        err.args = (f"{errors[first]}（{rules[first]['file']}）",)
        raise err from errors[first]
    notes = [(rules[i]["file"], rules[i].get("target", ""), text) for i in sorted(notes) for _, text in notes[i]]
    changes, diff = {}, []
    for path, (old, new, enc) in texts.items():
        if old == new:
            continue
        changes[path] = encode(new, enc)
        if path.lower().endswith(".properties"):
            for n, (a, b) in enumerate(zip(parse_props(old), parse_props(new))):
                if a.body != b.body:
                    diff.append((path, a.body.strip(), b.body.strip(), a.key, n))
            continue
        for n, (a, b) in enumerate(zip(split_lines(old), split_lines(new))):
            if a != b:
                diff.append((path, a.strip(), b.strip(), None, n))
    return changes, diff, notes


def changed_parts(old, new):
    """2 つの行の違う部分を ([(開始, 終了)], [(開始, 終了)]) で返す。数字や単語はまとめて扱う。"""
    a, b = (re.findall(r"\d+|[^\W\d_]+|.", s) for s in (old, new))
    left, right = [], []
    top = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    tail = next((i for i, (x, y) in enumerate(zip(a[top:][::-1], b[top:][::-1])) if x != y), min(len(a), len(b)) - top)
    a1, b1 = a[top:len(a) - tail], b[top:len(b) - tail]  # 前と後ろの同じところを除いてから比べる
    if len(a1) * len(b1) > 40_000:  # とても長い行は、細かく比べると待たされるので、違うところ全体とする
        codes = [("replace", 0, len(a1), 0, len(b1))]
    else:
        codes = difflib.SequenceMatcher(None, a1, b1, autojunk=False).get_opcodes()
    for op, i1, i2, j1, j2 in codes:
        if op == "equal":
            continue
        for spans, words, s, e in ((left, a, i1 + top, i2 + top), (right, b, j1 + top, j2 + top)):
            if s < e:
                start = len("".join(words[:s]))
                spans.append((start, start + len("".join(words[s:e]))))
    return left, right


LONG = 2000  # 画面に出す 1 行の長さの限り。1 万字を超える行は、横に動かすだけで画面が止まるため


def clip(line):
    """とても長い行を、画面に出す長さに切る。"""
    return line if len(line) <= LONG else f"{line[:LONG]} …（長い行のため、{LONG} 文字まで表示）"


def clip_pair(old, new, parts):
    """とても長い行を、違う部分のあたりだけにする。(前, 後, 違う部分) を返す。"""
    if max(len(old), len(new)) <= LONG:
        return old, new, parts
    first = min((s for spans in parts for s, _ in spans), default=0)
    start = first - 100 if first > LONG // 2 else 0
    head = "… " if start else ""
    texts = [head + x[start:start + LONG] + (" …" if len(x) > start + LONG else "") for x in (old, new)]
    move = len(head) - start
    ends = LONG + len(head)
    return *texts, tuple([(s + move, min(e + move, ends)) for s, e in spans if s + move < ends] for spans in parts)


def job_name(env, site, place):
    return f"{env}・{site}・{place['name']}"


def own_folder(settings, place, env, site):
    """決めた出力先。まだなら None。"""
    return next((o["dir"] for o in settings["outputs"]
                 if (o["env"], o["site"], o["place"]) == (env, site, place["name"])), None)


def describe_jobs(names, picks):
    """作るもの {(環境, 用途, 拠点の名前)} を短い文にする。names は登録済みの拠点の名前。"""
    parts = []
    for env in ENVS:
        sites = {site: [n for n in names if (env, site, n) in picks] for site in SITES}
        same = all(x == sites[SITES[0]] for x in sites.values())
        for site in SITES[:1] if same else SITES:
            chosen = sites[site]
            if chosen:
                many = "全拠点" if len(chosen) == len(names) else chosen[0] if len(chosen) == 1 else f"{len(chosen)} 拠点"
                parts.append(f"{env} {many}" if same else f"{env}・{site} {many}")
    if len(parts) > 2:  # 長くなりすぎるときは、環境ごとの数だけにする
        parts = [f"{env} {n} 個" for env in ENVS if (n := sum(p[0] == env and p[2] in names for p in picks))]
    return "、".join(parts)


def clean_folder(text):
    """入力されたフォルダの場所を整える。エクスプローラーの「パスのコピー」は " が付くので外す。"""
    text = text.strip().strip('"').strip()
    return os.path.normpath(text) if text else ""


def set_folder(settings, place, env, site, folder):
    """出力先を決める。空なら、まだ決めていない状態に戻す。"""
    key, folder = (env, site, place["name"]), clean_folder(folder)
    settings["outputs"] = [o for o in settings["outputs"] if (o["env"], o["site"], o["place"]) != key]
    if folder:
        settings["outputs"].append({"env": env, "site": site, "place": place["name"], "dir": folder})


def output_path(settings, place, env, site):
    folder = own_folder(settings, place, env, site)
    if not folder:
        raise ToolError("E72", "出力先が、まだ決まっていないものがあります。")
    return os.path.join(folder, os.path.basename(settings["base_ear"]))


def output_errors(settings, jobs, real=os.path.normpath):
    """出力先に問題があるものを {jobs の何番目か: ToolError} で返す。real は、同じ場所かを比べる前に通す関数。"""
    found, seen = {}, {}
    base = os.path.normcase(real(settings["base_ear"])) if settings["base_ear"] else None
    for i, (env, site, place) in enumerate(jobs):
        folder = own_folder(settings, place, env, site)
        if not folder:
            found[i] = ToolError("E72", "出力先が、まだ決まっていないものがあります。")
        elif not os.path.isabs(folder) or folder.lower().endswith(".ear"):
            found[i] = ToolError("E81", "出力先には、C: などから始まるフォルダの場所を入れてください。")
        else:
            path = os.path.normcase(real(output_path(settings, place, env, site)))
            if path == base:
                found[i] = ToolError("E65", "出力先が元の EAR と同じです。出力先を変えてください。")
            seen.setdefault(path, []).append(i)
    for same in seen.values():
        if len(same) > 1:
            for i in same:
                found.setdefault(i, ToolError("E82", "出力先が同じものがあります。上書きし合わないように、別の場所にしてください。"))
    return dict(sorted(found.items()))


def tmp_prefix(pid):
    """書きかけの EAR に付ける名前。途中で止めたとき、自分が作ったものだけを消せるようにする。"""
    return f"nekonote-{pid}-"


def write_file(path, data):
    """別の名前で最後まで書いてから、入れ替える。途中で失敗しても、前のファイルは変わらない。"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=tmp_prefix(os.getpid()), suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        replace_file(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def same_file(path, data):
    """中身が data と同じか。読めなければ、違うとみなす。"""
    try:
        return read_bytes(path) == data
    except ToolError:
        return False


def write_checked(path, data, old=None):
    """EAR を書いて、読み直して確かめる。違っていたら、前の中身（old）に戻してから知らせる。"""
    try:
        write_file(path, data)
    except OSError as e:
        raise ToolError("E67", "保存できません。出力先と、同じ EAR が使用中でないかを確認してください。") from e
    if same_file(path, data):
        return
    said = "保存した EAR を読み直したところ、内容が違っていました。"
    if old is None:
        raise ToolError("E69", said + "もう一度作成してください。")
    try:
        write_file(path, old)
    except OSError:
        pass
    raise ToolError("E69", said + ("前の EAR に戻しました。" if same_file(path, old) else "前の EAR に戻せませんでした。"))


def create(data, files, settings, place, env, site, notes=None, save=write_checked):
    """1 つ作って保存し、保存先のパスを返す。notes（リスト）を渡すと、注意を足す。save(場所, 中身) で書き込む。"""
    changes, _, said = plan(files, settings, place, env, site)
    if notes is not None:
        notes += [f"{p.split('/')[-1]} {x}" for p, _, x in said]
    path = output_path(settings, place, env, site)
    if os.path.normcase(os.path.realpath(path)) == os.path.normcase(os.path.realpath(settings["base_ear"])):
        raise ToolError("E65", "出力先が元の EAR と同じです。出力先を変えてください。")
    result = rewrite(data, changes) if changes else data
    if {p for p, _ in compare(data, result)} != set(changes):
        raise ToolError("E66", "作成後の確認で、予定外の違いが見つかったため中止しました。")
    save(path, result)
    return path


# ---------------------------------------------------------------- 自動検出

def _values(path, text):
    """[(タグやキー, 値, ルールに足す情報)]"""
    if path.lower().endswith(".xml"):
        return [(x["target"], x["value"], spot_info(x)) for x in xml_spots(text) if not x["error"]]
    return [(k, v, {}) for k, v in prop_values(text).items()]


def spot_info(spot):
    """同じタグが複数あるとき、どれのことかを覚えるための情報。"""
    return {"nth": spot["nth"], "of": spot["of"], "was": spot["value"]} if spot["of"] > 1 else {}


def rule_id(rule):
    """同じ場所のルールかどうかを見分ける目印。"""
    return rule["file"], rule.get("target", ""), rule.get("nth", 0)


def is_library(path):
    return re.search(r"(^|/)lib/[^/]+\.jar!/", path, re.I) is not None


def _readable(files):
    """[(パス, XML か, 文字列)] を返す。ライブラリの中のファイルは最後に回す。"""
    for path in sorted(files, key=lambda p: (is_library(p), p)):
        is_xml = path.lower().endswith(".xml")
        try:
            yield path, is_xml, decode(files[path], is_xml)[0]
        except ToolError:
            continue


def _code_lists(lines, places, skip=()):
    """同じキーで違う番号が並ぶものを {キー: [(行, 番号)]} で返す。"""
    by_key = {}
    for ln in lines:
        if ln.key and ln.key not in skip:
            codes = _codes_in(ln.value, places)
            if len(codes) == 1:
                by_key.setdefault(ln.key, []).append((ln, codes[0]))
    return {k: v for k, v in by_key.items() if _enough(len(v), places) and len({x for _, x in v}) == len(v)}


def guess_place(files, places):
    """元の EAR がどの拠点のものかを中身から判断する。決められなければ None。

    コメントで切り替える部分の「今有効な行」を優先し、なければ値に入っている番号の数で決める。
    """
    strong, weak = {}, {}
    names = {b["code"]: b["name"] for b in places}

    def vote(box, name):
        box[name] = box.get(name, 0) + 1

    for path, is_xml, text in _readable(files):
        if is_library(path):
            continue
        if not is_xml:
            lines = parse_props(text)
            for rows in _code_lists(lines, places).values():
                for ln, code in rows:
                    if ln.kind == "kv":
                        vote(strong, names[code])
            for _, entries in sections(lines):
                for method in ("name", "code"):
                    owned = [(n[0], rows) for n, rows in _owners(entries, places, method) if len(n) == 1]
                    if _enough(len({n for n, _ in owned}), places):
                        for n, rows in owned:
                            if any(r.kind == "kv" for r in rows):
                                vote(strong, n)
        for _, value, _ in _values(path, text):
            codes = _codes_in(value, places)
            if len(codes) == 1:
                vote(weak, names[codes[0]])
    for box in (strong, weak):
        top = sorted(box.items(), key=lambda x: -x[1])
        if top:
            if len(top) > 1 and top[0][1] == top[1][1]:
                return None
            return next(b for b in places if b["name"] == top[0][0])
    return None


def detect(files, place, places):
    """元の EAR の拠点を手がかりに、書き換える場所の候補を作る。"""
    rules = []
    for path, is_xml, text in _readable(files):
        taken = set()
        if not is_xml:
            lines = parse_props(text)
            counts = collections.Counter(ln.key for ln in lines if ln.key)
            for key, secs in by_key(sections(lines)).items():
                if counts[key] < 2:
                    continue
                rows = guess_rows(secs, key, places)
                if _enough(len({w["place"] for r in rows for w in r["when"]} - {""}), places):
                    rules.append({"enabled": True, "file": path, "type": PICK, "target": key, "rows": rows})
                    taken.add(key)
        for target, value, extra in _values(path, text):
            if target not in taken and has_code(value, place["code"]):
                rules.append({"enabled": True, "file": path, "type": XML if is_xml else PROP, "target": target,
                              "value": put_mark(value, place["code"]), "backup": None, **extra})
    return rules


def candidates(files, place, settings):
    """まだ登録していない候補だけを返す。"""
    mine = {rule_id(r) for r in settings["rules"]}
    return [r for r in detect(files, place, settings["places"]) if rule_id(r) not in mine]
