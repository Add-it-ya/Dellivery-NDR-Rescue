"""What one rescued parcel costs, in rupees. Every price and every assumption stands here, and only here.

Counted from our database: the tokens of every AI question, and the messages to customers.
Assumed: what the messages would cost on WhatsApp, and how many parcels share the monthly bill for the server.
"""

from sqlalchemy import func, select

from app.db import Session
from app.metrics import came_from
from app.models import AiRequest, Conversation, Message, Ndr, PhoneCall

# Read on the official pages, without 18% GST.
CHECKED = "25 December 2026"
DOLLAR = 92.4  # rupees, when the market closed on 21 December
AI_PRICES = {  # rupees for 1 million tokens: in, out
    "sarvam": (10, 25),  # introductory price, until the end of 2026
    "groq": (0.33 * DOLLAR, 0.71 * DOLLAR),  # we use the free plan, but a real pilot would pay this
}
MESSAGE = 0.115  # one WhatsApp message in India. Since 1 October 2026 replies inside a chat cost this too
SERVER = 5 * DOLLAR  # one month of Railway's Hobby plan
PARCELS_A_MONTH = 2000  # as many failed deliveries as in the client's records
CALL_PULSE = 0.022 * DOLLAR  # every half minute of a call that has begun. Our calls of 27 December cost 1.8 to 2.2 cents
CALL_SECONDS = 90  # Bolna hangs up then, or call.js in the browser. In voice.py we say goodbye earlier
CALL = CALL_SECONDS / 30 * CALL_PULSE + 0.5  # the most that one call can cost, with the AI that reads the answers
GOAL = 10  # rupees. Above this, the head of operations "needs a story for finance"


def of_chat(conversation_id: str) -> float:
    """What one customer has cost until now, in rupees, without a phone call."""
    tokens = select(AiRequest.provider, func.sum(AiRequest.tokens_in), func.sum(AiRequest.tokens_out))
    sent = select(func.count(Message.id)).where(Message.conversation_id == conversation_id, Message.who != "customer")
    with Session() as session:
        used = session.execute(
            tokens.where(AiRequest.conversation_id == conversation_id).group_by(AiRequest.provider)
        ).all()
        messages = session.scalar(sent)
    return sum(_ai(*one) for one in used) + messages * MESSAGE + SERVER / PARCELS_A_MONTH


def _ai(provider: str, tokens_in: int, tokens_out: int) -> float:
    price_in, price_out = AI_PRICES[provider]
    return (tokens_in * price_in + tokens_out * price_out) / 1_000_000


def cost(source: str, contacted: int, rescued: int) -> dict:
    """`source` as in metrics.cases. `lines` has one line for each part of the bill."""
    tokens = select(AiRequest.provider, func.sum(AiRequest.tokens_in), func.sum(AiRequest.tokens_out))
    tokens = tokens.join(Conversation, Conversation.id == AiRequest.conversation_id)
    sent = select(func.count(Message.id)).join(Conversation, Conversation.id == Message.conversation_id)
    called = select(func.count(PhoneCall.id), func.sum(PhoneCall.cents))
    called = called.join(Conversation, Conversation.id == PhoneCall.conversation_id)
    called = called.where(PhoneCall.kind != "code")  # it confirms the phone of a visitor, a real customer needs none
    queries = [
        query.outerjoin(Ndr, Ndr.conversation_id == Conversation.id).where(came_from(source) if source else True)
        for query in (tokens.group_by(AiRequest.provider), sent.where(Message.who != "customer"), called)
    ]
    with Session() as session:
        used = {provider: counts for provider, *counts in session.execute(queries[0])}
        messages = session.scalar(queries[1])
        calls, cents = session.execute(queries[2]).one()

    lines = []
    for provider in AI_PRICES:
        tokens_in, tokens_out = used.get(provider, (0, 0))
        rupees = _ai(provider, tokens_in, tokens_out)
        lines.append({"part": provider, "in": tokens_in, "out": tokens_out, "rupees": rupees})
    lines.append({"part": "messages", "count": messages, "rupees": messages * MESSAGE})
    lines.append({"part": "calls", "count": calls, "rupees": (cents or 0) / 100 * DOLLAR})
    lines.append({"part": "server", "count": contacted, "rupees": contacted * SERVER / PARCELS_A_MONTH})
    total = sum(line["rupees"] for line in lines)
    return {
        "lines": lines,
        "total": total,
        "per_rescue": total / rescued if rescued else None,
        "per_contact": total / contacted if contacted else None,
        "share_needed": total / contacted / GOAL if contacted else None,  # rescue fewer, and one costs over the goal
    }
