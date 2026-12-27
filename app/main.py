"""Starts the web app and the background worker.

Run only one copy of this program. The call counter and the worker live in its memory.
"""

import logging
import threading
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select

from app import calls, console, customer, eval_api, login, voice
from app.accounts import OWN_KEY, cipher, client_for, forget_old_keys
from app.chat import follow_up_silent_customers, tell_waiting_customers
from app.config import settings
from app.db import Base, Session, engine, utcnow
from app.intake import Intake
from app.models import Ndr, TmsWrite
from app.writes import send_due

logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)  # it would log every address we call
log = logging.getLogger("ndr")

intake = Intake(client_for("own"))
JOBS = [
    lambda: send_due(client_for),
    tell_waiting_customers,  # after send_due, because it tells customers what send_due achieved
    calls.follow_calls,
    calls.call_silent_customers,  # before the next job, because that one gives the silent ones to the desk
    follow_up_silent_customers,
    calls.forget_numbers,
    lambda: forget_old_keys(utcnow() - timedelta(days=7)),
]
if OWN_KEY:
    JOBS.append(intake.ask_if_due)  # the last one, because customers go first


def run_worker(stop: threading.Event) -> None:
    """Runs beside the web app and does the background jobs every 5 seconds."""
    while not stop.wait(5):
        for job in JOBS:
            try:
                job()
            except Exception:  # one broken job must not stop the others
                log.exception("A background job failed. It runs again in 5 seconds.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)  # creates tables that do not exist yet
    stop = threading.Event()
    threading.Thread(target=run_worker, args=(stop,), daemon=True).start()
    yield
    stop.set()


app = FastAPI(title="Dellivery NDR Rescue", lifespan=lifespan)
app.state.intake = intake  # the console shows when it last read the list
app.mount("/static", StaticFiles(directory=Path(__file__).with_name("static")))
app.include_router(customer.router)
app.include_router(login.router)
app.include_router(console.router)
if settings.eval_enabled:
    cipher()  # if SECRET_KEY is missing, fail now and not when the first tester comes
    app.include_router(eval_api.router)
if settings.voice_key.get_secret_value():  # without a key there are no phone calls
    app.include_router(voice.router)


@app.post("/webhooks/ndr")
def webhook() -> dict:
    """The TMS calls this when a delivery fails. Anyone else could too, so we do not even read what it says."""
    intake.webhook()
    return {"ok": True}


@app.get("/healthz")
def healthz() -> dict:
    """The host calls this to see if we are alive, and restarts us if it fails.

    It fails when our database is down. It does not fail when the TMS is down, because a restart
    would not fix that.
    """
    with Session() as session:
        waiting = session.scalar(select(func.count(TmsWrite.id)).where(TmsWrite.status == "pending"))
        known = session.scalar(select(func.count(Ndr.id)))
    failed_deliveries = {"known": known, "list_read_at": intake.read_at, "webhooks": intake.webhooks}
    return {
        "ok": True,
        "writes_waiting": waiting,
        "tms_calls": dict(client_for("own").counts),
        "failed_deliveries": failed_deliveries,
    }
