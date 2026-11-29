#!/usr/bin/env python3
"""guide.html を作り直す（tools/guide_src.html に、tools/guide_img の画像を埋め込む）。
    python tools/make_guide.py
"""
import base64, pathlib
T = pathlib.Path(__file__).resolve().parent
src = (T / "guide_src.html").read_text(encoding="utf-8")
for key, name in (("{{IMG_VIEW}}", "view.jpg"), ("{{IMG_PLAN}}", "plan.jpg"), ("{{IMG_EXPLAN}}", "ex_plan.jpg"), ("{{IMG_EXVIEW}}", "ex_view.jpg"), ("{{IMG_UNSURE}}", "unsure.jpg")):
    src = src.replace(key, "data:image/jpeg;base64," + base64.b64encode((T / "guide_img" / name).read_bytes()).decode())
page = '<!doctype html>\n<html lang="ja">\n<head>\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width, initial-scale=1">\n</head>\n<body>\n' + src + "</body>\n</html>\n"
(T.parent / "guide.html").write_text(page, encoding="utf-8")
print("[OK] guide.html")
