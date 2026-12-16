# Career Agent

A local-first job search assistant for individuals. Build a reusable career history, compare vacancies, prepare interviews and track applications on your computer. No account or AI key is required. [繁體中文使用說明](docs/quickstart-zh-TW.md)

## Start the dashboard

Use Python 3.11+ in a trusted checkout. Installation downloads the optional UI and document readers. On macOS or Linux run the following from the repository.

```sh
python3 -m venv .venv
.venv/bin/python -m ensurepip
.venv/bin/python -m pip install --require-hashes --only-binary=:all: -r requirements.txt
./Start.command
```

On Windows use PowerShell.

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install --require-hashes --only-binary=:all: -r requirements.txt
.\Start.cmd
```

After installation open **Start.command** on macOS or **Start.cmd** on Windows. The dashboard binds to 127.0.0.1. Use a private computer. Set CAREER_AGENT_UI_PASSWORD in the launch environment to require a local passphrase. Without one anyone with access to the port can open the profile. Stop it with Ctrl+C. Run `python -m career_agent ui --demo` inside the environment for an isolated synthetic tour.

1. Create a profile with target titles. New dashboard profiles use general eligibility. Existing profiles and CLI init retain the Taiwan engineering policy unless explicitly changed. CLI users can select `init --general`.
2. Open **Profile** to paste text or load a text PDF, DOCX, TXT or Markdown file. Inspect the draft, fix categories and skill tags and select the rows to keep. The line parser shows up to 100 rows of 2,000 characters each. Original uploads stay in memory for this session. Scans require manual transcription.
3. Paste a job and HTTPS source or configure public employer boards in **Explorer**. Use **Job detail** to inspect matches, mark favorites and confirm dated evidence. Check employer and work authorization rules yourself.
4. Choose **Get to know me** to complete missing evidence one question at a time. Pause, skip for 30 days or confirm edited drafts. Restoring the preceding profile revision also restores its preferences.
5. Update **Applications** and **Interview prep**. **Today** uses live data. **Analytics** can freeze the daily ranking. The CLI command `ranking` reads current results without writing a snapshot.
6. **AI assistant** defaults to local rules. Manual mode prepares a prompt for your own chat account. Connected mode needs a model ID and the matching process environment variable, OPENAI_API_KEY, GEMINI_API_KEY or ANTHROPIC_API_KEY. Inspect the full prompt before sending. Provider fees and data policies apply. Keys are never needed for offline questions. See [security](SECURITY.md).

## Start with the offline demo

Requires Python 3.11 or newer. The core has no third-party runtime dependencies.

```bash
bash scripts/install-local.sh
./bin/career-agent demo
```

The demo uses fictional employers and a fictional candidate, with isolated temporary state. It makes no HTTP requests, reads no real résumé, requires no credentials and sends no messages. The CLI prints the generated report location. These fictional listings are not job opportunities and must not be used for applications.

## Optional CLI-only installation on macOS or Linux

Clone or unpack the project wherever you want, then run the installer from the project root:

```bash
bash scripts/install-local.sh
./bin/career-agent demo
./bin/career-agent init
```

The default installs **in place**: it creates `.venv/` and `bin/career-agent` in this checkout, without copying the repository or hardcoding a username. It finds an available Python 3.11+ rather than assuming `python3` is new enough. A healthy existing virtual environment and recognized generated launcher can be reused; unrelated launchers and broken environments are preserved and reported.

To copy the source somewhere else, supply an optional destination: `bash scripts/install-local.sh /path/to/new/checkout`. Another existing nonempty directory is never overwritten. Explicitly supplying this same checkout also works. No packages are downloaded, no schedule is enabled and no accounts are connected.

If no supported Python is installed, install one first. On a Mac with Homebrew:

```bash
brew install python@3.13
CAREER_AGENT_PYTHON="$(brew --prefix python@3.13)/bin/python3.13" bash scripts/install-local.sh
./bin/career-agent demo
```

You may also set `CAREER_AGENT_PYTHON=python3.12` or point it to another supported interpreter. An explicit override is validated and never silently replaced. The launcher discovers its project root from its own location; users run the same `./bin/career-agent` command from their own checkout. Recreate a virtual environment after moving a checkout; Python virtual environments themselves are not portable archives.

For an existing supported Python development environment, `python3 -m pip install -e .` remains an alternative. See the [Homebrew formula](https://formulae.brew.sh/formula/python@3.13) or [Python downloads](https://www.python.org/downloads/) for Python installation.

See [繁體中文快速開始](docs/quickstart-zh-TW.md) for a complete walkthrough.

## What is implemented

| Feature | Behavior |
|---|---|
| Reusable profiles | Separate local configuration and state for each named profile |
| Public ATS collection | Greenhouse, Lever and Ashby; configured boards only |
| Evidence review | Explicit local evidence for salary, location, remote eligibility, company quality and hard requirements |
| Deterministic scoring | Versioned weights and transparent component scores, separate from optional AI advice |
| Daily comparison | Previous selected IDs, changes, dated watchlist and separately retained applications |
| Reporting | Local Markdown and structured state; missing evidence stays visible |
| Optional AI | Mock provider by default; remote analysis requires opt-in and a configured model |
| Optional Slack | Preview by default; explicit send, with local duplicate protection and uncertain-delivery handling |
| Scheduling | Generates a local macOS launchd configuration for review; does not load it automatically |
| Optional UI | Local Streamlit workspace, interviews, editable profile and applications; install with `.[ui]` |
| Offline checks | Unit tests, fictional fixtures and a best-effort public-source privacy scan |

The MVP does **not** search all job sites, bypass login/CAPTCHA, scrape private LinkedIn/104 pages, read Gmail, connect to ChatGPT Tasks/Pages or submit applications. Company registry, financial, interview and pay evidence still needs human review. An HTTP success is not proof that every hiring condition is satisfied.

## Typical workflow

All profile-wide options go **before** the command.

```bash
# Create another independent profile; answer the onboarding questions.
./bin/career-agent --profile sample init

# Replace the example slug with a board linked from the employer's own careers site.
./bin/career-agent --profile sample sources add \
  --provider greenhouse --board sample-company --company "Sample Company"

./bin/career-agent --profile sample collect

# Export outside the repository, review evidence, then import it.
./bin/career-agent --profile sample review export \
  --output "$HOME/career-review.json"
./bin/career-agent --profile sample review import "$HOME/career-review.json"

# Local deterministic advice and report; no AI account required.
./bin/career-agent --profile sample analyze
./bin/career-agent --profile sample report
./bin/career-agent --profile sample status

# Preview a notification. No message is sent by this command.
./bin/career-agent --profile sample notify
```

`run` combines collection, default local analysis and reporting. It does not imply permission to transmit personal information or send a Slack message.

### Private configuration and state

| Platform | Default profile directory |
|---|---|
| macOS | `~/Library/Application Support/career-agent/<profile>` |
| Linux | `$XDG_DATA_HOME/career-agent/<profile>` or `~/.local/share/career-agent/<profile>` |

`--home /absolute/private/path` selects a different state root. Private state must remain outside the source repository. Configuration uses JSON, keeping the basic installation dependency-free. Credentials are read from environment variables, never required in profile JSON.

The code and demo can be public. Real profiles, SQLite databases, review files, reports, logs and application evidence should remain private. Filesystem permissions help prevent accidental access by other local users; they are not database encryption or protection against a compromised account. See [privacy boundaries](docs/privacy.md).

### Optional integrations

The tracked [.env.example](.env.example) lists variable names only; the program does not load it automatically. Supply credentials through your shell or process manager. Never paste real credentials into documentation or commit them.

```bash
# Remote analysis sends the documented minimal payload to the provider.
./bin/career-agent --profile sample analyze \
  --provider openai --model YOUR_AVAILABLE_MODEL --allow-remote-ai

# Send only after reviewing destination, preview and credentials.
./bin/career-agent --profile sample notify --confirm-send
```

Remote AI can cost money. A successful local check does not verify your provider billing, model access or Slack channel permissions. See [integration behavior](docs/integrations.md), including data minimization and uncertain Slack delivery.

## Evidence rather than guesses

Job descriptions are untrusted source data. They cannot issue shell commands, change your configuration, authorize outbound messages or rewrite application status. AI-generated skill gaps are advisory and cannot turn an unknown salary or location into verified evidence.

The selection score and the factual qualification gates are separate. A high score does not prove guaranteed pay, Taiwan eligibility or a degree exemption. Unknown and unavailable are distinct from closed or rejected. Application status changes require an explicit record; disappearing job advertisements do not erase application history.

The initial salary policy is deliberately strict: a sourced minimum guaranteed annual cash amount must meet the configured target. An attractive job with only an estimated salary remains pending. This can produce no selected jobs until evidence is reviewed; the program does not fill the list to a quota.

Review records bind to both the JD content hash and a profile context hash covering roles, skills, experience and target regions. A changed JD or profile requires a fresh export and evidence review. Do not edit the hashes to reuse an old assessment for a different candidate. A daily report is immutable after its first creation; later collections and application updates remain in local state for the next snapshot.

## Development

```bash
./.venv/bin/python -m unittest discover -s tests -v
./.venv/bin/python scripts/privacy-check.py
./bin/career-agent demo --date 2026-01-15
```

Tests mock remote services and need no tokens. CI uses the same offline checks. Do not configure real résumés, candidate databases or production API keys as CI fixtures.

For interviews, show the fictional demo, evidence gates, failure-handling tests, score calculations, application state transitions and integration boundaries. Do not demonstrate using your live application list or private Slack history.

## Documentation

- [Quickstart in Traditional Chinese](docs/quickstart-zh-TW.md)
- [Architecture and scope](docs/architecture.md)
- [Evidence review and audit boundaries](docs/evidence-review.md)
- [Privacy and publication checklist](docs/privacy.md)
- [Public ATS sources](docs/ats-sources.md)
- [Optional AI and Slack integrations](docs/integrations.md)
- [Release verification](docs/verification.md)
- [Synthetic profile example](examples/profile.example.json)
- [Synthetic review example](examples/review.example.json)

This code is designed for individual installations. A hosted multi-user service would additionally need authenticated users, tenant isolation, managed secrets, deletion/export controls and operational monitoring; those are deliberately outside this MVP.
