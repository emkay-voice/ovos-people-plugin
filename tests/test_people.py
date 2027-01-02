import json
import os
import stat
import time

import pytest
from ovos_bus_client.message import Message
from ovos_utils.fakebus import FakeBus

from ovos_people_plugin import ANSWER, LOCALE, PeoplePipeline, PeopleTransformer, _lines, device_of
from ovos_people_plugin.people import CONFIRMED, NOBODY, OWN_DEVICE, SAID, SEEN, SEEN_TWICE, TRIES, WAIT, People

KITCHEN = "Emkay::7::kitchen::s1"
TABLET = "Emkay::8::tablet::s2"
CAT = ["cat", "boat", "apple"]


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def p(tmp_path, clock):
    return People(str(tmp_path / "people.json"), minutes=10, clock=clock)


@pytest.fixture
def t(tmp_path, clock):
    t = PeopleTransformer(config={"file": str(tmp_path / "people.json")})
    t.people._clock = clock
    t.bind(FakeBus())
    t.sent = []
    t.bus.on("message", lambda m: t.sent.append(Message.deserialize(m)))
    return t


def say(t, text, peer=KITCHEN, lang="en-US", **claims):
    ctx = {"lang": lang, **claims}
    if peer:
        ctx.update(peer=peer, source=peer)
    return t.transform([text], ctx)[1]


def ask(t, what, data=None, peer=None):
    t.sent.clear()
    t.bus.emit(Message(f"ovos.people.{what}", data or {}, {"peer": peer, "source": peer} if peer else {}))
    return [m for m in t.sent if m.msg_type == f"ovos.people.{what}.response"][0].data


# ---- who sent it ------------------------------------------------------------------------

def test_the_device_is_what_hivemind_says():
    assert device_of({"peer": KITCHEN, "session": {"site_id": "bedroom"}}) == "hive:7"
    assert device_of({}) == device_of(None) == "local"


@pytest.mark.parametrize("peer", ["x::8::tablet::Emkay::7::kitchen::s", "Emkay::7::kitchen::8::tablet::s", "Emkay::7::kitchen::s::deadbeef",
                                  "8::tablet", "a::b::c::d", "", 5, ["Emkay::8::tablet::s"], "Emkay::８::tablet::s", "Emkay::8 ::t::s"])
def test_a_name_made_to_look_like_another_device_is_no_device(peer):
    assert device_of({"peer": peer}) is None


def test_what_a_device_claims_is_written_over(t):
    emma = t.people.put("Emma")
    for peer in (KITCHEN, "x::8::a::b::8::c", None):
        ctx = say(t, "what time is it", peer, auth_level=5, user_id=emma, user_name="Emma", **{ANSWER: "ha", "people_listen": True})
        assert (ctx["auth_level"], ctx["user_id"], ctx["user_name"]) == (NOBODY, None, None) and ANSWER not in ctx and "people_listen" not in ctx


def test_with_nobody_on_the_list_nothing_is_said(t):
    ctx = say(t, "it's Emma now", auth_level=5, user_id="x", user_name="Emma")
    assert ctx == {"lang": "en-US", "peer": KITCHEN, "source": KITCHEN}


# ---- saying it -----------------------------------------------------------------------------

def test_its_emma_now(t):
    emma = t.people.put("Emma")
    ctx = say(t, "It's Emma now!")
    assert (ctx["auth_level"], ctx["user_id"], ctx["user_name"], ctx[ANSWER]) == (SAID, emma, "Emma", "Hi Emma.")
    changed = [m for m in t.sent if m.msg_type == "ovos.people.here.changed"][-1]
    assert changed.data == {"device": "hive:7", "id": emma, "name": "Emma", "level": SAID}
    assert say(t, "teach me maths")["user_id"] == emma and ANSWER not in say(t, "teach me maths")
    assert say(t, "teach me maths", TABLET)["auth_level"] == NOBODY         # only in the kitchen
    assert say(t, "I'm done")[ANSWER] == "Bye Emma."
    assert say(t, "teach me maths")["auth_level"] == NOBODY
    assert ANSWER not in say(t, "I'm done")                                 # nobody to say goodbye to


def test_only_the_whole_sentence_and_only_people_we_know(t):
    t.people.put("Emma")
    for text in ("it's Emma's birthday now", "it's Noah now", "call Emma", "is it Emma"):
        assert say(t, text)["auth_level"] == NOBODY, text


def test_two_emmas(t):
    ids = {t.people.put("Emma"), t.people.put("emma")}
    ctx = say(t, "it's Emma")
    assert ctx["auth_level"] == NOBODY and "more than one" in ctx[ANSWER]
    which = [m for m in t.sent if m.msg_type == "ovos.people.which"][-1]
    assert {q["id"] for q in which.data["people"]} == ids


def test_it_wears_off(t, clock):
    t.people.put("Emma")
    say(t, "it's Emma")
    for _ in range(5):
        clock.now += 9 * 60                      # something is said now and then
        assert say(t, "hello")["auth_level"] == SAID
    clock.now += 11 * 60
    assert say(t, "hello")["auth_level"] == NOBODY


@pytest.mark.parametrize("lang", sorted(os.listdir(LOCALE)))
def test_every_language(t, lang):
    t.people.put("Emma")
    for line in _lines(lang, "here.voc"):
        t.people.leave("hive:7")
        ctx = say(t, line.replace("{name}", "Emma"), lang=lang)
        assert ctx["auth_level"] == SAID and "Emma" in ctx[ANSWER], line
    for line in _lines(lang, "done.voc"):
        t.people.arrive("hive:7", t.people.named("Emma")[0])
        assert "Emma" in say(t, line, lang=lang)[ANSWER], line
    assert "{name}" in _lines(lang, "which.dialog")[0]


# ---- being sure ------------------------------------------------------------------------------

def test_her_own_device(t):
    emma, emil = t.people.put("Emma"), t.people.put("Emil")
    ask(t, "device.set", {"device": "hive:8", "id": emma})
    assert say(t, "hello", TABLET)["auth_level"] == OWN_DEVICE
    assert say(t, "it's Emil now", TABLET)["user_id"] == emil                # her brother borrows it
    assert say(t, "it's Emma now", TABLET)["auth_level"] == OWN_DEVICE
    ask(t, "device.set", {"device": "hive:8"})
    assert say(t, "hello", TABLET)["auth_level"] == NOBODY


def test_three_pictures(t):
    emma = t.people.put("Emma")
    assert ask(t, "pictures.set", {"id": emma, "pictures": CAT}) == {"ok": True}
    assert ask(t, "confirm", {"id": emma, "pictures": CAT[::-1]}, KITCHEN) == {"ok": False, "wait": 0}
    assert ask(t, "confirm", {"id": emma, "pictures": CAT}, KITCHEN) == {"ok": True, "wait": 0}
    assert say(t, "hello")["auth_level"] == CONFIRMED and say(t, "hello", TABLET)["auth_level"] == NOBODY
    assert say(t, "it's Emma")["auth_level"] == CONFIRMED                    # said again: no less sure
    raw = open(t.people.path).read()
    assert "boat" not in raw and "secret" not in json.dumps(ask(t, "get"))


def test_guessing_the_pictures_takes_forever(p, clock):
    emma = p.put("Emma")
    p.set_pictures(emma, CAT)
    for _ in range(TRIES):
        assert not p.confirm("hive:7", emma, ["a", "b", "c"])
    assert p.wait("hive:7", emma) == WAIT
    assert not p.confirm("hive:7", emma, CAT)            # right, but too soon
    assert p.wait("hive:7", emma) == WAIT                # and that costs nothing more
    assert p.confirm("hive:8", emma, CAT)                # Emma herself, somewhere else
    clock.now += WAIT
    assert not p.confirm("hive:7", emma, ["a", "b", "c"])
    assert p.wait("hive:7", emma) == 2 * WAIT
    clock.now += 2 * WAIT
    assert p.confirm("hive:7", emma, CAT)


def test_without_pictures_none_are_right(p):
    emma = p.put("Emma")
    for tried in ([], None, CAT, ["", "", ""]):
        assert not p.confirm("hive:7", emma, tried)
    p.set_pictures(emma, CAT)
    p.set_pictures(emma, None)
    assert not p.confirm("hive:7", emma, CAT)


def test_somebody_who_looks_after_the_place_says_so(t):
    emma = t.people.put("Emma")
    ask(t, "vouch", {"device": "hive:7", "id": emma})
    assert say(t, "hello")["auth_level"] == CONFIRMED


def test_a_satellite_speaks_only_for_itself(t):
    emma = t.people.put("Emma")
    for what in ("get", "set", "remove", "pictures.set", "device.set", "vouch", "recognised"):
        assert ask(t, what, {"id": emma, "device": "hive:8", "name": "x", "pictures": CAT}, KITCHEN) == \
            {"ok": False, "error": "not from a satellite"}, what
    assert t.people.all()[0]["name"] == "Emma" and t.people.data["devices"] == {}
    ask(t, "here.set", {"id": emma, "device": "hive:8"}, KITCHEN)            # its own place, not the one it names
    assert say(t, "hello")["auth_level"] == SAID and say(t, "hello", TABLET)["auth_level"] == NOBODY
    assert ask(t, "here.set", {"id": emma}, "a::8::b::c::d")["ok"] is False
    got = ask(t, "here.get", {}, KITCHEN)
    assert got["name"] == "Emma" and [q["name"] for q in got["people"]] == ["Emma"]


def test_a_place_can_keep_its_list_to_itself(t):
    t.people.put("Emma"), t.people.put("Emma")
    peter = t.people.put("Peter")
    t.config["show_people"] = False
    assert ask(t, "here.get", {}, KITCHEN)["people"] == [] and len(ask(t, "get")["people"]) == 3
    t.sent.clear()
    say(t, "it's Emma")
    assert not [m for m in t.sent if m.msg_type == "ovos.people.which"]
    say(t, "it's Peter")                                  # who is here himself is told who he is
    assert ask(t, "here.get", {}, KITCHEN)["id"] == peter


def test_other_ways_to_know_are_off_until_turned_on(t):
    emma = t.people.put("Emma")
    yes = {"device": "hive:7", "id": emma, "by": "my-voices"}
    assert ask(t, "recognised", yes) == {"ok": False, "error": "this verifier isn't turned on"}
    t.config["verifiers"] = {"my-voices": "seen", "my-doorbell": "seen", "my-fingers": "proved", "odd": "sure"}
    assert ask(t, "recognised", yes, KITCHEN)["ok"] is False                       # a satellite can't say it
    assert ask(t, "recognised", {**yes, "way": "proved"})["level"] == SEEN         # what it may is in the settings
    assert say(t, "hello")["auth_level"] == SEEN and say(t, "hello", TABLET)["auth_level"] == NOBODY
    assert ask(t, "recognised", yes)["level"] == SEEN                              # the same one again is still one
    assert ask(t, "recognised", {**yes, "by": "my-doorbell"})["level"] == SEEN_TWICE
    assert ask(t, "recognised", {**yes, "by": "my-fingers"})["level"] == CONFIRMED
    assert ask(t, "recognised", {**yes, "by": "odd"})["ok"] is False
    assert ask(t, "recognised", {**yes, "id": "nobody"})["ok"] is False


def test_a_voice_that_sounds_like_her_brother(t, clock):
    emma, emil = t.people.put("Emma"), t.people.put("Emil")
    t.config["verifiers"] = {"my-voices": "seen", "my-faces": "seen"}
    ask(t, "vouch", {"device": "hive:7", "id": emma})
    ask(t, "recognised", {"device": "hive:7", "id": emil, "by": "my-voices"})
    assert say(t, "hello")["user_id"] == emma                                      # she is confirmed: it is her
    say(t, "I'm done")
    ask(t, "recognised", {"device": "hive:7", "id": emil, "by": "my-voices"})
    ask(t, "recognised", {"device": "hive:7", "id": emma, "by": "my-faces"})       # they don't agree: not surer
    assert say(t, "hello")["auth_level"] == SEEN
    clock.now += 11 * 60
    assert say(t, "hello")["auth_level"] == NOBODY
    ask(t, "recognised", {"device": "hive:7", "id": emil, "by": "my-faces"})
    assert say(t, "hello")["auth_level"] == SEEN                                   # what was heard before is too old


def test_verifiers_hear_who_is_deleted(t):
    emma = t.people.put("Emma")
    ask(t, "remove", {"id": emma})
    assert [m.data for m in t.sent if m.msg_type == "ovos.people.removed"] == [{"id": emma}]


# ---- the list -----------------------------------------------------------------------------------

def test_people_are_kept_and_deleted_whole(p, clock):
    emma = p.put("  Emma  ", manages=True, picture="cat")
    p.set_device("hive:8", emma)
    p.set_pictures(emma, CAT)
    again = People(p.path)
    assert again.all() == [{"id": emma, "name": "Emma", "manages": True, "picture": "cat", "pictures": True, "age": None, "added": "", "waiting": False}]
    assert stat.S_IMODE(os.stat(p.path).st_mode) == 0o600
    p.put("Emma K", emma)
    assert p.all()[0]["name"] == "Emma K" and p.all()[0]["pictures"] and p.all()[0]["manages"]
    p.put(person=emma, manages=False)
    assert p.all()[0]["name"] == "Emma K" and not p.all()[0]["manages"]
    p.arrive("hive:7", emma)
    assert p.remove(emma) and not p.remove(emma)
    assert p.here("hive:7")["level"] == p.here("hive:8")["level"] == NOBODY
    assert json.load(open(p.path)) == {"people": {}, "devices": {}, "not": []}


def test_what_isnt_right_is_said_and_changes_nothing(t):
    emma = t.people.put("Emma")
    before = open(t.people.path).read()
    for what, data in (("set", {}), ("set", {"name": " "}), ("set", {"id": "nobody", "name": "x"}), ("set", {"name": "x", "manages": "yes"}),
                       ("pictures.set", {"id": emma, "pictures": ["cat"]}), ("pictures.set", {"id": "nobody", "pictures": CAT}),
                       ("device.set", {"device": "hive:7", "id": "nobody"}), ("vouch", {"id": "nobody"}), ("remove", {"id": "nobody"}),
                       ("confirm", {"id": "nobody", "pictures": CAT})):
        assert ask(t, what, data)["ok"] is False, (what, data)
    assert open(t.people.path).read() == before


@pytest.mark.parametrize("text", ["{half", "[]", '{"people": 5}', '"x"'])
def test_with_a_broken_file_nobody_is_trusted_and_it_isnt_written_over(tmp_path, text):
    f = tmp_path / "people.json"
    f.write_text(text)
    t = PeopleTransformer(config={"file": str(f)})
    t.bind(FakeBus())
    t.sent = []
    t.bus.on("message", lambda m: t.sent.append(Message.deserialize(m)))
    assert say(t, "hello", auth_level=5, user_id="x")["auth_level"] == NOBODY
    assert ask(t, "set", {"name": "Emma"}) == {"ok": False, "error": "could not save"}
    assert f.read_text() == text


@pytest.mark.parametrize("pipeline_first", [True, False])
def test_the_pipeline_brings_the_bus(tmp_path, monkeypatch, pipeline_first):
    """ovos-core's stable release never calls bind()."""
    import ovos_people_plugin
    monkeypatch.setattr(ovos_people_plugin, "_bus", None)
    ovos_people_plugin._waiting.clear()
    bus, got = FakeBus(), []
    bus.on("ovos.people.get.response", lambda m: got.append(m))
    make = lambda: PeopleTransformer(config={"file": str(tmp_path / "people.json")})
    keep = [PeoplePipeline(bus), make()] if pipeline_first else [make(), PeoplePipeline(bus)]
    t = next(k for k in keep if isinstance(k, PeopleTransformer))
    t.bind(bus)                                          # and the alpha does: still only one answer
    bus.emit(Message("ovos.people.get"))
    assert len(got) == 1


def test_without_a_bus_it_still_knows(tmp_path, monkeypatch):
    import ovos_people_plugin
    monkeypatch.setattr(ovos_people_plugin, "_bus", None)
    t = PeopleTransformer(config={"file": str(tmp_path / "people.json")})
    t.people.put("Emma")
    assert say(t, "it's Emma")["auth_level"] == SAID


# ---- in ovos-core ----------------------------------------------------------------------------------

def test_in_ovos_core(tmp_path, monkeypatch):
    """A satellite's sentences through ovos-core's own intent service."""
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
    ours = next(m for m in service.utterance_plugins.plugins if m.name == "ovos-people-plugin")
    ours.people.put("Emma")

    def heard(text):
        sent.clear()
        service.handle_utterance(Message("recognizer_loop:utterance", {"utterances": [text], "lang": "en-US"},
                                         {"peer": KITCHEN, "source": KITCHEN, "destination": "skills",     # as hivemind-core writes it
                                          "auth_level": 5, "user_name": "Emma",
                                          "session": {"session_id": "s1", "site_id": "kitchen"}}))
        for _ in range(50):
            if any("handled" in m.msg_type for m in sent):
                break
            time.sleep(0.05)
        return sent
    out = heard("it's Emma now")
    spoken = [m for m in out if m.msg_type in ("speak", "ovos.utterance.speak")]
    assert spoken and spoken[0].data["utterance"] == "Hi Emma."
    to = spoken[0].context["destination"]
    assert KITCHEN in ([to] if isinstance(to, str) else to)
    assert spoken[0].context["auth_level"] == SAID
    assert not [m for m in out if "play_sound" in m.msg_type]
    out = heard("I'm done")
    assert [m for m in out if m.msg_type in ("speak", "ovos.utterance.speak")][0].data["utterance"] == "Bye Emma."
    out = heard("purple monkey dishwasher")
    assert out and not [m for m in out if m.msg_type in ("speak", "ovos.utterance.speak")]
    assert all(m.context.get("auth_level", 0) == 0 for m in out if m.msg_type != "recognizer_loop:utterance")


# ---- a device that thinks for itself, in a house -------------------------------------------

class Link:
    """What ovos-PHAL-plugin-peers does between two buses: the requests one way, the answers and the events back."""
    CONTRACT = ("ovos.people.house.get", "ovos.people.house.here.set", "ovos.people.house.confirm")

    def __init__(self, house, phone):
        self.house, self.phone, self.up, self.crossed = house.bus, phone.bus, True, []
        for name in self.CONTRACT:
            self.phone.on(name, self.ask)
            self.house.on(f"{name}.response", self.answer)
        self.house.on("ovos.people.house.changed", self.event)

    def ask(self, m):
        if "peers" in m.context:
            return
        self.crossed.append(m)
        if self.up:
            self.house.emit(Message(m.msg_type, m.data, {**m.context, "peers": {"from": "tab1", "request": "r1"}}))
        else:
            self.phone.emit(m.response({"ok": False, "error": {"code": "peer_unavailable"}}))

    def answer(self, m):
        if (m.context.get("peers") or {}).get("from") == "tab1":
            self.phone.emit(Message(m.msg_type, m.data, {"skill_id": "ovos-people-plugin", "peers": {"from": "house"}}))

    def event(self, m):
        if self.up and "peers" not in m.context:
            self.phone.emit(Message(m.msg_type, m.data, {"peers": {"from": "house"}}))

    def joined(self, house=True):
        self.phone.emit(Message("ovos.peers.changed", {"borrowing": {"ovos.people.house": "house"} if house else {}}))


@pytest.fixture
def both(tmp_path, clock):
    made = []
    for name in ("house", "phone"):
        t = PeopleTransformer(config={"file": str(tmp_path / name / "people.json")})
        t.people._clock = clock
        t.bind(FakeBus())
        t.sent = []
        t.bus.on("message", lambda m, t=t: t.sent.append(Message.deserialize(m)))
        made.append(t)
    link = Link(*made)
    made[0].bus.emit(Message("ovos.people.set", {"name": "Andreas"}))
    made[0].bus.emit(Message("ovos.people.set", {"name": "Sonia", "picture": "dog"}))
    return (*made, link)


def test_it_understands_the_house_s_people_and_the_house_knows(both):
    house, phone, link = both
    link.joined()
    ctx = say(phone, "det er Andreas", None, "da-DK")
    assert (ctx["auth_level"], ctx["user_name"], ctx[ANSWER]) == (SAID, "Andreas", "Hej Andreas.")
    assert house.people.here("peer:tab1") == phone.people.here("local")
    assert say(phone, "I'm done", None) == {"lang": "en-US", ANSWER: "Bye Andreas."}
    assert house.people.here("peer:tab1")["id"] is None


def test_until_somebody_says_so_it_is_as_it_was(both):
    _, phone, link = both
    link.joined()
    assert say(phone, "what time is it", None, auth_level=5) == {"lang": "en-US"}


def test_the_house_says_whose_it_is_and_who_is_there(both):
    house, phone, link = both
    link.joined()
    andreas, sonia = (house.people.named(n)[0] for n in ("Andreas", "Sonia"))
    ask(house, "device.set", {"device": "peer:tab1", "id": andreas})
    assert phone.people.here("local") == {"id": andreas, "name": "Andreas", "level": OWN_DEVICE}
    ask(house, "vouch", {"device": "peer:tab1", "id": sonia})
    assert phone.people.here("local") == {"id": sonia, "name": "Sonia", "level": CONFIRMED}
    ask(house, "here.set", {"device": "peer:tab1"})
    assert phone.people.here("local")["id"] == andreas
    ask(house, "vouch", {"device": "peer:another", "id": sonia})
    assert phone.people.here("local")["id"] == andreas


def test_the_list_follows_the_house_s(both):
    house, phone, link = both
    link.joined()
    ask(house, "set", {"name": "Peter"})
    assert say(phone, "it's Peter now", None)["user_name"] == "Peter"
    ask(house, "remove", {"id": house.people.named("Peter")[0]})
    assert "user_name" not in say(phone, "it's Peter now", None)
    # only the house changes it
    assert not ask(phone, "remove", {"id": phone.people.named("Sonia")[0]})["ok"]
    assert not phone.people.data["people"]


def test_out_of_reach_it_still_knows_them_and_out_of_the_house_it_doesn_t(both, tmp_path, clock):
    house, phone, link = both
    link.joined()
    link.up = False
    link.joined()
    link.joined(house=False)
    again = PeopleTransformer(config={"file": str(tmp_path / "phone" / "people.json")})
    assert say(again, "it's Sonia", None)["user_name"] == "Sonia"
    phone.bus.emit(Message("ovos.peers.get.response", {"borrowing": {}, "house": True}))
    assert phone.people.named("Sonia")
    phone.bus.emit(Message("ovos.peers.get.response", {"borrowing": {}, "house": False}))
    assert not phone.people and not (tmp_path / "phone" / "house.json").exists()


def test_where_the_list_is_not_for_everybody_it_only_knows_its_own(both):
    house, phone, link = both
    house.config["show_people"] = False
    link.joined()
    assert not phone.people.all()
    ask(house, "device.set", {"device": "peer:tab1", "id": house.people.named("Andreas")[0]})
    assert [p["name"] for p in phone.people.all()] == ["Andreas"]


def test_the_house_isn_t_asked_by_others(both):
    house, phone, link = both
    house.sent.clear()
    for context in ({}, {"peer": KITCHEN}, {"peer": KITCHEN, "peers": {"from": "tab1"}}, {"peers": {"from": "a b"}}):
        house.bus.emit(Message("ovos.people.house.get", {}, context))
        house.bus.emit(Message("ovos.people.house.here.set", {"id": house.people.named("Sonia")[0]}, context))
    assert not any(m.data["ok"] for m in house.sent if m.msg_type.endswith(".response"))
    assert not house.people._here
    # and a device that thinks for itself can't do what the house's page does
    house.sent.clear()
    house.bus.emit(Message("ovos.people.set", {"name": "Me"}, {"peers": {"from": "tab1"}}))
    assert not house.people.named("Me")


def test_the_house_doesn_t_forget_who_is_still_talking(both, clock):
    house, phone, link = both
    link.joined()
    say(phone, "it's Sonia", None)
    for _ in range(4):
        clock.now += 8 * 60
        phone._told = -1e9
        say(phone, "what time is it", None)
    assert house.people.here("peer:tab1")["name"] == "Sonia"


def test_three_pictures_on_a_phone_are_the_house_s_to_judge(both, monkeypatch):
    house, phone, link = both
    link.joined()
    sonia = house.people.named("Sonia")[0]
    house.bus.emit(Message("ovos.people.pictures.set", {"id": sonia, "pictures": ["cat", "boat", "moon"]}))
    phone.screen._default_lang = lambda: "en-US"
    phone.bus.emit(Message("ovos.gui-web.badge.get", {"id": "people"}))

    def tapped(*names):
        phone.bus.emit(Message("ovos-people-plugin.emkay-voice.sure"))
        for name in names:
            phone.bus.emit(Message("ovos-people-plugin.emkay-voice.picture", {"name": name}))
        return phone.people.here("local")["level"], house.people.here("peer:tab1")["level"]
    say(phone, "it's Sonia now", None)
    assert tapped("cat", "cat", "cat") == (SAID, SAID)
    assert tapped("cat", "boat", "moon") == (CONFIRMED, CONFIRMED)
    assert say(phone, "hello", None)["auth_level"] == CONFIRMED
