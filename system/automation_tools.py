import os
import time
import requests
import logging
import re
from bs4 import BeautifulSoup
import numpy as np
import cv2
import webbrowser
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from langchain.tools import tool

log = logging.getLogger("cerberus.automation")

# pyautogui requires an active X11/Wayland display; import lazily so the module
# can be loaded in headless mode (e.g. during unit tests or when running as a
# service before a display is available). Tools that need it call _get_pyautogui().
_pyautogui = None

def _get_pyautogui():
    global _pyautogui
    if _pyautogui is None:
        import pyautogui as _pag
        _pag.FAILSAFE = True
        _pag.PAUSE = 0.5
        _pyautogui = _pag
    return _pyautogui

@tool
def open_native_browser(url: str) -> str:
    """Fallback: fires a URL at Admin's default browser (no further control).
    Prefer browser_pilot, which can interact with the page."""
    try:
        # new=0 reuses the existing browser window (new tab at most) instead of
        # launching a fresh browser process every call — on a low-RAM host that
        # piles up fast and freezes the machine. autoraise brings it to front.
        webbrowser.open(url, new=0, autoraise=True)
        return f"Browser opened to {url}"
    except Exception as e:
        return f"Browser Error: {str(e)}"

@tool
def desktop_control(action: str, params: str = "") -> str:
    """Controls host mouse/keyboard. action: move('x,y') | click('x,y' or '')
    | type(text) | press(key e.g. 'enter') | screenshot(saves
    /tmp/genesis_screenshot.png) | pixel_match('x,y,hexcolor')."""
    try:
        if action == "move":
            x, y = map(int, params.split(","))
            # Use easeInOutQuad for human-like movement
            _get_pyautogui().moveTo(x, y, duration=0.4, tween=_get_pyautogui().easeInOutQuad)
            return f"Mouse moved to {x}, {y} (smoothed)"
        elif action == "click":
            if params:
                x, y = map(int, params.split(","))
                _get_pyautogui().click(x, y)
                return f"Clicked at {x}, {y}"
            else:
                _get_pyautogui().click()
                return "Clicked at current position"
        elif action == "type":
            _get_pyautogui().write(params, interval=0.06)
            return f"Typed: {params}"
        elif action == "press":
            _get_pyautogui().press(params)
            return f"Pressed key: {params}"
        elif action == "screenshot":
            path = "/tmp/genesis_screenshot.png"
            _get_pyautogui().screenshot(path)
            return f"Screenshot saved to {path}"
        elif action == "pixel_match":
            x, y, target_hex = params.split(",")
            x, y = int(x), int(y)
            target_hex = target_hex.lstrip('#')
            target_rgb = tuple(int(target_hex[i:i+2], 16) for i in (0, 2, 4))
            return str(_get_pyautogui().pixelMatchesColor(x, y, target_rgb, tolerance=10))
        else:
            return f"Unknown action: {action}"
    except Exception as e:
        return f"Automation Error: {str(e)}"

@tool
def vision_search(target_image_path: str, confidence: float = 0.8) -> str:
    """Finds a template image on screen and returns its center 'x,y'
    (for desktop_control). confidence: 0.1–1.0 match strictness."""
    try:
        location = _get_pyautogui().locateCenterOnScreen(target_image_path, confidence=confidence)
        if location:
            return f"{location.x},{location.y}"
        return "Image not found on screen."
    except Exception as e:
        return f"Vision Error: {str(e)}"

@tool
def osint_threat_sweep(url: str, keyword: str) -> str:
    """Sweeps a security feed/advisory URL for a CVE or keyword and returns
    the matching text blocks."""
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        response = requests.get(url, headers=headers, timeout=15)
        # Use html5lib for resilient parsing of potentially broken security blogs
        soup = BeautifulSoup(response.text, 'html5lib')
        
        # Use lambda to filter elements containing the keyword in their text
        results = soup.find_all(lambda tag: tag.name in ['p', 'div', 'li'] and keyword.lower() in tag.get_text().lower())
        
        if not results:
            return f"No mentions of '{keyword}' found at {url}"
        
        # Extract and return the relevant text blocks
        return "\n---\n".join([r.get_text(strip=True) for r in results[:5]])
    except Exception as e:
        return f"OSINT Sweep Error: {str(e)}"

@tool
def asset_metadata_scraper(url: str) -> str:
    """Lists hosted documents (PDF/XLSX/XML/CONF) found at a URL."""
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        response = requests.get(url, headers=headers, timeout=15)
        # Use lxml for high-speed parsing of potentially large index pages
        soup = BeautifulSoup(response.text, 'lxml')
        
        # Use Regex to find links to target file types
        pattern = re.compile(r'\.(pdf|xlsx|xml|conf)$', re.IGNORECASE)
        links = soup.find_all('a', href=pattern)
        
        if not links:
            return f"No target assets found at {url}"
        
        file_paths = [link.get('href') for link in links]
        return "Found assets:\n" + "\n".join(file_paths[:20])
    except Exception as e:
        return f"Asset Scraper Error: {str(e)}"

@tool
def payload_inspector(url: str, suspicious_keyword: str) -> str:
    """Finds a suspicious keyword on a page and maps the DOM context around it
    (payload analysis)."""
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        response = requests.get(url, headers=headers, timeout=15)
        soup = BeautifulSoup(response.text, 'lxml')
        
        # Prune noise (scripts and styles) to isolate structural content
        # Note: We keep scripts if we are looking for payloads IN scripts, 
        # but here we decompose them first to find structural injections if any.
        # Alternatively, we can just search first.
        
        target = soup.find(string=re.compile(suspicious_keyword, re.IGNORECASE))
        if not target:
            return f"Suspicious keyword '{suspicious_keyword}' not found."
        
        # Move up the tree to see the context of the injection
        parent_chain = []
        curr = target.parent
        for _ in range(3): # Map 3 levels up
            if curr:
                parent_chain.append(f"<{curr.name} class='{curr.get('class')}' id='{curr.get('id')}'>")
                curr = curr.parent
        
        return f"Payload Context:\n" + " -> ".join(reversed(parent_chain)) + f"\nContent: {target.strip()[:500]}"
    except Exception as e:
        return f"Inspector Error: {str(e)}"

@tool
def relational_dom_mapper(url: str, target_header: str) -> str:
    """Extracts the data block following a given header in ID-less table
    layouts (legacy/dark-web mirrors)."""
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        response = requests.get(url, headers=headers, timeout=15)
        soup = BeautifulSoup(response.text, 'html5lib')
        
        # Locate the anchor header
        header = soup.find(string=re.compile(target_header, re.IGNORECASE))
        if not header:
            return f"Header '{target_header}' not found."
        
        # Navigate to the next actual tag (data block)
        container = header.parent
        data_block = container.find_next_sibling()
        
        if data_block:
            return f"Data following '{target_header}':\n{data_block.get_text(strip=True)[:1000]}"
        return f"No data block found after '{target_header}'."
    except Exception as e:
        return f"Relational Mapper Error: {str(e)}"

@tool
def selenium_browser_action(url: str, wait_time: int = 10) -> str:
    """Silently reads a page's rendered text in a hidden browser (no window
    shown to Admin). Returns the page body text."""
    driver = None
    try:
        # Firefox is the only browser on this host (no Chrome installed —
        # the old Chrome path errored on every call). Headless + image-less
        # for speed; geckodriver is cached by webdriver_manager.
        from selenium.webdriver.firefox.options import Options as FirefoxOptions
        from selenium.webdriver.firefox.service import Service as FirefoxService
        from webdriver_manager.firefox import GeckoDriverManager

        options = FirefoxOptions()
        options.add_argument("--headless")
        options.set_preference("permissions.default.image", 2)  # no images
        options.set_preference("dom.webnotifications.enabled", False)
        options.set_preference(
            "general.useragent.override",
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:124.0) Gecko/20100101 Firefox/124.0",
        )

        driver = webdriver.Firefox(
            service=FirefoxService(GeckoDriverManager().install()), options=options
        )
        driver.set_page_load_timeout(30)
        driver.get(url)
        
        # Enforce Explicit Wait (No hard sleeps)
        # Wait until the 'body' tag is present in the DOM
        wait = WebDriverWait(driver, wait_time)
        wait.until(EC.presence_of_element_located((By.TAG_NAME, "body")))
        
        # Capture rendered text (kept small — the token budget is tight)
        page_text = driver.find_element(By.TAG_NAME, "body").text
        return page_text[:2500].strip()

    except Exception as e:
        # Graceful Failure & Clean Reporting
        error_msg = f"S-Tier Browser Error: {str(e)}"
        log.error(error_msg)
        return error_msg

    finally:
        # Strict Memory Hygiene: Always quit to avoid zombie processes
        if driver:
            driver.quit()
