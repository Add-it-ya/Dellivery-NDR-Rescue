"""The two test endpoints of the hackathon. They play a customer without a chat window.

They are switched on with EVAL_ENABLED=true. The tester sends their own TMS key, which we never log.
"""

import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, SecretStr
from sqlalchemy.exc import IntegrityError, NoResultFound

from app.accounts import client_for_key, remember_key
from app.chat import customer_is_silent, customer_says, start_chat
from app.db import Session
from app.tms import TmsRejected, TmsUnavailable

log = logging.getLogger("ndr")
router = APIRouter(prefix="/api/eval/conversations")


class NewConversation(BaseModel):
    awb: str
    tms_api_key: SecretStr


class NewMessage(BaseModel):
    text: str


@router.post("")
@router.post("/", include_in_schema=False)  # some HTTP clients add a slash, and a redirect would stop them
def start_conversation(body: NewConversation) -> dict:
    api_key = body.tms_api_key.get_secret_value()
    client = client_for_key(api_key)
    try:
        ndr = client.get_ndr(body.awb)
        if ndr is None:
            raise HTTPException(404, "The TMS has no failed delivery for this parcel number.")
        try:
            with Session.begin() as session:
                remember_key(session, client.account, api_key)
        except IntegrityError:  # another chat saved the same new key at the same moment, so it is there
            log.info("The key of %s was already saved.", client.account)
        conversation_id, messages = start_chat(client, ndr)
    except TmsRejected as no:
        raise HTTPException(400, f"The TMS refused this key or parcel: {no.code}") from None
    except TmsUnavailable:
        raise HTTPException(503, "The TMS did not answer. Please try again.") from None
    return {"conversation_id": conversation_id, "messages": [{"text": text} for text in messages]}


@router.post("/{conversation_id}/messages")
def send_message(conversation_id: str, body: NewMessage) -> dict:
    try:
        # An empty message means that the customer did not answer.
        messages = (
            customer_says(conversation_id, body.text) if body.text.strip() else customer_is_silent(conversation_id)
        )
    except NoResultFound:
        raise HTTPException(404, "There is no conversation with this id.") from None
    return {"messages": [{"text": text} for text in messages]}
