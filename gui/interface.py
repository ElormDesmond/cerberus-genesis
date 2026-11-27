"""
Genesis Interface — "Neon Cyberdeck" HUD (PyQt6).

Phases 1-3 of DESIGN.md:
  1. Chrome + theme : frameless, translucent, always-on-top, draggable, custom
                      title bar, neon palette, monospace.
  2. Real stats     : CPU / RAM / NET from the Go sensor socket (psutil fallback).
                      No more fake random numbers.
  3. Atmosphere     : matrix-rain column, CRT scanline overlay, blinking cursor,
                      glitching Cerberus sigil, binary ticker.

Phase 4 (live console bridge from the brain) is stubbed via GenesisSignals +
append_log() so it can be wired in later without restructuring.
"""
import sys
import os
import socket
import json
import time
import random
import math

from PyQt6.QtWidgets import (
    QApplication, QWidget, QLabel, QVBoxLayout, QHBoxLayout, QTextEdit, QSizePolicy
)
from PyQt6.QtCore import Qt, QTimer, QPoint, pyqtSignal, QObject, QSize
from PyQt6.QtGui import QFont, QColor, QPainter, QPen, QBrush, QFontDatabase, QLinearGradient

import psutil

# --- Palette (neon on near-black) ---
VOID    = "#05060a"
PANEL   = "#0b0e16"
CYAN    = "#00fff7"
MAGENTA = "#ff2bd6"
GREEN   = "#39ff14"
AMBER   = "#ffb000"
RED     = "#ff3344"
DIM     = "#1b8f8a"

SOCKET_PATH = "/tmp/cerberus.sock"

SIGIL = [
    " ▄█▀█▄ ",
    " █◣ ◢█ ",
    " ▀█▄█▀ ",
]


def pick_mono_font() -> str:
    """First available hacker-grade monospace, else generic Monospace."""
    try:
        fams = set(QFontDatabase.families())
    except Exception:
        fams = set()
    for name in ["JetBrains Mono", "Fira Code", "Hack", "Source Code Pro",
                 "DejaVu Sans Mono", "Liberation Mono", "Monospace"]:
        if name in fams:
            return name
    return "Monospace"


def read_sensor():
    """(cpu%, ram%, source). Prefers the low-latency Go sensor socket."""
    try:
        if os.path.exists(SOCKET_PATH):
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(0.1)
                s.connect(SOCKET_PATH)
                data = s.recv(1024)
                if data:
                    st = json.loads(data.decode())
                    return (float(st.get("cpu_usage", 0)),
                            float(st.get("mem_usage", 0)), "go")
    except Exception:
        pass
    return psutil.cpu_percent(), psutil.virtual_memory().percent, "py"


# --------------------------------------------------------------------------- #
#  Phase 4 hook: a thread-safe channel for the brain to push log events.
# --------------------------------------------------------------------------- #
class GenesisSignals(QObject):
    log = pyqtSignal(str, str)      # (level, text)
    threat = pyqtSignal(str)        # ("LOW" | "MED" | "HIGH")
    quit = pyqtSignal()             # worker asks the app to shut down
    play_clicked = pyqtSignal()     # trigger TTS replay
    mic_clicked = pyqtSignal()      # trigger one-shot microphone capture
    mic_toggle = pyqtSignal()       # push-to-talk: flip the listener on/off
    speaking_state = pyqtSignal(bool) # True = talking, False = silent
    persona_activated = pyqtSignal(str) # CYBERPUNK, CHILL, etc.
    text_submitted = pyqtSignal(str)  # typed command from the orb input bar
    stop_speaking = pyqtSignal()      # interrupt: cut off current TTS playback


# --------------------------------------------------------------------------- #
#  Segmented neon stat bar (CPU / RAM / THREAT).
# --------------------------------------------------------------------------- #
class StatBar(QWidget):
    def __init__(self, label: str, segments: int = 10, parent=None):
        super().__init__(parent)
        self.label = label
        self.segments = segments
        self.value = 0.0          # 0..1
        self.text_override = None
        self.font_family = pick_mono_font()
        self.setFixedHeight(20)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_value(self, ratio: float, text: str = None):
        self.value = max(0.0, min(1.0, ratio))
        self.text_override = text
        self.update()

    def _color(self):
        if self.value < 0.6:
            return QColor(CYAN)
        if self.value < 0.85:
            return QColor(AMBER)
        return QColor(RED)

    def paintEvent(self, _):
        p = QPainter(self)
        f = QFont(self.font_family, 9)
        f.setBold(True)
        p.setFont(f)
        h = self.height()

        # label
        p.setPen(QColor(DIM))
        p.drawText(0, 0, 42, h, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.label)

        # segments
        seg_x = 46
        seg_w = 11
        gap = 3
        filled = round(self.value * self.segments)
        col = self._color()
        for i in range(self.segments):
            x = seg_x + i * (seg_w + gap)
            if i < filled:
                p.fillRect(x, 5, seg_w, h - 10, QBrush(col))
            else:
                p.fillRect(x, 5, seg_w, h - 10, QBrush(QColor("#13202a")))

        # value text
        txt = self.text_override if self.text_override is not None else f"{int(self.value * 100)}%"
        p.setPen(col)
        right_x = seg_x + self.segments * (seg_w + gap) + 6
        p.drawText(right_x, 0, self.width() - right_x, h,
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, txt)


# --------------------------------------------------------------------------- #
#  Matrix-rain strip (right edge).
# --------------------------------------------------------------------------- #
class MatrixRain(QWidget):
    GLYPHS = "01ｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾁﾂﾃﾄ012345789ABCDEF"

    def __init__(self, parent=None, width=84):
        super().__init__(parent)
        self.font_family = pick_mono_font()
        self.cell = 13
        self.setFixedWidth(width)
        self.cols = max(1, width // self.cell)
        self.rows = 0
        self.drops = [random.randint(-20, 0) for _ in range(self.cols)]
        self.grid = []
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._step)
        self.timer.start(70)

    def resizeEvent(self, _):
        self.rows = max(1, self.height() // self.cell)
        self.grid = [[" "] * self.rows for _ in range(self.cols)]

    def _step(self):
        if not self.grid:
            return
        for c in range(self.cols):
            self.drops[c] += 1
            r = self.drops[c]
            if 0 <= r < self.rows:
                self.grid[c][r] = random.choice(self.GLYPHS)
            if r > self.rows + random.randint(0, 8):
                self.drops[c] = random.randint(-15, -1)
        self.update()

    def paintEvent(self, _):
        if not self.grid:
            return
        p = QPainter(self)
        f = QFont(self.font_family, 9)
        p.setFont(f)
        for c in range(self.cols):
            head = self.drops[c]
            for r in range(self.rows):
                ch = self.grid[c][r]
                if ch == " ":
                    continue
                dist = head - r
                if dist == 0:
                    p.setPen(QColor(GREEN))           # bright head
                elif dist < 4:
                    p.setPen(QColor(CYAN))
                elif dist < 9:
                    p.setPen(QColor(DIM))
                else:
                    p.setPen(QColor("#0c2a2a"))       # faint tail
                    self.grid[c][r] = " " if random.random() < 0.05 else ch
                p.drawText(c * self.cell + 2, r * self.cell + self.cell, ch)


# --------------------------------------------------------------------------- #
#  Voice Pulse Visualizer (Neural Waveform).
# --------------------------------------------------------------------------- #
class PulseLine(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(40)
        self.active = False
        self.points = [0.0] * 60
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._update_pulse)
        self.timer.start(30) # ~33 FPS for smooth animation
        self.phase = 0.0
        self.amplitude = 0.0

    def set_active(self, active: bool):
        self.active = active

    def _update_pulse(self):
        self.phase += 0.25
        
        # Smoothly transition global amplitude
        target = 1.0 if self.active else 0.0
        self.amplitude = self.amplitude * 0.8 + target * 0.2
        
        # Simulate a neural "speech envelope" using multi-harmonic sine waves
        envelope = 0.0
        if self.amplitude > 0.01:
            # Rhythm of syllables: 0.4, 0.9, and 1.5 Hz components
            envelope = (
                0.5 * math.sin(self.phase * 0.4) + 
                0.3 * math.sin(self.phase * 0.9) + 
                0.2 * math.sin(self.phase * 1.5)
            )
            # rectify and scale
            envelope = abs(envelope) * self.amplitude

        for i in range(len(self.points)):
            # Per-point high-frequency vibration for "texture"
            vibe = 0.25 * math.sin(self.phase * 4.0 + i * 0.4)
            # Combine envelope and vibration
            # We fade the ends of the line to 0 for a cleaner look
            edge_fade = math.sin(math.pi * i / (len(self.points) - 1))
            self.points[i] = envelope * (0.7 + vibe) * edge_fade
            
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        h = self.height()
        mid = h / 2

        # Glowing Neon Green when active, Dim Teal when idle
        color_main = QColor(GREEN if self.active else DIM)
        
        if self.active:
            # Draw a subtle background glow path
            glow = QColor(GREEN)
            glow.setAlpha(40)
            p.setPen(QPen(glow, 6))
            self._draw_wave(p, w, h, mid, 1.1)

        p.setPen(QPen(color_main, 2))
        self._draw_wave(p, w, h, mid, 1.0)

    def _draw_wave(self, p, w, h, mid, scale):
        step = w / (len(self.points) - 1)
        
        from PyQt6.QtGui import QPainterPath
        path_top = QPainterPath()
        path_bot = QPainterPath()
        path_top.moveTo(0, mid)
        path_bot.moveTo(0, mid)
        
        for i in range(len(self.points)):
            x = i * step
            # Scale wave height based on points and widget height
            y_off = self.points[i] * (h * 0.4) * scale
            path_top.lineTo(x, mid - y_off)
            path_bot.lineTo(x, mid + y_off)
            
        p.drawPath(path_top)
        p.drawPath(path_bot)


# --------------------------------------------------------------------------- #
#  CRT scanline + vignette overlay (sits on top, transparent to mouse).
# --------------------------------------------------------------------------- #
class ScanlineOverlay(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.shimmer = 0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(90)

    def _tick(self):
        self.shimmer = (self.shimmer + 1) % 4
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setPen(Qt.PenStyle.NoPen)
        line = QColor(0, 0, 0, 60)
        for y in range(self.shimmer, self.height(), 4):
            p.fillRect(0, y, self.width(), 1, line)


# --------------------------------------------------------------------------- #
#  Clickable label (title-bar buttons).
# --------------------------------------------------------------------------- #
class ClickLabel(QLabel):
    clicked = pyqtSignal()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        e.accept()


# --------------------------------------------------------------------------- #
#  Main HUD window.
# --------------------------------------------------------------------------- #
class GenesisGUI(QWidget):
    def __init__(self):
        super().__init__()
        self.signals = GenesisSignals()
        self.signals.log.connect(self.append_log)
        self.signals.threat.connect(self.set_threat)

        self.font_family = pick_mono_font()
        self.start_time = time.time()
        self.cursor_on = True
        self.sigil_glitch = False
        self._last_net = psutil.net_io_counters()
        self._last_net_t = time.time()
        self._threat = "LOW"
        self.alert = False        # red border pulse when threat is MED/HIGH
        self._pulse = 0
        self._boot_queue = [
            ("sys", "PROJECT CERBERUS // bootloader"),
            ("sys", "mounting neural core ........ ok"),
            ("sys", "linking nervous system ...... ok"),
            ("sys", "memory engine online ........ ok"),
            ("ok", "GENESIS: standing by, Admin."),
        ]

        self.init_ui()
        self._start_timers()

    # ---- UI construction ---------------------------------------------- #
    def init_ui(self):
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(460, 610)  # Slightly increased height for pulse line

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 10, 14, 12)
        outer.setSpacing(6)

        outer.addLayout(self._build_titlebar())

        body = QHBoxLayout()
        body.setSpacing(8)
        body.addLayout(self._build_content(), 1)
        self.rain = MatrixRain(self)
        body.addWidget(self.rain)
        outer.addLayout(body, 1)

        # Pulse Line at the bottom
        self.pulse = PulseLine()
        outer.addWidget(self.pulse)
        self.signals.speaking_state.connect(self.pulse.set_active)

        # scanline overlay on top of everything
        self.overlay = ScanlineOverlay(self)
        self.overlay.resize(self.size())
        self.overlay.raise_()

    def _mono(self, size, bold=False):
        f = QFont(self.font_family, size)
        f.setBold(bold)
        return f

    def _build_titlebar(self):
        row = QHBoxLayout()
        row.setSpacing(10)

        title = QLabel("◤ CERBERUS")
        title.setFont(self._mono(11, True))
        title.setStyleSheet(f"color: {MAGENTA};")
        row.addWidget(title)

        self.ticker = QLabel("1010 0110")
        self.ticker.setFont(self._mono(9))
        self.ticker.setStyleSheet(f"color: {DIM};")
        row.addStretch(1)
        row.addWidget(self.ticker)

        # Audio Controls
        play_btn = ClickLabel("▶")
        play_btn.setToolTip("Replay last response")
        play_btn.setFont(self._mono(12))
        play_btn.setStyleSheet(f"color: {GREEN}; padding-right: 5px;")
        play_btn.clicked.connect(self.signals.play_clicked.emit)
        row.addWidget(play_btn)

        mic_btn = ClickLabel("🎤")
        mic_btn.setToolTip("Voice Input")
        mic_btn.setFont(self._mono(11))
        mic_btn.setStyleSheet(f"color: {AMBER}; padding-right: 5px;")
        mic_btn.clicked.connect(self.signals.mic_clicked.emit)
        row.addWidget(mic_btn)

        minb = ClickLabel("—")
        minb.setFont(self._mono(11, True))
        minb.setStyleSheet(f"color: {CYAN};")
        minb.clicked.connect(self.showMinimized)
        row.addWidget(minb)

        closeb = ClickLabel("✕")
        closeb.setFont(self._mono(11, True))
        closeb.setStyleSheet(f"color: {RED};")
        closeb.clicked.connect(QApplication.instance().quit)
        row.addWidget(closeb)
        return row

    def _build_content(self):
        col = QVBoxLayout()
        col.setSpacing(6)

        # identity row: sigil | info
        idrow = QHBoxLayout()
        idrow.setSpacing(12)
        self.sigil = QLabel("\n".join(SIGIL))
        self.sigil.setFont(self._mono(11, True))
        self.sigil.setStyleSheet(f"color: {MAGENTA};")
        idrow.addWidget(self.sigil)

        info = QVBoxLayout()
        info.setSpacing(1)
        self.lbl_id = QLabel("GENESIS // root@cerberus")
        self.lbl_id.setFont(self._mono(10, True))
        self.lbl_id.setStyleSheet(f"color: {CYAN};")
        self.lbl_status = QLabel("status: ◉ ONLINE   mode: STANDARD")
        self.lbl_status.setFont(self._mono(9))
        self.lbl_status.setStyleSheet(f"color: {GREEN};")
        self.lbl_uptime = QLabel("uptime: 00:00:00")
        self.lbl_uptime.setFont(self._mono(9))
        self.lbl_uptime.setStyleSheet(f"color: {DIM};")
        info.addWidget(self.lbl_id)
        info.addWidget(self.lbl_status)
        info.addWidget(self.lbl_uptime)
        info.addStretch(1)
        idrow.addLayout(info, 1)
        col.addLayout(idrow)

        # stat bars
        self.bar_cpu = StatBar("CPU")
        self.bar_ram = StatBar("RAM")
        self.bar_threat = StatBar("THR", segments=5)
        col.addWidget(self.bar_cpu)
        col.addWidget(self.bar_ram)

        netrow = QHBoxLayout()
        self.lbl_net = QLabel("NET ↑ 0.0K  ↓ 0.0K")
        self.lbl_net.setFont(self._mono(9, True))
        self.lbl_net.setStyleSheet(f"color: {CYAN};")
        netrow.addWidget(self.lbl_net)
        netrow.addWidget(self.bar_threat)
        col.addLayout(netrow)

        # console
        self.console = QTextEdit()
        self.console.setReadOnly(True)
        self.console.setFont(self._mono(9))
        self.console.setFrameStyle(0)
        self.console.setStyleSheet(
            f"background: {PANEL}; color: {CYAN};"
            f"border: 1px solid #11343a; border-radius: 3px; padding: 4px;"
        )
        col.addWidget(self.console, 1)
        # console is populated by the boot sequence (see _boot_step)

        # prompt
        self.prompt = QLabel("ADMIN@cerberus:~# ▊")
        self.prompt.setFont(self._mono(10, True))
        self.prompt.setStyleSheet(f"color: {GREEN};")
        col.addWidget(self.prompt)
        return col

    # ---- timers -------------------------------------------------------- #
    def _start_timers(self):
        self.t_stats = QTimer(self)
        self.t_stats.timeout.connect(self.update_stats)
        self.t_stats.start(1500)

        self.t_cursor = QTimer(self)
        self.t_cursor.timeout.connect(self._blink_cursor)
        self.t_cursor.start(530)

        self.t_ticker = QTimer(self)
        self.t_ticker.timeout.connect(self._tick_ticker)
        self.t_ticker.start(220)

        self.t_glitch = QTimer(self)
        self.t_glitch.timeout.connect(self._glitch_sigil)
        self.t_glitch.start(700)

        self.t_alert = QTimer(self)
        self.t_alert.timeout.connect(self._pulse_alert)
        self.t_alert.start(120)

        self.t_boot = QTimer(self)
        self.t_boot.timeout.connect(self._boot_step)
        self.t_boot.start(150)

        self.set_threat(self._threat)   # show LOW, not a bare 0%
        self.update_stats()

    def _boot_step(self):
        if self._boot_queue:
            level, text = self._boot_queue.pop(0)
            self.append_log(level, text)
        else:
            self.t_boot.stop()

    def _pulse_alert(self):
        if self.alert:
            self._pulse = (self._pulse + 1) % 20
            self.update()

    # ---- behaviour ----------------------------------------------------- #
    def update_stats(self):
        cpu, ram, src = read_sensor()
        self.bar_cpu.set_value(cpu / 100.0)
        self.bar_ram.set_value(ram / 100.0)

        now = time.time()
        cur = psutil.net_io_counters()
        dt = max(0.001, now - self._last_net_t)
        up = (cur.bytes_sent - self._last_net.bytes_sent) / dt / 1024
        down = (cur.bytes_recv - self._last_net.bytes_recv) / dt / 1024
        self._last_net, self._last_net_t = cur, now
        self.lbl_net.setText(f"NET ↑{up:5.1f}K ↓{down:6.1f}K")

        up_s = int(now - self.start_time)
        self.lbl_uptime.setText(
            f"uptime: {up_s // 3600:02d}:{(up_s % 3600) // 60:02d}:{up_s % 60:02d}"
            f"   [{src}]"
        )

    def _blink_cursor(self):
        self.cursor_on = not self.cursor_on
        self.prompt.setText("ADMIN@cerberus:~# " + ("▊" if self.cursor_on else " "))

    def _tick_ticker(self):
        self.ticker.setText(" ".join(
            "".join(random.choice("01") for _ in range(4)) for _ in range(2)
        ))

    def _glitch_sigil(self):
        if random.random() < 0.25:
            glitched = []
            for line in SIGIL:
                chars = list(line)
                for _ in range(random.randint(1, 2)):
                    i = random.randrange(len(chars))
                    chars[i] = random.choice("▓▒░█◢◣")
                glitched.append("".join(chars))
            self.sigil.setText("\n".join(glitched))
            self.sigil.setStyleSheet(f"color: {CYAN};")
        else:
            self.sigil.setText("\n".join(SIGIL))
            self.sigil.setStyleSheet(f"color: {MAGENTA};")

    # ---- phase-4 hooks ------------------------------------------------- #
    def append_log(self, level: str, text: str):
        colors = {"info": CYAN, "ok": GREEN, "warn": AMBER, "alarm": RED,
                  "sys": MAGENTA, "say": GREEN}
        marks = {"info": ">", "ok": ">", "warn": "!", "alarm": "✗",
                 "sys": "»", "say": ">"}
        c = colors.get(level, CYAN)
        m = marks.get(level, ">")
        self.console.append(
            f'<span style="color:{c}">{m} {text}</span>'
        )
        self.console.verticalScrollBar().setValue(
            self.console.verticalScrollBar().maximum()
        )

    def set_threat(self, level: str):
        self._threat = level
        ratio = {"LOW": 0.2, "MED": 0.6, "HIGH": 1.0}.get(level, 0.2)
        self.bar_threat.set_value(ratio, text=level)
        self.alert = level in ("MED", "HIGH")
        if not self.alert:
            self._pulse = 0
        self.update()

    # ---- painting / chrome -------------------------------------------- #
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect().adjusted(2, 2, -2, -2)

        # translucent body
        p.setPen(Qt.PenStyle.NoPen)
        bg = QColor(VOID)
        bg.setAlpha(235)
        p.setBrush(QBrush(bg))
        p.drawRoundedRect(rect, 8, 8)

        # neon border (double-stroke glow). Pulses red in alert mode.
        if self.alert:
            tri = abs(self._pulse - 10) / 10.0          # 0..1 triangle wave
            border = QColor(RED)
            glow = QColor(RED)
            glow.setAlpha(int(60 + 140 * (1.0 - tri)))
            glow_w = 3 + 3 * (1.0 - tri)
        else:
            border = QColor(CYAN)
            glow = QColor(CYAN)
            glow.setAlpha(70)
            glow_w = 3
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(glow, glow_w))
        p.drawRoundedRect(rect, 8, 8)
        p.setPen(QPen(border, 1))
        p.drawRoundedRect(rect, 8, 8)

    def resizeEvent(self, e):
        if hasattr(self, "overlay"):
            self.overlay.resize(self.size())
            self.overlay.raise_()
        super().resizeEvent(e)

    # ---- drag-to-move -------------------------------------------------- #
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag = e.globalPosition().toPoint()

    def mouseMoveEvent(self, e):
        if e.buttons() == Qt.MouseButton.LeftButton and hasattr(self, "_drag"):
            d = e.globalPosition().toPoint() - self._drag
            self.move(self.x() + d.x(), self.y() + d.y())
            self._drag = e.globalPosition().toPoint()


def run_gui():
    # Allow standalone launch: ensure project root is importable.
    sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    app = QApplication(sys.argv)
    ex = GenesisGUI()
    ex.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    run_gui()
