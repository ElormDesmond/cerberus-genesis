import os
import logging
from tavily import TavilyClient
from dotenv import load_dotenv
from langchain.tools import tool

log = logging.getLogger("cerberus.websearch")

# Load .env by absolute path so keys load regardless of launch directory.
_ENV_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
load_dotenv(_ENV_PATH)

# Keep results COMPACT. Groq's free tier allows ~8k tokens per minute and a
# full-fat Tavily response (~10,000 chars) alone blew the whole budget — the
# next LLM call 413'd and Admin heard an error dump instead of an answer.
MAX_RESULTS = 4
PER_RESULT_CHARS = 280
TOTAL_CHARS = 1800


def _key_is_unset(k: str) -> bool:
    """True if the key is missing or an unfilled placeholder (e.g. 'your_..._here')."""
    if not k:
        return True
    low = k.strip().lower()
    return low.startswith("your") or "here" in low or low.startswith("<")


def _clip(text: str, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def _tavily_search(query: str, api_key: str) -> str:
    client = TavilyClient(api_key=api_key)
    response = client.search(
        query=query, search_depth="basic",
        include_answer=True, max_results=MAX_RESULTS,
    )
    parts = []
    answer = response.get("answer")
    if answer:
        parts.append(f"Summary: {_clip(answer, 500)}")
    for r in response.get("results", [])[:MAX_RESULTS]:
        parts.append(f"- {r['title']}: {_clip(r.get('content', ''), PER_RESULT_CHARS)}")
    if not parts:
        raise RuntimeError("Tavily returned no results")
    return _clip("\n".join(parts), TOTAL_CHARS)


def _ddg_search(query: str) -> str:
    """Keyless fallback — DuckDuckGo via ddgs. No quota, no API key, so the
    web stays reachable even when Tavily is down or out of credits."""
    from ddgs import DDGS
    results = DDGS().text(query, max_results=MAX_RESULTS)
    if not results:
        raise RuntimeError("DuckDuckGo returned no results")
    parts = [f"- {r.get('title', '?')}: {_clip(r.get('body', ''), PER_RESULT_CHARS)}"
             for r in results[:MAX_RESULTS]]
    return _clip("(via DuckDuckGo fallback)\n" + "\n".join(parts), TOTAL_CHARS)


def run_web_search(query: str) -> str:
    """Raw web search (no memory side-effects). Tries Tavily first (richer,
    synthesized answer), falls back to keyless DuckDuckGo on ANY Tavily
    problem — missing key, exhausted quota, network error. Only if both
    engines fail does it return an offline notice (in plain language, so the
    brain can relay it without reading an error code aloud)."""
    # Re-read .env live so an updated key is picked up without a restart.
    load_dotenv(_ENV_PATH, override=True)
    api_key = os.getenv("TAVILY_API_KEY")

    if not _key_is_unset(api_key):
        try:
            return _tavily_search(query, api_key)
        except Exception as e:
            log.warning("Tavily search failed (%s) — falling back to DuckDuckGo", e)
    else:
        log.info("no Tavily key — using DuckDuckGo")

    try:
        return _ddg_search(query)
    except Exception as e:
        log.error("all web search engines failed: %s", e)

    return ("Web search is offline: neither search engine is reachable right now. "
            "Most likely the internet connection is down. Tell Admin in plain words "
            "that you can't reach the web at the moment — do NOT read error codes.")


def search_failed(text: str) -> bool:
    """True if a run_web_search result should NOT be learned from."""
    low = text.lower()
    return (not text
            or low.startswith("web search is offline")
            or low.startswith("error during web search")
            or "no relevant web results" in low)


@tool
def search_the_web(query: str) -> str:
    """Performs a web search to find real-time information or answers to complex questions. Returns a concise summary of findings."""
    return run_web_search(query)
