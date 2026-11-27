# Genesis Interface — "Neon Cyberdeck" Design Plan

Aesthetic: hardcore hacker / cyberpunk. Neon on near-black, CRT scanlines,
glitch text, a falling matrix-rain column, and a three-headed Cerberus sigil.
Genesis IS the cyberdeck — the interface reads like a live intrusion console.

Built as the PyQt6 frameless desktop overlay (`gui/interface.py`), with the
terminal TUI (`main.py`, rich) re-themed to match.

---

## 1. Target window (the thing we're building)

```
┌─[ CERBERUS ]──────────────────────────[ _ ][ x ]─┐
│ ╔═══════╗                                  1 0 1 0 │
│ ║ ▄█▀█▄ ║  GENESIS // root@cerberus        0 1 1 0 │
│ ║ █◣ ◢█ ║  status: ◉ ONLINE  mode: STANDARD 1 1 0 1│
│ ║ ▀█▄█▀ ║  uptime: 00:14:22                 0 0 1 0│
│ ╚═══════╝                                  1 0 0 1 │
│ ───────────────────────────────────────── 0 1 0 1 │
│  CPU ▰▰▰▰▰▱▱▱▱▱ 47%    NET ↑1.2M ↓8.4M     1 1 1 0 │
│  RAM ▰▰▰▱▱▱▱▱▱▱ 31%    THREAT ▰▱▱▱▱ LOW     0 1 0 0 │
│ ┌─ console ──────────────────────────────┐ 1 0 1 1 │
│ │ > reflex scan complete — 5 ports open  │ 0 0 1 0 │
│ │ ! /home/…/.env exposed                 │ 1 1 0 1 │
│ │ > fact synthesized: project=Cerberus   │ 0 1 1 0 │
│ │ GENESIS: All quiet, Admin.             │ 1 0 0 1 │
│ └────────────────────────────────────────┘ 0 1 0 1 │
│ ADMIN@cerberus:~# ▊                         1 1 0 0 │
└────────────────────────────────────────────────────┘
        ▒▒ scanline overlay ▒▒   right edge = matrix rain
```

Frameless, translucent (~92% opacity), always-on-top, draggable (drag logic
already exists). Default ~440×560, anchored top-right.

---

## 2. Visual identity

Palette (neon on near-black):
| Token        | Hex        | Use                                  |
|--------------|------------|--------------------------------------|
| bg-void      | `#05060a`  | window background                    |
| bg-panel     | `#0b0e16`  | console / panel fills                |
| cyan         | `#00fff7`  | primary text, frames, prompt         |
| magenta      | `#ff2bd6`  | accents, headers, Cerberus sigil     |
| green        | `#39ff14`  | success / "online" / OK log lines    |
| amber        | `#ffb000`  | warnings                             |
| red          | `#ff3344`  | alarms, THREAT high, alert border    |
| dim          | `#1b8f8a`  | scanlines, inactive, matrix-rain tail|

Typography: `JetBrains Mono` → `Fira Code` → `Hack` → `Monospace` fallback.
Glow via subtle text-shadow / layered semi-transparent draws.

---

## 3. Components

1. **Title bar** — `┌─[ CERBERUS ]─…─[ _ ][ x ]┐`; custom min/close glyphs
   (frameless has none); drag-to-move; double-click to collapse to a thin strip.
2. **Cerberus sigil** — ASCII three-headed hound, magenta, glitches every few
   seconds (RGB-split flicker). The brand mark.
3. **Identity block** — `GENESIS // root@cerberus`, live status dot, current
   `/mode`, uptime.
4. **Live HUD bars** — CPU / RAM / NET / THREAT. **Real data from the Go sensor
   socket** (`sys_tools._read_go_sensor`) — this replaces the current fake
   `random.randint` "stability" numbers. Bars shift cyan→amber→red with load.
5. **Console log** — scrolling event feed: scan results, errors, learned facts,
   Genesis replies. Color-coded by severity (`>` info cyan, `!` warn amber,
   `✗` alarm red, `GENESIS:` green). This is the upgraded HUD pane.
6. **Matrix-rain column** — right edge, falling katakana + binary glyphs, head
   bright cyan fading to dim. Pure atmosphere.
7. **Prompt line** — `ADMIN@cerberus:~# ` with a blinking block cursor.
8. **Effects layer** (`paintEvent`) — CRT scanlines (semi-transparent
   horizontal lines), faint vignette, occasional full-frame glitch jitter.
9. **Alert mode** — when a scan finds issues, border pulses red and THREAT
   climbs; console auto-scrolls to the alarm.

---

## 4. Animations (QTimer-driven)

| Effect              | Cadence  |
|---------------------|----------|
| Matrix rain step    | ~60 ms   |
| Blinking cursor     | 530 ms   |
| Live stats refresh  | 1.5 s (real, from Go sensor) |
| Sigil glitch flick  | 3–6 s    |
| Scanline shimmer    | ~80 ms   |
| Alert border pulse  | 250 ms (only in alert mode) |

---

## 5. Integration — wiring GUI ↔ brain (the real work)

Today `interface.py` is standalone with fake stats and isn't launched by
`main.py`. To make it a live HUD:

- **Stats**: GUI polls `sys_tools._read_go_sensor()` directly on its timer →
  real CPU/RAM. (NET via psutil counters; THREAT derived from last scan.)
- **Event bridge**: a `QObject` with a `pyqtSignal(str, str)` (`level, text`).
  The brain/main loop emits log events (reply produced, scan done, error
  caught, fact learned); the GUI appends them to the console thread-safely.
- **Threading**: Qt needs its own event loop. Cleanest split — run the PyQt
  HUD on the main thread and the rich chat loop on a worker thread (or vice
  versa), communicating only via the signal/queue. A `--gui` flag on `main.py`
  decides whether the HUD launches alongside the terminal.

---

## 6. Terminal re-theme (free win, matches the deck)

Recolor `main.py`'s rich UI to the same palette: cyan/magenta banner instead of
green, `┌─[ CERBERUS ]─` framing, a binary ticker, a short glitchy boot
sequence, and severity-colored output. Low effort, high payoff.

---

## 7. Build phases

1. **Chrome + theme** — frameless window, title bar, drag, palette, fonts.
2. **Real stats** — kill `random`, wire Go-sensor HUD bars.
3. **Atmosphere** — matrix rain + scanline `paintEvent` + blinking cursor.
4. **Console bridge** — signal from brain → live color-coded log.
5. **Glitch + alert** — sigil glitch, alert-mode border pulse, boot sequence.
6. **Terminal re-theme** — recolor rich TUI to match.

Phases 1–3 give a striking standalone HUD fast; 4–5 make it *live*; 6 unifies
the look.
