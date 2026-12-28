# <img src='https://raw.githubusercontent.com/emkay-voice/ovos-people-plugin/main/icon.png' card_color='#4A148C' width='50' height='50' style='vertical-align:bottom'/> People

Who is talking to OpenVoiceOS, and how sure we are. For a device everybody shares: the one in the
kitchen, in the classroom, in the meeting room or at the library. Made for [Emkay](https://emkay.ai), works on any OpenVoiceOS.

This is an alpha, and no more than the part that knows. Emkay Home doesn't have a page for it yet
([emkay-home#162](https://github.com/emkay-voice/emkay-home/issues/162)).

## The idea

Emil can say he is Emma. That is fine for hearing her radio, but not for answering her questions
with nonsense. So a skill gets to know both *who* it is and *how sure* that is, and decides for
itself what it takes. The whole plan is in [emkay#461](https://github.com/emkay-voice/emkay/issues/461).

| Level | | How |
|---|---|---|
| 0 | Nobody has said | the device is everybody's |
| 2 | Said a name | "It's Emma now", or a tap on her picture |
| 3 | Their own device | said once, where the devices are set up |
| 5 | Confirmed | three pictures in the right order, or somebody who looks after the place says so |

It wears off when it has been quiet for ten minutes, or with "I'm done".

No voices are recognised, and nothing leaves the device.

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

The whole sentence, and only names that are on the list. With two Emmas it asks for a tap on a picture.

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

## Without the control panel

The settings are in `~/.config/mycroft/mycroft.conf`, under `utterance_transformers` → `ovos-people-plugin`:

| Setting | Default | What it does |
|---|---|---|
| `minutes` | `10` | How long it can be quiet before the device is everybody's again |
| `show_people` | `true` | Whether a shared screen can show everybody to choose between. With `false` a person has to say their name |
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

## The bus

All in [docs/bus.yaml](https://github.com/emkay-voice/ovos-people-plugin/blob/main/docs/bus.yaml).
A satellite can only ask who is at itself, say who is there, and try the three pictures. The rest is
for the house: a message that came through HiveMind is refused.

| Message | Data |
|---|---|
| `ovos.people.get` | |
| `ovos.people.set` | `name`, and `id` to change somebody; `manages` (`true` for whoever looks after the place), `picture` |
| `ovos.people.remove` | `id` |
| `ovos.people.device.set` | `device`, `id` (none: everybody's) |
| `ovos.people.pictures.set` | `id`, `pictures`: three names |
| `ovos.people.vouch` | `device`, `id` |
| `ovos.people.here.get` | |
| `ovos.people.here.set` | `id` (none: I'm done) |
| `ovos.people.confirm` | `id`, `pictures` |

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
