# Evidence review and audit boundaries

Career Agent is a Taiwan-focused research assistant. It can confirm that a job
appeared in a configured official ATS response. It cannot establish the terms of
an eventual offer or verify a local employer's headcount merely from a job title.
That distinction is visible in the data model.

## Recommended first live run

1. `init`: answer the role, guaranteed cash, skills, years and location questions.
2. `sources add`: provide boards found through the employer's own careers page.
3. `collect`: read the public ATS data without applying or reading your accounts.
4. `review export --output /path/outside/git/review.json`: obtain stable job IDs and current hashes.
5. Read the original sources and fill applicable facts, dates, notes and component scores.
6. `review import /path/outside/git/review.json`: validate the recorded evidence.
7. `analyze` then `report`: create the first immutable daily snapshot.

Running `run` before step 5 is valid but will usually produce an empty main
shortlist and pending jobs. That day's snapshot is then immutable; additional
reviews change live state for the following day. Do the first human review before
creating a report if you want reviewed jobs in the initial snapshot.

## Facts, opinions and unknowns

A fact/score cell contains `value`, `source_url`, `checked_on`, and `note`.
`null` is unknown; it is different from the evidenced value `false`.
Use HTTPS source links and ISO dates. The importer verifies shapes and dates, not
the truth of the source text. A human must actually read the evidence. Do not put
private email links or entire résumés into public examples.

The main gates require engineering work, accepted target location, degree and
experience eligibility, non-gambling product evidence, a confirmed employment
arrangement, employer headcount with the correct scope, and guaranteed cash.
For remote postings, explicitly verify that the candidate may reside in Taiwan.
Remote APAC, a regional office, or a famous parent company alone is insufficient.

`headcount_scope` is either `taiwan_operating_entity` or
`actual_employer_global`; the latter is usable for confirmed Taiwan-resident
remote roles. A small local subsidiary cannot borrow its parent's workforce.
The main default is 300 employees. The evidence-gated 150–299 exception stays
labelled. A smaller foreign product company must meet every explicit remote,
non-gambling, product, growth, stability and pay condition; it appears separately.

Scores are human estimates, calculated deterministically from eight cells:

| Group | Stored cell | Weight |
|---|---|---:|
| Technical fit | `technical` | 25% |
| Industry prospects | `industry` | 20% |
| Engineering culture | `culture` | 15% |
| Pay | `salary` | 15% |
| Commute | `commute` | 10% |
| Company background | `governance` | 5% |
| Company background | `stability` | 5% |
| Company background | `product` | 5% |

For each dimension, explain the evidence behind the score. Being public or
international cannot independently earn points in multiple dimensions for the
same reason. The program makes rationales inspectable; it does not claim to
automatically prove that human reasoning has no overlap.

Career ceiling, hiring difficulty and overseas-remote scores are separate.
Missing evaluations are omitted from those rankings, not treated as zero.
Career ceiling is a subjective 5–10 year estimate. A JD listing SQL is not proof
of a SQL exam, and a programming role is not evidence that live coding is required.

## Guaranteed cash

The MVP's `verified_only` policy deliberately leaves salary-unknown jobs pending.
Store either a proven annual guaranteed minimum, or a proven monthly base,
guaranteed month count and guaranteed fixed bonus. The model does not count
discretionary bonuses, equity, crypto appreciation, employer pension payments,
or a market estimate as guaranteed salary. Conflicting annual/monthly figures
remain unresolved. An annual range described as total compensation must not be
copied into `annual_guaranteed_min` without verifying its cash components.

Foreign currency requires `fx_to_target`, `fx_checked_on`, and `fx_source_url`.
The conversion rate must be from the report day or preceding day. The app does
not download currency rates, promise after-tax pay or provide legal conclusions.

## Freshness and changes

- `content_hash` ties a review to the exact relevant JD content. Fetch timestamps
  alone do not cause a new analysis.
- `profile_context_hash` ties fit assessments to target roles, technical skills,
  years and locations. When these change, export a fresh review and reassess.
- Employer evidence expires according to `review_max_age_days` (default 30).
  Original ATS openness must be observed on the report date.
- AI input is cached by JD, skills, years, provider/model and analysis version.
  Failed calls are not cached as successful results; obsolete advice is not
  attached to a new JD/context.
- Fetch failure or absence from a board means unknown, not closed. Explicit
  closure needs fresh recorded evidence.
- The first snapshot on a calendar day is immutable. Later runs collect fresh
  state without rewriting an earlier score/rank/application snapshot.
- A missing previous day is labelled as a gap. Watch tracking ends after at most
  seven calendar days; gaps prevent claims about continuous observed absence.
- Application records and their event history remain even after a listing exits.
  Alias mapping requires a user decision; the tool does not guess that two
  similar titles on different platforms are the same requisition.

## External side effects

OpenAI analysis is optional and advisory. It receives public JD text, recognized
skill tags and numeric experience only. It has no file, shell, Slack, application
or scoring tool. The local program validates its output and never uses it to
silently mark a salary, degree or remote condition as proven.

Slack uses an explicitly configured destination and a delivery reservation
committed before network I/O. It makes one send attempt. If the response is
uncertain, check Slack manually before `delivery-reset --confirm-not-sent`.
This is duplicate prevention with conservative recovery, not an exactly-once
network-delivery guarantee.

The program does not create or change ChatGPT tasks, read Gmail, publish Pages,
submit applications, or send recruiter messages.
