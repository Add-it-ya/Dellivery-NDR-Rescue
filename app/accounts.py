"""TMS accounts: our own, and those of testers who send their own TMS key.

Each account has one client. All calls with one key must share one call counter.
"""

import base64
import hashlib
import threading
from collections import Counter

from cryptography.fernet import Fernet
from sqlalchemy import delete, select
from sqlalchemy.orm import Session as DbSession

from app.config import settings
from app.db import Session, utcnow
from app.models import GuestAccount, TmsWrite
from app.tms import TmsClient

OWN_KEY = settings.tms_api_key.get_secret_value()

_clients = {"own": TmsClient(settings.tms_base_url, OWN_KEY)}
_lock = threading.Lock()


def client_for(account: str) -> TmsClient:
    """The client of an account we know. After a restart, a tester's key comes from the database."""
    with _lock:
        if account not in _clients:
            with Session() as session:
                saved = session.get_one(GuestAccount, account)
            key = cipher().decrypt(saved.encrypted_key).decode()
            _clients[account] = TmsClient(settings.tms_base_url, key, account)
        return _clients[account]


def client_for_key(api_key: str) -> TmsClient:
    """The client for a key that a tester sent."""
    if api_key == OWN_KEY:
        return _clients["own"]
    account = "guest-" + hashlib.sha256(api_key.encode()).hexdigest()[:16]
    with _lock:
        if account not in _clients:
            _clients[account] = TmsClient(settings.tms_base_url, api_key, account)
        return _clients[account]


def call_counts() -> Counter:
    """The calls of all accounts since the app started."""
    with _lock:
        return sum((client.counts for client in _clients.values()), Counter())


def remember_key(session: DbSession, account: str, api_key: str) -> None:
    """Keep a tester's key, so that a restart in the middle of a chat cannot lose a write."""
    if account != "own":
        encrypted = cipher().encrypt(api_key.encode()).decode()
        session.merge(GuestAccount(name=account, encrypted_key=encrypted, last_used_at=utcnow()))


def forget_old_keys(older_than) -> None:
    """Delete keys that nobody has used since `older_than`, unless a write still needs them."""
    unfinished = select(TmsWrite.account).where(TmsWrite.status == "pending")
    old = delete(GuestAccount).where(GuestAccount.last_used_at < older_than, GuestAccount.name.not_in(unfinished))
    with Session.begin() as session:
        session.execute(old)


def cipher() -> Fernet:
    """Fernet needs a key of exactly 32 bytes, and a hash turns any secret into that."""
    secret = settings.secret_key.get_secret_value()
    if not secret:
        raise RuntimeError("SECRET_KEY is missing. It is needed to encrypt the TMS keys of testers.")
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))
