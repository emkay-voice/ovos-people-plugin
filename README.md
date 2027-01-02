# <img src='https://raw.githubusercontent.com/emkay-voice/ovos-people-plugin/main/icon.png' card_color='#4A148C' width='50' height='50' style='vertical-align:bottom'/> People

Who is talking to OpenVoiceOS, and how sure we are. For a device everybody shares: the one in the
kitchen, in the classroom, in the meeting room or at the library. Made for [Emkay](https://emkay.ai), works on any OpenVoiceOS.

This is an alpha. In [Emkay Home](https://github.com/emkay-voice/emkay-home)
it has a page: *Emkays* → *People*.

## The idea

Emil can say he is Emma. That is fine for hearing her radio, but not for answering her questions
with nonsense. So a skill gets to know both *who* it is and *how sure* that is, and decides for
itself what it takes. The whole plan is in [emkay#461](https://github.com/emkay-voice/emkay/issues/461).

| Level | | How |
|---|---|---|
| 0 | Nobody has said | the device is everybody's |
| 2 | Said a name | "It's Emma now", or a tap on her picture |
| 3 | Their own device | said once, where the devices are set up |
| 3, 4 | Recognised | by another plugin, if you add one: 4 when two of them agree |
| 5 | Confirmed | three pictures in the right order, or somebody who looks after the place says so |

It wears off when it has been quiet for ten minutes, or with "I'm done".

It doesn't recognise voices or faces itself, and nothing leaves the device. Another plugin can, see
[Other ways to know](#other-ways-to-know).

## Not only a family

| | Who is on the list | |
|---|---|---|
| At home | the family | a parent looks after it |
| A school | the pupils | the teacher does, and can ask that everybody confirms first |
| A company | those who work there | `show_people` off, so a visitor in the meeting room doesn't see everybody's names |
| A library | the staff, or nobody | those who come in are nobody: nothing is asked, and nothing is kept |

Everything has to work for nobody. Being on the list only adds to it.

## Examples

- "It's Emma now"
- "I'm Emma"
- "I'm done"
- "Hi, I'm Peter"

The whole sentence, and only names that are on the list. With two Emmas it asks for a tap on a picture.

## Somebody new

When somebody says who they are, and there is nobody by that name, Emkay gets to know them:

> "Hi, I'm Peter."
> "Hi Peter! We haven't met. Shall I remember you?"
> "Yes."
> "How old are you? You can also say skip."
> "Nine."
> "Then I know. Hi Peter!"

- **Only sentences that are clearly a name**: "my name is Peter", "Hi, I'm Peter", "I'm called Peter". Not
  "I'm Peter" alone, or there would be a Hungry on the list. One or two words, and not a word like *tired* or *back*.
- It says the name back, since names are often heard wrong. "No, my name is Petra" puts it right, and so can the page.
- **"No"**, and Peter is a guest: he is Peter until he is done, or it has been quiet, and then he is forgotten.
- **The age can be skipped.** It is kept as the year of birth, so it is still right next year. A skill that needs
  more, like a grade, asks itself.
- Somebody who added himself never looks after the place, whatever age he says. That is given on the page.
- One new person at a device at a time: after one, the next has to wait ten minutes.
- Anything else said in the middle goes on to the skills as usual. After "yes" he is remembered, without an age.
- On a device that thinks for itself, the house remembers him, as it is the house's list.
- **In a school or a gym** somebody who looks after the place says yes first (`new_people`: `"approve"`).
  Until then Peter is no more than somebody who said his name, others can't choose him on a screen, and
  he waits on the house's page. Nobody said yes in thirty days, and he is forgotten.

So far in English and Danish. Choosing the three pictures, and "forget me", come later.

## Turn it on

It has two parts, both in `~/.config/mycroft/mycroft.conf`: the one that hears who it is, and the
one that says hello. Put `ovos-people-pipeline-plugin` first in the pipeline you have, and keep the rest:

```json
{
  "utterance_transformers": {
    "ovos-people-plugin": {}
  },
  "intents": {
    "pipeline": [
      "ovos-people-pipeline-plugin",
      "…"
    ]
  }
}
```

Restart OpenVoiceOS afterwards. Nothing happens before there is somebody on the list.

## On the screen

With [ovos-gui-web](https://github.com/emkay-voice/ovos-gui-web) as the screen, put `badge:people` among its corners. Any distribution can:
the screen only draws the badge, and this plugin says what is on it.

- **The badge** shows who is here, with their picture. When nobody has said, it is a faint little group, and without a list it isn't there.
- **A tap** asks *Who is here?* Tap yourself, or *Everybody* when you are done. That is no more than saying it.
- **It really is me** shows sixteen pictures. Tap your three in the right order, and it is confirmed. The screen shows how many you
  have tapped, and not which.
- **A skill that needs to be sure** sends `ovos.people.confirm.ask`, and hears whether anybody was asked. *Not now* is a fine answer.

With `show_people` off, nobody's name is shown but that of whoever is here, and you say yours.

The three pictures are among these: cat, dog, fox, bear, rabbit, owl, fish, frog, flower, tree, sun, moon, star, boat, ball, book.

## The same person somewhere else

The people are often known somewhere already: as persons in Home Assistant, Homey or Hubitat, or as
phones the network scanner follows. Nobody should have to type them in again, and "is Emma home?",
"tell me when Emma comes home" and "leave a message for Emma" should all be about the same Emma.

This plugin asks, when it is asked itself:

- **the home** – [ovos-PHAL-plugin-home](https://github.com/emkay-voice/ovos-PHAL-plugin-home), which gathers the persons of the hubs
- **the network scanner** – [ovos-PHAL-plugin-network-scanner](https://github.com/emkay-voice/ovos-PHAL-plugin-network-scanner), and the phones it follows

Neither has to be there. Without them there is simply nobody to offer.

- **Offered, never added.** `ovos.people.known.get` says who they know and isn't on the list yet. Somebody says
  yes: *add*, *that is Emma*, or *don't ask again*.
- **Never put together by the name alone.** There can be two Emmas. It suggests the one person of the same name,
  or whose name is in the phone's ("Emma's iPhone"), and somebody says yes. With two, it suggests nobody.
- **A phone is never somebody new.** Half the phones are called iPhone. It is only linked to somebody on the list.
- **One source, one person.** Emma can have a person in Home Assistant, a phone and a tablet.
- **Nothing is written back**, and a name or picture changed here isn't changed by the source.
- **Home or away, from all of them.** Home if one says so, away if all that know say so. `ovos.people.arrived` and
  `ovos.people.left` are said when the person as a whole came or went: Emma's phone may run flat while Home
  Assistant knows she is home.
- **Never who is standing here.** That Emma's phone is on the wifi doesn't mean it is Emma in the kitchen. A link
  changes no level, and links are never sent to a satellite or a device that thinks for itself.

Removed from the list, and their links aren't offered again at once.

## Without the control panel

The settings are in `~/.config/mycroft/mycroft.conf`, under `utterance_transformers` → `ovos-people-plugin`:

| Setting | Default | What it does |
|---|---|---|
| `minutes` | `10` | How long it can be quiet before the device is everybody's again |
| `show_people` | `true` | Whether a shared screen can show everybody to choose between. With `false` a person has to say their name |
| `new_people` | `"ask"` | `"approve"`: somebody new waits until somebody who looks after the place says yes. For a school or a gym. `"off"`: nobody new is met. For a company, where somebody else makes the list, and a library, where nobody is remembered |
| `ask_age` | `true` | `false`: somebody new isn't asked how old they are. For a company |
| `verifiers` | `{}` | Other plugins that may say who it is, see [Other ways to know](#other-ways-to-know) |
| `file` | `""` | Where the people are kept. Empty: `~/.local/share/ovos-people-plugin/people.json` |

For example, half an hour:

```json
{
  "utterance_transformers": {
    "ovos-people-plugin": {
      "minutes": 30
    }
  }
}
```

Restart OpenVoiceOS afterwards.

The people themselves are set over the bus, see below.

## For a skill

`ovos.people.get` has each person's `age` (or `null`), `added` (`"self"` for somebody who said "Hi, I'm Peter"),
`waiting` (`true` until somebody who looks after the place said yes) and `links` (the same person somewhere else).

Is Emma home? Ask `ovos.people.home.get` with her id: `home` is `true`, `false`, or `null` when nobody knows. To
hear when she comes home, listen for `ovos.people.arrived` and `ovos.people.left`.

Every sentence has these in its message's `context`:

| | |
|---|---|
| `auth_level` | 0, 2, 3 or 5, as above |
| `user_id` | the person's id here, or `null` |
| `user_name` | the person's name, or `null` |

```python
who = message.context
if who.get("auth_level", 0) >= 3:
    ...    # it is Emma: her results, her calendar
elif who.get("user_id"):
    ...    # somebody says so: what she likes, but change nothing of hers
```

- Without them there is no list of people. Work as you always have.
- They are written by this plugin on **every sentence**, over whatever the sender put there. Other
  messages, like a tap on the screen, carry what the sender wrote, so don't trust them there.
- The names and levels are those of OVOS' proposal
  [USER-ID-1](https://github.com/OpenVoiceOS/architecture/issues/53). It isn't decided, so they may change.

## Which device it is

A device's own word isn't taken for it. hivemind-core writes on each message which of its clients
it came from, and that is the device here: `hive:7`. A client that tries to look like another one is
no device at all, and nobody is there. On a device with its own brain it is `local`.

## A device that thinks for itself, in a house

A tablet can think for itself and still be part of a house, with
[ovos-PHAL-plugin-peers](https://github.com/emkay-voice/ovos-PHAL-plugin-peers) (0.3.13 or newer) and this plugin on both.
Then it has the house's people:

- "It's Emma now" is understood on the tablet, also when the house can't be reached.
- The house is told who is there, and can say whose the tablet is, or who is at it. There it is `peer:<device>`.
- Only the house changes its list. The tablet gets names, pictures and who looks after the place – never the three
  pictures themselves. With `show_people` off it gets nobody but its owner and whoever is there.
- Until somebody has said who they are, or the house has said whose it is, the tablet's skills hear nothing about
  people. It may be somebody's own phone, and it works as it did before.

## Other ways to know

A voice, a face, a fingerprint, a card, a yes on a phone after scanning a QR code – this plugin does
none of them, and has room for all of them. Whoever wants one makes a plugin that finds out who it is and sends:

```python
Message("ovos.people.recognised", {"device": "hive:7", "id": "3f9a", "by": "my-voice-plugin"})
```

It counts only when you have turned it on here, and for no more than you say:

```json
{
  "utterance_transformers": {
    "ovos-people-plugin": {
      "verifiers": {
        "my-voice-plugin": "seen",
        "my-fingerprint-plugin": "proved"
      }
    }
  }
}
```

- **`seen`**: it thinks so, and it can be wrong. A voice or a face. Level 3, and 4 when two different
  ones agree. It never takes the place from somebody who is confirmed.
- **`proved`**: they did something only they can. A fingerprint, a card, a yes on their own phone. Level 5.

If you make one:

- `ovos.people.get` has everybody's ids. Keep your prints under those, never under the names.
- When you hear `ovos.people.removed`, delete what you have about that person.
- **Voices, faces and fingerprints stay at home.** They are about the body and can't be changed like a
  password. Find out who it is on the device or in the house, and send only the id. Don't use one with a
  house on a rented server, and ask those it is about – for children, their parents.

## The bus

All in [docs/bus.yaml](https://github.com/emkay-voice/ovos-people-plugin/blob/main/docs/bus.yaml).
A satellite can only ask who is at itself, say who is there, and try the three pictures. The rest is
for the house: a message that came through HiveMind is refused.

| Message | Data |
|---|---|
| `ovos.people.get` | |
| `ovos.people.set` | `name`, and `id` to change somebody; `manages` (`true` for whoever looks after the place), `picture`, `born` (a year), `sources` (linked at once) |
| `ovos.people.remove` | `id` |
| `ovos.people.device.set` | `device`, `id` (none: everybody's) |
| `ovos.people.pictures.set` | `id`, `pictures`: three names |
| `ovos.people.approve` | `id`: yes to somebody who is waiting |
| `ovos.people.vouch` | `device`, `id` |
| `ovos.people.recognised` | `device`, `id`, `by` |
| `ovos.people.here.get` | |
| `ovos.people.here.set` | `id` (none: I'm done) |
| `ovos.people.confirm` | `id`, `pictures` |
| `ovos.people.confirm.ask` | |
| `ovos.people.known.get` | |
| `ovos.people.link` | `id`, `sources`: like `["homeassistant:person.emma", "netscan:a4c3f0e1b2d9"]` |
| `ovos.people.unlink` | `id`, `source` |
| `ovos.people.known.ignore` | `sources` |
| `ovos.people.home.get` | `id` |

## How safe is it

Safe enough to keep a brother out of the maths lessons, not for a front door. Someone can look over
Emma's shoulder and see the three pictures, so they are easy to change. Five wrong tries at a device
and it takes a break, longer each time. Keep a real password on what matters.

If the file with the people can't be read, nobody is confirmed until it is put right, and it isn't
written over.

## Languages

ca-ES, da-DK, de-DE, en-US, es-ES, eu-ES, fr-FR, gl-ES, it-IT, nb-NO, nl-NL, pt-BR, pt-PT, sv-SE.
All but Danish and English are machine translated; corrections are welcome.

## Category
**Configuration**

## Tags
#people #family #school #users

## Questions and ideas

Ask, share an idea or show what you made in [Store & Skills](https://github.com/orgs/emkay-voice/discussions/categories/store-skills) in Emkay's discussions – reading needs no account. Something that doesn't work goes in this repo's [issues](https://github.com/emkay-voice/ovos-people-plugin/issues).

## License

Apache-2.0. Made by [emkay-voice](https://github.com/emkay-voice), maintained by Andreas Lorensen.
