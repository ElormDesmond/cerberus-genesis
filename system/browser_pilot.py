"""
Genesis Browser Pilot — a persistent, VISIBLE browser that Genesis drives.

Unlike open_native_browser (fire-and-forget URL) or the old one-shot headless
scraper, the pilot keeps ONE real Firefox window alive across tool calls, so
Genesis can open a site, then click links, type into fields, play and control
YouTube videos — exactly like an operator sitting at the keyboard.

The window is Admin's to watch (and use); if Admin closes it, the pilot
notices and quietly starts a fresh one on the next command.
"""
import logging
import time
import urllib.parse

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.firefox.options import Options as FirefoxOptions
from selenium.webdriver.firefox.service import Service as FirefoxService
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from webdriver_manager.firefox import GeckoDriverManager
from langchain.tools import tool

log = logging.getLogger("cerberus.pilot")

_READ_CHARS = 1600     # keep page dumps inside the Groq token budget
_MAX_LINKS = 10


class BrowserPilot:
    """Singleton owner of the driven Firefox window."""

    def __init__(self):
        self._driver = None
        self.browser_type = "firefox"

    # ---- lifecycle ------------------------------------------------------- #
    def _alive(self) -> bool:
        if self._driver is None:
            return False
        try:
            _ = self._driver.title   # raises if Admin closed the window
            return True
        except Exception:
            try:
                self._driver.quit()
            except Exception:
                pass
            self._driver = None
            return False

    def set_browser(self, name: str) -> str:
        self.close()  # close active session if any
        name = name.lower().strip()
        if name not in ("firefox", "chrome", "brave", "tor"):
            return f"Error: Unsupported browser '{name}'. Supported: firefox, chrome, brave, tor."
            
        import shutil
        if name == "brave" and not (shutil.which("brave-browser") or shutil.which("brave")):
            return "Warning: Brave binary not found in PATH, but I will try to launch it."
        if name == "chrome" and not (shutil.which("google-chrome") or shutil.which("google-chrome-stable") or shutil.which("chromium") or shutil.which("chromium-browser")):
            return "Warning: Google Chrome / Chromium binary not found in PATH."
            
        self.browser_type = name
        return f"Browser pilot set to {name}."

    def _ensure(self):
        if self._alive():
            return self._driver
            
        browser = getattr(self, "browser_type", "firefox").lower()
        log.info("Launching pilot browser: %s", browser)
        
        if browser == "firefox":
            from selenium.webdriver.firefox.options import Options as FirefoxOptions
            from selenium.webdriver.firefox.service import Service as FirefoxService
            from webdriver_manager.firefox import GeckoDriverManager
            opts = FirefoxOptions()
            opts.set_preference("media.autoplay.default", 0)
            opts.set_preference("media.autoplay.blocking_policy", 0)
            opts.set_preference("dom.webnotifications.enabled", False)
            opts.set_preference("media.volume_scale", "1.0")
            self._driver = webdriver.Firefox(
                service=FirefoxService(GeckoDriverManager().install()), options=opts
            )
        elif browser == "chrome":
            from selenium.webdriver.chrome.options import Options as ChromeOptions
            from selenium.webdriver.chrome.service import Service as ChromeService
            from webdriver_manager.chrome import ChromeDriverManager
            opts = ChromeOptions()
            opts.add_argument("--disable-notifications")
            opts.add_argument("--autoplay-policy=no-user-gesture-required")
            self._driver = webdriver.Chrome(
                service=ChromeService(ChromeDriverManager().install()), options=opts
            )
        elif browser == "brave":
            from selenium.webdriver.chrome.options import Options as ChromeOptions
            from selenium.webdriver.chrome.service import Service as ChromeService
            from webdriver_manager.chrome import ChromeDriverManager
            import shutil
            opts = ChromeOptions()
            brave_path = shutil.which("brave-browser") or shutil.which("brave") or "/usr/bin/brave-browser"
            opts.binary_location = brave_path
            opts.add_argument("--disable-notifications")
            opts.add_argument("--autoplay-policy=no-user-gesture-required")
            self._driver = webdriver.Chrome(
                service=ChromeService(ChromeDriverManager().install()), options=opts
            )
        elif browser == "tor":
            from selenium.webdriver.firefox.options import Options as FirefoxOptions
            from selenium.webdriver.firefox.service import Service as FirefoxService
            from webdriver_manager.firefox import GeckoDriverManager
            import socket
            opts = FirefoxOptions()
            
            # Setup Tor SOCKS routing
            opts.set_preference("network.proxy.type", 1)
            opts.set_preference("network.proxy.socks", "127.0.0.1")
            
            socks_port = 9050
            for port in (9050, 9150):
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                    s.settimeout(0.1)
                    if s.connect_ex(("127.0.0.1", port)) == 0:
                        socks_port = port
                        break
            
            opts.set_preference("network.proxy.socks_port", socks_port)
            opts.set_preference("network.proxy.socks_version", 5)
            opts.set_preference("network.proxy.socks_remote_dns", True)
            
            opts.set_preference("media.autoplay.default", 0)
            opts.set_preference("media.autoplay.blocking_policy", 0)
            opts.set_preference("dom.webnotifications.enabled", False)
            
            home = os.path.expanduser("~")
            tor_exe = os.path.join(home, ".local/share/torbrowser/tbb/x86_64/tor-browser/Browser/firefox")
            if os.path.exists(tor_exe):
                opts.binary_location = tor_exe
                
            self._driver = webdriver.Firefox(
                service=FirefoxService(GeckoDriverManager().install()), options=opts
            )
            
        self._driver.set_window_size(1280, 860)
        self._driver.set_page_load_timeout(35)
        log.info("pilot browser launched (%s)", browser)
        return self._driver


    def close(self) -> str:
        if self._driver:
            try:
                self._driver.quit()
            except Exception:
                pass
            self._driver = None
            return "Pilot browser closed."
        return "Pilot browser wasn't open."

    # ---- helpers ----------------------------------------------------------- #
    @staticmethod
    def _lower_xpath(text: str) -> str:
        """Case-insensitive contains() for XPath 1.0."""
        return ("contains(translate(normalize-space(.), "
                "'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), "
                f"{text.lower()!r})")

    def _dismiss_consent(self, d):
        """Best-effort cookie/consent wall dismissal (YouTube, Google, news)."""
        for label in ("accept all", "reject all", "i agree", "accept", "agree"):
            try:
                btn = d.find_element(
                    By.XPATH, f"//button[{self._lower_xpath(label)}]")
                if btn.is_displayed():
                    d.execute_script("arguments[0].click();", btn)
                    time.sleep(1.0)
                    return
            except Exception:
                continue

    def _find_clickable(self, d, text: str):
        """Hunt for something clickable by its visible text, most-specific first."""
        lx = self._lower_xpath(text)
        strategies = [
            (By.PARTIAL_LINK_TEXT, text),
            (By.XPATH, f"//a[{lx}]"),
            (By.XPATH, f"//button[{lx}]"),
            (By.XPATH, f"//*[@role='button'][{lx}]"),
            (By.XPATH, f"//*[contains(translate(@aria-label, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', "
                       f"'abcdefghijklmnopqrstuvwxyz'), {text.lower()!r})]"),
            (By.XPATH, f"//input[@type='submit'][contains(translate(@value, "
                       f"'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), {text.lower()!r})]"),
        ]
        for by, sel in strategies:
            try:
                for el in d.find_elements(by, sel):
                    if el.is_displayed():
                        return el
            except Exception:
                continue
        return None

    def _click_el(self, d, el):
        d.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
        time.sleep(0.3)
        try:
            el.click()
        except Exception:
            d.execute_script("arguments[0].click();", el)   # JS fallback beats overlays

    # ---- actions ----------------------------------------------------------- #
    def open(self, url: str) -> str:
        d = self._ensure()
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        d.get(url)
        try:
            WebDriverWait(d, 12).until(
                EC.presence_of_element_located((By.TAG_NAME, "body")))
        except Exception:
            pass
        self._dismiss_consent(d)
        return f"Opened '{d.title or url}'. I now control this page — I can click, type, read or play from here."

    def play(self, query: str) -> str:
        """Search YouTube and play the first result."""
        d = self._ensure()
        q = urllib.parse.quote_plus(query)
        d.get(f"https://www.youtube.com/results?search_query={q}")
        self._dismiss_consent(d)
        try:
            WebDriverWait(d, 15).until(EC.presence_of_element_located(
                (By.CSS_SELECTOR, "a#video-title, a[href*='/watch?v=']")))
        except Exception:
            return "YouTube search results never loaded — connection or layout issue."

        video = None
        for sel in ("a#video-title", "a[href*='/watch?v=']"):
            for el in d.find_elements(By.CSS_SELECTOR, sel):
                if el.is_displayed() and "/watch" in (el.get_attribute("href") or ""):
                    video = el
                    break
            if video:
                break
        if not video:
            return f"No playable results for '{query}'."

        title = (video.get_attribute("title") or video.text or query).strip()
        self._click_el(d, video)
        time.sleep(3.0)

        # Make sure it is actually rolling (autoplay can be coy).
        try:
            WebDriverWait(d, 10).until(
                EC.presence_of_element_located((By.TAG_NAME, "video")))
            d.execute_script(
                "var v=document.querySelector('video'); if(v && v.paused) v.play();")
        except Exception:
            pass
        return (f"Now playing on YouTube: {title}. "
                f"I can pause, resume, mute, fullscreen, or skip on command.")

    def media(self, action: str) -> str:
        """Control the page's <video>: pause/resume/mute/unmute/fullscreen/restart/skip."""
        if not self._alive():
            return "No pilot browser open."
        d = self._driver
        a = action.lower().strip()
        js = {
            "pause":   "var v=document.querySelector('video'); if(v) v.pause();",
            "resume":  "var v=document.querySelector('video'); if(v) v.play();",
            "play":    "var v=document.querySelector('video'); if(v) v.play();",
            "mute":    "var v=document.querySelector('video'); if(v) v.muted=true;",
            "unmute":  "var v=document.querySelector('video'); if(v) v.muted=false;",
            "restart": "var v=document.querySelector('video'); if(v) v.currentTime=0;",
            "skip":    "var v=document.querySelector('video'); if(v) v.currentTime+=30;",
        }
        if a in js:
            d.execute_script(js[a])
            return f"Video {a} done."
        if a == "fullscreen":
            try:   # YouTube keyboard shortcut — needs a real key event
                d.find_element(By.TAG_NAME, "body").send_keys("f")
                return "Toggled fullscreen."
            except Exception as e:
                return f"Couldn't toggle fullscreen: {e}"
        return f"Unknown media action '{action}'. Use pause/resume/mute/unmute/fullscreen/restart/skip."

    def click(self, text: str) -> str:
        if not self._alive():
            return "No pilot browser open — use the open action first."
        d = self._driver
        el = self._find_clickable(d, text)
        if not el:
            return (f"Nothing clickable matching '{text}' on this page. "
                    f"Use the read action to see what links exist.")
        label = (el.text or el.get_attribute("aria-label") or text).strip()[:80]
        self._click_el(d, el)
        time.sleep(2.0)
        return f"Clicked '{label}'. Page is now: {d.title}"

    def type_text(self, spec: str) -> str:
        """spec: 'text to type' or 'field hint | text to type'. Presses Enter."""
        if not self._alive():
            return "No pilot browser open — use the open action first."
        d = self._driver
        hint, _, text = spec.partition("|")
        if not text:
            hint, text = "", hint
        hint, text = hint.strip(), text.strip()

        field = None
        candidates = d.find_elements(
            By.CSS_SELECTOR,
            "input[type='search'], input[name='q'], input[type='text'], "
            "textarea, input:not([type='hidden'])")
        for el in candidates:
            if not el.is_displayed():
                continue
            if not hint:
                field = el
                break
            blob = " ".join(filter(None, (
                el.get_attribute("placeholder"), el.get_attribute("aria-label"),
                el.get_attribute("name"), el.get_attribute("id")))).lower()
            if hint.lower() in blob:
                field = el
                break
        if not field:
            return f"No input field found{' matching ' + hint if hint else ''}."
        field.clear()
        field.send_keys(text + Keys.RETURN)
        time.sleep(2.0)
        return f"Typed '{text}' and submitted. Page is now: {d.title}"

    def read(self) -> str:
        if not self._alive():
            return "No pilot browser open."
        d = self._driver
        try:
            body = d.find_element(By.TAG_NAME, "body").text
        except Exception:
            body = ""
        links = []
        for el in d.find_elements(By.TAG_NAME, "a"):
            try:
                t = (el.text or "").strip()
                if t and el.is_displayed() and len(t) > 2:
                    links.append(t[:70])
            except Exception:
                continue
            if len(links) >= _MAX_LINKS:
                break
        out = [f"PAGE: {d.title}", f"URL: {d.current_url}",
               "", body[:_READ_CHARS].strip()]
        if links:
            out += ["", "CLICKABLE: " + " | ".join(links)]
        return "\n".join(out)

    def scroll(self, direction: str) -> str:
        if not self._alive():
            return "No pilot browser open."
        delta = -700 if direction.lower().startswith("up") else 700
        self._driver.execute_script(f"window.scrollBy(0, {delta});")
        return f"Scrolled {direction}."

    def back(self) -> str:
        if not self._alive():
            return "No pilot browser open."
        self._driver.back()
        time.sleep(1.5)
        return f"Went back. Page is now: {self._driver.title}"


PILOT = BrowserPilot()

# Never leave a zombie geckodriver/firefox behind when Genesis powers down.
import atexit
atexit.register(PILOT.close)


@tool
def browser_pilot(action: str, target: str = "") -> str:
    """Genesis's own visible browser: open sites and interact — click, type,
    play/control video. Window persists between calls. Actions:
    set_browser(firefox/chrome/brave/tor) | open(url) | play(YouTube query, plays top hit) |
    media(pause/resume/mute/unmute/fullscreen/restart/skip) |
    click(visible link text) | type('field hint | text') |
    read(page text+links) | scroll(up/down) | back | close."""
    try:
        a = action.lower().strip()
        if a == "set_browser":
            return PILOT.set_browser(target)
        if a == "open":
            return PILOT.open(target)
        if a == "play":
            return PILOT.play(target)
        if a == "media":
            return PILOT.media(target)
        if a == "click":
            return PILOT.click(target)
        if a == "type":
            return PILOT.type_text(target)
        if a == "read":
            return PILOT.read()
        if a == "scroll":
            return PILOT.scroll(target or "down")
        if a == "back":
            return PILOT.back()
        if a == "close":
            return PILOT.close()
        return f"Unknown action '{action}'. Valid: set_browser, open, play, media, click, type, read, scroll, back, close."

    except Exception as e:
        log.error("browser pilot %s failed: %s", action, e)
        return (f"Browser pilot hit a snag during '{action}' — the page may have "
                f"changed or the window was closed. Plain cause: {type(e).__name__}.")
