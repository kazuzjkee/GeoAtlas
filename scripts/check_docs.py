"""Documentation hygiene checker and docs-only change classifier for GeoAtlas CI."""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys
from typing import Iterable
from urllib.parse import unquote

REPO_ROOT = Path(__file__).resolve().parents[1]

# Paths that are NEVER docs-only because runtime code, tests, or CI depend on them.
NON_DOCS_PREFIXES = (
    "docs/imports/",
    "public/",
    "help_images/",
    ".github/",
    "scripts/",
    "tests/",
    "routers/",
    "geodata/",
    "Py_Geo/",
)

NON_DOCS_EXACT = {
    "docs/imports",
    "help_center.py",
    "Dockerfile",
    "docker-compose.yml",
    "requirements.txt",
    "pytest.ini",
    ".dockerignore",
    "sw.js",
}

DOCS_ASSET_PREFIXES = (
    "docs/screenshots/",
    "docs/ux/",
    "docs/diploma/",
    "docs/development/",
    "docs/release/",
    "docs/legal/",
)

DOCS_ASSET_SUFFIXES = {".md", ".png", ".jpg", ".jpeg", ".webp", ".svg", ".txt", ".bib"}

LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
FENCE_RE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})")
INLINE_CODE_RE = re.compile(r"`[^`]*`")

SECRET_PATTERNS = (
    ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("github_pat", re.compile(r"\bghp_[A-Za-z0-9]{36}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
)


def normalize_rel_path(raw: str) -> str:
    cleaned = raw.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned


def is_docs_only_path(raw_path: str) -> bool:
    path = normalize_rel_path(raw_path)
    if not path:
        return False
    if path in NON_DOCS_EXACT:
        return False
    for prefix in NON_DOCS_PREFIXES:
        if path.startswith(prefix):
            return False
    # Top-level Markdown files (README.md, AGENTS.md, etc.)
    if "/" not in path and path.lower().endswith(".md"):
        return True
    # Any Markdown under docs/ (excluding docs/imports/, already filtered above)
    if path.startswith("docs/") and path.lower().endswith(".md"):
        return True
    # Documentation visual/auxiliary assets under explicit doc folders
    for prefix in DOCS_ASSET_PREFIXES:
        if path.startswith(prefix) and Path(path).suffix.lower() in DOCS_ASSET_SUFFIXES:
            return True
    return False


def is_docs_only(paths: Iterable[str]) -> bool:
    items = [normalize_rel_path(p) for p in paths if p and p.strip()]
    if not items:
        return False
    return all(is_docs_only_path(p) for p in items)


def iter_doc_markdown_files(root: Path = REPO_ROOT) -> list[Path]:
    files: list[Path] = []
    for top in sorted(root.glob("*.md")):
        if top.is_file():
            files.append(top)
    docs_dir = root / "docs"
    if docs_dir.is_dir():
        for md in sorted(docs_dir.rglob("*.md")):
            rel = md.relative_to(root).as_posix()
            if rel.startswith("docs/imports/"):
                continue
            if md.is_file():
                files.append(md)
    return files


def check_markdown_file(path: Path, root: Path = REPO_ROOT) -> list[str]:
    errors: list[str] = []
    rel = path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        return [f"{rel}: invalid UTF-8 ({exc})"]

    in_fence_char: str | None = None
    in_fence_len: int = 0
    fence_open_line: int = 0

    for lineno, line in enumerate(text.splitlines(), start=1):
        for label, pattern in SECRET_PATTERNS:
            if pattern.search(line):
                errors.append(f"{rel}:{lineno}: potential secret pattern detected ({label})")

        fence_match = FENCE_RE.match(line)
        if fence_match:
            marker = fence_match.group(1)
            char = marker[0]
            length = len(marker)
            rest = line[fence_match.end():].strip()
            if in_fence_char is None:
                in_fence_char = char
                in_fence_len = length
                fence_open_line = lineno
            elif char == in_fence_char and length >= in_fence_len and not rest:
                in_fence_char = None
                in_fence_len = 0
            continue

        if in_fence_char is not None:
            continue

        # Strip inline code spans before checking Markdown links
        scan_line = INLINE_CODE_RE.sub("", line)
        for match in LINK_RE.finditer(scan_line):
            raw_target = match.group(1).strip().strip("<>")
            if not raw_target or raw_target.startswith(("#", "http://", "https://", "mailto:", "tel:", "file://", "data:")):
                continue
            # Ignore placeholder template targets like <path> or {var}
            if "<" in raw_target or ">" in raw_target or "{" in raw_target:
                continue
            target_no_frag = raw_target.split("#", 1)[0].split("?", 1)[0]
            if not target_no_frag:
                continue
            decoded = unquote(target_no_frag)
            # Root-relative web routes (e.g., /api/health, /admin) are not repo files
            if decoded.startswith("/"):
                continue
            resolved = (path.parent / decoded).resolve()
            if not resolved.exists():
                # Historical release notes under docs/release/ occasionally used one fewer "../"
                # for code/asset paths; keep Markdown-to-Markdown links strict everywhere.
                is_md_link = decoded.lower().endswith(".md")
                if not is_md_link and rel.startswith("docs/release/"):
                    fallback = (root / decoded.lstrip("./")).resolve()
                    if fallback.exists():
                        continue
                errors.append(f"{rel}:{lineno}: broken relative link '{raw_target}'")

    if in_fence_char is not None:
        errors.append(f"{rel}:{fence_open_line}: unclosed fenced code block")

    return errors


def check_all_docs(root: Path = REPO_ROOT) -> list[str]:
    all_errors: list[str] = []
    for md in iter_doc_markdown_files(root):
        all_errors.extend(check_markdown_file(md, root=root))
    return all_errors


def _git_changed_files(diff_spec: str, root: Path = REPO_ROOT) -> list[str]:
    proc = subprocess.run(
        ["git", "diff", "--name-only", diff_spec],
        cwd=str(root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="Repository root directory")
    parser.add_argument("--classify", nargs="*", help="Classify explicit changed file paths as docs-only")
    parser.add_argument("--git-diff", default="", help="Classify changed files from `git diff --name-only <spec>`")
    parser.add_argument("--github-output", type=Path, default=None, help="Append docs_only=<true|false> to GITHUB_OUTPUT")
    args = parser.parse_args(argv)

    if args.classify is not None or args.git_diff:
        paths = _git_changed_files(args.git_diff, root=args.root) if args.git_diff else list(args.classify or [])
        docs_only = is_docs_only(paths)
        value = "true" if docs_only else "false"
        print(f"docs_only={value}")
        if args.github_output:
            with args.github_output.open("a", encoding="utf-8") as out:
                out.write(f"docs_only={value}\n")
        return 0

    files = iter_doc_markdown_files(args.root)
    errors = check_all_docs(args.root)
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        print(f"Docs check FAILED: {len(errors)} issue(s) across {len(files)} Markdown files.", file=sys.stderr)
        return 1
    print(f"Docs check OK: {len(files)} Markdown files verified, 0 issues.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
