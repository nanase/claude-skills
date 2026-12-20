#!/usr/bin/env python3
"""tree_state_test.py — tree_state.py が Codex の前後の作業ツリーの変化を見落とさないことを確かめる。

`python3 tree_state_test.py` で走る（Windows では python）。標準ライブラリと git を使う。
各テストは一時フォルダに git のリポジトリを作って行う。
"""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tree_state  # noqa: E402


def git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.autocrlf=false", *args],
        cwd=repo, check=True, capture_output=True,
    )


def make_repo(path: Path, commit: bool = True) -> Path:
    path.mkdir(parents=True)
    git(path, "init", "-q")
    if commit:
        (path / "base.txt").write_bytes(b"base\n")
        git(path, "add", "base.txt")
        git(path, "commit", "-q", "-m", "init")
    return path


class SnapshotTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = make_repo(Path(self.tmp.name) / "repo")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def changed(self, before: dict) -> list:
        return tree_state.changed_keys(before, tree_state.snapshot(self.repo))

    def test_no_change(self) -> None:
        self.assertEqual(self.changed(tree_state.snapshot(self.repo)), [])

    def test_edit_on_already_modified_file(self) -> None:
        (self.repo / "base.txt").write_bytes(b"one\n")
        before = tree_state.snapshot(self.repo)
        (self.repo / "base.txt").write_bytes(b"two\n")
        self.assertIn("unstaged", self.changed(before))

    def test_staged_only_change(self) -> None:
        (self.repo / "base.txt").write_bytes(b"one\n")
        git(self.repo, "add", "base.txt")
        before = tree_state.snapshot(self.repo)
        (self.repo / "base.txt").write_bytes(b"two\n")
        git(self.repo, "add", "base.txt")
        (self.repo / "base.txt").write_bytes(b"one\n")
        self.assertIn("staged", self.changed(before))

    def test_untracked_content_change(self) -> None:
        (self.repo / "new.txt").write_bytes(b"one\n")
        before = tree_state.snapshot(self.repo)
        (self.repo / "new.txt").write_bytes(b"two\n")
        self.assertEqual(self.changed(before), ["untracked"])

    def test_untracked_file_in_new_directory(self) -> None:
        (self.repo / "dir").mkdir()
        (self.repo / "dir" / "a.txt").write_bytes(b"one\n")
        before = tree_state.snapshot(self.repo)
        (self.repo / "dir" / "b.txt").write_bytes(b"one\n")
        self.assertIn("untracked", self.changed(before))

    def test_commit_changes_head(self) -> None:
        before = tree_state.snapshot(self.repo)
        (self.repo / "base.txt").write_bytes(b"one\n")
        git(self.repo, "commit", "-q", "-am", "next")
        self.assertEqual(self.changed(before), ["head"])

    def test_snapshot_from_subdirectory_sees_whole_tree(self) -> None:
        sub = self.repo / "sub"
        sub.mkdir()
        (sub / "keep.txt").write_bytes(b"x\n")
        before = tree_state.snapshot(sub)
        (self.repo / "root_new.txt").write_bytes(b"one\n")
        before2 = tree_state.snapshot(sub)
        (self.repo / "root_new.txt").write_bytes(b"two\n")
        self.assertNotEqual(before, before2)
        self.assertEqual(tree_state.changed_keys(before2, tree_state.snapshot(sub)), ["untracked"])

    def symlink(self, target: str, link: Path) -> None:
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError) as e:
            self.skipTest(f"シンボリックリンクを作れない環境: {e}")

    def test_symlink_retarget_is_detected(self) -> None:
        (self.repo / "t1.txt").write_bytes(b"same\n")
        (self.repo / "t2.txt").write_bytes(b"same\n")
        self.symlink("t1.txt", self.repo / "link")
        before = tree_state.snapshot(self.repo)
        (self.repo / "link").unlink()
        self.symlink("t2.txt", self.repo / "link")
        self.assertIn("untracked", self.changed(before))

    def test_broken_symlink_does_not_raise(self) -> None:
        self.symlink("no-such-file", self.repo / "broken")
        self.assertEqual(self.changed(tree_state.snapshot(self.repo)), [])

    @unittest.skipUnless(hasattr(os, "mkfifo"), "名前付きパイプの無い環境")
    def test_existing_fifo_follows_git_listing(self) -> None:
        before = tree_state.snapshot(self.repo)
        os.mkfifo(self.repo / "pipe")
        listing = tree_state._git(self.repo, "ls-files", "--others", "--exclude-standard", "-z")
        if b"pipe" in listing.split(b"\0"):
            with self.assertRaisesRegex(tree_state.TreeStateError, "通常のファイル"):
                tree_state.snapshot(self.repo)
        else:
            self.assertEqual(self.changed(before), [])

    @unittest.skipUnless(hasattr(os, "mkfifo"), "名前付きパイプの無い環境")
    def test_fifo_after_listing_raises(self) -> None:
        # Git によっては FIFO を列挙しない。列挙したファイルが
        # 読み取り前に FIFO に置き換わった場合を再現する。
        path = self.repo / "pipe"
        path.touch()
        git_command = tree_state._git

        def replace_after_listing(repo, *args):
            result = git_command(repo, *args)
            if args[0] == "ls-files":
                path.unlink()
                os.mkfifo(path)
            return result

        with patch.object(tree_state, "_git", replace_after_listing):
            with self.assertRaisesRegex(tree_state.TreeStateError, "通常のファイル"):
                tree_state.snapshot(self.repo)

    def test_ignored_file_is_not_seen(self) -> None:
        (self.repo / ".gitignore").write_bytes(b"*.log\n")
        git(self.repo, "add", ".gitignore")
        git(self.repo, "commit", "-q", "-m", "ignore")
        before = tree_state.snapshot(self.repo)
        (self.repo / "x.log").write_bytes(b"one\n")
        self.assertEqual(self.changed(before), [])

    def test_repo_without_commit_raises(self) -> None:
        empty = make_repo(Path(self.tmp.name) / "empty", commit=False)
        with self.assertRaises(tree_state.TreeStateError):
            tree_state.snapshot(empty)

    def test_not_a_repo_raises(self) -> None:
        plain = Path(self.tmp.name) / "plain"
        plain.mkdir()
        with self.assertRaises(tree_state.TreeStateError):
            tree_state.snapshot(plain)

    def test_snapshot_in_japanese_path(self) -> None:
        repo = make_repo(Path(self.tmp.name) / "日本語 の フォルダ")
        (repo / "名前 付き.txt").write_bytes("中身\n".encode("utf-8"))
        before = tree_state.snapshot(repo)
        self.assertEqual(tree_state.changed_keys(before, tree_state.snapshot(repo)), [])
        (repo / "名前 付き.txt").write_bytes("別の中身\n".encode("utf-8"))
        self.assertEqual(tree_state.changed_keys(before, tree_state.snapshot(repo)), ["untracked"])


if __name__ == "__main__":
    unittest.main()
