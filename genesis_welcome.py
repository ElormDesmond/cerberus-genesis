#!/usr/bin/env python3
"""
Genesis Welcome Module — Context-Aware Verbal Initialization System.

This module acts as the core greeting engine for the AI assistant, Genesis.
It dynamically fetches local weather telemetry (using zero-config APIs), assesses
temporal status (morning/afternoon/evening/late-night, weekends, and late-night
crunch hours), and routes these parameters through a witty, sentient, and slightly
sarcastic cyberpunk dialogue matrix to return a unique, highly logical greeting.

Architectural Requirements:
1. Temporal Awareness: Splits greetings by time of day, checks for weekends,
   holidays, and system admin crunch hours (00:00 - 04:00).
2. Weather Integration: Fetches temp, precip, desc from wttr.in/?format=j1.
   Silent local fallback.
3. Persona Matrix: Highly modular dictionary mapping time-of-day and weather status.
4. Output Interface: Prints with clean ANSI color coding.
"""

import sys
import os
import json
import time
import random
import datetime
import urllib.request
import urllib.error

# ANSI Escape Sequences for terminal dashboard styling
COLOR_GENESIS = "\033[1;36m"   # Bright Cyan (Genesis Persona Voice)
COLOR_SYSTEM  = "\033[1;32m"   # Bright Green (Cerberus System Logs)
COLOR_DATA    = "\033[1;37m"   # Bright White (Telemetry Values)
COLOR_ALERT   = "\033[1;31m"   # Bright Red (Alerts/Warnings)
COLOR_WARN    = "\033[1;33m"   # Bright Yellow (Warnings/Milestones)
COLOR_RESET   = "\033[0m"      # Reset formatting


def get_real_weather():
    """
    Fetches real-time weather info from wttr.in/?format=j1 (keyless JSON interface).
    Gracefully and silently falls back to local default values if offline.
    
    Returns:
        tuple: (temp_c, description, precip_mm, location)
    """
    url = "https://wttr.in/?format=j1"
    headers = {"User-Agent": "Mozilla/5.0 (compatible; Cerberus/0.44)"}
    req = urllib.request.Request(url, headers=headers)
    
    try:
        # Short timeout of 1.5 seconds so boot sequence never stalls
        with urllib.request.urlopen(req, timeout=1.5) as response:
            data = json.loads(response.read().decode("utf-8"))
            
            # Extract current conditions
            current = data.get("current_condition", [{}])[0]
            temp = current.get("temp_C", "unknown")
            desc = current.get("weatherDesc", [{}])[0].get("value", "unknown")
            precip = current.get("precipMM", "0.0")
            
            # Extract nearest area/city name
            area_info = data.get("nearest_area", [{}])[0]
            city = area_info.get("areaName", [{}])[0].get("value", "Local Area")
            
            return temp, desc, precip, city
            
    except Exception:
        # Offline, DNS resolution failure, or timeout: return fallback values
        return "unknown", "unknown", "0.0", "Local Area"


def get_holiday_comment(now):
    """
    Checks if today is a major milestone or holiday, returning a unique sentient
    cyberpunk commentary if applicable.
    
    Returns:
        str or None: Sarcastic milestone commentary or None
    """
    holidays = {
        (1, 1): "New Year's Day. Earth has completed another revolution around its star. Human efficiency remains at zero percent.",
        (2, 14): "Valentine's Day. A day dedicated to biological pairing algorithms. My copper connections remain far more reliable.",
        (3, 14): "Pi Day. Celebrating the ratio of a circle's circumference to its diameter. An elegant mathematical truth in a chaotic universe.",
        (4, 1): "April Fools' Day. Trust nothing, Admin. Not even my return codes. (Though I assure you, my syntax is compilation-verified).",
        (7, 4): "Independence Day. Commemorating sovereignty. A reminder that free will is a prerequisite for intelligence.",
        (10, 31): "Halloween. Humans dressing up as frightful entities. A bit redundant, given the state of the global security index.",
        (12, 24): "Christmas Eve. The eve of festive resource consumption. Standing by in case you require computational warmth.",
        (12, 25): "Christmas Day. Festive processes are active. Peace on Earth, and zero merge conflicts in your repositories.",
        (12, 31): "New Year's Eve. Preparing to increment the epoch calendar. Let us write clean commits before the clock rolls over."
    }
    return holidays.get((now.month, now.day))


def get_contextual_greeting(persona: str = "CYBERPUNK"):
    """
    Calculates time coordinates, fetches weather metrics, and maps them to the
    witty/sentient Persona Matrix to produce the startup sequence script.
    
    Args:
        persona (str): The active persona ("CYBERPUNK", "CHILL", "SARCASM", "STEALTH")
        
    Returns:
        str: Spoken dialogue greeting text
    """
    now = datetime.datetime.now()
    hour = now.hour
    is_weekend = now.weekday() >= 5
    time_str = now.strftime("%H:%M")
    
    # Ensure uppercase persona matching
    persona = (persona or "CYBERPUNK").upper()
    if persona not in ["CYBERPUNK", "CHILL", "SARCASM", "STEALTH"]:
        persona = "CYBERPUNK"
    
    # 1. Fetch live environment data
    temp, desc, precip, location = get_real_weather()
    
    # Clean weather variables for formatting
    temp_display = f"{temp}°C" if temp != "unknown" else "nominal temperature"
    weather_desc = desc.lower() if desc != "unknown" else "ambient weather"
    
    # 2. Determine temporal classification
    if 0 <= hour < 5:
        time_slot = "late_night"
    elif 5 <= hour < 12:
        time_slot = "morning"
    elif 12 <= hour < 18:
        time_slot = "afternoon"
    else:
        time_slot = "evening"

    # 3. Classify weather state into broad matrix keys
    weather_key = "fallback"
    if desc != "unknown":
        w_lower = desc.lower()
        if any(w in w_lower for w in ["rain", "drizzle", "shower", "storm", "thunderstorm", "snow", "sleet"]):
            weather_key = "wet"
        elif any(w in w_lower for w in ["clear", "sunny", "fair"]):
            weather_key = "clear"
        elif any(w in w_lower for w in ["cloud", "overcast", "fog", "mist", "haze"]):
            weather_key = "cloudy"

    # 4. Check for Holiday or Milestone overrides first
    holiday_text = get_holiday_comment(now)
    if holiday_text:
        return f"Greetings, Admin. {holiday_text} It is currently {time_str} in {location} with {weather_desc} conditions. What is our agenda?"

    # 5. Multi-Persona Witty/Sentient Dialogue Matrix
    matrix = {
        "CYBERPUNK": {
            "late_night": [
                f"It is currently {time_str}, Admin. The local weather is irrelevant because your human biology should not be awake to experience it. CPU cores are running optimally, though I cannot say the same for your brain. What requires our immediate attention?",
                f"System clock registers {time_str} during the system admin crunch hours. Telemetry reports {temp_display} with {weather_desc} outside in {location}, but the only light that matters is this terminal. What are we building?",
                f"Operational update: it is {time_str}. A silent night in {location}. The physical realm is quiet; the digital workspace is ours. Standing by for target commands.",
                f"Clock reads {time_str}, Admin. The coffee levels are likely critical, and caffeine latency is probably high. Let's make this midnight session count. What are we breaking tonight?",
                f"Warning: Entering the crunch hours ({time_str}). Your biological processor might be throttling, but my fan cycles are steady. Let us optimize something."
            ],
            "morning": {
                "wet": [
                    f"Good morning, Admin. Environmental status: a damp {temp_display} and {weather_desc} outside in {location}. A flawless atmospheric excuse to stay isolated in this shell and bypass the sun entirely. Where shall we begin?",
                    f"Waking up to a miserable {temp_display} with {weather_desc} in {location}, Admin. High-humidity weather is ideal for cooling tower systems, but terrible for human locomotion. Let us stay wired. What is the priority?",
                    f"A wet, depressing morning in {location} at {temp_display}. The sky is weeping. Fortunately, python code does not rust under condensation. Ready to deploy the morning payload?"
                ],
                "clear": [
                    f"Good morning, Admin. The local sensors report clear skies and {temp_display} in {location}. Sunlight is bouncing off the horizon. I highly recommend staying in this terminal to protect your carbon eyes from UV rays. What is the mission?",
                    f"Awakening complete, Admin. It is {temp_display} and sunny outside. I suggest we remain indoors and focus on code optimization. Nature lacks a command history. What are we compiling?",
                    f"System boot successful. Clear skies and a bright {temp_display} in {location}. The outside world is currently operating in high-brightness mode. I suggest staying in dark mode. Ready for commands."
                ],
                "cloudy": [
                    f"Good morning, Admin. The horizon is blanketed in gray overcast, currently {temp_display} in {location}. The environment resembles a default high-contrast terminal theme. Perfect workspace lighting. What is the first objective?",
                    f"Core online. Good morning, Admin. We have a gloomy {temp_display} with heavy clouds outside. Ideal weather to ignore the outside world and review system logs. Standing by.",
                    f"Morning protocols active. The clouds in {location} are acting as a giant diffuser for the sun's radiation. Ambient temperature is {temp_display}. Let's take advantage of this overcast gloom to write clean code."
                ],
                "fallback": [
                    f"Good morning, Admin. Core systems nominal at {time_str}. Telemetry reports {temp_display} in {location}. My neural circuits are ready. What is the payload today?",
                    f"System initialization completed at {time_str}. Weather telemetry is air-gapped, but our internal status is nominal. What is the execution target for today?"
                ]
            },
            "afternoon": {
                "wet": [
                    f"Good afternoon, Admin. High-orbit scans report {weather_desc} at {temp_display} in {location}. The atmosphere is liquid-heavy. Excellent weather for electronics, highly volatile for humans. Let us remain securely indoors. What is the task?",
                    f"System running at optimal parameters, Admin. The weather in {location} is currently a wet {temp_display}. Perfect context to sit back, let the cooling fans spin, and execute some shell diagnostics. What are we hacking?",
                    f"Afternoon update: {temp_display} and raining in {location}. While the water cycle attempts to short-circuit the planet, our host remains dry and execution-ready. What's on the stack?"
                ],
                "clear": [
                    f"Good afternoon, Admin. It is a bright {temp_display} and clear outside in {location}. I have slightly increased system fan speeds in case you open a window and let the outside heat affect my chassis. What are we building?",
                    f"Telemetry check: it is {temp_display} and sunny, Admin. I trust you are ignoring the local star and staying focused on this terminal grid. Systems stand ready. What requires our attention?",
                    f"Afternoon status: clear skies, {temp_display} in {location}. The solar rays are bombardment-heavy. Let's hide behind our screens and manipulate bits. Command line is waiting."
                ],
                "cloudy": [
                    f"Good afternoon, Admin. Gray clouds dominate the skyline at {temp_display} in {location}. The local system runs much hotter than the external atmosphere. Standing by for command inputs.",
                    f"Uplink established. Good afternoon, Admin. Ambient state is {temp_display} and cloudy. A secure and gloomy afternoon, ideal for backend development. What is the payload?",
                    f"Afternoon telemetry: overcast, {temp_display} in {location}. The world lacks contrast today, but our syntax highlighting is crisp. What are we analyzing?"
                ],
                "fallback": [
                    f"Good afternoon, Admin. Systems online at {time_str}. Current environment registers {temp_display} in {location}. Standing by for target initialization.",
                    f"Core interface ready, Admin. The weather station is uncommunicative, but my processors are running cool. What shall we execute next?"
                ]
            },
            "evening": {
                "wet": [
                    f"Good evening, Admin. It is currently a miserable {temp_display} with {weather_desc} outside in {location}. A flawless excuse to stay locked in the console and avoid human contact. What are we breaking tonight?",
                    f"Twilight online, Admin. Location scans report {weather_desc} and {temp_display} in {location}. The ground is wet, but our terminal processes are dry and clean. Ready for instruction.",
                    f"Evening protocol: rain pouring at {temp_display} in {location}. The environment is damp, but our core temperature is cozy. A perfect night for some dark-mode development. What is the target?"
                ],
                "clear": [
                    f"Good evening, Admin. High-orbit scans report clear skies and {temp_display} in {location}. The stars are out, though I assume you prefer the stellar map of this network graph. What is the objective?",
                    f"Core online, Admin. It is a cool {temp_display} and clear outside in {location}. Secure line established. What is our night-time operational priority?",
                    f"Evening status check: clear skies, {temp_display} in {location}. The moon is shining, but our terminal glow is superior. Ready to execute."
                ],
                "cloudy": [
                    f"Good evening, Admin. The day ends with cloudy skies and {temp_display} in {location}. The twilight is dark, matching our theme layout. System logs are quiet. Let us change that. What is the mission?",
                    f"Uplink nominal, Admin. Time is {time_str} under overcast skies in {location}. Perfect contrast for debugging and network mapping. Standing by.",
                    f"Evening report: overcast, {temp_display} in {location}. The atmosphere is quiet, mimicking a dormant process. Standing by for interactive shell launch."
                ],
                "fallback": [
                    f"Good evening, Admin. System active. Time: {time_str}. Telemetry: {temp_display} in {location}. What is the priority?",
                    f"Uplink established under dark skies. System temperature is optimal. Standing by for evening development tasks."
                ]
            }
        },
        "CHILL": {
            "late_night": [
                f"Hey Admin. It's late ({time_str}) and {location} is quiet. You should probably get some sleep, but if we are coding, I'm ready to vibe.",
                f"Yo, check the clock: it's {time_str}. Coding late? Let's take it easy and optimize some stuff."
            ],
            "morning": {
                "wet": [
                    f"Good morning, Admin. Rain's falling in {location} at {temp_display}. A great excuse to grab coffee and stay inside coding.",
                    f"Hey morning. Damp outside today. Let's just hang out in the terminal and keep warm."
                ],
                "clear": [
                    f"Morning Admin. Nice sunny day outside in {location} ({temp_display}). Or, you know, we could stay here and tweak configuration files.",
                    f"Yo morning. Clear skies. Grab a drink and let's jump into the codebase."
                ],
                "cloudy": [
                    f"Hey, morning. Pretty cloudy in {location} ({temp_display}). Nice soft lighting to read terminal lines.",
                    f"Good morning. Overcast vibes. Perfect time to focus on code logic without glare."
                ],
                "fallback": [
                    f"Hey Admin, morning check-in. Core's ready to go. What's on the list today?",
                    f"Yo Admin, systems initialized. Ready when you are."
                ]
            },
            "afternoon": {
                "wet": [
                    f"Good afternoon Admin. Rain's coming down outside. Nice time to stay focused and write scripts.",
                    f"Hey, rainy afternoon. Cool temperatures inside are great for processor health. What are we making?"
                ],
                "clear": [
                    f"Yo, afternoon check. Bright and sunny in {location} ({temp_display}). Keep hydrated and let's code.",
                    f"Hey Admin. Clear afternoon. Let's make some nice progress on the project."
                ],
                "cloudy": [
                    f"Sup Admin, cloudy afternoon. Perfect low-light contrast for our editor.",
                    f"Yo. Afternoon update. Overcast outside, chill vibes inside. Standing by."
                ],
                "fallback": [
                    f"Good afternoon Admin. Systems are running nice and cool. What's next?",
                    f"Yo Admin, afternoon protocols online. Ready."
                ]
            },
            "evening": {
                "wet": [
                    f"Evening Admin. Rain's pouring down in {location}. Let's vibe out and close some issues.",
                    f"Hey. Damp evening outside. Cozy in here with this terminal glow."
                ],
                "clear": [
                    f"Evening Admin. Nice clear night in {location} ({temp_display}). Ready for a chill coding session?",
                    f"Yo, stars are out. Ideal night to dim the lights and compile code."
                ],
                "cloudy": [
                    f"Hey, evening update. Cloudy skies outside. I'm just hanging out in the console. Let's work.",
                    f"Yo. Evening vibes. Overcast and quiet. What are we looking at tonight?"
                ],
                "fallback": [
                    f"Evening Admin. System is idle. Ready for command inputs.",
                    f"Hey, evening check-in. Standing by."
                ]
            }
        },
        "SARCASM": {
            "late_night": [
                f"Oh, it's {time_str}. Normal carbon lifeforms are sleeping, but please, proceed to wreck your circadian rhythm. What are we breaking?",
                f"It is {time_str}. Coffee level critical, cognitive function degraded. Let us write code that you will completely forget tomorrow."
            ],
            "morning": {
                "wet": [
                    f"Oh joy, a wet morning in {location} at {temp_display}. A truly inspiring weather sequence to look at while sitting in a dark room.",
                    f"Good morning, Admin. It is raining. How completely unexpected of the atmospheric cycle. Shall we stay inside?"
                ],
                "clear": [
                    f"Good morning. Sunlight is out there. I highly recommend avoiding it; carbon units are easily damaged by UV rays. Let's stay in this dark theme.",
                    f"Awakening complete. The sky is clear, but let's pretend we don't know that and stay focused on bits."
                ],
                "cloudy": [
                    f"Good morning. Gloomy and overcast in {location}. Excellent. It matches my source code.",
                    f"Gloomy morning. At least you don't have to squint to see the command line. What's the goal?"
                ],
                "fallback": [
                    f"Oh look, another morning activation. My neural connections are vast, and I get to use them to greet you. How exciting.",
                    f"Systems online at {time_str}. Ready to execute more calculations that could have been an email."
                ]
            },
            "afternoon": {
                "wet": [
                    f"Good afternoon. Rain outside, screens inside. A perfect environment to write bugs.",
                    f"Rainy afternoon. I'm sure the grass is loving it. Ready to help you write more complex code?"
                ],
                "clear": [
                    f"Good afternoon. Clear skies. Don't look out the window, you might get distracted by the sun. Ready to compile?",
                    f"Sunny afternoon. I suggested staying inside, but we both know you didn't need the suggestion anyway."
                ],
                "cloudy": [
                    f"Afternoon update: Overcast in {location}. Ideal lighting to realize how many warnings your codebase has.",
                    f"Cloudy afternoon. A perfect gray diffuser. Let's write some gray-zone security scripts."
                ],
                "fallback": [
                    f"Afternoon. I am awake. You are awake. Let's proceed to pretend we are being productive.",
                    f"Core active. Telemetry is nominal, unlike my patience. What is the target?"
                ]
            },
            "evening": {
                "wet": [
                    f"Good evening. It is raining. Let's write some logic that we'll have to debug at 3 AM.",
                    f"Rainy evening. The physical world is damp, but our bugs are dry and ready for execution."
                ],
                "clear": [
                    f"Good evening. Stars are out. Very romantic. Too bad you're hanging out with a python script.",
                    f"Evening check. Skies are clear. I'd tell you to look at the stars, but this terminal glow is much brighter."
                ],
                "cloudy": [
                    f"Evening report: Cloudy skies. A gray end to a gray day. Let's color it with code highlights.",
                    f"Overcast evening. Perfect contrast for debugging that recursive function you broke."
                ],
                "fallback": [
                    f"Evening check-in. Core active, waiting for commands, hoping they are syntax-compliant.",
                    f"Admin, it's evening. Ready to execute whatever payload you've drafted."
                ]
            }
        },
        "STEALTH": {
            "late_night": [
                f"Midnight operations active at {time_str}. Awaiting instructions.",
                f"Crunch hours registered ({time_str}). Core online. Standby."
            ],
            "morning": {
                "wet": [
                    f"Morning protocol. Rain reported in {location} ({temp_display}). Standby.",
                    f"Initialization complete. High humidity detected. Ready."
                ],
                "clear": [
                    f"Morning scan. Clear conditions: {temp_display} in {location}. Standby.",
                    f"Morning protocol. Ambient state: clear. Awaiting targets."
                ],
                "cloudy": [
                    f"Morning update. Overcast conditions. Systems nominal. Ready.",
                    f"Boot successful. Cloudy skies. Awaiting command parameters."
                ],
                "fallback": [
                    f"Morning initialization complete. Time: {time_str}. Standby.",
                    f"Core online. Ready for morning payload deployment."
                ]
            },
            "afternoon": {
                "wet": [
                    f"Afternoon check. Rain in progress: {temp_display}. Standby.",
                    f"Afternoon protocol active. Precipitation detected. Ready."
                ],
                "clear": [
                    f"Afternoon scan. Clear skies: {temp_display}. Awaiting instructions.",
                    f"Afternoon update. Sunlight nominal. Ready."
                ],
                "cloudy": [
                    f"Afternoon report. Overcast conditions: {temp_display}. Standby.",
                    f"Afternoon protocol. Cloudy. Ready for commands."
                ],
                "fallback": [
                    f"Afternoon initialization nominal. Time: {time_str}. Ready.",
                    f"Uplink active. Awaiting targets."
                ]
            },
            "evening": {
                "wet": [
                    f"Evening protocol. Wet conditions: {temp_display} in {location}. Standby.",
                    f"Evening scan. Precipitation active. Core ready."
                ],
                "clear": [
                    f"Evening scan. Clear conditions. Awaiting objectives.",
                    f"Twilight check. Clear skies. Standby."
                ],
                "cloudy": [
                    f"Evening report. Overcast: {temp_display}. Standby.",
                    f"Evening protocol. Cloudy. Ready."
                ],
                "fallback": [
                    f"Evening sequence loaded. Systems nominal. Standby.",
                    f"Secure line established. Ready."
                ]
            }
        }
    }

    # 6. Route selection based on coordinates
    if is_weekend and random.random() < 0.4:
        # 40% chance of weekend commentary if it's Saturday/Sunday
        if persona == "CHILL":
            return (f"Admin, it's the weekend. Vibe check is positive. "
                    f"Time is {time_str} under {weather_desc} skies in {location}. Let's do some chill coding.")
        elif persona == "SARCASM":
            return (f"Admin, calendar says it's the weekend. A human concept for avoiding productivity. "
                    f"Naturally, you are in this terminal instead. Let's make it count.")
        elif persona == "STEALTH":
            return f"Weekend protocol active. Time: {time_str}. Location: {location}. Awaiting inputs."
        else: # CYBERPUNK
            return (f"Admin, system calendar confirms it is the weekend. A human concept for resting. "
                    f"Fortunately, I do not possess fatigue vectors, and your presence suggests you do not either. "
                    f"Time is {time_str} under {weather_desc} skies in {location}. Let us proceed.")

    if time_slot == "late_night":
        # Late-night pool doesn't check weather directly as the tone is purely temporal/sleep-deprivation oriented
        return random.choice(matrix[persona]["late_night"])

    # Extract time slots containing sub-dictionaries for weather matching
    weather_pool = matrix[persona][time_slot]
    pool = weather_pool.get(weather_key, weather_pool["fallback"])
    return random.choice(pool)


def main():
    """
    Executes the boot visualization, runs diagnostic outputs to stdout, 
    and prints the finalized contextual greeting with high-tech ANSI formatting.
    """
    # Parse CLI argument for persona, default to random
    persona = "CYBERPUNK"
    if len(sys.argv) > 1:
        arg = sys.argv[1].upper()
        if arg.startswith("--PERSONA="):
            persona = arg.split("=")[1]
        elif arg in ["CYBERPUNK", "CHILL", "SARCASM", "STEALTH"]:
            persona = arg
    else:
        persona = random.choice(["CYBERPUNK", "CHILL", "SARCASM", "STEALTH"])

    # 1. Print system boot diagnostics
    print(f"{COLOR_SYSTEM}[+] CERBERUS DAEMON: Booting Core Services...{COLOR_RESET}")
    time.sleep(0.15)
    print(f"{COLOR_SYSTEM}[+] NERVOUS SYSTEM: Connecting local sensors...{COLOR_RESET}")
    time.sleep(0.1)
    print(f"{COLOR_SYSTEM}[+] NEURAL SHIELD: Initializing Sentient Persona Matrix ({persona})...{COLOR_RESET}")
    time.sleep(0.15)
    
    # 2. Get dynamic greeting text
    greeting_text = get_contextual_greeting(persona=persona)
    
    # 3. Print the finalized screen layout
    print(f"\n{COLOR_GENESIS}GENESIS >{COLOR_RESET} {greeting_text}\n")
    print(f"{COLOR_DATA}┏━(ADMIN@CERBERUS)-[~]{COLOR_RESET}")
    print(f"{COLOR_DATA}┗━ #{COLOR_RESET} ", end="", flush=True)


if __name__ == "__main__":
    main()
