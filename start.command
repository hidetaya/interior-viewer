#!/bin/bash
# interior-viewer：ダブルクリックでビルドする（Mac）
cd "$(dirname "$0")" || exit 1
stop() { echo; read -n 1 -s -r -p "何かキーを押すと閉じます"; echo; exit "$1"; }
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python が見つかりません。https://www.python.org/downloads/ から入れて、もう一度ダブルクリックしてください。"; stop 1
fi
fail() { rm -rf .venv; echo "準備に失敗しました。インターネットにつながっているか確かめて、もう一度ダブルクリックしてください。"; stop 1; }
if [ ! -x .venv/bin/python ]; then
  echo "最初の準備をしています（1分ほど）。そのままお待ちください…"
  python3 -m venv .venv || fail
fi
# requirements.txt が変わったとき（と、前回の準備が途中で止まったとき）は、必要な部品を入れ直す
if ! cmp -s requirements.txt .venv/requirements.done; then
  echo "必要な部品を入れています。そのままお待ちください…"
  .venv/bin/python -m pip install --disable-pip-version-check -q -r requirements.txt || fail
  cp requirements.txt .venv/requirements.done
fi
.venv/bin/python build.py --click "$@"
stop $?
