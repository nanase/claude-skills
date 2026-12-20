#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1
for tool in git python3 jq; do
  command -v "$tool" >/dev/null || { echo "$tool が必要です" >&2; exit 1; }
done
python3 -c 'import yaml, markdown_it' 2>/dev/null || {
  echo 'python3 -m pip install -r scripts/requirements.txt を仮想環境で実行してください' >&2
  exit 1
}
python3 scripts/check_skills.py
# Python のテストは各スクリプトと同じディレクトリからモジュールを読む。
# 同名のモジュールや環境変数が他のテストに影響しないように別プロセスで走らせる。
roots=(plugins .claude/skills scripts)
if [[ -d evals ]]; then roots+=(evals); fi
files=$(mktemp)
trap 'rm -f "$files"' EXIT
find "${roots[@]}" -type f \( -name '*.sh' -o -name '*.py' \) -print0 > "$files"
while IFS= read -r -d '' f; do
  case "$f" in
    *.sh) bash -n "$f" ;;
    *.py) python3 -c 'import sys; compile(open(sys.argv[1], "rb").read(), sys.argv[1], "exec")' "$f" ;;
  esac
done < "$files"
while IFS= read -r -d '' f; do
  case "$f" in
    *_test.py) echo "== $f"; python3 "$f" </dev/null ;;
    *_test.sh) echo "== $f"; bash "$f" </dev/null ;;
  esac
done < "$files"
