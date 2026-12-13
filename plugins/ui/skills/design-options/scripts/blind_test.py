#!/usr/bin/env python3
"""blind_test.py — blind.py が案の並び順と作者を伏せ、再公開しても対応を変えないことを確かめる。

`python3 blind_test.py` で走る（Windows では python）。標準ライブラリだけを使い、CI には載せていない。
"""
import contextlib
import io
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import blind  # noqa: E402


def run(argv: list, rng: random.Random | None = None) -> tuple[int, list[str]]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = blind.main(argv, rng=rng)
    return code, out.getvalue().splitlines()
class BlindTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.state = str(base / "blind.json")
        self.src = base / "src"
        self.src.mkdir()
        self.out = base / "page"
        self.out.mkdir()
        for author in ("claude", "codex", "current"):
            (self.src / f"{author}.html").write_text(f"<p>{author}</p>", encoding="utf-8")
        self.options = ["--option", f"claude={self.src / 'claude.html'}",
                        "--option", f"codex={self.src / 'codex.html'}"]

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def assign(self, *extra: str, rng: random.Random | None = None) -> tuple[int, list[str]]:
        return run(["assign", "--state", self.state, "--out-dir", str(self.out), *self.options, *extra], rng=rng)

    def saved(self) -> dict:
        return json.loads(Path(self.state).read_text(encoding="utf-8"))

    def test_assign_uses_labels_in_order(self) -> None:
        code, lines = self.assign("--option", f"current={self.src / 'current.html'}")
        self.assertEqual(code, 0)
        self.assertEqual([line.split("=", 1)[0] for line in lines], ["A", "B", "C"])

    def test_assign_copies_to_label_files(self) -> None:
        _, lines = self.assign(rng=random.Random(0))
        self.assertEqual(lines, [f"A={self.out / 'a.html'}", f"B={self.out / 'b.html'}"])
        saved = self.saved()
        for label in ("A", "B"):
            copied = (self.out / f"{label.lower()}.html").read_text(encoding="utf-8")
            self.assertEqual(copied, f"<p>{saved[label]['author']}</p>")

    def test_assign_hides_author_and_source(self) -> None:
        _, lines = self.assign()
        for line in lines:
            self.assertNotIn("claude", line)
            self.assertNotIn("codex", line)
            self.assertNotIn(str(self.src), line)

    def test_assign_is_stable_on_rerun(self) -> None:
        _, first = self.assign(rng=random.Random(1))
        before = self.saved()
        _, second = self.assign(rng=random.Random(2))
        self.assertEqual(first, second)
        self.assertEqual(self.saved(), before)

    def test_rerun_with_new_paths_recopies_and_keeps_labels(self) -> None:
        self.assign(rng=random.Random(1))
        before = {label: v["author"] for label, v in self.saved().items()}
        fixed = self.src / "codex-v2.html"
        fixed.write_text("<p>codex v2</p>", encoding="utf-8")
        self.options = ["--option", f"codex={fixed}", "--option", f"claude={self.src / 'claude.html'}"]
        code, _ = self.assign(rng=random.Random(2))
        self.assertEqual(code, 0)
        after = self.saved()
        self.assertEqual({label: v["author"] for label, v in after.items()}, before)
        label = next(k for k, v in after.items() if v["author"] == "codex")
        self.assertEqual((self.out / f"{label.lower()}.html").read_text(encoding="utf-8"), "<p>codex v2</p>")

    def test_rerun_with_other_authors_is_usage_error(self) -> None:
        self.assign()
        before = self.saved()
        self.options = ["--option", f"claude={self.src / 'claude.html'}",
                        "--option", f"current={self.src / 'current.html'}"]
        self.assertEqual(self.assign()[0], 2)
        self.assertEqual(self.saved(), before)

    def test_assign_shuffles(self) -> None:
        orders = set()
        for seed in range(20):
            self.state = str(Path(self.tmp.name) / f"s{seed}.json")
            self.assign(rng=random.Random(seed))
            orders.add(tuple(v["author"] for _, v in sorted(self.saved().items())))
        self.assertEqual(len(orders), 2)

    def test_reveal(self) -> None:
        self.assign(rng=random.Random(0))
        saved = self.saved()
        code, revealed = run(["reveal", "--state", self.state])
        self.assertEqual(code, 0)
        self.assertEqual(revealed, [f"{label}={saved[label]['author']}" for label in ("A", "B")])

    def test_bad_option_is_usage_error(self) -> None:
        self.options = ["--option", "claude"]
        self.assertEqual(self.assign()[0], 2)

    def test_duplicate_author_is_usage_error(self) -> None:
        self.options += ["--option", f"codex={self.src / 'current.html'}"]
        self.assertEqual(self.assign()[0], 2)

    def test_missing_source_is_usage_error(self) -> None:
        self.options = ["--option", f"claude={self.src / 'none.html'}", "--option", f"codex={self.src / 'codex.html'}"]
        self.assertEqual(self.assign()[0], 2)
        self.assertFalse(Path(self.state).exists())

    def test_out_dir_is_required(self) -> None:
        self.assertEqual(run(["assign", "--state", self.state, *self.options])[0], 2)

    def test_reveal_without_state_is_usage_error(self) -> None:
        self.assertEqual(run(["reveal", "--state", self.state])[0], 2)




if __name__ == "__main__":
    unittest.main()
