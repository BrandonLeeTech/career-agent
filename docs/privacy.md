# Privacy boundaries and safe publication

## Public and private data

| May be published after review | Keep outside the repository |
|---|---|
| Python source and reusable configuration schema | Real profile and salary preferences |
| Fully fictional fixture jobs and applicants | Résumé PDFs, names, contacts and employer history |
| Unit tests using synthetic payloads | Application records and recruiter/email evidence |
| Empty environment-variable template | API keys, OAuth tokens, Slack credentials or webhook URLs |
| Architecture and setup documentation | Real reports, SQLite data, logs and screenshots |

The intended safety boundary is **where data is written**, with `.gitignore` as a second safeguard. The private profile directory is outside the checkout. Do not put a private directory inside the source tree and rely solely on ignoring its name.

`.gitignore` does not remove previously tracked files or erase Git history. If a credential was exposed, revoke or rotate it first, then follow the hosting provider's history-cleanup guidance. Removing a file in a new commit does not revoke copies, forks or past downloads.

## Before publishing a repository

1. Run `python3 scripts/privacy-check.py` to scan the checkout. Use `--show-paths` locally to locate a finding before staging changes.
2. In a full Git clone run `python3 scripts/privacy-check.py --history`. This checks author and committer email, commit text, and each distinct file version reachable from the checked-out commit and local refs, including files deleted in later commits. Findings identify commits and blobs without printing the matched values.
3. Inspect staged changes and examples manually for names, private details, photos or application records. Use fictional profiles and screenshots from demo mode.
4. The **Publication privacy** job runs these checks on pushes and pull requests. It uses read-only GitHub permissions and needs no service credentials. A finding fails the job. A repository owner can make the job a required status check in branch protection.
5. Before committing, configure your public author name and a privacy-preserving email address in this repository. On GitHub, copy the noreply address from your account's email settings. Commit metadata, account ownership and PR activity can identify contributors independently of file contents.

A passing scan covers recognizable patterns in the inspected files and commits. Review personal names, free-form business data, hosting settings, PR descriptions and attachments separately. Changing the current tree or your Git identity only affects future snapshots. Publishing a fresh source archive omits Git history. Replacing previously shared history requires coordination with collaborators.

## Outbound information

| Operation | Destination | Information involved |
|---|---|---|
| `demo` | None | Entirely synthetic fixtures; no network |
| `collect` | Configured public ATS API | Board identifier, network metadata and ordinary HTTP request headers |
| Default/mock `analyze` | None | Local normalized jobs and configured skills |
| Explicit OpenAI analysis | OpenAI API | Allowlisted skill/experience context and public job description |
| Slack preview | None | Minimal local summary |
| Explicit Slack send | Configured Slack conversation | Minimal job summary; never a whole résumé or application evidence bundle |

Local-first storage does not mean a remote AI request stays on your computer. A minimized payload can still reveal characteristics of a candidate. Review the integration documentation and provider policies before enabling it. There is no automatic upload of the database or original résumé.

Provider request logging and retention are controlled by the provider and account configuration. The program's request options do not establish a universal zero-retention guarantee.

## Local access

Use an account you control and a private directory with appropriate permissions. The application does not encrypt SQLite or profile JSON. OS disk encryption and controlled backups may be appropriate for your computer. Other processes running as your user can potentially read accessible local files and process environment variables.

Avoid storing credentials directly in shell command history, a checked-in launchd file, a shared terminal recording or a GitHub issue. The empty `.env.example` is documentation, not a secure vault. Do not add credentials to CLI arguments.

## Reuse by other people

Each person installs the same program, runs onboarding and uses their own data directory and accounts. Your private state is not distributed with the code. No account sharing or central database is necessary for this model.

If you later host the program for other people, local profiles alone are insufficient tenant isolation. Authentication, authorization, secret storage, auditing, data deletion and operational ownership become additional requirements.

## References

- Git: [gitignore documentation](https://git-scm.com/docs/gitignore)
- GitHub: [Removing sensitive data from a repository](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository)

These are background references for repository hygiene, not proof that a particular checkout has been inspected.

## Local dashboard

The profile editor, interview drafts and revision history use the selected private SQLite database. A first write to a v1 store creates a private backup. Imports are parsed in memory. Keep encrypted .career-backup files and decrypted copies outside all source trees. See [backup recovery](../SECURITY.md). Only share synthetic demo screenshots.

The dashboard AI assistant defaults to local rules. Manual mode displays a prompt for the user to copy. Connected mode uses a provider-specific HTTPS endpoint after a single confirmation. The prompt contains allowlisted technical skills, years and an optional reviewed excerpt. No full profile, application history or file is automatically attached. A manually entered JD is excluded from CLI batch remote analysis and Slack listing details. Dashboard AI calls never fall back to another provider. The original CLI OpenAI batch opt-in remains a separate operation.
