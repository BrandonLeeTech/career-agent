# Optional AI and Slack integrations

This project runs without either integration. Offline demonstration uses synthetic
fixtures and deterministic local analysis. Building or testing it does not send a
Slack message, upload a résumé, or use an AI API key.

## AI advice is optional

`career_agent.intelligence.analyze_job` has two providers:

- `mock`: local keyword matching. It labels a JD mention as a mention, not a hard
  requirement. It makes no network request and does not measure interview ability.
- `openai`: an explicit, separately configured model through the Responses API.
  It needs `allow_remote=True` and `OPENAI_API_KEY` in the process environment.
  No default paid model is selected. Choose a model that supports Structured
  Outputs and verify your own account access and current pricing first.

The remote payload consists of a public job title and description (bounded to
300 and 25,000 characters), recognized technical skill tags, and numeric years
of experience. There is no file upload or résumé parsing in this adapter.
Names, email addresses, employment history, application records, salary targets,
private report links and profile URLs are not read from the candidate dictionary.
Even unknown free-text skill values are excluded; only the reviewed taxonomy
`TECHNICAL_SKILLS` is sent. Add canonical tags to that taxonomy if needed, rather
than putting prose or contact details in a skill name.

The API request sets `store: false` and has no tools. Job descriptions are treated
as untrusted data in instructions. Strict JSON schema plus local validation
restrict output to summary, matched skills, gaps and questions. Extra facts,
scores, invented candidate skills, incomplete output and refusals are rejected.
This limits the influence of model output; it is not a proof against every prompt
injection. Advice cannot update eligibility, verified facts, selection scores,
application records or delivery state. An API failure returns an unavailable
advisory result and does not change the original record.

**Local storage is not the same as local inference.** Enabling this provider sends
the allowed payload to OpenAI. `store: false` is not a promise of zero retention;
provider abuse monitoring and account-specific data controls still apply. Do not
paste a private résumé into the public JD field. No raw prompts, response bodies,
credentials or HTTP exception text are printed by this adapter.

## Slack delivery

Use a Slack app you control with the necessary `chat:write` permission and access
to a chosen channel or direct message. This CLI does not discover recipients or
silently fall back to a different workspace. Set a concrete conversation ID in
`CAREER_AGENT_SLACK_CHANNEL` and provide `SLACK_BOT_TOKEN` through your local
process environment. Keys are never embedded in the public repository or a
scheduled command argument. A private channel/DM still has Slack's own retention
and workspace administration rules.

The notification is at most 2,500 characters. It includes a date marker, selected
and pending counts, and up to five public job summaries with links and recorded
application status. It excludes the résumé, pay target, employer contact details,
mail receipts, application notes and raw profile. Query strings and fragments are
removed from job links to avoid including tracking tokens. An unconfirmed status
stays `待確認`; it is not relabeled `未投遞`. A verified private ChatGPT Page URL can
be added only when provided explicitly; this MVP does not create or verify Pages.

`send_slack` makes one attempt. It returns:

| Outcome | Meaning | Caller action |
| --- | --- | --- |
| `sent` | Slack returned success with a valid message timestamp for the requested conversation. | Store the receipt; do not resend that delivery key. |
| `failed` | A known rejection, such as missing config, permissions or rate limiting. | Fix the cause before an explicit retry. |
| `unknown` | Timeout, server error, malformed receipt or another ambiguous result. | Reconcile in Slack; do not automatically retry. |

The CLI/SQLite layer owns the delivery reservation and deduplication. It must
reserve before calling this adapter. A timeout can occur after Slack accepts a
message; exactly-once delivery across arbitrary network failures is not claimed.
Do not clear an ambiguous record and blindly resend it. The payload disables
markup, mention expansion and link/media previews, and uses a plain-text block.

No Slack delivery was performed while this implementation was built or tested.
Integration tests inject fake HTTP functions and synthetic credentials.

## Primary documentation checked 2026-12-07

- [OpenAI Responses create API](https://developers.openai.com/api/reference/resources/responses/methods/create)
- [OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
- [OpenAI data controls](https://developers.openai.com/api/docs/guides/your-data)
- [Slack chat.postMessage](https://docs.slack.dev/reference/methods/chat.postMessage/)

These are protocol references, not assurances that a particular account has
access, a model will always return a valid answer, or a Slack app has the needed
permissions. Test against your own accounts only after reviewing the payload.
