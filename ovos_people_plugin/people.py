"""The people of a house, and who is at each device now.

Kept in one JSON file:

    {"people": {"3f9a": {"name": "Emma", "manages": false, "picture": "cat", "born": 2017,
                         "added": "self", "secret": {…},
                         "links": ["homeassistant:person.emma", "netscan:a4c3f0e1b2d9"]}},
     "devices": {"hive:7": "3f9a"},
     "not": ["hubitat:12"]}

``manages`` is whoever looks after the place and may settle things for the others: a
parent, a teacher, the office manager, the librarian. It says nothing about age.

``born`` is a year, so the age is still right next year. ``added`` is "self" for
somebody who said "Hi, I'm Peter" and was remembered. Where somebody who looks after
the place says yes first, they are ``waiting`` (since when, in seconds since 1970):
no more than "said a name" until then, and forgotten after ``WAITING_DAYS``.

``links`` are the same person somewhere else: a person in Home Assistant, a phone the
network scanner follows. A source is linked to one person at most, and only when
somebody said yes to it – never by the name alone, as there can be two Emmas. ``not``
are the sources nobody wants to be asked about again. A link says who *exists* and
maybe is home, never who is standing at a device: it changes no level.

A guest – somebody who said who they are, and didn't want to be remembered – is only
in memory, at the device they are at, and gone when they are.

Who is here *now* is only in memory: it wears off, and a restart forgets it.

A device that thinks for itself can borrow a house's list too (``borrow``). It is
kept beside the file, in ``house.json``, for when the house can't be reached. Only
the house changes it.
"""
import datetime
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from typing import List, Optional

#: how sure we are, in OVOS-USER-ID-1's levels
NOBODY, SAID, OWN_DEVICE, CONFIRMED = 0, 2, 3, 5
#: another plugin's word for it (ovos.people.recognised): it thinks it saw or heard them, two such
#: agree, or they did something only they can
SEEN, SEEN_TWICE = 3, 4
WAYS = ("seen", "proved")
#: a device with its own brain: nobody is between it and the bus
LOCAL = "local"
PICTURES = 3                    # so many, in the right order
TRIES = 5                       # wrong ones, before it takes a break
WAIT, WAIT_MOST = 60, 15 * 60   # seconds; twice as long each time
#: a name somebody gives themselves: one or two words of letters
NAME = re.compile(r"[^\W\d_][\w'-]{0,29}(?: [^\W\d_][\w'-]{0,29})?")
OLDEST = 120
WAITING_DAYS = 30


def default_path() -> str:
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "ovos-people-plugin", "people.json")


def _hash(pictures: List[str], salt: str) -> str:
    word = "\n".join(pictures).encode()
    return hashlib.scrypt(word, salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1).hex()


def this_year() -> int:
    return datetime.date.today().year


def _born(born) -> Optional[int]:
    if born is None:
        return None
    if isinstance(born, bool) or not isinstance(born, int) or not this_year() - OLDEST <= born <= this_year():
        raise ValueError("born is a year")
    return born


def _sources(sources) -> List[str]:
    """A list of sources, each ``<where>:<its own id>``."""
    if not isinstance(sources, list) or not sources or \
            not all(isinstance(s, str) and re.fullmatch(r"[\w-]{1,40}:\S{1,200}", s) for s in sources):
        raise ValueError("sources is a list like homeassistant:person.emma")
    return list(dict.fromkeys(sources))


def _same(name: str) -> str:
    return " ".join((name or "").casefold().split())


class People:
    def __init__(self, path: Optional[str] = None, minutes: float = 10, clock=time.monotonic, wall=time.time):
        self.path = path or default_path()
        self.minutes, self._clock, self._wall = minutes, clock, wall
        self._lock = threading.RLock()
        self._here = {}         # device -> [person id, level, when something was last said]
        self._seen = {}         # device -> {verifier: (person id, when)}
        self._wrong = {}        # (device, person id) -> [wrong tries, no more before]
        self._guests = {}       # person id -> name, of those here for now
        self._added = {}        # device -> when somebody there last added themselves
        self.broken = None      # why the file can't be read: then nobody is known, and it isn't written over
        self.data = self._read()
        self._house_path = os.path.join(os.path.dirname(self.path), "house.json")
        self.house = self._read_house()     # {"people": {id: …}, "whose": id}, or None: no house

    def _read(self) -> dict:
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            return {"people": dict(data.get("people") or {}), "devices": dict(data.get("devices") or {}),
                    "not": list(data.get("not") or [])}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, AttributeError) as e:
            self.broken = str(e) or type(e).__name__
        return {"people": {}, "devices": {}, "not": []}

    def _read_house(self) -> Optional[dict]:
        try:
            with open(self._house_path, encoding="utf-8") as f:
                data = json.load(f)
            return {"people": dict(data["people"]), "whose": data.get("whose")}
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return None                     # the house says it again

    @staticmethod
    def _write(path: str, data: dict):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        tmp = path + ".tmp"
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)

    def _save(self):
        if self.broken:
            raise OSError(f"{self.path} can't be read: {self.broken}")
        self._write(self.path, self.data)

    # ---- a house's people, borrowed ----------------------------------------------
    def borrow(self, people: Optional[List[dict]], whose: Optional[str] = None):
        """The house's list, as ``all()`` gives it there, and whose this device is. None: no house any more."""
        with self._lock:
            new = None if people is None else {
                "people": {str(p["id"]): {k: p[k] for k in ("name", "manages", "picture", "pictures", "born", "added", "waiting") if k in p}
                       for p in people},
                "whose": whose}
            if new == self.house:
                return
            self.house = new
            self._here = {d: h for d, h in self._here.items() if self.name(h[0])}
            if new is None:
                try:
                    os.remove(self._house_path)
                except FileNotFoundError:
                    pass
            else:
                self._write(self._house_path, new)

    def borrowed(self, person: Optional[str]) -> bool:
        return bool(self.house) and person in self.house["people"] and person not in self.data["people"]

    def _everybody(self) -> dict:
        return {**(self.house or {}).get("people", {}), **self.data["people"]}

    def _whose(self, device: Optional[str]) -> Optional[str]:
        """Whose device it is, when they are on the list."""
        owner = self.data["devices"].get(device)
        if owner is None and device == LOCAL and self.house:
            owner = self.house["whose"]
        return owner if self.name(owner) else None

    def _known(self, person: Optional[str]) -> dict:
        if person not in self.data["people"]:
            raise KeyError("nobody has that id")
        return self.data["people"][person]

    # ---- the people ------------------------------------------------------------
    def __bool__(self):
        """Is there a list? One that can't be read is one: nobody can be confirmed, rather than everybody trusted."""
        return bool(self._everybody() or self._guests or self.broken)

    def all(self, links: bool = False) -> List[dict]:
        """Everybody, without their secrets: ``pictures`` is only whether there are any. Not the guests.
        ``links`` only for the house itself: a phone's address is nothing for a shared screen."""
        with self._lock:
            year = this_year()
            return [{"id": i, "name": p["name"], "manages": bool(p.get("manages")), "picture": p.get("picture") or "",
                     "pictures": bool(p.get("secret") or p.get("pictures")),
                     "age": year - p["born"] if isinstance(p.get("born"), int) else None, "added": p.get("added") or "",
                     "waiting": bool(p.get("waiting")), **({"links": list(p.get("links") or [])} if links else {})}
                    for i, p in self._everybody().items()]

    def name(self, person: Optional[str]) -> Optional[str]:
        return (self._everybody().get(person) or {}).get("name") or self._guests.get(person)

    def named(self, name: str) -> List[str]:
        """The ids of everybody called ``name`` – a class can have two Emmas. A guest only when nobody else is."""
        return [i for i, p in self._everybody().items() if _same(p["name"]) == _same(name)] or \
            [i for i, n in self._guests.items() if _same(n) == _same(name)]

    def put(self, name: Optional[str] = None, person: Optional[str] = None, manages: Optional[bool] = None,
            picture: Optional[str] = None, born: Optional[int] = None) -> str:
        """Somebody new, or changed. Their id."""
        name = " ".join((name or "").split())
        if not name and not person:
            raise ValueError("a name is needed")
        if manages is not None and not isinstance(manages, bool):
            raise ValueError("manages is true or false")
        born = _born(born)
        with self._lock:
            if person:
                p = self._known(person)
            else:
                person = secrets.token_hex(4)
                p = self.data["people"][person] = {}
            p.update({k: v for k, v in (("name", name or None), ("manages", manages), ("picture", picture), ("born", born))
                      if v is not None})
            self._save()
        return person

    # ---- "Hi, I'm Peter" --------------------------------------------------------------
    def may_add(self, device: str) -> bool:
        """One new person at a device at a time, so a brother can't fill the list with nonsense."""
        when = self._added.get(device)
        return when is None or self._clock() - when >= self.minutes * 60

    def add_self(self, device: str, name: str, born: Optional[int] = None, waiting: bool = False) -> str:
        """Somebody said who they are at a device, and wants to be remembered. Never one who looks
        after the place, whatever age they said: that is given on the page."""
        name = " ".join((name or "").split())
        if not NAME.fullmatch(name):
            raise ValueError("that isn't a name")
        with self._lock:
            if not self.may_add(device):
                raise ValueError("somebody was just added there")
            person = self.put(name, manages=False, born=born)
            self.data["people"][person]["added"] = "self"
            if waiting:
                self.data["people"][person]["waiting"] = int(self._wall())
            self._save()
            self._added[device] = self._clock()
            self.arrive(device, person, SAID)
        return person

    def guest(self, device: str, name: str) -> str:
        """Somebody here for now, and forgotten when they are done."""
        name = " ".join((name or "").split())
        if not NAME.fullmatch(name):
            raise ValueError("that isn't a name")
        with self._lock:
            person = f"guest-{secrets.token_hex(4)}"
            self._guests[person] = name
            self.arrive(device, person, SAID)
        return person

    def approve(self, person: str):
        """Somebody who looks after the place says yes to somebody who added themselves."""
        with self._lock:
            if self._known(person).pop("waiting", None) is not None:
                self._save()

    def forget_waiting(self) -> List[str]:
        """Those who waited too long, and nobody said yes: gone. Their ids."""
        with self._lock:
            old = [i for i, p in self.data["people"].items()
                   if isinstance(p.get("waiting"), (int, float)) and self._wall() - p["waiting"] > WAITING_DAYS * 86400]
            for person in old:
                self.remove(person)
            return old

    def guests(self) -> List[dict]:
        """Those here for now: only their names."""
        with self._lock:
            return [{"id": i, "name": n} for i, n in self._guests.items()]

    def _forget_guests(self):
        here = {h[0] for h in self._here.values()}
        self._guests = {i: n for i, n in self._guests.items() if i in here}

    # ---- the same person somewhere else --------------------------------------------------
    def linked(self, source: str) -> Optional[str]:
        """Who a source is linked to, if anybody."""
        return next((i for i, p in self.data["people"].items() if source in (p.get("links") or [])), None)

    def link(self, person: str, sources: List[str]):
        """Somebody said yes: these are ``person`` too. A source linked to somebody else stays theirs."""
        sources = _sources(sources)
        with self._lock:
            p = self._known(person)
            if any(self.linked(s) not in (None, person) for s in sources):
                raise ValueError("linked to somebody else")
            p["links"] = list(dict.fromkeys([*(p.get("links") or []), *sources]))
            self.data["not"] = [s for s in self.data["not"] if s not in sources]
            self._save()

    def unlink(self, person: str, source: str):
        """Not them after all. It isn't asked about again, until somebody links it."""
        with self._lock:
            p = self._known(person)
            if source not in (p.get("links") or []):
                raise ValueError("not linked to them")
            p["links"] = [s for s in p["links"] if s != source]
            if not p["links"]:
                del p["links"]
            self.data["not"] = sorted({*self.data["not"], source})
            self._save()

    def ignore(self, sources: List[str]):
        """Don't ask about these again."""
        sources = _sources(sources)
        with self._lock:
            if any(self.linked(s) for s in sources):
                raise ValueError("linked to somebody")
            self.data["not"] = sorted({*self.data["not"], *sources})
            self._save()

    def remove(self, person: str) -> bool:
        with self._lock:
            gone = self.data["people"].pop(person, None)
            if gone is None:
                return False
            # just taken off the list: their links aren't offered again at once
            self.data["not"] = sorted({*self.data["not"], *(gone.get("links") or [])})
            self.data["devices"] = {d: i for d, i in self.data["devices"].items() if i != person}
            self._here = {d: h for d, h in self._here.items() if h[0] != person}
            self._wrong = {k: v for k, v in self._wrong.items() if k[1] != person}
            self._seen = {}
            self._save()
        return True

    def set_device(self, device: str, person: Optional[str]):
        """Whose device it is. None: everybody's."""
        with self._lock:
            if person:
                self._known(person)
                self.data["devices"][device] = person
            else:
                self.data["devices"].pop(device, None)
            self._save()

    # ---- three pictures in the right order -----------------------------------------
    def set_pictures(self, person: str, pictures: Optional[List[str]]):
        if pictures and (len(pictures) != PICTURES or not all(isinstance(x, str) and x for x in pictures)):
            raise ValueError(f"{PICTURES} pictures are needed")
        with self._lock:
            p = self._known(person)
            p.pop("secret", None)
            if pictures:
                salt = secrets.token_hex(16)
                p["secret"] = {"salt": salt, "hash": _hash(pictures, salt)}
            self._wrong = {k: v for k, v in self._wrong.items() if k[1] != person}
            self._save()

    def wait(self, device: str, person: str) -> int:
        """Seconds before the pictures can be tried again at this device."""
        return max(0, int(self._wrong.get((device, person), [0, 0])[1] - self._clock() + 0.999))

    def confirm(self, device: str, person: str, pictures: List[str]) -> bool:
        """Three pictures tapped at a device. There aren't many ways to pick
        three, so what keeps guessing out is the waiting."""
        with self._lock:
            secret = self._known(person).get("secret")
            if not secret or self.wait(device, person):
                return False
            if isinstance(pictures, list) and len(pictures) == PICTURES and all(isinstance(x, str) for x in pictures) \
                    and hmac.compare_digest(_hash(pictures, secret["salt"]), secret["hash"]):
                self._wrong.pop((device, person), None)
                self.arrive(device, person, CONFIRMED)
                return True
            tries = self._wrong.setdefault((device, person), [0, 0])
            tries[0] += 1
            if tries[0] >= TRIES:
                tries[1] = self._clock() + min(WAIT * 2 ** (tries[0] - TRIES), WAIT_MOST)
            return False

    # ---- who is here now ----------------------------------------------------------------
    def arrive(self, device: str, person: str, level: int = SAID):
        with self._lock:
            if not self.name(person):
                raise KeyError("nobody has that id")
            if self._whose(device) == person and level < OWN_DEVICE:
                self._here.pop(device, None)        # back to whose it is
                self._forget_guests()
                return
            now = self.here(device)
            if now["id"] == person and now["level"] > level:
                if device in self._here:
                    self._here[device][2] = self._clock()
                return                              # said again: no less sure than before
            self._here[device] = [person, level, self._clock()]
            self._forget_guests()

    def recognised(self, device: str, person: str, by: str, way: str) -> int:
        """Another plugin recognised somebody. How sure we are now, of whoever is here.

        ``seen`` – a voice, a face – can be wrong, so it never takes the place from
        somebody who is confirmed. Two verifiers that agree are surer than one."""
        if way not in WAYS:
            raise ValueError(f"a verifier is one of {', '.join(WAYS)}")
        with self._lock:
            self._known(person)
            if way == "proved":
                self.arrive(device, person, CONFIRMED)
                return self.here(device)["level"]
            now, seen = self._clock(), self._seen.setdefault(device, {})
            seen[by] = (person, now)
            agree = [b for b, (who, when) in seen.items() if who == person and now - when <= self.minutes * 60]
            here = self.here(device)
            if here["id"] != person and here["level"] == CONFIRMED:
                return here["level"]
            self.arrive(device, person, SEEN_TWICE if len(agree) > 1 else SEEN)
            return self.here(device)["level"]

    def leave(self, device: str) -> bool:
        """"I'm done": the device is everybody's again, or its owner's."""
        with self._lock:
            self._seen.pop(device, None)
            gone = self._here.pop(device, None) is not None
            self._forget_guests()
            return gone

    def here(self, device: Optional[str], heard: bool = False) -> dict:
        """{"id", "name", "level"} of who is at a device. ``heard``: something was
        said there now, so it hasn't been quiet."""
        with self._lock:
            now = self._here.get(device)
            if now and self._clock() - now[2] > self.minutes * 60:
                del self._here[device]
                self._forget_guests()
                now = None
            if now:
                if heard:
                    now[2] = self._clock()
                waiting = (self._everybody().get(now[0]) or {}).get("waiting")
                return {"id": now[0], "name": self.name(now[0]), "level": min(now[1], SAID) if waiting else now[1]}
            owner = self._whose(device)
            if owner and not self._everybody()[owner].get("waiting"):
                return {"id": owner, "name": self.name(owner), "level": OWN_DEVICE}
            return {"id": None, "name": None, "level": NOBODY}
