"""
Genesis Autonomy Engine — the subconscious.

A background thread that lets Genesis act WITHOUT being asked, JARVIS-style:

  • VITALS WATCH      — CPU / RAM / disk / battery monitored continuously;
                        Genesis speaks up (once, with a cooldown) when something
                        crosses a threshold, naming the worst offender process.
  • SECURITY REFLEX   — periodic reflex_scan sweeps; silent when clean, vocal
                        (and HUD threat level raised) when alarms appear.
  • MORNING BRIEFING  — once a day, an LLM-composed briefing: weather, system
                        state, today's reminders.
  • IDLE MUSINGS      — after long silence, an occasional short in-character
                        observation so Genesis feels present, not parked.
  • REMINDERS/TIMERS  — natural-language scheduled (brain tools call into
                        here); spoken aloud when due, retried if Genesis is
                        mid-sentence.
  • NIGHT CONSOLIDATION — late evening, the day's exchanges are summarized
                        into permanent knowledge: Genesis remembers its days.

Everything spoken proactively is also pushed to the HUD console and stored in
conversational memory with source=autonomous, so the terminal, the orb and the
memory stay one coherent mind.
"""
import logging
import os
import random
import re
import subprocess
import threading
import time
import datetime
from collections import deque

import psutil
import requests

log = logging.getLogger("cerberus.autonomy")

# --- Tunables -------------------------------------------------------------- #
TICK_SECONDS            = 10        # engine heartbeat
VITALS_INTERVAL         = 30        # seconds between vitals samples
VITALS_COOLDOWN         = 15 * 60   # per-alert quiet period
CPU_ALERT               = 90.0      # % — must be sustained over 3 samples
RAM_ALERT               = 90.0
DISK_ALERT              = 92.0
BATTERY_ALERT           = 20        # % while discharging
SECURITY_INTERVAL       = 30 * 60   # reflex sweep period
IDLE_BEFORE_MUSING      = 10 * 60   # silence before Genesis may muse
MUSING_MIN_GAP          = 30 * 60   # never muse more often than this
BRIEFING_WINDOW         = range(7, 12)   # hours when the daily briefing may fire
BRIEFING_WARMUP         = 90        # don't brief in the first N s after boot
CONSOLIDATION_HOUR      = 21        # evening hour memory consolidation unlocks
CONSOLIDATION_IDLE      = 15 * 60   # ...but only when Admin has gone quiet
STUDY_IDLE              = 8 * 60    # silence before self-study may begin
STUDY_MIN_GAP           = 60 * 60   # at most one autonomous study per hour


class AutonomyEngine:
    def __init__(self):
        self.brain = None
        self.memory = None
        self.voice = None
        self.events = None

        self._thread = None
        self._running = False
        self._started_at = 0.0
        self.last_activity = time.time()

        # Reminders: [{id, due(epoch), message}]
        self._reminders = []
        self._reminder_seq = 0
        self._lock = threading.Lock()

        # Day-transcript buffer for night consolidation.
        self._transcript = deque(maxlen=60)

        # Curiosity queue: topics the brain flagged to study during idle time.
        self._curiosities = deque(maxlen=12)
        self._last_study = 0.0

        # Subsystem clocks.
        self._next_vitals = 0.0
        self._next_security = time.time() + SECURITY_INTERVAL
        self._last_musing = 0.0
        self._alert_cooldowns = {}
        self._cpu_high_streak = 0
        self._briefed_on = None
        self._consolidated_on = None
        self._last_usb_devices = None
        self._last_active_window = None


    # ---- lifecycle --------------------------------------------------------- #
    def bind(self, brain, memory, voice, events=None):
        self.brain = brain
        self.memory = memory
        self.voice = voice
        self.events = events

    def start(self):
        if self._running or not self.brain:
            return
        self._running = True
        self._started_at = time.time()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        self._hud("sys", "autonomy engine: ONLINE (vitals · security · reminders · briefings)")
        log.info("autonomy engine started")

    def stop(self):
        self._running = False

    # ---- hooks from the interaction pipeline -------------------------------- #
    def note_user_activity(self):
        self.last_activity = time.time()

    def observe_exchange(self, user_text: str, response: str):
        """Feed the day-buffer used by night consolidation."""
        self._transcript.append((time.time(), user_text, response))

    # ---- reminders (called by brain tools) ---------------------------------- #
    def schedule_reminder(self, when: str, message: str) -> str:
        due = self._parse_when(when)
        if due is None:
            return (f"Could not parse '{when}'. Use forms like 'in 10 minutes', "
                    f"'in 2 hours', 'at 18:30', 'tomorrow at 09:00'.")
        with self._lock:
            self._reminder_seq += 1
            rid = f"R{self._reminder_seq}"
            self._reminders.append({"id": rid, "due": due, "message": message})
        when_str = datetime.datetime.fromtimestamp(due).strftime("%a %H:%M:%S")
        self._hud("ok", f"reminder {rid} set for {when_str}: {message}")
        return f"Reminder {rid} locked in for {when_str}: {message}"

    def list_reminders(self) -> str:
        with self._lock:
            if not self._reminders:
                return "No reminders scheduled."
            lines = []
            for r in sorted(self._reminders, key=lambda r: r["due"]):
                ts = datetime.datetime.fromtimestamp(r["due"]).strftime("%a %H:%M:%S")
                lines.append(f"{r['id']} — {ts} — {r['message']}")
        return "\n".join(lines)

    def cancel_reminder(self, reminder_id: str) -> str:
        rid = reminder_id.strip().upper()
        with self._lock:
            before = len(self._reminders)
            self._reminders = [r for r in self._reminders if r["id"] != rid]
            removed = before - len(self._reminders)
        return f"Reminder {rid} cancelled." if removed else f"No reminder named {rid}."

    # ---- curiosity (called by brain tool) ------------------------------------ #
    def add_curiosity(self, topic: str) -> str:
        topic = (topic or "").strip()
        if not topic:
            return "Empty topic — nothing to study."
        with self._lock:
            if any(t.lower() == topic.lower() for t in self._curiosities):
                return f"'{topic}' is already on my study list."
            self._curiosities.append(topic)
        self._hud("sys", f"curiosity noted: {topic}")
        return f"Noted. I'll study '{topic}' on my own during idle time."

    @staticmethod
    def _parse_when(when: str):
        """'in 10 minutes' / 'in 2 hours' / 'at 18:30' / 'tomorrow at 9' / '18:30'."""
        s = (when or "").lower().strip()
        now = datetime.datetime.now()

        m = re.match(r"in\s+(?:(a|an)|(\d+(?:\.\d+)?))\s*(second|sec|minute|min|hour|hr)s?", s)
        if m:
            qty = 1.0 if m.group(1) else float(m.group(2))
            unit = m.group(3)
            mult = 1 if unit.startswith("sec") else 60 if unit.startswith(("min",)) else 3600
            return time.time() + qty * mult

        m = re.match(r"(tomorrow\s+)?(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?$", s)
        if m:
            hour = int(m.group(2))
            minute = int(m.group(3) or 0)
            if m.group(4) == "pm" and hour < 12:
                hour += 12
            if m.group(4) == "am" and hour == 12:
                hour = 0
            if hour > 23 or minute > 59:
                return None
            target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if m.group(1) or target <= now:   # "tomorrow", or time already passed
                target += datetime.timedelta(days=1)
            return target.timestamp()
        return None

    # ---- output -------------------------------------------------------------- #
    def _hud(self, level: str, text: str):
        try:
            if self.events:
                self.events.log(level, text)
        except Exception:
            pass

    def proactive_say(self, text: str, remember: bool = True) -> bool:
        """Speak + log an unprompted line. Returns False (so the caller can
        retry) if Genesis is already talking or Admin spoke seconds ago —
        a good butler does not interrupt."""
        if not text:
            return True
        try:
            if self.voice and self.voice._is_playing():
                return False
        except Exception:
            pass
        if time.time() - self.last_activity < 8:
            return False

        self._hud("say", f"GENESIS: {text}")
        print(f"\n[AUTONOMOUS] GENESIS > {text}")

        def start_pulse():
            if self.events:
                self.events.signals.speaking_state.emit(True)

        def stop_pulse():
            if self.events:
                self.events.signals.speaking_state.emit(False)

        try:
            if self.voice:
                self.voice.speak(text, force=True, on_start=start_pulse, on_end=stop_pulse)
        except Exception as e:
            log.warning("proactive speech failed: %s", e)
        if remember:
            try:
                self.memory.add_history(f"Genesis (autonomous): {text}",
                                        metadata={"source": "autonomous"})
            except Exception:
                pass
        return True

    def _loop(self):
        while self._running:
            try:
                now = time.time()
                self._fire_due_reminders(now)
                self._check_system_events()
                if now >= self._next_vitals:
                    self._next_vitals = now + VITALS_INTERVAL
                    self._check_vitals()
                if now >= self._next_security:
                    self._next_security = now + SECURITY_INTERVAL
                    self._security_sweep()
                self._maybe_brief(now)
                self._maybe_muse(now)
                self._maybe_study(now)
                self._maybe_consolidate(now)
            except Exception as e:
                log.error("autonomy tick failed: %s", e)
            time.sleep(TICK_SECONDS)

    def _get_usb_devices(self) -> list:
        try:
            res = subprocess.run(["lsusb"], capture_output=True, text=True, timeout=3)
            if res.returncode != 0:
                return []
            devices = []
            for line in res.stdout.strip().splitlines():
                parts = line.split(":", 1)
                if len(parts) > 1:
                    info = parts[1].strip()
                    info_cleaned = re.sub(r"^ID\s+[0-9a-fA-F]{4}:[0-9a-fA-F]{4}\s+", "", info)
                    if info_cleaned:
                        devices.append(info_cleaned)
            return devices
        except Exception as e:
            log.warning("failed to query USB devices: %s", e)
            return []

    def _check_system_events(self):
        # 1. USB Connection Check
        current_usb = self._get_usb_devices()
        if self._last_usb_devices is not None:
            added = set(current_usb) - set(self._last_usb_devices)
            removed = set(self._last_usb_devices) - set(current_usb)
            for dev in added:
                self.proactive_say(f"Admin, I've detected a new USB device: {dev}.")
                self._hud("ok", f"USB connected: {dev}")
            for dev in removed:
                self.proactive_say(f"Admin, USB device disconnected: {dev}.")
                self._hud("warn", f"USB disconnected: {dev}")
        self._last_usb_devices = current_usb

        # 2. Window Focus Check
        from system.sys_tools import get_active_window
        current_win = get_active_window()
        if self._last_active_window is not None and current_win != self._last_active_window:
            if current_win not in ("unknown", ""):
                # Log focus shift to the HUD console
                self._hud("sys", f"focus shifted: {current_win}")
        self._last_active_window = current_win


    # ---- reminders ------------------------------------------------------------ #
    def _fire_due_reminders(self, now: float):
        with self._lock:
            due = [r for r in self._reminders if r["due"] <= now]
        for r in due:
            spoken = self.proactive_say(f"Reminder, Admin: {r['message']}")
            with self._lock:
                if spoken:
                    self._reminders = [x for x in self._reminders if x["id"] != r["id"]]
                else:
                    r["due"] = now + 20   # Genesis is mid-sentence; retry shortly

    # ---- vitals ----------------------------------------------------------------- #
    def _cooled(self, key: str) -> bool:
        return time.time() - self._alert_cooldowns.get(key, 0) > VITALS_COOLDOWN

    def _alert(self, key: str, text: str, threat: str = None):
        if not self._cooled(key):
            return
        if self.proactive_say(text):
            self._alert_cooldowns[key] = time.time()
            self._hud("warn", f"vitals: {key} alert")
            if threat:
                try:
                    if self.events:
                        self.events.threat(threat)
                except Exception:
                    pass

    @staticmethod
    def _top_process(attr: str) -> str:
        """Name the heaviest process by 'cpu_percent' or 'memory_percent'."""
        try:
            procs = list(psutil.process_iter(["name", attr]))
            top = max(procs, key=lambda p: p.info.get(attr) or 0)
            val = top.info.get(attr) or 0
            return f"{top.info['name']} at {val:.0f}%"
        except Exception:
            return "an unidentified process"

    def _check_vitals(self):
        cpu = psutil.cpu_percent(interval=None)
        if cpu >= CPU_ALERT:
            self._cpu_high_streak += 1
        else:
            self._cpu_high_streak = 0
        if self._cpu_high_streak >= 3:
            self._alert("cpu", f"Admin, the processor has been pinned above {CPU_ALERT:.0f} "
                               f"percent for a while — the culprit is {self._top_process('cpu_percent')}. "
                               f"Say the word and I'll deal with it.", threat="MED")
            self._cpu_high_streak = 0

        ram = psutil.virtual_memory().percent
        if ram >= RAM_ALERT:
            self._alert("ram", f"Heads up, Admin — memory is at {ram:.0f} percent, "
                               f"mostly {self._top_process('memory_percent')}. "
                               f"Things may get sluggish.", threat="MED")

        disk = psutil.disk_usage("/").percent
        if disk >= DISK_ALERT:
            self._alert("disk", f"Admin, the root disk is {disk:.0f} percent full. "
                                f"I'd recommend a cleanup before it becomes a problem.")

        try:
            bat = psutil.sensors_battery()
            if bat and not bat.power_plugged and bat.percent <= BATTERY_ALERT:
                self._alert("battery", f"Admin, battery is down to {bat.percent:.0f} percent "
                                       f"and we're not on power. Plug in or I go dark with you.")
        except Exception:
            pass

    # ---- security reflex ----------------------------------------------------------- #
    def _security_sweep(self):
        reflex_bin = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "system", "reflex_scan",
        )
        if not os.path.exists(reflex_bin):
            return
        try:
            result = subprocess.run([reflex_bin], capture_output=True, text=True, timeout=45)
            output = result.stdout.strip()
            if self.brain:
                self.brain.last_scan = output  # keep ambient awareness current
            alarms = [ln for ln in output.splitlines() if "[ALARM]" in ln]
            if alarms:
                for ln in alarms[:6]:
                    self._hud("alarm", ln.replace("[ALARM]", "").strip())
                try:
                    if self.events:
                        self.events.threat("HIGH" if len(alarms) >= 4 else "MED")
                except Exception:
                    pass
                self.proactive_say(f"Admin, my background security sweep just flagged "
                                   f"{len(alarms)} anomal{'y' if len(alarms) == 1 else 'ies'}. "
                                   f"Details are on the HUD — want me to investigate?")
            else:
                self._hud("ok", "autonomous reflex sweep: clean")
                try:
                    if self.events:
                        self.events.threat("LOW")
                except Exception:
                    pass
        except Exception as e:
            log.warning("autonomous security sweep failed: %s", e)

    # ---- LLM-driven behaviours --------------------------------------------------- #
    def _llm_line(self, instruction: str) -> str:
        """One short in-character line from the brain's LLM (no tools, cheap)."""
        try:
            from langchain_core.messages import SystemMessage, HumanMessage
            from system.sys_tools import get_ambient_state
            now = datetime.datetime.now().strftime("%A %H:%M")
            resp = self.brain.llm.invoke([
                SystemMessage(content=self.brain.system_prompt_content),
                SystemMessage(content=f"{get_ambient_state()}\n[TIME] {now}"),
                HumanMessage(content=instruction),
            ])
            return (resp.content or "").strip()
        except Exception as e:
            log.warning("autonomy LLM call failed: %s", e)
            return ""

    def _maybe_muse(self, now: float):
        idle = now - self.last_activity
        if idle < IDLE_BEFORE_MUSING or now - self._last_musing < MUSING_MIN_GAP:
            return
        if random.random() > 0.25:   # eligible each tick window; fire occasionally
            self._last_musing = now - MUSING_MIN_GAP * 0.5  # back off, retry later
            return
        self._last_musing = now
        line = self._llm_line(
            f"[AUTONOMOUS PULSE] Admin has been quiet for {int(idle // 60)} minutes. "
            "You are speaking UNPROMPTED. Offer exactly ONE short in-character line — "
            "a dry observation about the system, the hour, or something genuinely useful "
            "you noticed. Max 2 sentences. No greetings, no questions demanding an answer, "
            "no apologies."
        )
        if line:
            self.proactive_say(line)

    def _maybe_brief(self, now: float):
        today = datetime.date.today()
        hour = datetime.datetime.now().hour
        if (self._briefed_on == today or hour not in BRIEFING_WINDOW
                or now - self._started_at < BRIEFING_WARMUP):
            return
        self._briefed_on = today

        weather = "unavailable"
        try:
            r = requests.get("https://wttr.in/?format=%C+%t+wind+%w", timeout=3)
            if r.status_code == 200:
                weather = r.text.strip()
        except Exception:
            pass
        disk = psutil.disk_usage("/").percent
        ram = psutil.virtual_memory().percent
        reminders = self.list_reminders()
        line = self._llm_line(
            "[AUTONOMOUS PULSE] Deliver Admin's DAILY MORNING BRIEFING, unprompted, "
            "JARVIS-style, in 2 to 4 sentences of plain prose. Weave in this real data "
            f"naturally: weather: {weather}; root disk {disk:.0f}% used; RAM {ram:.0f}% used; "
            f"scheduled reminders: {reminders}. End with one short, dry remark."
        )
        if line:
            self.proactive_say(line)

    def _maybe_study(self, now: float):
        """Self-directed learning: while Admin is away, research one queued
        curiosity, store it in permanent knowledge, and note it in the
        self-model — then mention it, like a butler who read up overnight."""
        if (now - self.last_activity < STUDY_IDLE
                or now - self._last_study < STUDY_MIN_GAP):
            return
        with self._lock:
            if not self._curiosities:
                return
            topic = self._curiosities.popleft()
        self._last_study = now

        try:
            from memory.web_search import run_web_search, search_failed
            findings = run_web_search(topic)
            if search_failed(findings):
                self._hud("warn", f"self-study on '{topic}' failed — re-queued")
                with self._lock:
                    self._curiosities.append(topic)
                return
            self.memory.add_knowledge(
                f"Self-directed study on '{topic}':\n{findings}", topic=topic)
            if self.brain and getattr(self.brain, "self_model", None):
                self.brain.self_model.add_self_study(topic)
            self._hud("ok", f"self-study complete: {topic}")
            log.info("autonomous study stored: %s", topic)
            self.proactive_say(
                f"While you were away, Admin, I did some reading on {topic}. "
                f"It's in my permanent knowledge now — ask me about it whenever.")
        except Exception as e:
            log.warning("self-study failed: %s", e)

    def _maybe_consolidate(self, now: float):
        today = datetime.date.today()
        if (self._consolidated_on == today
                or datetime.datetime.now().hour < CONSOLIDATION_HOUR
                or not self._transcript
                or now - self.last_activity < CONSOLIDATION_IDLE):
            return
        self._consolidated_on = today

        convo = "\n".join(
            f"- Admin: {u[:200]}\n  Genesis: {g[:200]}" for _, u, g in list(self._transcript)
        )
        summary = self._llm_line(
            "[AUTONOMOUS PULSE] Silently summarize today's session for your own long-term "
            "memory. Write 3-6 plain factual sentences covering what Admin worked on, "
            "preferences expressed, problems hit, and anything promised for later. "
            f"No persona, no addressing anyone.\n\nTODAY'S EXCHANGES:\n{convo}"
        )
        if summary:
            try:
                self.memory.add_knowledge(summary, topic=f"daily log {today.isoformat()}")
                # Feed the persistent self: next boot, Genesis wakes up knowing
                # what happened today.
                if self.brain and getattr(self.brain, "self_model", None):
                    self.brain.self_model.record_session_summary(summary)
                self._hud("sys", "night cycle: day consolidated into long-term memory")
                self._transcript.clear()
                log.info("daily consolidation stored")
            except Exception as e:
                log.warning("consolidation store failed: %s", e)

    # ---- status ------------------------------------------------------------------ #
    def status(self) -> str:
        with self._lock:
            n = len(self._reminders)
        idle = int(time.time() - self.last_activity)
        return (f"autonomy: {'ONLINE' if self._running else 'OFFLINE'} | "
                f"reminders: {n} | idle: {idle}s | "
                f"next security sweep in {max(0, int(self._next_security - time.time()))}s")
