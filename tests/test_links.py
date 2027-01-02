"""One person, several links: Emma here, person.emma in Home Assistant, and her phone."""
import time

import pytest
from ovos_bus_client.message import Message
from ovos_utils.fakebus import FakeBus

from ovos_people_plugin import PeopleTransformer
from ovos_people_plugin.people import NOBODY, SAID, People
from ovos_people_plugin.sources import SCANNER, named_in

KITCHEN = "Emkay::7::kitchen::s1"
HA_EMMA = "homeassistant:person.emma"
PHONE = "netscan:a4c3f0e1b2d9"


class World:
    """The home contract and the network scanner, as far as the people go."""
    def __init__(self, bus):
        self.people = [{"id": "person:emma", "name": "Emma", "home": True, "sources": [HA_EMMA]},
                       {"id": "person:emil", "name": "Emil", "home": False, "sources": ["homeassistant:person.emil", "homey:u1"]}]
        self.phones = [{"id": "a4c3f0e1b2d9", "name": "Emmas iPhone", "state": "home"},
                       {"id": "001122334455", "name": "iPad", "state": "away"}]
        self.home_on = self.scanner_on = True
        bus.on("ovos.home.get", lambda m: self.home_on and bus.emit(m.response({"ok": True, "people": self.people})))
        bus.on("ovos.netscan.presence.get", lambda m: self.scanner_on and bus.emit(m.response({"devices": self.phones})))


@pytest.fixture
def t(tmp_path):
    t = PeopleTransformer(config={"file": str(tmp_path / "people.json")})
    t.bind(FakeBus())
    t.sources.timeout = 0.3
    t.world = World(t.bus)
    t.sent = []
    t.bus.on("message", lambda m: t.sent.append(Message.deserialize(m)))
    return t


def ask(t, what, data=None, peer=None):
    t.sent.clear()
    t.bus.emit(Message(f"ovos.people.{what}", data or {}, {"peer": peer, "source": peer} if peer else {}))
    for _ in range(200):
        got = [m for m in t.sent if m.msg_type == f"ovos.people.{what}.response"]
        if got:
            return got[0].data
        time.sleep(0.01)
    raise AssertionError(f"no answer to {what}")


def heard(t, msg_type, data):
    t.sent.clear()
    t.bus.emit(Message(msg_type, data))
    time.sleep(0.2)
    return [(m.msg_type, m.data) for m in t.sent if m.msg_type in ("ovos.people.arrived", "ovos.people.left")]


def test_offered_never_added(t):
    known = ask(t, "known.get")["known"]
    assert [(k["name"], k["kind"], k["from"]) for k in known] == [
        ("Emil", "person", "homeassistant, homey"), ("Emma", "person", "homeassistant"),
        ("Emmas iPhone", "phone", "netscan"), ("iPad", "phone", "netscan")]
    assert all(k["same"] == "" for k in known)
    assert ask(t, "get")["people"] == []


def test_added_and_linked_in_one_go(t):
    emma = ask(t, "set", {"name": "Emma", "sources": [HA_EMMA]})["id"]
    assert ask(t, "get")["people"][0]["links"] == [HA_EMMA]
    known = {k["name"]: k for k in ask(t, "known.get")["known"]}
    assert "Emma" not in known
    assert known["Emmas iPhone"]["same"] == emma          # her name is in the phone's
    assert known["iPad"]["same"] == ""


def test_the_same_name_is_a_suggestion_and_somebody_says_yes(t):
    emma = ask(t, "set", {"name": "emma"})["id"]
    offer = next(k for k in ask(t, "known.get")["known"] if k["name"] == "Emma")
    assert offer["same"] == emma
    assert ask(t, "get")["people"][0]["links"] == []      # not by the name alone
    assert ask(t, "link", {"id": emma, "sources": offer["sources"]})["ok"]
    assert ask(t, "get")["people"][0]["links"] == [HA_EMMA]


def test_two_emmas_nothing_is_suggested(t):
    ask(t, "set", {"name": "Emma"})
    ask(t, "set", {"name": "Emma"})
    known = {k["name"]: k for k in ask(t, "known.get")["known"]}
    assert known["Emma"]["same"] == known["Emmas iPhone"]["same"] == ""


def test_somebody_with_a_person_linked_isn_t_suggested_for_another(t):
    emma = ask(t, "set", {"name": "Emma", "sources": ["hubitat:12"]})["id"]
    assert next(k for k in ask(t, "known.get")["known"] if k["name"] == "Emma")["same"] == ""
    assert ask(t, "link", {"id": emma, "sources": [PHONE]})["ok"]       # a phone as well is fine
    assert ask(t, "get")["people"][0]["links"] == ["hubitat:12", PHONE]


def test_a_source_is_one_person_s(t):
    emma = ask(t, "set", {"name": "Emma", "sources": [PHONE]})["id"]
    emil = ask(t, "set", {"name": "Emil"})["id"]
    assert ask(t, "link", {"id": emil, "sources": [PHONE]}) == {"ok": False, "error": "linked to somebody else"}
    assert ask(t, "set", {"name": "Emily", "sources": [PHONE]})["ok"] is False
    assert [p["name"] for p in ask(t, "get")["people"]] == ["Emma", "Emil"]
    assert ask(t, "link", {"id": emma, "sources": [PHONE]})["ok"]       # again: nothing changes


def test_no_thanks_and_unlink(t):
    assert ask(t, "known.ignore", {"sources": ["netscan:001122334455"]})["ok"]
    assert "iPad" not in [k["name"] for k in ask(t, "known.get")["known"]]
    emma = ask(t, "set", {"name": "Emma", "sources": [PHONE]})["id"]
    assert ask(t, "known.ignore", {"sources": [PHONE]})["ok"] is False
    assert ask(t, "unlink", {"id": emma, "source": PHONE})["ok"]
    assert "Emmas iPhone" not in [k["name"] for k in ask(t, "known.get")["known"]]      # not asked again
    assert ask(t, "unlink", {"id": emma, "source": PHONE})["ok"] is False
    assert ask(t, "link", {"id": emma, "sources": [PHONE]})["ok"]       # until somebody links it


def test_removed_and_not_offered_again_at_once(t):
    emma = ask(t, "set", {"name": "Emma", "sources": [HA_EMMA]})["id"]
    ask(t, "remove", {"id": emma})
    assert "Emma" not in [k["name"] for k in ask(t, "known.get")["known"]]


def test_sources_that_aren_t(t):
    emma = ask(t, "set", {"name": "Emma"})["id"]
    for bad in (None, [], "netscan:1", [""], ["no colon"], [42]):
        assert ask(t, "link", {"id": emma, "sources": bad})["ok"] is False
    assert ask(t, "link", {"id": "nobody", "sources": [PHONE]})["ok"] is False
    assert ask(t, "set", {"name": "Emil", "sources": "netscan:1"})["ok"] is False
    assert [p["name"] for p in ask(t, "get")["people"]] == ["Emma"]     # nobody added for nothing


def test_without_any_source_there_is_nothing_to_offer(t):
    t.world.home_on = t.world.scanner_on = False
    assert ask(t, "known.get") == {"ok": True, "known": []}
    t.world.home_on = True
    assert [k["kind"] for k in ask(t, "known.get")["known"]] == ["person", "person"]


def test_a_satellite_can_t(t):
    assert ask(t, "known.get", peer=KITCHEN)["ok"] is False
    assert ask(t, "link", {"id": "x", "sources": [PHONE]}, peer=KITCHEN)["ok"] is False
    assert ask(t, "home.get", {"id": "x"}, peer=KITCHEN)["ok"] is False


def test_links_aren_t_lent_or_shown_on_a_screen(t):
    emma = ask(t, "set", {"name": "Emma", "sources": [PHONE]})["id"]
    assert all("links" not in p for p in ask(t, "here.get", peer=KITCHEN)["people"])
    assert all("links" not in p for p in t.people.all())
    assert emma in t.people.data["people"]


def test_a_link_is_no_proof(t):
    emma = ask(t, "set", {"name": "Emma", "sources": [HA_EMMA, PHONE]})["id"]
    ctx = t.transform(["what time is it"], {"peer": KITCHEN, "source": KITCHEN})[1]
    assert ctx["auth_level"] == NOBODY and ctx["user_id"] is None
    heard(t, "ovos.presence.arrived", {"id": "a4c3f0e1b2d9", "name": "Emmas iPhone", "source": SCANNER})
    ctx = t.transform(["it's emma now"], {"peer": KITCHEN, "source": KITCHEN, "lang": "en-US"})[1]
    assert ctx["user_id"] == emma and ctx["auth_level"] == SAID


def test_is_emma_home(t):
    emma = ask(t, "set", {"name": "Emma", "sources": [HA_EMMA, PHONE]})["id"]
    assert ask(t, "home.get", {"id": emma}) == {"ok": True, "id": emma, "name": "Emma", "home": True,
                                                  "by": {HA_EMMA: True, PHONE: True}}
    t.world.people[0]["home"] = False
    assert ask(t, "home.get", {"id": emma})["home"] is True         # her phone is
    t.world.phones[0]["state"] = "away"
    assert ask(t, "home.get", {"id": emma})["home"] is False
    t.world.home_on, t.world.phones[0]["state"] = False, "unknown"
    t.sources.state.clear()
    assert ask(t, "home.get", {"id": emma})["home"] is None
    emil = ask(t, "set", {"name": "Emil"})["id"]
    assert ask(t, "home.get", {"id": emil}) == {"ok": True, "id": emil, "name": "Emil", "home": None, "by": {}}


def test_tell_me_when_emma_comes_home(t):
    emma = ask(t, "set", {"name": "Emma", "sources": [HA_EMMA, PHONE]})["id"]
    t.world.people[0]["home"], t.world.phones[0]["state"] = False, "away"
    ask(t, "home.get", {"id": emma})
    t._home_of[emma] = False
    phone = {"id": "a4c3f0e1b2d9", "name": "Emmas iPhone", "source": SCANNER}
    assert heard(t, "ovos.presence.arrived", phone) == [("ovos.people.arrived", {"id": emma, "name": "Emma"})]
    # Home Assistant says so too, later: she came home once
    event = {"type": "person.arrived", "data": {"person": "person:emma", "name": "Emma"}}
    assert heard(t, "ovos.home.event", event) == []
    # the phone goes flat: Home Assistant still knows she is home
    assert heard(t, "ovos.presence.left", phone) == []
    assert heard(t, "ovos.home.event", {**event, "type": "person.left"}) == [("ovos.people.left", {"id": emma, "name": "Emma"})]


def test_what_isn_t_ours_is_nobody(t):
    ask(t, "set", {"name": "Emma", "sources": [PHONE]})
    assert heard(t, "ovos.presence.arrived", {"id": "a4c3f0e1b2d9", "source": "somebody-else"}) == []
    assert heard(t, "ovos.presence.arrived", {"id": "001122334455", "source": SCANNER}) == []
    assert heard(t, "ovos.home.event", {"type": "person.arrived", "data": {"person": "person:nobody"}}) == []
    assert heard(t, "ovos.home.event", {"type": "light.on", "data": {}}) == []


def test_kept_in_the_file(tmp_path):
    p = People(str(tmp_path / "people.json"))
    emma = p.put("Emma")
    p.link(emma, [HA_EMMA])
    p.ignore(["hubitat:12"])
    again = People(p.path)
    assert again.all(links=True)[0]["links"] == [HA_EMMA] and again.data["not"] == ["hubitat:12"]
    assert again.linked(HA_EMMA) == emma and again.linked(PHONE) is None


@pytest.mark.parametrize("name, phone, yes", [
    ("Emma", "Emma's phone", True), ("Emma", "Emmas iPhone", True), ("Emma", "iPhone (Emma)", True),
    ("Emma", "EMMA-PIXEL", True), ("Emma K", "Emma K's Pixel", True), ("Emma", "Emmanuel's phone", False),
    ("Emma", "iPad", False), ("Emil", "Emma's phone", False), ("Anna", "Annas telefon", True), ("", "phone", False)])
def test_whose_phone(name, phone, yes):
    assert named_in(name, phone) is yes
