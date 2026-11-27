import sys
import os
import subprocess
import contextlib
import logging
from rich.console import Console
from rich.panel import Panel
from rich.text import Text
from rich.prompt import Prompt
from rich.live import Live
import time
import threading
import datetime
import random
import requests
import json

# Add parent directory to sys.path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

# File-based logging so Genesis's failures are recorded, not swallowed.
_LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cerberus.log")
logging.basicConfig(
    filename=_LOG_PATH,
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("cerberus.main")

# Self-healing import engine: if any core module fails to load on startup,
# we check if a backup (.bak) file exists, restore it, and log the incident.
# This prevents Genesis from bricking its own runtime during self-evolution.
def self_healing_imports():
    import shutil
    import sys
    
    modules_to_try = [
        ("core.brain", ["core/brain.py"]),
        ("core.autonomy", ["core/autonomy.py"]),
        ("system.sys_tools", ["system/sys_tools.py"]),
        ("system.evolution", ["system/evolution.py"]),
        ("memory.memory_manager", ["memory/memory_manager.py"]),
    ]
    
    proj_root = os.path.dirname(os.path.abspath(__file__))
    
    for mod_name, rel_paths in modules_to_try:
        try:
            __import__(mod_name)
        except Exception as e:
            # We hit a boot-level error! Let's attempt self-healing by restoring backups.
            print(f"\n[SELF-HEALING] Warning: module '{mod_name}' failed to load ({type(e).__name__}: {e})")
            logging.error("Startup failure detected in %s: %s", mod_name, e)
            
            healed = False
            for p in rel_paths:
                full_path = os.path.join(proj_root, p)
                bak_path = full_path + ".bak"
                if os.path.exists(bak_path):
                    try:
                        shutil.copy(bak_path, full_path)
                        print(f"[SELF-HEALING] Restored backup: {p} <- {bak_path}")
                        logging.info("Self-healing: restored backup for %s from %s", full_path, bak_path)
                        healed = True
                        break
                    except Exception as ex:
                        logging.error("Failed to restore backup %s: %s", bak_path, ex)
            
            if healed:
                try:
                    if mod_name in sys.modules:
                        del sys.modules[mod_name]
                    __import__(mod_name)
                    print(f"[SELF-HEALING] Success: module '{mod_name}' recovered and imported successfully.")
                except Exception as ex2:
                    print(f"[SELF-HEALING] Critical: module '{mod_name}' failed to load even after rollback: {ex2}")
                    raise ex2
            else:
                print(f"[SELF-HEALING] Critical: no backup found to recover module '{mod_name}'.")
                raise e

self_healing_imports()

from core.brain import GenesisBrain, humanize_error
from core.instance import CommandServer, primary_running, send_command
from core.autonomy import AutonomyEngine
from memory.memory_manager import MemoryManager
from audio.voice import GenesisAudio


console = Console()

# The autonomy engine (Genesis's "subconscious"). Set in main(), used by the
# interaction pipeline to track activity and feed the day-transcript.
AUTONOMY: AutonomyEngine = None

def print_header():
    os.system('clear')
    banner = r"""
   ______ __________  ____  ______  ____  __  ______
  / ____// ____/ __ \/ __ )/ ____/ / __ \/ / / / __ \
 / /    / __/ / /_/ / __  / __/   / /_/ / / / / /_/ /
/ /___/ /___/ _, _/ /_/ / /___  / _, _/ /_/ / _, _/
\____/_____/_/ |_/_____/_____/ /_/ |_|\____/_/ |_|
    """
    console.print(banner, style="bold cyan")
    console.print(f"[bold magenta]GENESIS TERMINAL[/bold magenta] [dim]v0.44.1[/dim] [dim cyan]·[/dim cyan] [bold green]SYSTEM: ONLINE[/bold green] [dim cyan]·[/dim cyan] [magenta]NEON CYBERDECK[/magenta]\n")

def run_system_check():
    checks = [
        ("Neural Core", "GROQ_API_KEY"),
        ("Memory Engine", "GOOGLE_API_KEY"),
        ("Nervous System", "system/sensor"),
        ("Audio Drivers", "aplay")
    ]
    
    console.print("[bold cyan]>>> INITIALIZING MASTER SYSTEM CHECK...[/bold cyan]")
    
    all_functional = True
    proj_root = os.path.dirname(os.path.abspath(__file__))
    
    for name, key in checks:
        status = "[bold green]✓[/bold green]"
        if name == "Nervous System":
            if not os.path.exists(os.path.join(proj_root, key)):
                status = "[bold red]✗[/bold red]"
                all_functional = False
        elif key == "aplay":
            if subprocess.run(["which", "aplay"], capture_output=True).returncode != 0:
                status = "[bold yellow]![/bold yellow]"
        elif not os.getenv(key):
            status = "[bold red]✗[/bold red]"
            all_functional = False
            
        console.print(f"  {status} {name.ljust(15)} functional")
        time.sleep(0.1)

    if all_functional:
        console.print("\n[bold green]» SYSTEM FULLY FUNCTIONAL. READY FOR COMMAND.[/bold green]\n")
    else:
        console.print("\n[bold #ffb000]» SYSTEM DEGRADED. SOME PROTOCOLS OFFLINE.[/bold #ffb000]\n")

class GuiEvents:
    """Thread-safe adapter: forwards brain/loop events to the HUD via Qt signals.
    Emitting a pyqtSignal from the worker thread is delivered (queued) on the GUI
    thread automatically, so this is safe to call from the chat loop."""
    def __init__(self, signals):
        self.signals = signals

    def log(self, level, text):
        self.signals.log.emit(level, str(text))

    def threat(self, level):
        self.signals.threat.emit(level)

    def quit(self):
        self.signals.quit.emit()


# Global state for audio control
LAST_PROMPT = ""
LAST_RESPONSE = ""
MIC_REQUESTED = False
CONVERSATION_MODE = False
SYSTEM_OFFLINE = False

# Push-to-talk: if False, the continuous listener starts MUTED and you enable it
# with the toggle (orb 'M' key or right-click → Toggle Mic Listening). True keeps
# the old always-listening behavior; toggle to mute on demand either way.
START_LISTENING_ACTIVE = True

def get_genesis_greeting(brain, memory, persona="CYBERPUNK"):
    """Generates a dynamic, contextual greeting using the LLM with fallback to genesis_welcome module."""
    hour = datetime.datetime.now().hour
    if hour < 12:
        time_of_day = "morning"
    elif 12 <= hour < 18:
        time_of_day = "afternoon"
    else:
        time_of_day = "evening"

    # Fetch real weather
    weather = "unknown"
    try:
        # Fetching a cleaner format from wttr.in (e.g. London: Light Rain, +12°C)
        r = requests.get("https://wttr.in/?format=%l:+%C+%t", timeout=2.0)
        if r.status_code == 200 and r.text.strip():
            weather = r.text.strip()
    except Exception:
        pass

    # Gather context details
    boot_count = 1
    born_on = "unknown"
    if brain and hasattr(brain, "self_model") and brain.self_model:
        boot_count = brain.self_model.data.get("boot_count", 1)
        born_on = brain.self_model.data.get("born_on", "unknown")

    # Try generating a dynamic greeting using the brain LLM
    if brain and hasattr(brain, "llm") and brain.llm:
        try:
            system_instruction = (
                "You are Genesis, a cyberpunk assistant core (JARVIS with a hacker edge). "
                "Your task is to generate a brief, unique, 1-2 sentence greeting for the user (Admin). "
                "Return ONLY the plain spoken text of the greeting. Do not include quotes, markdown, or descriptions. "
                "Keep it under 30 words."
            )
            prompt = (
                f"Generate a greeting. Context:\n"
                f"- Time of Day: {time_of_day}\n"
                f"- Weather status: {weather}\n"
                f"- Current active Persona: {persona}\n"
                f"- Boot activation number: #{boot_count}\n"
                f"- Online since: {born_on}\n\n"
                f"Inject custom, witty humor fitting the active persona."
            )
            
            from langchain_core.messages import SystemMessage, HumanMessage
            response = brain.llm.invoke([
                SystemMessage(content=system_instruction),
                HumanMessage(content=prompt)
            ])
            greeting = response.content.strip().replace('"', '').replace('**', '')
            if greeting:
                return greeting
        except Exception as e:
            log.warning("Generative greeting failed: %s, using fallback", e)
            
    # Import genesis_welcome and fetch the rich local greeting
    try:
        import genesis_welcome
        return genesis_welcome.get_contextual_greeting(persona=persona)
    except Exception as e:
        log.warning("Local greeting fallback failed: %s", e)
        # Final emergency fallback if even importing fails
        return f"Good {time_of_day}, Admin. Active persona: {persona}. Systems operational."



def handle_interaction(brain, memory, voice, events, user_input, source="Text"):
    """Central interaction pipeline shared by the terminal loop, the /mic command,
    and continuous voice listening:  RECALL → REASON (with tools) → REMEMBER → SPEAK.

    The brain owns the tools (web search, system stats, shell, security scans,
    vision/desktop control, memory). This function just feeds it relevant memory,
    surfaces the turn to the HUD, persists the exchange, and voices the reply."""
    global LAST_PROMPT, LAST_RESPONSE

    user_input = (user_input or "").strip()
    if not user_input:
        return ""

    LAST_PROMPT = user_input
    if AUTONOMY:
        AUTONOMY.note_user_activity()

    # BARGE-IN: a new command takes priority — cut off any reply still playing.
    if voice.stop_speaking():
        if events:
            events.signals.speaking_state.emit(False)
            events.log("sys", "barge-in: playback interrupted")

    # Echo the turn. Voice turns aren't typed, so always show them.
    tag = {"Voice": "🎙 VOICE", "Remote": "⌁ REMOTE"}.get(source, "ADMIN")
    console.print(f"\n[bold cyan]{tag}[/bold cyan] [dim cyan]>[/dim cyan] {user_input}")
    if events:
        events.log("you", f"{tag}: {user_input}")

    # 1. RECALL — only genuinely relevant memory/knowledge (empty string if none).
    context = ""
    try:
        context = memory.recall_all(user_input)
    except Exception as e:
        log.warning("memory recall failed: %s", e)

    # Pulse the orb while Genesis is talking.
    def start_pulse():
        if events: events.signals.speaking_state.emit(True)
    def stop_pulse():
        if events: events.signals.speaking_state.emit(False)

    # 2. REASON — the brain plans, calls tools, reflects. The spinner uses rich's
    # Live display, which allows only one instance at a time; restrict it to the
    # single-threaded terminal path so concurrent voice callbacks can't collide.
    try:
        if source == "Text" and not events:
            with console.status("[magenta]GENESIS reasoning…[/magenta]", spinner="dots"):
                response = brain.generate_response(user_input, context=context or None)
        else:
            response = brain.generate_response(user_input, context=context or None)
    except Exception as e:
        log.error("handle_interaction reasoning failed: %s", e)
        response = humanize_error(e)
        if events:
            events.log("alarm", f"core error: {type(e).__name__}")

    LAST_RESPONSE = response
    console.print(f"[bold magenta]GENESIS[/bold magenta] [cyan]>[/cyan] {response}\n")
    if events:
        events.log("say", f"GENESIS: {response}")

    # 3. REMEMBER — store the exchange so it surfaces in future recalls.
    try:
        memory.add_history(
            f"Admin ({source}): {user_input}\nGenesis: {response}",
            metadata={"source": source.lower()},
        )
    except Exception as e:
        log.warning("memory store failed: %s", e)
    if AUTONOMY:
        AUTONOMY.observe_exchange(user_input, response)

    # SPEAK gating below: remote-terminal turns still speak through the orb,
    # so the desk hears Genesis while the terminal shows the text.

    # 4. SPEAK — voice-first in GUI / voice / conversation mode; silent text otherwise.
    should_speak = (events is not None) or CONVERSATION_MODE or (source == "Voice")
    if should_speak:
        voice.speak(response, force=True, on_start=start_pulse, on_end=stop_pulse)

    return response


def run_boot_sequence(voice, events=None):
    """Spoken + visual power-on ritual shown before the greeting. Each stage is
    voiced in order (block=True) while the terminal draws a neon progress bar and
    the orb pulses in sync, so the audio, the bar, and the HUD all advance together."""
    def start_pulse():
        if events: events.signals.speaking_state.emit(True)
    def stop_pulse():
        if events: events.signals.speaking_state.emit(False)

    # (terminal label, spoken line) — tightened so it sounds deliberate, not robotic.
    stages = [
        ("INITIALIZING PROJECT CERBERUS",             "Initializing Project Cerberus."),
        ("CERBERUS ONLINE // ACTIVATING GENESIS CORE", "Cerberus initialized. Activating Genesis core."),
        ("CORE FUNCTIONS OPERATIONAL",                "All core functions operational."),
        ("GENESIS ACTIVATED",                         "Genesis activated."),
    ]
    BARW = 34
    total = len(stages)

    console.print()
    console.rule("[bold magenta]⚡ CERBERUS BOOT SEQUENCE ⚡[/bold magenta]", style="cyan")
    for i, (label, spoken) in enumerate(stages, 1):
        console.print(f"  [magenta]▸[/magenta] [bold white]{label}[/bold white] [dim cyan]…[/dim cyan]")
        if events:
            events.log("sys", label)
        # Voice the stage and wait; the orb pulses for exactly the spoken duration.
        voice.speak(spoken, force=True, block=True, on_start=start_pulse, on_end=stop_pulse)

        pct = int(i / total * 100)
        filled = int(i / total * BARW)
        bar = "[green]" + "▰" * filled + "[/green][dim]" + "▱" * (BARW - filled) + "[/dim]"
        console.print(f"    {bar} [bold green]{pct:>3}%[/bold green]  [green]✓ OK[/green]")
        time.sleep(0.12)
    console.rule("[bold green]◉ SYSTEM ONLINE[/bold green]", style="cyan")
    console.print()


def chat_loop(brain, memory, voice, events=None):
    """The interactive terminal loop. Runs on a worker thread in GUI mode."""
    global LAST_RESPONSE, CONVERSATION_MODE, SYSTEM_OFFLINE
    
    # Randomize Persona on launch
    PERSONAS = ["CYBERPUNK", "CHILL", "SARCASM", "STEALTH"]
    current_persona = random.choice(PERSONAS)
    
    # Inject persona into brain
    persona_prompts = {
        "CYBERPUNK": "Your personality is 'Cyberpunk': high-tech, slightly roguish, uses hacker slang.",
        "CHILL": "Your personality is 'Chill': very casual, nonchalant, uses 'yo' or 'hey', relaxed tone.",
        "SARCASM": "Your personality is 'Sarcastic': dry wit, slightly mocking but loyal, loves irony.",
        "STEALTH": "Your personality is 'Stealth': ultra-concise, professional, minimal words, tactical."
    }
    brain.system_prompt_content += f"\n\nPERSONA OVERRIDE: {persona_prompts[current_persona]}"
    
    # Update GUI if exists
    if events:
        CONVERSATION_MODE = True
        events.signals.persona_activated.emit(current_persona)
        events.log("sys", f"PERSONA ACTIVATED: {current_persona}")

    print_header()
    run_system_check()

    # Multi-Stage Boot Sequence
    def start_pulse():
        if events: events.signals.speaking_state.emit(True)
    def stop_pulse():
        if events: events.signals.speaking_state.emit(False)

    run_boot_sequence(voice, events)

    # Dynamic Greeting
    greeting = get_genesis_greeting(brain, memory, current_persona)
    console.print(f"[bold magenta]GENESIS[/bold magenta] [cyan]>[/cyan] {greeting}\n")
    if events:
        events.log("say", f"GENESIS: {greeting}")
    voice.speak(greeting, force=True, on_start=start_pulse, on_end=stop_pulse)

    # Wake the subconscious: vitals watch, security sweeps, reminders, daily
    # briefings, idle musings, night consolidation. From here Genesis acts
    # on its own — speaking up when something is worth saying.
    if AUTONOMY:
        AUTONOMY.start()

    # Start Continuous Neural Listening if in GUI mode
    if events:
        def _on_voice_input(text):
            global SYSTEM_OFFLINE
            low = text.strip().lower()
            if low in ("exit", "shutdown", "power down", "go offline"):
                console.print("[bold red]» Voice Shutdown Triggered.[/bold red]")
                SYSTEM_OFFLINE = True
                events.quit()
                return
            # Voice mute (push-to-talk): drop into muted state. Re-enable with the
            # orb 'M' key / menu, since the mic can't hear an "unmute" while muted.
            if low in ("mute", "mute mic", "stop listening", "stand down"):
                voice.set_listening(False)
                events.log("warn", "mic: MUTED (push-to-talk) — press M to resume")
                return
            # Handle off the listener thread so the mic keeps listening while the
            # brain reasons and speaks — otherwise Genesis goes deaf mid-reply.
            threading.Thread(
                target=handle_interaction,
                args=(brain, memory, voice, events, text, "Voice"),
                daemon=True,
            ).start()

        voice.start_background_listening(_on_voice_input, start_active=START_LISTENING_ACTIVE)
        if START_LISTENING_ACTIVE:
            console.print("[dim cyan]» CONTINUOUS NEURAL LISTENING ACTIVE. (press M on the orb to mute)[/dim cyan]")
            events.log("ok", "mic: LISTENING (M to toggle)")
        else:
            console.print("[dim cyan]» PUSH-TO-TALK: mic starts MUTED. Press M on the orb to listen.[/dim cyan]")
            events.log("warn", "mic: MUTED (push-to-talk) — press M to listen")
        
        while not SYSTEM_OFFLINE:
            time.sleep(1)
        return

    while True:
        try:
            prompt_str = "┏━([bold magenta]ADMIN@CERBERUS[/bold magenta])-[[bold cyan]~[/bold cyan]]\n┗━ [bold cyan]#[/bold cyan] "
            user_input = console.input(prompt_str)

            if not user_input:
                continue

            cmd = user_input.lower().strip()

            if cmd in ["exit", "quit", "shutdown"]:
                console.print("[bold cyan]Genesis secure. Farewell, Admin.[/bold cyan]")
                if events:
                    events.quit()
                break

            if cmd == "clear":
                print_header()
                continue

            if cmd == "/play":
                if LAST_RESPONSE:
                    console.print("[dim green]▶ Playing last response...[/dim green]")
                    def start_pulse():
                        if events: events.signals.speaking_state.emit(True)
                    def stop_pulse():
                        if events: events.signals.speaking_state.emit(False)
                    voice.speak(LAST_RESPONSE, force=True, on_start=start_pulse, on_end=stop_pulse)
                else:
                    console.print("[dim red]No response to play.[/dim red]")
                continue
            
            # --- Reinforcement Learning Feedback Loop ---
            if cmd == "/good":
                if LAST_PROMPT and LAST_RESPONSE:
                    # Log as a perfect SFT example
                    log_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cerberus_training_raw.jsonl")
                    with open(log_file, "a") as f:
                        f.write(json.dumps({"prompt": LAST_PROMPT, "response": LAST_RESPONSE, "feedback": "good"}) + "\n")
                    console.print("[bold green]» Interaction logged as PERFECT (SFT candidate).[/bold green]")
                else:
                    console.print("[dim red]No recent interaction to mark.[/dim red]")
                continue

            if cmd.startswith("/bad"):
                if LAST_PROMPT and LAST_RESPONSE:
                    # Log as a DPO rejection pair. The user can optionally append the correct answer (e.g., /bad you should have used vision_search)
                    correction = user_input.replace("/bad", "").strip()
                    log_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cerberus_training_raw.jsonl")
                    with open(log_file, "a") as f:
                        f.write(json.dumps({"prompt": LAST_PROMPT, "rejected": LAST_RESPONSE, "feedback": "bad", "correction": correction}) + "\n")
                    console.print("[bold yellow]» Interaction logged as REJECTED (DPO candidate).[/bold yellow]")
                else:
                    console.print("[dim red]No recent interaction to mark.[/dim red]")
                continue

            if cmd == "/conversation":
                CONVERSATION_MODE = True
                console.print("[bold green]» CONVERSATION MODE: ACTIVE[/bold green]")
                if events:
                    events.log("sys", "protocol: conversation active")
                continue

            if cmd == "/stpconvo":
                CONVERSATION_MODE = False
                console.print("[bold yellow]» CONVERSATION MODE: DEACTIVATED[/bold yellow]")
                if events:
                    events.log("sys", "protocol: conversation disabled")
                continue

            # Handle /conversation as a suffix
            if user_input.endswith("/conversation"):
                CONVERSATION_MODE = True
                actual_input = user_input.replace("/conversation", "").strip()
                if actual_input:
                    handle_interaction(brain, memory, voice, events, actual_input)
                else:
                    console.print("[bold green]» CONVERSATION MODE: ACTIVE[/bold green]")
                continue

            if cmd == "/microphone" or cmd == "/mic":
                console.print("[bold cyan]👂 Listening...[/bold cyan]")
                voice_input = voice.listen()
                if voice_input:
                    handle_interaction(brain, memory, voice, events, voice_input, source="Voice")
                else:
                    console.print("[dim red]No speech detected.[/dim red]")
                continue

            if cmd.startswith("/mode "):
                mode = user_input.split(" ")[1]
                brain.set_mode(mode)
                console.print(f"[dim]Protocol: {mode}[/dim]")
                if events:
                    events.log("sys", f"protocol: {mode.upper()}")
                continue

            handle_interaction(brain, memory, voice, events, user_input)
        except KeyboardInterrupt:
            if events:
                events.quit()
            break
        except Exception as e:
            console.print(f"[bold red]ERROR:[/bold red] {str(e)}")
            if events:
                events.log("alarm", f"loop error: {e}")


def run_remote_terminal():
    """Genesis is already alive (autostarted at login) — instead of booting a
    second, out-of-sync instance, attach this terminal to the running core.
    Same brain, same memory, same orb: what you type here is spoken by the HUD
    and remembered by the one true Genesis."""
    print_header()
    console.print("[bold green]» GENESIS CORE ALREADY ONLINE — ATTACHING TERMINAL TO THE LIVE INSTANCE.[/bold green]")
    console.print("[dim cyan]» one mind, many faces: this terminal, the orb and memory are now in sync.[/dim cyan]")
    console.print("[dim]» 'exit' detaches (Genesis keeps running) · 'shutdown' powers the core down · '/status' for self-report[/dim]\n")

    while True:
        try:
            prompt_str = "┏━([bold magenta]ADMIN@CERBERUS[/bold magenta])-[[bold cyan]⌁ linked[/bold cyan]]\n┗━ [bold cyan]#[/bold cyan] "
            user_input = console.input(prompt_str)
            if not user_input:
                continue
            cmd = user_input.lower().strip()

            if cmd in ("exit", "quit", "detach"):
                console.print("[bold cyan]Terminal detached. Genesis remains on watch.[/bold cyan]")
                break
            if cmd == "clear":
                print_header()
                continue
            if cmd in ("shutdown", "power down"):
                try:
                    resp = send_command({"cmd": "shutdown"}, timeout=10)
                    console.print(f"[bold red]» {resp.get('response', 'Core shutdown signalled.')}[/bold red]")
                except Exception:
                    console.print("[bold red]» Core shutdown signalled.[/bold red]")
                break
            if cmd == "/status":
                resp = send_command({"cmd": "status"}, timeout=30)
                console.print(resp.get("response", resp.get("error", "no reply")))
                continue

            with console.status("[magenta]GENESIS reasoning…[/magenta]", spinner="dots"):
                resp = send_command({"cmd": "chat", "text": user_input, "source": "Remote"})
            if resp.get("ok"):
                console.print(f"[bold magenta]GENESIS[/bold magenta] [cyan]>[/cyan] {resp.get('response', '')}\n")
            else:
                console.print(f"[bold red]LINK ERROR:[/bold red] {resp.get('error', 'unknown')}")
        except (KeyboardInterrupt, EOFError):
            console.print("\n[bold cyan]Terminal detached. Genesis remains on watch.[/bold cyan]")
            break
        except (ConnectionError, OSError) as e:
            console.print(f"[bold red]LINK LOST:[/bold red] the core went away ({e}).")
            break


def main():
    use_gui = "--gui" in sys.argv

    # SINGLE-INSTANCE GUARD: if a Genesis core is already alive (e.g. the one
    # autostarted at login), don't boot a duplicate — attach to it. This is
    # what keeps the boot-time orb and a later terminal launch in sync.
    if primary_running():
        run_remote_terminal()
        return

    # Extreme FD Redirection for Startup (silence noisy init: Qt, drivers, etc.)
    devnull = os.open(os.devnull, os.O_WRONLY)
    old_stderr = os.dup(2)
    os.dup2(devnull, 2)

    app = gui = events = None
    try:
        # In GUI mode the HUD must exist before the brain so we can pass the sink.
        if use_gui:
            from PyQt6.QtWidgets import QApplication
            from genesis_core import GenesisCore
            app = QApplication([])
            gui = GenesisCore()
            events = GuiEvents(gui.signals)
            gui.signals.quit.connect(app.quit)

            # Connect Audio Control signals from HUD
            def on_play():
                global LAST_RESPONSE
                if LAST_RESPONSE:
                    def start_pulse():
                        gui.signals.speaking_state.emit(True)
                    def stop_pulse():
                        gui.signals.speaking_state.emit(False)
                    voice.speak(LAST_RESPONSE, force=True, on_start=start_pulse, on_end=stop_pulse)
            
            def on_mic():
                def _bg_listen():
                    if events:
                        events.log("sys", "mic: listening...")
                    text = voice.listen()
                    if text:
                        handle_interaction(brain, memory, voice, events, text, source="Voice")
                    elif events:
                        events.log("warn", "mic: no input")
                
                threading.Thread(target=_bg_listen, daemon=True).start()

            def on_text(text):
                # Typed orb command → run the pipeline off the GUI thread so the
                # HUD stays responsive while the brain reasons.
                def _bg_handle():
                    handle_interaction(brain, memory, voice, events, text, source="Text")
                threading.Thread(target=_bg_handle, daemon=True).start()

            def on_stop():
                # Interrupt button / Space / "stop": cut off playback and drop the
                # orb out of its speaking pulse.
                if voice.stop_speaking():
                    gui.signals.speaking_state.emit(False)
                    events.log("sys", "speech interrupted")

            def on_mic_toggle():
                # Push-to-talk: flip the continuous listener on/off (orb 'M' key
                # or right-click menu). Muted = audio is dropped before STT.
                active = voice.toggle_listening()
                if active:
                    events.log("ok", "mic: LISTENING")
                else:
                    events.log("warn", "mic: MUTED (push-to-talk)")

            gui.signals.play_clicked.connect(on_play)
            gui.signals.mic_clicked.connect(on_mic)
            gui.signals.text_submitted.connect(on_text)
            gui.signals.stop_speaking.connect(on_stop)
            gui.signals.mic_toggle.connect(on_mic_toggle)

        # Load core systems silently
        global AUTONOMY
        AUTONOMY = AutonomyEngine()
        brain = GenesisBrain(events=events, autonomy=AUTONOMY)
        memory = MemoryManager()
        voice = GenesisAudio()
        AUTONOMY.bind(brain=brain, memory=memory, voice=voice, events=events)

        # Become the PRIMARY: serve the command socket so any later launch
        # (a new terminal, a script) attaches to THIS mind instead of
        # spawning a second out-of-sync Genesis.
        def _remote_chat(text, source):
            return handle_interaction(brain, memory, voice, events, text, source=source)

        def _remote_shutdown():
            global SYSTEM_OFFLINE
            SYSTEM_OFFLINE = True
            if events:
                events.quit()
            else:
                os._exit(0)

        command_server = CommandServer(
            chat_handler=_remote_chat,
            status_handler=brain.self_status,
            shutdown_handler=_remote_shutdown,
        )
        command_server.start()
        import atexit
        atexit.register(command_server.stop)

        # Start Go sensor — but only if one isn't already serving its socket.
        # Without this guard every launch leaked another daemon (they accumulated
        # and chewed through RAM on the host). We also kill the one WE started on
        # exit so it never outlives this process.
        proj_root = os.path.dirname(os.path.abspath(__file__))
        sensor_bin = os.path.join(proj_root, "system", "sensor")
        SENSOR_SOCK = "/tmp/cerberus.sock"
        if os.path.exists(sensor_bin) and not os.path.exists(SENSOR_SOCK):
            _sensor_proc = subprocess.Popen(
                [sensor_bin], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            import atexit
            atexit.register(lambda: _sensor_proc.terminate())

        # Restore stderr
        os.dup2(old_stderr, 2)
        os.close(devnull)
        os.close(old_stderr)

    except Exception as e:
        os.dup2(old_stderr, 2)
        console.print(f"[bold red]CRITICAL FAILURE:[/bold red] {str(e)}")
        return

    if use_gui:
        # HUD on the main thread (Qt requires it); chat loop on a worker thread.
        import threading
        gui.show()
        worker = threading.Thread(
            target=chat_loop, args=(brain, memory, voice, events), daemon=True
        )
        worker.start()
        app.exec()
    else:
        chat_loop(brain, memory, voice, None)


if __name__ == "__main__":
    main()
