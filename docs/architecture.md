# Architecture and engineering decisions

## Goal

Provide a reusable research workflow in which factual eligibility, subjective scoring and application state remain distinguishable. The first version runs on one user's computer and is usable without a web server or an AI subscription.

| Layer | Responsibility | Must not do |
|---|---|---|
| CLI and profile configuration | Onboard a user, select an isolated profile, expose explicit actions | Embed a real person's details in source defaults |
| Source adapters | Read configured public employer ATS APIs and normalize listings | Treat an error, missing item or incomplete list as confirmed closure |
| Local evidence | Record dated, attributable salary/location/employer/qualification evidence | Present an estimate as an employer guarantee |
| Selection and scoring | Apply gates, weights and company limits deterministically | Allow an AI sentence to bypass a hard eligibility gate |
| SQLite state | Preserve IDs, prior selections, watchlist dates and applications | Infer rejection from an absent email or disappeared listing |
| Optional analysis | Explain skill gaps from a minimal allowlisted payload | Update factual status or application records |
| Report | Show current results, uncertainty and comparison state | Replace a missing baseline with an invented yesterday |
| Notification | Send a small reviewed summary to an explicit destination | Send complete résumés, private evidence or raw provider errors |

## State boundaries

The Git repository contains source, tests, public documentation and synthetic fixtures. Per-user configuration, evidence, reports and databases live in a separate OS data directory. The same checkout can serve more than one profile, but profiles are not shared accounts or server tenants.

Source credentials are unnecessary for the supported public ATS endpoints. Optional provider credentials live in the invoking process environment. The program does not discover the user's contacts, choose a Slack recipient or import browser cookies.

Each review is bound to the listing content and the candidate's profile context. Changing roles, skills, years of experience or target regions invalidates that binding and requires re-export and review. A review for one candidate must not silently become evidence of fit for another.

Snapshots retain the evidence and selection for their own date. Daily comparison uses the preceding available snapshot and states when it does not represent yesterday. An application's history is independent from current recommendation eligibility. A seven-calendar-day watchlist is a recommendation housekeeping rule, not a rule for deleting applications.

When a former selection's watch window expires, its unchanged pending/excluded
row is retired from later recommendations. The private `retired_candidates`
table stores only the job key, retirement date and a fingerprint of JD content,
human review and source status. Routine verification timestamps do not restart
tracking. A changed JD, re-reviewed evidence, changed source status or actual
requalification can make the candidate visible again. Retirement and the daily
snapshot commit in one transaction. Historical snapshots and all application
records remain intact; the expiry is explained in that day's changes table.

## Why a CLI and SQLite

These choices keep installation, offline demonstrations and failure reproduction simple. Collection, score calculation, date arithmetic and formatting do not require AI. Only optional semantic analysis needs a model provider.

A database transaction can reserve a delivery key before a notification is sent. This prevents two local runs from casually sending the same daily summary. It does not make an HTTP request and a remote Slack write atomic. If a request times out after Slack may have accepted it, the outcome must remain unknown and require reconciliation rather than an automatic repeat.

## Why evidence is reviewed

An ATS job can identify a location without identifying the legal hiring entity, guaranteed months of salary or permission to work permanently from another country. The collector intentionally does not manufacture those answers. Review files make the missing facts visible and let the user attach dated source evidence before a recommendation passes its gates.

The review file is private data, not a public fixture. Importing it is an explicit user assertion of the recorded evidence. The application cannot independently certify a recruiter statement or a financial claim merely because it appears in JSON.

## AI design

The default mock provider gives reproducible local output. The optional real provider receives only the documented fields necessary for skill-gap advice, with an explicit network opt-in. This makes model integration replaceable and keeps deterministic selection testable.

Public JD content may contain instructions aimed at an agent. It is treated as data. Model output is structured and validated, has no tool access, and cannot run arbitrary commands or approve jobs. The original evidence record remains the authority for factual gates.

## Operational limits

- The collector searches configured boards, not the entire job market. Adding an employer requires its official board identity.
- Rate limits, HTTP failures, schema changes and source disappearance can interrupt collection. A previous success is not fresh verification.
- Source API parity does not replace a manual check of unusual or conflicting employer pages.
- Local files are private by placement and permissions, not encrypted by this application.
- A generated launchd file is an installation artifact. It must be reviewed and loaded separately, and a sleeping or powered-off Mac is not an always-on worker.
- The standalone CLI does not modify existing ChatGPT schedules, private Pages or Gmail state.
- Eligibility rules currently address Taiwan local work and Taiwan-resident remote work. Reusing the code for another candidate is supported; complete hiring/legal policy for every country is not implemented.

## Portfolio discussion points

The interesting engineering is the separation of evidence from inference, explicit uncertainty, data minimization, deterministic ranking, local idempotency and tests for adverse conditions. A small, trustworthy implementation demonstrates these decisions more clearly than a broad interface that silently invents missing information.

## Dashboard and general profiles

The shared live ranking service computes an assessment and a preliminary match for each relevant role. Both CLI ranking and the dashboard use that service. Frozen reports separately apply watchlist changes and retirement history. General profiles use local keyword matching and human evidence. Taiwan engineering profiles keep the previous eight-component review.

Skills, experience, title goals, location, salary and company preference have default weights 30/25/15/10/10/10. The preliminary score normalizes across known dimensions. Coverage discounts unresolved skill tags. A title match alone can have a high preliminary score. General verification requires at least 40% coverage, the configured score threshold, an open listing verified today, dated positive evidence for location, experience, education and employment, and verified minimum salary when configured. The keyword heuristic cannot determine legal eligibility.

Schema v2 stores structured career entries, linked skill tags and preferences as a single revision per confirmed update. The latest revision overrides profile and policy in the initial config. Sources remain in config. Profile changes clear cached advice and invalidate old fit reviews. Questions, pending answers, job feedback and application actions have separate per-profile storage. An action and its application event are written together. The original JSON and SQLite files, backups and exports are private.

Generic provider tasks share a single prompt builder and validated advice schema. Only the experience-summary task offers saving a profile suggestion. Input documents and provider responses have no access to executable tools.
