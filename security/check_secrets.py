#!/usr/bin/env python3
"""Repository secret-leak scanner for C6 credential hygiene."""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys


SKIP_DIRS = frozenset({".git", "__pycache__", ".venv", "venv", "node_modules"})
SKIP_EXTS = frozenset({".png", ".jpg", ".jpeg", ".gif", ".pdf", ".pyc", ".gz", ".zip"})
PLACEHOLDER_PREFIXES = ("replace-with-", "change-me-", "example-", "placeholder", "your-")

PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("github_pat", re.compile(r"\b(?:ghp|gho|ghu|ghs)_[A-Za-z0-9]{20,}\b")),
    ("github_fine_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    (
        "hardcoded_secret_assignment",
        re.compile(
            r"""(?i)\b(?:TERAS_API_(?:READER|OPERATOR|REMEDIATOR)_TOKEN|GRAFANA_ADMIN_PASSWORD|API_TOKEN|AUTH_TOKEN|SECRET_KEY)\b\s*[:=]\s*["']?([^\s"'#}{]{8,})["']?"""
        ),
    ),
    (
        "bearer_literal",
        re.compile(r"""(?i)Authorization\s*[:=]\s*["']Bearer\s+([A-Za-z0-9._\-]{16,})["']"""),
    ),
)


def is_placeholder(value: str) -> bool:
    lowered = value.strip().lower()
    if lowered.startswith(PLACEHOLDER_PREFIXES):
        return True
    if lowered.startswith("$") or "${" in lowered or "<" in lowered:
        return True
    return False


def scan_text(rel_path: str, text: str) -> list[dict]:
    """Scan file contents and return redacted findings."""
    findings: list[dict] = []
    if Path(rel_path).name == ".env":
        findings.append({"file": rel_path, "line": 1, "rule": "tracked_dotenv_file", "preview": ".env must never be committed"})
        return findings

    is_example = Path(rel_path).name == ".env.example"
    for lineno, line in enumerate(text.splitlines(), start=1):
        for rule_name, pattern in PATTERNS:
            for match in pattern.finditer(line):
                captured = match.group(1) if match.lastindex else match.group(0)
                if is_example and is_placeholder(captured):
                    continue
                if rule_name == "hardcoded_secret_assignment" and is_placeholder(captured):
                    continue
                redacted = captured[:4] + "..." + f"(len={len(captured)})"
                findings.append(
                    {
                        "file": rel_path,
                        "line": lineno,
                        "rule": rule_name,
                        "preview": redacted,
                    }
                )
    return findings


def scan_directory(root: Path) -> list[dict]:
    """Walk directory skipping gitignored .env and binary assets."""
    findings: list[dict] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix.lower() in SKIP_EXTS:
            continue
        rel = path.relative_to(root).as_posix()
        # Local untracked .env on disk is expected during compose runs; check staged mode for tracked .env
        if path.name == ".env":
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        findings.extend(scan_text(rel, text))
    return findings


def scan_staged(root: Path) -> list[dict]:
    """Scan only Git staged files (including catching accidentally staged .env files)."""
    out = subprocess.check_output(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"],
        cwd=root,
        text=True,
    )
    findings: list[dict] = []
    for rel in [line.strip() for line in out.splitlines() if line.strip()]:
        if Path(rel).suffix.lower() in SKIP_EXTS:
            continue
        try:
            content = subprocess.check_output(["git", "show", f":{rel}"], cwd=root, text=True, errors="replace")
        except subprocess.CalledProcessError:
            continue
        findings.extend(scan_text(rel, content))
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--path", type=Path, default=Path("."))
    group.add_argument("--staged", action="store_true", help="Scan Git index staged files")
    args = parser.parse_args()

    findings = scan_staged(Path(".")) if args.staged else scan_directory(args.path)
    if findings:
        print(f"SECRET SCAN FAILED: {len(findings)} finding(s) detected:")
        for item in findings:
            print(f"  - {item['file']}:{item['line']} [{item['rule']}] {item['preview']}")
        return 1

    print("SECRET SCAN PASSED: 0 findings.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
