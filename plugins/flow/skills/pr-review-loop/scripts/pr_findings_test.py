#!/usr/bin/env python3
"""pr_findings_test.py — pr_findings.py がレビュー本文の形式の揺れを取りこぼさないことを確かめる。

`python3 pr_findings_test.py` で走る。標準ライブラリだけを使い、CI には載せていない。
pr_findings.py を触るときに手元で走らせること。

検体は実際のレビュー本文の形式から、判定に効く骨格だけを残して合成してある。testdata/pr_findings/ の
ファイルも同じで、印・見出し・強調・入れ子・件数の書き方を実物どおりに持つ。
形式が増えたらここに検体を足す。
"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

from pr_findings import (
    EXIT_UNREADABLE,
    REPLIED,
    RESOLVED,
    SECTION_MARKERS,
    UNADDRESSED,
    classify_inline_threads,
    render,
    scan_reviews,
    section_span,
    strip_blockquote,
)

# 畳み形式。節も対象ファイルも `<details>` でまとめる。
DETAILS_FORM = """**Actionable comments posted: 0**

<details>
<summary>⚠️ Outside diff range comments (2)</summary><blockquote>

<details>
<summary>src/web/pages/users/model.test.ts (1)</summary><blockquote>

`154-168`: _🎯 Functional Correctness_ | _🟡 Minor_ | _⚡ Quick win_

**通知閾値の境界値を追加してください。**

現在のテストは `18` と `84` のみを検証しています。

<!-- cr-comment:v1:aaaaaaaaaaaaaaaaaaaaaaaa -->

</blockquote></details>
<details>
<summary>src/server/service/user.go (1)</summary><blockquote>

`89-100`: _🔐 Security_ | _🟠 Major_ | _⚡ Quick win_

**閲覧範囲を確認してください。**

<!-- cr-comment:v1:bbbbbbbbbbbbbbbbbbbbbbbb -->

</blockquote></details>

</blockquote></details>

<details>
<summary>🧹 Nitpick comments (1)</summary><blockquote>

<details>
<summary>src/server/service/user.go (1)</summary><blockquote>

`12-14`: _📐 Maintainability & Code Quality_ | _🔵 Trivial_

**import を並べ替えてください。**

<!-- cr-comment:v1:cccccccccccccccccccccccc -->

</blockquote></details>

</blockquote></details>

<details>
<summary>ℹ️ Review info</summary>

<details>
<summary>📥 Commits</summary>

Reviewing files that changed from the base of the PR.

</details>

</details>
"""

# 太字形式。節の全体が引用ブロックに入り、節の見出しは太字で、対象ファイルは項目ごとの
# `<summary>` 末尾の `<code>` に入る。見出しが `<code>` を含む検体（2 件目）も混ぜてある。
# 項目の見出しは 1 件目が同じ行に本文を続け、2 件目が 1 行を占める形で、どちらの書かれ方も含めてある。
BLOCKQUOTE_FORM = """
> [!CAUTION]
> Some comments are outside the diff and can't be posted inline due to GitHub limitations.
>
> **⚠️ Outside diff range comments (2)**
>
> <details>
> <summary><em>🟠 Major</em> · <em>🗄️ Data Integrity &amp; Integration</em> · <code>scripts/record-results.ts:198-230</code></summary><blockquote>
>
> `198-230`: _🗄️ Data Integrity & Integration_ | _🟠 Major_ | _⚡ Quick win_
>
> **担当列を条件付きで保護してから書き込む。** `readPlaces` が担当列を読み取った後、排他制御はありません。
>
> <details>
> <summary>🤖 Prompt for AI Agents</summary>
>
> ```
> In `@scripts/record-results.ts` around lines 198 - 230, ...
> ```
>
> </details>
>
> <!-- cr-comment:v1:dcd0c0c176d47a161c8614d9 -->
>
> </blockquote></details>
> <details>
> <summary><em>🟡 Minor</em> · <code>forbidden</code> 中は <code>load()</code> を停止してください。 · <code>src/web/pages/orders/OrderSection.tsx:167-174</code></summary><blockquote>
>
> `167-174`: _🎯 Functional Correctness_ | _🟡 Minor_ | _⚡ Quick win_
>
> **`forbidden` 中は `load()` を停止してください。**
>
> `load()` の先頭で `forbidden` を確認してください。
>
> <!-- cr-comment:v1:0b6ebd1b6447b308bb1209b7 -->
>
> </blockquote></details>

<details>
<summary>🤖 Prompt for all review comments with AI agents</summary>

```
Outside diff comments:
In `@scripts/record-results.ts`:
- Around line 198-230: ...
```

</details>

---

<details>
<summary>ℹ️ Review info</summary>

<details>
<summary>📥 Commits</summary>

Reviewing files that changed from the base of the PR.

</details>

</details>
"""

# 太字形式のうち、項目の先頭行が行範囲だけでなく `パス:行` になる形。
# `<summary>` 末尾の `<code>` はファイル名だけでディレクトリを含まず、観点・重大度の行は先頭行の
# 次の行に分かれる。
PATH_LINE_FORM = """
> [!CAUTION]
> Some comments are outside the diff and can't be posted inline due to GitHub limitations.
>
> **⚠️ Outside diff range comments (1)**
>
> <details>
> <summary><em>🟡 Minor</em> · worktree の分岐を <code>branch-setup</code> に委譲してください。 · <code>SKILL.md:28-31</code></summary><blockquote>
>
> `docs/flow/SKILL.md:28-31`
> _🎯 Functional Correctness_ | _🟡 Minor_ | _⚡ Quick win_
>
> **worktree の分岐を `branch-setup` に委譲してください。**
>
> 両方の手順を満たす順序がありません。
>
> <!-- cr-comment:v1:318a31cf5cd8404e051971f5 -->
>
> </blockquote></details>

---

<details>
<summary>🤖 Prompt to fix review comments</summary>

```
Outside diff comments:
Review comments at @docs/flow/SKILL.md:
- Around line 28-31: ...
```

</details>

---

<details>
<summary>ℹ️ Review info</summary>

</details>
"""


TESTDATA = Path(__file__).parent / "testdata" / "pr_findings"


def body(name: str) -> str:
    return (TESTDATA / name).read_text(encoding="utf-8")


def review(*bodies: str) -> list[dict]:
    return [
        {"id": 1000 + n, "submitted_at": "2026-10-30T00:40:51Z", "user": {"login": "coderabbitai[bot]"}, "body": b}
        for n, b in enumerate(bodies)
    ]


def findings(*bodies: str) -> dict:
    return scan_reviews(review(*bodies)).found


class DetailsFormTest(unittest.TestCase):
    """畳み形式。従来から読めていた形式を壊していないことを確かめる。"""

    def setUp(self) -> None:
        self.found = findings(DETAILS_FORM)

    def test_outside_diff_2件を拾う(self) -> None:
        items = list(self.found["outside_diff"].values())
        self.assertEqual(len(items), 2)
        self.assertEqual(
            [(i["path"], i["line"]) for i in items],
            [
                ("src/web/pages/users/model.test.ts", "154-168"),
                ("src/server/service/user.go", "89-100"),
            ],
        )
        self.assertEqual(items[0]["title"], "通知閾値の境界値を追加してください。")
        self.assertEqual(items[0]["severity"], "🟡 Minor")
        self.assertEqual(items[0]["fingerprint"], "aaaaaaaaaaaaaaaaaaaaaaaa")

    def test_nitpickを別の節として拾う(self) -> None:
        items = list(self.found["nitpick"].values())
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["fingerprint"], "cccccccccccccccccccccccc")

    def test_節の終わりで打ち切る(self) -> None:
        """Review info 以降の畳みを指摘として読み込まない。"""
        fingerprints = {i["fingerprint"] for i in self.found["outside_diff"].values()}
        self.assertNotIn("cccccccccccccccccccccccc", fingerprints)


class BlockquoteFormTest(unittest.TestCase):
    """太字形式。畳み形式しか読めないと、この形式の指摘を丸ごと取りこぼす。"""

    def setUp(self) -> None:
        self.found = findings(BLOCKQUOTE_FORM)

    def test_outside_diff_2件を拾う(self) -> None:
        items = list(self.found["outside_diff"].values())
        self.assertEqual(len(items), 2)
        self.assertEqual(
            [(i["path"], i["line"]) for i in items],
            [
                ("scripts/record-results.ts", "198-230"),
                ("src/web/pages/orders/OrderSection.tsx", "167-174"),
            ],
        )
        self.assertEqual(items[0]["severity"], "🟠 Major")
        self.assertEqual(items[0]["title"], "担当列を条件付きで保護してから書き込む。")
        self.assertEqual(items[0]["fingerprint"], "dcd0c0c176d47a161c8614d9")

    def test_見出しにcodeを含む項目もパスを取り違えない(self) -> None:
        items = list(self.found["outside_diff"].values())
        self.assertEqual(items[1]["path"], "src/web/pages/orders/OrderSection.tsx")

    def test_節の外の畳みを読み込まない(self) -> None:
        """節の直後の "Prompt for all review comments" を項目として数えない。"""
        self.assertEqual(len(self.found["outside_diff"]), 2)
        self.assertEqual(self.found["nitpick"], {})


class PathLineFormTest(unittest.TestCase):
    """項目の先頭行が `パス:行` の形。"""

    def setUp(self) -> None:
        self.found = findings(PATH_LINE_FORM)

    def test_outside_diff_1件を拾う(self) -> None:
        items = list(self.found["outside_diff"].values())
        self.assertEqual(len(items), 1)
        self.assertEqual((items[0]["path"], items[0]["line"]), ("docs/flow/SKILL.md", "28-31"))
        self.assertEqual(items[0]["severity"], "🟡 Minor")
        self.assertEqual(items[0]["title"], "worktree の分岐を `branch-setup` に委譲してください。")
        self.assertEqual(items[0]["fingerprint"], "318a31cf5cd8404e051971f5")

    def test_節の終わりをPrompt_to_fixの畳みで打ち切る(self) -> None:
        text = strip_blockquote(PATH_LINE_FORM)
        start, end = section_span(text, SECTION_MARKERS["outside_diff"])
        self.assertNotIn("Prompt to fix review comments", text[start:end])

    def test_本文中のコードスパンだけの行を次の項目と取り違えない(self) -> None:
        """関連箇所を `パス:行` だけの行で示しても、元の項目のフィンガープリントを奪わない。"""
        body = PATH_LINE_FORM.replace(
            "> 両方の手順を満たす順序がありません。\n",
            "> 両方の手順を満たす順序がありません。\n>\n> `docs/flow/branch-setup.md:43`\n",
        )
        items = list(findings(body)["outside_diff"].values())
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["fingerprint"], "318a31cf5cd8404e051971f5")


class StrongEmphasisFormTest(unittest.TestCase):
    """観点・重大度が太字の形。

    検体は testdata/pr_findings/ にある。`<summary>` の強調が `<strong>`、観点の行が
    `**観点** | **重大度** | **工数**` になり、斜体を前提にした読み取りでは 0 件になる。
    """

    def test_outside_diff_1件のレビューを拾う(self) -> None:
        items = list(findings(body("strong_outside_diff_1.md"))["outside_diff"].values())
        self.assertEqual(
            items,
            [
                {
                    "path": "src/server/errors/order.go",
                    "line": "53-56",
                    "severity": "🟡 Minor",
                    "title": "`cancelled` 状態を含む文言に修正してください。",
                    "fingerprint": "5f1c0a9d2e7b4c6a8d3e1f20",
                }
            ],
        )

    def test_outside_diff_5件のレビューを1件ずつ拾う(self) -> None:
        items = list(findings(body("strong_outside_diff_5.md"))["outside_diff"].values())
        self.assertEqual(
            [(i["path"], i["line"], i["fingerprint"]) for i in items],
            [
                ("src/server/errors/invoice.go", "107-110", "a41e7c2b9d0f3e5a6c8b1d47"),
                ("src/server/errors/payment.go", "97-99", "b52f8d3c0e1a4f6b7d9c2e58"),
                ("src/server/errors/shipment.go", "116-120", "c63a9e4d1f2b5a7c8e0d3f69"),
                ("src/server/errors/shipment.go", "132-136", "d74b0f5e2a3c6b8d9f1e4a70"),
                ("src/server/errors/refund.go", "108-112", "e85c1a6f3b4d7c9e0a2f5b81"),
            ],
        )
        self.assertEqual({i["severity"] for i in items}, {"🟡 Minor"})

    def test_見出しを観点の行と取り違えない(self) -> None:
        """観点の行も行頭の太字で始まる。見出しは、その次の太字から取る。"""
        items = list(findings(body("strong_outside_diff_5.md"))["outside_diff"].values())
        self.assertEqual(items[0]["title"], "更新理由に合うエラー文言に変更してください。")
        self.assertEqual(items[3]["title"], "`ErrShipmentUpdateNotAllowed` の文言を更新してください。")

    def test_2回のレビューの和集合は6件になる(self) -> None:
        found = findings(body("strong_outside_diff_1.md"), body("strong_outside_diff_5.md"))
        self.assertEqual(len(found["outside_diff"]), 6)
        self.assertEqual(found["nitpick"], {})

    def test_nitpickの重大度も太字から読む(self) -> None:
        """Nitpick は畳み形式のまま、観点の行だけが太字に変わる。"""
        items = list(findings(body("strong_nitpick.md"))["nitpick"].values())
        self.assertEqual(
            items,
            [
                {
                    "path": "src/web/pages/orders/OrderSection.tsx",
                    "line": "147-147",
                    "severity": "🔵 Trivial",
                    "title": "`#222222` を共有トークンに置き換えてください。",
                    "fingerprint": "f96d2b7a4c5e8d0f1b3a6c92",
                }
            ],
        )


class ColonCountFormTest(unittest.TestCase):
    """件数がコロンの後ろに付く形。

    検体は testdata/pr_findings/ にある。節の見出しが `Nitpick comments: 1`、ファイルの畳みが
    `パス: 1` になり、括弧の件数を前提にした読み取りでは 0 件になる。
    観点の行は `**📐 Maintainability & Code Quality** | **🔵 Trivial** | **💤 Low value**` である。
    """

    def test_nitpick1件を拾う(self) -> None:
        items = list(findings(body("colon_count_nitpick.md"))["nitpick"].values())
        self.assertEqual(
            items,
            [
                {
                    "path": "src/web/lib/confirm-dialog-action.ts",
                    "line": "47-68",
                    "severity": "🔵 Trivial",
                    "title": "`reload` の失敗が `run` の呼び出し元へ伝わる点を確認してください。",
                    "fingerprint": "0a7e3c8b5d6f9e1a2c4b7d03",
                }
            ],
        )

    def test_括弧の件数の形と混在してもOutside_diffを拾う(self) -> None:
        """Outside diff が `: N`、Nitpick が `(N)` の形でも、古い形式を壊さず読む。"""
        colon = body("colon_count_nitpick.md").replace("🧹 Nitpick comments: 1", "⚠️ Outside diff range comments: 1")
        found = findings(colon, DETAILS_FORM)
        self.assertEqual(len(found["outside_diff"]), 3)
        self.assertEqual(len(found["nitpick"]), 1)

    def test_節の外の畳みを読み込まない(self) -> None:
        found = findings(body("colon_count_nitpick.md"))
        self.assertEqual(len(found["nitpick"]), 1)
        self.assertEqual(found["outside_diff"], {})


class PictureIconFormTest(unittest.TestCase):
    """見出しなどのアイコンが `<picture>` タグになった形。

    検体は testdata/pr_findings/ にある。節の見出しが
    `<summary><picture>…</picture> Nitpick comments: 1</summary>` になり、絵文字が無くなった。
    観点の行は `**<picture>…</picture> Trivial** · **観点** · **工数**` で、区切りが `·`、重大度が先頭の語だけである。
    絵文字の見出しだけを前提にした読み取りは 0 件になっていた。
    """

    def test_nitpick1件を拾う(self) -> None:
        items = list(findings(body("picture_nitpick.md"))["nitpick"].values())
        self.assertEqual(
            items,
            [
                {
                    "path": "src/web/components/NavDrawer.test.ts",
                    "line": "183-193",
                    "severity": "Trivial",
                    "title": "`onClose` が `logout` より先に呼ばれることをテストしてください。",
                    "fingerprint": "3b7e1c94a0d25f86e1c4b7a9",
                }
            ],
        )

    def test_節の外の畳みを読み込まない(self) -> None:
        found = findings(body("picture_nitpick.md"))
        self.assertEqual(len(found["nitpick"]), 1)
        self.assertEqual(found["outside_diff"], {})

    def test_パス先行形式でもpicture形式と中点区切りを読む(self) -> None:
        """検体は行先行形式なので、先頭行を `パス:行` だけの行に組み替えて確かめる。"""
        path_first = body("picture_nitpick.md").replace(
            "`183-193`: **<picture>",
            "`src/web/components/NavDrawer.test.ts:183-193`\n**<picture>",
        )
        items = list(findings(path_first)["nitpick"].values())
        self.assertEqual(
            [(i["path"], i["line"], i["severity"]) for i in items],
            [("src/web/components/NavDrawer.test.ts", "183-193", "Trivial")],
        )

    def test_Outside_diffの見出しも拾う(self) -> None:
        picture = body("picture_nitpick.md").replace("Nitpick comments: 1", "Outside diff range comments: 1")
        found = findings(picture)
        self.assertEqual(len(found["outside_diff"]), 1)
        self.assertEqual(found["nitpick"], {})

    def test_Trivial以外の重大度も読む(self) -> None:
        major = body("picture_nitpick.md").replace("</picture> Trivial**", "</picture> Major**")
        items = list(findings(major)["nitpick"].values())
        self.assertEqual([i["severity"] for i in items], ["Major"])

    def test_見出しの語だけの畳みを節と取り違えない(self) -> None:
        """アイコンの無い `<summary>Commits` などは、節の終わりにも始まりにも数えない。"""
        plain = body("picture_nitpick.md").replace("<summary>src/web", "<summary>Commits</summary><summary>src/web")
        self.assertEqual(len(findings(plain)["nitpick"]), 1)

    def test_絵文字の見出しと混在しても和集合になる(self) -> None:
        found = findings(body("picture_nitpick.md"), body("colon_count_nitpick.md"))
        self.assertEqual(len(found["nitpick"]), 2)

    def test_出力に未対応のnitpickが出る(self) -> None:
        reviews = [{"user": {"login": "coderabbitai[bot]"}, "body": body("picture_nitpick.md")}]
        out = render({"reviews": reviews})
        self.assertIn("## 未対応 (1 件)", out)
        self.assertIn("[nitpick] (Trivial) src/web/components/NavDrawer.test.ts:L183-193", out)


class FollowUpFormTest(unittest.TestCase):
    """差分の外の指摘が `## Follow-up Comments` の下に出る形。

    検体は testdata/pr_findings/ にある。節の見出しが `Outside diff range comments (N)` から
    `## Follow-up Comments`（件数なし）になり、項目ごとの `<summary>` にバッジ画像が付いた。見出しで節を探す
    読み取りは 0 件になり、Minor の指摘が未対応に出なかった。
    ファイルと行は、項目の先頭行ではなく「Review comment at @パス at line N:」の欄から読む。
    """

    def test_at_lineの形で1件を拾う(self) -> None:
        found = findings(body("follow_up_1.md"))
        self.assertEqual(
            list(found["follow_up"].values()),
            [
                {
                    "path": "docs/README.md",
                    "line": "120",
                    "severity": "Minor",
                    "title": "README の手順の数（5）が、同じ節の一覧（4）と食い違っています。",
                    "fingerprint": "9c41e7a2b05d3f68a1e2c4d7",
                }
            ],
        )

    def test_折り返されたaround_linesの形で2件を拾う(self) -> None:
        """パスと行番号が別の行に折り返されていても、ディレクトリ付きのパスと行範囲を読む。"""
        found = findings(body("follow_up_2.md"))
        self.assertEqual(
            [(i["path"], i["line"], i["fingerprint"]) for i in found["follow_up"].values()],
            [
                (
                    "src/web/pages/orders/OrderFormModal.svelte",
                    "950-960",
                    "6d2f0a8b31c7e9a4f5b8d1e3",
                ),
                (
                    "src/web/pages/orders/OrderFormModal.svelte",
                    "407-434",
                    "a1f8e3c6d4b2907e5c3a6f12",
                ),
            ],
        )

    def test_従来の節には入らない(self) -> None:
        found = findings(body("follow_up_2.md"))
        self.assertEqual((found["outside_diff"], found["nitpick"]), ({}, {}))

    def test_読み取りの問題は無い(self) -> None:
        for name in ("follow_up_1.md", "follow_up_2.md"):
            self.assertEqual(scan_reviews(review(body(name))).problems, [], name)

    def test_見出しが変わっても件数は変わらない(self) -> None:
        """節の見出しは分類に使うだけである。見出しを読めなくても、印で数え、分類を other にする。"""
        renamed = body("follow_up_2.md").replace("## Follow-up Comments", "## 次の見出し")
        scan = scan_reviews(review(renamed))
        self.assertEqual(len(scan.found["other"]), 2)
        self.assertEqual(scan.found["follow_up"], {})
        self.assertEqual(scan.problems, [])

    def test_修正指示の欄が無くても印で数える(self) -> None:
        """場所は読めなくなるが、件数は変わらない。読めない場所は (unknown) で出す。"""
        no_prompt = body("follow_up_2.md")
        while "<!-- ai-agent-prompt:start -->" in no_prompt:
            a = no_prompt.index("<!-- ai-agent-prompt:start -->")
            b = no_prompt.index("<!-- ai-agent-prompt:end -->") + len("<!-- ai-agent-prompt:end -->")
            no_prompt = no_prompt[:a] + no_prompt[b:]
        scan = scan_reviews(review(no_prompt))
        self.assertEqual([i["path"] for i in scan.found["follow_up"].values()], ["(unknown)", "(unknown)"])
        self.assertEqual(len(scan.found["follow_up"]), 2)

    def test_出力に未対応が出る(self) -> None:
        out = render({"reviews": review(body("follow_up_1.md"))})
        self.assertIn("## 未対応 (1 件)", out)
        self.assertIn("- [follow-up] (Minor) docs/README.md:L120 — README の手順の数", out)
        self.assertIn("## Follow-up Comments (全 1 件)", out)

    def test_対応記録のフィンガープリントで対応済みになる(self) -> None:
        data = {
            "reviews": review(body("follow_up_1.md")),
            "issue_comments": [
                {"user": {"login": "someone"}, "body": "対応した。cr-comment:v1:9c41e7a2b05d3f68a1e2c4d7"}
            ],
        }
        out = render(data)
        self.assertIn("## 未対応 (0 件)", out)
        self.assertIn("- ✅ 対応記録あり docs/README.md:L120 (Minor) fingerprint:9c41e7a2b05d3f68a1e2c4d7", out)

    def test_ほかのレビューとの和集合になる(self) -> None:
        found = findings(body("follow_up_2.md"), body("follow_up_1.md"), body("follow_up_2.md"))
        self.assertEqual(len(found["follow_up"]), 3)


class AdditionalCommentsTest(unittest.TestCase):
    """「Additional comments」の問題なしの項目にも、指摘と同じ印が付く。

    検体は testdata/pr_findings/ にある。`LGTM!` だけの項目 9 件に `cr-comment` の印が付いている。
    印を数えるだけだと、問題なしの項目を未対応の指摘と誤る。

    この検体には、印も修正指示の欄も持たない `Unverified finding` の項目が 1 件ある。
    見出しは `Additional comments: 10` だが、印は 9 件である。LGTM だけの本文を作るために、
    以降のテストは見出しの件数を 9 に直した本文を使う。
    """

    LGTM_ONLY = body("additional_lgtm.md").replace("Additional comments: 10", "Additional comments: 9")

    def test_LGTMの項目は指摘に数えない(self) -> None:
        scan = scan_reviews(review(self.LGTM_ONLY))
        self.assertEqual({kind: len(items) for kind, items in scan.found.items()}, dict.fromkeys(scan.found, 0))
        self.assertEqual(len(scan.lgtm), 9)
        self.assertEqual(scan.problems, [])

    def test_出力は未対応0件で問題なしの件数を出す(self) -> None:
        out = render({"reviews": review(self.LGTM_ONLY)})
        self.assertIn("## 未対応 (0 件)\n\nなし\n", out)
        self.assertIn("## 問題なしの項目 (全 9 件", out)

    def test_LGTM以外の項目は指摘に数える(self) -> None:
        """Additional comments の中でも、LGTM だけでない項目は、印があれば指摘として数える。"""
        text = self.LGTM_ONLY.replace(
            "`484-498`: LGTM!", "`484-498`: **<picture></picture> Minor** · **観点**\n\n**直してください。**"
        )
        scan = scan_reviews(review(text))
        self.assertEqual([i["fingerprint"] for i in scan.found["additional"].values()], ["2e4b6d8f0a1c3e5a7b9d1f3c"])
        self.assertEqual(len(scan.lgtm), 8)

    def test_印の無いUnverified_findingは止まる(self) -> None:
        """この検体は、見出しの 10 件に対して印が 9 件である。黙って 0 件にしない。"""
        scan = scan_reviews(review(body("additional_lgtm.md")))
        self.assertEqual(len(scan.problems), 1)
        self.assertIn("Additional comments の見出しは 10 件、節の中の印は 9 件で合わない", scan.problems[0])

    def test_印が1件も無いAdditional_commentsも止まる(self) -> None:
        """Unverified finding の Trivial 1 件だけで、印も修正指示の欄も無い。
        これを読み飛ばして未対応 0 件・終了 0 と出していた。"""
        scan = scan_reviews(review(body("additional_unverified.md")))
        self.assertEqual(len(scan.problems), 1)
        self.assertIn("Additional comments の見出しは 1 件、節の中の印は 0 件で合わない", scan.problems[0])
        out = render({"reviews": review(body("additional_unverified.md"))})
        self.assertIn("なし（読めない指摘があるので、0 件と判定できない）", out)


class UnreadableTest(unittest.TestCase):
    """拾えた指摘の数が、本文の別の数と合わないときは、読めない指摘があるとして止める。

    突き合わせに使える数は、実際のレビュー本文で確かめた。`Actionable comments posted: N` は
    インラインの指摘の件数で、本文の指摘の印とは数える対象が違う。使えるのは、
    修正指示の欄の数・見出しの `(N)` の件数（Outside diff・Nitpick・Additional comments）・
    印が 0 件なのに指摘の構造があること、の 3 つである。
    """

    def problems(self, text: str) -> list[str]:
        return scan_reviews(review(text)).problems

    def test_印が1つ読めないと修正指示の欄の数と合わない(self) -> None:
        broken = body("follow_up_2.md").replace("<!-- cr-comment:v1:a1f8e3c6d4b2907e5c3a6f12 -->", "")
        problems = self.problems(broken)
        self.assertEqual(len(problems), 1)
        self.assertIn("修正指示の欄が 2 件、LGTM でない印が 1 件で合わない", problems[0])
        self.assertTrue(problems[0].startswith("レビュー 1000（2026-10-30T00:40:51Z）: "))

    def test_印の書式が変わると印が0件の指摘として止まる(self) -> None:
        """フィンガープリントの印そのものが変わっても、修正指示の欄と見出しが残っていれば気付く。"""
        renamed = body("follow_up_2.md").replace("cr-comment:v1:", "cr-comment:v2:")
        problems = self.problems(renamed)
        self.assertEqual(len(problems), 2)
        self.assertIn("指摘の印が 0 件だが、修正指示の欄・「Review comment at」の文・Follow-up Comments の見出しがある", problems[1])

    def test_見出しだけで印も欄も無い新書式は止まる(self) -> None:
        text = "<!-- coderabbit-ai-generated:v1 -->\n\n## Follow-up Comments\n\n<details><summary>指摘</summary></details>\n"
        problems = self.problems(text)
        self.assertEqual(len(problems), 1)
        self.assertIn("Follow-up Comments の見出しがある", problems[0])

    def test_修正指示の欄の始まりと終わりが合わないと止まる(self) -> None:
        broken = body("follow_up_1.md").replace("<!-- ai-agent-prompt:end -->", "", 1)
        self.assertIn("修正指示の欄の始まり 1 件と終わり 0 件が合わない", self.problems(broken)[0])

    def test_見出しの件数と節の中の印が合わないと止まる(self) -> None:
        broken = DETAILS_FORM.replace("Outside diff range comments (2)", "Outside diff range comments (3)")
        problems = self.problems(broken)
        self.assertEqual(len(problems), 1)
        self.assertIn("Outside diff range comments の見出しは 3 件、節の中の印は 2 件で合わない", problems[0])

    def test_コロンの件数の見出しも突き合わせる(self) -> None:
        broken = body("picture_nitpick.md").replace("Nitpick comments: 1", "Nitpick comments: 2")
        self.assertIn("Nitpick comments の見出しは 2 件、節の中の印は 1 件で合わない", self.problems(broken)[0])

    def test_件数が合う本文は止まらない(self) -> None:
        for name in (
            "strong_nitpick.md",
            "strong_outside_diff_1.md",
            "strong_outside_diff_5.md",
            "colon_count_nitpick.md",
            "picture_nitpick.md",
            "follow_up_2.md",
            "follow_up_1.md",
        ):
            self.assertEqual(self.problems(body(name)), [], name)
        for text in (DETAILS_FORM, BLOCKQUOTE_FORM, PATH_LINE_FORM, AdditionalCommentsTest.LGTM_ONLY):
            self.assertEqual(self.problems(text), [])

    def test_Follow_upの項目を先に出たNitpickの節に数えない(self) -> None:
        """Nitpick の節の後ろに Follow-up Comments が続いても、節の範囲は見出しで終わる。"""
        follow_up = body("follow_up_1.md")
        marker = "<!-- coderabbit-ai-generated:v1 -->\n"
        text = body("picture_nitpick.md").replace("\n---\n", "\n" + follow_up.replace(marker, "", 1) + "\n---\n", 1)
        scan = scan_reviews(review(text))
        self.assertEqual((len(scan.found["nitpick"]), len(scan.found["follow_up"])), (1, 1))
        self.assertEqual(scan.problems, [])

    def test_Actionable件数は本文の印と突き合わせない(self) -> None:
        """インラインだけのレビューは、Actionable が 1 以上でも本文の印は 0 件で、それが正しい。"""
        text = "<!-- coderabbit-ai-generated:v1 -->\n\n**Actionable comments posted: 5**\n\n<details>\n<summary>ℹ️ Review info</summary>\n\n</details>\n"
        self.assertEqual(self.problems(text), [])

    def test_CodeRabbit以外のレビューは見ない(self) -> None:
        reviews = [{"user": {"login": "author"}, "body": "## Follow-up Comments\n"}]
        self.assertEqual(scan_reviews(reviews).problems, [])

    def test_1件でも合わないレビューがあれば出力に警告が出る(self) -> None:
        broken = body("follow_up_1.md").replace("<!-- cr-comment:v1:9c41e7a2b05d3f68a1e2c4d7 -->", "")
        reviews = review(body("follow_up_2.md")) + review(broken)
        out = render({"reviews": reviews})
        self.assertIn(f"## ⚠️ 読めない指摘がある（終了コード {EXIT_UNREADABLE}）", out)
        self.assertIn("未対応 (2 件)", out)

    def test_0件のときも読めないなら0件と言い切らない(self) -> None:
        broken = body("follow_up_1.md").replace("cr-comment:v1:", "cr-comment:v2:")
        out = render({"reviews": review(broken)})
        self.assertIn("## 未対応 (0 件)\n\nなし（読めない指摘があるので、0 件と判定できない）", out)

    def run_main(self, text: str) -> subprocess.CompletedProcess:
        data = {"reviews": review(text), "inline_comments": [], "issue_comments": [], "resolved_map": {}}
        return subprocess.run(
            [sys.executable, str(Path(__file__).parent / "pr_findings.py")],
            input=json.dumps(data),
            capture_output=True,
            text=True,
            check=False,
        )

    def test_読めないときは終了コード4で止まる(self) -> None:
        broken = body("follow_up_1.md").replace("<!-- ai-agent-prompt:end -->", "", 1)
        result = self.run_main(broken)
        self.assertEqual(result.returncode, EXIT_UNREADABLE)
        self.assertIn("読めない指摘がある", result.stdout)

    def test_読めるときは終了コード0(self) -> None:
        result = self.run_main(body("follow_up_1.md"))
        self.assertEqual(result.returncode, 0)
        self.assertIn("## 未対応 (1 件)", result.stdout)


class InlineThreadStateTest(unittest.TestCase):
    """インライン指摘のスレッドを、解決済み・返信済み・未対応に分ける。

    権限の設定によっては、スレッドを解決済みにできない。直さないと決めて理由を返した指摘は、
    解決済みにならなくても対応記録ありと数える。検体の骨格は、返信済みのスレッドが「未解決」のまま
    残った実例に倣った。
    """

    @staticmethod
    def comment(id: int, login: str, created_at: str, root: int | None = None) -> dict:
        c = {
            "id": id,
            "user": {"login": login},
            "created_at": created_at,
            "path": "src/server/a.go",
            "line": 10,
            "body": f"本文 {id}",
        }
        if root:
            c["in_reply_to_id"] = root
        return c

    def states(self, comments: list[dict], resolved: dict | None = None) -> dict:
        return {c["id"]: s for c, s in classify_inline_threads(comments, resolved or {}, "author")}

    def test_返信の無い指摘は未対応(self) -> None:
        self.assertEqual(self.states([self.comment(1, "coderabbitai[bot]", "2026-10-27T01:00:00Z")]), {1: UNADDRESSED})

    def test_解決済みは返信の有無によらず解決済み(self) -> None:
        comments = [
            self.comment(1, "coderabbitai[bot]", "2026-10-27T01:00:00Z"),
            self.comment(2, "coderabbitai[bot]", "2026-10-27T01:00:00Z"),
            self.comment(3, "author", "2026-10-27T02:00:00Z", root=2),
        ]
        self.assertEqual(self.states(comments, {"1": True, "2": True}), {1: RESOLVED, 2: RESOLVED})

    def test_作者が最後に返信したスレッドは返信済み(self) -> None:
        comments = [
            self.comment(1, "coderabbitai[bot]", "2026-10-27T01:00:00Z"),
            self.comment(2, "author", "2026-10-27T02:00:00Z", root=1),
        ]
        self.assertEqual(self.states(comments), {1: REPLIED})

    def test_返信の後にCodeRabbitが反論したら未対応に戻る(self) -> None:
        comments = [
            self.comment(1, "coderabbitai[bot]", "2026-10-27T01:00:00Z"),
            self.comment(2, "author", "2026-10-27T02:00:00Z", root=1),
            self.comment(3, "coderabbitai[bot]", "2026-10-27T03:00:00Z", root=1),
        ]
        self.assertEqual(self.states(comments), {1: UNADDRESSED})

    def test_CodeRabbitの反論に再び返信したら返信済み(self) -> None:
        comments = [
            self.comment(1, "coderabbitai[bot]", "2026-10-27T01:00:00Z"),
            self.comment(2, "author", "2026-10-27T02:00:00Z", root=1),
            self.comment(3, "coderabbitai[bot]", "2026-10-27T03:00:00Z", root=1),
            self.comment(4, "author", "2026-10-27T04:00:00Z", root=1),
        ]
        self.assertEqual(self.states(comments), {1: REPLIED})

    def test_返信の並びがidの順でなくても発言時刻の最後で決める(self) -> None:
        comments = [
            self.comment(1, "coderabbitai[bot]", "2026-10-27T01:00:00Z"),
            self.comment(4, "author", "2026-10-27T02:00:00Z", root=1),
            self.comment(3, "coderabbitai[bot]", "2026-10-27T03:00:00Z", root=1),
        ]
        self.assertEqual(self.states(comments), {1: UNADDRESSED})

    def test_作者以外の人が返信しても未対応(self) -> None:
        """別の人間レビュアーの同意は、作者が応えた記録にならない。"""
        comments = [
            self.comment(1, "coderabbitai[bot]", "2026-10-27T01:00:00Z"),
            self.comment(2, "reviewer", "2026-10-27T02:00:00Z", root=1),
        ]
        self.assertEqual(self.states(comments), {1: UNADDRESSED})

    def test_人のレビュアーの指摘に作者が返信したら返信済み(self) -> None:
        comments = [
            self.comment(1, "reviewer", "2026-10-27T01:00:00Z"),
            self.comment(2, "author", "2026-10-27T02:00:00Z", root=1),
        ]
        self.assertEqual(self.states(comments), {1: REPLIED})

    def test_人のレビュアーが続けて書いたら未対応に戻る(self) -> None:
        comments = [
            self.comment(1, "reviewer", "2026-10-27T01:00:00Z"),
            self.comment(2, "author", "2026-10-27T02:00:00Z", root=1),
            self.comment(3, "reviewer", "2026-10-27T03:00:00Z", root=1),
        ]
        self.assertEqual(self.states(comments), {1: UNADDRESSED})

    def test_返信への返信を指すコメントも起点のスレッドに数える(self) -> None:
        comments = [
            self.comment(1, "coderabbitai[bot]", "2026-10-27T01:00:00Z"),
            self.comment(2, "coderabbitai[bot]", "2026-10-27T02:00:00Z", root=1),
            self.comment(3, "author", "2026-10-27T03:00:00Z", root=2),
        ]
        self.assertEqual(self.states(comments), {1: REPLIED})

    def test_削除済みアカウントの発言は作者と数えない(self) -> None:
        comments = [
            self.comment(1, "coderabbitai[bot]", "2026-10-27T01:00:00Z"),
            {**self.comment(2, "x", "2026-10-27T02:00:00Z", root=1), "user": None},
        ]
        self.assertEqual(self.states(comments), {1: UNADDRESSED})

    def test_作者が分からないときは返信を認めない(self) -> None:
        comments = [
            self.comment(1, "coderabbitai[bot]", "2026-10-27T01:00:00Z"),
            self.comment(2, "author", "2026-10-27T02:00:00Z", root=1),
        ]
        self.assertEqual({c["id"]: s for c, s in classify_inline_threads(comments, {}, None)}, {1: UNADDRESSED})

    def test_スレッドごとに独立して数える(self) -> None:
        comments = [
            self.comment(1, "coderabbitai[bot]", "2026-10-27T01:00:00Z"),
            self.comment(2, "coderabbitai[bot]", "2026-10-27T01:00:00Z"),
            self.comment(3, "author", "2026-10-27T02:00:00Z", root=2),
        ]
        self.assertEqual(self.states(comments), {1: UNADDRESSED, 2: REPLIED})

    def test_出力は3状態を見分け返信済みを未対応の件数に数えない(self) -> None:
        data = {
            "inline_comments": [
                self.comment(1, "coderabbitai[bot]", "2026-10-27T01:00:00Z"),
                self.comment(2, "coderabbitai[bot]", "2026-10-27T01:00:00Z"),
                self.comment(3, "author", "2026-10-27T02:00:00Z", root=2),
                self.comment(4, "coderabbitai[bot]", "2026-10-27T01:00:00Z"),
                self.comment(5, "coderabbitai[bot]", "2026-10-27T01:00:00Z"),
                self.comment(6, "author", "2026-10-27T02:00:00Z", root=5),
                self.comment(7, "coderabbitai[bot]", "2026-10-27T03:00:00Z", root=5),
            ],
            "resolved_map": {"1": True},
            "pr_author": "author",
        }
        out = render(data)
        self.assertIn("## 未対応 (2 件)", out)
        self.assertIn("全 4 件: 解決済み 1 / 返信済み（対応記録あり） 1 / 未対応 2", out)
        self.assertIn("- ✅ 解決済み src/server/a.go:10 (id:1)", out)
        self.assertIn("- 💬 返信済み（対応記録あり） src/server/a.go:10 (id:2)", out)
        self.assertIn("- [inline] src/server/a.go:10 (id:4)", out)
        self.assertIn("- [inline] src/server/a.go:10 (id:5)", out)
        self.assertNotIn("- [inline] src/server/a.go:10 (id:2)", out)

    def test_全て解決済みか返信済みなら未対応0件(self) -> None:
        data = {
            "inline_comments": [
                self.comment(1, "coderabbitai[bot]", "2026-10-27T01:00:00Z"),
                self.comment(2, "author", "2026-10-27T02:00:00Z", root=1),
            ],
            "pr_author": "author",
        }
        self.assertIn("## 未対応 (0 件)\n\nなし", render(data))


class MixedTest(unittest.TestCase):
    def test_形式が混在しても和集合になる(self) -> None:
        found = findings(DETAILS_FORM, BLOCKQUOTE_FORM, body("strong_outside_diff_1.md"))
        self.assertEqual(len(found["outside_diff"]), 5)
        self.assertEqual(len(found["nitpick"]), 1)

    def test_CodeRabbit以外のレビューは読まない(self) -> None:
        reviews = [{"user": {"login": "someone"}, "body": BLOCKQUOTE_FORM}]
        self.assertEqual(scan_reviews(reviews).found["outside_diff"], {})


if __name__ == "__main__":
    unittest.main()
