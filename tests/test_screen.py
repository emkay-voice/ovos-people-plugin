"""Who it is, on the screen (screen.py): the badge, "Who is here?" and the three pictures."""
import json
import os

import pytest
from ovos_bus_client.message import Message
from ovos_utils.fakebus import FakeBus

from ovos_people_plugin import LOCALE, PeopleTransformer
from ovos_people_plugin.people import CONFIRMED, SAID, TRIES
from ovos_people_plugin.screen import FACES, PAGES, words

KITCHEN = "Emkay::7::kitchen::s1"
CAT = ["cat", "boat", "moon"]


@pytest.fixture
def t(tmp_path, monkeypatch):
    t = PeopleTransformer(config={"file": str(tmp_path / "people.json")})
    t.bind(FakeBus())
    monkeypatch.setattr(t.screen, "_default_lang", lambda: "en-US")
    t.sent = []
    t.bus.on("message", lambda m: t.sent.append(Message.deserialize(m)))
    return t


def tap(t, name, data=None, peer=None, lang="en-US"):
    t.sent.clear()
    ctx = {"session": {"session_id": "s1" if peer else "default", "lang": lang}}
    if peer:
        ctx.update(peer=peer, source=peer, destination="skills")
    t.bus.emit(Message(name, data or {}, ctx))
    return t.sent


def badge(sent):
    here = [m.data for m in sent if m.msg_type == "ovos.gui-web.badge"]
    there = [m.data["payload"]["data"] for m in sent if m.msg_type == "hive.send.downstream"]
    return (here + there or [None])[-1]


def page(sent):
    """(the page, its values, its message) of the last one shown."""
    values, shown = {}, None
    for m in sent:
        if m.msg_type == "gui.value.set":
            values.update(m.data)
        elif m.msg_type == "gui.page.show":
            shown = m
    return shown and (values["page"], values, shown)


def closed(sent):
    return any(m.msg_type == "mycroft.gui.screen.close" for m in sent)


def test_nothing_is_there_without_a_list_and_nobody_is_faint(t):
    assert badge(tap(t, "ovos.gui-web.badge.get", {"id": "people"})) == {"id": "people"}
    assert badge(tap(t, "ovos.gui-web.badge.get", {"id": "oven"})) is None
    assert not page(tap(t, "ovos.gui-web.badge.tap", {"id": "people"}))
    t.sent.clear()
    t.bus.emit(Message("ovos.people.set", {"name": "Emma", "picture": "cat"}))      # the badge comes by itself
    b = badge(t.sent)
    assert b["quiet"] and "label" not in b and b["title"] == "Who is here?"


def test_it_follows_who_is_here_by_voice_too(t):
    emma = t.people.put("Emma", picture="cat")
    tap(t, "ovos.gui-web.badge.get", {"id": "people"})
    t.sent.clear()
    t.transform(["it's Emma now"], {"lang": "en-US"})
    assert badge(t.sent) == {"id": "people", "icon": "🐱", "label": "Emma", "title": "Emma is here", "quiet": False}
    t.people.put(person=emma, picture="")
    t.bus.emit(Message("ovos.people.set", {"name": "Ali"}))
    assert badge(t.sent)["icon"] == "E"                                   # no picture: the first letter


def test_a_tap_asks_who_is_here_and_a_tap_there_only_says_it(t):
    emma = t.people.put("Emma", picture="cat")
    t.people.put("Emil")
    p, values, _ = page(tap(t, "ovos.gui-web.badge.tap", {"id": "people"}, lang="da-DK"))
    assert p["children"][0]["text"] == "Hvem er her?"
    assert [(x["name"], x["on"]) for x in values["people"]] == [("Emil", False), ("Emma", False), ("Alle", True)]
    assert closed(tap(t, f"{PAGES}.person", {"id": emma}))
    assert t.people.here("local")["level"] == SAID
    assert closed(tap(t, f"{PAGES}.person", {"id": ""})) and t.people.here("local")["id"] is None


def test_the_three_pictures(t):
    emma = t.people.put("Emma")
    t.people.set_pictures(emma, CAT)
    tap(t, "ovos.gui-web.badge.get", {"id": "people"})
    tap(t, f"{PAGES}.person", {"id": emma})
    assert "sure" in json.dumps(page(tap(t, "ovos.gui-web.badge.tap", {"id": "people"}))[0])
    for wrong in range(TRIES):
        p, values, _ = page(tap(t, f"{PAGES}.sure"))
        assert [x["name"] for x in values["pictures"]] == list(FACES)
        assert values["people"] == []
        for name in ("dog", "dog"):
            p = page(tap(t, f"{PAGES}.picture", {"name": name}))[0]
        assert p["children"][1]["text"] == "● ● ○" and "🐶" not in json.dumps(p)       # how many, not which
        p = page(tap(t, f"{PAGES}.picture", {"name": "dog"}))[0]
        assert p["children"][2]["text"] == words("en")["wait" if wrong == TRIES - 1 else "wrong"]
    t.people._wrong.clear()
    for name in CAT:
        sent = tap(t, f"{PAGES}.picture", {"name": name})
    assert closed(sent) and t.people.here("local")["level"] == CONFIRMED
    assert "sure" not in [b.get("event") for b in page(tap(t, "ovos.gui-web.badge.tap", {"id": "people"}))[0]["children"][-1]["children"]]
    tap(t, f"{PAGES}.picture", {"name": "cat"})                      # nobody asked
    assert t.people.here("local")["level"] == CONFIRMED


def test_a_skill_asks_and_not_now_is_an_answer(t):
    emma = t.people.put("Emma")

    def ask():
        return next(m.data for m in tap(t, "ovos.people.confirm.ask") if m.msg_type.endswith("ask.response"))
    assert not ask()["shown"]                                       # nobody is here
    t.people.arrive("local", emma)
    t.people.set_pictures(emma, CAT)
    assert not ask()["shown"]                                       # no screen has a badge
    tap(t, "ovos.gui-web.badge.get", {"id": "people"})
    assert ask() == {"ok": True, "shown": True, "level": SAID} and "Is it you, Emma?" in json.dumps(page(t.sent)[0])
    assert closed(tap(t, f"{PAGES}.close")) and t.people.here("local")["level"] == SAID
    assert not page(tap(t, f"{PAGES}.picture", {"name": "cat"}))


def test_a_satellite_has_its_own(t):
    emma = t.people.put("Emma", picture="cat")
    tap(t, "ovos.gui-web.badge.get", {"id": "people"})
    sent = tap(t, "ovos.gui-web.badge.get", {"id": "people"}, KITCHEN)
    assert [m.data["peer"] for m in sent if m.msg_type == "hive.send.downstream"] == [KITCHEN]
    assert not [m for m in sent if m.msg_type == "ovos.gui-web.badge"]            # not on the house's own screen
    _, _, shown = page(tap(t, "ovos.gui-web.badge.tap", {"id": "people"}, KITCHEN))
    assert shown.context["destination"] == KITCHEN and shown.context["session"]["session_id"] == "s1"
    sent = tap(t, f"{PAGES}.person", {"id": emma}, KITCHEN)
    assert badge(sent)["label"] == "Emma" and t.people.here("hive:7")["id"] == emma
    assert t.people.here("local")["id"] is None
    # what a message says about itself, and a name made to look like another device
    tap(t, f"{PAGES}.person", {"id": emma, "device": "local"}, "x::8::a::b::7::c")
    assert t.people.here("local")["id"] is None


def test_where_the_list_is_nobody_s_business(t):
    t.config["show_people"] = False
    t.people.put("Emma")
    p, values, _ = page(tap(t, "ovos.gui-web.badge.tap", {"id": "people"}))
    assert [x["name"] for x in values["people"]] == ["Everybody"] and "Say your name" in json.dumps(p)


def test_every_language_has_every_word():
    for lang in os.listdir(LOCALE):
        with open(os.path.join(LOCALE, lang, "screen.json"), encoding="utf-8") as f:
            t = json.load(f)
        assert t.keys() == words("en-US").keys() and all(t.values()), lang
        assert "{name}" in t["is_it_you"] and "{name}" in t["it_is"], lang
