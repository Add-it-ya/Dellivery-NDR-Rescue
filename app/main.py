"""Starts the web app and the background worker.

Run only one copy of this program. The call counter and the worker live in its memory.
"""

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select

from app.config import settings
from app.db import Base, Session, engine
from app.models import TmsWrite
from app.tms import TmsClient
from app.writes import send_due

logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)  # it would log every address we call
log = logging.getLogger("ndr")

tms = TmsClient(settings.tms_base_url, settings.tms_api_key.get_secret_value())


def client_for(account: str) -> TmsClient:
    """The TMS client of an account. There is only our own for now."""
    return tms


def run_worker(stop: threading.Event) -> None:
    """Runs beside the web app. Every 5 seconds it sends the TMS writes that are still waiting."""
    while not stop.wait(5):
        try:
            send_due(client_for)
        except Exception:
            log.exception("The worker had a problem. It tries again in 5 seconds.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)  # creates tables that do not exist yet
    stop = threading.Event()
    threading.Thread(target=run_worker, args=(stop,), daemon=True).start()
    yield
    stop.set()


app = FastAPI(title="Dellivery NDR Rescue", lifespan=lifespan)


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
    return {"ok": True, "writes_waiting": waiting, "tms_calls": dict(tms.counts)}
