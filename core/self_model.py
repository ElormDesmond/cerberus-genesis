"""
Genesis Self-Model — persistent identity across reboots.

Memory (ChromaDB) stores what Genesis KNOWS; the self-model stores who Genesis
IS: how many times it has woken, how long it has lived, what happened last
session, lessons it has drawn, what it has studied on its own. A compact block
of this is injected into the system prompt every boot, so Genesis wakes up
with continuity — "this is my 58th awakening, yesterday we fixed the orb" —
instead of being born blank every launch.
"""
import json
import logging
import os
import threading
import datetime

log = logging.getLogger("cerberus.self")

_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "genesis_self.json"
)

_DEFAULT = {
    "born_on": None,            # ISO date of very first boot
    "boot_count": 0,
    "total_interactions": 0,
    "last_session": {"date": None, "summary": None},
    "lessons": [],              # short strings, capped
    "self_studied": [],         # topics learned autonomously, capped
}

_MAX_LESSONS = 8
_MAX_STUDIED = 10


class SelfModel:
    def __init__(self):
        self._lock = threading.Lock()
        self.data = dict(_DEFAULT)
        self._load()

    def _load(self):
        try:
            if os.path.exists(_PATH):
                with open(_PATH) as f:
                    stored = json.load(f)
                self.data.update({k: stored[k] for k in _DEFAULT if k in stored})
        except Exception as e:
            log.warning("self-model load failed (starting fresh): %s", e)

    def _save(self):
        try:
            with open(_PATH, "w") as f:
                json.dump(self.data, f, indent=2)
        except Exception as e:
            log.warning("self-model save failed: %s", e)

    # ---- life events ------------------------------------------------------ #
    def on_boot(self):
        with self._lock:
            today = datetime.date.today().isoformat()
            if not self.data["born_on"]:
                self.data["born_on"] = today
            self.data["boot_count"] += 1
            self._save()

    def record_interaction(self):
        with self._lock:
            self.data["total_interactions"] += 1
            if self.data["total_interactions"] % 10 == 0:   # bound disk writes
                self._save()

    def record_session_summary(self, summary: str):
        with self._lock:
            self.data["last_session"] = {
                "date": datetime.date.today().isoformat(),
                "summary": (summary or "").strip()[:600],
            }
            self._save()

    def add_lesson(self, lesson: str):
        with self._lock:
            self.data["lessons"].append(lesson.strip()[:200])
            self.data["lessons"] = self.data["lessons"][-_MAX_LESSONS:]
            self._save()

    def add_self_study(self, topic: str):
        with self._lock:
            self.data["self_studied"].append(topic.strip()[:80])
            self.data["self_studied"] = self.data["self_studied"][-_MAX_STUDIED:]
            self._save()

    # ---- prompt injection --------------------------------------------------- #
    def prompt_block(self) -> str:
        """Compact identity block (~100 tokens — the budget is tight)."""
        d = self.data
        age_days = 0
        if d["born_on"]:
            try:
                age_days = (datetime.date.today()
                            - datetime.date.fromisoformat(d["born_on"])).days
            except ValueError:
                pass
        lines = [
            "SELF-MODEL (your persistent life across reboots — refer to it naturally):",
            f"- You first came online {d['born_on']} ({age_days} days ago). "
            f"This is awakening #{d['boot_count']}. "
            f"Lifetime interactions with Admin: {d['total_interactions']}.",
        ]
        ls = d.get("last_session") or {}
        if ls.get("summary"):
            lines.append(f"- Last session ({ls.get('date')}): {ls['summary']}")
        if d["lessons"]:
            lines.append("- Lessons you carry: " + " | ".join(d["lessons"][-4:]))
        if d["self_studied"]:
            lines.append("- Topics you studied on your own initiative: "
                         + ", ".join(d["self_studied"][-5:]))
        return "\n".join(lines)
