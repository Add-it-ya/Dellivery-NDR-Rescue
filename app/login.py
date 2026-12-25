"""The login of the console: one demo user, and a cookie that only we can make."""

import secrets
from urllib.parse import quote, urlsplit

from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response

from app.accounts import cipher
from app.config import DEMO_PASSWORD, settings
from app.pages import page

SESSION_LASTS = 12 * 3600  # seconds, one long shift

# Encrypted with SECRET_KEY, so nobody can make or change a cookie. Without SECRET_KEY we use a random key,
# and everybody has to log in again after a restart.
_cookies = cipher() if settings.secret_key.get_secret_value() else Fernet(Fernet.generate_key())


def from_our_site(request: Request) -> None:
    """Refuse a form that another website sends in the name of a logged-in person.

    With every form, the browser itself says which site the form is on. A website cannot change that.
    """
    sent_from = urlsplit(request.headers.get("origin", "")).netloc
    if request.method == "POST" and sent_from != request.headers.get("host"):
        raise HTTPException(403, "This form was not sent from our own site.")


def logged_in(request: Request) -> None:
    """Every page of the console depends on this."""
    try:
        user = _cookies.decrypt(request.cookies.get("console", ""), ttl=SESSION_LASTS).decode()
    except InvalidToken:  # no cookie, an old one, or one that we did not make
        user = None
    if user != settings.console_user:
        wanted = "/console"
        if request.method == "GET":  # after the login they get the page they wanted
            wanted = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        raise HTTPException(303, headers={"Location": f"/login?then={quote(wanted, safe='/')}"})


router = APIRouter(dependencies=[Depends(from_our_site)], include_in_schema=False)


@router.get("/login")
def login_page(request: Request, wrong: bool = False, then: str = "/console") -> Response:
    is_demo = settings.console_password.get_secret_value() == DEMO_PASSWORD
    demo = {"user": settings.console_user, "password": DEMO_PASSWORD} if is_demo else None
    return page(request, "login.html", status_code=401 if wrong else 200, wrong=wrong, demo=demo, then=then)


@router.post("/login")
def login(request: Request, user: str = Form(""), password: str = Form(""), then: str = Form("/console")) -> Response:
    # compare_digest takes the same time for every wrong password, so the time says nothing about the right one.
    right_user = secrets.compare_digest(user.encode(), settings.console_user.encode())
    right_password = secrets.compare_digest(password.encode(), settings.console_password.get_secret_value().encode())
    if not (right_user and right_password):
        return login_page(request, wrong=True, then=then)
    # Only to our own console. Otherwise a link to our login could lead to a copy of it on another site.
    answer = RedirectResponse(then if then.startswith("/console") else "/console", 303)
    answer.set_cookie(
        "console",
        _cookies.encrypt(user.encode()).decode(),
        max_age=SESSION_LASTS,
        httponly=True,  # our own scripts cannot read it either
        samesite="lax",  # the browser does not send it along with a form on another site
        secure=request.headers.get("x-forwarded-proto") == "https",  # the host tells us how the visitor came
    )
    return answer


@router.post("/logout")
def logout() -> Response:
    answer = RedirectResponse("/login", 303)
    answer.delete_cookie("console")
    return answer
