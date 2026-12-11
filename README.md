# job-hunter-agent

Finds jobs that fit your profile, **rewrites your LaTeX resume for each one** to raise its
ATS score (without inventing anything), and fills in the application form.

```
jobhunter hunt          fetch -> filter -> fit-score -> tailor resume per job -> queue
jobhunter queue         id, fit, ATS before->after, company, title
jobhunter show 7        gaps (what the job wants that you don't have) and what was added
jobhunter approve 7     fill the form with that job's tailored PDF   (--dry-run to preview)
jobhunter tailor <url>  tailor once and look at the score, no queueing
jobhunter apply <url>   tailor + queue a job you found yourself
```

## How tailoring works

1. Your `resumes/master.tex` is split into addressable pieces (summary, each skills line,
   each bullet). The master is never modified.
2. The job description is turned into required / preferred keywords.
3. The tailored PDF is scored like an ATS would read it (`pdftotext`): keyword coverage,
   title match, headings and contact info. No LLM in the score, so before/after is comparable.
4. Only keywords you **really have** may be added: skills already on the resume, or listed
   under `skills` / `skills_extra` in `profile.yaml`. The model reports edits per piece and a
   checker rejects any edit that:
   - claims a skill that is in neither place,
   - adds a number that is not already on the resume,
   - drops a technology that was already there,
   - grows a piece by more than 15%, or pushes the resume past one page.
5. Keywords the job wants that you don't have are listed as gaps, never faked.
   A job whose honest ATS score stays under `--min-ats` (default 60) is not queued.

## Safety

- **Real submission is off** until `JOBHUNTER_ALLOW_SUBMIT=1` is set in `.env`.
  `approve --dry-run` fills the form and screenshots it, and never submits.
- A job is **never submitted twice**: same URL, or the same role at the same company
  from any source, is refused.
- Required fields it cannot answer hold the application back instead of guessing.
- Work-authorization and sponsorship answers are only given for jobs in your own country.
- Legal, eligibility and demographic questions are never sent to a model.
- Free-text answers written by the model are printed and **held for review** unless you
  pass `--allow-ai-answers`.

## Sources

| Source | How |
|---|---|
| Remotive, RemoteOK, Arbeitnow, Jobicy | free JSON feeds |
| HN Who is Hiring | Algolia's public HN API |
| Greenhouse, Lever, Ashby | official per-company APIs, slugs in `companies.yaml` |
| YC Work at a Startup | Playwright against the public index (fragile) |

Titles that don't look like your target roles, and senior/lead roles when you have under
4 years of experience, are dropped before any LLM call.

## Setup

```bash
uv sync
uv run playwright install chromium
sudo pacman -S tectonic poppler      # LaTeX compiler + pdftotext

uv run jobhunter init                # profile.yaml, resumes/, .env
$EDITOR profile.yaml                 # details, answers, skills, skills_extra
$EDITOR .env                         # GROQ_API_KEY (free tier)
cp your-resume.tex resumes/master.tex
```

## Groq free tier

Limits are per model and per minute (about 8,000 tokens/min for `gpt-oss-120b`). Every LLM
call is throttled to stay under it, with `llama-3.3-70b-versatile` as the fallback model.
A big hunt is therefore slow: use `--sources greenhouse,lever,ashby --max-tailor 5`.

## Tests

```bash
uv run pytest
```

The form-filler tests run against local HTML in a headless browser; nothing touches a real site.
