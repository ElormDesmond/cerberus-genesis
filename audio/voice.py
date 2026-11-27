import speech_recognition as sr
import edge_tts
import pygame
import threading
import os
import ctypes
import contextlib
import logging
import time
import io
import asyncio

log = logging.getLogger("cerberus.audio")


def _silence_alsa():
    """Install a no-op ALSA error handler so libasound stops spamming stderr."""
    try:
        proto = ctypes.CFUNCTYPE(None, ctypes.c_char_p, ctypes.c_int,
                                 ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p)
        handler = proto(lambda *a: None)
        asound = ctypes.cdll.LoadLibrary("libasound.so.2")
        asound.snd_lib_error_set_handler(handler)
        _silence_alsa._ref = handler   # keep the callback alive
    except Exception:
        pass


_silence_alsa()


@contextlib.contextmanager
def _suppress_fd_stderr():
    """Process-wide fd-2 redirect so even child processes stay quiet."""
    devnull = os.open(os.devnull, os.O_WRONLY)
    old = os.dup(2)
    os.dup2(devnull, 2)
    try:
        yield
    finally:
        os.dup2(old, 2)
        os.close(devnull)
        os.close(old)


class GenesisAudio:
    def __init__(self):
        self.available = True      
        self.enabled = False        # User requested silent by default
        self.recognizer = None
        self.microphone = None
        
        # Neural Voice Settings
        self.voice = "en-US-AvaNeural" # Calm, natural female voice
        self.rate = "+20%"             # Slightly faster as requested

        # Initialize Pygame Mixer for high-quality playback
        try:
            with _suppress_fd_stderr():
                pygame.mixer.init()
        except Exception as e:
            log.warning("Pygame mixer init failed: %s", e)
            self.available = False

        # Initialize Speech Recognition
        try:
            with _suppress_fd_stderr():
                self.recognizer = sr.Recognizer()
                self.microphone = sr.Microphone()
        except Exception as e:
            log.info("Microphone unavailable: %s", e)
            self.microphone = None

        self.is_listening = False

        # --- Push-to-talk gate ---
        # When paused, the background listener drops captured audio *before* the
        # (network) STT call, so a muted mic costs nothing. The recognizer stays
        # registered, so toggling back on is instant.
        self.listening_paused = False

        # --- Echo-guard ---
        # In continuous-listening mode the mic hears Genesis's own TTS and would
        # otherwise trigger on it. While speaking (and for a short cooldown after,
        # to swallow the captured tail) the background listener drops input.
        self.is_speaking = False
        self._speech_ended_at = 0.0
        self.echo_guard = True
        self.echo_cooldown = 0.6   # seconds
        # While Genesis is talking the mic is gated, but these short phrases still
        # cut it off — so you can interrupt by voice even mid-sentence.
        self.voice_interrupt = True
        self.INTERRUPT_PHRASES = (
            "stop", "quiet", "shut up", "be quiet", "enough", "cancel", "halt", "wait"
        )

    async def _generate_audio(self, text: str) -> io.BytesIO:
        """Internal async generator for Edge-TTS."""
        communicate = edge_tts.Communicate(text, self.voice, rate=self.rate)
        audio_data = b""
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio_data += chunk["data"]
        
        return io.BytesIO(audio_data)

    def speak(self, text: str, force: bool = False, on_start=None, on_end=None, block: bool = False):
        """Generates a high-quality neural voice using Edge-TTS (+20% rate).
        With block=True the call waits until playback finishes (used for the
        ordered boot sequence); otherwise it returns immediately."""
        if not self.available:
            return
        if not self.enabled and not force:
            return

        def _speak_thread():
            try:
                # 1. Synthesis Phase (Pre-generation)
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                fp = loop.run_until_complete(self._generate_audio(text))
                loop.close()
                
                # 2. Playback Phase (Triggering Visuals immediately before sound)
                with _suppress_fd_stderr():
                    pygame.mixer.music.load(fp, "mp3")

                    self.is_speaking = True   # echo-guard: gate the mic closed
                    if on_start:
                        on_start()

                    pygame.mixer.music.play()

                    # 3. Monitor Phase (Keep visuals active until the driver is done)
                    while pygame.mixer.music.get_busy():
                        time.sleep(0.05) # Increased polling frequency for tighter sync
            except Exception as e:
                log.warning("Edge-TTS playback failed: %s", e)
            finally:
                # 4. Silence Phase — open the mic again after a short cooldown.
                self.is_speaking = False
                self._speech_ended_at = time.time()
                if on_end:
                    on_end()

        t = threading.Thread(target=_speak_thread, daemon=True)
        t.start()
        if block:
            t.join()

    def _is_playing(self) -> bool:
        """Source-of-truth for 'is Genesis talking right now' — straight from the
        mixer, so the echo-guard can never get stuck the way a stray flag could."""
        try:
            return bool(pygame.mixer.get_init()) and pygame.mixer.music.get_busy()
        except Exception:
            return False

    def stop_speaking(self):
        """Barge-in: cut off any in-progress TTS immediately. The speak() worker
        polls get_busy(), so stopping playback ends its loop and fires on_end
        (which drops the orb out of its speaking pulse)."""
        try:
            with _suppress_fd_stderr():
                if pygame.mixer.get_init() and pygame.mixer.music.get_busy():
                    pygame.mixer.music.stop()
                    self.is_speaking = False
                    self._speech_ended_at = time.time()
                    return True
        except Exception as e:
            log.info("stop_speaking failed: %s", e)
        return False

    def listen(self) -> str:
        """Active listening: captures one phrase from the microphone and returns it as text."""
        if not self.microphone:
            log.warning("Microphone hardware not detected.")
            return ""
        
        try:
            with self.microphone as source:
                log.info("Microphone active: listening...")
                self.recognizer.adjust_for_ambient_noise(source, duration=0.8)
                audio = self.recognizer.listen(source, timeout=7, phrase_time_limit=15)
                
                with _suppress_fd_stderr():
                    text = self.recognizer.recognize_google(audio)
                    log.info("Speech captured: %s", text)
                return text
        except sr.WaitTimeoutError:
            log.info("Microphone timeout: no speech detected.")
            return ""
        except sr.UnknownValueError:
            log.info("Microphone error: could not understand audio.")
            return ""
        except Exception as e:
            log.error("Microphone critical failure: %s", e)
            return ""

    def set_listening(self, active: bool) -> bool:
        """Push-to-talk gate. active=True → mic transcribes; False → captured
        audio is dropped before STT. Returns the resulting 'actively listening'
        state."""
        self.listening_paused = not active
        log.info("Push-to-talk: mic %s", "LISTENING" if active else "MUTED")
        return not self.listening_paused

    def toggle_listening(self) -> bool:
        """Flip the push-to-talk gate. Returns True if now actively listening."""
        return self.set_listening(self.listening_paused)

    def is_actively_listening(self) -> bool:
        """True only when the background listener is running AND not muted."""
        return self.is_listening and not self.listening_paused

    def start_background_listening(self, callback, start_active: bool = True):
        """Standard background listener: triggers callback when a phrase is detected.
        With start_active=False the mic starts muted (push-to-talk: enable it
        with the toggle when you want to speak)."""
        if not self.microphone:
            return

        self.listening_paused = not start_active

        # Adjust for ambient noise once before starting
        with self.microphone as source:
            self.recognizer.adjust_for_ambient_noise(source, duration=1)

        # returns a stopper function
        self._stop_bg_listen = self.recognizer.listen_in_background(self.microphone, self._bg_callback_wrapper(callback))
        self.is_listening = True
        log.info("Continuous Neural Listening activated.")

    def _bg_callback_wrapper(self, external_callback):
        def _callback(recognizer, audio):
            # PUSH-TO-TALK: if muted, drop the audio now — before the (network)
            # STT call — so a muted mic costs nothing.
            if self.listening_paused:
                return

            # Snapshot playback state at capture time (self-healing — read from the
            # mixer, not a flag that could be left stuck and deafen Genesis).
            playing = self._is_playing()
            in_cooldown = (time.time() - self._speech_ended_at) < self.echo_cooldown

            try:
                with _suppress_fd_stderr():
                    text = recognizer.recognize_google(audio)
            except sr.UnknownValueError:
                return  # unintelligible — ignore
            except sr.RequestError as e:
                log.warning("STT request error (rate limit / network?): %s", e)
                return
            except Exception as e:
                log.error("BG Speech error: %s", e)
                return

            if not text:
                return
            low = text.lower().strip()

            # ECHO-GUARD: while Genesis is talking (or just stopped), drop input so
            # it never transcribes its own voice — EXCEPT a short interrupt phrase,
            # which cuts the speech off so you can barge in by voice.
            if self.echo_guard and (playing or in_cooldown):
                if playing and self.voice_interrupt and \
                        any(p in low for p in self.INTERRUPT_PHRASES):
                    log.info("Voice interrupt: %s", text)
                    self.stop_speaking()
                return

            log.info("Speech captured (BG): %s", text)
            external_callback(text)
        return _callback

    def stop_listening(self):
        if hasattr(self, '_stop_bg_listen'):
            self._stop_bg_listen(wait_for_stop=False)
        self.is_listening = False
        log.info("Continuous Neural Listening deactivated.")

    def set_enabled(self, on: bool):
        self.enabled = bool(on) and self.available

    def status(self) -> str:
        if not self.available:
            return "offline (audio driver error)"
        return "online" if self.enabled else "muted"
