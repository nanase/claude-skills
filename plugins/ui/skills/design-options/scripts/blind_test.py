#!/usr/bin/env python3
"""blind_test.py — blind.py が案の並び順と作者の対応を、再公開しても変えないことを確かめる。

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
        self.state = str(Path(self.tmp.name) / "blind.json")
        self.options = ["--option", "claude=C:/x/claude.html", "--option", "codex=C:/x/codex.html"]

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_assign_uses_labels_in_order(self) -> None:
        code, lines = run(["assign", "--state", self.state, *self.options, "--option", "current=C:/x/now.html"])
        self.assertEqual(code, 0)
        self.assertEqual([line.split("=", 1)[0] for line in lines], ["A", "B", "C"])

    def test_assign_hides_author(self) -> None:
        _, lines = run(["assign", "--state", self.state, *self.options])
        for line in lines:
            self.assertNotIn("claude=", line)
            self.assertNotIn("codex=", line)

    def test_assign_is_stable_on_rerun(self) -> None:
        _, first = run(["assign", "--state", self.state, *self.options], rng=random.Random(1))
        _, second = run(["assign", "--state", self.state, *self.options], rng=random.Random(2))
        self.assertEqual(first, second)

    def test_assign_shuffles(self) -> None:
        orders = set()
        for seed in range(20):
            state = str(Path(self.tmp.name) / f"s{seed}.json")
            _, lines = run(["assign", "--state", state, *self.options], rng=random.Random(seed))
            orders.add(tuple(lines))
        self.assertEqual(len(orders), 2)

    def test_reveal(self) -> None:
        _, lines = run(["assign", "--state", self.state, *self.options], rng=random.Random(0))
        saved = json.loads(Path(self.state).read_text(encoding="utf-8"))
        code, revealed = run(["reveal", "--state", self.state])
        self.assertEqual(code, 0)
        self.assertEqual(revealed, [f"{label}={saved[label]['author']}" for label in ("A", "B")])

    def test_bad_option_is_usage_error(self) -> None:
        self.assertEqual(run(["assign", "--state", self.state, "--option", "claude"])[0], 2)

    def test_reveal_without_state_is_usage_error(self) -> None:
        self.assertEqual(run(["reveal", "--state", self.state])[0], 2)


if __name__ == "__main__":
    unittest.main()
