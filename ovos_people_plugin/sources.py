"""Where else the people are: who *exists* here, and maybe if they are home.

Two sources, asked over the bus. Neither has to be there:

- the home contract (ovos-PHAL-plugin-home, SPEC 1.6): the persons of Home Assistant, Homey
  and Hubitat, as ``ovos.home.get`` gives them. Each has ``sources`` like
  ``homeassistant:person.emma``, one per hub that knows them.
- the network scanner (ovos-PHAL-plugin-network-scanner): the phones it follows, from
  ``ovos.netscan.presence.get``. A phone is ``netscan:<its id>``.

A source is never a proof. That Emma's phone is on the wifi doesn't mean it is Emma in the
kitchen: nothing here changes how sure we are of who is talking.

What they say about home or away is remembered, so ``home()`` can put it together:
home if any linked source says so, away if all that know say so, and None if none knows.
"""
import re
import threading
from typing import Dict, List, Optional

from ovos_bus_client.message import Message

HOME, NETSCAN = "ovos.home.get", "ovos.netscan.presence.get"
#: the network scanner's name, as it writes it in ``source`` on ovos.presence.arrived and left
SCANNER = "ovos-PHAL-plugin-network-scanner"
PHONE = "netscan"
SECONDS = 3


def phone(device_id: str) -> str:
    return f"{PHONE}:{device_id}"


class Sources:
    def __init__(self, bus, skill_id: str, timeout: float = SECONDS):
        self.bus, self.skill_id, self.timeout = bus, skill_id, timeout
        self.state: Dict[str, Optional[bool]] = {}      # source -> home, away or not known
        self._home_people: Dict[str, List[str]] = {}    # the home contract's person id -> its sources
        self._lock = threading.Lock()

    def _ask_both(self) -> dict:
        """Both at once: {message: its answer}, of those that answered in time."""
        got, all_in = {}, threading.Event()

        def hear(name):
            def heard(message):
                got[name] = message.data or {}
                if len(got) == 2:
                    all_in.set()
            return heard
        ears = [(f"{name}.response", hear(name)) for name in (HOME, NETSCAN)]
        for name, ear in ears:
            self.bus.on(name, ear)
        try:
            for name in (HOME, NETSCAN):
                self.bus.emit(Message(name, {}, {"skill_id": self.skill_id}))
            all_in.wait(self.timeout)
        finally:
            for name, ear in ears:
                self.bus.remove(name, ear)
        return dict(got)

    def look(self) -> List[dict]:
        """Everybody the sources know: [{"sources", "name", "from", "kind", "home"}]. ``kind`` is
        "person" for the home's persons and "phone" for the network scanner's devices; ``from`` is
        where, like "homeassistant" or "netscan"."""
        got, out = self._ask_both(), []
        home = got.get(HOME) or {}
        people = home.get("people") if home.get("ok", True) else None
        with self._lock:
            if isinstance(people, list):
                self._home_people = {}
                for p in people:
                    sources = [s for s in (p.get("sources") or []) if isinstance(s, str) and ":" in s]
                    if not sources or not p.get("name"):
                        continue
                    self._home_people[str(p.get("id"))] = sources
                    known = p.get("home") if isinstance(p.get("home"), bool) else None
                    self.state.update(dict.fromkeys(sources, known))
                    out.append({"sources": sources, "name": str(p["name"]), "kind": "person", "home": known,
                                "from": ", ".join(dict.fromkeys(s.split(":", 1)[0] for s in sources))})
            for d in (got.get(NETSCAN) or {}).get("devices") or []:
                if not d.get("id"):
                    continue
                known = {"home": True, "away": False}.get(d.get("state"))
                self.state[phone(d["id"])] = known
                out.append({"sources": [phone(d["id"])], "name": str(d.get("name") or d["id"]), "kind": "phone",
                            "home": known, "from": PHONE})
        return out

    def home(self, links: List[str]) -> Optional[bool]:
        """Home or away, from what the linked sources said last."""
        said = [self.state.get(s) for s in links]
        if any(s is True for s in said):
            return True
        if said and all(s is False for s in said):
            return False
        return None

    def heard(self, message) -> List[str]:
        """A source says somebody came home or left: the sources that is about. Nothing, if it isn't one
        of ours or it is a person the home hasn't told us about yet."""
        d, kind = message.data or {}, message.msg_type
        if kind in ("ovos.presence.arrived", "ovos.presence.left"):
            if d.get("source") != SCANNER or not d.get("id"):
                return []
            sources, there = [phone(str(d["id"]))], kind.endswith("arrived")
        elif kind == "ovos.home.event" and d.get("type") in ("person.arrived", "person.left"):
            person = str((d.get("data") or {}).get("person") or "")
            with self._lock:
                sources = list(self._home_people.get(person) or [])
            if not sources:
                return []
            there = d["type"] == "person.arrived"
        else:
            return []
        with self._lock:
            self.state.update(dict.fromkeys(sources, there))
        return sources


def words(text: str) -> List[str]:
    return re.sub(r"[^\w]+", " ", (text or "").casefold().replace("'s ", " ").replace("’s ", " ")).split()


def named_in(name: str, device: str) -> bool:
    """Is ``name`` in a phone's name, as whole words: "Emma's phone", "Emmas iPhone", "iPhone (Emma)".
    Only a suggestion: somebody says yes."""
    want, have = words(name), words(device + " ")
    if not want:
        return False
    for i in range(len(have) - len(want) + 1):
        part = have[i:i + len(want)]
        if part[:-1] == want[:-1] and part[-1] in (want[-1], want[-1] + "s"):
            return True
    return False
