"""What one rescued parcel costs, in rupees. Every price and every assumption stands here, and only here.

Counted from our database: the tokens of every AI question, and the messages to customers.
Assumed: what the messages would cost on WhatsApp, and how many parcels share the monthly bill for the server.
"""

from sqlalchemy import func, select

from app.db import Session
from app.metrics import came_from
from app.models import AiRequest, Conversation, Message, Ndr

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
GOAL = 10  # rupees. Above this, the head of operations "needs a story for finance"


def cost(source: str, contacted: int, rescued: int) -> dict:
    """`source` as in metrics.cases. `lines` has one line for each part of the bill."""
    tokens = select(AiRequest.provider, func.sum(AiRequest.tokens_in), func.sum(AiRequest.tokens_out))
    tokens = tokens.join(Conversation, Conversation.id == AiRequest.conversation_id)
    sent = select(func.count(Message.id)).join(Conversation, Conversation.id == Message.conversation_id)
    queries = [
        query.outerjoin(Ndr, Ndr.conversation_id == Conversation.id).where(came_from(source) if source else True)
        for query in (tokens.group_by(AiRequest.provider), sent.where(Message.who != "customer"))
    ]
    with Session() as session:
        used = {provider: counts for provider, *counts in session.execute(queries[0])}
        messages = session.scalar(queries[1])

    lines = []
    for provider, (price_in, price_out) in AI_PRICES.items():
        tokens_in, tokens_out = used.get(provider, (0, 0))
        rupees = (tokens_in * price_in + tokens_out * price_out) / 1_000_000
        lines.append({"part": provider, "in": tokens_in, "out": tokens_out, "rupees": rupees})
    lines.append({"part": "messages", "count": messages, "rupees": messages * MESSAGE})
    lines.append({"part": "server", "count": contacted, "rupees": contacted * SERVER / PARCELS_A_MONTH})
    total = sum(line["rupees"] for line in lines)
    return {
        "lines": lines,
        "total": total,
        "per_rescue": total / rescued if rescued else None,
        "per_contact": total / contacted if contacted else None,
        "share_needed": total / contacted / GOAL if contacted else None,  # rescue fewer, and one costs over the goal
    }
