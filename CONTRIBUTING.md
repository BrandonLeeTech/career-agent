# Contributing

Use a disposable profile outside Git. Use fictional content and reserved example domains for every test, demo, screenshot and issue. Do not contact live services in tests.

Review the hooks before trusting a checkout. Install Python 3.11+ and Gitleaks 8.30+ and configure a public author identity with a GitHub noreply address. If your project already has hooks, integrate the checks into your existing workflow. Otherwise enable them for this clone with `git config --local core.hooksPath .githooks`. Recheck hook changes when switching branches.

Run the following from an environment with the optional UI and pip-audit installed.

```sh
python -m unittest discover -s tests -v
python -m career_agent demo --date 2026-01-15
python scripts/privacy-check.py
python scripts/privacy-check.py --identity --staged
python scripts/privacy-check.py --history
gitleaks git --redact --log-opts="--all"
pip-audit --skip-editable
git diff --cached --check
```

Inspect the staged content, commit metadata, CI logs, generated packages, screenshots and release notes manually. Resolve any unexplained finding before publication. On GitHub enable secret scanning, push protection and required CI checks where available. Never send a credential to reproduce a failure.

## Dependency refresh

Review updates to the manifest and both requirements files together. Regenerate the runtime lock using a trusted uv installation with the command below. The audit requirements use the same options with pip-audit as the input and Python 3.13 as the target. Verify hashes, run pip check and repeat all three platform jobs.

    uv pip compile pyproject.toml --extra ui --universal --generate-hashes --no-header --no-annotate --no-emit-index-url -o requirements.txt

Keep your GitHub noreply address for both author and committer. The local hook checks the effective identities and the entire Git index. The history check runs again before push and on CI. Never include personal data in commit titles or PR descriptions.
