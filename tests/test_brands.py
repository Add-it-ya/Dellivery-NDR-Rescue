"""The settings of a brand: they can only take something away, and a brand without settings changes nothing."""

import html
import random
import re

import pytest

from app import accounts, chat
from app.brands import PLAYED, as_played, settings_of
from app.db import Session
from app.decide import decide, no_answer, pick, start
from app.form import Address, Day, Form
from app.intake import Intake
from app.models import Brand, Conversation, Ndr
from app.replies import say
from app.state import BrandSettings, State
from app.texts import TEXTS, TONES
from tests.test_chat import begin, tell, tms  # noqa: F401  (tms is a fixture)
from tests.test_console import desk, get, said, visitor  # noqa: F401  (desk is a fixture)
from tests.test_customer import awb_of, many, write  # noqa: F401  (many is a fixture)
from tests.test_decide import NEW_HOME, NOW, TOMORROW, Talk, booking

ALL = {"actions": ["address", "pay_online", "return"], "languages": ["en", "hi", "hinglish", "ta"]}


@pytest.fixture
def plum(tms, many):  # noqa: F811
    """The desk knows the brand Plum, because one of its parcels is in our list."""
    tms.add_parcel("DLV-PLUM", brand="Plum", hours_ago=48)
    Intake(tms.client()).read_list()
    return tms


def setting(desk, **changes):  # noqa: F811
    return desk.post("/console/brands", data={"brand": "Plum", "tone": "neutral"} | ALL | changes)


def play(browser, brand="Plum", reason="CUSTOMER_NOT_REACHABLE", lang="en") -> str:
    answer = browser.post("/", data={"reason": reason, "lang": lang, "brand": brand})
    assert answer.status_code == 303, answer.text
    return answer.headers["location"].removeprefix("/chat/")


class BrandTalk(Talk):
    """A chat of a brand with settings, with the rules alone."""

    def __init__(self, reason="CUSTOMER_NOT_REACHABLE", **settings):
        super().__init__(reason)
        step = start(self.ndr, NOW, brand=BrandSettings(**settings))
        self.state, self.said = step.state, [text for text, _ in step.say]


# Without settings


def test_a_brand_without_settings_allows_everything():
    with Session() as session:
        assert settings_of(session, "Plum") == BrandSettings() == State.model_validate({}).brand
    assert BrandSettings().model_dump() == {"tone": "neutral"} | ALL


def test_a_brand_can_only_pick_from_our_list():
    for wrong in ({"actions": ["refund"]}, {"tone": "angry"}, {"languages": ["fr"]}, {"languages": []}):
        with pytest.raises(ValueError):
            BrandSettings(**wrong)


# What the agent may do


@pytest.mark.parametrize(
    "allowed, form, text",
    [
        (["pay_online", "return"], {"wants": ["new_address"], "address": NEW_HOME}, "team_address"),
        (["address", "return"], {"wants": ["pay_online"]}, "team_online"),
        (["address", "pay_online"], {"wants": ["return"]}, "team_return"),
    ],
)
def test_what_a_brand_forbids_gets_a_clear_answer_and_the_desk(allowed, form, text):
    talk = BrandTalk(actions=allowed)
    assert talk.hears(*form.pop("wants"), **form) == [text, "to_team"]
    assert talk.state.status == "desk" and talk.saved == []
    talk.hears(answer="yes")
    assert talk.saved == []
    # The other brands go on as before
    assert Talk().hears("return") == ["confirm_return"]


@pytest.mark.parametrize("want", ["pay_online", "return"])
def test_without_the_forbidden_wish_the_agent_goes_on(want):
    talk = BrandTalk(actions=[])
    talk.hears(want)
    assert talk.hears("delivery", days=TOMORROW, slot="evening") == ["please_check", "line_delivery", "is_this_right"]
    talk.hears(answer="yes")
    assert talk.saved == [booking("2026-12-22")]


def test_after_a_forbidden_return_other_wishes_are_heard():
    talk = BrandTalk(actions=["address", "pay_online"])
    talk.hears("return")
    assert talk.hears("new_address", address=NEW_HOME)[-1] == "is_this_right"


def test_nothing_is_booked_to_an_old_address_that_the_customer_called_wrong():
    for talk in (BrandTalk(actions=[]), BrandTalk("ADDRESS_ISSUE", actions=[])):
        talk.hears("new_address", address=NEW_HOME)
        assert talk.hears("delivery", days=TOMORROW, slot="evening") == []  # a person will answer, we said so
        talk.hears(answer="yes")
        assert talk.saved == [] and talk.state.status == "desk"
        assert talk.hears("same_address", days=TOMORROW, slot="evening")[-1] == "is_this_right"
        talk.hears(answer="yes")
        assert talk.saved == [booking("2026-12-22")]


@pytest.mark.parametrize(
    "reason, said",
    [
        ("ADDRESS_ISSUE", ["hello", "status", "team_address", "to_team", "stop_hint"]),
        ("CUSTOMER_REFUSED", ["hello", "status", "ask_day", "stop_hint"]),
        ("COD_NOT_READY", ["hello", "status", "ask_day", "stop_hint"]),
        ("CUSTOMER_NOT_REACHABLE", ["open_day_missed", "stop_hint"]),
    ],
)
def test_the_first_message_never_offers_what_the_brand_forbids(reason, said):  # noqa: F811
    talk = BrandTalk(reason, actions=[])
    assert talk.said == said
    assert talk.state.status == ("desk" if reason == "ADDRESS_ISSUE" else "open")


def test_a_no_to_every_day_goes_to_the_desk_if_the_agent_cannot_send_it_back():
    assert Talk().hears(answer="no") == ["ask_deliver_or_return"]
    assert BrandTalk(actions=["address", "pay_online"]).hears(answer="no") == ["to_team"]


def test_after_a_no_we_do_not_ask_for_a_new_address():
    talk = BrandTalk(actions=["return"])
    talk.hears(days=TOMORROW, slot="evening")
    assert talk.hears(answer="no") == ["ask_day"]


def test_stop_always_works_and_saves_nothing_forbidden():
    talk = BrandTalk(actions=[])
    talk.hears("stop_messages", "return")
    assert talk.saved == [("opt-out", {})] and talk.state.status == "stopped"
    talk = BrandTalk("ADDRESS_ISSUE", actions=[], languages=["ta"])
    talk.hears("stop_messages")
    assert talk.saved == [("opt-out", {})]


OFFERS = {
    "address": "ask_address ask_house ask_landmark ask_pincode ask_other_pincode ask_city what_to_change line_address "
    "address_example open_address open_address_pincode open_address_house open_address_landmark",
    "pay_online": "ask_payment line_online open_cash",
    "return": "ask_deliver_or_return confirm_return returned menu_back open_refused open_not_ordered",
}
WRITES = {"address": "address", "pay_online": "payment-mode", "return": "rto"}


def test_random_chats_never_offer_or_save_what_the_brand_forbids():
    luck = random.Random(5)
    wants = ["delivery", "new_address", "same_address", "pay_online", "pay_cash", "return", "money_off", "person"]
    for _ in range(1500):
        allowed = [action for action in ALL["actions"] if luck.random() < 0.5]
        talk = BrandTalk(luck.choice(["ADDRESS_ISSUE", "CUSTOMER_REFUSED", "COD_NOT_READY", "X"]), actions=allowed)
        texts = set(talk.said)
        for _ in range(8):
            if talk.state.choices and luck.random() < 0.5:
                step = decide(*pick(talk.state, luck.randint(1, len(talk.state.choices))), talk.ndr, NOW)
                texts |= set(talk._do(step))
                continue
            if luck.random() < 0.1:
                talk.state.reminded = False
                texts |= set(talk._do(no_answer(talk.state, NOW)))
            form = Form(
                answer=luck.choice(["yes", "yes", "no", "none"]),
                wants=luck.sample(wants + ["stop_messages"] * (luck.random() < 0.1), luck.randint(0, 2)),
                days=luck.choice([[], TOMORROW, [Day(word="friday", means="friday", when="future")]]),
                slot=luck.choice([None, "evening"]),
                address=luck.choice([Address(), Address(), NEW_HOME]),
            )
            texts |= set(talk._do(decide(talk.state, form, talk.ndr, NOW, True)))
        for action in set(ALL["actions"]) - set(allowed):
            assert not texts & set(OFFERS[action].split()), (allowed, texts)
            assert WRITES[action] not in [write[0] for write in talk.saved]


# Tone


def test_a_tone_changes_only_words():
    """Each text of a tone replaces a text that exists, with the same facts and in all languages."""
    assert list(TONES) == ["neutral", "warm", "formal"] and TONES["neutral"] == {}
    finished = {"en": "Done", "hi": "हो गया", "hinglish": "Ho gaya", "ta": "முடிந்தது"}
    for texts in (TONES["warm"], TONES["formal"]):
        assert "hello" in texts and "stopped" not in texts and "stop_hint" not in texts
        for key, by_language in texts.items():
            assert list(by_language) == ["en", "hi", "hinglish", "ta"]
            for lang, text in by_language.items():
                assert re.findall(r"{\w+}", text) == re.findall(r"{\w+}", TEXTS[key][lang])
                assert (finished[lang] in text) == (key == "done")


@pytest.mark.parametrize("lang", ["en", "hi", "hinglish", "ta"])
def test_every_first_message_has_the_greeting_of_the_tone(lang):
    openings = [key for key in TEXTS if key.startswith("open_")]
    for key in ["hello", *openings]:
        neutral = say(key, lang, brand="Plum", amount=399)
        assert neutral.startswith(TEXTS["hello"][lang])
        for tone in ("warm", "formal"):
            hello = TONES[tone]["hello"][lang]
            assert say(key, lang, tone, brand="Plum", amount=399) == neutral.replace(TEXTS["hello"][lang], hello)
    assert say("ask_landmark", lang, "warm") == TEXTS["ask_landmark"][lang]


# From the console to the chat


def test_the_desk_changes_a_brand_and_the_next_chat_is_different(plum, desk):  # noqa: F811
    stranger = visitor()
    before = play(stranger)
    changed = setting(desk, tone="formal", actions=["return"], languages=["en", "hi"])
    page = desk.get(changed.headers["location"]).text
    assert "formal tone; answers only in English, Hindi; left to the desk: change the address, switch to online" in page
    after = play(stranger)
    first = said("agent")
    assert first[0].startswith("Hello from Dellivery!") and first[1].startswith("Dear customer, this is Dellivery.")
    assert "Plum" in first[0] and "Plum" in first[1]
    assert "Plum has settings of its own: formal tone" in stranger.get(f"/chat/{after}").text
    assert "settings of its own" not in stranger.get(f"/chat/{before}").text
    assert "formal tone" in desk.get(f"/console/parcels/own/{awb_of(after)}").text

    write(stranger, after, "tomorrow evening")
    page = write(stranger, after, "yes")
    assert "Done. Thank you for your confirmation." in page
    assert plum.bookings(awb_of(after)) == ["2026-12-22 evening"]


def test_a_chat_keeps_the_settings_it_began_with(plum, desk):  # noqa: F811
    stranger = visitor()
    talk = play(stranger, reason="COD_NOT_READY")
    setting(desk, actions=[], tone="warm")
    write(stranger, talk, "yes")
    assert get(talk).state["wish"]["pay_online"] is True
    assert get(play(stranger)).state["brand"]["tone"] == "warm"


def test_back_to_the_standard(plum, desk):  # noqa: F811
    setting(desk, tone="warm", actions=[])
    assert "Back to the standard" in desk.get("/console/brands?brand=Plum").text
    setting(desk)
    assert "Back to the standard" not in desk.get("/console/brands?brand=Plum").text
    with Session() as session:
        assert settings_of(session, "Plum") == BrandSettings()


def test_wrong_settings_are_refused(plum, desk):  # noqa: F811
    for wrong in (
        {"actions": ["refund"]},
        {"tone": "x"},
        {"languages": ["fr"]},
        {"brand": "Nobody"},
        {"brand": "Wakefit"},
    ):
        assert setting(desk, **wrong).status_code == 400, wrong
    answer = desk.post("/console/brands", data={"brand": "Plum", "tone": "warm"})
    assert "at least one language" in desk.get(answer.headers["location"]).text
    with Session() as session:
        assert session.query(Brand).count() == 0


def test_only_the_desk_changes_settings(plum):
    assert setting(visitor()).headers["location"].startswith("/login")
    assert visitor().get("/console/brands").headers["location"].startswith("/login")


def test_a_form_on_another_site_changes_nothing(plum, desk):  # noqa: F811
    data = {"brand": "Plum", "tone": "warm"} | ALL
    assert desk.post("/console/brands", data=data, headers={"origin": "https://evil.example"}).status_code == 403


def test_the_page_shows_the_brand_of_the_sandbox_without_a_form(plum, desk):  # noqa: F811
    page = desk.get("/console/brands?brand=Wakefit").text
    assert "always keeps the standard" in page and 'name="tone"' not in page
    assert 'name="brand" value="Plum"' in desk.get("/console/brands").text  # the first one that can be changed
    assert desk.get("/console/brands?brand=<script>").text.count("<script>") == 0


# The test endpoints


def test_the_test_endpoints_never_use_the_settings(plum, desk):  # noqa: F811
    setting(desk, tone="formal", actions=[], languages=["ta"])
    plum.add_parcel("DLV-NEW", "CUSTOMER_REFUSED", brand="Plum", language="en")
    talk, first = begin("DLV-NEW")
    assert first[0].startswith("Hello from Dellivery! Your Plum parcel was not accepted")
    assert "YES" in tell(talk, "no")[0]
    tell(talk, "yes")
    assert plum.parcels["DLV-NEW"]["status"] == "RTO_CONFIRMED"


# Playing a customer of another brand


def test_the_start_page_plays_the_brand_of_the_sandbox(plum):
    stranger = visitor()
    stranger.post("/", data={"reason": "CUSTOMER_NOT_REACHABLE", "lang": "en"})
    assert "Wakefit" in said("agent")[0]


def test_only_brands_that_we_know_can_be_played(plum):
    for brand in ("Nobody", "<b>x</b>"):
        answer = visitor().post("/", data={"reason": "CUSTOMER_NOT_REACHABLE", "lang": "en", "brand": brand})
        assert answer.status_code == 400
    assert said() == []


def test_the_brand_is_right_even_if_the_polling_finds_the_parcel_first(plum, desk, monkeypatch):  # noqa: F811
    setting(desk, tone="warm")
    real = accounts.client_for("own")
    make = real.make_test_parcel

    def make_and_poll(*args, **more):
        awb = make(*args, **more)
        Intake(plum.client()).read_list()
        return awb

    monkeypatch.setattr(real, "make_test_parcel", make_and_poll)
    talk = play(visitor())
    with Session() as session:
        assert session.query(Conversation).count() == 1
        assert session.query(Ndr).filter(Ndr.conversation_id == talk).one().ndr["brand"] == "Plum"
    assert said("agent")[0].startswith("Hi! 😊 Dellivery here.") and "Plum" in said("agent")[0]


def test_only_our_own_name_changes_the_brand():
    ndr = {"brand": "Wakefit", "customer": {"name": "Kavya Sharma"}}
    assert as_played(ndr) is ndr
    assert as_played(ndr | {"customer": {"name": PLAYED + "Plum"}})["brand"] == "Plum"


# Languages


def test_a_language_that_is_off_is_read_but_not_written(plum, desk):  # noqa: F811
    setting(desk, languages=["en"])
    stranger = visitor()
    talk = play(stranger, lang="ta")
    assert said("agent")[0].startswith("Hello from Dellivery!")
    write(stranger, talk, "நாளை மாலை")
    answer = said("agent")[1]
    assert answer.startswith("நீங்கள் தமிழிலேயே எழுதலாம்.") and "English" in answer and "Tuesday, 22 December" in answer
    write(stranger, talk, "ஆமாம்")
    assert plum.bookings(awb_of(talk)) == ["2026-12-22 evening"]
    write(stranger, talk, "நாளை காலை")
    assert sum("தமிழிலேயே" in text for text in said("agent")) == 1  # we say it only once
    write(stranger, talk, "STOP")
    assert get(talk).status == "stopped"


def test_the_nearest_language():
    def nearest(lang, *allowed):
        return chat._we_write(BrandSettings(languages=allowed), lang)

    assert nearest("hinglish", "en", "hi") == "hi" and nearest("hi", "en", "hinglish") == "hinglish"
    assert nearest("ta", "hi", "en") == "en" and nearest("en", "ta") == "ta" and nearest("ta", "ta", "en") == "ta"


def test_we_do_not_name_languages_that_the_brand_has_not():
    assert Talk().hears(language="other") == ["other_language"]
    assert BrandTalk(languages=["en"]).hears(language="other") == ["to_team"]


def test_every_brand_is_in_the_list(plum, desk):  # noqa: F811
    names = re.findall(
        r'href="/console/brands\?brand=[^"]*" class="chip[^>]*>([^<]+)<', desk.get("/console/brands").text
    )
    assert [html.unescape(name).strip() for name in names] == ["Plum", "Wakefit"]
