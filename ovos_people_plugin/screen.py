"""Who it is, on the screen: a badge, "Who is here?", and the three pictures.

The badge is ovos-gui-web's ``badge:people`` in a corner, which knows nothing of people: it asks what stands on it,
and says that it was tapped. The two pages are pages as data (``SYSTEM_page``, ovos-gui-web's docs/PAGES.md), so
nothing has to be installed where the screen is. Without a screen nothing here happens.

A page answers the tap that asked for it: on a satellite it is shown there, and what is tapped on it counts there.
"""
import json
from os.path import dirname, isfile, join
from typing import List, Optional

from ovos_bus_client.message import Message
from ovos_utils.log import LOG

from .people import CONFIRMED, LOCAL, PICTURES, SAID

BADGE = "ovos.gui-web.badge"
ID = "people"
#: the pages' name on the bus: a skill's id has a dot, and a tap comes back as "<id>.<event>"
PAGES = "ovos-people-plugin.emkay-voice"
#: a person's picture, and those the three are chosen among
FACES = {"cat": "🐱", "dog": "🐶", "fox": "🦊", "bear": "🐻", "rabbit": "🐰", "owl": "🦉", "fish": "🐟", "frog": "🐸",
         "flower": "🌼", "tree": "🌳", "sun": "☀️", "moon": "🌙", "star": "⭐", "boat": "⛵", "ball": "⚽", "book": "📖"}
EVERYBODY = "👥"
SHOWN = 45      # seconds a page stays when nobody taps


def _face(p: dict) -> str:
    return FACES.get(p.get("picture") or "") or (p.get("name") or "?")[:1].upper()


def _back(message: Message) -> Message:
    """An answer to whoever sent it, in the session – and so the language – it was sent in."""
    session = (message.context or {}).get("session")
    return message.reply(message.msg_type, message.data, {"session": session} if session else None)


def words(lang: Optional[str]) -> dict:
    from . import folder_of
    path = join(dirname(__file__), "locale", folder_of(lang), "screen.json")
    if not isfile(path):                    # a language that isn't finished
        path = join(dirname(__file__), "locale", "en-US", "screen.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class Screen:
    """``owner`` is the transformer, which knows the people and who sent a message."""

    def __init__(self, owner):
        self.owner = owner
        self._picking = {}      # device -> [person, the pictures tapped so far]
        self._screens = {}      # satellite -> its peer, once its badge has asked
        self._asked = False     # is there a badge here?
        for name, handler in ((f"{BADGE}.get", self.handle_get), (f"{BADGE}.tap", self.handle_tap),
                              ("ovos.people.confirm.ask", self.handle_ask), (f"{PAGES}.person", self.handle_person),
                              (f"{PAGES}.sure", self.handle_sure), (f"{PAGES}.picture", self.handle_picture),
                              (f"{PAGES}.close", self.handle_close)):
            owner.bus.on(name, handler)

    # ---- whose words -----------------------------------------------------------------
    def _lang(self, message: Message) -> Optional[str]:
        context = message.context or {}
        session = context.get("session") if isinstance(context.get("session"), dict) else {}
        return (message.data or {}).get("lang") or session.get("lang") or context.get("lang") or self._default_lang()

    @staticmethod
    def _default_lang() -> Optional[str]:
        from ovos_config import Configuration
        return Configuration().get("lang")

    # ---- the badge ---------------------------------------------------------------------
    def badge(self, device: str, lang: Optional[str] = None) -> dict:
        """What stands on it: who is here, a quiet somebody when nobody has said, and nothing without a list."""
        people = self.owner.people
        t = words(lang or self._default_lang())
        if not people:
            return {"id": ID}
        here = people.here(device)
        p = next((q for q in people.all() if q["id"] == here["id"]), None)
        if p is None and here["id"]:            # a guest: not on the list, but here
            p = {"name": here["name"], "picture": ""}
        if p is None:
            return {"id": ID, "icon": EVERYBODY, "title": t["who"], "quiet": True}
        return {"id": ID, "icon": _face(p), "label": p["name"], "title": t["it_is"].replace("{name}", p["name"]), "quiet": False}

    def changed(self, device: Optional[str] = None):
        """Somebody else is at a device – or the list is another one, and it is about everybody's."""
        for d in [device] if device else [LOCAL, *self._screens]:
            if d == LOCAL:
                if self._asked:
                    self.owner.bus.emit(Message(BADGE, self.badge(d), {"skill_id": self.owner.name}))
            elif d in self._screens:
                self._down(d, self.badge(d))

    def _down(self, device: str, data: dict):
        """To that satellite alone: a screen on this device's own bus would take it for its own."""
        peer = self._screens[device]
        self.owner.bus.emit(Message("hive.send.downstream", {"msg_type": "bus", "peer": peer, "payload": {
            "type": BADGE, "data": data,
            "context": {"source": self.owner.name, "destination": [peer], "session": {"session_id": peer.rsplit("::", 1)[-1]}}}}))

    def _device(self, message: Message) -> Optional[str]:
        """Whose tap it is. A device that thinks for itself has its own of all this."""
        if (message.data or {}).get("id", ID) != ID and message.msg_type.startswith(BADGE):
            return None
        device = self.owner._device(message) if self.owner._from_outside(message) else LOCAL
        return None if (device or "peer:").startswith("peer:") else device

    def handle_get(self, message):
        device = self._device(message)
        if device == LOCAL:
            self._asked = True
        elif device:
            self._screens[device] = message.context["peer"]
        if device:
            self.changed(device)

    def handle_tap(self, message):
        if self._device(message) and self.owner.people:
            self.show_people(_back(message))

    # ---- "Who is here?" -----------------------------------------------------------------
    def _show(self, message: Message, page: List[dict], **values):
        """A page for whoever sent ``message`` – a reply, so it goes back there."""
        # both lists every time: what the page before had isn't this one's business
        self._gui(message, "gui.value.set", {"people": [], "pictures": [], **values,
                                             "page": {"format": "ovos-page/1", "align": "top", "children": page}})
        self._gui(message, "gui.page.show", {"page_names": ["SYSTEM_page"], "index": 0, "persist": SHOWN,
                                             "__idle": SHOWN, "__animations": False})

    def _gui(self, message: Message, msg_type: str, data: dict):
        """OVOS-GUI-1's messages, sent on from ``message``. GUIInterface does it too, but not in OVOS' stable release:
        there the page forgets who asked, and never reaches a satellite."""
        m = message.forward(msg_type, {**data, "__from": PAGES})
        m.context["skill_id"] = PAGES
        self.owner.bus.emit(m)

    def show_people(self, message: Message):
        device = self._device_answered(message)
        t, people = words(self._lang(message)), self.owner.people
        here = people.here(device)
        everybody = [p for p in people.all() if p["id"] == here["id"] or
                     (self.owner.config.get("show_people", True) and not p["waiting"])]
        me = next((p for p in everybody if p["id"] == here["id"]), None)
        who = [{"id": p["id"], "face": _face(p), "name": p["name"], "on": p["id"] == here["id"]}
               for p in sorted(everybody, key=lambda p: p["name"].casefold())]
        who.append({"id": "", "face": EVERYBODY, "name": t["everybody"], "on": not here["id"]})
        page = [{"type": "heading", "text": t["who"]}]
        if not self.owner.config.get("show_people", True):
            page.append({"type": "text", "text": t["say_name"], "muted": True})
        page.append({"type": "list", "style": "grid", "dim": False, "each": "{{people}}", "item": {
            "title": "{{.face}}", "label": "{{.name}}", "on": "{{.on}}", "event": "person", "data": {"id": "{{.id}}"}}})
        buttons = [{"type": "button", "label": t["close"], "event": "close"}]
        if me and me["pictures"] and here["level"] < CONFIRMED:
            buttons.insert(0, {"type": "button", "label": t["sure"], "event": "sure"})
        self._show(message, [*page, {"type": "buttons", "children": buttons}], people=who)

    def _device_answered(self, message: Message) -> str:
        """The device a reply goes to: ``peer`` is still there, as ``reply`` only turns source and destination."""
        return self.owner._device(message) if self.owner._from_outside(message) else LOCAL

    def handle_person(self, message):
        """A tap on somebody: no more than saying it. Everybody: I'm done."""
        device = self._device(message)
        if not device:
            return
        person = (message.data or {}).get("id")
        try:
            if person:
                self.owner.people.arrive(device, person, SAID)
            else:
                self.owner.people.leave(device)
        except KeyError:
            return self.show_people(_back(message))      # taken off the list meanwhile
        self.owner._changed(device)
        self.close(_back(message))

    # ---- the three pictures ----------------------------------------------------------------
    def handle_ask(self, message):
        """A skill needs to know for sure (``ovos.people.confirm.ask``), of whoever is at the device it is about."""
        device = self._device(message)
        here = self.owner.people.here(device) if device else {}
        p = next((q for q in self.owner.people.all() if q["id"] == here.get("id")), None)
        shown = bool(p and p["pictures"] and here["level"] < CONFIRMED and (self._asked if device == LOCAL else device in self._screens))
        if shown:
            self._picking[device] = [p["id"], []]
            self.show_pictures(message, p["name"])
        self.owner.bus.emit(message.response({"ok": True, "shown": shown, "level": here.get("level", 0)}))

    def handle_sure(self, message):
        device = self._device(message)
        here = self.owner.people.here(device) if device else {}
        if here.get("id"):
            self._picking[device] = [here["id"], []]
            self.show_pictures(_back(message), here["name"])

    def show_pictures(self, message: Message, name: str, tapped: int = 0, note: str = ""):
        t = words(self._lang(message))
        self._show(message, [
            {"type": "heading", "text": t["is_it_you"].replace("{name}", name)},
            # how many, and not which: somebody may be looking
            {"type": "text", "text": " ".join("●" * tapped + "○" * (PICTURES - tapped)), "size": "large"},
            {"type": "text", "text": note or t["tap_three"], "muted": True},
            {"type": "list", "style": "grid", "columns": [4, 6], "each": "{{pictures}}",
             "item": {"title": "{{.face}}", "event": "picture", "data": {"name": "{{.name}}"}}},
            {"type": "buttons", "children": [{"type": "button", "label": t["not_now"], "event": "close"}]},
        ], pictures=[{"name": n, "face": f} for n, f in FACES.items()])

    def handle_picture(self, message):
        device = self._device(message)
        if device not in self._picking:
            return
        person, tapped = self._picking[device]
        name, picture = self.owner.people.name(person), (message.data or {}).get("name")
        back = _back(message)
        if not name or picture not in FACES:
            return self.close(back)
        tapped.append(picture)
        if len(tapped) < PICTURES:
            return self.show_pictures(back, name, len(tapped))
        self._picking[device] = [person, []]
        if device == LOCAL and self.owner.people.borrowed(person):
            return self.owner.ask_house(person, list(tapped), lambda d: self.tried(back, device, person, d))
        ok = self.owner.people.confirm(device, person, tapped)
        self.tried(back, device, person, {"ok": ok, "wait": self.owner.people.wait(device, person)})

    def tried(self, message: Message, device: str, person: str, answer: dict):
        if answer.get("ok"):
            self._picking.pop(device, None)
            self.owner._changed(device)
            return self.close(message)
        t = words(self._lang(message))
        self.show_pictures(message, self.owner.people.name(person) or "", note=t["wait"] if answer.get("wait") else t["wrong"])

    # ---- away again ----------------------------------------------------------------------------
    def handle_close(self, message):
        self._picking.pop(self._device(message), None)
        self.close(_back(message))

    def close(self, message: Message):
        LOG.debug(f"{self.owner.name}: the page is taken off")
        self._gui(message, "mycroft.gui.screen.close", {"skill_id": PAGES})
