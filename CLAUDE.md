# Paper Radar — guide for Claude Code

This repo is **Paper Radar**: a local RSS + AI paper-discovery dashboard. A new user has
likely just cloned it and asked you to **guide them through setup**. This file is your
runbook. It is benign — feed metadata and Python scripts only.

Your job: get this person from a fresh clone to a working dashboard, on **their** operating
system, with **their** research interests and **their** feeds. Be a friendly guide — do the
mechanical work yourself (run the commands), but **pause to get the two human inputs only
they can provide**: their research profile and their feed list.

---

## ⛔ One hard rule: never read `data.js`

Once the pipeline runs, it generates `data.js` — a large blob of article titles and
abstracts. **Do not `Read`, `cat`, `head`, `grep -o`, or otherwise pull its contents into
your context.** In bulk, ordinary biomedical/scientific vocabulary can trip a
false-positive safety filter, and once that text is in the conversation every later turn
re-scans it and gets blocked too. It is generated, never hand-edited, and the browser is
its only consumer. If you need to reason about it, use **counts only** (`wc -l`,
`grep -c`) and never print matched lines. The same caution applies to anything that renders
the feed corpus in a browser — check structural/numeric signals, not the article text.

Safe to read freely: every `.py` file, `dashboard.html`, `profile.md`, `README.md`, OPML.

---

## Setup runbook

Work through these in order. Detect the OS first and use the matching command column.

Throughout, there are two Python interpreters:
- the **system** Python (`python3` on macOS/Linux, `py` or `python` on Windows) — used
  only for the very first `setup.py` call, and
- the repo's **venv** Python, created by setup:
  - macOS/Linux: `.venv/bin/python`
  - Windows: `.venv\Scripts\python.exe`

After step 1, always use the **venv** Python.

### Step 1 — Bootstrap the environment
Run with the system Python:

| OS | Command |
|---|---|
| macOS/Linux | `python3 bin/setup.py` |
| Windows | `py bin\setup.py` (or `python bin\setup.py`) |

This creates `.venv`, installs dependencies, checks your Python version, and checks whether
the **Claude Code CLI** is installed. If setup reports `claude` is missing, tell the user:
ranking needs Claude Code installed and logged in (https://claude.com/claude-code, then run
`claude` once). Fetching and building still work without it, but there will be no AI picks.

### Step 2 — Write their profile (ask the user!)
This is the most important input. Open `profile.md`. It ships with an example you must
replace. **Ask the user about their research**: their field, the topics they never want to
miss, key methods/organisms/systems, what's only sometimes relevant, and what to ignore.
Then write a clear, plain-prose `profile.md` from their answers. Don't invent specifics —
ask. A vague profile gives vague picks.

### Step 3 — Set up their feeds
The repo ships with a starter `feeds.opml` (a sensible default set). Ask whether they want
to:
- **keep the starter list** for now (fine to start), or
- **use their own** — if they have an OPML export from Feedly/Inoreader/etc., have them
  drop it into the repo root (the newest `*.opml` always wins), or add feeds one at a time
  later from the dashboard's **⚙ Manage feeds** screen.

### Step 4 — First run (fetch → rank → build)
Run the pipeline once with the **venv** Python:

| OS | Command |
|---|---|
| macOS/Linux | `.venv/bin/python bin/run_daily.py` |
| Windows | `.venv\Scripts\python bin\run_daily.py` |

This fetches all feeds, ranks new items with Claude, and writes `data.js`. The ranking step
can take a few minutes on the first run (it scores the whole backlog, capped at 400 items
per run). Watch the `[fetch]` / `[rank]` / `[build]` log lines. **Do not** open `data.js`
to "check it" — confirm success from the log lines and the `data/feeds.db` file instead.

### Step 5 — Open the dashboard
Start the local server (leave it running) with the **venv** Python:

| OS | Command |
|---|---|
| macOS/Linux | `.venv/bin/python bin/server.py` |
| Windows | `.venv\Scripts\python bin\server.py` |

Then tell the user to open **http://localhost:8137/dashboard.html**. The **★ AI Picks** tab
is the payoff. Feed management and the PDF-download button are active while the server runs.

### Step 6 — Automate it (offer this)
Offer to install a weekday-morning auto-run so picks refresh on their own:

| OS | Command | What it creates |
|---|---|---|
| macOS/Linux | `.venv/bin/python bin/install_schedule.py` | launchd agent (mac) / prints a cron line (Linux) |
| Windows | `.venv\Scripts\python bin\install_schedule.py` | a `PaperRadarDaily` scheduled task |

It runs `bin/run_daily.py` at 07:00 local time, Monday–Friday. Remove it later with the same
command plus `--remove`. Note the schedule only fires while the computer is on and the user
is logged in; the server (step 5) likewise needs to be running to use the management/PDF
features (they can re-launch it any time, or set it to start at login).

---

## After setup — how to help with day-to-day requests

- **"Change what it surfaces"** → edit `profile.md`, then re-run `bin/run_daily.py`.
- **"Add/remove feeds"** → the Manage-feeds UI, or edit the OPML; it takes effect next run.
- **"Tweak the dashboard"** → edit `dashboard.html` (self-contained HTML/CSS/JS). It is NOT
  generated, so edits persist. `build_dashboard.py` only ever rewrites `data.js`.
- **Verifying a UI change** → start the server (or any static server) and inspect with
  **counts / structural selectors / console logs only** — never snapshot or read page text,
  which would pull the corpus in. (See the hard rule above.)
- **Tuning knobs** (env vars read by the scripts): `RSS_RANK_MODEL` (default `sonnet`),
  `RSS_PICK_THRESHOLD` (default `70`), `RSS_RANK_MAX` (default `400`), `RSS_RANK_BATCH`
  (default `60`), `RSS_UNPAYWALL_EMAIL` (set to the user's email for politeness).

## Data model (for reference)
- SQLite `data/feeds.db`, table `items`: `dedup_key` (UNIQUE), `title`, `authors`,
  `summary`, `link`, `doi`, `source_feed`, `folder`, `published`, `first_seen`,
  `ai_score`, `ai_topic`, `ai_reason`, `ranked_at`, `is_read`. A `meta` table holds
  `last_fetch` / `last_rank`; a `feeds` table tracks per-feed fetch status.
- `data.js` exports `window.FEED_DATA = { generated_at, threshold, ai_picks[],
  by_folder{}, feeds_status[], stats{}, profile }`. Items scoring ≥ threshold are picks;
  an `ai_score` of `-1` means "the scorer skipped this one" (content filter or error).

## Engine notes
- `rank.py` calls `claude -p --output-format json` and parses a strict JSON array. On a
  content-policy refusal it **bisects** the batch to isolate and skip the one bad item, so a
  run never dies. Don't remove that logic.
- All paths are repo-relative via `bin/_config.py` — there are no hardcoded user paths, so
  the repo is portable. If you add a script, import `_config` rather than hardcoding paths.
