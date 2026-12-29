# _store.sh — HQ のスクリプトが共有する保管先の解決。source して使う。
#
# 保管先はメインの作業ツリーの .claude/handoff である。カレントディレクトリのリポジトリから、
# git の共通ディレクトリをたどってメイン側を指す。worktree から呼ばれても同じ場所になる。
# worktree 側に別の台帳ができると、HQ がそれを見つけられない。
# スクリプトの置き場からはたどらない。プラグインとして入れると、置き場はプロジェクトの外になる。
#
# 環境変数 HQ_STORE で保管先を差し替えられる。本物の台帳を汚さずに試すためである。

hq_script_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

if [ -z "${HQ_STORE:-}" ]; then
  hq_common_dir=$(git rev-parse --path-format=absolute --git-common-dir) || {
    echo "HQ の保管先が決まりません。プロジェクトのリポジトリの中で実行するか、HQ_STORE を渡してください" >&2
    exit 2
  }
  HQ_STORE="$(dirname "$hq_common_dir")/.claude/handoff"
fi

# 台帳を共有する HQ が複数いるときは、-l で台帳を分ける。通し番号は分けない。
# 番号が保管先全体で一意なら、人が「R3」と言ったときに指す先が 1 つに決まる。
hq_ledger_name=main

hq_ledger_dir() { printf '%s/ledger/%s' "$HQ_STORE" "$hq_ledger_name"; }
hq_runs_dir() { printf '%s/runs' "$HQ_STORE"; }

# セッションの登録簿。Claude Code がセッションごとに <pid>.json を置く。
HQ_SESSIONS_DIR="${HQ_SESSIONS_DIR:-$HOME/.claude/sessions}"

# プロセスの情報は、Linux では /proc から、macOS では ps から読む。どちらも pid が無ければ何も出さない。
#
# /proc/<pid>/stat の n 番目の値を出す。
# 2 番目のコマンド名は空白や括弧を含みうるため、最後の ")" より後ろを 3 番目から数える。
hq_proc_stat() {
  local stat n=$2
  stat=$(cat "/proc/$1/stat" 2>/dev/null) || return 0
  stat=${stat##*) }
  # shellcheck disable=SC2086
  set -- $stat
  printf '%s' "${!n-}"
}

# 開始時刻は、Claude Code が登録簿の procStart に書くのと同じ形で出す。
# Linux は /proc/<pid>/stat の 22 番目の値、macOS は UTC で読んだ ps の lstart である。
hq_proc_start() {
  [ -n "${1:-}" ] || return 0
  if [ -r /proc/self/stat ]; then
    hq_proc_stat "$1" 20
  else
    TZ=UTC LC_ALL=C ps -o lstart= -p "$1" 2>/dev/null | sed -e 's/^ *//' -e 's/ *$//'
  fi
}

hq_proc_ppid() {
  [ -n "${1:-}" ] || return 0
  if [ -r /proc/self/stat ]; then
    hq_proc_stat "$1" 2  # 4 番目: 親の pid
  else
    ps -o ppid= -p "$1" 2>/dev/null | tr -d ' '
  fi
}

# 排他のロック。flock の無い macOS でも動くよう、mkdir が不可分であることを使う。
#   hq_lock <ロックのディレクトリ>          取れたら 0、ほかが持っていたら 1 ですぐ返る
#   hq_lock <ロックのディレクトリ> --wait   取れるまで待つ
# 中に持ち主の pid と開始時刻を書く。持ち主のプロセスが消えていたら、残ったロックを外して取り直す。
# pid だけで見ると、使い回された pid を持ち主と取り違えて、ロックが外れなくなる。
hq_lock() {
  local dir=$1 wait=${2:-} holder pid start
  while ! mkdir "$dir" 2>/dev/null; do
    holder=$(cat "$dir/owner" 2>/dev/null) || holder=""
    pid=${holder%% *}
    start=${holder#* }
    if [ -n "$holder" ] && [ "$(hq_proc_start "$pid")" != "$start" ]; then
      # 調べている間に持ち主が外して終わり、ほかが取り直していることがある。持ち主が同じままのときだけ外す
      [ "$(cat "$dir/owner" 2>/dev/null)" != "$holder" ] || rm -rf "$dir"
      continue
    fi
    [ "$wait" = --wait ] || return 1
    sleep 0.2
  done
  printf '%s %s\n' "$$" "$(hq_proc_start "$$")" > "$dir/owner"
}

hq_unlock() { rm -rf "$1"; }

# ロックを持っているプロセスの pid を出す。誰も持っていなければ何も出さない。
hq_lock_holder() {
  local holder
  holder=$(cat "$1/owner" 2>/dev/null) || return 0
  [ "$(hq_proc_start "${holder%% *}")" = "${holder#* }" ] && printf '%s' "${holder%% *}"
  return 0
}

# timeout が無い環境（古い macOS）では、打ち切らずにそのまま実行する。
hq_timeout() {
  local sec=$1
  shift
  if command -v timeout > /dev/null; then
    timeout "$sec" "$@"
  elif command -v gtimeout > /dev/null; then
    gtimeout "$sec" "$@"
  else
    "$@"
  fi
}

# 台帳の 1 件（frontmatter 付きの Markdown）から値を 1 つ読む。
hq_field() { awk -v k="$2: " 'NR==1 && $0=="---" {f=1; next} f && $0=="---" {exit} f && index($0, k)==1 {print substr($0, length(k)+1); exit}' "$1"; }
