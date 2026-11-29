#!/usr/bin/env python3
"""interior-viewer ビルド

使い方:
    start.bat（Windows）／ start.command（Mac）をダブルクリック
    または  python build.py projects/sample-room [--open]
    → dist/sample-room.html ができる（これをブラウザで開く／お客さんに渡す）

物件フォルダの project.yaml と input/ の画像を読み、1つの HTML にまとめる。
寸法はすべて mm。平面の座標は「図面の左上が原点、右へ x、下へ y」。
"""
import sys, json, base64, io, pathlib, re, math, html, difflib, unicodedata

__version__ = "0.3.2"

try:
    import yaml
    import numpy as np
    from PIL import Image, ImageFilter, ImageOps
except ImportError as e:  # pragma: no cover
    sys.exit(f"[NG] 必要なライブラリがありません: {e.name}\n  pip install -r requirements.txt を実行してください")

try:        # iPhone の写真（HEIC）を読むための部品。なくても、JPEG・PNG は読める
    import pillow_heif
    pillow_heif.register_heif_opener()
    HEIC = True
except ImportError:
    HEIC = False

ROOT = pathlib.Path(__file__).resolve().parent
SIDES = ("n", "e", "s", "w")
OPPOSITE = {"n": "s", "s": "n", "e": "w", "w": "e"}
SIDE_JA = {"n": "北", "e": "東", "s": "南", "w": "西"}
TYPE_JA = {"door": "ドア", "sliding": "引き戸", "window": "窓", "opening": "開口"}
YAML_NAMES = ("project.yaml", "project.yml", "project.yaml.txt", "project.yml.txt")

# 項目名。英語の名前と、同じ意味の日本語の名前（どちらで書いてもよい）
KEYS = {
    "top": dict(name="名前", note="説明", ceiling="天井の高さ", wall_thickness="壁の厚み", exterior_wall="外壁の厚み", eye="目の高さ", measure="寸法の基準",
                finishes="仕上げ", defaults="標準", rooms="部屋", openings="開口", objects="物", lights="照明", views="視点", variants="案", todo="確認すること"),
    "finish": dict(name="名前", memo="メモ", color="色", image="画像", tile="実寸の幅", crop="切り出し", flatten=None, seamless=None, mix=None, bump="凹凸",
                   tint="色み", rotate="回転", roughness=None, metalness=None, opacity="透け"),
    "defaults": dict(floor="床", wall="壁", ceiling="天井", door="ドア", frame="枠"),
    "room": dict(id=None, name="名前", rect="位置と大きさ", ceiling="天井の高さ", floor="床", wall="壁", walls="面ごとの壁", ceiling_finish="天井"),
    "opening": dict(type="種類", room="部屋", wall="壁", offset="壁の端から", offset_end="反対の端から", width="幅", height="高さ", sill="床から", hinge="吊元",
                    swing="開き", slide="引く向き", panes="枚数", name="名前", finish="仕上げ", frame="枠", depth="奥行"),
    "object": dict(id=None, name="名前", room="部屋", box="位置と大きさ", z="高さ", finish="仕上げ"),
    "light": dict(type="種類", room="部屋", at="位置", drop="吊り下げ", h="高さ", lumen="明るさ", kelvin="色温度", name="名前"),
    "view": {"name": "名前", "room": "部屋", "from": "立つ位置", "to": "見る先", "fov": "画角", "doors": "ドア"},
    "variant": dict(name="名前", options="選択肢"),
    "option": {"name": "名前", "set": "変える所"},
}
ALIAS = {kind: {ja: en for en, ja in d.items() if ja} for kind, d in KEYS.items()}
ALLKEYS = {k for d in KEYS.values() for k in d} | {ja for d in ALIAS.values() for ja in d}
SIDE_WORDS = {"n": "n north 北 上", "e": "e east 東 右", "s": "s south 南 下", "w": "w west 西 左"}
SIDE_WORDS = {w: s for s, ws in SIDE_WORDS.items() for w in ws.split()}
WORDS = {
    "type": {"door": "door ドア 開き戸 扉", "sliding": "sliding 引き戸 引戸", "window": "window 窓 まど", "opening": "opening 開口 扉なし"},
    "light": {"downlight": "downlight ダウンライト", "pendant": "pendant ペンダント 吊り下げ", "point": "point 点 電球"},
    "swing": {"in": "in 内 内開き 内側", "out": "out 外 外開き 外側"},
    "measure": {"inner": "inner 内寸 内法", "center": "center centre 芯々 芯芯 壁芯 心々"},
    "doors": {"open": "open 開ける 開 true", "closed": "closed close 閉める 閉 false"},
    "surf": {"floor": "floor 床", "ceiling": "ceiling 天井", "wall": "wall 壁"},
}
WORDS = {k: {w: en for en, ws in d.items() for w in ws.split()} for k, d in WORDS.items()}
WARN, LINES = [], {}
UNSURE, CUR = [], [None]     # 確かでない寸法の一覧と、いま読んでいる物（平面図に印を付けるため）


class ProjectError(Exception):
    pass


def fail(msg):
    raise ProjectError(msg)


def warn(msg):
    WARN.append(msg)


def unsure(where, kind, note):
    """確かでない寸法を控える。kind: 仮（値に ? を付けた）/ 未記入（書いていないので既定の値を使った）/ 未入力（todo に書いたメモ）"""
    UNSURE.append({"kind": kind, "where": where, "note": note, "t": CUR[0]})


def guess(v):
    """値の最後の ?（仮の値の印）を外す。戻り値: (値, 印が付いていたか)"""
    if isinstance(v, str) and v.strip().endswith(("?", "？")):
        return v.strip()[:-1].strip(), True
    return v, False


def given(o, key, default, where, note):
    """書いてあればその値、なければ既定の値を使い、「未記入」として控える"""
    if o.get(key) is None:
        unsure(f"{where}.{key}", "未記入", note)
        return default
    return o[key]


def nf(v):
    """全角の英数字・記号を半角にそろえる（文字として読んだ値の比較用）"""
    return unicodedata.normalize("NFKC", str(v)).strip()


def line_of(v):
    n = LINES.get(id(v))
    return f"（{n} 行目）" if n else ""


# ───────────────────────── project.yaml を読む ─────────────────────────
class Loader(yaml.SafeLoader):
    """ふつうの YAML より素直に読む：0700 は 700、yes / no は文字のまま、同じ項目を2回書いたらエラー"""


Loader.yaml_implicit_resolvers = {
    ch: [(tag, rx) for tag, rx in lst if tag.rsplit(":", 1)[-1] not in ("bool", "int", "float", "timestamp")]
    for ch, lst in yaml.SafeLoader.yaml_implicit_resolvers.items()}
Loader.add_implicit_resolver("tag:yaml.org,2002:bool", re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF"))
Loader.add_implicit_resolver("tag:yaml.org,2002:int", re.compile(r"^[-+]?[0-9]+$"), list("-+0123456789"))
Loader.add_implicit_resolver("tag:yaml.org,2002:float", re.compile(r"^[-+]?(?:[0-9]+\.[0-9]*|\.[0-9]+)$"), list("-+0123456789."))
Loader.add_constructor("tag:yaml.org,2002:int", lambda l, n: int(l.construct_scalar(n)))
Loader.add_constructor("tag:yaml.org,2002:float", lambda l, n: float(l.construct_scalar(n)))


def _yaml_map(loader, node):
    data = {}
    LINES[id(data)] = node.start_mark.line + 1
    yield data
    seen = {}
    for k, _ in node.value:
        key = loader.construct_object(k, deep=True)
        try:
            if key in seen:
                fail(f"{k.start_mark.line + 1} 行目: 「{key}」が2回書かれています（1回目は {seen[key]} 行目）。1つにまとめてください。"
                     "コピーして増やしたときは、名前（id）を変えてください")
            seen[key] = k.start_mark.line + 1
        except TypeError:
            pass
    data.update(loader.construct_mapping(node, deep=True))


Loader.add_constructor("tag:yaml.org,2002:map", _yaml_map)


def _mask(line):
    """引用符の中と、# より後ろ（コメント）を除いた部分。位置がずれないように、引用符の中は Q で埋める"""
    out, q = [], None
    for i, ch in enumerate(line):
        if q:
            out.append(ch if ch == q else "Q")
            if ch == q:
                q = None
        elif ch in "\"'":
            q = ch
            out.append(ch)
        elif ch == "#" and (i == 0 or line[i - 1] in " \t　"):
            break
        else:
            out.append(ch)
    return "".join(out)


def lint(raw):
    """YAML として読めなかったときに、よくある原因を行ごとに探す。見つかったら (行番号, 説明)"""
    for i, line in enumerate(raw.splitlines(), 1):
        b = _mask(line)
        if "\t" in b:
            return i, "タブが入っています。字下げや間隔は、半角スペースで入れてください"
        if "　" in b:
            return i, "全角のスペースが入っています。半角スペースに打ち直してください（日本語入力を切ってからスペースを打ちます）"
        m = re.search(r"(?:^\s*(?:-\s+)?|[{,]\s*)([^\s:：{}\[\],\"']+)：", b)
        if m:
            return i, f"「{m.group(1)}」の後ろのコロンが全角（：）です。半角の「: 」（コロンと半角スペース）にしてください"
        if re.search(r"[［］｛｝]", b):
            return i, "かっこが全角です。半角の [ ] { } にしてください"
        if re.search(r"\[[^\]]*[，、][^\]]*\]", b):
            return i, "[ ] の中の区切りが全角（、や ，）です。半角のカンマ「, 」にしてください"
        m = re.search(r"(?:^\s*(?:-\s+)?|[{,]\s*)([^\s:{}\[\],\"']+):(?=[^\s}\]])", b)
        if m and (m.group(1) in ALLKEYS or "." in m.group(1)):
            return i, f"「{m.group(1)}:」の後ろに、半角スペースを1つ入れてください（{m.group(1)}: 値）"
        if re.match(r"^\s*-(?=[^\s\-0-9.])", b):
            return i, "行の先頭の「-」の後ろに、半角スペースを1つ入れてください（- { … } や - id: …）"
        if re.search(r"[0-9],[0-9]{3}(?![0-9])", b) and not re.search(r"\[[^\]]*\]", b):
            return i, "数字の途中にカンマがあるようです。桁区切りのカンマは書けません（2,600 → 2600）"
        if sum(b.count(c) for c in "{[") != sum(b.count(c) for c in "}]"):
            return i, "かっこの数が合っていません。{ には }、[ には ] が、同じ行に必要です"
    return None


YAML_JA = [
    ("mapping values are not allowed", "字下げ（行の先頭のスペースの数）が上の行とそろっていないか、値の中に「: 」が入っています。名前に「: 」を入れるときは \"…\" で囲みます"),
    ("could not find expected ':'", "「項目名: 値」の形になっていない行があります（コロンと、その後ろの半角スペースを確かめてください）"),
    ("expected ',' or '}'", "{ } の中のカンマ「, 」が抜けているか、} で閉じていません"),
    ("expected ',' or ']'", "[ ] の中のカンマ「, 」が抜けているか、] で閉じていません"),
    ("expected <block end>", "字下げ（行の先頭のスペースの数）が、同じ並びのほかの行と違います"),
    ("found character '\\t'", "タブが入っています。半角スペースにしてください"),
    ("expected the node content", "カンマが続いているか、値が抜けています"),
    ("found unexpected end of stream", "引用符 \" が閉じていません"),
]


def read_yaml(yml):
    try:
        raw = yml.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        try:
            raw = yml.read_text(encoding="cp932")
        except UnicodeDecodeError:
            fail("文字コードが読めません。メモ帳なら「名前を付けて保存」で、文字コードを UTF-8 にして保存し直してください")
    # 引用符を忘れた色（color: #e6e6e3）は、そのままだと # から後ろがコメントになるので、ここで囲んでおく
    raw = re.sub(r"((?:color|tint|色|色み)\s*:\s*)([#＃][0-9a-fA-F]{3,8})(?=[\s,}]|$)", r'\1"\2"', raw, flags=re.M)
    # 仮の値の印（800? の ?）は、{ } や [ ] の中ではそのまま書けない決まりなので、ここで引用符で囲んでおく
    raw = re.sub(r"""(?<![^\s\[{,:])([^\s,\[\]{}:"'#?？]+)[?？](?=[ \t]*(?:[,\]}]|$|[ \t]#))""", r'"\1?"', raw, flags=re.M)
    src = raw.splitlines()
    for i, line in enumerate(src, 1):
        m = re.match(r"^\s*(?:-\s+)?(name|memo|名前|メモ)\s*:\s*[^\"'#\s][^#]*?\s#\S", line)
        if m:
            warn(f"{i} 行目: {m.group(1)} の値の中の「 #」から後ろは、コメントとして読み飛ばされます。名前に # を入れたいときは \"…\" で囲んでください")
    LINES.clear()
    try:
        P = yaml.load(raw, Loader=Loader)
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        n = mark.line + 1 if mark else None
        found = lint(raw)
        show = lambda k: f"    {k:>4} | {src[k - 1]}" if 1 <= k <= len(src) else ""
        if found:
            fail(f"{found[0]} 行目\n{show(found[0])}\n  {found[1]}")
        prob = str(getattr(e, "problem", "") or e)
        ja = next((j for k, j in YAML_JA if k in prob), "書き方が読めません。projects/sample-room/project.yaml の同じ種類の行と見比べてください")
        if n:
            fail(f"{n} 行目か、その1つ上の行\n" + "\n".join(filter(None, [show(n - 1), show(n)])) + f"\n  {ja}")
        fail(ja)
    if not isinstance(P, dict):
        fail("中身が空か、書き方が違います。projects/sample-room/project.yaml を手本にしてください")
    return P


# ───────────────────────── 入力の確認に使う小さな道具 ─────────────────────────
def as_dict(v, where, kind=None):
    """「項目: 値」の集まりを確かめ、日本語の項目名を英語にそろえて返す"""
    if not isinstance(v, dict):
        fail(f"{where}: 「項目名: 値」の形で書いてください（今の値: {v!r}）")
    if not kind:
        return v
    out = {}
    LINES[id(out)] = LINES.get(id(v))
    for k, val in v.items():
        key = ALIAS[kind].get(nf(k), nf(k))
        if key not in KEYS[kind]:
            ks = str(k)
            if re.fullmatch(r"[0-9]+", ks):
                fail(f"{where}: 数字の途中にカンマがあるようです（…,{ks}）。桁区切りのカンマは書けません（2,600 → 2600）")
            if ":" in ks or "：" in ks:
                fail(f"{where}: 「{ks}」のコロンの後ろに、半角スペースを1つ入れてください")
            if val is None:
                fail(f"{where}: 「{ks}」に値がありません。名前の中にカンマがあるときは、名前を \"…\" で囲んでください")
            names = list(KEYS[kind]) + list(ALIAS[kind])
            near = difflib.get_close_matches(ks, names, 1)
            fail(f"{where}: 「{ks}」という項目はありません" + (f"（「{near[0]}」の書き間違いではありませんか）" if near else f"。使える項目: {', '.join(KEYS[kind])}"))
        if key in out:
            fail(f"{where}: 「{k}」と同じ意味の項目が2回書かれています")
        out[key] = val
    return out


def as_list(v, where):
    if v is None:
        return []
    if not isinstance(v, list):
        fail(f"{where}: 「- 」で始まる行を並べたリストで書いてください")
    return v


def num(v, where, lo=None, hi=None, gt=None):
    v, g = guess(v)
    if g:
        x = num(v, where, lo, hi, gt)
        unsure(where, "仮", f"{x:g}")
        return x
    if isinstance(v, str):   # 全角の数字や、単位つきの書き方も受け付ける
        s = nf(v).replace("ｍ", "m")
        m = re.fullmatch(r"([-+]?[0-9]+(?:\.[0-9]+)?)\s*(mm|cm|m|ミリ|センチ|メートル)?", s)
        if m:
            k = {"cm": 10, "センチ": 10, "m": 1000, "メートル": 1000}.get(m.group(2), 1)
            if k != 1:
                warn(f"{where}: 「{v}」を {float(m.group(1)) * k:g}mm として読みました。寸法は mm の数字だけで書きます")
            v = float(m.group(1)) * k
        elif re.fullmatch(r"[0-9]{1,3}(,[0-9]{3})+", s):
            fail(f"{where}: 桁区切りのカンマは書けません（今の値: {v} → {s.replace(',', '')}）")
    if v is None:
        fail(f"{where}: 値が書かれていません")
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
        fail(f"{where}: 数字を入れてください（今の値: {v!r}）")
    if gt is not None and not v > gt:
        fail(f"{where}: {gt:g} より大きい数字にしてください（今の値: {v:g}）")
    if lo is not None and v < lo:
        fail(f"{where}: {lo:g} 以上にしてください（今の値: {v:g}）")
    if hi is not None and v > hi:
        fail(f"{where}: {hi:g} 以下にしてください（今の値: {v:g}）")
    return float(v)


def size(v, where, ng, lo=None, hi=None, what="寸法"):
    """mm の寸法。ありえない小ささはエラー、ふつうの範囲を外れたら注意（m や cm で書いた疑い）"""
    x = num(v, where, gt=0)
    hint = f"寸法は mm で書きます（80cm なら 800、2.4m なら 2400）"
    if x < ng:
        fail(f"{where}: {x:g} は{what}として小さすぎます。{hint}")
    if (lo is not None and x < lo) or (hi is not None and x > hi):
        warn(f"{where}: {x:g}mm は、{what}としてはあまりない大きさです。{hint}。合っていれば、このままでかまいません")
    return x


def nums(v, n, where, hint):
    if isinstance(v, list) and any(isinstance(x, str) and re.search("[、，]", x) for x in v):
        fail(f"{where}: 数字の区切りが全角（、や ，）です。半角のカンマ「, 」にしてください（今の値: {v!r}）")
    if not (isinstance(v, list) and len(v) == n):
        fail(f"{where}: {hint} の{n}つの数字を、[ ] で囲んで書いてください（今の値: {v!r}）")
    names = [t.strip() for t in hint.strip("[]").split(",")]
    return [num(x, f"{where} の{names[i]}" if len(names) == n else where) for i, x in enumerate(v)]


def text(v, where, default=None):
    if v is None:
        if default is None:
            fail(f"{where}: 書かれていません")
        return default
    if isinstance(v, (dict, list)):
        fail(f"{where}: 文字で書いてください（今の値: {v!r}）")
    return str(v)


def flag(v, where, default):
    if v is None:
        return default
    if not isinstance(v, bool):
        fail(f"{where}: true か false で書いてください（今の値: {v!r}）")
    return v


def word(v, table, where, default, hint):
    """決まった言葉から選ぶ項目。日本語や大文字でも受け付ける"""
    if v is None:
        return default
    v, g = guess(v)
    s = nf(v).lower() if not isinstance(v, bool) else str(v).lower()
    if s not in table:
        fail(f"{where}: {hint} のどれかにしてください（今の値: {v!r}）")
    if g:
        unsure(where, "仮", str(v))
    return table[s]


def color(v, where):
    if v is None:
        fail(f"{where}: 色が読めません。\"#e6e6e3\" のように書いてください")
    s = nf(v).strip("“”\"' ")
    if re.fullmatch(r"[0-9a-fA-F]{6}", s):
        s = "#" + s
    if re.fullmatch(r"#[0-9a-fA-F]{3}", s):
        s = "#" + "".join(c * 2 for c in s[1:])
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", s):
        fail(f"{where}: 色は \"#e6e6e3\" のような # と6桁で書いてください（今の値: {v!r}）。色の名前（white など）は使えません")
    return s.lower()


# ───────────────────────── 見本画像の取り込み ─────────────────────────
def find_image(pdir, rel, where):
    rel = rel.replace("\\", "/")
    for base in (pdir / "input", pdir):
        if (base / rel).is_file():
            return base / rel
    files = [f for f in (pdir / "input").rglob("*") if f.is_file() and f.name != ".gitkeep"] if (pdir / "input").is_dir() else []
    same = [f for f in files if f.name.lower() == pathlib.PurePosixPath(rel).name.lower()]
    if len(same) == 1:      # 大文字・小文字の違いや、置いたフォルダの違いは、1つに決まるなら拾う
        return same[0]
    have = ", ".join(sorted(str(f.relative_to(pdir / "input")).replace("\\", "/") for f in files)[:12]) or "（何もありません）"
    fail(f"{where}.image: 画像が見つかりません: input/{rel}\n  input フォルダにある画像: {have}")


def process_image(path, where, crop=None, flatten=True, seamless=True, max_px=1024):
    """見本画像 → 貼れるテクスチャ。
    crop      [左, 上, 右, 下]（px。4つとも 0〜1 の小数なら割合）
    flatten   撮影時の光のムラ（片側だけ明るい等）を取り除く
    seamless  上下左右がつながるようにする（並べても継ぎ目が見えない）
    戻り値: (JPEG の data URI, 平均色 #rrggbb, 縦/横の比)
    """
    try:
        im = Image.open(path)
        im = ImageOps.exif_transpose(im)          # スマホの写真の向きを直す
        if im.mode in ("RGBA", "LA", "P"):        # 透明な部分は白にする
            im = im.convert("RGBA")
            bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
            im = Image.alpha_composite(bg, im)
        im = im.convert("RGB")
    except Image.DecompressionBombError:
        fail(f"{where}: 画像が大きすぎます。長い辺を 8000px 以下に縮めてから入れてください")
    except Exception:
        ext = path.suffix.lower()
        need = ("HEIC（iPhone の写真）を読む部品が入っていません。もう一度 start をダブルクリックすると、自動で入ります"
                "（コマンドで使っている人は pip install -r requirements.txt）")
        broken = "HEIC の写真として読めませんでした。ファイルが壊れていないか確かめるか、JPEG に書き出してから入れてください"
        how = {".heic": broken if HEIC else need, ".heif": broken if HEIC else need,
               ".pdf": "PDF は読めません。画面を切り取って、PNG か JPEG で保存してから入れてください"}.get(ext, "JPEG か PNG の画像を入れてください")
        fail(f"{where}: 画像として読めません: {path.name}\n  {how}")
    if crop is not None:
        l, t, r, b = nums(crop, 4, where + ".crop", "[左, 上, 右, 下]")
        if all(0 <= v <= 1 for v in (l, t, r, b)):
            l, r, t, b = l * im.width, r * im.width, t * im.height, b * im.height
        if not (0 <= l < r <= im.width + .5 and 0 <= t < b <= im.height + .5):
            fail(f"{where}.crop: 画像（{im.width}×{im.height}px）の中に収まる [左, 上, 右, 下] にしてください。割合で書くときは4つとも 0〜1 にします")
        if r - l < 8 or b - t < 8:
            fail(f"{where}.crop: 切り出す範囲が小さすぎます")
        im = im.crop((int(l), int(t), int(r), int(b)))
    if max(im.size) > max_px:
        k = max_px / max(im.size)
        im = im.resize((max(8, round(im.width * k)), max(8, round(im.height * k))), Image.LANCZOS)
    a = np.asarray(im).astype(np.float64)
    mean = a.reshape(-1, 3).mean(0)
    if flatten:
        rad = max(4, min(im.size) * 0.25)
        bl = np.asarray(im.filter(ImageFilter.GaussianBlur(rad))).astype(np.float64)
        a = a / np.maximum(bl, 1.0) * bl.reshape(-1, 3).mean(0)
    if seamless:
        # 横→縦の順に、半分ずらした自分自身と混ぜる。端ではずらした側（＝元の中央で、つながっている）を使う
        for axis in (1, 0):
            n = a.shape[axis]
            p = np.arange(n) / n
            m = np.clip(np.minimum(p, 1 - p) * 2 * 2.0, 0, 1)
            m = m[None, :, None] if axis == 1 else m[:, None, None]
            a = a * m + np.roll(a, n // 2, axis) * (1 - m)
    a = a - a.reshape(-1, 3).mean(0) + mean          # 平均色は元の画像のまま
    out = Image.fromarray(np.rint(a).clip(0, 255).astype("uint8"))
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=85)
    avg = "#%02x%02x%02x" % tuple(int(round(v)) for v in mean)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode(), avg, out.height / out.width


def load_finishes(P, pdir):
    out = {}
    fin = P.get("finishes")
    if not isinstance(fin, dict) or not fin:
        fail("finishes: 仕上げを1つ以上書いてください")
    for fid, f in fin.items():
        fid = str(fid)
        where = f"finishes.{fid}"
        if not isinstance(f, dict):
            fail(f"{where}: color（色）か image（見本画像）を書いてください")
        f = as_dict(f, where, "finish")
        o = {
            "name": text(f.get("name"), where + ".name", fid),
            "memo": text(f.get("memo"), where + ".memo", ""),
            "roughness": num(f.get("roughness", 0.85), where + ".roughness", 0, 1),
            "metalness": num(f.get("metalness", 0.0), where + ".metalness", 0, 1),
            "opacity": num(f.get("opacity", 1.0), where + ".opacity", 0.05, 1),
        }
        if f.get("image") is not None:
            if "color" in f:
                warn(f"{where}: color と image の両方があります。image を使い、color は使いません（色を少し変えたいときは tint）")
            ip = find_image(pdir, text(f["image"], where + ".image"), where)
            if "tile" in f:
                tile = size(f["tile"], where + ".tile", 10, lo=100, what="見本の実寸の幅")
            else:
                tile = 600.0
                unsure(where + ".tile", "未記入", "見本の写真の実寸の幅（tile）を書いていないので、横幅＝600mm として貼りました")
            rot = num(f.get("rotate", 0), where + ".rotate")
            if rot not in (0, 90):
                fail(f"{where}.rotate: 0 か 90 にしてください（今の値: {rot:g}）")
            uri, avg, aspect = process_image(ip, where, f.get("crop"), flag(f.get("flatten"), where + ".flatten", True),
                                             flag(f.get("seamless"), where + ".seamless", True))
            o.update(image=uri, avg=avg, tile=[tile / 1000, tile * aspect / 1000], rotate=int(rot),
                     color=color(f["tint"], where + ".tint") if "tint" in f else "#ffffff",
                     bump=num(f.get("bump", 0), where + ".bump", 0, 20), mix=flag(f.get("mix"), where + ".mix", True))
        elif "color" in f:
            c = color(f["color"], where + ".color")
            o.update(color=c, avg=c)
        else:
            fail(f"{where}: color（色）か image（見本画像）のどちらかが必要です")
        out[fid] = o
    return out


# ───────────────────────── project.yaml の確認と整形 ─────────────────────────
def build_project(pdir, yml):
    P = as_dict(read_yaml(yml), "いちばん外側", "top")
    finishes = load_finishes(P, pdir)
    fin_names = {}
    for fid, f in finishes.items():
        fin_names.setdefault(f["name"], []).append(fid)

    def fin(fid, where):
        if isinstance(fid, (dict, list)) or fid is None:
            fail(f"{where}: 仕上げの id を書いてください")
        s = str(fid)
        if s in finishes:
            return s
        if len(fin_names.get(s, [])) == 1:      # 名前で書いてあっても、1つに決まるなら受け付ける
            return fin_names[s][0]
        near = difflib.get_close_matches(s, list(finishes), 1)
        fail(f"{where}: 仕上げ「{s}」が finishes にありません" + (f"（「{near[0]}」の書き間違いではありませんか）" if near else f"。使える id: {', '.join(finishes)}"))

    D = as_dict(P.get("defaults") or {}, "defaults", "defaults")
    for k in ("floor", "wall", "ceiling"):
        if k not in D:
            fail(f"defaults.{k}: 標準の仕上げを指定してください")
        D[k] = fin(D[k], f"defaults.{k}")
    for k in ("door", "frame"):
        D[k] = fin(D.get(k, D["wall"]), f"defaults.{k}")
    H0 = size(given(P, "ceiling", 2400, "全体", "天井の高さを書いていないので、2400 としました"), "ceiling", 1000, 1800, 4000, "天井の高さ")
    T0 = num(given(P, "wall_thickness", 100, "全体", "部屋の間の壁の厚みを書いていないので、100 としました") if len(as_list(P.get("rooms"), "rooms")) > 1 else P.get("wall_thickness", 100),
             "wall_thickness", gt=0, hi=400)
    TE = num(P.get("exterior_wall", 150), "exterior_wall", gt=0, hi=600)
    eye = size(P.get("eye", 1500), "eye", 100, 800, 2000, "目の高さ")
    if P.get("exterior_wall") is None and nf(P.get("measure") or "") in [w for w, m in WORDS["measure"].items() if m == "center"]:
        unsure("全体.exterior_wall", "未記入", "外壁の厚みを書いていないので、150 としました（壁芯の寸法から内寸を出すのに使います）")
    for i, memo in enumerate(as_list(P.get("todo"), "todo")):
        unsure(f"todo の {i + 1} 番目", "未入力", text(memo, f"todo の {i + 1} 番目"))
    center = word(P.get("measure"), WORDS["measure"], "measure", "inner", "inner（内寸）/ center（壁芯）") == "center"
    name = text(P.get("name"), "name", pdir.name)
    if name == "見本の部屋" and pdir.name != "sample-room":
        warn("name が見本のまま（見本の部屋）です。自分の物件の名前に書き換えてください")

    # ── 部屋 ──
    rooms, by_id, by_name = [], {}, {}
    for i, r in enumerate(as_list(P.get("rooms"), "rooms")):
        where = f"rooms の {i + 1} 番目{line_of(r)}"
        r = as_dict(r, where, "room")
        CUR[0] = ("room", i)
        if r.get("id") is None:
            fail(f"{where}: id がありません")
        rid = text(r["id"], where + ".id")
        where = f"rooms.{rid}{line_of(r)}"
        if rid in by_id:
            fail(f"{where}: id が重複しています")
        x, y, w, d = nums(r.get("rect"), 4, where + ".rect", "[x, y, 幅, 奥行]")
        size(w, where + ".rect の幅", 100, 600, 15000, "部屋の幅")
        size(d, where + ".rect の奥行", 100, 600, 15000, "部屋の奥行")
        walls = as_dict(r.get("walls") or {}, where + ".walls")
        walls = {word(s, SIDE_WORDS, where + ".walls", None, "n / e / s / w（北 / 東 / 南 / 西）"): v for s, v in walls.items()}
        room = {
            "id": rid, "name": text(r.get("name"), where + ".name", rid), "x": x, "y": y, "w": w, "d": d,
            "h": size(r.get("ceiling", H0), where + ".ceiling", 1000, 1800, 4000, "天井の高さ"),
            "surf": {"floor": fin(r.get("floor", D["floor"]), where + ".floor"),
                     "ceiling": fin(r.get("ceiling_finish", D["ceiling"]), where + ".ceiling_finish"),
                     **{s: fin(walls.get(s, r.get("wall", D["wall"])), f"{where}.walls.{s}") for s in SIDES}},
            "holes": {s: [] for s in SIDES}, "inset": {s: 0.0 for s in SIDES},
        }
        rooms.append(room)
        by_id[rid] = room
        by_name.setdefault(room["name"], []).append(room)
    CUR[0] = None
    if not rooms:
        fail("rooms: 部屋を1つ以上書いてください")

    def wall_geom(room, side):
        """(壁の長さ, 壁の面の位置 c, 壁が伸びる軸 'x'|'z', 壁の始点の座標, 外向きの符号)"""
        if side == "n":
            return room["w"], room["y"], "x", room["x"], -1
        if side == "s":
            return room["w"], room["y"] + room["d"], "x", room["x"], 1
        if side == "w":
            return room["d"], room["x"], "z", room["y"], -1
        return room["d"], room["x"] + room["w"], "z", room["y"], 1

    if center:   # 壁芯の寸法 → 内寸。隣に部屋がある面は内壁の半分、ない面は外壁の半分だけ内側に寄せる
        for a in rooms:
            for s in SIDES:
                L, c, _, start, _ = wall_geom(a, s)
                shared = False
                for b in rooms:
                    if b is not a:
                        L2, c2, _, start2, _ = wall_geom(b, OPPOSITE[s])
                        if abs(c2 - c) < 1 and min(start + L, start2 + L2) - max(start, start2) >= 50:
                            shared = True
                a["inset"][s] = (T0 if shared else TE) / 2
        for a in rooms:
            ins = a["inset"]
            a["x"] += ins["w"]; a["y"] += ins["n"]; a["w"] -= ins["w"] + ins["e"]; a["d"] -= ins["n"] + ins["s"]
            if a["w"] <= 0 or a["d"] <= 0:
                fail(f"rooms.{a['id']}: 壁の厚みを引くと、部屋の大きさがなくなります。rect を確かめてください")

    def find_room(v, where):
        s = text(v, where)
        if s in by_id:
            return by_id[s]
        if len(by_name.get(s, [])) == 1:
            return by_name[s][0]
        near = difflib.get_close_matches(s, list(by_id), 1)
        fail(f"{where}: 部屋「{s}」がありません。部屋の id を書きます（使える id: {', '.join(by_id)}）" + (f"。「{near[0]}」のことですか" if near else ""))

    # 部屋どうしの置き方の確認
    touching = []
    for i, a in enumerate(rooms):
        for b in rooms[i + 1:]:
            ox = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
            oy = min(a["y"] + a["d"], b["y"] + b["d"]) - max(a["y"], b["y"])
            if ox > 0.5 and oy > 0.5:
                fail(f"rooms: 「{a['name']}」と「{b['name']}」が重なっています（横に {ox:.0f}mm・縦に {oy:.0f}mm）。rect を確かめてください")
            for over, gap in ((oy, -ox), (ox, -oy)):
                if over > 0.5 and -0.5 <= gap <= 400:
                    if gap < 0.5:
                        touching.append((a, b))
                    elif abs(gap - T0) > 1:
                        warn(f"「{a['name']}」と「{b['name']}」の間のすき間は {gap:.0f}mm です（wall_thickness は {T0:.0f}mm）。この厚みの壁として作ります。意図と違えば rect を直してください")

    # ── 開口（ドア・引き戸・窓・扉なしの開口） ──
    openings, joined = [], set()
    DEF = {"door": (0, 2000), "sliding": (0, 2000), "window": (900, 1100), "opening": (0, 2000)}
    for i, o in enumerate(as_list(P.get("openings"), "openings")):
        where = f"openings の {i + 1} 番目{line_of(o)}"
        o = as_dict(o, where, "opening")
        CUR[0] = ("opening", i)
        if o.get("type") is None:
            fail(f"{where}: type がありません。door（ドア）/ sliding（引き戸）/ window（窓）/ opening（扉なしの開口）のどれかを書いてください")
        typ = word(o["type"], WORDS["type"], where + ".type", None, "door（ドア）/ sliding（引き戸）/ window（窓）/ opening（扉なしの開口）")
        room = find_room(o.get("room"), where + ".room")
        if o.get("wall") is None:
            fail(f"{where}.wall: どの壁かを n / e / s / w（北 / 東 / 南 / 西）で書いてください")
        side = word(o["wall"], SIDE_WORDS, where + ".wall", None, "n / e / s / w（北 / 東 / 南 / 西）")
        where = f"openings の {i + 1} 番目{line_of(o)}（{room['name']}の{SIDE_JA[side]}の壁の{TYPE_JA[typ]}）"
        L, c, axis, start, out = wall_geom(room, side)
        s_side, e_side = ("w", "e") if axis == "x" else ("n", "s")     # offset を測り始める側と、その反対側
        if typ == "window":
            wid = size(o.get("width"), where + ".width", 30, 150, 6000, "窓の幅")
            hei = size(given(o, "height", 1100, where, "窓の高さを書いていないので、1100 としました"), where + ".height", 30, 150, None, "窓の高さ")
            sill = num(given(o, "sill", 900, where, "床から窓の下端までの高さを書いていないので、900 としました"), where + ".sill", lo=0)
        else:
            wid = size(o.get("width"), where + ".width", 100, 400, 6000, "開口の幅")
            sill = num(o.get("sill", 0), where + ".sill", lo=0)
            hei = size(given(o, "height", 2000, where, f"{TYPE_JA[typ]}の高さを書いていないので、2000 としました"), where + ".height", 100,
                       1600 if sill < 1 else None, None, "開口の高さ")     # 床から離れた開口（カウンターの上など）は、低くてもふつう
        if "offset" in o and "offset_end" in o:
            fail(f"{where}: offset と offset_end は、どちらか片方だけ書いてください")
        if "offset_end" in o:
            off = L - (num(o["offset_end"], where + ".offset_end", lo=0) - room["inset"][e_side]) - wid
        elif "offset" in o:
            off = num(o["offset"], where + ".offset", lo=0) - room["inset"][s_side]
        else:
            fail(f"{where}: offset（{SIDE_JA[s_side]}の端から開口までの距離）か、offset_end（{SIDE_JA[e_side]}の端からの距離）を書いてください")
        if off < -0.5 or off + wid > L + 0.5:
            fail(f"{where}: 壁（内側の長さ {L:.0f}mm）に収まっていません。{SIDE_JA[s_side]}の端から {off:.0f}mm の所に、幅 {wid:.0f}mm を置こうとしています"
                 + ("。壁芯の寸法（measure: center）では、端からの距離も壁芯から測ります" if center else ""))
        off = max(off, 0.0)
        if sill + hei > room["h"] + 0.5:
            fail(f"{where}: 天井の高さ {room['h']:.0f}mm を超えています（床から {sill:.0f} ＋ 高さ {hei:.0f}）。"
                 + ("sill を書いていないので 900 としています。" if typ == "window" and "sill" not in o else "") + "height は開口そのものの高さです（床から上端までではありません）")
        for s0, s1, _, _, src in room["holes"][side]:
            if off < s1 - 0.5 and s0 < off + wid - 0.5:
                if openings[src]["room"] != room["id"]:
                    fail(f"{where}: openings の {src + 1} 番目と同じ開口ではありませんか。向かいの部屋の壁には自動で穴があくので、開口は片方の部屋からだけ書きます。片方を消してください")
                fail(f"{where}: 同じ壁の別の開口と、横の範囲が重なっています。上下に並ぶ開口は、まだ作れません（片方を、薄い箱の objects で代わりに作れます）")
        room["holes"][side].append([off, off + wid, sill, sill + hei, i])
        a0, a1 = start + off, start + off + wid
        # 向かいの部屋（いちばん近い壁）にも同じ穴をあける
        cand, far = [], None
        for other in rooms:
            if other is room:
                continue
            L2, c2, _, start2, _ = wall_geom(other, OPPOSITE[side])
            dist = (c2 - c) * out
            b0, b1 = max(a0, start2), min(a1, start2 + L2)
            if b1 - b0 >= 50 and sill < other["h"] - 1:
                if -0.5 <= dist <= 400:
                    cand.append((max(dist, 0.0), other, b0 - start2, b1 - start2))
                elif 400 < dist <= 2500 and (far is None or dist < far[0]):
                    far = (dist, other)
        t, neighbor = None, None
        if cand:
            t = min(cd[0] for cd in cand)
            for dist, other, s0, s1 in cand:
                if dist - t > 1:
                    continue
                if (s1 - s0) < wid - 1:
                    warn(f"{where}: 向かいの「{other['name']}」の壁には、幅 {wid:.0f}mm のうち {s1 - s0:.0f}mm 分しか重なっていません")
                for h0, h1, _, _, src in other["holes"][OPPOSITE[side]]:
                    if s0 < h1 - 0.5 and h0 < s1 - 0.5:
                        fail(f"{where}: openings の {src + 1} 番目と同じ開口ではありませんか。向かいの部屋の壁には自動で穴があくので、開口は片方の部屋からだけ書きます。片方を消してください")
                other["holes"][OPPOSITE[side]].append([s0, s1, sill, min(sill + hei, other["h"]), i])
                neighbor = other
                if t < 0.5:
                    if typ != "opening":
                        fail(f"{where}: 「{room['name']}」と「{other['name']}」が、すき間なく接しています。壁で仕切られた部屋どうしは、間の壁の厚み（ふつうは {T0:.0f}mm）の分だけ離して置いてください"
                             "（図面の寸法が壁芯なら、いちばん上に measure: center と書くと、壁芯のまま入力できます）。"
                             "接した部屋の間に書けるのは、L字の空間などをつなぐ type: opening（扉なしの開口）だけです")
                    joined.add(frozenset((room["id"], other["id"])))
        elif typ != "window" and far:
            warn(f"{where}: 向かいの「{far[1]['name']}」まで {far[0]:.0f}mm 離れているので、外に出る開口として作りました。部屋どうしをつなぐなら、間を壁の厚み（{T0:.0f}mm）にしてください")
        if t is None:
            t = num(o.get("depth", TE), where + ".depth", gt=0)
        hinge = o.get("hinge", o.get("slide"))
        if hinge is None and typ in ("door", "sliding"):
            unsure(where + (".hinge" if typ == "door" else ".slide"), "未記入", f"{'吊元の側' if typ == 'door' else '引く向き'}を書いていないので、{SIDE_JA[s_side]}側としました")
        if typ == "door" and o.get("swing") is None:
            unsure(where + ".swing", "未記入", f"開く向きを書いていないので、{room['name']}の中へ開くとしました")
        hinge, hg = guess(hinge)
        if hg:
            unsure(where + (".hinge" if typ == "door" else ".slide"), "仮", str(hinge))
        hs = nf(hinge).lower() if hinge is not None else "start"
        if hs in SIDE_WORDS:     # 方位で書いた吊元（北・南の壁なら 西/東、東・西の壁なら 北/南）
            if SIDE_WORDS[hs] not in (s_side, e_side):
                fail(f"{where}: {SIDE_JA[side]}の壁の吊元・引く向きは、{SIDE_JA[s_side]}（{s_side}）か {SIDE_JA[e_side]}（{e_side}）で書いてください（今の値: {hinge!r}）")
            hs = "start" if SIDE_WORDS[hs] == s_side else "end"
        if hs not in ("start", "end"):
            fail(f"{where}: 吊元（hinge）・引く向き（slide）は、{SIDE_JA[s_side]}（{s_side}）か {SIDE_JA[e_side]}（{e_side}）で書いてください。"
                 f"start（＝{SIDE_JA[s_side]}の側）/ end（＝{SIDE_JA[e_side]}の側）でも書けます（今の値: {hinge!r}）")
        openings.append({
            "type": typ, "axis": axis, "c": c, "out": out, "a0": a0, "a1": a1, "v0": sill, "v1": sill + hei,
            "t": t, "neighbor": bool(neighbor), "room": room["id"], "side": side, "hinge": hs,
            "swing": word(o.get("swing"), WORDS["swing"], where + ".swing", "in", "in（部屋の中へ）/ out（外へ）"),
            "panes": int(num(o.get("panes", 1), where + ".panes", lo=1, hi=12)), "name": text(o.get("name"), where + ".name", ""),
            "finish": fin(o.get("finish", D["door"]), where + ".finish"), "frame": fin(o.get("frame", D["frame"]), where + ".frame"),
            "_to": neighbor["name"] if neighbor else "外", "_L": L, "_off": off, "_label": f"{room['name']}の{SIDE_JA[side]}の壁の{TYPE_JA[typ]}",
        })
    CUR[0] = None
    for a, b in touching:
        if frozenset((a["id"], b["id"])) not in joined:
            fail(f"rooms: 「{a['name']}」と「{b['name']}」がすき間なく接しています。\n"
                 f"  ・壁で仕切られた別の部屋なら、間の壁の厚み（ふつうは {T0:.0f}mm）の分だけ離して置いてください"
                 + ("" if center else "（図面の寸法が壁芯なら、いちばん上に measure: center と書くと、壁芯のまま入力できます）") + "\n"
                 f"  ・L字などの、つながった1つの空間なら、間に type: opening（扉なしの開口）を幅いっぱいに書いてください")
    for r in rooms:
        for s in SIDES:
            r["holes"][s] = sorted(h[:4] for h in r["holes"][s])
            for h0, h1 in zip(r["holes"][s], r["holes"][s][1:]):
                if h1[0] < h0[1] - 0.5:
                    fail(f"rooms.{r['id']}: {SIDE_JA[s]}の壁で、開口どうしが重なっています。同じ開口を両方の部屋から書いていないか確かめてください")
        if len(rooms) > 1 and not any(q["room"] == r["id"] or q["_to"] == r["name"] for q in openings if q["type"] != "window"):
            warn(f"「{r['name']}」に出入口（ドア・引き戸・開口）が1つもありません")

    def room_at(x, y, pad=0):
        for r in rooms:
            if r["x"] - pad <= x <= r["x"] + r["w"] + pad and r["y"] - pad <= y <= r["y"] + r["d"] + pad:
                return r
        return None

    def origin(o, where):
        """room: を書いた物・照明・視点は、その部屋の内側の左上（北西）の角からの距離で読む"""
        if o.get("room") is None:
            return 0.0, 0.0, None
        r = find_room(o["room"], where + ".room")
        return r["x"], r["y"], r

    # ── 物（箱） ──
    objects, obj_ids = [], set()
    for i, o in enumerate(as_list(P.get("objects"), "objects")):
        where = f"objects の {i + 1} 番目{line_of(o)}"
        o = as_dict(o, where, "object")
        CUR[0] = ("object", i)
        oname = text(o.get("name"), where + ".name", "")
        where = f"objects の {i + 1} 番目{line_of(o)}（{oname}）" if oname else where
        ox, oy, own = origin(o, where)
        b = nums(o.get("box"), 4, where + ".box", "[x, y, 幅, 奥行]")
        z = nums(o.get("z"), 2, where + ".z", "[下端の高さ, 上端の高さ]")
        if b[2] <= 0 or b[3] <= 0:
            fail(f"{where}.box: 幅と奥行は 0 より大きくしてください（box は [x, y, 幅, 奥行]）")
        if z[1] <= z[0]:
            fail(f"{where}.z: [{z[0]:g}, {z[1]:g}] は、上端が下端より低くなっています。2つ目は厚みではなく、床から上端までの高さです（下端 {z[0]:g}・厚み {z[1]:g} なら [{z[0]:g}, {z[0] + z[1]:g}]）")
        if max(b[2], b[3], z[1] - z[0]) < 100:
            warn(f"{where}: いちばん長い辺でも {max(b[2], b[3], z[1] - z[0]):g}mm です。寸法は mm で書きます（80cm なら 800）。合っていれば、このままでかまいません")
        b[0] += ox; b[1] += oy
        oid = text(o.get("id") if o.get("id") is not None else (oname or f"obj{i + 1}"), where + ".id")
        if oid in obj_ids:
            fail(f"{where}: id（または name）が重複しています: {oid}。それぞれに違う id を付けてください")
        obj_ids.add(oid)
        r = room_at(b[0] + b[2] / 2, b[1] + b[3] / 2, 1)
        rel = "（room: を書いた物は、その部屋の左上の角からの距離です）" if own else "（座標は図面全体の左上が基準です。room: 部屋のid を書くと、その部屋の左上の角からの距離で書けます）"
        if not r:
            warn(f"{where}: どの部屋の中にもありません{rel}")
        else:
            over = max(r["x"] - b[0], b[0] + b[2] - r["x"] - r["w"], r["y"] - b[1], b[1] + b[3] - r["y"] - r["d"])
            if over > 1:
                warn(f"{where}: 「{r['name']}」の壁から {over:.0f}mm はみ出しています{rel}")
            if z[1] > r["h"] + 1:
                warn(f"{where}: 上端 {z[1]:g}mm が、「{r['name']}」の天井（{r['h']:.0f}mm）より上にあります")
            for q in openings:      # 出入口の前（手前 450mm）をふさいでいないか
                if q["type"] == "window" or z[0] >= q["v1"] or z[1] <= q["v0"] + 100:
                    continue
                lo, hi = sorted((q["c"] - q["out"] * 450, q["c"] + q["out"] * (q["t"] + 450)))
                bx = (b[0], b[0] + b[2], b[1], b[1] + b[3]) if q["axis"] == "x" else (b[1], b[1] + b[3], b[0], b[0] + b[2])
                if min(bx[1], q["a1"]) - max(bx[0], q["a0"]) > 100 and min(bx[3], hi) - max(bx[2], lo) > 50:
                    warn(f"{where}: {q['_label']}の前をふさいでいます")
        objects.append({"id": oid, "name": oname or oid, "box": b, "z": z, "finish": fin(o.get("finish", D["wall"]), where + ".finish"), "_room": r["name"] if r else None})

    # ── 照明 ──
    lights = []
    for i, l in enumerate(as_list(P.get("lights"), "lights")):
        where = f"lights の {i + 1} 番目{line_of(l)}"
        l = as_dict(l, where, "light")
        CUR[0] = ("light", i)
        typ = word(l.get("type"), WORDS["light"], where + ".type", None, "downlight / pendant / point")
        if typ is None:
            typ = "pendant" if "drop" in l else "point" if "h" in l else "downlight"
        ox, oy, own = origin(l, where)
        at = nums(l.get("at"), 2, where + ".at", "[x, y]")
        at = [at[0] + ox, at[1] + oy]
        r = room_at(at[0], at[1])
        if not r:
            warn(f"{where}: どの部屋の中にもありません（図面全体で x={at[0]:.0f}, y={at[1]:.0f}）。room: 部屋のid を書くと、その部屋の左上の角からの距離で書けます")
        for k, need in (("drop", "pendant"), ("h", "point")):
            if k in l and typ != need:
                warn(f"{where}: {k} は type: {need} のときだけ使います（今は {typ} なので使いません）")
        ceil = r["h"] if r else H0
        lm = num(given(l, "lumen", 500, where, "明るさ（lumen）を書いていないので、500lm としました"), where + ".lumen", gt=0)
        if l.get("kelvin") is None:
            unsure(where + ".kelvin", "未記入", "色温度（kelvin）を書いていないので、3000K としました")
        if typ == "pendant" and l.get("drop") is None:
            unsure(where + ".drop", "未記入", "吊り下げる長さ（drop）を書いていないので、天井から 600 としました")
        if lm < 100:
            warn(f"{where}: lumen {lm:g} はかなり暗い値です。lumen は W ではなく lm（ルーメン）で書きます（60W 相当の電球で 800 ほど）")
        lights.append({"type": typ, "at": at, "ceil": ceil,
                       "drop": num(l.get("drop", 600), where + ".drop", gt=60, hi=ceil), "h": num(l.get("h", ceil - 300), where + ".h", lo=0),
                       "lumen": lm, "kelvin": num(l.get("kelvin", 3000), where + ".kelvin", 1500, 8000),
                       "name": text(l.get("name"), where + ".name", "")})
    if len(lights) > 24:
        warn(f"照明が {len(lights)} 灯あります。数が多いと、パソコンやスマホによっては動きが重くなります")

    # ── 視点 ──
    views, vnames = [], set()
    for i, v in enumerate(as_list(P.get("views"), "views")):
        where = f"views の {i + 1} 番目{line_of(v)}"
        v = as_dict(v, where, "view")
        CUR[0] = None
        vname = text(v.get("name"), where + ".name", f"視点{i + 1}")
        if vname in vnames or vname == "全体":
            fail(f"{where}: 視点の名前「{vname}」は使えません（重複、または「全体」は予約済み）")
        vnames.add(vname)
        ox, oy, own = origin(v, where)
        p = nums(v.get("from"), 3, where + ".from", "[x, y, 高さ]")
        q = nums(v.get("to"), 3, where + ".to", "[x, y, 高さ]")
        p[0] += ox; p[1] += oy; q[0] += ox; q[1] += oy
        r = room_at(p[0], p[1])
        if not r:
            warn(f"{where}（{vname}）: 立つ位置（from）が、どの部屋の中にもありません")
        elif not 300 <= p[2] <= r["h"]:
            warn(f"{where}（{vname}）: from の高さ {p[2]:g}mm は、床から天井（{r['h']:.0f}mm）の間としては不自然です。from は [x, y, 目の高さ] です")
        views.append({"name": vname, "from": p, "to": q, "fov": num(v.get("fov", 65), where + ".fov", 20, 110),
                      "open": word(v.get("doors"), WORDS["doors"], where + ".doors", "closed", "open（開ける）/ closed（閉める）") == "open"})
    if not views:   # 書いていなければ、各部屋の角から部屋の中心を見る視点を作る
        for r in rooms:
            views.append({"name": r["name"], "from": [r["x"] + r["w"] * .12, r["y"] + r["d"] * .88, eye],
                          "to": [r["x"] + r["w"] * .6, r["y"] + r["d"] * .4, eye * .75], "fov": 70, "open": False})

    # ── 仕上げの案 ──
    surf_keys = {f"{r['id']}.{k}" for r in rooms for k in ("floor", "ceiling")} | {f"{r['id']}.wall.{s}" for r in rooms for s in SIDES} | {f"obj.{o['id']}" for o in objects}

    def surf_key(key):
        """LDK.壁.北 のような書き方も、ldk.wall.n にそろえる"""
        p = nf(key).split(".")
        if p[0] in ("obj", "物"):
            return "obj." + ".".join(p[1:])
        rid = p[0] if p[0] in by_id else by_name[p[0]][0]["id"] if len(by_name.get(p[0], [])) == 1 else p[0]
        rest = [WORDS["surf"].get(p[1], p[1])] + [SIDE_WORDS.get(x.lower(), x) for x in p[2:]] if len(p) > 1 else []
        return ".".join([rid] + rest)

    variants, gnames, owner = [], set(), {}
    for i, g in enumerate(as_list(P.get("variants"), "variants")):
        g = as_dict(g, f"variants の {i + 1} 番目", "variant")
        gname = text(g.get("name"), f"variants の {i + 1} 番目.name", f"案{i + 1}")
        if gname in gnames:
            fail(f"variants: グループの名前「{gname}」が重複しています")
        gnames.add(gname)
        opts, onames = [], set()
        for j, op in enumerate(as_list(g.get("options"), f"variants「{gname}」.options")):
            where = f"variants「{gname}」の {j + 1} 番目の案{line_of(op)}"
            op = as_dict(op, where, "option")
            oname = text(op.get("name"), where + ".name", f"案{j + 1}")
            if oname in onames:
                fail(f"{where}: 案の名前「{oname}」が重複しています")
            onames.add(oname)
            st = {}
            for key, fid in as_dict(op.get("set") or {}, where + ".set").items():
                if fid is None and (":" in str(key) or "：" in str(key)):
                    fail(f"{where}: 「{key}」のコロンの後ろに、半角スペースを1つ入れてください")
                fid = fin(fid, f"{where}の「{key}」")
                sk = surf_key(key)
                m = re.fullmatch(r"(.+)\.wall", sk)
                for k in ([f"{m.group(1)}.wall.{s}" for s in SIDES] if m else [sk]):
                    if k not in surf_keys:
                        fail(f"{where}: 「{key}」という面はありません。書き方: 部屋id.floor / 部屋id.ceiling / 部屋id.wall（4面）/ 部屋id.wall.n（1面）/ obj.物のid"
                             f"（部屋の id: {', '.join(by_id)}）")
                    st[k] = fid
                    if owner.setdefault(k, gname) != gname:
                        warn(f"面「{k}」を、案のグループ「{owner[k]}」と「{gname}」の両方が変えています。あとに書いたグループの指定が優先されます")
            opts.append({"name": oname, "set": st})
        if len(opts) < 2:
            fail(f"variants「{gname}」: 案（options）を2つ以上書いてください")
        variants.append({"name": gname, "options": opts})

    # ── 読み返し用の一覧（図面と見比べるため） ──
    S = []
    if center:
        S.append("（measure: center なので、壁芯の寸法から壁の厚みを引いた、内側の寸法で表示しています）")
    for r in rooms:
        a = r["w"] * r["d"] / 1e6
        S.append(f"部屋  {r['name']}：東西 {r['w']:.0f} × 南北 {r['d']:.0f}・天井 {r['h']:.0f}（{a:.1f}㎡・約{a / 1.62:.1f}畳）")
    for i, q in enumerate(openings):
        r = by_id[q["room"]]
        s_side, e_side = ("w", "e") if q["axis"] == "x" else ("n", "s")
        wid = q["a1"] - q["a0"]
        kind = TYPE_JA[q["type"]]
        if q["type"] == "door":
            kind += f"（吊元は{SIDE_JA[s_side if q['hinge'] == 'start' else e_side]}側・{r['name'] if q['swing'] == 'in' else q['_to']}へ開く）"
        if q["type"] == "sliding":
            kind += f"（{SIDE_JA[s_side if q['hinge'] == 'start' else e_side]}へ引く）"
        S.append(f"開口{i + 1:>2} {r['name']}の{SIDE_JA[q['side']]}の壁：{SIDE_JA[s_side]}の端から {q['_off']:.0f} → {kind} 幅 {wid:.0f}・床から {q['v0']:.0f}〜{q['v1']:.0f}"
                 f" → {SIDE_JA[e_side]}の端まで {q['_L'] - q['_off'] - wid:.0f} ／ 向こう側：{q['_to']}")
    if objects:
        S.append("物    " + " ／ ".join(f"{r['name']}：{len([o for o in objects if o['_room'] == r['name']])}個" for r in rooms)
                 + (f" ／ 部屋の外：{len([o for o in objects if not o['_room']])}個" if any(not o["_room"] for o in objects) else ""))
    data = {"version": __version__, "name": name, "note": text(P.get("note"), "note", ""), "eye": eye,
            "rooms": rooms, "openings": openings, "objects": objects, "lights": lights, "views": views,
            "variants": variants, "finishes": finishes}
    CUR[0] = None
    data["unsure"] = [dict(u, t=list(u["t"]) if u["t"] else None) for u in UNSURE]
    groups = {}          # 同じ物の寸法は、1行にまとめて見せる
    for u in UNSURE:
        head, _, tail = u["where"].rpartition(".")
        key = "入力していない物・確かめたいこと" if u["kind"] == "未入力" else (head or "全体")
        tail = tail if head else u["where"]
        txt = f"{tail} ＝ {u['note']}（仮）" if u["kind"] == "仮" else u["note"] if u["kind"] == "未入力" else f"{tail}：{u['note']}"
        groups.setdefault(key, []).append(txt)
    data["unsure_groups"] = [{"where": k, "items": v} for k, v in groups.items()]
    data["plan"] = plan_svg(data, TE)
    for q in openings + objects:
        for k in [k for k in q if k.startswith("_")]:
            del q[k]
    for r in rooms:
        del r["inset"]
    return data, S


# ───────────────────────── 確認用の平面図（SVG） ─────────────────────────
def plan_svg(D, TE):
    """真上から見た図。北が上。図面と見比べて、部屋・開口・物・照明・視点の位置を確かめるための物"""
    e = html.escape
    xs = [v for r in D["rooms"] for v in (r["x"], r["x"] + r["w"])] + [0]
    ys = [v for r in D["rooms"] for v in (r["y"], r["y"] + r["d"])] + [0]
    span = max(max(xs) - min(xs), max(ys) - min(ys))
    fs, sw, pad = span / 42, span / 500, span * .13 + 400
    vb = (min(xs) - pad, min(ys) - pad, max(xs) - min(xs) + 2 * pad, max(ys) - min(ys) + 2 * pad)
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb[0]:.0f} {vb[1]:.0f} {vb[2]:.0f} {vb[3]:.0f}" font-family="sans-serif" font-size="{fs:.0f}">',
         f'<rect x="{vb[0]:.0f}" y="{vb[1]:.0f}" width="{vb[2]:.0f}" height="{vb[3]:.0f}" fill="#f4f5f6"/>']
    T = lambda x, y, s, **k: (f'<text x="{x:.0f}" y="{y:.0f}" text-anchor="{k.get("a", "middle")}" fill="{k.get("c", "#1f2933")}"'
                              f' font-size="{k.get("fs", fs):.0f}"' + (' font-weight="700"' if k.get("b") else "") + f'>{e(str(s))}</text>')
    Q = {k: {u["t"][1] for u in D["unsure"] if u["t"] and u["t"][0] == k} for k in ("room", "opening", "object", "light")}   # 確かでない寸法がある物
    OR, dash = "#e07b00", f'stroke-dasharray="{sw * 7:.0f} {sw * 5:.0f}"'
    for r in D["rooms"]:      # 壁（部屋を外壁の厚みだけ広げた形）
        o.append(f'<rect x="{r["x"] - TE:.0f}" y="{r["y"] - TE:.0f}" width="{r["w"] + 2 * TE:.0f}" height="{r["d"] + 2 * TE:.0f}" fill="#8b9197"/>')
    for r in D["rooms"]:
        o.append(f'<rect x="{r["x"]:.0f}" y="{r["y"]:.0f}" width="{r["w"]:.0f}" height="{r["d"]:.0f}" fill="#ffffff"><title>{e(r["name"])}（id: {e(r["id"])}）'
                 f' 左上の角 x={r["x"]:.0f}, y={r["y"]:.0f}</title></rect>')
    for i, r in enumerate(D["rooms"]):
        if i in Q["room"]:
            o.append(f'<rect x="{r["x"] + sw * 4:.0f}" y="{r["y"] + sw * 4:.0f}" width="{r["w"] - sw * 8:.0f}" height="{r["d"] - sw * 8:.0f}" fill="none" stroke="{OR}" stroke-width="{sw * 2.5:.1f}" {dash}/>')
    for i, b in enumerate(D["objects"]):
        x, y, w, d = b["box"]
        o.append(f'<rect x="{x:.0f}" y="{y:.0f}" width="{w:.0f}" height="{d:.0f}" fill="#d9a35b" fill-opacity=".3" ' + (f'stroke="{OR}" stroke-width="{sw * 2.5:.1f}" {dash}>' if i in Q["object"] else f'stroke="#a8742c" stroke-width="{sw:.1f}">')
                 + f'<title>{e(b["name"])} 幅{w:.0f}×奥行{d:.0f} 高さ{b["z"][0]:.0f}〜{b["z"][1]:.0f}</title></rect>')
        f2 = fs * .62
        if w > len(b["name"]) * f2 * 1.05 and d > f2 * 1.5:
            o.append(T(x + w / 2, y + d / 2 + f2 * .35, b["name"], fs=f2, c="#7a5417"))
    for r in D["rooms"]:
        f1 = min(fs * 1.25, r["w"] / 7, r["d"] / 3.6)
        cx, cy = r["x"] + r["w"] / 2, r["y"] + r["d"] / 2
        o.append(T(cx, cy - f1 * .35, r["name"], fs=f1, b=1))
        o.append(T(cx, cy + f1 * .75, f'{r["w"]:.0f} × {r["d"]:.0f}' + (" ?" if D["rooms"].index(r) in Q["room"] else ""), fs=f1 * .72, c=OR if D["rooms"].index(r) in Q["room"] else "#66727f"))
        o.append(T(cx, cy + f1 * 1.6, f'天井 {r["h"]:.0f}', fs=f1 * .62, c="#66727f"))
    for i, q in enumerate(D["openings"]):
        ax, c, out, a0, a1, t = q["axis"] == "x", q["c"], q["out"], q["a0"], q["a1"], max(q["t"], 30)
        P_ = lambda al, dp: (al, c + out * dp) if ax else (c + out * dp, al)      # （壁に沿った位置, 壁の面から外への距離）→ 図の座標
        (x0, y0), (x1, y1) = P_(a0, 0), P_(a1, t)
        col = {"window": "#2f7fc1", "door": "#c0392b", "sliding": "#c0392b", "opening": "#66727f"}[q["type"]]
        tip = f'開口{i + 1} {TYPE_JA[q["type"]]} 幅{a1 - a0:.0f} 床から{q["v0"]:.0f}〜{q["v1"]:.0f}' + (f' {q["name"]}' if q["name"] else "")
        o.append(f'<rect x="{min(x0, x1):.0f}" y="{min(y0, y1):.0f}" width="{abs(x1 - x0):.0f}" height="{abs(y1 - y0):.0f}" fill="{"#cfe6f7" if q["type"] == "window" else "#ffffff"}"'
                 f' stroke="{col}" stroke-width="{sw * 1.5:.1f}"><title>{e(tip)}</title></rect>')
        sg = 1 if q["hinge"] == "start" else -1
        din = -1 if q["swing"] == "in" else 1         # 開く向き（壁の面から外へ ＋）
        if q["type"] == "door":
            h, w = (a0 if sg > 0 else a1), a1 - a0
            base = 0 if din < 0 else t
            (hx, hy), (cx_, cy_), (ox_, oy_) = P_(h, base), P_(h + sg * w, base), P_(h, base + din * w)
            cross = (cx_ - hx) * (oy_ - hy) - (cy_ - hy) * (ox_ - hx)
            o.append(f'<path d="M{hx:.0f} {hy:.0f} L{ox_:.0f} {oy_:.0f} A{w:.0f} {w:.0f} 0 0 {0 if cross > 0 else 1} {cx_:.0f} {cy_:.0f}" fill="none" stroke="{col}" stroke-width="{sw * 1.5:.1f}"/>')
        if q["type"] == "sliding":
            dp = -70 if din < 0 else t + 70
            (sx0, sy0), (sx1, sy1) = P_(a0 - sg * (a1 - a0) * .55, dp), P_(a1 - sg * (a1 - a0) * .55, dp)
            o.append(f'<path d="M{sx0:.0f} {sy0:.0f} L{sx1:.0f} {sy1:.0f}" stroke="{col}" stroke-width="{sw * 4:.1f}"/>')
        nx, ny = P_((a0 + a1) / 2, -fs * 1.1)
        o.append(f'<circle cx="{nx:.0f}" cy="{ny:.0f}" r="{fs * .62:.0f}" fill="{col}"/>' + T(nx, ny + fs * .26, i + 1, fs=fs * .72, c="#ffffff", b=1))
        if i in Q["opening"]:
            o.append(f'<circle cx="{nx:.0f}" cy="{ny:.0f}" r="{fs * .9:.0f}" fill="none" stroke="{OR}" stroke-width="{sw * 2.5:.1f}" {dash}/>' + T(nx + fs * 1.15, ny + fs * .3, "?", fs=fs * .9, c=OR, b=1, a="start"))
    for i, l in enumerate(D["lights"]):
        if i in Q["light"]:
            o.append(f'<circle cx="{l["at"][0]:.0f}" cy="{l["at"][1]:.0f}" r="{span / 70:.0f}" fill="none" stroke="{OR}" stroke-width="{sw * 2:.1f}" {dash}/>')
        o.append(f'<circle cx="{l["at"][0]:.0f}" cy="{l["at"][1]:.0f}" r="{span / 130:.0f}" fill="#f5c518" stroke="#8a6d00" stroke-width="{sw:.1f}">'
                 f'<title>{e(l["type"])} {l["lumen"]:.0f}lm {l["kelvin"]:.0f}K</title></circle>')
    for v in D["views"]:
        (x, y), (tx, ty) = v["from"][:2], v["to"][:2]
        n = math.hypot(tx - x, ty - y) or 1
        ux, uy, ln, hd = (tx - x) / n, (ty - y) / n, span / 11, span / 60
        ex, ey = x + ux * ln, y + uy * ln
        o.append(f'<g stroke="#2e8b57" fill="#2e8b57" stroke-width="{sw * 2:.1f}"><title>視点「{e(v["name"])}」</title><circle cx="{x:.0f}" cy="{y:.0f}" r="{hd * .6:.0f}"/>'
                 f'<path d="M{x:.0f} {y:.0f} L{ex:.0f} {ey:.0f}"/><path d="M{ex + ux * hd:.0f} {ey + uy * hd:.0f} L{ex - uy * hd * .6:.0f} {ey + ux * hd * .6:.0f} L{ex + uy * hd * .6:.0f} {ey - ux * hd * .6:.0f} Z"/></g>')
        o.append(T(x, y - hd, v["name"], fs=fs * .62, c="#1d6b41"))
    mx, my = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    o.append(T(mx, vb[1] + fs * 1.6, "北（n）", b=1) + T(mx, vb[1] + vb[3] - fs * .8, "南（s）", b=1))
    o.append(T(vb[0] + fs * .6, my, "西（w）", a="start", b=1) + T(vb[0] + vb[2] - fs * .6, my, "東（e）", a="end", b=1))
    ax_ = span / 9
    o.append(f'<g stroke="#7a3fb0" fill="#7a3fb0" stroke-width="{sw * 2:.1f}"><circle cx="0" cy="0" r="{sw * 4:.1f}"/><path d="M0 0 L{ax_:.0f} 0 M0 0 L0 {ax_:.0f}" fill="none"/></g>')
    o.append(T(-fs * .4, -fs * .5, "原点 (0, 0)", a="end", c="#7a3fb0", fs=fs * .7) + T(ax_ + fs * .3, fs * .3, "x →", a="start", c="#7a3fb0", fs=fs * .7) + T(0, ax_ + fs, "y ↓", c="#7a3fb0", fs=fs * .7))
    o.append("</svg>")
    return "".join(o)


# ───────────────────────── 実行 ─────────────────────────
def find_yaml(pdir):
    for n in YAML_NAMES:
        if (pdir / n).is_file():
            return pdir / n
    return None


def find_project(arg):
    p = pathlib.Path(arg)
    if p.is_file():
        p = p.parent
    if not p.is_dir() and (ROOT / "projects" / arg).is_dir():
        p = ROOT / "projects" / arg
    if not p.is_dir():
        sys.exit(f"[NG] 物件のフォルダが見つかりません: {arg}\n  例: python build.py projects/sample-room")
    return p.resolve()


def build_one(pdir):
    """1つの物件をビルドして、できた HTML の場所を返す。直す所があれば ProjectError。"""
    del WARN[:]
    del UNSURE[:]
    CUR[0] = None
    out = ROOT / "dist" / f"{pdir.name}.html"
    try:
        yml = find_yaml(pdir)
        if not yml:
            others = ", ".join(f.name for f in pdir.iterdir() if f.is_file()) or "何もありません"
            fail(f"{pdir.name} フォルダに project.yaml がありません（今あるファイル: {others}）")
        if yml.name != "project.yaml":
            print(f"（{pdir.name}/{yml.name} を project.yaml として読みます）")
        try:
            data, summary = build_project(pdir, yml)
        except ProjectError as e:
            raise ProjectError(f"{pdir.name}/{yml.name} に直す所があります\n  {e}")
        except (TypeError, ValueError, AttributeError, KeyError, IndexError) as e:
            raise ProjectError(f"{pdir.name}/{yml.name} の書き方が想定と違う所があります。projects/sample-room/project.yaml と見比べてください\n  （{type(e).__name__}: {e}）")
    except ProjectError:
        if out.exists():        # 古い画面を、新しくできた物と取り違えないように
            out.unlink()
            print(f"（前回の dist/{out.name} は、今の project.yaml と合わないので消しました）")
        raise
    tpl = (ROOT / "engine" / "template.html").read_text(encoding="utf-8")
    parts = {
        "{{TITLE}}": html.escape(data["name"]),
        "{{VERSION}}": __version__,
        "/*{{ENGINE}}*/": (ROOT / "engine" / "viewer.js").read_text(encoding="utf-8"),
        "{{DATA}}": json.dumps(data, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c"),
    }
    page = re.sub("|".join(re.escape(k) for k in parts), lambda m: parts[m.group(0)], tpl)   # 1回で置き換える（データの中の文字は触らない）
    out.parent.mkdir(exist_ok=True)
    out.write_text(page, encoding="utf-8")
    print(f"[OK] dist/{out.name} ができました（interior-viewer v{__version__}）")
    print("  ── 入力の読み返し（図面と見比べてください。画面の「平面図で確かめる」でも見られます） ──")
    for s in summary:
        print("  " + s)
    for fid, f in data["finishes"].items():
        if f.get("image"):
            print(f"  見本  {fid}：画像1枚＝実物の {f['tile'][0] * 1000:.0f}×{f['tile'][1] * 1000:.0f}mm として貼る")
    for w in WARN:
        print(f"[注意] {w}")
    U, G = data["unsure"], data["unsure_groups"]
    if U:
        n = {k: sum(1 for u in U if u["kind"] == k) for k in ("仮", "未記入", "未入力")}
        print(f"  ── 確かでない寸法：{len(U)} 件（仮 {n['仮']}・未記入 {n['未記入']}・未入力 {n['未入力']}）。確かめた値を書いて ? を消すと、ここから消えます ──")
        for g in G:
            if len(g["items"]) == 1 or not g["where"].startswith("入力していない"):
                print(f"  ・{g['where']}：" + " ／ ".join(g["items"]))
            else:
                print(f"  ・{g['where']}")
                for it in g["items"]:
                    print(f"      {it}")
    else:
        print("  確かでない寸法：0 件（? を付けた値も、書いていない寸法もありません）")
    return out


def choose_projects():
    """ダブルクリックで始めたとき：projects/ の中から、ビルドする物件を選んでもらう"""
    dirs = sorted(d for d in (ROOT / "projects").iterdir() if d.is_dir() and not d.name.startswith((".", "_")))
    if not dirs:
        sys.exit("[NG] projects フォルダの中に物件がありません。projects/sample-room をコピーして作ってください")
    if len(dirs) == 1:
        return dirs
    print("どの物件をビルドしますか。")
    for i, d in enumerate(dirs):
        print(f"  {i + 1}: {d.name}" + ("" if find_yaml(d) else "   （project.yaml がありません）"))
    while True:
        try:
            ans = nf(input("番号を入れて Enter（何も入れずに Enter で全部、q でやめる）> "))
        except EOFError:
            ans = ""
        if not ans:
            return dirs
        if ans.lower() in ("q", "quit", "exit"):
            sys.exit(0)
        if ans.isascii() and ans.isdigit() and 1 <= int(ans) <= len(dirs):
            return [dirs[int(ans) - 1]]
        if ans in [d.name for d in dirs]:
            return [d for d in dirs if d.name == ans]
        print("  一覧の番号を、数字で入れてください")


def main():
    for s in (sys.stdout, sys.stderr):       # Windows のコンソールで表示できない文字があっても止まらないように
        try:
            s.reconfigure(errors="replace")
        except Exception:
            pass
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    click = "--click" in sys.argv            # start.bat / start.command から呼ばれたとき
    show = click or "--open" in sys.argv     # できた HTML をブラウザで開く
    if not args and not click:
        sys.exit(__doc__)
    pdirs = [find_project(a) for a in args] if args else choose_projects()
    failed = []
    for pdir in pdirs:
        try:
            out = build_one(pdir)
        except ProjectError as e:
            failed.append(pdir.name)
            print(f"[NG] {e}", file=sys.stderr)
            continue
        if show:
            import webbrowser
            webbrowser.open(out.as_uri())
    if len(pdirs) > 1 and failed:
        print(f"\n{len(pdirs)} 件のうち {len(failed)} 件は、直す所があってできませんでした: {', '.join(failed)}")
    if click:
        print("\n直す所を直したら、もう一度 start をダブルクリックしてください。" if failed else "\nブラウザで開きました。project.yaml を書き換えたら、もう一度 start をダブルクリックしてください。")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
