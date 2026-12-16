# Version 0.1.1 verification

Verified on 2026-12-07 in a Linux environment with Python 3.12.16.

## Observed results

- `python -m unittest discover -s tests -q`: 126 tests passed.
- Added 11 targeted portability tests for in-place setup, old-default Python
  fallback, explicit interpreter overrides, relative launch commands, quoted
  paths, safe environment reuse and no-clobber failures.
- Actual source installer copied the project into a fresh external directory,
  created its environment, and the installed launcher completed the offline demo.
- Paths containing spaces, existing destinations, source/output symlinks and
  source-repository private-data boundaries were covered.
- Offline demo used only synthetic data: two selected jobs, two pending jobs,
  one separate small-company exception and one independent application record.
- The demo was tested while network and real profile access were blocked.
- Tests exercised source failures, missing/changed listings, incomplete salary
  evidence, FX freshness, candidate-context changes, immutable daily snapshots,
  seven-day expiry, expired-candidate suppression, aliases and application state.
- Slack tests verified preview/no-send, request minimization, conservative
  unknown-delivery handling, and a reservation committed before sending.
- A high-signal privacy scan passed. It is not a comprehensive privacy or
  security certification, and does not replace reviewing future Git history.

## Not claimed

- No real OpenAI request, Slack message, application submission or email action
  was performed during development.
- Real ATS adapters were checked against official documentation and mocked
  responses; this release was not end-to-end tested against live company boards.
- The user's Mac filesystem was unavailable. No path on their Mac was written.
  The installer is supplied for execution on the target computer.
- macOS launchd configuration generation was tested as data, but loading and
  running a launch agent on macOS was not tested here.
- GitHub Actions includes Linux and macOS jobs, but those hosted jobs have not
  been run for this source archive.
- No existing ChatGPT automation or report Page was modified.

## Reproduce

```bash
bash scripts/install-local.sh
./.venv/bin/python -m unittest discover -s tests -q
./.venv/bin/python scripts/privacy-check.py
./bin/career-agent demo --date 2026-12-07
```

The first installation needs Python 3.11 or newer with `venv`, `sqlite3` and
system timezone data. Runtime code has no third-party Python dependency. The
optional `pip install -e .` path may download its packaging build dependency;
the supplied `install-local.sh` path does not download packages.
