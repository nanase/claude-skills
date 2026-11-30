#!/usr/bin/env bash
# orca.sh — Orca で動く HQ が、子のワークスペースを作って起動し、完了後に片付ける。手順の理由は ../ORCA.md にある。
#
# 使い方:
#   orca.sh launch <ハンドオフ> <ワークスペース名> --hq-name <HQ のセッション名> --hq-to '<HQ の内部名 [ref]>' [--opus]
#       モデルとエフォートは常に明示して渡す。モデルの既定は sonnet、--opus のときだけ opus。エフォートは high。
#       Orca の既定のモデルに任せると、Orca の設定しだいで Opus になる。起動したモデルを MODEL= で出す
#       origin/main を取り直し、そこからワークスペースを作って子を起動する。子へ渡す 3 行は
#       ハンドオフの title と、メインの作業ツリーからの絶対パスで組む。3 行目には、HQ の内部名から
#       枝番を除いた頭（hq-ec [0830b3] なら hq-）と、HQ の sessionId（環境変数
#       CLAUDE_CODE_SESSION_ID）も添える。子が宛先を見失ったときに、頭の探索と hq_address.sh で使う。
#       子はチャット（--surface chat）で立ち上げる。ターミナルの子は、アカウントを切り替えると旧アカウントの
#       まま使えなくなる。チャットを開けずターミナルへ落ちたときは、SURFACE=terminal を標準エラーへ出す
#       子を起動した後に、各アカウントの sessions を共有先へのリンクに掛け直す（_sessions.sh）
#       作った worktree に .envrc があれば、direnv allow を済ませてから子を起動する（--setup skip では
#       セットアップの中の許可が掛からず、.envrc の環境変数が読み込まれない）。失敗したら子を起動せず止める。
#       作った worktree のパスを、ハンドオフの frontmatter に worktree: として書き足す
#   orca.sh cleanup <ハンドオフ>
#       frontmatter の worktree: のパスで、未コミットの変更と未 push のコミットが無いことを確かめてから、
#       ワークスペース（worktree・ローカルブランチ・子のセッション）を消し、ハンドオフを .done/ へ移す。
#       リモートブランチは、開いている PR が無く、今の先端がマージ済みの PR の head と一致するときだけ消す。
#       消さなかったときは REMOTE_KEPT= で理由を出す（gh が失敗したときも残す）。
#       変更が残っていれば何も消さずに終了 3 で止まる。
#       HQ_CLEANUP_CACHE_DIRS（空白区切り、既定は空）に挙げたフォルダは、読み取り専用のファイルを含むキャッシュ
#       として扱う。消す前に書き込み権限を付け、worktree を消した後にそれだけが残ったら残骸として消す
#       （例: devenv を使うリポジトリなら HQ_CLEANUP_CACHE_DIRS=.devenv）
#
# <ハンドオフ> は保管先（_store.sh）の中のファイル名か、そのパス。
# 環境変数 ORCA_CLI_COMMAND（Orca が設定する）の CLI を使う。
set -euo pipefail

# shellcheck source=_store.sh
. "$(dirname "$0")/_store.sh"
# shellcheck source=_sessions.sh
. "$(dirname "$0")/_sessions.sh"

die() { echo "orca.sh: $*" >&2; exit 2; }

orca=${ORCA_CLI_COMMAND:-}
[ -n "$orca" ] || die "ORCA_CLI_COMMAND が空です。Orca の中で打ってください"

main_tree=$(cd "$HQ_STORE/../.." && pwd)

handoff_path() {
  local f=$1
  [ -f "$f" ] || f="$HQ_STORE/$1"
  [ -f "$f" ] || die "ハンドオフが見つかりません: $1"
  printf '%s/%s' "$(cd "$(dirname "$f")" && pwd)" "$(basename "$f")"
}

# frontmatter に key: value を足す。既にあれば書き換える
set_field() {
  local f=$1 k=$2 v=$3 tmp
  tmp=$(mktemp)
  awk -v k="$k" -v v="$v" '
    NR==1 && $0=="---" {print; fm=1; next}
    fm && index($0, k": ")==1 {print k": "v; done=1; next}
    fm && $0=="---" {if (!done) print k": "v; print; fm=0; next}
    {print}' "$f" > "$tmp"
  cat "$tmp" > "$f"
  rm -f "$tmp"
}

launch() {
  local file name hq_name="" hq_to="" model=sonnet
  [ $# -ge 2 ] || die "launch <ハンドオフ> <ワークスペース名> --hq-name … --hq-to … [--opus]"
  file=$(handoff_path "$1"); name=$2; shift 2
  while [ $# -gt 0 ]; do
    case "$1" in
      --hq-name) hq_name=${2:-}; shift 2 ;;
      --hq-to) hq_to=${2:-}; shift 2 ;;
      --opus) model=opus; shift ;;
      *) die "launch の引数が読めません: $1" ;;
    esac
  done
  [[ "$name" =~ ^s[0-9]+-[a-z0-9-]+$ ]] || die "ワークスペース名は s<番号>-<スラッグ>（英小文字・数字・-）にしてください（現在: $name）"
  [ -n "$hq_name" ] && [ -n "$hq_to" ] || die "--hq-name と --hq-to を渡してください"
  [[ "$hq_to" =~ ^.+\ \[[0-9a-f]+\]$ ]] || die "--hq-to は ListAgents の「内部名 [ref]」の形で渡してください（現在: $hq_to）"
  [ -z "$(hq_field "$file" worktree)" ] || die "このハンドオフは起動済みです（worktree: $(hq_field "$file" worktree)）"
  local title
  title=$(hq_field "$file" title)
  [ -n "$title" ] || die "ハンドオフに title がありません"

  # Orca の内部名は「ワークスペース名-枝番」の形で、開き直しても枝番しか変わらない。
  # 子が宛先を見失ったときの手がかりとして、枝番と ref を除いた頭を 3 行目に添える
  local prompt hq_prefix line3
  hq_prefix=$(printf '%s' "$hq_to" | sed -nE 's/^(.+)-[0-9a-z]+ \[[0-9a-f]+\]$/\1/p')
  line3="HQ のセッション名は $hq_name、宛先は $hq_to です。"
  [ -z "$hq_prefix" ] || line3="${line3%。}（内部名の頭は ${hq_prefix}-）。"
  # 内部名・ref・ソケットは、アカウントを切り替えると変わる。sessionId は変わらないので、
  # 子が hq_address.sh で今の宛先を引き直せるよう添える
  [ -z "${CLAUDE_CODE_SESSION_ID:-}" ] || line3="${line3%。}。sessionId は ${CLAUDE_CODE_SESSION_ID} です。"
  prompt="セッション名: $title
$file を最初に読み、その指示に従って着手してください。
$line3"

  git -C "$main_tree" fetch -q origin main
  local out path
  # 子を起動する前に .envrc を許可するため、作成と起動を 2 段に分ける。--agent を付けて作ると、
  # 子は create が返る前から走り、最初の Bash が未許可の環境（.envrc の環境変数が欠ける）で動いてしまう
  out=$("$orca" worktree create --name "$name" --repo "path:$main_tree" \
    --no-parent --base-branch origin/main --setup skip --json)
  path=$(printf '%s' "$out" | python3 -c 'import json,sys; print(json.load(sys.stdin)["result"]["worktree"]["path"])') \
    || die "worktree の作成結果を読めません: $out"
  # worktree は作れているので、この後の失敗でもパスは記録する。cleanup で片付けられるようにするため
  set_field "$file" worktree "$path"
  echo "WORKTREE=$path"
  # --setup skip はセットアップのスクリプトを通らず、.envrc が未許可のまま残る。そのままだと .envrc の
  # 環境変数が読み込まれない。許可は作った直後の 1 回で足りる。.envrc の無いリポジトリでは何もしない
  # 失敗したときは子を起動せずに止まる。許可を済ませてから agent launch で起動し直せる
  if [ -f "$path/.envrc" ]; then
    command -v direnv > /dev/null || die "direnv が見つかりません。$path の .envrc は未許可で、子は起動していません"
    direnv allow "$path" || die "direnv allow に失敗しました。$path の .envrc は未許可で、子は起動していません"
  fi
  # チャットで立ち上げる。ターミナルの子は、アカウントを切り替えると旧アカウントのまま残って使えなくなる
  # （../ORCA.md の「切り替えたときの動き」）。チャットの子は切り替え後も続けられた
  local launched
  launched=$("$orca" agent launch --worktree "path:$path" \
    --agent claude --surface chat --model "$model" --effort high --prompt "$prompt" --json) \
    || die "子の起動に失敗しました。worktree は作成済みです: $path"
  echo "MODEL=$model EFFORT=high"
  # チャットを開けないと、Orca はターミナルへ落ちることがある。結果の outcome.kind は、チャットなら
  # structured。それ以外（読めないときを含む）は、ターミナルで立ち上がったものとして警告する
  local kind
  kind=$(printf '%s' "$launched" | python3 -c 'import json,sys; print(json.load(sys.stdin)["result"]["outcome"]["kind"])' 2> /dev/null) || kind=""
  if [ "$kind" = structured ]; then
    echo "SURFACE=chat"
  else
    echo "SURFACE=terminal (outcome.kind=${kind:-読めません})。チャットで立ち上がっていません。アカウントを切り替えると、この子は旧アカウントのまま使えなくなります" >&2
  fi
  # Orca は子を立ち上げた直後に、アカウントの sessions を実ディレクトリへ作り直すことがある。
  # そのままだと HQ と子が互いの ListAgents に出ない。失敗しても起動は済んでいるので、知らせるだけにする
  hq_relink_sessions || echo "LINK の掛け直しに失敗しました。../ORCA.md の「アカウントを切り替える」を見てください" >&2
}

cleanup() {
  local file path branch
  [ $# -eq 1 ] || die "cleanup <ハンドオフ>"
  file=$(handoff_path "$1")
  path=$(hq_field "$file" worktree)
  [ -n "$path" ] || die "ハンドオフに worktree: がありません"
  if [ -d "$path" ]; then
    branch=$(git -C "$path" branch --show-current)
    # push 済みかは、どのリモートブランチにも含まれないコミットが残っていないかで見る。
    # 上流では判定しない。origin/main から作った worktree は上流が origin/main になり、-u を付けずに
    # push するとそのまま残る。スカッシュマージの後は、上流との比較では必ず未 push に見えるため
    local unpushed
    git -C "$path" fetch -q origin
    unpushed=$(git -C "$path" log --oneline HEAD --not --remotes=origin)
    if [ -n "$(git -C "$path" status --short)" ] || [ -n "$unpushed" ]; then
      echo "未コミットの変更か未 push のコミットが残っています。何も消していません: $path" >&2
      git -C "$path" status --short >&2
      [ -z "$unpushed" ] || echo "$unpushed" >&2
      exit 3
    fi
    # キャッシュの中の読み取り専用のファイルは、rm -rf が Permission denied になる
    local cache_dirs="${HQ_CLEANUP_CACHE_DIRS:-}" d
    for d in $cache_dirs; do
      [ ! -d "$path/$d" ] || chmod -R u+w "$path/$d"
    done
    local rm_out
    if ! rm_out=$("$orca" worktree rm --worktree "path:$path" --delete-branch --json 2>&1); then
      # git の worktree・ブランチ・セッションが消えた後にフォルダだけ残って失敗することがある。
      # 中身が HQ_CLEANUP_CACHE_DIRS のフォルダだけなら残骸なので消して続ける。それ以外は止めて知らせる
      # git の失敗を「未登録」と取り違えない。出力は先に変数へ取る（grep -q とのパイプは pipefail で結果が狂う）
      local registered
      registered=$(git -C "$main_tree" worktree list --porcelain) \
        || { echo "git worktree list に失敗しました。$path を確かめてください: $rm_out" >&2; exit 4; }
      local only_cache=0 left
      if [ -d "$path" ] && [ -n "$cache_dirs" ]; then
        only_cache=1
        while IFS= read -r left; do
          [[ " $cache_dirs " == *" $left "* ]] || only_cache=0
        done < <(ls -A "$path")
      fi
      if [ -d "$path" ] && ! grep -Fxq "worktree $path" <<< "$registered" && [ "$only_cache" = 1 ]; then
        chmod -R u+w "$path"
        rm -rf "$path"
      else
        echo "orca worktree rm に失敗しました。$path を確かめてください: $rm_out" >&2
        exit 4
      fi
    fi
    echo "REMOVED=$path"
    if [ -n "$branch" ] && [ -n "$(git -C "$main_tree" ls-remote --heads origin "$branch")" ]; then
      # マージ前に片付けると、push 済みのブランチを消して開いている PR も閉じる。
      # 開いている PR が無く、マージ済みの PR の head が今のリモートの先端と一致するときだけ消す。
      # 先端を見るのは、マージの後に push したコミットを、過去のマージ履歴だけで消さないため。
      # --limit は既定の 30 件では、同じブランチの古い PR を取りこぼすので広げる
      local pr_states remote_tip
      remote_tip=$(git -C "$main_tree" ls-remote --heads origin "$branch" | cut -f1)
      if ! pr_states=$(cd "$main_tree" && gh pr list --head "$branch" --state all --limit 200 \
        --json state,headRefOid --jq '.[] | "\(.state) \(.headRefOid)"' 2>&1); then
        echo "REMOTE_KEPT=$branch (PR の状態を取れませんでした: $pr_states)"
      elif grep -q '^OPEN ' <<< "$pr_states"; then
        echo "REMOTE_KEPT=$branch (開いている PR があります)"
      elif ! grep -Fxq "MERGED $remote_tip" <<< "$pr_states"; then
        echo "REMOTE_KEPT=$branch (リモートの先端が、マージ済みの PR の head と一致しません)"
      else
        # 確かめた後に別の push があっても消さないよう、先端が同じときだけ消す
        if git -C "$main_tree" push -q origin --delete "$branch" --force-with-lease="refs/heads/$branch:$remote_tip"; then
          echo "REMOTE_DELETED=$branch"
        else
          echo "REMOTE_KEPT=$branch (確かめた後に先端が変わったか、削除に失敗しました)"
        fi
      fi
    fi
  else
    echo "worktree は既にありません: $path" >&2
  fi
  mkdir -p "$HQ_STORE/.done"
  mv "$file" "$HQ_STORE/.done/"
  echo "DONE=$(basename "$file")"
}

cmd=${1:-}; shift || true
case "$cmd" in
  launch) launch "$@" ;;
  cleanup) cleanup "$@" ;;
  *) die "サブコマンドは launch か cleanup です" ;;
esac
