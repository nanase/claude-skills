#!/usr/bin/env bash
# ledger.sh — HQ の台帳を扱う。子からの報告（R）、人へのお願い（👀・🗳️・🙋 U・🔀・🔒・🧹）、タスク（T）を 1 件 1 ファイルで持つ。
#
# 使い方:
#   ledger.sh [-l 台帳名] next R|U|S [<T番号>...]
#       通し番号を 1 つ進めて出す（例: S13）。番号は使い回さない
#       S に T番号を添えると、その子が担当するタスクとして結び付ける
#   ledger.sh [-l 台帳名] add R <S番号> <見出し>
#       報告を足す。詳細は標準入力から読む。出力は採番した ID
#   ledger.sh [-l 台帳名] add U <S番号> <見出し> (-C <ディレクトリ> | --host) -- <コマンド>...
#       人に打ってもらうコマンドを足す。-C は HQ と同じ環境で打つ場所で、run.sh 経由の形にする
#       --host は HQ からファイルが見えない別の環境で打つもので、ファイルが見えないため自動では検知しない
#   ledger.sh [-l 台帳名] add merge <S番号> <PR番号>
#   ledger.sh [-l 台帳名] add close <S番号|-> <issue番号>
#   ledger.sh [-l 台帳名] add cleanup <S番号> <内部名>
#       内部名は ListAgents の名前（人に見えるセッション名ではない）。登録簿から pid を引いて持ち、名前が変わっても追える
#   ledger.sh [-l 台帳名] add ask <S番号> <見出し> --priority <優先度> --reason <理由> [--url <URL>] [--about <説明>]
#       人に見て答えてもらう依頼を足す。番号は U で、答えは OK か修正の依頼（👀）
#   ledger.sh [-l 台帳名] add ask <S番号> <見出し> --priority <優先度> --reason <理由> [...] --questions < <JSON のファイル>
#       案を選んでもらう依頼を足す（🗳️）。選ぶ項目は標準入力から JSON で読む。形は次のとおり
#         [{"name": "試作", "recommend": "C", "options": ["A", "B", "C", "全て不採用"]},
#          {"name": "ページ名", "options": [{"label": "ア", "text": "道具の一覧"}, {"label": "イ", "text": "道具箱"}]},
#          {"name": "カード", "multiple": true, "options": ["A", "B", {"label": "全て不採用", "exclusive": true}]}]
#       options は 2 つ以上。文そのものを選ぶ項目は label と text に分ける。recommend は label を 1 つ書き、省ける
#       multiple を true にした項目は、いくつでも選べる。exclusive は、その中でほかと一緒に選べない選択肢に付ける
#
#   add の共通の引数（cleanup のほかで使える。U では -- より前に置く）:
#     --priority urgent|soon|anytime   急ぎ・早めに・いつでも。--reason と組で渡す
#     --reason <理由>                  その優先度にした理由を 1 句で
#     --url <URL>                      見てほしいページ。http か https だけ
#     --about <説明>                   何のための依頼で、何を見ればよいか
#     --step <段階>                    担当するタスクの段階を、この依頼の段階へ進める
#     --task <T番号>                   どのタスクの依頼か。子のタスクが 1 件なら、省いても記録する
#   merge と close は、リモートが GitHub なら URL を自分で組む
#   ledger.sh [-l 台帳名] list R
#       未解決の報告を「- R3 ⏸ S2 見出し」の形で出す。⏸ は子が人の判断を待って止まっているもの
#   ledger.sh [-l 台帳名] list ask
#       未解決のお願いを、報告の「お願いしたいこと」へそのまま貼れる Markdown で出す
#   ledger.sh [-l 台帳名] show <ID>
#   ledger.sh [-l 台帳名] set <ID> open|wait|done
#       wait は ⏸、done は解決。解決したものは list に出ない
#
# タスク（Orca のパネルの「進捗」に出る。中身は tasks.py が扱い、python3 を使う）:
#   ledger.sh [-l 台帳名] add tasks [--under <T番号>] < <JSON のファイル>
#       タスクをまとめて足す。1 つでも誤りがあれば、何も足さずに理由を出す。形は次のとおり
#         [{"title": "新しいページ", "steps": ["デザイン案", "本実装", "PR"], "tasks": [
#            "抵抗器",
#            {"title": "コンデンサ", "session": "S12", "step": "本実装"},
#            {"title": "ダイオード", "done": true}]}]
#       見出しだけのタスクは文字列で書ける。steps は下のタスクすべてに効く。入れ子は 5 段まで
#       session は担当する子（保管先にハンドオフのあるもの）、step は今の段階、done は終わったもの
#   ledger.sh [-l 台帳名] add task <まとまりの見出しか T番号> [<タスク>...] [--steps <段階>,<段階>,...]
#       後から少しだけ足す。同じ見出しのまとまりがあれば、その下に足す
#   ledger.sh [-l 台帳名] list task [--all]
#       開いているタスクを入れ子で出す。--all は完了と取り消しも出す
#   ledger.sh [-l 台帳名] step <T番号> <段階>
#       依頼を挟まずに段階が変わったときに書く
#   ledger.sh [-l 台帳名] set <T番号> open|done|drop
#       drop は取り消し。PR のある子のタスクは、orca.sh cleanup が done にする
#   ledger.sh [-l 台帳名] link|unlink <S番号> <T番号>...
#       すでに番号のある子とタスクを結び付ける・外す
#   ledger.sh end <S番号> merged|unknown、ledger.sh unlinked <S番号>
#       orca.sh が片付けと起動のときに呼ぶ。手で打たない
#
# ID は R3・U3・T3 のほか、merge-103・close-42・cleanup-S9 の形をとる。
# 保管先は _store.sh を参照。台帳は <保管先>/ledger/<台帳名>/、タスクは <保管先>/tasks/<台帳名>/、
# 通し番号は <保管先>/counters/ に置く。
# 通し番号のファイルは最後に使った番号を 1 行で持つ。
set -euo pipefail

# shellcheck source=_store.sh
. "$(dirname "$0")/_store.sh"

die() { echo "ledger.sh: $*" >&2; exit 2; }

if [ "${1:-}" = "-l" ]; then
  [ -n "${2:-}" ] || die "-l には台帳名を渡してください"
  hq_ledger_name=$2
  shift 2
fi

ledger=$(hq_ledger_dir)
mkdir -p "$ledger" "$HQ_STORE/counters"

now() { date '+%F %H:%M %Z'; }

next_id() {
  local kind=$1 file n
  [[ "$kind" =~ ^[RUS]$ ]] || die "番号の種類は R・U・S のどれかです（現在: $kind）"
  file="$HQ_STORE/counters/$kind"
  hq_lock "$HQ_STORE/counters/.lock.d" --wait
  n=$(cat "$file" 2>/dev/null || echo 0)
  n=$((n + 1))
  echo "$n" > "$file"
  hq_unlock "$HQ_STORE/counters/.lock.d"
  printf '%s%s\n' "$kind" "$n"
}

# タスクの読み書き。続けて打たれても番号や中身がぶつからないよう、1 つずつ通す。
tasks_locked=""
lock_tasks() {
  [ -z "$tasks_locked" ] || return 0
  mkdir -p "$HQ_STORE/tasks"
  hq_lock "$HQ_STORE/tasks/.lock.d" --wait
  tasks_locked=1
  trap 'hq_unlock "$HQ_STORE/tasks/.lock.d"' EXIT
}
tasks() {
  command -v python3 > /dev/null || die "タスクを扱うには python3 が要ります"
  lock_tasks
  HQ_STORE=$HQ_STORE python3 "$hq_script_dir/tasks.py" "$hq_ledger_name" "$@"
}

check_sid() { [[ "$1" =~ ^S[0-9]+$ ]] || [ "$1" = "-" ] || die "S番号は S12 の形で渡してください（現在: $1）"; }

set_state() {
  local file="$ledger/$1.md" tmp
  [ -f "$file" ] || die "$1 は台帳にありません"
  tmp=$(mktemp "$ledger/.tmp.XXXXXX")
  awk -v s="$2" 'NR==1 && $0=="---" {f=1; print; next} f && $0=="---" {f=0} f && /^state: / {print "state: " s; next} {print}' "$file" > "$tmp"
  mv "$tmp" "$file"
}

# 打つ人がそのまま貼れるように、引数を必要なときだけ単一引用符で囲む。
quote_args() {
  local out="" a
  for a in "$@"; do
    if [[ "$a" =~ ^[A-Za-z0-9_./:=@%+,-]+$ ]]; then
      out+=" $a"
    else
      out+=" '${a//\'/\'\\\'\'}'"
    fi
  done
  printf '%s' "${out# }"
}

write_item() {
  # 引数: ID 種類 S番号 見出し、続けて追加の「キー: 値」行。本文は標準入力から読む
  local id=$1 kind=$2 sid=$3 title=$4 file tmp
  shift 4
  file="$ledger/$id.md"
  # 書きかけを Orca のパネルに読ませないよう、書き終えてから名前を付ける
  tmp=$(mktemp "$ledger/.tmp.XXXXXX")
  # 同じ PR・issue・S番号のお願いを足し直したときは、古い中身を残さず書き直す。
  # 🧹 の pid が古いまま残ると、生きているセッションを閉じたと取り違える。
  {
    echo "---"
    echo "id: $id"
    echo "kind: $kind"
    echo "session: $sid"
    echo "title: $title"
    echo "state: open"
    echo "created: $(now)"
    local line
    for line in "$@"; do printf '%s\n' "$line"; done
    echo "---"
    cat
  } > "$tmp"
  mv "$tmp" "$file"
  echo "$id"
}

# 文字数の上限を確かめる。超えた文はパネルで切れるか、出なくなるため
check_length() {
  [ "$(jq -rn --arg s "$2" '$s | length')" -le "$3" ] || die "$1 は $3 文字までです"
}

# 優先度・理由・URL・説明の引数を読み、台帳へ書く行を meta に、残りの引数を rest に入れる。
# -- より後ろは人が打つコマンドなので読まない。
meta=() rest=() meta_url="" meta_questions="" meta_step="" meta_task=""
parse_meta() {
  local priority="" reason="" about=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --) rest+=("$@"); break ;;
      --questions) meta_questions=1; shift; continue ;;
      --priority|--reason|--url|--about|--step|--task)
        [ -n "${2:-}" ] && [ "$2" != "--" ] || die "$1 には値を渡してください"
        case "$1" in
          --priority) priority=$2 ;;
          --reason) reason=$2 ;;
          --url) meta_url=$2 ;;
          --about) about=$2 ;;
          --step) meta_step=$2 ;;
          --task) meta_task=$2 ;;
        esac
        shift 2
        ;;
      *) rest+=("$1"); shift ;;
    esac
  done
  if [ -n "$priority$reason" ]; then
    [[ "$priority" =~ ^(urgent|soon|anytime)$ ]] || die "--priority は urgent・soon・anytime のどれかです（現在: $priority）"
    [ -n "$reason" ] || die "--priority には --reason で理由を添えてください"
    check_length --reason "$reason" 200
    meta+=("priority: $priority" "reason: $reason")
  fi
  if [ -n "$meta_url" ]; then
    [[ "$meta_url" =~ ^https?://[^/[:space:]][^[:space:]]*$ ]] || die "--url は http:// か https:// で始めてください（現在: $meta_url）"
    check_length --url "$meta_url" 1000
    meta+=("url: $meta_url")
  fi
  if [ -n "$about" ]; then
    check_length --about "$about" 1000
    meta+=("about: $about")
  fi
}

# gh が見るリポジトリの URL。watch.sh が見張る PR・issue と同じものを指すよう、gh と同じ順で選ぶ。
# gh repo set-default で決めたもの、無ければ upstream・github・origin の順である。
gh_remote_url() {
  local key value name
  read -r key value < <(git -C "$HQ_STORE" config --get-regexp '^remote\..*\.gh-resolved$' 2>/dev/null) || true
  if [ -n "${value:-}" ] && [ "$value" != base ]; then
    echo "https://github.com/${value#github.com/}"
    return
  fi
  key=${key#remote.}
  for name in ${key:+"${key%.gh-resolved}"} upstream github origin; do
    git -C "$HQ_STORE" remote get-url "$name" 2>/dev/null && return
  done
  return 1
}

# リモートが GitHub なら、PR か issue の URL を meta に足す。--url を渡されていれば何もしない。
add_github_url() {
  local origin
  [ -z "$meta_url" ] || return 0
  origin=$(gh_remote_url) || return 0
  if [[ "$origin" =~ ^(https://([^@/]+@)?github\.com/|git@github\.com:|ssh://git@github\.com/)([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)$ ]]; then
    origin=${BASH_REMATCH[3]}
    meta+=("url: https://github.com/${origin%.git}/$1/$2")
  fi
}

# 選ぶ項目の JSON を標準入力から読み、確かめてから 1 行にそろえて出す。
read_questions() {
  local out
  out=$(jq -cs '
    def fail($m): error("NG:" + $m);
    def word($what; $max):
      if type != "string" or test("^\\s*$") then fail($what + "が空です")
      elif test("[\\n\\r]") then fail($what + "に改行を入れないでください: " + .)
      elif length > $max then fail($what + "は " + ($max | tostring) + " 文字までです: " + .)
      else . end;
    # 省いたときと false は同じに扱う
    def flag($what): if . == null then false elif type == "boolean" then . else fail($what + "は true か false で書いてください") end;
    if length != 1 then fail("JSON を 1 つだけ渡してください") else .[0] end
    | if type != "array" or length == 0 then fail("項目の配列を渡してください") else . end
    | map(
        if type != "object" then fail("項目は name と options のあるオブジェクトで書いてください") else . end
        | (.name | word("項目の name"; 40)) as $name
        | (.multiple | flag("「" + $name + "」の multiple ")) as $multiple
        | (.options | if type != "array" or length < 2 then fail("「" + $name + "」の options は 2 つ以上の配列で書いてください") else . end
          | map(
              if type == "string" then {label: .}
              elif type == "object" then {label: .label} + (if has("text") then {text: .text} else {} end)
                + (if .exclusive | flag("「" + $name + "」の exclusive ") then {exclusive: true} else {} end)
              else fail("「" + $name + "」の選択肢は、文字列か label と text で書いてください") end
              | .label |= word("「" + $name + "」の選択肢の label"; 40)
              | if has("text") then .text |= word("「" + $name + "」の選択肢の text"; 200) else . end)) as $options
        | ($options | map(.label)) as $labels
        | if ($labels | unique | length) != ($labels | length) then fail("「" + $name + "」に同じ label の選択肢があります") else . end
        | if (.recommend | type) as $t | $t != "null" and $t != "string" then fail("「" + $name + "」の recommend には label を 1 つだけ書いてください") else . end
        | if (.recommend != null) and (.recommend as $r | $labels | index([$r]) == null) then fail("「" + $name + "」の recommend が選択肢にありません") else . end
        | if ($multiple | not) and any($options[]; .exclusive) then fail("「" + $name + "」の exclusive は、multiple を true にした項目でだけ使えます") else . end
        | {name: $name} + (if $multiple then {multiple: true} else {} end) + (if .recommend != null then {recommend} else {} end) + {options: $options})
    | if (map(.name) | unique | length) != length then fail("同じ name の項目があります") else . end' 2>&1) || {
    case "$out" in
      *NG:*) out=${out#*NG:}; die "--questions: ${out%%$'\n'*}" ;;
      *) die "--questions: 標準入力を JSON として読めません: ${out%%$'\n'*}" ;;
    esac
  }
  printf '%s' "$out"
}

add() {
  local kind=${1:-} sid=${2:-}
  case "$kind" in
    task) shift; tasks add-task "$@"; return ;;
    tasks) shift; tasks add-tasks "$@"; return ;;
  esac
  [ -n "$kind" ] && [ -n "$sid" ] || die "add には種類と S番号を渡してください"
  check_sid "$sid"
  shift 2
  # 採番より前に弾く。弾いた件に番号を使わないため
  [[ "$*" != *$'\n'* ]] || die "見出しとコマンドに改行を入れないでください。台帳の 1 行に収まらなくなります"
  # 名前の前後の空白をそのまま比べる cleanup だけは、引数を読み替えずに渡す
  if [ "$kind" != cleanup ]; then
    parse_meta "$@"
    set -- ${rest[@]+"${rest[@]}"}
    [ -z "$meta_questions" ] || [ "$kind" = ask ] || die "--questions は add ask でだけ使えます"
    # 相手のタスクと段階は、依頼を書く前に確かめる
    if [ -n "$meta_step$meta_task" ]; then
      # 段階を書き終えるまで、ほかの操作に割り込ませない
      lock_tasks
      meta_task=$(tasks target "$sid" "$meta_task" "$meta_step") || exit $?
      meta+=("task: $meta_task")
    elif [ "$sid" != - ] && [ -d "$HQ_STORE/tasks" ]; then
      # 書かれていなくても、子のタスクが 1 件ならその依頼とする。決まらなくても依頼は足す
      meta_task=$(tasks guess "$sid") || meta_task=""
      [ -z "$meta_task" ] || meta+=("task: $meta_task")
    fi
  fi
  case "$kind" in
    R)
      [ -n "${1:-}" ] || die "見出しを渡してください"
      write_item "$(next_id R)" R "$sid" "$1" ${meta[@]+"${meta[@]}"}
      ;;
    ask)
      [ -n "${1:-}" ] || die "見出しを渡してください"
      [ $# -eq 1 ] || die "add ask の引数が読めません: $2"
      [[ "${meta[*]-}" == *"priority: "* ]] || die "add ask には --priority と --reason が要ります"
      check_length 見出し "$1" 200
      local form=approve questions
      if [ -n "$meta_questions" ]; then
        questions=$(read_questions)
        form=choose
        meta+=("questions: $questions")
      elif [ ! -t 0 ] && IFS= read -r -t 1 -n 1 _; then
        # 選択肢が抜けたまま 👀 として人へ出さない
        die "標準入力に中身があります。選ぶ項目を渡すなら --questions を付けてください"
      fi
      # 種類は U のままにする。前からあるパネルや台帳の道具でも、番号と見出しが並ぶ
      write_item "$(next_id U)" U "$sid" "$1" "ask: $form" "${meta[@]}" < /dev/null
      ;;
    U)
      local title=${1:-} dir="" host=""
      [ -n "$title" ] || die "見出しを渡してください"
      shift
      while [ $# -gt 0 ] && [ "$1" != "--" ]; do
        case "$1" in
          -C) dir=${2:-}; shift 2 ;;
          --host) host=1; shift ;;
          *) die "add U の引数が読めません: $1" ;;
        esac
      done
      [ "${1:-}" = "--" ] || die "コマンドの前に -- を置いてください"
      shift
      [ $# -gt 0 ] || die "コマンドを渡してください"
      [ -n "$dir" ] || [ -n "$host" ] || die "-C <打つ場所> か --host のどちらかを渡してください"
      local id cmd
      id=$(next_id U)
      if [ -n "$host" ]; then
        cmd=$(quote_args "$@")
        write_item "$id" U "$sid" "$title" "place: host" "command: $cmd" ${meta[@]+"${meta[@]}"} < /dev/null
      else
        # どこで打たれても HQ の保管先へ書くよう、保管先を前に付けて渡す
        # 人が打つパスは、メインの作業ツリーのものにする。HQ が worktree にいると、
        # その worktree を消した後にパスが無くなるため。メイン側に無いとき（プラグインで入れたとき・
        # 試験用の保管先など）は自分の隣を使う。
        local run="$HQ_STORE/../skills/hq/scripts/run.sh"
        if [ -x "$run" ]; then run=$(cd "$(dirname "$run")" && pwd)/run.sh; else run=$hq_script_dir/run.sh; fi
        cmd=$(quote_args "HQ_STORE=$HQ_STORE" "$run" "$id" -C "$dir" -- "$@")
        write_item "$id" U "$sid" "$title" "place: local" "command: $cmd" ${meta[@]+"${meta[@]}"} < /dev/null
      fi
      ;;
    merge)
      [[ "${1:-}" =~ ^[0-9]+$ ]] || die "PR 番号を渡してください"
      [ $# -eq 1 ] || die "add merge の引数が読めません: $2"
      add_github_url pull "$1"
      write_item "merge-$1" merge "$sid" "#$1 のマージ" "target: $1" ${meta[@]+"${meta[@]}"} < /dev/null
      ;;
    close)
      [[ "${1:-}" =~ ^[0-9]+$ ]] || die "issue 番号を渡してください"
      [ $# -eq 1 ] || die "add close の引数が読めません: $2"
      add_github_url issues "$1"
      write_item "close-$1" close "$sid" "#$1 のクローズ" "target: $1" ${meta[@]+"${meta[@]}"} < /dev/null
      ;;
    cleanup)
      [ "$sid" != "-" ] || die "cleanup には S番号が要ります"
      local name=${1:-} f pid start
      [ -n "$name" ] || die "内部名（ListAgents の名前）を渡してください"
      pid=""
      for f in "$HQ_SESSIONS_DIR"/*.json; do
        [ -f "$f" ] || continue
        # 名前の空白類（NBSP など）は、普通の空白 1 つにそろえ前後を落として、session_names.py と同じ基準で比べる
        jq -e --arg n "$name" '
          def norm: gsub("[\\s\u001c-\u001f\u0085\u00a0\u2000-\u200a\u2028\u2029\u202f\u3000]+"; " ") | sub("^ "; "") | sub(" $"; "");
          (.name // "" | tostring | norm) == ($n | norm)' "$f" > /dev/null || continue
        start=$(jq -r '.procStart // empty' "$f")
        local p
        p=$(jq -r '.pid // empty' "$f")
        if [ -n "$p" ] && [ "$(hq_proc_start "$p")" = "$start" ]; then pid=$p; break; fi
      done
      [ -n "$pid" ] || die "$name は登録簿に生きたセッションとして見つかりません。既に閉じている可能性があります"
      write_item "cleanup-$sid" cleanup "$sid" "$sid のセッションを閉じる" "target: $name" "pid: $pid" "procstart: $start" < /dev/null
      ;;
    *) die "種類は R・ask・U・merge・close・cleanup・task・tasks のどれかです（現在: $kind）" ;;
  esac
  [ -z "$meta_step" ] || tasks step "$meta_task" "$meta_step"
}

# 番号を進める。S に T番号が添えられたら、確かめてから番号を取り、結び付ける。
next() {
  local kind=${1:-} id
  shift || true
  if [ $# -eq 0 ]; then
    next_id "$kind"
    return
  fi
  [ "$kind" = S ] || die "T番号を添えられるのは next S だけです"
  tasks check-link "$@"
  id=$(next_id S)
  tasks link "$id" "$@"
  echo "$id"
}

# 未解決の項目を、ID の番号順で 1 行 1 ファイルのパスとして出す。
open_items() {
  local f state
  for f in "$ledger"/$1*.md; do
    [ -f "$f" ] || continue
    state=$(hq_field "$f" state)
    [ "$state" = done ] && continue
    printf '%s\n' "$f"
  done | sort -V
}

# 優先度と理由を「（急ぎ: 理由）」の形で出す。優先度の無い件では何も出さない。
priority_note() {
  local label
  case "$(hq_field "$1" priority)" in
    urgent) label=急ぎ ;;
    soon) label=早めに ;;
    anytime) label=いつでも ;;
    *) return 0 ;;
  esac
  printf '（%s: %s）' "$label" "$(hq_field "$1" reason)"
}

# 見てほしいページと説明を、入れ子の箇条書きで出す。
detail_lines() {
  local url about
  url=$(hq_field "$1" url)
  about=$(hq_field "$1" about)
  [ -z "$url" ] || printf '  - %s\n' "$url"
  [ -z "$about" ] || printf '  - %s\n' "$about"
}

# 見て答えてもらう依頼を 1 件出す。
print_ask() {
  local f=$1 mark=👀
  [ "$(hq_field "$f" ask)" = choose ] && mark=🗳️
  printf -- '- %s %s %s %s%s\n' "$mark" "$(hq_field "$f" id)" "$(hq_field "$f" session)" "$(hq_field "$f" title)" "$(priority_note "$f")"
  detail_lines "$f"
  if [ "$mark" = 🗳️ ]; then
    hq_field "$f" questions | jq -r '.[] | .recommend as $r | "  - \(.name)\(if .multiple then "（複数選択可）" else "" end): " + ([.options[] | .label + (if .text then "「\(.text)」" else "" end) + (if .label == $r then "（おすすめ）" else "" end)] | join(" / "))'
  fi
}

list() {
  local f
  case "${1:-}" in
    R)
      while IFS= read -r f; do
        local mark=""
        [ "$(hq_field "$f" state)" = wait ] && mark=" ⏸"
        printf -- '- %s%s %s %s%s\n' "$(hq_field "$f" id)" "$mark" "$(hq_field "$f" session)" "$(hq_field "$f" title)" "$(priority_note "$f")"
      done < <(open_items R)
      ;;
    ask)
      while IFS= read -r f; do
        [ -z "$(hq_field "$f" ask)" ] || print_ask "$f"
      done < <(open_items U)
      while IFS= read -r f; do
        [ -z "$(hq_field "$f" ask)" ] || continue
        local note=""
        [ "$(hq_field "$f" place)" = host ] && note="（別の環境で打ち、終わったら「$(hq_field "$f" id) 打った」と伝えてください）"
        printf -- '- 🙋 %s %s %s%s%s\n' "$(hq_field "$f" id)" "$(hq_field "$f" session)" "$(hq_field "$f" title)" "$(priority_note "$f")" "$note"
        detail_lines "$f"
        printf -- '\n  ```sh\n  %s\n  ```\n\n' "$(hq_field "$f" command)"
      done < <(open_items U)
      while IFS= read -r f; do
        printf -- '- 🔀 %s（%s）%s\n' "$(hq_field "$f" title)" "$(hq_field "$f" session)" "$(priority_note "$f")"
        detail_lines "$f"
      done < <(open_items merge-)
      while IFS= read -r f; do
        local s
        s=$(hq_field "$f" session)
        if [ "$s" = "-" ]; then s=""; else s="（$s）"; fi
        printf -- '- 🔒 %s%s%s\n' "$(hq_field "$f" title)" "$s" "$(priority_note "$f")"
        detail_lines "$f"
      done < <(open_items close-)
      while IFS= read -r f; do
        printf -- '- 🧹 %s\n' "$(hq_field "$f" title)"
      done < <(open_items cleanup-)
      ;;
    task) shift; tasks list "$@" ;;
    *) die "list には R・ask・task のどれかを渡してください" ;;
  esac
}

cmd=${1:-}
[ -n "$cmd" ] || die "サブコマンドを渡してください（next・add・list・show・set・step・link・unlink）"
shift
case "$cmd" in
  next) next "$@" ;;
  add) add "$@" ;;
  list) list "$@" ;;
  step)
    [ $# -eq 2 ] || die "step には T番号と段階を渡してください"
    tasks step "$@"
    ;;
  link | unlink)
    [[ "${1:-}" =~ ^S[0-9]+$ ]] || die "S番号は S12 の形で渡してください（現在: ${1:-}）"
    tasks "$cmd" "$@"
    ;;
  end | unlinked)
    # タスクを使っていない保管先では何もしない
    [ ! -d "$HQ_STORE/tasks" ] || tasks "$cmd" "$@"
    ;;
  show)
    if [[ "${1:-}" =~ ^T[0-9]+$ ]]; then tasks show "$1"; exit; fi
    [ -f "$ledger/${1:-}.md" ] || die "${1:-} は台帳にありません"
    cat "$ledger/$1.md"
    ;;
  set)
    if [[ "${1:-}" =~ ^T[0-9]+$ ]]; then tasks state "$1" "${2:-}"; exit; fi
    [[ "${2:-}" =~ ^(open|wait|done)$ ]] || die "状態は open・wait・done のどれかです"
    set_state "${1:-}" "$2"
    ;;
  *) die "サブコマンドは next・add・list・show・set・step・link・unlink のどれかです（現在: $cmd）" ;;
esac
