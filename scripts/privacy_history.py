"""Audit commit identities, messages and every reachable committed file snapshot."""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    ).stdout


def audit_history(repo, findings_for_file, is_public_email):
    findings = 0
    seen_trees = set()
    seen_files = set()

    def report(commit, label):
        nonlocal findings
        findings += 1
        print(f"{commit[:12]}: {label}", file=sys.stderr)

    try:
        if git(repo, "rev-parse", "--is-shallow-repository").strip() != b"false":
            print("Privacy history scan requires a full Git checkout.", file=sys.stderr)
            return 1
        commits = git(repo, "rev-list", "--all", "HEAD").decode("ascii").splitlines()
        for commit in commits:
            info = git(repo, "show", "-s", "--no-notes", "--format=%T%x00%ae%x00%ce%x00%an%n%cn%n%B", commit)
            tree, author, committer, message = info.split(b"\0", 3)
            if not all(is_public_email(value.decode("utf-8", "replace")) for value in (author, committer)):
                report(commit, "author or committer email requires a public alias")
            for label in findings_for_file(Path("commit-message.txt"), message):
                report(commit, f"commit metadata: {label}")
            if tree in seen_trees:
                continue
            seen_trees.add(tree)
            entries = git(repo, "ls-tree", "-rlz", tree.decode("ascii"))
            for entry in entries.split(b"\0"):
                if not entry:
                    continue
                fields, filename = entry.split(b"\t", 1)
                mode, kind, oid, size = fields.split()
                key = (mode, oid, filename)
                if key in seen_files:
                    continue
                seen_files.add(key)
                if kind != b"blob" or mode == b"120000":
                    report(commit, "tracked link or submodule requires review")
                    continue
                if int(size) > 2_000_000:
                    report(commit, "oversized historical file requires review")
                    continue
                rel = Path(filename.decode("utf-8", "surrogateescape"))
                raw = git(repo, "cat-file", "blob", oid.decode("ascii"))
                for label in findings_for_file(rel, raw):
                    report(commit, f"file object {oid[:12].decode('ascii')}: {label}")
    except (OSError, subprocess.CalledProcessError):
        print("Privacy history scan could not read the complete Git history.", file=sys.stderr)
        return 1

    print(f"Privacy history scan: {len(commits)} commits, {len(seen_files)} file versions, {findings} findings.")
    return int(bool(findings))
