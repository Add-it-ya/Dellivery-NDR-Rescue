"""The page with the test results, and what one rescued parcel costs."""

import json
import re
from pathlib import Path

import pytest

from app import cost, metrics
from app.db import Session
from app.models import AiRequest
from app.pages import rupees
from tests.test_chat import begin, tell, tms  # noqa: F401  (tms is a fixture)
from tests.test_console import desk, visitor  # noqa: F401  (desk is a fixture)

REPO = Path(__file__).parent.parent
RESULTS = json.loads((REPO / "app" / "eval_results.json").read_text("utf-8"))


# The test results


def test_the_numbers_fit_together():
    lines = {"samples": "pilot-pack/sample_conversations.jsonl", "hard": "evals/hard_cases.jsonl"}
    for name, file in lines.items():
        result = RESULTS[name]
        assert result["all"] == len((REPO / file).read_text("utf-8").splitlines())
        assert result["right"] == result["all"] - len(result["missed"])
        for fact in ("language", "group"):
            right, everything = zip(*result[fact].values())
            assert (sum(right), sum(everything)) == (result["right"], result["all"])
    first = RESULTS["hard"]["first"]
    assert sum(first["language"].values()) == first["right"] == 93
    assert set(first["language"]) == set(RESULTS["hard"]["language"])


def test_the_file_holds_only_numbers_and_short_labels():
    def words(part):
        if isinstance(part, dict):
            return [*part, *(word for value in part.values() for word in words(value))]
        if isinstance(part, list):
            return [word for value in part for word in words(value)]
        return [part] if isinstance(part, str) else []

    for word in words(RESULTS):
        assert re.fullmatch(r"[a-z_]{2,16}|[A-Z]+[-_]?\d{1,4}|\d{4}-\d\d-\d\d", word), word


def test_everybody_can_read_the_results_and_the_unseen_score_comes_first():
    page = visitor().get("/quality")
    assert page.status_code == 200
    first = page.text.index("93 of our 140")
    assert "never seen" in page.text[:first] and first < page.text.index("139 of 140") < page.text.index("300 of 300")
    assert "H057, a wrong day." in page.text
    for name in [*RESULTS["samples"]["group"], *RESULTS["hard"]["group"]]:
        assert f"<td>{name}</td>" not in page.text  # each one has a name that people understand
    for name, (right, everything) in RESULTS["hard"]["language"].items():
        assert f"{RESULTS['hard']['first']['language'][name]} of {everything}, " in page.text
        assert f"<td>{right} of {everything}, " in page.text
    assert "/quality" in visitor().get("/").text


# The cost of one rescue


@pytest.fixture
def two_chats(tms):  # noqa: F811
    """One parcel is rescued, one is not. Together 6 messages of ours."""
    for awb in ("DLV1", "DLV2"):
        talk, _ = begin(tms.add_parcel(awb))
        tell(talk, "tomorrow evening")
        if awb == "DLV1":
            tell(talk, "yes")
        else:
            tell(talk, "yes, but later")  # the AI has to read this
    with Session.begin() as session:
        session.query(AiRequest).delete()
        for provider in ("sarvam", "groq"):
            tokens = {"tokens_in": 1_000_000, "tokens_out": 100_000}
            facts = {"model": "x", "sent": "x", "answer": "x", "ms": 1}
            session.add(AiRequest(conversation_id=talk, provider=provider, **facts, **tokens))


def bill(source="") -> dict:
    total = metrics.sum_up(metrics.cases(source))
    return cost.cost(source, total["contacted"], total["rescued"])


def test_all_costs_are_shared_by_the_rescued_parcels(two_chats):
    parts = {line["part"]: line for line in bill()["lines"]}
    assert parts["sarvam"]["rupees"] == pytest.approx(10 + 2.5)
    assert parts["groq"]["rupees"] == pytest.approx((0.33 + 0.071) * 92.4)
    assert parts["messages"]["count"] == 6 and parts["messages"]["rupees"] == pytest.approx(6 * 0.115)
    assert parts["server"]["count"] == 2 and parts["server"]["rupees"] == pytest.approx(2 * 5 * 92.4 / 2000)
    total = sum(line["rupees"] for line in parts.values())
    assert bill()["total"] == bill()["per_rescue"] == pytest.approx(total)  # one rescued parcel pays for both
    assert bill()["per_contact"] == pytest.approx(total / 2)
    assert bill()["share_needed"] == pytest.approx(total / 2 / 10)


def test_the_cost_follows_the_filter(two_chats):
    assert bill("test") == bill()
    assert bill("site")["total"] == bill("tms")["total"] == 0


def test_no_rescue_is_not_a_division_by_zero(tms, desk):  # noqa: F811
    assert bill()["per_rescue"] is None and bill()["share_needed"] is None
    assert "nothing to divide by" in desk.get("/console/metrics").text
    begin(tms.add_parcel("DLV1"))
    assert bill()["per_rescue"] is None and bill()["total"] > 0
    assert "nothing to divide by" in desk.get("/console/metrics").text


def test_the_page_shows_the_formula_and_marks_what_is_assumed(two_chats, desk):  # noqa: F811
    page = desk.get("/console/metrics").text
    amount = rupees(bill()["total"])
    assert f"All costs {amount} ÷ 1 rescued = <b>{amount}</b>" in page
    rows = re.findall(r"<tr><td>(.*?)</td>(.*?)</tr>", page, re.DOTALL)
    assumed = {name for name, rest in rows if "assumed" in rest}
    assert assumed == {"Messages", "Server"} and {"AI, Sarvam", "AI, Groq"} <= {name for name, _ in rows}
    assert "1,000,000 tokens in, 100,000 out" in page and cost.CHECKED in page


def test_every_ai_service_has_a_price():
    from app.reader import URLS

    assert set(cost.AI_PRICES) == set(URLS)


def test_rupees():
    assert [rupees(amount) for amount in (None, 0, 0.004, 1.085, 1234.5)] == [
        "–",
        "₹0.00",
        "under ₹0.01",
        "₹1.08",
        "₹1,234.50",
    ]
