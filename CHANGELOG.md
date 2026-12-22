# Changelog

## 2.0.0

A complete rewrite. Every effect is now drawn by the app and streamed live.
The keyboard's built-in animations aren't used, and nothing is written to its
memory.

### New

- 17 effects and 6 typing reactions, each with its own settings.
- 16 ripple styles, including fire, lava, water, frost, electric, galaxy and
  shockwave.
- A live preview of the keyboard. Click a key in the preview to try the
  typing reaction.
- Profiles, a tray icon, start with Windows, and a portable build.
- The lights turn off when the PC is idle, locked or its screen is off.
- Automatic reconnection after unplugging, sleep or a keyboard reset.
- The app reads the keyboard's key table, so remapped keys light where they
  are.
- A key tester, and colour accuracy settings.

### Fixed from 0.1

- **12 keys lit the wrong LED or none.** Up lit Right Shift, Down lit Left,
  Right lit Down and Right Alt lit Fn. Left, Right Shift, Delete, Page Up,
  Page Down and Right Ctrl lit nothing, and End and Print Screen weren't
  mapped. 0.1 used the AULA F75's map, which doesn't match the Swarm's right
  side.
- **Remaps and non-US layouts lit the wrong keys.** Keys were matched by
  Windows key code.
- **A Python low-level keyboard hook** sat in front of every key press, which
  could add input lag. It also reacted to every keyboard and to software-typed
  keys.
- **The stream paused while any key was held**, and froze for good if a key
  release was missed (for example after Win+L).
- **Ripples were stretched.** Distances used the switch matrix instead of key
  positions.
- **Failed sends went unnoticed**, so 0.1 never reconnected.
- **0.1 wrote the keyboard's settings memory** every time ripples started or
  stopped, and left the keyboard in per-key mode after a crash.
- **2.4 GHz writes had no pacing**, and each change reset the colours of other
  effects.
- **The window froze** during USB work. It wasn't DPI-aware, kept a console
  window open, and saved no settings.

## 0.1.0

First version. It used the keyboard's onboard effects, plus software ripples
over USB.
