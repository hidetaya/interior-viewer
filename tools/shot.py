#!/usr/bin/env python3
"""ビルドした HTML を画面なしのブラウザで開いて、画像を撮る（確認用）。

使い方:
    python tools/shot.py dist/sample-room.html --view "LDK 入口から" --out shot.png
    python tools/shot.py dist/sample-room.html --view 全体 --variant "床=オークのフローリング" --open-doors

必要: pip install playwright && playwright install chromium
--three-dir は、ネットにつながらない環境で three.js を手元のフォルダ（node_modules/three）から読むときに使う。
"""
import argparse, asyncio, pathlib, re, sys
try:
    from playwright.async_api import async_playwright
except ImportError:
    sys.exit("[NG] playwright が入っていません。次の2つを実行してください:\n  pip install playwright\n  playwright install chromium")

CDN = "https://cdn.jsdelivr.net/npm/three@0.169.0/"


async def main():
    ap = argparse.ArgumentParser(description="ビルドした HTML を画面なしのブラウザで開いて、画像を撮る（確認用）")
    ap.add_argument("html", help="ビルドした HTML（例: dist/sample-room.html）")
    ap.add_argument("--view", default="全体", help="視点の名前（既定: 全体）")
    ap.add_argument("--variant", action="append", default=[], help='"グループ名=案の名前"（複数可）')
    ap.add_argument("--out", default="shot.png", help="保存先（既定: shot.png）")
    ap.add_argument("--flat", action="store_true", help="色の確認モードで撮る")
    ap.add_argument("--night", action="store_true", help="夜（照明だけ）で撮る")
    ap.add_argument("--open-doors", action="store_true", help="ドアを全部開けて撮る")
    ap.add_argument("--panel", action="store_true", help="操作パネルも入れて撮る")
    ap.add_argument("--size", default="1400x900", help="画像の大きさ 幅x高さ（既定: 1400x900）")
    ap.add_argument("--three-dir", help="three.js を手元のフォルダから読む（ネットにつながらない環境用）")
    ap.add_argument("--chromium", help="使う Chromium の場所（ふつうは指定不要）")
    a = ap.parse_args()
    m = re.fullmatch(r"(\d+)[xX×](\d+)", a.size)
    if not m:
        sys.exit(f"[NG] --size は 1400x900 のように書いてください（今の値: {a.size}）")
    w, h = int(m.group(1)), int(m.group(2))
    for v in a.variant:
        if "=" not in v:
            sys.exit(f'[NG] --variant は "グループ名=案の名前" の形で書いてください（今の値: {v}）')
    src = pathlib.Path(a.html)
    if not src.is_file():
        sys.exit(f"[NG] ファイルが見つかりません: {a.html}\n  先に python build.py projects/物件の名前 を実行してください")
    doc = src.read_text(encoding="utf-8")
    errors = []
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path=a.chromium, args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
        pg = await b.new_page(viewport={"width": w, "height": h})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("console", lambda m: print("console:", m.text) if m.type == "error" else None)
        if a.three_dir:
            async def three(route):
                await route.fulfill(path=route.request.url.replace(CDN, str(pathlib.Path(a.three_dir)) + "/"), content_type="application/javascript")
            await pg.route(CDN + "**", three)
        await pg.route("http://viewer.local/", lambda r: r.fulfill(body=doc, content_type="text/html; charset=utf-8"))
        await pg.goto("http://viewer.local/")
        try:
            await pg.wait_for_function("window.viewer && window.viewer.ready", timeout=60000)
        except Exception:
            await b.close()
            sys.exit("[NG] 表示が始まりませんでした。ネットにつながっているか確かめてください（three.js をネットから読みます）" + "".join(f"\n  {e}" for e in errors))

        async def call(js, arg):   # 名前の間違いは、使える名前と一緒に知らせる
            r = await pg.evaluate("([js, arg]) => { try { (0, eval)(js)(arg); return null; } catch (e) { return e.message; } }", [js, arg])
            if r:
                await b.close()
                sys.exit(f"[NG] {r}")
        await call("v => window.viewer.setView(v)", a.view)
        for v in a.variant:
            g, o = v.split("=", 1)
            await call("([g, o]) => window.viewer.setVariant(g, o)", [g.strip(), o.strip()])
        await pg.evaluate("m => window.viewer.setMode(m)", {"flat": a.flat, "night": a.night})
        if a.open_doors:
            await pg.evaluate("window.viewer.openDoors(true)")
        await pg.wait_for_timeout(600)
        if not a.panel:
            await pg.add_style_tag(content="#hint, #menu { display: none !important; }")
        await pg.evaluate("window.viewer.render()")
        target = pg if a.panel else pg.locator("#stage canvas")
        await target.screenshot(path=a.out)
        await b.close()
    print("[OK]", a.out)


asyncio.run(main())
