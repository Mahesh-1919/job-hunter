# job-hunter-agent

Hunts jobs across boards and company career pages, scores them against your resume,
drafts the application, and tracks what you sent.

**The hunt pipeline never submits anything.** Submitting is a separate, explicit
command. That split is the design, not an afterthought.

## How it works

```
jobhunter hunt    hunt → dedupe → score → shortlist → draft → enqueue
jobhunter queue   look at what was drafted
jobhunter show 7  read one in full
jobhunter approve 7   fill the real form and submit
jobhunter status  what happened to everything
```

## Sources

| Source | How | Reliability |
|---|---|---|
| Remotive, RemoteOK, Arbeitnow, Jobicy | free key-less JSON feeds | high |
| HN Who is Hiring | Algolia's public HN API, resolves the current month's thread then reads all ~266 postings in one call | high |
| Greenhouse, Lever, Ashby | official per-company ATS APIs | high — and where `approve` is most reliable |
| YC Work at a Startup | Playwright against the public index (no login). Cards are client-rendered, so plain HTTP finds nothing | medium — the public index shows a limited set |
| Wellfound, Talent500 | Playwright against your own logged-in session | **low** |

Wellfound and Talent500 are off by default (`profile.yaml → sources`). They are
login-walled, they restyle without warning, and automating them can get your
account restricted. When you find a job on either, the reliable path is:

```
jobhunter apply https://wellfound.com/jobs/123456
```

## Setup

```bash
uv sync
uv run playwright install chromium

uv run jobhunter init          # creates profile.yaml, resumes/, .env
$EDITOR profile.yaml           # your details, answers, resume variants
$EDITOR .env                   # GROQ_API_KEY
```

Put your tailored PDFs in `resumes/` and list them under `resumes:` in
`profile.yaml`. The scorer picks the best one per job and records which it used.

## Running

```bash
uv run jobhunter hunt                    # everything profile.yaml enables
uv run jobhunter hunt --min-score 80     # tighter
uv run jobhunter hunt --sources greenhouse,lever

uv run jobhunter queue
uv run jobhunter show 7 --history
uv run jobhunter approve 7 --dry-run     # fills the form, screenshots, submits nothing
uv run jobhunter approve 7
uv run jobhunter approve all

uv run jobhunter status
uv run jobhunter status --set 7:interviewed
uv run jobhunter status --app 7
```

## Login-walled sources

```bash
uv run jobhunter login wellfound    # browser opens, log in, close the window
uv run jobhunter login talent500
```

The session is persisted under `data/browser/`.

## Safety rules

1. **The hunt graph has no submit step.** Nothing in it can send an application.
2. **Answers come only from `profile.yaml`.** The drafting prompt is forbidden
   from asserting anything not in that file, and `approve` refuses to submit when
   a required form field has no matching answer.
3. **`--dry-run` fills and screenshots everything, then stops at submit.**
4. **Polite by default** — 8 seconds between submissions in `approve all`.

## Data

Everything lives in `data/jobhunter.db` (three tables: `jobs`, `applications`,
`events`). The event log is append-only, so `status --app <id>` shows the full
history of an application. All of `data/` is gitignored, along with `profile.yaml`
and `resumes/*.pdf`.

## Coverage you have to maintain

`companies.yaml` drives the Greenhouse/Lever/Ashby sources. It is a hand-curated
list of slugs — coverage is exactly as good as that file. Add your own targets there.

## Tests

```bash
uv run pytest
```
