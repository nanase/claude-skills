"""配布元と内部用スキルの構造を、外部リポジトリに接続せず検査する。"""
import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

import yaml
from markdown_it import MarkdownIt


def manifest(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("name"), str) or not data["name"].strip():
        raise ValueError(f"{path}: name がありません")
    return data


def check_skill(path):
    text = path.read_text(encoding="utf-8")
    parts = re.split(r"^---[ \t]*$", text, maxsplit=2, flags=re.M)
    if len(parts) != 3 or parts[0] or not parts[2].strip():
        raise ValueError(f"{path}: frontmatter または本文がありません")
    try:
        fields = yaml.safe_load(parts[1])
    except yaml.YAMLError as exc:
        raise ValueError(f"{path}: {exc}") from exc
    if not isinstance(fields, dict) or fields.get("name") != path.parent.name:
        raise ValueError(f"{path}: name とディレクトリ名が一致しません")
    if not isinstance(fields.get("description"), str) or not fields["description"].strip():
        raise ValueError(f"{path}: description が空です")


def check_links(path, base, local):
    parser = MarkdownIt().enable("table")
    for block in parser.parse(path.read_text(encoding="utf-8")):
        if block.type != "inline":
            continue
        number = block.map[0] + 1 if block.map else 1
        for token in block.children:
            if token.type == "code_inline":
                match = re.fullmatch(r"/?([\w-]+):([\w-]+)", token.content)
                if match:
                    plugin, skill = match.groups()
                    if plugin in local and skill not in local[plugin]:
                        raise ValueError(f"{path}:{number}: 参照先がありません {plugin}:{skill}")
            if token.type not in ("link_open", "image"):
                continue
            ref = token.attrGet("href") or token.attrGet("src") or ""
            url = urlsplit(ref)
            if url.scheme or url.netloc or not url.path:
                continue
            target = (path.parent / unquote(url.path)).resolve()
            if not target.is_relative_to(base.resolve()) or not target.exists():
                raise ValueError(f"{path}:{number}: 配布範囲外またはリンク切れ {ref}")


def check(root):
    plugins = manifest(root / ".claude-plugin/marketplace.json").get("plugins")
    if not isinstance(plugins, list) or not plugins:
        raise ValueError("marketplace.json: plugins がありません")
    local = {}
    names = set()
    for entry in plugins:
        name = entry.get("name") if isinstance(entry, dict) else None
        if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9-]+", name) or name in names:
            raise ValueError(f"marketplace.json: 名前が不正または重複 {name}")
        names.add(name)
        source = entry.get("source")
        if isinstance(source, dict):
            if source.get("source") != "github" or not source.get("repo") or not re.fullmatch(
                r"[a-f0-9]{40}", str(source.get("sha"))
            ):
                raise ValueError(f"{name}: 外部プラグインの配布元と固定 SHA を確認してください")
            continue
        if source != f"./plugins/{name}":
            raise ValueError(f"{name}: 配布元が不正です {source}")
        base = root / "plugins" / name
        if manifest(base / ".claude-plugin/plugin.json")["name"] != name:
            raise ValueError(f"{base}: plugin.json の name が一致しません")
        local[name] = {p.name for p in (base / "skills").iterdir() if p.is_dir()}
        if not local[name]:
            raise ValueError(f"{base}: スキルがありません")
        local[name].update(p.stem for p in (base / "commands").glob("*.md"))
    unlisted = {p.name for p in (root / "plugins").iterdir() if p.is_dir()} - set(local)
    if unlisted:
        raise ValueError(f"未登録のプラグイン {sorted(unlisted)}")
    bases = [root / "plugins" / name for name in local] + [root / ".claude"]
    count = 0
    for base in bases:
        skills = base / "skills"
        for folder in sorted(skills.iterdir()):
            if folder.is_dir():
                check_skill(folder / "SKILL.md")
                count += 1
        docs = skills if base.name == ".claude" else base
        for path in sorted(docs.rglob("*.md")):
            check_links(path, docs, local)
    for folder in ("docs", "evals"):
        for path in sorted((root / folder).rglob("*.md")):
            check_links(path, root, local)
    check_links(root / "README.md", root, local)
    if (root / "AGENTS.md").is_file():
        check_links(root / "AGENTS.md", root, local)
    return count


if __name__ == "__main__":
    try:
        print(f"スキル {check(Path('.'))} 件の構造と参照を確認しました")
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
