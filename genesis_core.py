import sys
import os
import subprocess
import webbrowser
import random
import math
from PyQt6.QtWidgets import QApplication, QWidget, QVBoxLayout, QTextEdit, QMenu, QLineEdit
from PyQt6.QtCore import Qt, QPoint, QTimer, pyqtProperty, QPropertyAnimation, QEasingCurve, pyqtSignal
from PyQt6.QtGui import QPainter, QColor, QPen, QRadialGradient, QAction, QCursor, QPainterPath

from gui.interface import GenesisSignals


class CommandInput(QWidget):
    """A frameless neon command bar that pops up by the orb so Genesis can be
    driven by typing, not just voice/terminal. Enter submits, Escape dismisses."""
    submitted = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("ADMIN@CERBERUS:~#  type a command — Enter to send, Esc to close")
        self.edit.setStyleSheet("""
            QLineEdit {
                background-color: rgba(8, 10, 16, 235);
                color: #00fff7;
                border: 1px solid #00fff7;
                border-radius: 6px;
                padding: 10px 14px;
                font-family: monospace;
                font-size: 13px;
                selection-background-color: rgba(0, 255, 247, 70);
            }
            QLineEdit:focus { border: 1px solid #ff2bd6; }
        """)
        self.edit.returnPressed.connect(self._submit)
        layout.addWidget(self.edit)
        self.resize(440, 46)

    def _submit(self):
        text = self.edit.text().strip()
        self.edit.clear()
        self.hide()
        if text:
            self.submitted.emit(text)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.edit.clear()
            self.hide()
        else:
            super().keyPressEvent(event)

    def focusOutEvent(self, event):
        # Dismiss if the user clicks away.
        self.hide()
        super().focusOutEvent(event)

class GenesisCore(QWidget):
    """The master Genesis AI interactive desktop core — V3 Sentient Integration."""
    def __init__(self):
        super().__init__()
        self.signals = GenesisSignals()
        
        # Base Configuration
        self._drag_active = False
        self._drag_offset = QPoint()
        self._hover_active = False
        self._speaking = False
        self._threat_level = "LOW"
        self._persona_mode = "NEON"
        
        # Sizing Constants (extra headroom so the graduated rim never clips)
        self.MIN_SIZE = 220
        self.MAX_SIZE = 520
        self._current_size = self.MIN_SIZE

        # Aesthetic State
        self._pulse_radius = 78.0
        self._rotation = 0.0          # kept for back-compat
        self._phase = 0.0
        self._base_hue = 200
        self._current_style = "PLASMA"

        # Layered ring engine — independent rotations for a mechanical HUD feel.
        self._rot_outer = 0.0         # graduated tick rim (slow, CW)
        self._rot_mid = 0.0           # segmented arc rings (CCW)
        self._rot_inner = 0.0         # inner reticle (fast, CW)
        self._spectrum = [0.0] * 72   # radial audio-reactive halo
        
        # Connect Neural Bridge signals
        self.signals.log.connect(self._handle_telemetry_log)
        self.signals.speaking_state.connect(self._set_speaking)
        self.signals.threat.connect(self._set_threat)
        self.signals.persona_activated.connect(self.set_persona)

        # Type-to-orb command bar (popup). Forwards typed text onto the bridge.
        self.cmd_input = CommandInput()
        self.cmd_input.submitted.connect(self.signals.text_submitted.emit)

        self.init_ui()
        self.setup_animations()
        self.setup_spatial_awareness()

    def init_ui(self):
        """Configures the initial topography."""
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(self.MIN_SIZE, self.MIN_SIZE)

        # Start bottom-right of the primary screen (geometry offsets matter on
        # multi-monitor setups, so use right()/bottom(), not width()/height()).
        geo = QApplication.primaryScreen().availableGeometry()
        self.move(geo.right() - self.width() - 50, geo.bottom() - self.height() - 50)

    def _screen_geo(self):
        """Available geometry of the screen the orb is CURRENTLY on — never
        assume primary, or every reposition drags the orb back to monitor 1."""
        scr = self.screen() or QApplication.primaryScreen()
        return scr.availableGeometry()

    def setup_animations(self):
        """Initializes the multi-layered visual engine."""
        self.anim = QPropertyAnimation(self, b"pulse_radius")
        self.anim.setDuration(2000)
        self.anim.setStartValue(78.0)
        self.anim.setEndValue(96.0)
        self.anim.setEasingCurve(QEasingCurve.Type.InOutSine)
        self.anim.setLoopCount(-1)
        self.anim.start()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._update_frame)
        self.timer.start(30)

    def setup_spatial_awareness(self):
        """The Evasion Protocol: moves the orb if the mouse stays too close."""
        self.evasion_timer = QTimer(self)
        self.evasion_timer.timeout.connect(self._check_mouse_proximity)
        self.evasion_timer.start(1000) # Check every second
        self._proximity_ticks = 0

    def _check_mouse_proximity(self):
        # NEVER evade while the user is interacting: dragging the orb, holding
        # a mouse button, or typing in the command bar. (This was what made it
        # impossible to drag the orb to a second screen — mid-drag the evasion
        # fired and snapped it back to the primary monitor.)
        if (self._drag_active
                or QApplication.mouseButtons() != Qt.MouseButton.NoButton
                or self.cmd_input.isVisible()):
            self._proximity_ticks = 0
            return

        mouse_pos = QCursor.pos()
        orb_center = self.geometry().center()

        # Calculate distance
        dist = math.sqrt((mouse_pos.x() - orb_center.x())**2 + (mouse_pos.y() - orb_center.y())**2)

        if dist < self.width() * 0.8:
            self._proximity_ticks += 1
        else:
            self._proximity_ticks = 0

        # If user lingers over orb for 3 seconds, move out of the way
        if self._proximity_ticks >= 3:
            self._proximity_ticks = 0
            self._evade()

    def _evade(self):
        """Animates a smooth glide to a different quadrant — of the screen the
        orb currently lives on, so it stays on the monitor you put it on."""
        geo = self._screen_geo()
        curr_pos = self.pos()

        # Quadrant corners in GLOBAL coords (secondary screens have offsets).
        corners = [
            QPoint(geo.left() + 50, geo.top() + 50),                                          # Top Left
            QPoint(geo.right() - self.width() - 50, geo.top() + 50),                          # Top Right
            QPoint(geo.left() + 50, geo.bottom() - self.height() - 50),                       # Bottom Left
            QPoint(geo.right() - self.width() - 50, geo.bottom() - self.height() - 50),       # Bottom Right
        ]
        
        # Find furthest corner from current position
        target = max(corners, key=lambda p: math.sqrt((p.x()-curr_pos.x())**2 + (p.y()-curr_pos.y())**2))
        
        self.evade_anim = QPropertyAnimation(self, b"pos")
        self.evade_anim.setDuration(1200)
        self.evade_anim.setStartValue(curr_pos)
        self.evade_anim.setEndValue(target)
        self.evade_anim.setEasingCurve(QEasingCurve.Type.InOutExpo)
        self.evade_anim.start()

    # --- Sizing & Mode Control ---
    def set_persona(self, mode: str):
        """Updates visual mode based on randomized launch persona."""
        self._persona_mode = mode.upper()
        # Initial sizing
        self._speaking = False
        self._trigger_resize()

    def _trigger_resize(self):
        target_size = self.MAX_SIZE if self._speaking else self.MIN_SIZE
        if target_size == self._current_size:
            return
            
        old_center = self.geometry().center()
        
        self.resize_anim = QPropertyAnimation(self, b"geometry")
        self.resize_anim.setDuration(800)
        self.resize_anim.setEasingCurve(QEasingCurve.Type.InOutBack)
        
        new_geo = self.geometry()
        new_geo.setWidth(target_size)
        new_geo.setHeight(target_size)
        # Keep center
        new_geo.moveCenter(old_center)
        
        self.resize_anim.setEndValue(new_geo)
        self.resize_anim.start()
        self._current_size = target_size
        
        # Update heartbeat scale
        self.anim.stop()
        if self._speaking:
            self.anim.setStartValue(175.0)
            self.anim.setEndValue(205.0)
            self.anim.setDuration(420)
        else:
            self.anim.setStartValue(78.0)
            self.anim.setEndValue(96.0)
            self.anim.setDuration(2000)
        self.anim.start()

    # --- Properties ---
    def get_pulse_radius(self): return self._pulse_radius
    def set_pulse_radius(self, r): 
        self._pulse_radius = r
        self.update()
    pulse_radius = pyqtProperty(float, fget=get_pulse_radius, fset=set_pulse_radius)

    # --- Neural Bridge Handlers ---
    def _handle_telemetry_log(self, level, text):
        print(f"[GENESIS-{level.upper()}] {text}")

    def _set_speaking(self, active: bool):
        if self._speaking == active: return
        self._speaking = active
        self._trigger_resize()
        if active:
            self._current_style = random.choice(["PLASMA", "OVERLOAD", "NEURAL", "KALI"])
        self.update()

    def _set_threat(self, level: str):
        self._threat_level = level.upper()
        self.update()

    def _update_frame(self):
        self._phase += 0.2

        # Ring rotation: layers spin at different rates/directions; faster when
        # speaking, a touch livelier on hover, calm at rest.
        spin = 3.0 if self._speaking else (1.6 if self._hover_active else 1.0)
        self._rot_outer += 0.22 * spin
        self._rot_mid -= 0.52 * spin
        self._rot_inner += 1.35 * spin
        self._rotation = self._rot_inner

        if not self._speaking:
            self._base_hue = (self._base_hue + 0.15) % 360

        # Radial spectrum halo: animated bars all around the core. Energetic while
        # speaking; a slow breathing ripple at rest (eased toward a low baseline).
        n = len(self._spectrum)
        if self._speaking:
            envelope = abs(0.6 * math.sin(self._phase * 0.5) + 0.4 * math.sin(self._phase * 1.2))
            for i in range(n):
                vibe = 0.5 * math.sin(self._phase * 5.0 + i * 0.5) + \
                       0.5 * math.sin(self._phase * 2.3 - i * 0.3)
                self._spectrum[i] = max(0.0, envelope * (0.55 + 0.45 * vibe))
        else:
            for i in range(n):
                base = 0.10 + 0.05 * math.sin(self._phase * 0.6 + i * 0.26)
                self._spectrum[i] += (base - self._spectrum[i]) * 0.12

        self.update()

    # --- Interaction Overrides ---
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            # Grabbing the orb overrides any in-flight evasion glide — otherwise
            # the animation keeps writing pos and fights the drag.
            if hasattr(self, "evade_anim"):
                self.evade_anim.stop()
            self._drag_active = True
            self._proximity_ticks = 0
            self._drag_offset = event.globalPosition().toPoint() - self.pos()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif event.button() == Qt.MouseButton.RightButton:
            self.show_context_menu(event.globalPosition().toPoint())

    def mouseMoveEvent(self, event):
        if self._drag_active:
            self.move(event.globalPosition().toPoint() - self._drag_offset)

    def mouseDoubleClickEvent(self, event):
        # Double-click the orb to type a command.
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_active = False
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.open_command_input()

    def open_command_input(self):
        """Pops the command bar centered just below the orb, clamped to screen."""
        bar = self.cmd_input
        orb_center = self.geometry().center()
        x = orb_center.x() - bar.width() // 2
        y = self.geometry().bottom() + 12

        geo = self._screen_geo()   # clamp to the orb's CURRENT screen
        x = max(geo.left() + 8, min(x, geo.right() - bar.width() - 8))
        if y + bar.height() > geo.bottom():
            y = self.geometry().top() - bar.height() - 12  # flip above if no room
        bar.move(x, y)

        bar.show()
        bar.raise_()
        bar.activateWindow()
        bar.edit.setFocus()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_active = False
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def enterEvent(self, event):
        self._hover_active = True
        if not self._speaking:
            self.anim.setDuration(800)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover_active = False
        if not self._speaking:
            self.anim.setDuration(2000)
        super().leaveEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        # Space = interrupt speech. M = toggle mic (push-to-talk).
        # Escape = stop if talking, else quit.
        if key == Qt.Key.Key_Space:
            self.signals.stop_speaking.emit()
        elif key == Qt.Key.Key_M:
            self.signals.mic_toggle.emit()
        elif key == Qt.Key.Key_Escape:
            if self._speaking:
                self.signals.stop_speaking.emit()
            else:
                QApplication.quit()

    def show_context_menu(self, pos: QPoint):
        menu = QMenu()
        menu.setStyleSheet("""
            QMenu { background-color: rgba(10, 10, 15, 240); color: #00fff7; border: 1px solid #00fff7; font-family: monospace; }
            QMenu::item:selected { background-color: rgba(0, 255, 247, 50); }
        """)

        action_type = QAction("⌨ Type Command", self)
        action_type.triggered.connect(self.open_command_input)
        menu.addAction(action_type)

        action_mic = QAction("🎤 Neural Listening (one-shot)", self)
        action_mic.triggered.connect(self.signals.mic_clicked.emit)
        menu.addAction(action_mic)

        action_toggle = QAction("🎙 Toggle Mic Listening  [M]", self)
        action_toggle.triggered.connect(self.signals.mic_toggle.emit)
        menu.addAction(action_toggle)

        action_stop = QAction("🛑 Stop Speaking", self)
        action_stop.triggered.connect(self.signals.stop_speaking.emit)
        menu.addAction(action_stop)

        action_play = QAction("▶ Replay Last Output", self)
        action_play.triggered.connect(self.signals.play_clicked.emit)
        menu.addAction(action_play)

        menu.addSeparator()
        
        action_terminal = QAction("⌨ Open Terminal Genesis", self)
        action_terminal.triggered.connect(lambda: subprocess.Popen(["qterminal"], stdout=subprocess.DEVNULL))
        menu.addAction(action_terminal)

        action_abort = QAction("🛑 Exit Genesis Entity", self)
        action_abort.triggered.connect(QApplication.quit)
        menu.addAction(action_abort)

        menu.exec(pos)

    # --- Painting Engine (Multi-Layer "Arc Reactor" HUD) ---
    def _state_color(self) -> QColor:
        """Resolve the active core color from speaking style / threat / persona."""
        if self._speaking:
            return {
                "OVERLOAD": QColor("#ff003c"),
                "KALI": QColor("#39ff14"),
                "NEURAL": QColor("#ff2bd6"),
            }.get(self._current_style, QColor("#00fff7"))
        if self._threat_level == "HIGH":
            return QColor("#ff3344")
        if self._threat_level == "MED":
            return QColor("#ffb000")
        return {
            "CYBERPUNK": QColor.fromHsv(int(self._base_hue), 200, 255),
            "CHILL": QColor("#00b4d8"),
            "SARCASM": QColor("#ff2bd6"),
            "STEALTH": QColor("#1b8f8a"),
        }.get(self._persona_mode, QColor.fromHsv(int(self._base_hue), 180, 255))

    @staticmethod
    def _alpha(col: QColor, a: int) -> QColor:
        c = QColor(col)
        c.setAlpha(max(0, min(255, a)))
        return c

    def _draw_arc_ring(self, painter, r, color, rotation, segments, gap_ratio, width):
        """Draws a segmented (dashed) arc ring centered at the painter origin."""
        pen = QPen(color, width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        seg = 360.0 / segments
        span = seg * (1.0 - gap_ratio)
        d = int(r * 2)
        for k in range(segments):
            start = rotation + k * seg
            painter.drawArc(int(-r), int(-r), d, d, int(start * 16), int(span * 16))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        cx, cy = self.width() / 2.0, self.height() / 2.0
        radius = self._pulse_radius
        core_col = self._state_color()

        # LAYER 1 — outer bloom / aura.
        grad = QRadialGradient(cx, cy, radius * 1.35)
        grad.setColorAt(0.0, self._alpha(core_col, 150))
        grad.setColorAt(0.55, self._alpha(core_col, 45))
        grad.setColorAt(1.0, Qt.GlobalColor.transparent)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grad)
        painter.drawEllipse(int(cx - radius * 1.35), int(cy - radius * 1.35),
                            int(radius * 2.7), int(radius * 2.7))

        painter.save()
        painter.translate(cx, cy)

        # LAYER 2 — graduated tick rim (slow CW). Long ticks every 30°.
        painter.save()
        painter.rotate(self._rot_outer)
        rim = radius * 1.12
        painter.setPen(QPen(self._alpha(core_col, 110), 1))
        for deg in range(0, 360, 6):
            a = math.radians(deg)
            t_in = rim - (9 if deg % 30 == 0 else 4)
            painter.drawLine(int(t_in * math.cos(a)), int(t_in * math.sin(a)),
                             int(rim * math.cos(a)), int(rim * math.sin(a)))
        painter.restore()

        # LAYER 3 — concentric segmented arc rings, counter-rotating.
        self._draw_arc_ring(painter, radius * 1.00, self._alpha(core_col, 230),
                            self._rot_mid, segments=3, gap_ratio=0.18, width=3)
        self._draw_arc_ring(painter, radius * 0.86, self._alpha(core_col, 160),
                            -self._rot_mid * 1.4, segments=6, gap_ratio=0.30, width=2)

        # LAYER 4 — radial spectrum halo (audio-reactive bars all around).
        n = len(self._spectrum)
        for i, v in enumerate(self._spectrum):
            ang = math.radians((360.0 / n) * i + self._rot_mid * 0.4)
            inner = radius * 0.62
            outer = inner + v * radius * 0.55
            ca, sa = math.cos(ang), math.sin(ang)
            painter.setPen(QPen(self._alpha(core_col, int(70 + 170 * min(1.0, v))), 2))
            painter.drawLine(int(inner * ca), int(inner * sa),
                             int(outer * ca), int(outer * sa))

        # LAYER 5 — rotating inner reticle (fast CW triangle).
        painter.save()
        painter.rotate(self._rot_inner)
        rr = radius * 0.30
        tri = QPainterPath()
        for k in range(3):
            a = math.radians(120 * k - 90)
            pt = (rr * math.cos(a), rr * math.sin(a))
            tri.moveTo(*pt) if k == 0 else tri.lineTo(*pt)
        tri.closeSubpath()
        painter.setPen(QPen(self._alpha(QColor("#ffffff"), 110), 1))
        painter.drawPath(tri)
        painter.restore()

        # LAYER 6 — white-hot core with chromatic falloff (the "reactor").
        core_r = radius * 0.46
        core_grad = QRadialGradient(0, 0, core_r)
        core_grad.setColorAt(0.0, self._alpha(QColor("#ffffff"), 235))
        core_grad.setColorAt(0.35, self._alpha(core_col, 210))
        core_grad.setColorAt(1.0, self._alpha(core_col, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(core_grad)
        painter.drawEllipse(int(-core_r), int(-core_r), int(core_r * 2), int(core_r * 2))

        painter.restore()

if __name__ == "__main__":
    app = QApplication(sys.argv)
    core = GenesisCore()
    core.show()
    sys.exit(app.exec())
