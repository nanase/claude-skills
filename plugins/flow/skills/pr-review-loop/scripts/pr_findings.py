#!/usr/bin/env python3
"""pr_findings.py — pr-findings.sh から渡される JSON を集計し、Markdown で出力する。

CodeRabbit のレビュー本文は、指摘ごとに機械向けの印 `<!-- cr-comment:v1:HASH -->` を持つ。
表示の書式（節の見出し・畳み方・アイコン）は人が読むための見た目で、何度も変わってきた。
そのため、見出しで節を探して中だけを読むのをやめ、本文のどこにあっても印を 1 件の指摘として数える。
節の見出しは、取れれば指摘の分類（Outside diff・Nitpick・Follow-up）に使うだけである。

増分レビューは差分に触れた指摘しか再掲しない。そのため「最新レビューに出ない = 対応済み」は誤りで、
全レビュー本文の和集合を「一度でも指摘された項目」として扱い、対応記録（PR コメントでのフィンガープリント
言及）の有無で対応済みを判定する。

数えそこなうと未対応 0 件と誤る。これを防ぐため、レビュー本文ごとに、印の数を別の数と突き合わせる。
合わないレビューが 1 件でもあれば「読めない指摘がある」と出力し、終了コード 4 で止まる（check_review）。
どの件数が突き合わせに使えるかは、実際のレビュー本文で確かめてある。見出しの `Actionable comments posted: N`
はインラインの指摘の件数で、本文の指摘の印とは数える対象が違うので、突き合わせには使えない。

インラインの指摘は、スレッドの状態で 3 つに分ける。解決済み・返信済み（対応記録あり）・未対応である。
権限の設定によっては、スレッドを解決済みにできない（`resolveReviewThread` は GraphQL の
mutation で、禁止されていることがある）。直さないと決めて理由を返信した指摘は解決済みにならないので、返信を対応記録と数える。
判定は thread_state に書いてある。

書式の変遷と見つかっている形式は ../CODERABBIT.md にまとめてある。形式を足したら pr_findings_test.py に
検体を足し、python3 pr_findings_test.py で全形式が通ることを確かめる。
"""
import json
import re
import sys
from dataclasses import dataclass, field
from html import unescape

BOT_LOGIN = "coderabbitai[bot]"
FINGERPRINT_RE = re.compile(r"<!-- cr-comment:v1:([0-9a-f]+) -->")
# 項目の先頭行は 2 形式ある。「`行`: 観点 | 重大度」の 1 行か、「`パス:行`」だけの行の次に
# 「観点 | 重大度」の行が続く形である。後者のパスは `<summary>` 末尾の `<code>` と違って
# ディレクトリまで含むので、こちらを優先する。本文で関連箇所を `パス:行` だけの行で示すことがあり、
# それを次の項目と取り違えないよう、後者は次の行が「観点 | ...」のときに限る。
# 観点・重大度は、強調が斜体（`_観点_ | _重大度_`）の形と、太字（`**観点** | **重大度**`）の形がある。
# 太字の形では、`<summary>` の強調も `<em>` から `<strong>` に変わる。
EMPHASIS = r"(?:_|\*\*)"
# 区切りは `|` のほか、`·` がある。
SEPARATOR = r"[|·]"
ITEM_RE = re.compile(
    r"^`(?:(\d+(?:-\d+)?)`:[ \t]*(.*)"
    rf"|(\S+?):(\d+(?:-\d+)?)`[ \t]*\n({EMPHASIS}[^\n]*{EMPHASIS}[ \t]*{SEPARATOR}[^\n]*))$",
    re.MULTILINE,
)
# 見出しは行頭の太字で書かれる。1 行を占めることもあれば、同じ行に本文が続くこともある。
TITLE_RE = re.compile(r"^\*\*(.+?)\*\*", re.MULTILINE)
SEVERITY_RE = re.compile(rf"{EMPHASIS}([🔴🟠🟡🟢🔵][^_*]*){EMPHASIS}")
# 新しい書式では、アイコンが絵文字でなく `<picture>` タグになり、重大度は語だけで先頭に来る
# （`**<picture>…</picture> Trivial** · **観点** · **工数**`）。絵文字が無いので、重大度の語で拾う。
PICTURE_SEVERITY_RE = re.compile(
    r"\*\*(?:<picture>(?:(?!</picture>).)*</picture> )?(Critical|Major|Minor|Trivial|Info)\*\*"
)

# 対象ファイルの示し方も 2 形式ある。畳み形式はファイルごとに `<summary>パス (N)</summary>` で
# まとめるが、太字形式にまとめ役は無く、項目ごとの `<summary>` 末尾に `<code>パス:行</code>` が
# 入る（ファイル名だけのこともあり、そのときは ITEM_RE の先頭行が持つパスを使う）。
# その `<summary>` には重大度や見出しも並び、見出し自体が `<code>` を含むことがあるため、
# 末尾に接した最後の `<code>` だけをパスとして拾う。
# 件数は `(N)` の形と `: N` の形がある。
COUNT = r"(?: \(\d+\)|: \d+)"
FILE_RE = re.compile(rf"^<summary>([^<]+?){COUNT}</summary>", re.MULTILINE)
FILE_CODE_RE = re.compile(r"^<summary>.*<code>([^<>]+?):\d+(?:-\d+)?</code></summary>", re.MULTILINE)

# 節の見出しには 2 形式ある。CodeRabbit は畳み（`<details>`）で出すこともあれば、
# 引用ブロックの中の太字で出すこともある。
# 引用の `> ` は strip_blockquote が先に落とすので、ここでは考えなくてよい。
# 見出しの頭のアイコンは、絵文字のこともあれば、`<picture>` タグのこともある。
# 絵文字は見出しの文言と照合せず、アイコンとして読み飛ばす。
SECTION_LABELS = {
    "outside_diff": "Outside diff range comments",
    "nitpick": "Nitpick comments",
    "additional": "Additional comments",
}
ICON = r"(?:<picture>(?:(?!</picture>).)*</picture>|[^\x00-\x7f\s]+) "


def heading_pattern(label: str) -> str:
    """節見出しの 2 形式（畳みの summary・太字）どちらにも当たる断片を返す。"""
    return rf"(?:<summary>|\*\*){ICON}{re.escape(label)}"


SECTION_MARKERS = {
    kind: re.compile(heading_pattern(label) + COUNT) for kind, label in SECTION_LABELS.items()
}
# 見出しの末尾の件数。`(N)` と `: N` の両方を読む。
SECTION_COUNT_RE = re.compile(r"(?: \((\d+)\)|: (\d+))$")
# 新しい書式では、差分の外の指摘が Markdown の見出し `## Follow-up Comments` の下に出る。件数は付かない。
FOLLOW_UP_RE = re.compile(r"^#{1,6} Follow-up Comments[ \t]*$", re.MULTILINE)
# 節の終わりは、次の節の見出しか、レビュー本文の他の畳みの始まりで判定する。
STOP_MARKERS = [re.compile(heading_pattern(label)) for label in SECTION_LABELS.values()] + [FOLLOW_UP_RE] + [
    re.compile(rf"<summary>{ICON}{label}")
    for label in (
        "Prompt for all review comments with AI agents",
        "Prompt to fix review comments",
        "Autofix",
        "Review info",
        "Commits",
        "Files selected",
        "Files skipped",
    )
]

# 指摘ごとの修正指示の欄。項目の中の印の直前に置かれる。
# 場所は「Review comment at @<パス> at line N:」か「Review comment at @<パス> around lines A - B:」で、
# 幅に合わせて折り返されるため、空白は改行を含めて読む。
PROMPT_START = "<!-- ai-agent-prompt:start -->"
PROMPT_END = "<!-- ai-agent-prompt:end -->"
PROMPT_BLOCK_RE = re.compile(re.escape(PROMPT_START) + r"(.*?)" + re.escape(PROMPT_END), re.DOTALL)
PROMPT_LOCATION_RE = re.compile(
    r"Review comment at\s+@(\S+)\s+(?:at lines?|around lines?)\s+(\d+)(?:\s*-\s*(\d+))?\s*:"
)

# 印を持つ項目のうち、指摘ではないもの。「Additional comments」の問題なしの項目に付く。
LGTM_WORDS = ("LGTM!", "LGTM")

# 分類の表示順。節に入らない印は other になる。
KINDS = ("outside_diff", "nitpick", "follow_up", "additional", "other")
KIND_LABELS = {
    "outside_diff": "Outside diff range comments",
    "nitpick": "Nitpick comments",
    "follow_up": "Follow-up Comments",
    "additional": "Additional comments",
    "other": "分類できない指摘",
}
KIND_TAGS = {
    "outside_diff": "outside-diff",
    "nitpick": "nitpick",
    "follow_up": "follow-up",
    "additional": "additional",
    "other": "other",
}
# pr-findings.sh が「読めない指摘がある」ときに返す終了コード。2（引数）・3（python3 なし）の次である。
EXIT_UNREADABLE = 4


def strip_blockquote(text: str) -> str:
    return "\n".join(re.sub(r"^> ?", "", line) for line in text.split("\n"))


def span_from(text: str, start: int) -> "tuple[int, int]":
    end = len(text)
    for stop in STOP_MARKERS:
        sm = stop.search(text, start)
        if sm and sm.start() < end:
            end = sm.start()
    return start, end


def section_span(text: str, marker: "re.Pattern[str]") -> "tuple[int, int] | None":
    m = marker.search(text)
    return span_from(text, m.end()) if m else None


def kind_spans(text: str) -> "dict[str, tuple[int, int]]":
    """節ごとの範囲を、見つかったものだけ返す。印の分類にだけ使う。"""
    spans = {}
    for kind, marker in SECTION_MARKERS.items():
        span = section_span(text, marker)
        if span:
            spans[kind] = span
    fm = FOLLOW_UP_RE.search(text)
    if fm:
        spans["follow_up"] = span_from(text, fm.end())
    return spans


def file_events(text: str) -> "list[tuple[int, str]]":
    """項目の前に置かれる、対象ファイルの示し方を位置順に返す。"""
    events = []
    for file_re in (FILE_RE, FILE_CODE_RE):
        for m in file_re.finditer(text):
            path = m.group(1).strip()
            # 節の見出し自体も `<summary>見出し (N)</summary>` の形で FILE_RE に当たる。ファイルではない。
            if not any(label in path for label in SECTION_LABELS.values()):
                events.append((m.start(), path))
    return sorted(events)


def read_item(text: str, seg_start: int, marker: "re.Match[str]", spans: dict, events: list) -> dict:
    """印 1 つ分の指摘を読む。前の印の終わりから、この印の直前までを、その指摘の本文とみなす。

    印は指摘の末尾に付く。件数は印で決まり、場所や題名が読めなくても件数は変わらない
    （読めない欄は「(unknown)」などで出す）。
    """
    seg = text[seg_start : marker.start()]
    block = None
    for block in PROMPT_BLOCK_RE.finditer(seg):
        pass
    # 先頭行は、修正指示の欄より前にある。欄の中の引用を先頭行と取り違えない。
    head = seg[: block.start()] if block else seg
    im = None
    for im in ITEM_RE.finditer(head):
        pass

    kind = next((k for k in KINDS if k in spans and spans[k][0] <= marker.start() < spans[k][1]), "other")

    path, line = "(unknown)", "?"
    tags, after = "", head
    if im:
        after = head[im.end() :]
        if im.group(1):
            line, tags = im.group(1), im.group(2)
            pos = seg_start + im.start()
            path = next((p for at, p in reversed(events) if at < pos), "(unknown)")
        else:
            path, line, tags = im.group(3), im.group(4), im.group(5)
    loc = PROMPT_LOCATION_RE.search(block.group(1)) if block else None
    if loc:
        path = loc.group(1)
        line = f"{loc.group(2)}-{loc.group(3)}" if loc.group(3) else loc.group(2)

    # 項目の本文の最初の行（先頭行の続きを含む）が LGTM だけなら、指摘ではない。
    first = next((ln.strip() for ln in (tags + "\n" + after).splitlines() if ln.strip()), "")
    # 見出しは先頭行より後ろから探す。太字形式の観点の行も行頭の太字で始まるため、
    # 先頭から探すと観点を見出しと取り違える。
    title_m = TITLE_RE.search(after)
    sev_m = SEVERITY_RE.search(tags) or PICTURE_SEVERITY_RE.search(tags)
    title = title_m.group(1).strip() if title_m else (after.strip().splitlines() or [""])[0][:80]
    return {
        "kind": kind,
        "lgtm": first in LGTM_WORDS,
        "path": path,
        "line": line,
        "severity": sev_m.group(1) if sev_m else "",
        "title": unescape(title),
        "fingerprint": marker.group(1),
    }


def check_review(text: str, items: list[dict]) -> list[str]:
    """レビュー本文 1 件について、印の数が別の数と合うかを確かめる。合わない点を文で返す。

    突き合わせに使える数は、どの書式にもあるわけではない。ある数だけで確かめる。
    - 修正指示の欄の数。欄がある書式では、LGTM でない印と 1 対 1 になる
    - `Outside diff range comments (N)`・`Nitpick comments (N)`・`Additional comments (N)` の見出しの件数。
      節の中の印（LGTM を含む）と合う。Additional comments には、`Unverified finding` の付いた指摘のように、
      印も修正指示の欄も持たない項目が入ることがある。件数だけがその存在を示す
    - 印が 0 件なのに、指摘の構造（修正指示の欄・場所の文・Follow-up Comments の見出し）がある
    """
    real = [i for i in items if not i["lgtm"]]
    problems = []
    starts, ends = text.count(PROMPT_START), text.count(PROMPT_END)
    if starts != ends:
        problems.append(f"修正指示の欄の始まり {starts} 件と終わり {ends} 件が合わない")
    elif starts and starts != len(real):
        problems.append(f"修正指示の欄が {starts} 件、LGTM でない印が {len(real)} 件で合わない")
    for kind in SECTION_LABELS:
        m = SECTION_MARKERS[kind].search(text)
        if not m:
            continue
        cm = SECTION_COUNT_RE.search(m.group(0))
        declared = int(cm.group(1) or cm.group(2))
        actual = sum(1 for i in items if i["kind"] == kind)
        if declared != actual:
            problems.append(f"{SECTION_LABELS[kind]} の見出しは {declared} 件、節の中の印は {actual} 件で合わない")
    if not real:
        signs = [
            sign
            for sign, found in (
                ("修正指示の欄", starts > 0),
                ("「Review comment at」の文", "Review comment at" in text),
                ("Follow-up Comments の見出し", FOLLOW_UP_RE.search(text) is not None),
            )
            if found
        ]
        if signs:
            problems.append(f"指摘の印が 0 件だが、{'・'.join(signs)}がある")
    return problems


@dataclass
class Scan:
    """全レビュー本文の読み取り結果。

    found は分類ごとの {フィンガープリント: 項目}、lgtm は指摘ではない印のフィンガープリント、
    problems は「読めない指摘がある」理由（空なら、すべてのレビュー本文で数が合った）である。
    """

    found: dict[str, dict] = field(default_factory=lambda: {kind: {} for kind in KINDS})
    lgtm: set[str] = field(default_factory=set)
    problems: list[str] = field(default_factory=list)


def scan_reviews(reviews: list[dict]) -> Scan:
    """全レビュー本文からフィンガープリント単位の和集合を作り、数が合うかを確かめる。"""
    scan = Scan()
    for rv in reviews:
        if (rv.get("user") or {}).get("login") != BOT_LOGIN:
            continue
        body = rv.get("body") or ""
        if not body:
            continue
        text = strip_blockquote(body)
        spans = kind_spans(text)
        events = file_events(text)
        items = []
        prev = 0
        for m in FINGERPRINT_RE.finditer(text):
            items.append(read_item(text, prev, m, spans, events))
            prev = m.end()
        for problem in check_review(text, items):
            scan.problems.append(f"レビュー {rv.get('id', '?')}（{rv.get('submitted_at', '?')}）: {problem}")
        for item in items:
            fp = item["fingerprint"]
            if item["lgtm"]:
                scan.lgtm.add(fp)
                continue
            if any(fp in scan.found[kind] for kind in KINDS):
                continue
            scan.found[item["kind"]][fp] = {
                key: item[key] for key in ("path", "line", "severity", "title", "fingerprint")
            }
    scan.lgtm -= {fp for kind in KINDS for fp in scan.found[kind]}
    return scan


def first_line(body: str, limit: int = 80) -> str:
    lines = (body or "").strip().splitlines()
    return lines[0][:limit] if lines else ""


def build_evidence_corpus(issue_comments: list[dict], inline_comments: list[dict]) -> str:
    parts = []
    for c in issue_comments:
        if (c.get("user") or {}).get("login") == BOT_LOGIN:
            continue
        parts.append(c.get("body") or "")
    for c in inline_comments:
        if (c.get("user") or {}).get("login") == BOT_LOGIN:
            continue
        parts.append(c.get("body") or "")
    return "\n".join(parts)


RESOLVED = "resolved"
REPLIED = "replied"
UNADDRESSED = "unaddressed"
INLINE_LABELS = {
    RESOLVED: "解決済み",
    REPLIED: "返信済み（対応記録あり）",
    UNADDRESSED: "未対応",
}
INLINE_MARKS = {RESOLVED: "✅", REPLIED: "💬", UNADDRESSED: "❌"}


def thread_state(replies: list[dict], resolved: bool, pr_author: "str | None") -> str:
    """インライン指摘のスレッド 1 本を、解決済み・返信済み・未対応に分ける。

    解決済みは GitHub の状態を優先する。そうでなければ、最後の発言で決める。
    最後の発言が PR の作者なら、指摘に応えた返信が最後に残っているので返信済みと数える
    （理由を返した、または直した旨を返した）。
    返信の後に CodeRabbit が追って発言したときは、反論とみなして未対応に戻す。納得したときは
    CodeRabbit が自分でスレッドを解決済みにするので、そちらは解決済みで数える。
    了承だけを書いて解決しなかったときも未対応に戻る。その場合は、書かれた内容を読んで判断する。
    作者が分からないとき（pr_author が空）は、返信を対応記録と認めず未対応のままにする。
    """
    if resolved:
        return RESOLVED
    if not replies or not pr_author:
        return UNADDRESSED
    last = max(replies, key=lambda c: (c.get("created_at") or "", c["id"]))
    if (last.get("user") or {}).get("login") == pr_author:
        return REPLIED
    return UNADDRESSED


def classify_inline_threads(
    inline_comments: list[dict], resolved_map: dict, pr_author: "str | None"
) -> list[tuple[dict, str]]:
    """インライン指摘（スレッドの起点）ごとに、状態を組にして返す。

    REST のスレッドは平らで、返信は起点の id を in_reply_to_id に持つ。返信への返信を指す
    コメントがあっても起点へたどり着けるよう、起点まで辿る。
    """
    parent = {c["id"]: c.get("in_reply_to_id") for c in inline_comments}

    def root_of(comment_id: int) -> int:
        seen = {comment_id}
        while parent.get(comment_id) in parent and parent[comment_id] not in seen:
            comment_id = parent[comment_id]
            seen.add(comment_id)
        return comment_id

    replies_by_root: dict[int, list[dict]] = {}
    for c in inline_comments:
        if c.get("in_reply_to_id"):
            replies_by_root.setdefault(root_of(c["id"]), []).append(c)
    return [
        (c, thread_state(replies_by_root.get(c["id"], []), resolved_map.get(str(c["id"]), False), pr_author))
        for c in inline_comments
        if not c.get("in_reply_to_id")
    ]


def render(data: dict, scan: "Scan | None" = None) -> str:
    reviews = data.get("reviews", [])
    inline_comments = data.get("inline_comments", [])
    issue_comments = data.get("issue_comments", [])
    resolved_map = data.get("resolved_map", {})

    scan = scan or scan_reviews(reviews)
    body_findings = scan.found
    evidence = build_evidence_corpus(issue_comments, inline_comments)

    inline_threads = classify_inline_threads(inline_comments, resolved_map, data.get("pr_author"))
    inline_unresolved = [c for c, state in inline_threads if state == UNADDRESSED]

    def is_acked(item: dict) -> bool:
        fp = item.get("fingerprint")
        return bool(fp) and fp in evidence

    body_unresolved = {
        kind: [v for v in body_findings[kind].values() if not is_acked(v)] for kind in KINDS
    }

    out = []
    total_unresolved = len(inline_unresolved) + sum(len(vs) for vs in body_unresolved.values())
    out.append("# レビュー指摘一覧\n")
    if scan.problems:
        out.append(f"## ⚠️ 読めない指摘がある（終了コード {EXIT_UNREADABLE}）\n")
        out.append("次のレビュー本文は、拾えた指摘の数が本文の別の数と合わない。表示の書式が変わった可能性がある。\n")
        out.extend(f"- {p}" for p in scan.problems)
        out.append(
            "\nこの一覧は完全ではない。未対応が 0 件でも完了と判定せず、該当のレビュー本文を直接読むこと。\n"
        )
    out.append(f"## 未対応 ({total_unresolved} 件)\n")
    if total_unresolved == 0:
        out.append("なし（読めない指摘があるので、0 件と判定できない）\n" if scan.problems else "なし\n")
    for c in inline_unresolved:
        path = c.get("path", "?")
        line = c.get("line") or c.get("original_line") or "?"
        summary = first_line(c.get("body"))
        out.append(f"- [inline] {path}:{line} (id:{c['id']}) — {summary}")
    for v in body_unresolved["outside_diff"]:
        out.append(f"- [outside-diff] {v['path']}:L{v['line']} ({v['severity']}) — {v['title']}")
    for kind in KINDS:
        if kind == "outside_diff":
            continue
        for v in body_unresolved[kind]:
            sev = f" ({v['severity']})" if v["severity"] else ""
            out.append(f"- [{KIND_TAGS[kind]}]{sev} {v['path']}:L{v['line']} — {v['title']}")

    counts = {state: sum(1 for _, s in inline_threads if s == state) for state in INLINE_MARKS}
    breakdown = " / ".join(f"{INLINE_LABELS[state]} {counts[state]}" for state in INLINE_LABELS)
    out.append(f"\n## インラインコメント (全 {len(inline_threads)} 件: {breakdown})\n")
    for c, state in inline_threads:
        path = c.get("path", "?")
        line = c.get("line") or c.get("original_line") or "?"
        summary = first_line(c.get("body"))
        out.append(f"- {INLINE_MARKS[state]} {INLINE_LABELS[state]} {path}:{line} (id:{c['id']}) — {summary}")

    for kind in KINDS:
        values = list(body_findings[kind].values())
        # 従来から出していた 2 つの節は、0 件でも出す。新しい分類は、あるときだけ出す。
        if not values and kind not in ("outside_diff", "nitpick"):
            continue
        out.append(f"\n## {KIND_LABELS[kind]} (全 {len(values)} 件)\n")
        for v in values:
            mark = "✅ 対応記録あり" if is_acked(v) else "❌ 未対応"
            fp = f" fingerprint:{v['fingerprint']}" if v["fingerprint"] else ""
            sev = f" ({v['severity']})" if v["severity"] else ""
            out.append(f"- {mark} {v['path']}:L{v['line']}{sev}{fp} — {v['title']}")
    if scan.lgtm:
        out.append(f"\n## 問題なしの項目 (全 {len(scan.lgtm)} 件。指摘ではないので、未対応に数えない)")

    return "\n".join(out)


def main() -> None:
    # Windows では標準入出力がパイプへ繋がれるとロケールのコードページ（日本語環境なら
    # cp932）で開かれ、cp932 に無い文字（— や絵文字）を読み書きすると落ちる。
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    data = json.load(sys.stdin)
    scan = scan_reviews(data.get("reviews", []))
    print(render(data, scan))
    if scan.problems:
        sys.exit(EXIT_UNREADABLE)


if __name__ == "__main__":
    main()
