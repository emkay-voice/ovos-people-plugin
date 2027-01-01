"""'Hi, I'm Peter': getting to know somebody who isn't on the list (emkay-voice/ovos-people-plugin#1)."""
import datetime

import pytest
from ovos_bus_client.message import Message

from ovos_people_plugin import ANSWER, LISTEN, introduced
from ovos_people_plugin.people import NOBODY, SAID

from test_people import KITCHEN, TABLET, ask, both, clock, p, say, t  # noqa: F401 - the fixtures

YEAR = datetime.date.today().year


def peter(t):
    return [q for q in t.people.all() if q["name"] == "Peter"]


@pytest.mark.parametrize("text,lang,name", [
    ("Hi, I'm Peter", "en-US", "Peter"), ("my name is peter", "en-US", "Peter"), ("Hello, I am Anna Marie", "en-US", "Anna Marie"),
    ("I'm called Jo", "en-US", "Jo"), ("My name's O'Brien.", "en-US", "O'Brien"), ("hi I’m Søren", "en-US", "Søren"),
    ("jeg hedder Peter", "da-DK", "Peter"), ("Hej, jeg er Ida", "da-DK", "Ida"), ("mit navn er Karl Johan", "da-DK", "Karl Johan"),
])
def test_a_name(text, lang, name):
    assert introduced([text], lang) == name


@pytest.mark.parametrize("text,lang", [
    ("I'm hungry", "en-US"), ("I'm Peter", "en-US"), ("hi I'm hungry", "en-US"), ("hi I'm back", "en-US"),
    ("hi I'm not sure", "en-US"), ("hi I'm Peter and I'm nine", "en-US"), ("hi I'm 9", "en-US"), ("hi I'm a", "en-US"),
    ("it's raining", "en-US"), ("call me a taxi", "en-US"), ("my name is", "en-US"), ("hi I'm Peter too", "en-US"),
    ("jeg er sulten", "da-DK"), ("hej jeg er træt", "da-DK"), ("hej det er mig", "da-DK"), ("jeg er Peter", "da-DK"),
    ("hi I'm Peter", "de-DE"),          # not in this language yet
])
def test_not_a_name(text, lang):
    assert introduced([text], lang) is None


def test_hi_im_peter(t):
    t.people.put("Emma")
    ctx = say(t, "Hi, I'm Peter")
    assert ctx[ANSWER] == "Hi Peter! We haven't met. Shall I remember you?" and ctx[LISTEN]
    assert ctx["auth_level"] == NOBODY and not peter(t)
    ctx = say(t, "Yes")
    assert ctx[ANSWER] == "How old are you? You can also say skip." and ctx[LISTEN]
    ctx = say(t, "Nine")
    assert ctx[ANSWER] == "Then I know. Hi Peter!" and LISTEN not in ctx
    assert (ctx["auth_level"], ctx["user_name"]) == (SAID, "Peter")
    assert peter(t)[0] | {"id": 0} == {"id": 0, "name": "Peter", "manages": False, "picture": "", "pictures": False,
                                        "age": 9, "added": "self", "waiting": False}
    assert t.people.data["people"][ctx["user_id"]]["born"] == YEAR - 9
    assert any(m.msg_type == "ovos.people.house.changed" for m in t.sent)        # the page shows him
    assert say(t, "Hi, I'm Peter")[ANSWER] == "Hi Peter."                        # now we have met


def test_on_an_emkay_with_nobody_on_the_list(t):
    say(t, "my name is Peter")
    say(t, "yes please")
    ctx = say(t, "I'm 41 years old")
    assert ctx["user_name"] == "Peter" and peter(t)[0]["age"] == 41


def test_no_and_he_is_a_guest(t, clock):
    ctx = (say(t, "hi I'm Peter"), say(t, "no thanks"))[1]
    assert ctx[ANSWER] == "Okay, just for now. Hi Peter!"
    assert (ctx["auth_level"], ctx["user_name"]) == (SAID, "Peter") and ctx["user_id"].startswith("guest-")
    assert not t.people.all() and not t.people.data["people"]                    # not on the list, not in the file
    assert say(t, "teach me maths")["user_name"] == "Peter"
    assert say(t, "Hi, I'm Peter")[ANSWER] == "Hi Peter."                        # still here
    assert say(t, "it's Peter now", TABLET)[ANSWER] == "Hi Peter."               # and at another device
    assert say(t, "teach me maths", TABLET)["user_name"] == "Peter"
    t.people.leave("hive:8")
    assert say(t, "I'm done")[ANSWER] == "Bye Peter."
    assert not t.people and not t.people._guests
    say(t, "hi I'm Peter"), say(t, "no")
    clock.now += 11 * 60
    assert say(t, "hello").get("auth_level", NOBODY) == NOBODY and not t.people._guests       # quiet: gone


def test_skip_the_age(t):
    for skip in ("skip", "I don't want to say", "no"):
        t.people._added.clear()
        for q in peter(t):
            t.people.remove(q["id"])
        say(t, "hi I'm Peter"), say(t, "yes")
        assert say(t, skip)[ANSWER] == "Then I know. Hi Peter!", skip
        assert peter(t)[0]["age"] is None


def test_an_age_that_can_t_be_asks_once_more(t):
    say(t, "hi I'm Peter"), say(t, "yes")
    ctx = say(t, "two hundred")
    assert ctx[ANSWER] == "I didn't catch that. How old are you?" and ctx[LISTEN]
    assert say(t, "five hundred")[ANSWER] == "Then I know. Hi Peter!"
    assert peter(t)[0]["age"] is None


def test_something_else_goes_on_to_the_skills(t):
    say(t, "hi I'm Peter")
    assert ANSWER not in say(t, "what time is it")                               # before yes: forgotten
    assert not peter(t) and not t._meeting
    say(t, "hi I'm Peter"), say(t, "yes")
    ctx = say(t, "what time is it")                                              # after yes: remembered, no age
    assert ANSWER not in ctx and ctx["user_name"] == "Peter" and peter(t)[0]["age"] is None


def test_the_name_was_heard_wrong(t):
    say(t, "hi I'm Peter")
    ctx = say(t, "no, my name is Petra")
    assert ctx[ANSWER] == "Hi Petra! We haven't met. Shall I remember you?"
    say(t, "yes"), say(t, "seven")
    assert [q["name"] for q in t.people.all()] == ["Petra"]


def test_no_answer(t):
    say(t, "hi I'm Peter")
    t._timed_out("hive:7")
    assert not t.people.all()
    say(t, "hi I'm Peter"), say(t, "yes")
    t._timed_out("hive:7")
    assert peter(t)[0]["age"] is None


def test_one_at_a_time(t, clock):
    say(t, "hi I'm Peter"), say(t, "yes"), say(t, "nine")
    assert say(t, "hi I'm Poop")[ANSWER] == "I've just met somebody new here. Try again in a little while."
    assert say(t, "hi I'm Poop", TABLET)[ANSWER].startswith("Hi Poop!")         # another device
    clock.now += 11 * 60
    assert say(t, "hi I'm Poop")[ANSWER].startswith("Hi Poop!")


def test_only_at_the_device_it_was_said_at(t):
    say(t, "hi I'm Peter")
    assert ANSWER not in say(t, "yes", TABLET)
    assert say(t, "yes")[ANSWER].startswith("How old")


def test_says_he_looks_after_the_place(t):
    say(t, "hi I'm Peter"), say(t, "yes"), say(t, "forty")
    assert peter(t)[0]["manages"] is False


def test_turned_off(t):
    t.config["new_people"] = "off"
    assert ANSWER not in say(t, "hi I'm Peter") and not t._meeting
    t.people.put("Peter")
    assert say(t, "hi I'm Peter")[ANSWER] == "Hi Peter."                         # those on the list still say it


def test_a_company_doesn_t_ask_the_age(t):
    t.config["ask_age"] = False
    say(t, "hi I'm Peter")
    ctx = say(t, "yes")
    assert ctx[ANSWER] == "Then I know. Hi Peter!" and LISTEN not in ctx and peter(t)[0]["age"] is None


def test_in_danish(t):
    assert say(t, "Hej, jeg hedder Peter", lang="da-DK")[ANSWER] == "Hej Peter! Vi har ikke mødt hinanden. Skal jeg huske dig?"
    assert say(t, "ja", lang="da-DK")[ANSWER] == "Hvor gammel er du? Du kan også sige spring over."
    assert say(t, "jeg er ni år", lang="da-DK")[ANSWER] == "Så ved jeg det. Hej Peter!"
    assert peter(t)[0]["age"] == 9


def test_a_satellite_can_t_add_by_message(t):
    assert not ask(t, "set", {"name": "Peter"}, peer=KITCHEN)["ok"]
    t.bus.emit(Message("ovos.people.house.add", {"name": "Peter"}, {"peer": KITCHEN}))
    assert not t.people.all()


def test_a_name_and_a_year_that_are_not(p):
    for name in ("", "9", "Peter Paul Mary", "x" * 40, "<b>"):
        with pytest.raises(ValueError):
            p.add_self("local", name)
    for born in (YEAR + 1, YEAR - 200, "2017", True):
        with pytest.raises(ValueError):
            p.add_self("local", "Peter", born)


# ---- a device that thinks for itself: the house's list ---------------------------------------

def test_at_a_device_that_thinks_for_itself_the_house_remembers(both):
    house, phone, link = both
    link.CONTRACT  # the peers plugin has to carry ovos.people.house.add
    phone.bus.on("ovos.people.house.add", link.ask)
    house.bus.on("ovos.people.house.add.response", link.answer)
    link.joined()
    say(phone, "hi I'm Peter", None), say(phone, "yes", None)
    assert say(phone, "nine", None)[ANSWER] == "Then I know. Hi Peter!"
    q = [x for x in house.people.all() if x["name"] == "Peter"][0]
    assert (q["age"], q["added"], q["manages"]) == (9, "self", False)
    assert house.people.here("peer:tab1")["id"] == q["id"]
    assert phone.people.here("local")["id"] == q["id"] and not phone.people.data["people"]
    assert say(phone, "teach me maths", None)["user_name"] == "Peter"


def test_the_house_with_new_people_off(both):
    house, phone, link = both
    house.config["new_people"] = "off"
    phone.bus.on("ovos.people.house.add", link.ask)
    link.joined()
    say(phone, "hi I'm Peter", None), say(phone, "yes", None), say(phone, "nine", None)
    assert not [x for x in house.people.all() if x["name"] == "Peter"]


def test_in_ovos_core_it_listens_for_the_answer(tmp_path, monkeypatch):
    """A satellite's sentences through ovos-core's own intent service: the questions are asked so the device listens."""
    import time
    from ovos_utils.fakebus import FakeBus
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    from ovos_config import Configuration
    from ovos_core.intent_services.service import IntentService
    conf = {"lang": "en-US", "intents": {"pipeline": ["ovos-people-pipeline-plugin"]},
            "utterance_transformers": {"ovos-people-plugin": {"file": str(tmp_path / "people.json")}}}
    monkeypatch.setitem(Configuration(), "utterance_transformers", conf["utterance_transformers"])
    monkeypatch.setitem(Configuration(), "intents", conf["intents"])
    bus, sent = FakeBus(), []
    service = IntentService(bus, config=conf["intents"])
    bus.on("message", lambda m: sent.append(Message.deserialize(m)))

    def heard(text):
        sent.clear()
        service.handle_utterance(Message("recognizer_loop:utterance", {"utterances": [text], "lang": "en-US"},
                                         {"peer": KITCHEN, "source": KITCHEN, "destination": "skills",
                                          "people_listen": True, "session": {"session_id": "s1"}}))
        for _ in range(50):
            if any("handled" in m.msg_type for m in sent):
                break
            time.sleep(0.05)
        return [m.data for m in sent if m.msg_type in ("speak", "ovos.utterance.speak")]
    assert heard("hi, I'm Peter")[0]["expect_response"] is True
    assert heard("yes")[0]["expect_response"] is True
    said = heard("nine")[0]
    assert said["utterance"] == "Then I know. Hi Peter!" and said["expect_response"] is False
    assert heard("purple monkey dishwasher") == []


# ---- a school or a gym: somebody who looks after the place says yes first ---------------------

def test_waiting_for_a_yes(t):
    t.config["new_people"] = "approve"
    teacher = t.people.put("Ms Hansen", manages=True)
    say(t, "hi I'm Peter"), say(t, "yes")
    ctx = say(t, "nine")
    assert ctx[ANSWER] == "Then I know. Hi Peter! Somebody who looks after the place will say yes."
    q = peter(t)[0]
    assert q["waiting"] and (ctx["auth_level"], ctx["user_name"]) == (SAID, "Peter")
    # never surer than said, until somebody says yes
    ask(t, "vouch", {"device": "hive:7", "id": q["id"]})
    assert say(t, "teach me maths")["auth_level"] == SAID
    ask(t, "device.set", {"device": "hive:8", "id": q["id"]})
    assert say(t, "teach me maths", TABLET)["auth_level"] == NOBODY
    # not among those a satellite's screen can choose
    assert [p["name"] for p in ask(t, "here.get", peer=TABLET)["people"]] == ["Ms Hansen"]
    assert {p["name"] for p in ask(t, "get")["people"]} == {"Ms Hansen", "Peter"}               # the page has him
    assert not ask(t, "approve", {"id": q["id"]}, peer=KITCHEN)["ok"]                           # not from a satellite
    assert ask(t, "approve", {"id": q["id"]}) == {"ok": True}
    assert not peter(t)[0]["waiting"]
    assert say(t, "teach me maths")["auth_level"] == 5
    assert say(t, "teach me maths", TABLET)["auth_level"] == 3
    assert not ask(t, "approve", {"id": "nobody"})["ok"] and teacher


def test_nobody_said_yes_in_thirty_days(t):
    t.config["new_people"] = "approve"
    now = [1_800_000_000.0]
    t.people._wall = lambda: now[0]
    say(t, "hi I'm Peter"), say(t, "yes"), say(t, "skip")
    t.people.put("Emma")
    now[0] += 29 * 86400
    t._looked = None
    say(t, "hello")
    assert peter(t)
    now[0] += 2 * 86400
    t._looked = None
    t.sent.clear()
    say(t, "hello")
    assert not peter(t) and [q["name"] for q in t.people.all()] == ["Emma"]
    assert any(m.msg_type == "ovos.people.removed" for m in t.sent)                             # a verifier forgets him too


def test_in_a_house_with_approve_the_house_decides(both):
    house, phone, link = both
    house.config["new_people"] = "approve"
    phone.bus.on("ovos.people.house.add", link.ask)
    house.bus.on("ovos.people.house.add.response", link.answer)
    link.joined()
    say(phone, "hi I'm Peter", None), say(phone, "yes", None), say(phone, "nine", None)
    q = [x for x in house.people.all() if x["name"] == "Peter"][0]
    assert q["waiting"] and [x for x in phone.people.all() if x["name"] == "Peter"][0]["waiting"]
