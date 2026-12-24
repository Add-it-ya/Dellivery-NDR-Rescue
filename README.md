# Dellivery NDR Rescue

When a delivery fails, this app messages the customer in their own language, agrees on a fix, and saves it in Dellivery's transport system (TMS). The operations desk can see every chat and take over.

Built for India AI Open, Round 2 (Forward Deployed Engineer). The problem, scope and metrics are in [docs/discovery.md](docs/discovery.md).

## Status

| Requirement | State |
|---|---|
| M1 Discovery note | Done |
| M2 TMS integration: retries, rate limit, pages, no double bookings | Built and tested, not live yet |
| M3 Conversation agent | Next |
| M4 Write-back and timeline | Write-back built, timeline page to come |
| M5 Ops console | To do |
| M6 Safety | To do |
| G1 Eval and cost, G2 brand settings, voice call | To do |

## Run it on your computer

You need Python 3.13.

```
python -m venv .venv
.venv/Scripts/activate
pip install -r requirements-dev.txt
cp .env.example .env
```

On Mac and Linux the second line is `source .venv/bin/activate`. Now fill in `TMS_API_KEY` in `.env` and start the app:

```
uvicorn app.main:app --reload
```

Open http://localhost:8000/healthz. Run the tests with `python -m pytest`. They use a fake TMS and never call the real one.

## Put it on a server

The app is made to run on Railway, from the `Dockerfile`.

1. Create a project from this GitHub repo and add a PostgreSQL database to it.
2. In the app's variables, set `DATABASE_URL` to `${{Postgres.DATABASE_URL}}` and `TMS_API_KEY` to your key.
3. In the app's settings, set the health check path to `/healthz` and generate a domain.

Run one copy only, because the app counts its TMS calls in its own memory.

## How a booking is never made twice

The TMS can do what we asked and then lose its answer, so we cannot tell success from failure. Every write is therefore saved with its own key before the first try, and every retry sends the same key. The TMS ignores a key it has already seen.

The main test sends 100 bookings to a fake TMS that loses 30% of its answers. Exactly 100 bookings come out. The same run without keys makes 152.

## Code

| File | What it does |
|---|---|
| `app/main.py` | Starts the web app and the background worker |
| `app/writes.py` | The write queue: saves, sends and retries every change in the TMS |
| `app/tms.py` | Talks to the TMS: rate limit, retries, errors |
| `app/models.py`, `app/db.py` | Database tables and connection |
| `app/config.py` | Settings |
| `tests/fake_tms.py` | A stand-in for the TMS that can fail and lose answers |

## AI usage log

I used Claude Code to build this.

| Date | What AI did | What I decided or checked |
|---|---|---|
| 23 Dec | Read the client's files, drafted the plan | Set the scope and the rules for the work |
| 24 Dec | Compared options for the stack, models and voice call | Made the choices, and went against its advice on the voice call, the English model and the number of tries |
| 24 Dec | Tested the TMS sandbox, drafted the discovery note, wrote the TMS client, write queue and tests | Approved the discovery note before it was published |
