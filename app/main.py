"""Starts the web app and the background worker.

Run only one copy of this program. The call counter and the worker live in its memory.
"""

import logging
import threading
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select

from app import eval_api
from app.accounts import cipher, client_for, forget_old_keys
from app.chat import follow_up_silent_customers, tell_waiting_customers
from app.config import settings
from app.db import Base, Session, engine, utcnow
from app.models import TmsWrite
from app.writes import send_due

logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)  # it would log every address we call
log = logging.getLogger("ndr")

JOBS = [
    lambda: send_due(client_for),
    tell_waiting_customers,  # after send_due, because it tells customers what send_due achieved
    follow_up_silent_customers,
    lambda: forget_old_keys(utcnow() - timedelta(days=7)),
]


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
if settings.eval_enabled:
    cipher()  # if SECRET_KEY is missing, fail now and not when the first tester comes
    app.include_router(eval_api.router)


@app.get("/", response_class=HTMLResponse)
def home() -> str:
    return "<h1>Dellivery NDR Rescue</h1><p>The app is running. The console and the customer chat come next.</p>"


@app.get("/healthz")
def healthz() -> dict:
    """The host calls this to see if we are alive, and restarts us if it fails.

    It fails when our database is down. It does not fail when the TMS is down, because a restart
    would not fix that.
    """
    with Session() as session:
        waiting = session.scalar(select(func.count(TmsWrite.id)).where(TmsWrite.status == "pending"))
    return {"ok": True, "writes_waiting": waiting, "tms_calls": dict(client_for("own").counts)}
