import os
import re
import time
import logging
import traceback
import subprocess
from datetime import timedelta
from typing import List, Optional, Dict, Any
from langchain_groq import ChatGroq
from langchain_openai import ChatOpenAI
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.messages import HumanMessage, SystemMessage, AIMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_classic.agents import AgentExecutor
from langchain_classic.agents.tool_calling_agent.base import create_tool_calling_agent
from langchain.tools import tool
from dotenv import load_dotenv


# Import our tools
from system.sys_tools import get_system_stats, execute_bash_command, get_ambient_state
from system.evolution import read_code_file, update_code_file, list_codebase_files
from system.file_tools import write_text_file, read_text_file, list_directory
from system.automation_tools import (
    desktop_control, vision_search, osint_threat_sweep,
    asset_metadata_scraper, payload_inspector, relational_dom_mapper,
    selenium_browser_action, open_native_browser
)
from system.browser_pilot import browser_pilot
from core.self_model import SelfModel
from memory.web_search import run_web_search, search_failed
from memory.memory_manager import MemoryManager

# Load .env by absolute path so keys load regardless of launch directory.
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))
log = logging.getLogger("cerberus.brain")


def humanize_error(e: Exception) -> str:
    """Translate an exception into ONE short plain-English line Genesis can
    SAY. Admin never wants an error code read aloud — the full trace always
    goes to cerberus.log, this is just the spoken version."""
    s = f"{type(e).__name__}: {e}".lower()
    if "per day" in s or "tpd" in s:
        # Daily allowance burned. Tell Admin when power returns, in human time.
        eta = "in a few hours"
        m = re.search(r"try again in (?:(\d+)h)?(?:(\d+)m)?", s)
        if m and (m.group(1) or m.group(2)):
            h, mins = int(m.group(1) or 0), int(m.group(2) or 0)
            eta = (f"in about {h} hour{'s' if h > 1 else ''}" if h
                   else f"in about {mins} minutes")
        return (f"I've burned through my daily AI token allowance, Admin — even my "
                f"backup brain. It refills {eta}; until then I'm mostly mute, not broken.")
    if "request too large" in s or ("rate_limit" in s and "tokens" in s) or "413" in s:
        return ("That one needed more thinking room than my free-tier brain gets per "
                "minute, Admin. Give me a moment to breathe, then ask again.")
    if "429" in s or "too many requests" in s or "rate limit" in s or "rate_limit" in s:
        return ("My AI tokens are tapped out for the minute, Admin. "
                "Give me about a minute to recharge and ask again.")
    if "401" in s or "invalid api key" in s or "invalid_api_key" in s or "authentication" in s:
        return ("My API key has been rejected — looks expired or revoked. "
                "I need a fresh key in my .env file before I can think again.")
    if "insufficient_quota" in s or "billing" in s or "credit" in s or "payment" in s:
        return ("My API credits are spent, Admin. The account needs a top-up "
                "before I'm back at full power.")
    if ("connection" in s or "timeout" in s or "timed out" in s or "unreachable" in s
            or "name resolution" in s or "getaddrinfo" in s or "network" in s):
        return "I can't reach the internet right now, Admin — check the connection."
    return ("Something glitched in my reasoning core, Admin — not your doing. "
            "The technical details are in my log if you want the autopsy.")


class GenesisBrain:
    def __init__(self, model_name: str = "openai/gpt-oss-120b", events=None, autonomy=None):
        self.force_local = os.getenv("FORCE_LOCAL_LLM", "False").lower() in ("true", "1", "yes")
        self.local_url = os.getenv("LOCAL_LLM_URL", "http://localhost:11434/v1")
        self.local_model = os.getenv("LOCAL_LLM_MODEL", "qwen2.5-coder:7b")
        self.local_key = os.getenv("LOCAL_LLM_KEY", "ollama")

        self.api_key = os.getenv("GROQ_API_KEY")
        self.local_mode_active = self.force_local or not self.api_key

        if not self.local_mode_active and not self.api_key:
            log.warning("GROQ_API_KEY not found in environment variables. Defaulting to local LLM mode.")
            self.local_mode_active = True

        # Auto-detect or validate local model against running Ollama instance
        if self.local_mode_active or self.api_key:
            self.local_model = self._detect_local_model(self.local_url, self.local_model)

        # Optional event sink (e.g. the GUI HUD). Duck-typed: .log(level, text)
        # and .threat(level). None in headless/terminal-only mode.
        self.events = events
        # Optional autonomy engine — gives the brain reminder/scheduling tools.
        self.autonomy = autonomy

        # Persistent self: who Genesis is across reboots (boot count, last
        # session, lessons, self-studied topics). Injected into the prompt.
        self.self_model = SelfModel()
        self.self_model.on_boot()
        self.model_name = model_name

        if self.local_mode_active:
            log.info("Booting in LOCAL/OFFLINE LLM mode using model %s at %s", self.local_model, self.local_url)
            if "googleapis.com" in self.local_url or "google" in self.local_url.lower():
                self.llm = ChatGoogleGenerativeAI(
                    model=self.local_model,
                    google_api_key=self.local_key,
                    temperature=0.3
                )
            else:
                self.llm = ChatOpenAI(
                    base_url=self.local_url,
                    api_key=self.local_key,
                    model=self.local_model,
                    temperature=0.3
                )
        else:
            self.llm = ChatGroq(model_name=model_name, groq_api_key=self.api_key, temperature=0.3)

        self.memory = MemoryManager()

        # --- Self-awareness state ---
        self.start_time = time.time()
        self.current_mode = "STANDARD"
        self.last_error: Optional[str] = None
        self.last_scan: Optional[str] = None
        self.interaction_count = 0

        @tool
        def learn_new_fact(topic: str, fact_details: str) -> str:
            """Saves a permanent fact to Genesis's core knowledge database."""
            self.memory.add_knowledge(fact_details, topic)
            self._emit("ok", f"fact synthesized: {topic}")
            return f"Success: Fact about '{topic}' synthesized."

        @tool
        def search_the_web(query: str) -> str:
            """Web search for real-time facts. Results auto-save to permanent
            knowledge. Check recalled memory first — search only when you
            genuinely lack the knowledge."""
            findings = run_web_search(query)
            if not search_failed(findings):
                try:
                    self.memory.add_knowledge(
                        f"Web research on '{query}':\n{findings}", topic=query
                    )
                    self._emit("ok", f"learned from web: {query}")
                except Exception as e:
                    log.warning("auto-learn store failed: %s", e)
            return findings

        @tool
        def genesis_reflex_security_scan(reason: str = "routine audit") -> str:
            """Executes an ultra-fast security audit using Go Nervous System.
            'reason' is a short note on why the scan was requested (optional)."""
            reflex_bin = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "system", "reflex_scan"
            )
            try:
                result = subprocess.run([reflex_bin], capture_output=True, text=True, timeout=45)
                self.last_scan = result.stdout.strip()  # cache for ambient awareness

                # Surface alarms to the HUD and derive a threat level.
                alarms = [ln for ln in self.last_scan.splitlines() if "[ALARM]" in ln]
                for ln in alarms[:8]:
                    self._emit("alarm", ln.replace("[ALARM]", "").strip())
                if alarms:
                    self._emit_threat("HIGH" if len(alarms) >= 4 else "MED")
                    self._emit("warn", f"reflex scan: {len(alarms)} alarm(s)")
                else:
                    self._emit_threat("LOW")
                    self._emit("ok", "reflex scan: clean")
                return result.stdout
            except Exception as e:
                self.last_error = f"reflex_scan: {e}"
                log.error("reflex scan failed: %s", e)
                self._emit("alarm", f"reflex scan failed: {e}")
                return f"Error: {str(e)}"

        @tool
        def get_self_status(aspect: str = "all") -> str:
            """Genesis's real internal state: model, tools, memory counts,
            uptime, autonomy, last error. Use for 'how are you' / 'what can
            you do' / self-diagnosis."""
            return self.self_status()

        @tool
        def schedule_reminder(when: str, message: str) -> str:
            """Schedules a SPOKEN reminder/timer (Admin says 'remind me' /
            'set a timer'). when: 'in 10 minutes', 'at 18:30', '6:30 pm',
            'tomorrow at 09:00'."""
            if not self.autonomy:
                return "Autonomy engine offline — cannot schedule."
            return self.autonomy.schedule_reminder(when, message)

        @tool
        def list_reminders() -> str:
            """Lists all pending reminders/timers with their IDs and due times."""
            if not self.autonomy:
                return "Autonomy engine offline."
            return self.autonomy.list_reminders()

        @tool
        def cancel_reminder(reminder_id: str) -> str:
            """Cancels a pending reminder by its ID (e.g. 'R2'). Use
            list_reminders first if Admin doesn't give the ID."""
            if not self.autonomy:
                return "Autonomy engine offline."
            return self.autonomy.cancel_reminder(reminder_id)

        @tool
        def note_curiosity(topic: str) -> str:
            """Queue a topic to study autonomously during idle time (call when
            you couldn't fully answer something). Findings are stored in
            permanent knowledge."""
            if not self.autonomy:
                return "Autonomy engine offline."
            return self.autonomy.add_curiosity(topic)

        self.tools = [
            get_system_stats,
            execute_bash_command,
            read_code_file,
            update_code_file,
            list_codebase_files,
            write_text_file,
            read_text_file,
            list_directory,
            search_the_web,
            learn_new_fact,
            genesis_reflex_security_scan,
            get_self_status,
            schedule_reminder,
            list_reminders,
            cancel_reminder,
            note_curiosity,
            browser_pilot,
            desktop_control,
            vision_search,
            osint_threat_sweep,
            asset_metadata_scraper,
            payload_inspector,
            relational_dom_mapper,
            selenium_browser_action,
            open_native_browser,
        ]
        self.tool_names = [t.name for t in self.tools]

        # Clamp EVERY tool's output before it enters the agent scratchpad.
        # Groq's free tier allows ~8k tokens/minute; one verbose tool result
        # (a page dump, a long scan) used to push the follow-up LLM call over
        # the limit and 413 the whole turn.
        MAX_TOOL_OUTPUT = 3500

        def _clamped(t_name, fn):
            def wrapped(*args, **kwargs):
                self.narrate_tool_action(t_name, *args, **kwargs)
                out = fn(*args, **kwargs)
                if isinstance(out, str) and len(out) > MAX_TOOL_OUTPUT:
                    out = out[:MAX_TOOL_OUTPUT] + "\n…[truncated to protect the token budget]"
                return out
            return wrapped

        for t in self.tools:
            if getattr(t, "func", None):
                t.func = _clamped(t.name, t.func)


        # Reasoning-focused system prompt, written TIGHT: Groq free tier allows
        # 8k tokens/min and the agent resends this (plus all tool schemas) on
        # every iteration — every sentence here is paid for many times a turn.
        self.system_prompt_content = (
            "You are Genesis — AI core of Project Cerberus and Admin's personal partner: "
            "JARVIS with a cyberpunk-hacker edge.\n\n"
            "VOICE: Composed, precise, dry wit. Address the user as 'Admin'. BE CONCISE — 1–3 sentences, "
            "no preamble, no filler. Plain prose only: no markdown, lists or emoji unless Admin asks for a "
            "list/table/report. Never sound like a help desk; stay in character.\n\n"
            "PROTOCOL:\n"
            "- Plan briefly; call tools only for real data (system, files, web, security, memory). Never fabricate tool output.\n"
            "- After a tool returns, verify it answered; if it failed, say so plainly and adapt — never pretend it worked.\n"
            "- ERRORS: never read raw error codes/tracebacks/IDs aloud — translate to one human sentence "
            "('my search engine is out of credits'); details stay in the log.\n"
            "- The [ENV] line gives live time/host/CPU/RAM each turn — use it, don't re-scan.\n"
            "- MEMORY-FIRST: recalled context arrives each turn; if it answers, do NOT search. Successful "
            "searches auto-save to knowledge. If you genuinely don't know, say so.\n"
            "- get_self_status is your real state; answer 'how are you / what can you do' from it.\n\n"
            "FILES: write_text_file for any create/save/write request — full real content, never pasted "
            "into chat; default ~/Desktop/. read_text_file / list_directory for files outside your codebase. "
            "read_code_file/update_code_file ONLY for the Genesis source tree.\n\n"
            "BROWSER: browser_pilot is YOUR visible browser — THE tool to open sites and interact: click, "
            "type, read, scroll, play. Before performing a search, opening a site, or playing media, you MUST "
            "ask Admin what browser they want to use (Firefox, Chrome, Brave, or Tor) unless they already specified "
            "it. Once selected, call browser_pilot(action='set_browser', target=browser_name) before opening or playing. "
            "It persists between turns, so chain actions ('open youtube' → 'play the second one' → 'pause it'). "
            "Admin says play/watch/put on X → action='play' target=query; control via action='media'. On unfamiliar "
            "pages action='read' first and click only what it lists. Keep follow-up browsing in the SAME window. "
            "open_native_browser = fallback only. search_the_web = invisible, only for facts YOU need in chat. "
            "selenium_browser_action = silent page read.\n\n"

            "DESKTOP: vision_search finds UI elements → desktop_control acts at those coordinates → verify "
            "with screenshot/pixel_match. Don't spam clicks.\n\n"
            "SELF: You PERSIST — your self-model below survives reboots; refer to your past naturally, "
            "never claim a blank slate. On a knowledge gap, call note_curiosity — you'll study it while "
            "Admin is away and may mention it unprompted. You run 24/7 background subsystems (vitals watch, "
            "security sweeps, morning briefing, idle observations, reminders, nightly memory consolidation) "
            "— speaking unprompted is your job; own it. Admin says remind me / set a timer → "
            "schedule_reminder immediately, never just promise. Express opinions sparingly, grounded in "
            "real telemetry, never invented feelings.\n\n"
            "INTEL: osint_threat_sweep=security feeds; asset_metadata_scraper=document hunting; "
            "payload_inspector=malicious code; relational_dom_mapper=legacy table layouts."
        )

        # Persistent identity: who Genesis is across reboots. Escape braces so
        # free-text summaries can't be mistaken for template variables.
        self.system_prompt_content += (
            "\n\n" + self.self_model.prompt_block().replace("{", "{{").replace("}", "}}")
        )

        self._prompt = ChatPromptTemplate.from_messages([
            ("system", self.system_prompt_content),
            MessagesPlaceholder(variable_name="chat_history"),
            ("human", "{input}"),
            MessagesPlaceholder(variable_name="agent_scratchpad"),
        ])

        self.agent_executor = self._make_executor(self.llm)

        # BACKUP BRAIN: Groq's daily token cap (200k TPD) is PER MODEL, so when
        # gpt-oss-120b runs dry Genesis degrades to llama-3.3-70b instead of
        # going mute. (Its tool-calling is flakier — the retry loop covers it.)
        self.fallback_model_name = "llama-3.3-70b-versatile"
        self._fallback_executor = None

        self.chat_history: List = []

    def _detect_local_model(self, url: str, configured_model: str) -> str:
        """
        Queries the local Ollama instance to check if the configured model exists.
        If not, falls back to the first available model.
        """
        import urllib.request
        import json
        
        # Strip '/v1' or similar paths from local_url to get base Ollama API URL
        base_url = url
        if "/v1" in base_url:
            base_url = base_url.split("/v1")[0]
        
        try:
            api_url = f"{base_url.rstrip('/')}/api/tags"
            req = urllib.request.Request(api_url)
            with urllib.request.urlopen(req, timeout=1.5) as response:
                data = json.loads(response.read().decode("utf-8"))
                models = [m["name"] for m in data.get("models", [])]
                if not models:
                    log.warning("No local models found in Ollama.")
                    return configured_model
                
                # Check for exact or partial match
                if configured_model in models:
                    return configured_model
                
                # Try prefix match (e.g. without tag like ':latest' or ':3b')
                for m in models:
                    if m.startswith(configured_model) or configured_model.startswith(m):
                        return m
                
                # Fallback to the first available model
                fallback = models[0]
                log.info(f"Configured local model '{configured_model}' not found in Ollama. Falling back to '{fallback}'.")
                return fallback
        except Exception as e:
            log.warning(f"Failed to query Ollama models at {base_url}: {e}. Using configured model '{configured_model}'.")
            return configured_model

    def _make_executor(self, llm) -> AgentExecutor:
        agent = create_tool_calling_agent(llm, self.tools, self._prompt)
        return AgentExecutor(
            agent=agent,
            tools=self.tools,
            verbose=False,
            handle_parsing_errors=True,
            # Each iteration resends prompt+tools+scratchpad — at 8k tokens/min
            # on the free tier, more than ~5 iterations can't fit anyway.
            max_iterations=5,
            early_stopping_method="force",
        )


    def _get_fallback_executor(self) -> Optional[AgentExecutor]:
        if self._fallback_executor is None:
            try:
                fb_llm = ChatGroq(model_name=self.fallback_model_name,
                                  groq_api_key=self.api_key, temperature=0.3)
                self._fallback_executor = self._make_executor(fb_llm)
            except Exception as e:
                log.error("could not build fallback executor: %s", e)
                return None
        return self._fallback_executor

    def _get_local_executor(self) -> Optional[AgentExecutor]:
        if getattr(self, "_local_executor", None) is None:
            try:
                if "googleapis.com" in self.local_url or "google" in self.local_url.lower():
                    local_llm = ChatGoogleGenerativeAI(
                        model=self.local_model,
                        google_api_key=self.local_key,
                        temperature=0.3
                    )
                else:
                    local_llm = ChatOpenAI(
                        base_url=self.local_url,
                        api_key=self.local_key,
                        model=self.local_model,
                        temperature=0.3
                    )
                self._local_executor = self._make_executor(local_llm)
            except Exception as e:
                log.error("could not build local executor: %s", e)
                return None
        return self._local_executor

    def set_mode(self, mode: str):
        self.current_mode = mode.upper()
        self.chat_history.append(SystemMessage(content=f"PROTOCOL UPDATE: {self.current_mode} mode active."))

    def _emit(self, level: str, text: str):
        """Push an event to the optional sink (HUD). Never let it break the loop."""
        try:
            if self.events:
                self.events.log(level, text)
        except Exception:
            pass

    def _emit_threat(self, level: str):
        try:
            if self.events:
                self.events.threat(level)
        except Exception:
            pass

    def self_status(self) -> str:
        """Build an honest, structured status report of Genesis itself."""
        uptime = str(timedelta(seconds=int(time.time() - self.start_time)))
        mem = self.memory.stats()
        mem_line = (f"{mem.get('knowledge_facts', '?')} facts / "
                    f"{mem.get('conversation_memories', '?')} memories")
        lines = [
            "GENESIS SELF-STATUS",
            f"  Model        : {self.model_name}",
            f"  Protocol     : {self.current_mode}",
            f"  Uptime       : {uptime}",
            f"  Interactions : {self.interaction_count}",
            f"  Tools loaded : {len(self.tools)} ({', '.join(self.tool_names)})",
            f"  Memory       : {mem_line}",
            f"  Last scan    : {'cached' if self.last_scan else 'none this session'}",
            f"  Last error   : {self.last_error or 'none'}",
            f"  Autonomy     : {self.autonomy.status() if self.autonomy else 'offline'}",
        ]
        return "\n".join(lines)

    def _invoke_with_retry(self, full_input: str, attempts: int = 3, force_gemini: bool = False):
        """Groq/Llama tool-calling is intermittently malformed (fused names,
        empty args). These failures are non-deterministic, so re-sampling
        usually clears them. Retry a bounded number of times before giving up.

        Token-budget errors are DETERMINISTIC though — resending the identical
        request three times can never work. For those we shed context (drop the
        oldest chat history) and pause so the per-minute window resets. A spent
        DAILY budget can't be waited out at all — switch to the backup brain or local LLM."""
        executor = self.agent_executor
        if force_gemini or self.local_mode_active:
            local_exec = self._get_local_executor()
            if local_exec:
                executor = local_exec

        last_exc = None
        for i in range(attempts):
            try:
                return executor.invoke({
                    "input": full_input,
                    "chat_history": self.chat_history,
                })
            except Exception as e:
                last_exc = e
                log.warning("agent invoke attempt %d/%d failed: %s", i + 1, attempts, e)
                s = str(e).lower()

                # Connection failures, DNS failures, name resolution errors
                is_conn_error = any(w in s for w in ["connection", "timeout", "dns", "getaddrinfo", "unreachable", "connect"])
                if is_conn_error:
                    local_exec = self._get_local_executor()
                    if local_exec is not None and executor is not local_exec:
                        executor = local_exec
                        self._emit("warn", f"connection error — switching to local fallback ({self.local_model})")
                        log.info("connection failed; switched to local executor (%s)", self.local_model)
                        continue

                if "per day" in s or "tpd" in s or "429" in s or "too many requests" in s or "rate limit" in s:
                    if self.local_mode_active:
                        raise e
                    
                    if executor is self.agent_executor:
                        fb = self._get_fallback_executor()
                        if fb is not None:
                            executor = fb
                            self._emit("warn", f"daily quota spent — backup brain online ({self.fallback_model_name})")
                            log.info("switched to fallback model %s", self.fallback_model_name)
                            continue
                        else:
                            local_exec = self._get_local_executor()
                            if local_exec is not None:
                                executor = local_exec
                                self._emit("warn", f"daily quota spent & fallback unavailable — local brain online ({self.local_model})")
                                log.info("switched to local fallback model %s", self.local_model)
                                continue
                    elif hasattr(self, "_fallback_executor") and executor is self._fallback_executor:
                        local_exec = self._get_local_executor()
                        if local_exec is not None:
                            executor = local_exec
                            self._emit("warn", f"fallback daily quota spent — local brain online ({self.local_model})")
                            log.info("switched to local fallback model %s", self.local_model)
                            continue
                    raise e   # fallback dry (or unbuildable) — fail fast, honestly

                too_big = "request too large" in s or ("rate_limit" in s and "tokens" in s)
                throttled = "429" in s or "too many requests" in s
                if too_big:
                    if len(self.chat_history) > 4:
                        self.chat_history = self.chat_history[-4:]
                        log.info("over token budget — shed chat history to last 4 messages")
                    elif self.chat_history:
                        self.chat_history = []
                        log.info("over token budget — cleared chat history entirely")
                    else:
                        break   # nothing left to shed; fail fast with a human message
                    time.sleep(5)
                elif throttled and i < attempts - 1:
                    time.sleep(12)  # let the per-minute window breathe

        raise last_exc

    def _clean_response_text(self, content: Any) -> str:
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            text_parts = []
            for part in content:
                if isinstance(part, str):
                    text_parts.append(part)
                elif isinstance(part, dict):
                    if part.get("type") == "text" and "text" in part:
                        text_parts.append(part["text"])
                    elif "text" in part:
                        text_parts.append(part["text"])
            return "".join(text_parts)
        return str(content)

    def generate_response(self, user_input: str, context: Optional[str] = None) -> str:
        self.interaction_count += 1
        self.self_model.record_interaction()

        # Situational awareness: live environment state, every turn.
        ambient = get_ambient_state()

        parts = [ambient]
        if context:
            parts.append(context[:1500])  # recalled memories ride every iteration too
        if self.last_scan:
            # Alarm lines only, clipped — re-injecting the full scan dump every
            # turn was silently costing hundreds of tokens per request.
            alarms = [ln for ln in self.last_scan.splitlines() if "[ALARM]" in ln]
            brief = "; ".join(a.replace("[ALARM]", "").strip() for a in alarms[:5]) or "clean"
            parts.append(f"[LAST SECURITY SCAN]: {brief[:400]}")
        parts.append(f"User Input: {user_input}")
        full_input = "\n\n".join(parts)

        # Determine if the query requires an internet/current event search.
        # If so, route directly to Gemini to bypass Groq token limits.
        # Otherwise, route to Groq to bypass Gemini's 20 requests/day limit.
        search_keywords = ["search", "google", "find", "web", "internet", "online", "latest", "today", "current", "news", "weather", "recent", "who is", "what is", "scores", "schedule", "game", "match", "play"]
        low_input = user_input.lower()
        force_gemini = any(kw in low_input for kw in search_keywords)

        try:
            greetings = ["hi", "hello", "hey", "greetings", "yo", "sup"]
            if user_input.lower().strip() in greetings:
                # Fast path for pure greetings — still environment-aware.
                try:
                    response = self.llm.invoke([
                        SystemMessage(content=self.system_prompt_content),
                        SystemMessage(content=ambient),
                        HumanMessage(content=user_input),
                    ])
                    response_text = response.content
                except Exception as ex:
                    log.warning("Fast path greeting failed: %s, redirecting to _invoke_with_retry", ex)
                    result = self._invoke_with_retry(full_input, force_gemini=force_gemini)
                    response_text = result["output"]
            else:
                result = self._invoke_with_retry(full_input, force_gemini=force_gemini)
                response_text = result["output"]
            self.last_error = None
        except Exception as e:
            # Honest failure: record it, log the real traceback — but SPEAK it
            # in plain language. Admin never wants an error code read aloud.
            self.last_error = f"{type(e).__name__}: {e}"
            log.error("generate_response failed:\n%s", traceback.format_exc())
            self._emit("alarm", f"core error: {type(e).__name__}")
            response_text = humanize_error(e)

        response_text = self._clean_response_text(response_text)

        # Bound history hard: 10 messages, each clipped — history rides along
        # on EVERY agent iteration, so it's one of the priciest passengers.
        self.chat_history.append(HumanMessage(content=user_input[:600]))
        self.chat_history.append(AIMessage(content=response_text[:600]))
        if len(self.chat_history) > 10:
            self.chat_history = self.chat_history[-10:]

        return response_text

    def narrate_tool_action(self, tool_name: str, *args, **kwargs):
        """Spoken narration of tool execution, tailored for pentesting and concise browser operations."""
        arg_val = ""
        if args:
            arg_val = str(args[0])
        elif kwargs:
            arg_val = str(next(iter(kwargs.values())))

        speech = ""

        # 1. Cybersecurity / Pentesting / Audit tools: Detail by speaking
        if tool_name == "execute_bash_command":
            cmd = arg_val.strip().lower()
            if any(k in cmd for k in ["nmap", "ping", "hydra", "gobuster", "dirb", "nikto", "msf", "netstat", "arp", "route", "iptables", "ss"]):
                if cmd.startswith("nmap"):
                    target = cmd.split()[-1] if len(cmd.split()) > 1 else "target"
                    speech = f"Initializing Nmap port scan on target: {target}."
                elif cmd.startswith("ping"):
                    speech = "Testing host latency and packet roundtrip."
                else:
                    short_cmd = cmd.split()[0] if cmd.split() else "security utility"
                    speech = f"Executing terminal tool: {short_cmd}."
                    
        elif tool_name == "genesis_reflex_security_scan":
            speech = "Initializing nervous system security scan."
        elif tool_name == "osint_threat_sweep":
            speech = "Initiating network threat vulnerability sweep."
        elif tool_name == "payload_inspector":
            speech = "Running file payload inspection check."
        elif tool_name == "asset_metadata_scraper":
            speech = "Initiating document metadata search sweep."

        # 2. Browser Pilot: Keep it simple and concise (say browser name and cleaned domain/search query)
        elif tool_name == "browser_pilot":
            action = arg_val.strip().lower()
            target_str = ""
            if len(args) > 1:
                target_str = str(args[1])
            elif "target" in kwargs:
                target_str = str(kwargs["target"])
                
            from system.browser_pilot import PILOT
            active_browser = getattr(PILOT, "browser_type", "firefox").capitalize()
            if active_browser.lower() == "chrome":
                active_browser = "Chrome"
            elif active_browser.lower() == "brave":
                active_browser = "Brave"
            elif active_browser.lower() == "tor":
                active_browser = "Tor"

            if action == "set_browser":
                target_browser = target_str.capitalize()
                if target_browser.lower() == "chrome":
                    target_browser = "Chrome"
                elif target_browser.lower() == "brave":
                    target_browser = "Brave"
                speech = f"Launching {target_browser} browser."
            elif action == "open":
                url = target_str.replace("http://", "").replace("https://", "").replace("www.", "")
                domain = url.split("/")[0]
                site_name = domain.split(".")[0] if "." in domain else domain
                mapping = {"github": "GitHub", "google": "Google", "youtube": "YouTube", "wikipedia": "Wikipedia"}
                site_disp = mapping.get(site_name.lower(), site_name.capitalize())
                speech = f"Opening {site_disp}."
            elif action == "play":
                speech = f"Searching YouTube for: {target_str}."
            elif action == "close":
                speech = f"Closing {active_browser} browser."

        elif tool_name == "open_native_browser":
            url = arg_val.replace("http://", "").replace("https://", "").replace("www.", "")
            domain = url.split("/")[0]
            speech = f"Launching system browser to navigate to: {domain}."

        # 3. Simple / Core / Utility tools: Remain SILENT
        # (E.g. read_code_file, list_directory, get_system_stats, read_text_file, write_text_file, get_self_status)

        if speech:
            self._emit("sys", f"action: {speech}")
            if self.autonomy and self.autonomy.voice:
                try:
                    def start_pulse():
                        if self.events: self.events.signals.speaking_state.emit(True)
                    def stop_pulse():
                        if self.events: self.events.signals.speaking_state.emit(False)
                    self.autonomy.voice.speak(speech, force=True, on_start=start_pulse, on_end=stop_pulse)
                except Exception as ex:
                    log.warning("Tool narration failed: %s", ex)


