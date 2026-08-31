# Paper Radar

Your own automated **RSS + AI paper-discovery dashboard**. It pulls all your journal /
preprint feeds, uses **Claude (via your Claude Code subscription)** to rank every new
article against a plain-English description of your interests, and shows the most relevant
papers as **"AI Picks"**, grouped by publication week, alongside a full feed reader — all running locally on your own
machine. No API key, no per-paper cost, nothing stored in the cloud.

Think of it as the paid "AI" tier of a feed reader, self-hosted and tuned to *your* field.

> **The easy way to set this up:** open this folder in **Claude Code** and say
> *"guide me through the setup."* It will read [`CLAUDE.md`](CLAUDE.md) and walk you
> through every step for your operating system. The manual instructions below do the same
> thing by hand.

---

## What you need

- **Python 3.9+**
- **[Claude Code](https://claude.com/claude-code)**, installed and logged in (this is what
  does the ranking — free with your Claude subscription)
- macOS or Windows (Linux works too)

## Quickstart (manual)

```bash
# 1. Bootstrap: create the virtualenv, install deps, check prerequisites
python bin/setup.py            # Windows:  py bin\setup.py

# 2. Tell it what you care about
#    -> edit profile.md  (the single most important step)
#    -> replace feeds.opml with your own OPML, or keep the starter list

# 3. Run the pipeline once (fetch -> AI rank -> build dashboard)
.venv/bin/python bin/run_daily.py        # Windows:  .venv\Scripts\python bin\run_daily.py

# 4. Open the dashboard
.venv/bin/python bin/server.py           # Windows:  .venv\Scripts\python bin\server.py
#    then visit  http://localhost:8137/dashboard.html

# 5. (Optional) run it automatically every weekday morning
.venv/bin/python bin/install_schedule.py
```

## How it works

```
  feeds.opml ─► fetch_feeds.py ─► rank.py ─► build_dashboard.py ─► dashboard.html
  (your feeds)   pull + dedup     Claude       DB -> data.js        (your browser)
                 -> data/feeds.db  scores vs
                                   profile.md
```

- **`fetch_feeds.py`** — pulls every feed in the newest `*.opml`, dedups, stores in SQLite.
  Deterministic, no AI.
- **`rank.py`** — sends new items to `claude -p` with your `profile.md`; writes back a
  0–100 score, a topic tag, and a one-line "why". Free via your subscription.
- **`build_dashboard.py`** — exports the DB to `data.js`, which the dashboard reads. It keeps a long chronological pick history rather than just the latest run, so older weeks stay browsable instead of being displaced by each new ranking.
- **`server.py`** — optional local app server that adds **feed management** and a
  **one-click open-access PDF** download. Without it, `dashboard.html` still works as a
  read-only viewer (those two buttons just hide themselves).
- **`run_daily.py`** — runs the three steps in order and sends a desktop notification.
- **`install_schedule.py`** — sets up the weekday-morning automation for your OS.

**AI Picks are grouped by publication week.** The six most recent weeks render first, each showing its highest-scoring half with the rest one click away. Older weeks load on demand, and the **Pick week** dropdown in the left rail jumps straight to a single week.

## Tuning what it surfaces

Edit **[`profile.md`](profile.md)**. It's plain prose — your field, key topics, methods,
and what to ignore. Re-run `bin/run_daily.py` (or wait for the next scheduled run) and the
picks update. More specific = sharper.

## Adding / removing feeds

Either use **⚙ Manage feeds** in the dashboard (needs `server.py` running), or drop a new
OPML export into the repo — the newest `*.opml` always wins.

## Files

| File | What it is |
|---|---|
| `profile.md` | **edit this** — describes what you want surfaced |
| `feeds.opml` | your feed list (newest `*.opml` wins) |
| `dashboard.html` | the UI — open in a browser |
| `data.js` | generated data the dashboard reads (don't edit) |
| `bin/*.py` | the engine (see "How it works") |
| `data/feeds.db` | local SQLite store (generated) |
| `data/logs/` | per-run logs |

## Troubleshooting

- **No picks / `claude` errors** → make sure Claude Code is installed and you've run
  `claude` once to log in. `rank.py` needs it.
- **Dashboard is empty** → run `bin/run_daily.py` at least once to create `data.js`.
- **Picks feel off-target** → make `profile.md` more specific and re-run.
- A run **never dies** on a single odd article — the ranker isolates and skips it.

## A note for AI agents working in this repo

See [`CLAUDE.md`](CLAUDE.md). **Do not read `data.js` into your context** — in bulk it can
trip a false-positive safety filter. Reason about it with counts only.

---

*Generated from the Paper Radar template. Everything runs locally; your `profile.md` and
feed data never leave your machine unless you choose to publish them.*
