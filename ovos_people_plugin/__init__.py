"""Who is talking to OpenVoiceOS, and how sure we are.

``PeopleTransformer`` runs in ovos-core on every sentence, before any skill gets it,
and writes three things in the message's context – over whatever the sender wrote
there itself:

    auth_level   0 nobody, 2 said a name, 3 their own device, 5 confirmed
    user_id      the person's id here, or None
    user_name    the person's name, or None

With nobody on the list it takes the three away and does nothing else.

``PeoplePipeline`` answers "it's Emma now" and "I'm done", so no skill has to
understand them.

"Hi, I'm Peter", when there is no Peter, is a short talk: shall I remember you, and
how old are you. "No", and Peter is a guest, forgotten when he is done. Only sentences
that are clearly a name count (``intro.voc``), and ``new_people`` can turn it off.

A device that thinks for itself, and is part of a house, has the house's people too:
it borrows them through ovos-PHAL-plugin-peers (``ovos.people.house.…``), and hears
"it's Emma now" by itself. The house is told who is there.

The same person can be somewhere else too: a person in Home Assistant, Homey or
Hubitat, a phone the network scanner follows (``sources.py``). They are offered, and
linked when somebody says yes – never by the name alone. Then "is Emma home?" is about
the same Emma everywhere. A link never makes us surer of who is talking.
"""
import os
import re
import threading
import time
import weakref
from os.path import dirname, isfile, join
from typing import List, Optional, Tuple

from ovos_bus_client.message import Message
from ovos_plugin_manager.templates.pipeline import IntentHandlerMatch, PipelinePlugin
from ovos_plugin_manager.templates.transformers import UtteranceTransformer
from ovos_utils.log import LOG

from .people import CONFIRMED, LOCAL, OLDEST, SAID, People, _same, _sources, this_year
from .sources import PHONE, Sources, named_in

NAME = "ovos-people-plugin"
LOCALE = join(dirname(__file__), "locale")
KEYS = ("auth_level", "user_id", "user_name")
#: what PeoplePipeline has to say, from the transformer
ANSWER = "people_answer"
#: and whether it is a question, so the device listens for the answer
LISTEN = "people_listen"
#: seconds to answer "Shall I remember you?" or "How old are you?"
MEETING = 60
#: what crosses between a house and a device that thinks for itself
HOUSE = "ovos.people.house"


# ovos-core's alpha gives a transformer the bus, its stable release doesn't. A
# pipeline plugin always gets it, so ours hands it over, whichever is loaded first.
_waiting = weakref.WeakSet()
_bus = None


def device_of(context: Optional[dict]) -> Optional[str]:
    """The device a message came from, by what hivemind-core wrote on it – never by
    what the device says about itself (its ``site_id`` is its own choice).

    hivemind-core sets ``peer`` on everything a satellite sends:
    ``<user agent>::<client id>::<client name>::<session id>``. The first and the last
    are the satellite's own words, so one with "::" in them could look like another
    device: only exactly four parts is a device we know. None is one we don't.

    One that thinks for itself comes through ovos-PHAL-plugin-peers, which writes who
    it was in ``peers`` – unless the message came through HiveMind, where it can only
    be the satellite's own words."""
    peer = (context or {}).get("peer")
    if peer is None:
        peers = (context or {}).get("peers")
        if peers is None:
            return LOCAL
        other = peers.get("from") if isinstance(peers, dict) else None
        return f"peer:{other}" if isinstance(other, str) and re.fullmatch(r"[\w-]{1,64}", other) else None
    parts = peer.split("::") if isinstance(peer, str) else []
    return f"hive:{int(parts[1])}" if len(parts) == 4 and re.fullmatch(r"[0-9]{1,9}", parts[1]) else None


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^\w']+", " ", (text or "").casefold().replace("’", "'")).split())


_SLOT = "zqxnamezqx"
_WORD = r"[^\W\d_][\w']*"


def introduced(utterances: List[str], lang: Optional[str]) -> Optional[str]:
    """The name in "my name is Peter" or "Hi, I'm Peter" – only sentences that are clearly a name,
    so there will be no Hungry on the list. One or two words, none of them in ``notname.voc``."""
    lines = _lines(lang, "intro.voc")
    if not lines:
        return None
    nope = {_plain(w) for w in _lines(lang, "notname.voc")}
    for line in lines:
        pattern = re.escape(_plain(line.replace("{name}", _SLOT))).replace(_SLOT, f"({_WORD}(?: {_WORD})?)")
        for u in utterances or ():
            found = re.fullmatch(pattern, _plain(u))
            if found:
                words = found.group(1).split()
                if all(w not in nope and len(w) > 1 for w in words) and len(found.group(1)) <= 30:
                    return " ".join(w.title() for w in words)
    return None


def _answered(utterances: List[str], lang: Optional[str], voc: str) -> bool:
    """The whole sentence is one of the lines, or begins with one of its single words: "yes please remember me"."""
    lines = {_plain(x) for x in _lines(lang, voc)}
    for u in utterances or ():
        said = _plain(u)
        if said in lines or (said.split() or [""])[0] in {x for x in lines if " " not in x}:
            return True
    return False


def _age(utterances: List[str], lang: Optional[str]):
    """How old, from "nine", "I'm 9" or "ni år". None: no number. False: one that can't be an age."""
    try:
        from ovos_number_parser import extract_number
    except ImportError:                     # comes with ovos-workshop, but just in case
        extract_number = None
    for u in utterances or ():
        n = extract_number(u, lang=lang or "en-US") if extract_number else None
        if n is None or n is False:
            digits = re.search(r"\d+", u or "")
            n = int(digits.group()) if digits else None
        if isinstance(n, (int, float)) and not isinstance(n, bool):
            return int(n) if 1 <= n <= OLDEST else False
    return None


def folder_of(lang: Optional[str]) -> str:
    """The texts' folder for a language, or for one close to it."""
    lang = (lang or "en-US").lower()
    folders = {d.lower(): d for d in sorted(os.listdir(LOCALE))}
    return folders.get(lang) or next((d for low, d in folders.items() if low.split("-")[0] == lang.split("-")[0]), "en-US")


def _lines(lang: Optional[str], name: str) -> List[str]:
    path = join(LOCALE, folder_of(lang), name)
    if not isfile(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]


class PeopleTransformer(UtteranceTransformer):
    def __init__(self, name=NAME, priority=5, config=None):
        super().__init__(name, priority, config)
        self.people = People(self.config.get("file") or None, float(self.config.get("minutes", 10)))
        if self.people.broken:
            LOG.error(f"{self.name}: nobody is known, {self.people.path} can't be read: {self.people.broken}")
        self._house_device = None       # what the house calls this device
        self._follow = False            # the house said who is here: do as it says
        self._told = 0
        self.screen = None              # who it is, on the screen (screen.py)
        self._house_asked = None        # what to do with the house's answer about three pictures
        self._meeting = {}              # device -> {"name", "step": "remember" | "age", "lang", "tries", "timer"}
        self._looked = None             # when those who waited too long were last forgotten
        self.sources = None             # where else the people are (sources.py)
        self._home_of = {}              # person id -> home, away or not known, as last said
        _waiting.add(self)
        if _bus is not None and _bus() is not None:
            self.bind(_bus())

    def bind(self, bus=None):
        if self.bus is not None and bus in (None, self.bus):
            return
        super().bind(bus)
        _waiting.discard(self)
        for name, handler in (("get", self.handle_get), ("set", self.handle_set), ("remove", self.handle_remove),
                              ("pictures.set", self.handle_pictures), ("device.set", self.handle_device),
                              ("vouch", self.handle_vouch), ("here.get", self.handle_here),
                              ("here.set", self.handle_here_set), ("confirm", self.handle_confirm),
                              ("recognised", self.handle_recognised), ("approve", self.handle_approve),
                              ("known.get", self.handle_known), ("link", self.handle_link),
                              ("unlink", self.handle_unlink), ("known.ignore", self.handle_ignore),
                              ("home.get", self.handle_home)):
            self.bus.on(f"ovos.people.{name}", handler)
        self.sources = Sources(self.bus, self.name)
        for name in ("ovos.presence.arrived", "ovos.presence.left", "ovos.home.event"):
            self.bus.on(name, self.handle_moved)
        for name, handler in ((f"{HOUSE}.get", self.handle_house_get), (f"{HOUSE}.here.set", self.handle_house_here_set),
                              (f"{HOUSE}.get.response", self.handle_house), (f"{HOUSE}.changed", self.handle_house_changed),
                              (f"{HOUSE}.confirm", self.handle_house_confirm), (f"{HOUSE}.add", self.handle_house_add),
                              (f"{HOUSE}.confirm.response", self.handle_house_confirmed),
                              ("ovos.peers.changed", self.handle_peers), ("ovos.peers.get.response", self.handle_peers)):
            self.bus.on(name, handler)
        self.bus.emit(Message("ovos.peers.get", {}, {"skill_id": self.name}))     # in a house already?
        try:
            from .screen import Screen
            self.screen = Screen(self)
        except Exception as e:  # noqa: BLE001 - who it is can be said without a screen
            LOG.warning(f"{self.name}: nothing on the screen: {e}")

    # ---- every sentence ----------------------------------------------------------
    def transform(self, utterances: List[str], context: dict = None) -> Tuple[List[str], dict]:
        context = context if context is not None else {}
        for key in (*KEYS, ANSWER, LISTEN):  # whatever the sender says about itself
            context.pop(key, None)
        device = device_of(context)
        if not self.people and not self._may_meet(device):
            return utterances, context
        # first unsure, then who it is: if anything goes wrong here, nobody is confirmed
        context.update(auth_level=0, user_id=None, user_name=None)
        answer = self._hear(utterances, device, context.get("lang")) if device else None
        if answer:
            context[ANSWER], listen = answer if isinstance(answer, tuple) else (answer, False)
            if listen:
                context[LISTEN] = True
        if not self.people:                 # nobody yet, and nobody was added
            for key in KEYS:
                context.pop(key, None)
            return utterances, context
        who = self.people.here(device, heard=True)
        if not who["id"] and not self.people.data["people"] and not self.people.broken:
            # the list is the house's, and this may well be somebody's own phone: until
            # somebody says who they are, it is as it was before
            for key in KEYS:
                context.pop(key, None)
            return utterances, context
        if self._looked is None or time.monotonic() - self._looked > 3600:
            self._looked = time.monotonic()
            self._forget_waiting()
        if self.people.borrowed(who["id"]) and time.monotonic() - self._told > self.people.minutes * 30:
            self._tell_house(who["id"])          # still here: the house forgets too
        context.update(auth_level=who["level"], user_id=who["id"], user_name=who["name"])
        return utterances, context

    def _hear(self, utterances: List[str], device: str, lang: Optional[str]):
        """"It's Emma now", "Hi, I'm Peter", "I'm done" – what to answer, or None when it was something else.
        A question is (what to say, True)."""
        if device in self._meeting:
            answer = self._meet(utterances, device, lang)
            if answer:
                return answer
        said = {_plain(u) for u in utterances or ()}
        everybody = self.people.all() + self.people.guests()
        for line in _lines(lang, "here.voc"):
            for p in everybody:
                if _plain(line.replace("{name}", p["name"])) in said:
                    return self._hello(device, p["name"], lang)
        name = introduced(utterances, lang)
        if name and self.people.named(name):
            return self._hello(device, name, lang)
        if name and self._may_meet(device):
            if not self.people.may_add(device):
                return self._line(lang, "later", name)
            self._start(device, name, lang)
            return self._line(lang, "meet", name), True
        if any(_plain(line) in said for line in _lines(lang, "done.voc")):
            name = self.people.here(device)["name"]
            if self.people.leave(device):
                self._changed(device)
                return self._line(lang, "bye", name)
        return None

    def _hello(self, device: str, name: str, lang: Optional[str]) -> str:
        ids = self.people.named(name)
        if len(ids) > 1:                     # two Emmas: a screen can ask which one
            if self.config.get("show_people", True):
                self._tell("ovos.people.which", device, {"people": [q for q in self.people.all() if q["id"] in ids]})
            return self._line(lang, "which", name)
        self.people.arrive(device, ids[0], SAID)
        self._changed(device)
        return self._line(lang, "hello", self.people.name(ids[0]))

    @staticmethod
    def _line(lang: Optional[str], key: str, name: Optional[str]) -> str:
        return _lines(lang, f"{key}.dialog")[0].replace("{name}", name or "")

    # ---- "Hi, I'm Peter" ---------------------------------------------------------------
    def _may_meet(self, device: Optional[str]) -> bool:
        """New people may be met here: not turned off, and a device we know."""
        return bool(device) and self.config.get("new_people", "ask") != "off" and not self.people.broken

    def _start(self, device: str, name: str, lang: Optional[str]):
        self._end(device)
        timer = threading.Timer(MEETING, self._timed_out, (device,))
        timer.daemon = True
        self._meeting[device] = {"name": name, "step": "remember", "lang": lang, "tries": 0, "timer": timer}
        timer.start()

    def _end(self, device: str) -> Optional[dict]:
        meeting = self._meeting.pop(device, None)
        if meeting:
            meeting["timer"].cancel()
        return meeting

    def _timed_out(self, device: str):
        """No answer. After "yes" Peter is remembered, without an age."""
        meeting = self._end(device)
        if meeting and meeting["step"] == "age":
            self._remember(device, meeting["name"], None)

    def _meet(self, utterances: List[str], device: str, lang: Optional[str]):
        """The answer to "Shall I remember you?" or "How old are you?". None: something else was said,
        and the sentence goes on to the skills."""
        meeting = self._meeting[device]
        name = meeting["name"]
        if meeting["step"] == "remember":
            rest = [u.split(None, 1)[1] for u in utterances or () if len(_plain(u).split()) > 1]
            other = introduced(utterances, lang) or introduced(rest, lang)
            if other and other != name:          # "no, my name is Petra": it was heard wrong
                self._end(device)
                self._start(device, other, lang)
                return self._line(lang, "meet", other), True
            if _answered(utterances, lang, "yes.voc"):
                if self.config.get("ask_age", True):
                    meeting["step"] = "age"
                    return self._line(lang, "age", name), True
                self._end(device)
                self._remember(device, name, None)
                return self._line(lang, self._known_line(), name)
            self._end(device)
            if _answered(utterances, lang, "no.voc"):
                self.people.guest(device, name)
                self._changed(device)
                return self._line(lang, "guest", name)
            return None
        age = None if _answered(utterances, lang, "skip.voc") else _age(utterances, lang)
        if age is False and not meeting["tries"]:
            meeting["tries"] += 1
            return self._line(lang, "age_again", name), True
        self._end(device)
        self._remember(device, name, this_year() - age if age else None)
        if age is None and not _answered(utterances, lang, "skip.voc"):
            return None                          # something else: remembered without an age
        return self._line(lang, self._known_line(), name)

    def _known_line(self) -> str:
        """"Then I know", and where somebody who looks after the place says yes first, that they will."""
        return "waiting" if self.config.get("new_people", "ask") == "approve" and self.people.house is None else "known"

    def _forget_waiting(self):
        try:
            gone = self.people.forget_waiting()
        except OSError as e:
            LOG.error(f"{self.name}: could not save: {e}")
            return
        for person in gone:
            self.bus.emit(Message("ovos.people.removed", {"id": person}, {"skill_id": self.name}))
        if gone:
            self._list_changed()

    def _remember(self, device: str, name: str, born: Optional[int]):
        """Peter is on the list. A device that thinks for itself asks the house, whose list it is."""
        if device == LOCAL and self.people.house is not None:
            if self.bus is not None:
                self.bus.emit(Message(f"{HOUSE}.add", {"name": name, "born": born}, {"skill_id": self.name}))
            return
        try:
            self.people.add_self(device, name, born, self.config.get("new_people") == "approve")
        except (OSError, ValueError) as e:
            LOG.error(f"{self.name}: {name} could not be remembered: {e}")
            return
        self._changed(device)
        self._list_changed()

    # ---- the bus -------------------------------------------------------------------
    def _tell(self, msg_type: str, device: str, data: dict):
        if self.bus is not None:
            self.bus.emit(Message(msg_type, {"device": device, **data}, {"skill_id": self.name}))

    def _changed(self, device: str):
        """Somebody else is at a device. If it thinks for itself, it is told to look."""
        self._here_changed(device)
        if device.startswith("peer:"):
            self._tell(f"{HOUSE}.changed", device, {})
        elif device == LOCAL and self.people.house is not None:
            here = self.people.here(device)
            self._tell_house(here["id"] if self.people.borrowed(here["id"]) else None)

    def _here_changed(self, device: str):
        self._tell("ovos.people.here.changed", device, self.people.here(device))
        if self.screen:
            self.screen.changed(device)

    def _list_changed(self):
        if self.screen:
            self.screen.changed()
        if self.bus is not None:
            self.bus.emit(Message(f"{HOUSE}.changed", {}, {"skill_id": self.name}))

    @staticmethod
    def _from_outside(message) -> bool:
        """Sent by another device. It may only speak for itself, whatever lets it through."""
        return any(k in (message.context or {}) for k in ("peer", "peers"))

    def _device(self, message) -> Optional[str]:
        if self._from_outside(message):
            return device_of(message.context)
        return (message.data or {}).get("device") or LOCAL

    def _answer(self, message, do, inside_only=True):
        if inside_only and self._from_outside(message):
            self.bus.emit(message.response({"ok": False, "error": "not from a satellite"}))
            return
        try:
            data = do(message.data or {}) or {}
        except (KeyError, ValueError, TypeError) as e:
            data = {"ok": False, "error": str(e.args[0]) if e.args else type(e).__name__}
        except OSError as e:
            LOG.error(f"{self.name}: could not save: {e}")
            data = {"ok": False, "error": "could not save"}
        self.bus.emit(message.response({"ok": True, **data}))

    def _later(self, message, do):
        """The same as ``_answer``, in a thread of its own: it asks other plugins on the bus first."""
        threading.Thread(target=self._answer, args=(message, do), name=NAME, daemon=True).start()

    def handle_get(self, message):
        self._answer(message, lambda d: {"people": self.people.all(links=True), "devices": dict(self.people.data["devices"])})

    def handle_set(self, message):
        """Somebody new or changed. With ``sources``, somebody the home knows: added and linked in one go."""
        def do(d):
            sources = None if d.get("sources") is None else _sources(d["sources"])
            if sources and any(self.people.linked(s) not in (None, d.get("id")) for s in sources):
                raise ValueError("linked to somebody else")
            person = self.people.put(d.get("name"), d.get("id"), d.get("manages"), d.get("picture"), d.get("born"))
            if sources is not None:
                self.people.link(person, sources)
                self._home_of[person] = self.sources.home(sources)
            self._list_changed()
            return {"id": person}
        self._answer(message, do)

    # ---- the same person somewhere else ----------------------------------------------------
    def _offers(self) -> List[dict]:
        """Those the sources know and nobody is linked to, nor said no to. ``same``: somebody on the list it
        may be – a person of the same name with no person linked yet, or the one whose name is in the phone's.
        Only when there is one such: with two Emmas, somebody chooses."""
        found = self.sources.look()
        people = [p for p in self.people.all(links=True) if not p["waiting"] and p["id"] in self.people.data["people"]]
        out = []
        for k in found:
            if any(s in self.people.data["not"] or self.people.linked(s) for s in k["sources"]):
                continue
            if k["kind"] == "phone":
                same = [p["id"] for p in people if named_in(p["name"], k["name"])]
            else:
                same = [p["id"] for p in people if _same(p["name"]) == _same(k["name"])
                        and all(s.startswith(f"{PHONE}:") for s in p["links"])]
            out.append({**k, "same": same[0] if len(same) == 1 else ""})
        return sorted(out, key=lambda k: (k["kind"] != "person", _same(k["name"])))

    def handle_known(self, message):
        self._later(message, lambda d: {"known": self._offers()})

    def handle_link(self, message):
        """Somebody said yes: these sources are this person too."""
        def do(d):
            self.people.link(d.get("id"), d.get("sources"))
            self._home_of[d["id"]] = self.sources.home(self.people.data["people"][d["id"]]["links"])
            self._list_changed()
        self._answer(message, do)

    def handle_unlink(self, message):
        def do(d):
            self.people.unlink(d.get("id"), d.get("source"))
            self._home_of[d["id"]] = self.sources.home(self.people.data["people"][d["id"]].get("links") or [])
            self._list_changed()
        self._answer(message, do)

    def handle_ignore(self, message):
        self._answer(message, lambda d: self.people.ignore(d.get("sources")))

    def handle_home(self, message):
        """Is somebody home? From every source linked to them, asked now."""
        def do(d):
            links = list(self.people._known(d.get("id")).get("links") or [])
            if links:
                self.sources.look()
            return {"id": d["id"], "name": self.people.name(d["id"]), "home": self.sources.home(links),
                    "by": {s: self.sources.state.get(s) for s in links}}
        self._later(message, do)

    def handle_moved(self, message):
        """A source says somebody came home or left. Said on as the person here, when the person as a whole
        did: Emma's phone may leave while Home Assistant knows she is home."""
        def run():
            sources = self.sources.heard(message)
            if not sources and message.msg_type == "ovos.home.event":
                self.sources.look()             # a person we haven't heard of: maybe now
                sources = self.sources.heard(message)
            for person in {self.people.linked(s) for s in sources} - {None}:
                links = self.people.data["people"][person].get("links") or []
                before, now = self._home_of.get(person), self.sources.home(links)
                self._home_of[person] = now
                if now is not None and now != before:
                    self.bus.emit(Message("ovos.people.arrived" if now else "ovos.people.left",
                                          {"id": person, "name": self.people.name(person)}, {"skill_id": self.name}))
        threading.Thread(target=run, name=NAME, daemon=True).start()

    def handle_remove(self, message):
        def do(d):
            ok = self.people.remove(d.get("id"))
            if ok:                           # a verifier forgets the face or the voice too
                self.bus.emit(Message("ovos.people.removed", {"id": d["id"]}, {"skill_id": self.name}))
                self._list_changed()
            return {"ok": ok}
        self._answer(message, do)

    def handle_approve(self, message):
        """Somebody who looks after the place says yes to somebody who added themselves."""
        def do(d):
            self.people.approve(d.get("id"))
            self._list_changed()
            for device, here in list(self.people._here.items()):
                if here[0] == d["id"]:
                    self._here_changed(device)
        self._answer(message, do)

    def handle_pictures(self, message):
        def do(d):
            self.people.set_pictures(d.get("id"), d.get("pictures"))
            self._list_changed()
        self._answer(message, do)

    def handle_device(self, message):
        """Whose device it is; no ``id``: everybody's."""
        def do(d):
            device = d.get("device") or LOCAL
            self.people.set_device(device, d.get("id"))
            self._changed(device)
        self._answer(message, do)

    def handle_vouch(self, message):
        """Somebody who looks after the place says who is at a device."""
        def do(d):
            device = d.get("device") or LOCAL
            self.people.arrive(device, d.get("id"), CONFIRMED)
            self._changed(device)
        self._answer(message, do)

    def handle_recognised(self, message):
        """Another plugin knows who it is: a voice, a face, a fingerprint, a yes on
        a phone. Only those turned on in ``verifiers``, and for no more than it says there."""
        def do(d):
            by, device = d.get("by"), d.get("device") or LOCAL
            way = (self.config.get("verifiers") or {}).get(by)
            if not way:
                raise ValueError("this verifier isn't turned on")
            before = self.people.here(device)
            level = self.people.recognised(device, d.get("id"), by, way)
            if self.people.here(device) != before:
                self._changed(device)
            return {"level": level}
        self._answer(message, do)

    def handle_here(self, message):
        """Who is here, and who can be chosen: names and pictures for a screen –
        unless the place keeps its list to itself (``show_people``)."""
        device = self._device(message)
        self._answer(message, lambda d: {**self.people.here(device), "people": self._choices(message)}, inside_only=False)

    def _choices(self, message) -> List[dict]:
        """At a counter or in a meeting room, the names of everybody are nobody's business."""
        if not self._from_outside(message):
            return self.people.all()
        return [p for p in self.people.all() if not p["waiting"]] if self.config.get("show_people", True) else []

    def _here(self, message, do):
        device = self._device(message)

        def at_a_known_device(d):
            if not device:
                raise ValueError("unknown device")
            return do(device, d)
        self._answer(message, at_a_known_device, inside_only=False)

    def handle_here_set(self, message):
        """A tap on somebody's picture: no more than saying it. No ``id``: I'm done."""
        def do(device, d):
            if d.get("id"):
                self.people.arrive(device, d["id"], SAID)
            else:
                self.people.leave(device)
            self._changed(device)
            return self.people.here(device)
        self._here(message, do)

    def handle_confirm(self, message):
        """The three pictures, tapped."""
        def do(device, d):
            ok = self.people.confirm(device, d.get("id"), d.get("pictures"))
            if ok:
                self._changed(device)
            return {"ok": ok, "wait": self.people.wait(device, d.get("id"))}
        self._here(message, do)


    # ---- in the house: a device that thinks for itself asks ---------------------------
    def handle_house_get(self, message):
        """The list, whose the device is, and who the house thinks is there. Where the list
        isn't for everybody, only those two are on it."""
        if not self._from_outside(message):
            return                              # this device's own question, on its way to the house
        device = device_of(message.context)

        def do(d):
            whose, here = self.people._whose(device), self.people.here(device)
            people = [p for p in self.people.all() if self.config.get("show_people", True) or p["id"] in (whose, here["id"])]
            return {"device": device, "people": people, "whose": whose, "here": here}
        self._house_answer(message, device, do)

    def handle_house_here_set(self, message):
        """Somebody said there who they are, or that they are done."""
        if not self._from_outside(message):
            return
        device = device_of(message.context)

        def do(d):
            before = self.people.here(device)
            if d.get("id"):
                self.people.arrive(device, d["id"], SAID)
            else:
                self.people.leave(device)
            if self.people.here(device) != before:
                self._changed(device)
        self._house_answer(message, device, do)

    def handle_house_confirm(self, message):
        """Three pictures tapped at a device that thinks for itself."""
        if not self._from_outside(message):
            return                              # this device's own question, on its way to the house
        device = device_of(message.context)

        def do(d):
            ok = self.people.confirm(device, d.get("id"), d.get("pictures"))
            if ok:
                self._here_changed(device)
            return {"ok": ok, "wait": self.people.wait(device, d.get("id"))}
        self._house_answer(message, device, do)

    def handle_house_add(self, message):
        """"Hi, I'm Peter" at a device that thinks for itself, and he wants to be remembered."""
        if not self._from_outside(message):
            return                              # this device's own question, on its way to the house
        device = device_of(message.context)

        def do(d):
            if self.config.get("new_people", "ask") == "off":
                raise ValueError("new people are turned off")
            person = self.people.add_self(device, d.get("name"), d.get("born"), self.config.get("new_people") == "approve")
            self._changed(device)
            self._list_changed()
            return {"id": person}
        self._house_answer(message, device, do)

    def _house_answer(self, message, device, do):
        def at_a_peer(d):
            if not (device or "").startswith("peer:"):
                raise ValueError("only for a device that thinks for itself")
            return do(d)
        self._answer(message, at_a_peer, inside_only=False)

    # ---- on a device that thinks for itself: the house's people --------------------------
    def _tell_house(self, person: Optional[str]):
        self._told = time.monotonic()
        self.bus.emit(Message(f"{HOUSE}.here.set", {"id": person}, {"skill_id": self.name}))

    def handle_peers(self, message):
        """What is borrowed changed. No house any more: nor its people."""
        d = message.data or {}
        if HOUSE in (d.get("borrowing") or {}):
            self.bus.emit(Message(f"{HOUSE}.get", {}, {"skill_id": self.name}))
        elif self.people.house is not None:
            if "house" not in d:                # out of reach, or left? ovos.peers.changed doesn't say
                self.bus.emit(Message("ovos.peers.get", {}, {"skill_id": self.name}))
            elif not d["house"]:
                self.people.borrow(None)
                self._house_device = None
                if self.screen:
                    self.screen.changed(LOCAL)

    def handle_house_changed(self, message):
        """The house's list is another one, or somebody was chosen there for this device."""
        if "peers" not in (message.context or {}):
            return
        device = (message.data or {}).get("device")
        if device and device != self._house_device:
            return
        self._follow = self._follow or bool(device)
        self.bus.emit(Message(f"{HOUSE}.get", {}, {"skill_id": self.name}))

    def handle_house(self, message):
        d, peers = message.data or {}, (message.context or {}).get("peers")
        if not isinstance(peers, dict) or "request" in peers:
            return                              # not from the house: this is the house, answering another
        if not d.get("ok") or not isinstance(d.get("people"), list):
            return                              # no answer: what is known stays
        before, follow, self._follow = self.people.here(LOCAL), self._follow, False
        self._house_device = d.get("device")
        try:
            self.people.borrow(d["people"], d.get("whose"))
        except (OSError, KeyError, TypeError) as e:
            LOG.error(f"{self.name}: the house's people: {e}")
            return
        here = d.get("here") or {}
        if follow:
            if not here.get("id"):
                self.people.leave(LOCAL)
            elif here["id"] != before["id"] or (here.get("level") or 0) > before["level"]:
                self.people.arrive(LOCAL, here["id"], here["level"])
        if self.people.here(LOCAL) != before:
            self._here_changed(LOCAL)
        elif self.screen:
            self.screen.changed(LOCAL)          # the list may be another one

    def ask_house(self, person: str, pictures: List[str], then):
        """Three pictures tapped here, for somebody on the house's list: only the house knows if they are right."""
        self._house_asked = (person, then)
        self.bus.emit(Message(f"{HOUSE}.confirm", {"id": person, "pictures": pictures}, {"skill_id": self.name}))

    def handle_house_confirmed(self, message):
        peers = (message.context or {}).get("peers")
        if not isinstance(peers, dict) or "request" in peers or not self._house_asked:
            return
        (person, then), self._house_asked = self._house_asked, None
        d = message.data or {}
        if d.get("ok") is True and self.people.borrowed(person):
            self.people.arrive(LOCAL, person, CONFIRMED)
        then(d)


class PeoplePipeline(PipelinePlugin):
    """Says hello and goodbye. First in ``intents.pipeline``: the transformer has
    already heard what it is, so nothing is matched twice."""

    def __init__(self, bus=None, config=None):
        super().__init__(bus=bus, config=config or {})
        self.bus.on(f"{NAME}:say", self.handle_say)
        global _bus
        _bus = weakref.ref(self.bus)
        for transformer in list(_waiting):
            transformer.bind(self.bus)

    def match(self, utterances: List[str], lang: str, message: Message) -> Optional[IntentHandlerMatch]:
        answer = (message.context or {}).get(ANSWER) if message else None
        if not answer:
            return None
        listen = bool((message.context or {}).get(LISTEN))
        return IntentHandlerMatch(match_type=f"{NAME}:say", match_data={"answer": answer, "lang": lang, "listen": listen},
                                  skill_id=NAME,
                                  utterance=utterances[0] if utterances else "")

    def handle_say(self, message):
        self.bus.emit(message.forward("mycroft.skill.handler.start", {"name": f"{NAME}:say"}))
        self.bus.emit(message.forward("speak", {"utterance": message.data.get("answer"), "lang": message.data.get("lang"),
                                                "expect_response": bool(message.data.get("listen")), "meta": {"skill": NAME}}))
        self.bus.emit(message.forward("mycroft.skill.handler.complete", {"name": f"{NAME}:say"}))
