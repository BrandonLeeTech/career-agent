#!/usr/bin/env python3
"""High-signal public-tree checks. Not a complete PII or credential detector."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_ROOTS = {'career_agent', 'tests', 'docs', 'scripts', 'examples', 'fixtures', '.github', '.githooks'}
PUBLIC_FILES = {'README.md', 'pyproject.toml', '.gitignore', '.env.example', 'LICENSE', 'SECURITY.md', 'CONTRIBUTING.md', 'Start.cmd', 'Start.command', 'requirements.txt'}
GENERATED_DIRS = {'__pycache__', '.pytest_cache', '.venv', 'venv'}
PRIVATE_DIRS = {'private', 'user-data', 'data', 'state', 'reports', 'logs',
                '.agents', '.claude', '.ssh', '.aws', '.gnupg'}
MAX_BYTES = 2_000_000
EMAIL = re.compile(r"(?<![\w.%+-])[\w.%+-]+@(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}\b")
URL_USERINFO = re.compile(r'(?<=://)[^\s/@:?#]+:[^\s/@?#]+@')
REVIEW_FORMATS = {'.pdf', '.doc', '.docx', '.odt', '.xlsx', '.xls', '.zip', '.tar', '.gz',
                  '.png', '.jpg', '.jpeg', '.heic', '.webp', '.gif', '.vcf', '.eml', '.mbox'}
PUBLIC_EMAIL_DOMAINS = {'example.com', 'example.net', 'example.org', 'users.noreply.github.com'}
PATTERNS = [
    ('UI password assignment', re.compile(r"(?i)CAREER_AGENT_UI_PASSWORD[ \t]*=[ \t]*['\"]?[\w-]{8,}")),
    ('Google API credential', re.compile(r'\bAIza[\w-]{30,}')),
    ('Anthropic credential', re.compile(r'\bsk-ant-[\w-]{18,}')),
    ('provider key assignment', re.compile(r"(?i)(?:OPENAI|GEMINI|ANTHROPIC|GOOGLE)_API_KEY[ \t]*=[ \t]*['\"]?[\w-]{10,}")) ,
    ('Slack bot/user credential', re.compile(r'\bxox[baprs]-[A-Za-z0-9-]{12,}')),
    ('OpenAI-style credential', re.compile(r'\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{25,}')),
    ('private key', re.compile(r'-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----')),
    ('AWS access key', re.compile(r'\b(?:AKIA|ASIA)[A-Z0-9]{16}\b')),
    ('Slack webhook secret', re.compile(r'https://hooks\.slack\.com/services/T[A-Z0-9]+/B[A-Z0-9]+/[A-Za-z0-9]{16,}')),
    ('GitHub credential', re.compile(r'\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})')),
    ('absolute user home path', re.compile(r'(?<![\w/.-])(?:/(?:Users|home)/|[A-Za-z]:[\\/]+Users[\\/]+)\w', re.I)),
    ('personal profile URL', re.compile(r'https?://(?:[\w-]+\.)?linkedin\.com/in/[\w%-]+', re.I)),
    ('contact phone number', re.compile(
        r'''(?:\b(?:tel(?:ephone)?|mobile|phone)|電話|手機)["']?\s*[:=]\s*["']?'''
        r'\+?\(?\d(?:[ ()-]*\d){7,14}\b', re.I)),
]


def is_public_email(address: str) -> bool:
    """Allow reserved example domains and GitHub's public attribution addresses."""
    address = address.casefold()
    if not re.fullmatch(r'[^@\s]+@(?:[a-z0-9-]+\.)+[a-z]{2,}', address):
        return False
    domain = address.rpartition('@')[2]
    return (address == 'noreply@github.com'
            or any(domain == d or domain.endswith('.' + d) for d in PUBLIC_EMAIL_DOMAINS)
            or domain.endswith(('.test', '.invalid', '.example')))


def findings_for_file(rel: Path, raw: bytes) -> list[str]:
    """Return reason labels only, suitable for both checkout and history scans."""
    issues: list[str] = []
    name = rel.name.lower()
    if any(part.lower() in PRIVATE_DIRS for part in rel.parts):
        issues.append('private output or local configuration directory')
    if name.endswith(".career-backup") or name in {"career-private.json", "profile.json", "config.json", "resume.txt", "resume.md", "cv.txt", "cv.md"}:
        issues.append("private profile or résumé")
    if name == '.env' or (name.startswith('.env.') and name != '.env.example'):
        issues.append('populated environment file')
    if (name.endswith('.json') and name.startswith(('credentials', 'token', 'secrets'))
            or name in {'.netrc', '_netrc', '.npmrc', '.pypirc', 'id_rsa', 'id_ed25519'}):
        issues.append('possible credential storage')
    if (rel.suffix.lower() in {'.sqlite', '.sqlite3', '.db', '.pem', '.key', '.p12', '.pfx'}
            or re.search(r'\.(?:db|sqlite3?)-(?:wal|shm|journal)$', name)):
        issues.append('private database or key file')
    if rel.suffix.lower() in {'.doc', '.docx', '.pdf', '.rtf'} and any(
            word in name for word in ('resume', 'résumé', 'cv', 'profile', '履歷')):
        issues.append('possible personal résumé')
    if rel.suffix.lower() in REVIEW_FORMATS or raw.startswith((b'%PDF-', b'PK\x03\x04')):
        issues.append('personal document, media or archive format requires review')
    if len(raw) > MAX_BYTES:
        issues.append('too large for content scan')
    # Scan the filename too, even for binary files and files exceeding the limit.
    content = ''
    if len(raw) <= MAX_BYTES:
        try:
            content = raw.decode('utf-8')
        except UnicodeDecodeError:
            issues.append('binary or non-UTF-8 file requires review')
        if b'\0' in raw:
            issues.append('binary file requires review')
            content = ''
    if name == '.env.example' and re.search(r'(?m)^[ \t]*(?:export[ \t]+)?[A-Za-z_]\w*=[ \t]*[^ \t\r\n#]', content):
        issues.append('environment template contains a value')
    for value in (str(rel), content):
        if any(not is_public_email(m.group()) for m in EMAIL.finditer(URL_USERINFO.sub('', value))):
            issues.append('non-example email address')
        issues.extend(label for label, pattern in PATTERNS if pattern.search(value))
    return list(dict.fromkeys(issues))


def files_to_check() -> list[Path]:
    """Include tracked files (even if ignored) and unignored local files."""
    try:
        result = subprocess.run(
            ['git', '-C', str(ROOT), 'ls-files', '-z', '--cached', '--others', '--exclude-standard'],
            capture_output=True, check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        if (ROOT / '.git').exists():
            raise
        candidates = {ROOT / name for name in PUBLIC_FILES if (ROOT / name).is_file()}
        for name in PUBLIC_ROOTS:
            directory = ROOT / name
            if directory.is_dir():
                candidates.update(path for path in directory.rglob('*')
                                  if not GENERATED_DIRS.intersection(path.relative_to(ROOT).parts)
                                  and (path.is_file() or path.is_symlink()))
        return sorted(candidates)
    return sorted({ROOT / raw.decode('utf-8', errors='surrogateescape')
                   for raw in result.stdout.split(b'\0') if raw})


def identity():
    """Read the effective identity, including environment overrides, without echoing it."""
    for role in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT"):
        raw = subprocess.check_output(["git", "-C", str(ROOT), "var", role], stderr=subprocess.DEVNULL)
        match = re.fullmatch(r"(.+) <([^<>]+)> \d+ [+-]\d{4}", raw.decode().strip())
        if not match or not is_public_email(match[2]) or findings_for_file(Path("identity"), match[1].encode()):
            print(f"Unsafe {role}. Set a public name and GitHub noreply email.", file=sys.stderr)
            return 1
    return 0


def staged():
    """Inspect the Git index itself, including partially staged files."""
    args = ["git", "-C", str(ROOT)]
    entries = subprocess.check_output(args+["ls-files", "--stage", "-z"]).split(b"\0")
    total = 0
    for entry in filter(None, entries):
        metadata, name = entry.split(b"\t", 1)
        mode, blob, stage = metadata.split()
        if mode not in (b"100644", b"100755") or stage != b"0":
            issues = ["link, submodule or conflict"]
        elif int(subprocess.check_output(args + ["cat-file", "-s", blob])) > MAX_BYTES:
            issues = ["oversized staged file"]
        else:
            raw = subprocess.check_output(args + ["cat-file", "blob", blob])
            issues = findings_for_file(Path(name.decode(errors="surrogateescape")), raw)
        if issues:
            print("Index check failed: " + ", ".join(issues), file=sys.stderr)
            total += len(issues)
    print(f"Index findings: {total}")
    return int(bool(total))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--show-paths', action='store_true', help='show filenames for local review only')
    parser.add_argument('--history', action='store_true', help='check reachable Git history')
    parser.add_argument("--staged", action="store_true")
    parser.add_argument("--identity", action="store_true", help="check effective author and committer")
    args = parser.parse_args()
    if args.identity and identity():
        return 1
    if args.identity and not args.staged and not args.history:
        return 0
    if args.staged:
        return staged()
    if args.history:
        from privacy_history import audit_history
        return audit_history(ROOT, findings_for_file, is_public_email)
    try:
        files = files_to_check()
    except (OSError, subprocess.CalledProcessError):
        print('Unable to list repository files for privacy checks.', file=sys.stderr)
        return 1
    total_issues = 0
    checked = 0
    for number, path in enumerate(files, 1):
        rel = path.relative_to(ROOT)
        try:
            if path.is_symlink():
                issues = ['symbolic link requires manual review']
            elif path.is_file():
                with path.open('rb') as stream:
                    raw = stream.read(MAX_BYTES + 1)
                issues = findings_for_file(rel, raw)
                if len(raw) <= MAX_BYTES and b'\0' not in raw:
                    checked += 1
            else:
                issues = ['unavailable file or nested repository requires manual review']
        except OSError:
            issues = ['file could not be read']
        if issues:
            location = ascii(str(rel)) if args.show_paths else f'file #{number}'
            print(f'{location}: {", ".join(issues)}', file=sys.stderr)
            total_issues += len(issues)
    if total_issues:
        print(f'Privacy check failed: {total_issues} finding(s). '
              'Use --show-paths locally to locate affected files.', file=sys.stderr)
        return 1
    print(f'Privacy check passed for {checked} text files. Manual review is still required before publication.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
