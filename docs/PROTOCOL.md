# How Kreo Swarm Lighting talks to the keyboard

These notes are for anyone who wants to build on this work or port it to
another app. Kreo hasn't published the protocol. Everything here was worked
out from community research on the AULA F75 family (which the Swarm is based
on) and checked on a real Swarm.

## Devices

| Link | USB IDs | Lighting |
|---|---|---|
| USB cable | `258A:010C` (product string "Kreo Swarm") | ✔ live frames |
| 2.4 GHz receiver | `3554:FA09` | ⚠ live frames, but heavy packet loss: not recommended |
| Bluetooth | `3554:FA08` / `3554:FA07` | ✘ no lighting channel |

## USB: live frames

The lighting interface is the HID collection whose feature reports are 520
bytes (interface 1, collection 6 on Windows). Each frame is one feature
report:

```text
06 08 00 00 01 00 7A 01 | R G B × 126 LEDs | zero padding to 520 bytes
```

- LED `n` is at byte `8 + 3n`. There are 126 slots; 82 have an LED.
- Frames are not stored. About two seconds after the last frame, the keyboard
  goes back to its own effect, so nothing needs to be restored when the app
  quits or crashes.
- Each send takes about 12 ms. The app sends 30 frames a second by default
  (up to 40 can be chosen). While a frame doesn't change, it repeats it every
  0.25 s.
- **Sending frames back to back (about 80 a second) crashed the firmware**,
  which then reset itself. The app never starts a frame less than 22 ms after
  the previous one. The gap is measured from start to start; measuring from
  the end of the previous send caps 30 fps at about 27.
- hidapi returns `-1` from `send_feature_report` on failure instead of
  raising, so the result must be checked.

## USB: reading the key table

Request `06 83 00 00 01 00 00 02` as a feature report, then read the reply.
The 512-byte block that follows the header holds one 4-byte record per LED
slot and ends with the marker `5A A5`. The records hold whatever the key was
remapped to in Kreo's software: a plain key, a modifier, a shortcut (such as
Win+L) or a media key. This app uses the table so that remapped keys light
where they physically are.

The 128-byte config block is read with command `0x84` and has the same
marker. This app never writes either block.

## Key positions

The LED numbering follows the switch matrix: six slots per column, one per
row. The Swarm's right-hand side differs from the F75. Every index below was
confirmed with live test patterns on a real board.

| Key | LED | Key | LED |
|---|---|---|---|
| Esc | 0 | F12 | 78 |
| Key right of F12 | 84 | Key above Page Up | 91 |
| Page Up | 92 | Page Down | 93 |
| End | 94 | Right Shift | 82 |
| Up | 88 | Left | 83 |
| Down | 89 | Right | 95 |
| Right Alt | 53 | Fn | 59 |
| Right Ctrl | 65 | Knob | 90 (no LED) |

Slots 70, 71, 77, 85, 86, 87 and 90 have no LED. The full map is in
[`src/kreo_backlight/core/layout.py`](../src/kreo_backlight/core/layout.py).

## 2.4 GHz receiver

The receiver uses 20-byte output reports with ID `0x13`:

```text
[0] 0x13  [1] command  [2] packet count  [3] packet index
[4] (sub-command << 4) | payload length  [5..18] payload  [19] checksum
```

The checksum is the sum of bytes 0 to 18, modulo 256. Live frames use command
`0x88`, sub-command 1. The payload lists colour groups as
`R G B count led led …`, at most 126 bytes per frame. Busy frames are reduced
to fewer shared colours so they fit. Packets are sent 5 ms apart, at about 14
frames a second. This follows the format used by the open-source Lumen75
project for AULA-family receivers.
**In practice, too many packets are lost over the receiver, so animations
stutter and look ugly.** The app supports the receiver, but recommends the
USB cable. The app also switches to the cable automatically as soon as it's
plugged in.

## Key presses

Typing reactions use Windows Raw Input, which observes keys without sitting in
front of them, so it can't add input lag. Events are filtered to the Swarm's
own device, and keys typed by software are ignored. Raw Input reports what a
key sends after Kreo's remapping, so the key table above is used to find the
key that was physically pressed. Shortcut keys (several codes in one report)
are recognised as the single key that sent them.

## References

- [DeetsRGB: BY Tech / SinoWealth `258A:010C` HID protocol](https://github.com/deets-137/DeetsRGB/blob/main/docs/protocol.md)
- [Aula-Manager: 2.4 GHz receiver protocol](https://github.com/free-soldier28/Aula-Manager/blob/main/docs/PROTOCOL.md)
- [OpenAula: F75 key matrix and live-stream notes](https://github.com/not-ayan/openaula)
- [Lumen75: live animation over the receiver](https://github.com/whiskey00/lumen75)
- [Kreo Swarm RGB research](https://github.com/PratyushKumar16/Kreo-Swarm-RGB)
