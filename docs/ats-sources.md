# Official ATS adapters

Documentation checked on **2026-12-07**. This implementation uses public employer
job-board APIs. These APIs list the configured employer's published vacancies;
they are not a global search engine. You must supply the employer board slug and
verify that the employer's careers site actually links to that board.

| Provider | Read-only endpoint | Board slug source |
| --- | --- | --- |
| Greenhouse | `GET https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true` | Employer's Greenhouse board URL |
| Lever | `GET https://api.lever.co/v0/postings/{board}?mode=json&skip=0&limit=100` | Employer's Lever URL; EU uses `api.eu.lever.co` |
| Ashby | `GET https://api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=true` | Employer's Ashby board URL |

Primary references:

- [Greenhouse Job Board API](https://docs.greenhouse.io/job-board.html): published
  jobs, board token, `content=true`, post IDs, and update timestamps.
- [Lever Postings API — official repository](https://github.com/lever/postings-api):
  published-only postings, `skip`/`limit` pagination, global/EU instances, location,
  workplace, salary fields, and hosted job links.
- [Ashby Public Job Postings API](https://developers.ashbyhq.com/docs/public-job-posting-api):
  public board response, secondary locations, compensation, and `isListed`.

## What the collector proves

`status: open` means the original employer ATS returned the posting as published
at `verified_at`. The snapshot records the official hosted link and exact post ID.
The collector does not submit applications or inspect personal ATS accounts.
It does not claim that the employer has remaining headcount or that an application
was received. Confirm the original page again before applying.

`complete: false` means a request, response validation, size bound, or pagination
check failed. Already normalized records may be returned alongside the error.
**No response, missing ID, empty board, timeout, or 404 is converted into a closed
job.** The daily state engine must keep absence as unconfirmed. A closure requires
separate explicit evidence.

Lever pagination is bounded to 100 pages of 100 jobs, and repeated IDs make the
collection incomplete. Greenhouse `meta.total` is checked when supplied. Ashby
postings with `isListed: false` are not exposed in our public listing.

## Fields that deliberately remain uncertain

- `Remote APAC` or `isRemote` does not establish Taiwan residency eligibility.
  Ashby's `isRemote: true` also covers hybrid roles; only its `workplaceType`
  distinguishes full remote. A missing workplace type remains `unspecified`.
- Salary ranges are retained as `salary_evidence`, without inferring base pay,
  guaranteed bonus months, currency conversion, EOR, or a compliant employer.
- Greenhouse's `updated_at` is an update date. Ashby's `publishedAt` is the latest
  publication timestamp, stored separately as `source_published_at`. Lever's
  normalized `source_updated_at` remains null when not provided by its schema.
- Employee counts, paid-in capital, financial stability, gambling relationships,
  degree equivalence, interview tests, working hours and hiring status are not
  invented from ATS metadata. They require separate reviewed evidence.

## Transport boundaries

The transport accepts only HTTPS on port 443, validates fixed allowed hostnames,
rejects redirects, checks DNS addresses are public, limits a response to 8 MiB,
sets a timeout, and uses Python's TLS certificate validation. Adapters validate
board slugs before building URLs and never follow links embedded in job text.
Public DNS checking is defense in depth, not a universal SSRF sandbox. This is a
local trusted-user CLI, not a server that accepts arbitrary requests from users.

There are no automatic HTTP retries. In particular, an uncertain write must not
be repeated automatically. Errors omit response bodies, credentials and complete
request URLs. A service may rate limit requests; run less frequently and retry a
later read after reviewing the service's guidance.

The test suite mocks responses and network errors. Passing those tests verifies
adapter behavior, not a live employer board or external service uptime.
