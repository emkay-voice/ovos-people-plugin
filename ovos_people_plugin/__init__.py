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
"""
import os
import re
import weakref
from os.path import dirname, isfile, join
from typing import List, Optional, Tuple

from ovos_bus_client.message import Message
from ovos_plugin_manager.templates.pipeline import IntentHandlerMatch, PipelinePlugin
from ovos_plugin_manager.templates.transformers import UtteranceTransformer
from ovos_utils.log import LOG

from .people import CONFIRMED, SAID, People

NAME = "ovos-people-plugin"
LOCALE = join(dirname(__file__), "locale")
KEYS = ("auth_level", "user_id", "user_name")
#: what PeoplePipeline has to say, from the transformer
ANSWER = "people_answer"
#: a device with its own brain: nobody is between it and the bus
LOCAL = "local"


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
    device: only exactly four parts is a device we know. None is one we don't."""
    peer = (context or {}).get("peer")
    if peer is None:
        return LOCAL
    parts = peer.split("::") if isinstance(peer, str) else []
    return f"hive:{int(parts[1])}" if len(parts) == 4 and re.fullmatch(r"[0-9]{1,9}", parts[1]) else None


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^\w']+", " ", (text or "").casefold().replace("’", "'")).split())


def _lines(lang: Optional[str], name: str) -> List[str]:
    lang = (lang or "en-US").lower()
    folders = {d.lower(): d for d in sorted(os.listdir(LOCALE))}
    folder = folders.get(lang) or next((d for low, d in folders.items() if low.split("-")[0] == lang.split("-")[0]), "en-US")
    path = join(LOCALE, folder, name)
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
                              ("recognised", self.handle_recognised)):
            self.bus.on(f"ovos.people.{name}", handler)

    # ---- every sentence ----------------------------------------------------------
    def transform(self, utterances: List[str], context: dict = None) -> Tuple[List[str], dict]:
        context = context if context is not None else {}
        for key in (*KEYS, ANSWER):          # whatever the sender says about itself
            context.pop(key, None)
        if not self.people:
            return utterances, context
        device = device_of(context)
        # first unsure, then who it is: if anything goes wrong here, nobody is confirmed
        context.update(auth_level=0, user_id=None, user_name=None)
        answer = self._hear(utterances, device, context.get("lang")) if device else None
        who = self.people.here(device, heard=True)
        context.update(auth_level=who["level"], user_id=who["id"], user_name=who["name"])
        if answer:
            context[ANSWER] = answer
        return utterances, context

    def _hear(self, utterances: List[str], device: str, lang: Optional[str]) -> Optional[str]:
        """"It's Emma now", "I'm done" – what to answer, or None when it was something else."""
        said = {_plain(u) for u in utterances or ()}
        everybody = self.people.all()
        for line in _lines(lang, "here.voc"):
            for p in everybody:
                if _plain(line.replace("{name}", p["name"])) in said:
                    ids = self.people.named(p["name"])
                    if len(ids) > 1:         # two Emmas: a screen can ask which one
                        if self.config.get("show_people", True):
                            self._tell("ovos.people.which", device, {"people": [q for q in everybody if q["id"] in ids]})
                        return self._line(lang, "which", p["name"])
                    self.people.arrive(device, p["id"], SAID)
                    self._changed(device)
                    return self._line(lang, "hello", p["name"])
        if any(_plain(line) in said for line in _lines(lang, "done.voc")):
            name = self.people.here(device)["name"]
            if self.people.leave(device):
                self._changed(device)
                return self._line(lang, "bye", name)
        return None

    @staticmethod
    def _line(lang: Optional[str], key: str, name: Optional[str]) -> str:
        return _lines(lang, f"{key}.dialog")[0].replace("{name}", name or "")

    # ---- the bus -------------------------------------------------------------------
    def _tell(self, msg_type: str, device: str, data: dict):
        if self.bus is not None:
            self.bus.emit(Message(msg_type, {"device": device, **data}, {"skill_id": self.name}))

    def _changed(self, device: str):
        self._tell("ovos.people.here.changed", device, self.people.here(device))

    @staticmethod
    def _from_outside(message) -> bool:
        """Sent by a satellite. It may only speak for itself, whatever hivemind-core lets through."""
        return "peer" in (message.context or {})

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

    def handle_get(self, message):
        self._answer(message, lambda d: {"people": self.people.all(), "devices": dict(self.people.data["devices"])})

    def handle_set(self, message):
        self._answer(message, lambda d: {"id": self.people.put(d.get("name"), d.get("id"), d.get("manages"), d.get("picture"))})

    def handle_remove(self, message):
        def do(d):
            ok = self.people.remove(d.get("id"))
            if ok:                           # a verifier forgets the face or the voice too
                self.bus.emit(Message("ovos.people.removed", {"id": d["id"]}, {"skill_id": self.name}))
            return {"ok": ok}
        self._answer(message, do)

    def handle_pictures(self, message):
        self._answer(message, lambda d: self.people.set_pictures(d.get("id"), d.get("pictures")))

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
        return self.people.all() if self.config.get("show_people", True) or not self._from_outside(message) else []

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
        return IntentHandlerMatch(match_type=f"{NAME}:say", match_data={"answer": answer, "lang": lang}, skill_id=NAME,
                                  utterance=utterances[0] if utterances else "")

    def handle_say(self, message):
        self.bus.emit(message.forward("mycroft.skill.handler.start", {"name": f"{NAME}:say"}))
        self.bus.emit(message.forward("speak", {"utterance": message.data.get("answer"), "lang": message.data.get("lang"),
                                                "expect_response": False, "meta": {"skill": NAME}}))
        self.bus.emit(message.forward("mycroft.skill.handler.complete", {"name": f"{NAME}:say"}))
