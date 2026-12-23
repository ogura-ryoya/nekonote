"""動作確認用のダミー EAR を作る。中身はすべて架空の値。

使い方: python make_sample.py  →  sample/base.ear ができる
"""
import io
import os
import zipfile

PLACES = [{"name": "拠点" + c, "code": str(i), "alias": ""} for i, c in enumerate("ABCDEF", 11)]

BAR = "#=============================="
C = "app.war!/WEB-INF/classes/"


def by_name(active_env="検証", active="拠点A"):
    out = []
    for title, key, names in (
        ("共通（本番・検証）", "shared.id", PLACES),
        ("本番（本番用）", "env.id", PLACES[:5]),
        ("検証（検証用）", "env.id", PLACES[:5]),
    ):
        out += [BAR, f"# {title}", BAR]
        for i, b in enumerate(names, 1):
            on = b["name"] == active and (title.startswith("共通") or title.startswith(active_env))
            out += [f"#{b['name']}", f"{'' if on else '#'}{key}={title[:2]}-{i}"]
        out.append("")
    return "\r\n".join(out)


def files():
    rows = "\n".join(f"{'' if b['code'] == '11' else '#'}A={b['code']}" for b in PLACES)
    return {
        C + "sample.xml": (
            '<?xml version="1.0" encoding="Shift_JIS"?>\r\n<config>\r\n'
            "  <!-- <path>コメントの中</path> -->\r\n"
            f'  <path type="x">AAA/11/BBB</path>\r\n  <port>8011</port>\r\n</config>\r\n').encode("cp932"),
        C + "a.properties": f"# 接続先\npath=CCC/11/DDD\nport=8011\nmode=release\n".encode(),
        C + "b.properties": f"# 拠点の番号\n{rows}\nother=1\n".encode(),
        C + "c.properties": by_name().encode("cp932"),
        C + "e.properties": (  # 拠点を、コメントの言葉だけで見分けるもの
            "# もも の設定\nkey=ダミー1\n# さくら の設定\n#key=ダミー2\n# つばき の設定\n#key=ダミー3\n").encode(),
        C + "f.xml": b"<list>\n  <item>aaa/11</item>\n  <item>aaa/11</item>\n  <item>bbb</item>\n</list>\n",
        C + "d.properties": f"site.url=main-server\nlabel=\\u62e0\\u70b9\nid=EEE-11\n".encode(),
    }


def build():
    war, ear = io.BytesIO(), io.BytesIO()
    with zipfile.ZipFile(war, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("WEB-INF/web.xml", "<web-app><display-name>dummy</display-name></web-app>")
        for path, body in files().items():
            z.writestr(path.split("!/")[1], body)
        lib = io.BytesIO()
        with zipfile.ZipFile(lib, "w") as j:
            j.writestr("lib.properties", "build=11\n")
        z.writestr("WEB-INF/lib/lib.jar", lib.getvalue(), zipfile.ZIP_STORED)
        z.writestr("WEB-INF/classes/Main.class", bytes(range(256)) * 20)
    with zipfile.ZipFile(ear, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("META-INF/application.xml", "<application><module/></application>")
        z.writestr("app.war", war.getvalue())
    return ear.getvalue()


if __name__ == "__main__":
    folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sample")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "base.ear"), "wb") as f:
        f.write(build())
    print("作成:", os.path.join("sample", "base.ear"))
