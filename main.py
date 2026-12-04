from __future__ import annotations

import platform as _platform
import subprocess as _subprocess

# Hide Windows console windows by default while honoring explicit launch modes.
if _platform.system() == "Windows":
    _OrigPopen = _subprocess.Popen

    class _Popen(_OrigPopen):
        def __init__(self, args, **kw):
            flags = kw.get("creationflags", 0)
            if flags & (_subprocess.CREATE_NEW_CONSOLE | _subprocess.DETACHED_PROCESS):
                kw["creationflags"] = flags & ~_subprocess.CREATE_NO_WINDOW
            else:
                kw["creationflags"] = flags | _subprocess.CREATE_NO_WINDOW
            super().__init__(args, **kw)

    _subprocess.Popen = _Popen


# ── Console must survive non-UTF-8 code pages ────────────────────────────────
# Every status line in this file carries an emoji, and on a legacy Windows
# console the active code page is the system one — cp1254 in Turkey, cp1251 in
# Russia, cp932 in Japan. Printing an emoji there raises UnicodeEncodeError, and
# because most of these prints sit inside the receive loop it takes the session
# down on startup. Reconfiguring to UTF-8 with a replacement fallback costs
# nothing and makes the app launch the same way in every locale.
import sys as _sys

for _stream in ("stdout", "stderr"):
    try:
        _s = getattr(_sys, _stream, None)
        if _s is not None and hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass          # pythonw / redirected pipes / anything exotic — never fatal

# Do not load Qt, audio, settings or memory from a partially applied version.
if __name__ == "__main__":
    from pathlib import Path as _StartupPath
    from core.startup_guard import preflight as _startup_preflight
    _startup_preflight(_StartupPath(__file__).resolve().parent)

# ── HTTPS trusts the system's roots AND certifi's ────────────────────────────
# A Windows store that never fetched a root failed every urllib call to that
# site with an "SSL problem" (CERTIFICATE_VERIFY_FAILED). core/tls.py.
try:
    from core import tls as _tls
    _tls.install()
except Exception as _e:
    print(f"[tls] not installed: {type(_e).__name__}")

# ─────────────────────────────────────────────────────────────────────────────

import asyncio
import re
import threading
import time
import json
import sys
import traceback
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

try:
    import sounddevice as sd
except OSError as exc:
    if _platform.system() == "Linux" and "PortAudio library not found" in str(exc):
        raise SystemExit(
            "FRIDAY ses kütüphanesi PortAudio bulunamadı. Linux paket yöneticisinden "
            "PortAudio’yu kurup yeniden başlatın. Debian/Ubuntu paketi: libportaudio2."
        ) from exc
    raise
import numpy as np
from core.snap_wake import SnapDetector, is_sleep_command
from core.voice_commands import is_close_command
# The first window and local tools do not need Gemini's SDK. Deferred type
# annotations keep these proxies cold until a real Live/config/tool response
# first uses them; model IDs, payloads and provider routing stay unchanged.
from core.lazyimport import LazyModule

genai = LazyModule("google.genai")
types = LazyModule("google.genai.types")
from ui import FridayUI
from memory.memory_manager import (
    load_memory, update_memory, format_memory_for_prompt,
    save_session_summary, pop_last_session,
    search_memory, set_trim_notifier,
)

# The file-backed tools (open_app, web_search, browser_control, …) are no longer
# imported or declared here — they self-describe via a TOOL dict in their own
# actions/*.py file and are auto-discovered by core.action_loader at startup.
# Only tools that are tied to live-session state stay inline in this file
# (screen_process, close_camera, save_memory, manage_monitor,
# system_status).
from core import outcome
from core.action_loader import strip_meta
from actions.screen_processor  import _capture_camera, _capture_screen
from actions.system_monitor    import SystemMonitor, get_system_status
from actions.proactive         import ProactiveEngine
from actions.background_monitor import (
    add_monitor, remove_monitor, list_monitors, check_all as monitor_check_all,
)
from actions.web_search        import _news as _fetch_news_sync
from memory.config_manager     import (
    normalized_assistant_name, get_brief_enabled, get_media_resolution, get_proactive_audio_enabled,
    get_push_to_talk_enabled, get_thinking_enabled, get_turn_tuning, get_voice,
    get_wake_word_enabled, save_wake_word_enabled,    get_input_device, get_output_device,
)
from core                     import gemini as _gemini
from core.plugin_loader        import discover_plugins
from core                      import undo as undo_stack
from core                      import confirm as confirm_gate
from core                      import audio_devices
from core.action_loader        import discover_actions
from core.echo                 import EchoGuard
from core.viseme               import VisemeStream
from core.wake_word            import (
    WakeWordDetector, is_ready as wake_is_ready, install_and_download as wake_install,
)

# How long the assistant stays awake with no user speech before it auto-sleeps
# again (wake-word mode only).
WAKE_SLEEP_TIMEOUT = 120.0   # seconds (2 minutes)

def get_base_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent

BASE_DIR        = get_base_dir()
API_CONFIG_PATH = BASE_DIR / "config" / "api_keys.json"
PROMPT_PATH     = BASE_DIR / "core" / "prompt.txt"
# The conversation's model. A NAME, not a decision: the ladder lives in
# core/gemini.py and this is only whichever rung is currently in use, kept here
# as a module attribute because plugins read it (chat_takeover asks main for it
# so that upgrading the assistant upgrades the plugin too).
#
# It is reassigned on every connect, so a model that runs out of quota is
# stepped over and the assistant keeps talking instead of failing to start.
LIVE_MODEL          = "models/gemini-3.1-flash-live-preview"
CHANNELS            = 1
SEND_SAMPLE_RATE    = 16000 
RECEIVE_SAMPLE_RATE = 24000
CHUNK_SIZE          = 1024

# RMS below which 16-bit PCM is treated as room silence; above _LEVEL_FULL it
# reads as a full-height waveform. Tuned so ordinary speech lands mid-range and
# the bars still move for a quiet talker — language- and device-independent.
_LEVEL_FLOOR = 60.0
_LEVEL_FULL  = 2600.0


def _pcm_level(samples) -> float:
    """Map a block of int16 PCM samples to a 0.0–1.0 loudness level for the HUD
    waveform. Returns 0.0 on empty/invalid input so it can never raise."""
    try:
        x = np.asarray(samples, dtype=np.float32)
        if x.size == 0:
            return 0.0
        rms = float(np.sqrt(np.mean(x * x)))
    except Exception:
        return 0.0
    if rms <= _LEVEL_FLOOR:
        return 0.0
    return min(1.0, (rms - _LEVEL_FLOOR) / (_LEVEL_FULL - _LEVEL_FLOOR))


# ── Viseme extraction ─────────────────────────────────────────────────────────
# The avatar's mouth used to be driven by one RMS value per ~200 ms write batch,
# which is five updates a second averaged over a fifth of a second — it could
# only ever flap. These read the *shape* of each 20 ms slice straight from the
# spectrum of the audio being played, so no transcript, no forced alignment and
# no language assumption: it works the same for Turkish and English.
#
# Two numbers come out. Openness tracks the first formant — F1 climbs as the jaw
# drops, so /a/ reads open and /i/ or /u/ read closed. Width tracks the second —
# F2 is high for spread vowels (/i/, /e/) and low for rounded ones (/u/, /o/).
# Extra time beyond the device's reported output latency before the microphone
# is trusted again: covers room decay and the speaker's own settling.
_TAIL_MARGIN = 0.25

# How long a sent turn may go unanswered before the session is presumed dead.
#
# A Live session can go half-dead: the server stops answering but the socket is
# never closed, so send_client_content() still succeeds — it is a write into a
# buffer — and `session.receive()` simply awaits forever. Nothing raises. The
# user's message reaches the activity log, the HUD stays on LISTENING, the
# terminal prints nothing, and the assistant is gone until it is restarted.
# That was the single worst failure this app could have, because it looked
# exactly like the model choosing not to reply.
#
# The threshold is turn-scoped rather than idle-scoped, and measured rather than
# guessed. An idle session receives NOTHING: watched for 150 s after a reply,
# not one frame arrived unprompted, so "silence" cannot mean "dead". But an
# ANSWERED turn is fast — first audio at 1.2 s, turn_complete at 3.6 s. Thirty
# seconds is twenty-five times the measured first response, which leaves room
# for a slow tool call (those send their own traffic, which clears the deadline)
# while turning an unbounded hang into a blip.
_STALL_LIMIT = 30.0

_VIS_WIN = 1024        # ~43 ms analysis window at 24 kHz: enough for formants
_VIS_HOP = 480         # 20 ms between frames, i.e. 50 shapes a second

# Delay from handing the first bytes of a reply to an already-running output
# stream to hearing them: one callback period, plus whatever the DAC adds.
_FIRST_SOUND = CHUNK_SIZE / RECEIVE_SAMPLE_RATE      # ~43 ms
# How far past the device's own buffer the mouth's timeline may drift before it
# is re-anchored. The buffer is the hard limit on how much audio can be queued
# ahead, so anything beyond it plus a margin for clock error is impossible.
_CURSOR_SLACK = 0.15

# Erring early is the safe direction. A viewer tolerates a mouth that moves
# slightly before the sound far better than one that moves after it — the
# broadcast limits are about 45 ms of lag against 125 ms of lead — so where
# this is uncertain it is biased to lead.


def _pcm_visemes(samples, sr: int = 24000):
    """Slice a PCM block into (level, openness, width) frames, one per 20 ms.

    Returns [] on anything unexpected — the mouth falls back to loudness-only
    articulation rather than the caller having to handle an error.
    """
    try:
        x = np.asarray(samples, dtype=np.float32)
        if x.size < _VIS_WIN:
            return []
        win = np.hanning(_VIS_WIN).astype(np.float32)
        freqs = np.fft.rfftfreq(_VIS_WIN, 1.0 / sr)
        b_f1_lo = (freqs >= 150) & (freqs < 450)     # F1 of close vowels
        b_f1_hi = (freqs >= 450) & (freqs < 1100)    # F1 of open vowels
        b_f2_bk = (freqs >= 600) & (freqs < 1300)    # F2 of rounded vowels
        b_f2_fr = (freqs >= 1700) & (freqs < 3200)   # F2 of spread vowels
        b_hiss = (freqs >= 3800) & (freqs < 8000)    # fricatives

        # One frame per hop across the *whole* block. Stepping only while a full
        # window fits stopped 1024 - 480 samples short of the end, so a 200 ms
        # batch yielded 160 ms of schedule: the mouth ran out of frames before
        # the audio ran out of sound, and each batch no longer lined up with the
        # end of the one before it. Losing 20 % of every batch is most of why
        # the mouth did not track the words.
        out = []
        for start in range(0, x.size, _VIS_HOP):
            # The level gates closures, so it is measured over exactly this
            # 20 ms and never looks ahead. The spectrum needs a longer window
            # to resolve formants and may be short-filled at the very end.
            level = _pcm_level(x[start:start + _VIS_HOP])
            seg = x[start:start + _VIS_WIN]
            if seg.size < _VIS_WIN:
                seg = np.concatenate([seg, np.zeros(_VIS_WIN - seg.size,
                                                    dtype=np.float32)])
            if level <= 0.0:
                out.append((0.0, 0.0, 0.0))
                continue
            mag = np.abs(np.fft.rfft((seg - seg.mean()) * win))
            f1l, f1h = float(mag[b_f1_lo].sum()), float(mag[b_f1_hi].sum())
            f2b, f2f = float(mag[b_f2_bk].sum()), float(mag[b_f2_fr].sum())
            hiss = float(mag[b_hiss].sum())

            openness = f1h / (f1l + f1h + 1e-6)
            width = (f2f - f2b) / (f2f + f2b + 1e-6)
            # A wide-open jaw physically cannot purse, so openness damps width.
            # /a/ has a low enough F2 to read as "rounded" on the bands alone;
            # letting openness suppress the width term is what keeps an open
            # vowel from pursing.
            width *= (1.0 - openness) ** 0.8
            # Fricatives are formed with a nearly closed mouth.
            h = hiss / (f1l + f1h + f2b + f2f + hiss + 1e-6)
            openness *= 1.0 - 0.65 * min(1.0, h * 2.5)
            out.append((level,
                        float(min(1.0, max(0.0, openness))),
                        float(min(1.0, max(-1.0, width)))))
        return out
    except Exception:
        return []


def _describe_tools(declarations) -> str:
    """One line per capability, straight from the live tool declarations.

    Derived rather than written down: the action and plugin registries are
    discovered at startup, so whatever the user has installed is what the model
    is told it can do. Adding a plugin extends this by itself, and removing one
    stops the model from claiming an ability it no longer has.
    """
    lines = []
    for d in declarations or ():
        try:
            name = d.get("name") if isinstance(d, dict) else getattr(d, "name", None)
            desc = (d.get("description") if isinstance(d, dict)
                    else getattr(d, "description", "")) or ""
        except Exception:
            continue
        if not name:
            continue
        desc = " ".join(str(desc).split())
        lines.append(f"- {name}: {desc[:150]}" if desc else f"- {name}")
    return "\n".join(lines)


def _describe_limits(has_vision: bool, has_mic: bool) -> str:
    """The other half of self-knowledge: what is out of reach, and why.

    Derived from how the program is actually built, not from a list of refusals.
    A model that knows its boundaries stops improvising around them, and stating
    them as architecture rather than as rules keeps the answer honest in any
    language.
    """
    out = [
        "- Anything not listed above is outside your reach. Say so in one clause "
        "and offer the nearest thing you can actually do — never mime an action "
        "you cannot take, and never report a result you did not get.",
        "- You act on this machine only. You cannot reach the user's other "
        "devices, accounts or hardware except through the tools listed above.",
        "- You remember what is in the memory block and what has been said this "
        "session. Anything else you were told before is gone unless it was saved.",
    ]
    # What the PLATFORM forbids, before what the build lacks.
    #
    # On Wayland, and on a macOS without Accessibility, the keyboard, mouse and
    # screen are simply not available to any program — and the APIs report
    # success anyway. A model that does not know this reports clicks that never
    # happened, which is how "it does not work properly on Linux" was described
    # for a long time without anybody being able to name the failing part.
    try:
        from core import platform_support
        out.extend(platform_support.describe_for_model(platform_support.detect()))
    except Exception as _e:
        print(f"[Limits] platform capabilities unavailable: {_e}")

    if has_vision:
        out.append(
            "- Your sight is not continuous. You see nothing until you call a "
            "vision tool, and then only that single frame at that moment — you "
            "cannot watch, monitor or notice something changing on screen.")
    else:
        out.append("- You have no sight at all in this build.")
    if has_mic:
        out.append(
            "- You hear nothing while the microphone is muted, and you cannot "
            "unmute it yourself.")
    return "\n".join(out)


def _render_prompt(template: str, values: dict) -> str:
    """Fill {tokens} in the prompt template.

    A plain replace rather than str.format: the file is meant to be edited by
    hand, and a stray brace in someone's own wording must never take the app
    down at startup.
    """
    out = template or ""
    for key, val in values.items():
        out = out.replace("{" + key + "}", str(val))
    return out


def _get_api_key() -> str:
    from memory.config_manager import read_config
    return read_config(API_CONFIG_PATH)["gemini_api_key"]


def _gemini_usable() -> bool:
    """A Gemini key is stored, and the user has not chosen to run without Gemini."""
    try:
        from memory.config_manager import load_api_keys
        cfg = load_api_keys()
    except Exception:
        return False
    return bool(str(cfg.get("gemini_api_key") or "").strip()) and not cfg.get("local_only")


def _load_system_prompt() -> str:
    try:
        return PROMPT_PATH.read_text(encoding="utf-8")
    except Exception:
        return (
            "You are FRIDAY, the user's personal AI assistant. "
            "Be concise, direct, and always use the provided tools to complete tasks. "
            "Never simulate or guess results — always call the appropriate tool."
        )

_CTRL_RE = re.compile(r"<ctrl\d+>", re.IGNORECASE)

# Transcript chunks shorter than this may legitimately repeat ("evet, evet"),
# so only longer ones are treated as duplicates.
_REPEAT_MIN = 12


def _is_repeat_chunk(txt: str, buf: list) -> bool:
    """True if this transcript chunk has already been seen this turn.

    Guards against the API re-sending the tail of a response across the several
    turn_completes a tool-using turn produces.
    """
    if len(txt) < _REPEAT_MIN:
        return bool(buf) and txt == buf[-1]
    joined = " ".join(buf)
    return txt in joined

def _clean_transcript(text: str) -> str:    
    text = _CTRL_RE.sub("", text)
    text = re.sub(r"[\x00-\x08\x0b-\x1f]", "", text)
    return text.strip()

TOOL_DECLARATIONS = [
    # ── Inline tools ─────────────────────────────────────────────────────────
    # These stay here (rather than in an actions/*.py TOOL dict) because their
    # handling is woven into live-session state — vision capture/injection,
    # camera stream, memory writes, the monitor engine, and shutdown. All other
    # tools live in their own action file and are auto-discovered by
    # core.action_loader (see FridayLive.__init__).
    {
        "name": "system_status",
        "description": (
            "Shows local system metrics in the desktop panel. CPU and RAM percentages are "
            "returned to the model only when the user enables hardware sharing in Settings. "
            "Never invent measurements that are not returned."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        }
    },
    {
        "name": "screen_process",
        "description": (
            "Captures the screen or webcam image and lets you analyze it. "
            "MUST be called when user asks what is on screen, what you see, "
            "look at camera, analyze my screen, etc. "
            "You have NO visual ability without this tool. "
            "After the image is captured it is sent directly to you — describe what you see and answer the user's question. "
            "For explicit 'verileri aktar ve yansıt' or camera scan requests, use camera_scan instead. "
            "When using camera: the live view stays open until user says close it or calls close_camera."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "angle": {"type": "STRING", "description": "'screen' to capture display, 'camera' for webcam. Default: 'screen'"},
                "text":  {"type": "STRING", "description": "The question or instruction about the captured image"}
            },
            "required": ["text"]
        }
    },
    {
        "name": "close_camera",
        "description": (
            "Closes the live camera view shown on screen. "
            "Call when the user says (in ANY language): close camera, stop camera, "
            "turn off camera, that's creepy, etc."
        ),
        "parameters": {"type": "OBJECT", "properties": {}, "required": []}
    },
    {
        "name": "manage_monitor",
        "description": (
            "Add, remove, or list background monitoring topics. "
            "FRIDAY checks these topics once a day and alerts the user when there is a new development. "
            "Use 'add' when the user says 'monitor X', 'track X', 'follow X'. "
            "Use 'remove' when the user says 'stop monitoring X'. "
            "Use 'list' when the user asks what is being monitored. "
            "Do NOT add crypto, financial, or trading topics."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type":        "STRING",
                    "description": "add | remove | list",
                },
                "topic": {
                    "type":        "STRING",
                    "description": "Topic to monitor or stop monitoring (e.g. 'space exploration', 'AI news')",
                },
            },
            "required": ["action"],
        },
    },
    {
        "name": "save_memory",
        "description": (
            "Save an important personal fact about the user to long-term memory. "
            "Call this silently whenever the user reveals something worth remembering: "
            "name, age, city, job, preferences, hobbies, relationships, projects, or future plans. "
            "Do NOT call for: weather, reminders, searches, or one-time commands. "
            "Do NOT announce that you are saving — just call it silently. "
            "Values must be in English regardless of the conversation language."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "category": {
                    "type": "STRING",
                    "description": (
                        "identity — name, age, birthday, city, job, language, nationality | "
                        "instructions — HOW THE USER WANTS YOU TO BEHAVE, said as a correction or a rule "
                        "('don't call me sir', 'answer shorter', 'do not ask before X', 'never read the news "
                        "in the morning'): value = the rule in English, followed every time from then on | "
                        "preferences — favorite food/color/music/film/game/sport, hobbies | "
                        "projects — active projects, goals, things being built | "
                        "relationships — friends, family, partner, colleagues | "
                        "wishes — future plans, things to buy, travel dreams | "
                        "notes — habits, schedule, anything else worth remembering"
                    )
                },
                "key":   {"type": "STRING", "description": "Short snake_case key (e.g. name, favorite_food, sister_name)"},
                "value": {"type": "STRING", "description": "Concise value in English (e.g. Kullanıcı, pizza, older sister)"},
                "remove": {"type": "BOOLEAN", "description": "true = forget this key (e.g. the user takes back an "
                                                             "instruction: 'you can call me sir again')"},
            },
            "required": ["category", "key", "value"]
        }
    },
    {
        "name": "recall_memory",
        "description": (
            "Look up a fact you have stored about the user but which is NOT in "
            "the memory block of your system prompt. "
            "The prompt lists the keys it did not have room for under "
            "'[ALSO REMEMBERED]' — if the user asks about anything named there, "
            "call this FIRST. "
            "Also call it before saying you do not know something personal, and "
            "when the user asks what you remember about them (leave query empty "
            "for everything). "
            "This is a local file search: it is instant and costs nothing."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": (
                        "Keyword to search for — a name, a topic, a category "
                        "(e.g. 'ayse', 'coffee', 'projects'). "
                        "Leave empty to list everything stored."
                    ),
                },
            },
            "required": [],
        },
    },
    {
        "name": "undo",
        "description": (
            "Reverse the last change YOU made to this computer — a file you "
            "moved, renamed, created or wrote, or a setting you changed such as "
            "volume, brightness, dark mode or WiFi. "
            "Call this whenever the user says undo, revert, take it back, put it "
            "back, cancel that, or tells you that you did the wrong thing, in ANY "
            "language. "
            "Use action='list' when they ask what can be undone. "
            "This only covers your own actions — it is not the Ctrl+Z of whatever "
            "application is on screen (that is computer_settings with action 'undo')."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "description": "undo (default) — reverse the last change | list — show what can be undone",
                },
            },
            "required": [],
        },
    },
]

class _ReconnectSignal(Exception):
    """Raised inside the session TaskGroup to force a clean, voluntary reconnect
    (e.g. the user picked a new voice — the voice is fixed at connect time, so
    the session must be rebuilt).

    Carries `keep_context`: True for an ordinary rebuild, where the stored
    resumption handle is replayed and the conversation continues; False when the
    new session must genuinely start clean (see the voice-change note in
    _on_voice_change)."""

    def __init__(self, keep_context: bool = True):
        super().__init__()
        self.keep_context = keep_context


def _is_reconnect_signal(exc: BaseException) -> bool:
    """True if `exc` is a _ReconnectSignal, or a(n) (Base)ExceptionGroup that
    wraps one — TaskGroup bundles child exceptions into a group."""
    if isinstance(exc, _ReconnectSignal):
        return True
    if isinstance(exc, BaseExceptionGroup):
        return any(_is_reconnect_signal(sub) for sub in exc.exceptions)
    return False


def _keep_context_of(exc: BaseException) -> bool:
    """Read `keep_context` off a reconnect signal, unwrapping the group the
    TaskGroup put it in. Defaults to True: an unexpected shape must not silently
    wipe the conversation."""
    if isinstance(exc, _ReconnectSignal):
        return getattr(exc, "keep_context", True)
    if isinstance(exc, BaseExceptionGroup):
        for sub in exc.exceptions:
            if _is_reconnect_signal(sub):
                return _keep_context_of(sub)
    return True


class FridayLive:
    def __init__(self, ui: FridayUI):
        # Platform limits are announced once per run, not once per
        # reconnect: a dropped connection is not news about Wayland.
        self._platform_notes_shown = False
        self.ui             = ui
        self._asst_name     = "JARVI    S"   # updated each session from config
        self.session              = None
        self.audio_in_queue       = None
        self.out_queue            = None
        self._loop                     = None
        self._is_speaking         = False
        self._outbox: list        = []      # what arrived while there was no session (sent on reconnect)
        self._away_since: float | None = None   # when the user was last seen leaving (core/away.py)
        self._away_asleep         = False   # FRIDAY was asleep then: their wake command comes first
        self._quiet_was_on        = False
        self._quiet_slept         = False   # asleep for a meeting/call: wake when the quiet ends
        self._voice_gain          = 1.0     # FRIDAY's own voice level (core/voice_level.py)
        self._gain_checked        = float("-inf")
        from collections import deque as _deque
        self._say_queue           = _deque()  # (queued at, text): volunteered sentences waiting for calm
        self._last_said_at        = float("-inf")   # quiet mode was on: tell what it held back once it ends
        self._update_checked      = None    # when GitHub was last asked for a newer FRIDAY
        self._update_offered      = ""      # the version already offered (asked once, not every half hour)
        self._speaking_lock       = threading.Lock()
        self._phone_active        = False   # True while phone mic is streaming; pauses PC mic
        # True while another device (the phone first) is the one that answers
        # out loud: this computer still runs commands, but stays silent and does
        # not listen. core/sync_hub.voice_owner decides.
        self._yield_voice         = False
        self._pending_vision       = None    # (img_bytes, mime_type, question, angle) to inject after tool response
        self._vision_cam_active    = False   # True if camera was opened for vision → auto-close after response
        self._vision_close_pending = False   # True after vision injected; next turn_complete closes camera
        self._vision_last_time     = 0.0     # monotonic time of last screen_process call (cooldown guard)
        self._vision_busy          = False   # True while a vision capture/inject cycle is in flight
        self._interrupted          = False   # True while draining audio after user interrupt
        # Which engine is holding the conversation, and what it can do.
        # None means Gemini Live — the default and, unless somebody has gone to
        # the providers settings and chosen otherwise, always the case. Every
        # branch below that reads it treats None as "everything is available",
        # so the Live path is exactly what it was.
        self._engine_caps          = None
        # Set only when a local pipeline is running, so push-to-talk can tell it
        # the turn is over. Live decides that on the server; nothing does here.
        self._engine               = None
        # Deadline for "we sent a turn and the server has said nothing since".
        # None means nothing is outstanding. Armed by the send sites, cleared by
        # the first frame of ANY response, watched by _watch_stall().
        self._rx_deadline          = None
        # Transcript-driven mouth shapes for the avatar. Fed from the receive
        # loop as words arrive, drained by the playback loop against the audio.
        self._visemes              = VisemeStream()
        self._last_out_logged      = ""      # de-dupes a re-sent transcript tail
        # Push-to-talk
        self._ptt_enabled          = False
        self._ptt_held             = False
        self._ptt                  = None    # core.hotkey.PushToTalk
        self._out_level            = 0.0     # level of the audio being played right now
        self._echo                 = EchoGuard()
        # `stream.write()` returns when the buffer accepts the audio, not when the
        # speaker has finished with it, so sound is still in the room after the
        # speaking flag drops. Streaming the microphone during that gap is how an
        # assistant ends up answering itself. Measured from the device rather than
        # guessed; see _play_audio.
        self._out_latency          = 0.20    # seconds, replaced with the real value
        self._tail_until           = 0.0     # monotonic time the echo tail expires
        # Wall-clock time at which the audio written next will begin to sound.
        # The mouth is scheduled against this, never against "now": batches are
        # handed to the device far faster than they play, so "now" ran the lips
        # ahead of the words and cut every schedule short. 0 = nothing playing.
        self._play_cursor          = 0.0
        self.ui.on_push_to_talk   = self.set_push_to_talk
        self.ui.ptt_hold          = self._on_ptt
        self.ui.on_text_command   = self._on_text_command
        self.ui.on_remote_clicked = self._make_remote_key
        self.ui.on_interrupt      = self.interrupt
        self.ui.on_voice_change   = self._on_voice_change     # voice picker → rebuild session
        self.ui.on_audio_device_change = self._on_audio_device_change
        self._reconnect_event: asyncio.Event | None = None
        self._reconnect_keep = True   # False → next rebuild drops the resumption handle

        # ── Session resumption ─────────────────────────────────────────
        # The server issues a resumption handle every few seconds and reissues
        # it as the conversation moves on. Before this, session_resumption was
        # switched ON in the config and the update was never read, so the handle
        # was thrown away and EVERY reconnect — a dropped packet, a voice change,
        # switching microphone — started an empty session. "Unlimited sessions"
        # leaked through exactly this hole.
        #
        # Deliberately in RAM only, never written to disk. Persisting it would
        # make a fresh launch continue yesterday's conversation, which sounds
        # appealing but breaks the session-summary flow: _save_session_summary
        # runs at shutdown and the morning briefing pops it the next day. A
        # conversation that never ends never produces a summary, and the
        # "yesterday we talked about…" line silently disappears.
        self._resume_handle: str | None = None
        self._turn_done_event: asyncio.Event | None = None
        self._dashboard     = None
        self._briefing_sent    = False          # morning briefing fires once per process
        self._sys_monitor      = SystemMonitor()  # persistent cooldown state
        self._proactive        = ProactiveEngine()
        self._last_user_speech = time.monotonic()  # updated on every user utterance
        from memory.continuity import recover_jobs
        if getattr(ui, "_jobs_recovered", False) is not True:
            try:
                recover_jobs()
                ui._jobs_recovered = True
            except Exception as exc:
                print(f"[Memory] Job state could not be read: {exc}")
        # A coding job cut off by a shutdown or an update in the last hours is
        # picked up again by itself, from the stage it reached.
        threading.Thread(target=self._resume_interrupted_work, daemon=True,
                         name="resume-work").start()
        self._session_log: list[str] = []          # conversation turns for end-of-session summary

        self._enhanced_live = True  # proactive audio; auto-disabled if the server rejects it
        self._tuned_live    = True  # turn-taking / media / thinking knobs; same fallback

        _base_dir = Path(__file__).resolve().parent
        _inline_names = {t["name"] for t in TOOL_DECLARATIONS}

        # File-backed tools: every actions/*.py with a TOOL dict, discovered the
        # same way plugins are. Reserved names = the inline tools above, so an
        # action can never shadow one.
        self._action_registry = discover_actions(
            actions_dir=_base_dir / "actions",
            reserved_names=_inline_names,
            logger=lambda msg: print(f"[Actions] {msg}"),
        )

        # Plugins must not collide with either an inline tool or a discovered action.
        _core_names = _inline_names | self._action_registry.names()
        self._plugin_registry = discover_plugins(
            plugins_dir=_base_dir / "plugins",
            core_tool_names=_core_names,
            # Console gets the full boot transcript; the activity log gets only
            # what the user has to know about. Every plugin loading correctly is
            # the expected case and does not belong in their conversation.
            logger=lambda msg: print(f"[Plugins] {msg}"),
            notify=lambda msg: self.ui.write_log(f"SYS: {msg}"),
        )
        self.ui.get_plugins = self._plugin_registry.list_for_ui
        self.ui.get_plugin_settings = self._plugin_registry.settings_schemas  # ⚙ settings tab
        self.ui.request_say = self.plugin_say   # plugins: mid-task speech channel
        self.ui.request_sleep = self._sleep_after_reply   # quiet_mode(listen=false): stop listening

        # Tool access for plugins that ORCHESTRATE other tools rather than doing
        # a job themselves — screen_agent is the first, and the reason this
        # exists. A plan that can route "open the browser" to `open_app` instead
        # of hunting for a desktop icon is both faster and far more likely to
        # work, and the only thing standing in the way was that a plugin had no
        # way to reach the registries. They hang on the UI object like every
        # other capability plugins are given: request_say, get_plugins, the
        # wake-word controls.
        #
        # These run on the CALLER's thread, which for a plugin is its own worker
        # rather than the event loop, so a long tool does not stall the
        # conversation. That is the same reason main.py calls the registries
        # through run_in_executor from its own side.
        self.ui.tool_catalog = self._tool_catalog
        self.ui.run_tool     = self._run_tool_for_plugin

        # Background tasks (core/tasks). Attached once request_say exists, so a
        # finished task can speak; attaching is also what resumes any task a
        # restart interrupted. A failure here costs the feature, never the app.
        try:
            from core.tasks import desktop as _tasks_desktop
            _tasks_desktop.attach(self.ui)
        except Exception as e:
            print(f"[Tasks] background tasks unavailable: {e}")

        # Routines (core/routines): the opening briefing, the check-in, the news
        # watch and every scheduled thing the user sets up. If they cannot load,
        # _routines stays None and the fixed schedules they replaced run instead.
        self._routines = None
        try:
            from core.routines import desktop as _routines_desktop
            self._routines = _routines_desktop.attach(_routines_desktop.CallbackHost(
                ready=self._routine_ready,
                idle_seconds=lambda: time.monotonic() - self._last_user_speech,
                say=self._routine_say,
                prompt=self.plugin_say,
                builtin=self._routine_builtin,
                log=self.ui.write_log,
            ))
        except Exception as e:
            print(f"[Routines] unavailable, using the fixed schedules: {e}")

        # ── Wake word ────────────────────────────────────────────────────────
        # _awake gates the mic (see _listen_audio) and the background speakers.
        # It is True whenever wake word is OFF, so default behaviour is unchanged.
        self._wake_enabled     = get_wake_word_enabled()
        self._awake            = not self._wake_enabled
        self._snap_detector: SnapDetector | None = None
        self._snap_after = 0.0
        self._wake_detector: WakeWordDetector | None = None
        self._wake_sleep_timeout = WAKE_SLEEP_TIMEOUT

        # Restore the saved push-to-talk preference. Doing it here rather than
        # in __init__ means the hotkey thread only exists once there is a
        # session to talk to.
        if get_push_to_talk_enabled():
            try:
                self.set_push_to_talk(True)
            except Exception as e:
                print(f"[FRIDAY] ⚠ Push-to-talk unavailable: {e}")
        # UI control surface for the Wake Word settings section.
        self.ui.wake_is_ready    = wake_is_ready          # () -> bool
        self.ui.wake_get_state   = self._wake_state       # () -> dict
        self.ui.on_wake_toggle   = self._ui_wake_toggle   # (enable: bool) -> str
        self.ui.on_wake_manual   = self._ui_wake_manual   # () -> toggle awake/asleep
        self.ui.on_wake_install  = self._ui_wake_install  # () -> (ok, msg)

    # ── Wake word: state machine ─────────────────────────────────────────────

    def _wake_state(self) -> dict:
        # A loaded, running detector is definitively ready; otherwise fall back
        # to the cheap on-disk model-file check (no Model construction).
        ready = bool(self._wake_detector and self._wake_detector.ready) or wake_is_ready()
        return {"enabled": self._wake_enabled, "awake": self._awake, "ready": ready}

    def _ensure_wake_detector(self) -> bool:
        """Load the detector once (model loads on first start). Idempotent."""
        if self._wake_detector is None:
            self._wake_detector = WakeWordDetector(
                on_detect=self._on_wake_detected,
                logger=lambda m: print(f"[Wake] {m}"),
                notify=lambda m: self.ui.write_log(f"SYS: {m}"),
            )
        if not self._wake_detector.ready:
            return self._wake_detector.start()
        return True

    def _on_wake_detected(self) -> None:
        """Called from the detector thread when 'Hey FRIDAY' is heard."""
        self.wake(reason="wake word")

    def wake(self, reason: str = "wake word") -> None:
        if self._awake:
            return
        self._awake = True
        self._snap_detector = None
        self._last_user_speech = time.monotonic()   # start the auto-sleep clock now
        try:
            from core import sync_hub
            sync_hub.set_active(True)
            if reason != "remote command":          # spoken to on purpose: answer here
                sync_hub.claim()
                self._yield_voice = False
        except Exception:
            pass
        if not self.ui.muted:
            self.ui.set_state("LISTENING")
        self.ui.write_log(f"SYS: Awake — {reason}.")

    def sleep(self, reason: str = "timeout") -> None:
        if not self._awake:
            return
        self._awake = False
        try:
            from core import sync_hub
            sync_hub.set_active(False)
        except Exception:
            pass
        detector = getattr(self, "_wake_detector", None)
        if detector is not None:
            detector.reset()        # nothing heard before sleeping may wake it again
        self.set_speaking(False)
        self.ui.set_state("SLEEPING")
        if self._snap_detector is not None:
            return
        self.ui.write_log(f"SYS: Sleeping — {reason}. Say 'Hey FRIDAY' to wake me.")

    def _sleep_until_snap(self) -> None:
        if self._snap_detector is not None:
            return
        self._snap_after = time.monotonic() + 0.6
        self._snap_detector = SnapDetector(SEND_SAMPLE_RATE)
        if self._is_speaking or (self.audio_in_queue and not self.audio_in_queue.empty()):
            self.interrupt()
        self.sleep(reason="uyu komutu")
        self.ui.write_log("SYS: Parmak şıklatınca uyanacağım. Mikrofon kapalıysa önce açın.")

    def _wake_from_snap(self, detector: SnapDetector) -> None:
        if detector is self._snap_detector and not self.ui.muted:
            self.wake(reason="parmak şıklatması")

    async def _run_sleep_watch(self) -> None:
        """Auto-sleep after the configured silence window (wake-word mode only)."""
        while True:
            await asyncio.sleep(5)
            if not self._wake_enabled or not self._awake:
                continue
            # Asleep with no detector running is asleep for good.
            if not (self._wake_detector and self._wake_detector.ready):
                continue
            with self._speaking_lock:
                speaking = self._is_speaking
            if speaking:
                continue
            if (time.monotonic() - self._last_user_speech) > self._wake_sleep_timeout:
                self.sleep(reason="no speech for 2 minutes")

    # ── Wake word: UI callbacks (called from the Qt thread) ──────────────────

    def _ui_wake_toggle(self, enable: bool) -> str:
        """Enable/disable wake word from the settings UI. Returns a status token:
        'enabled' | 'disabled' | 'need_download' | 'failed'."""
        if enable:
            if not wake_is_ready():
                return "need_download"
            if not self._ensure_wake_detector():
                self._wake_enabled = False
                save_wake_word_enabled(False)
                self.ui.write_log("SYS: Hey FRIDAY algılayıcısı başlatılamadı. Uyandırma kapalı.")
                return "failed"
            save_wake_word_enabled(True)
            self._wake_enabled = True
            self.sleep(reason="wake word enabled")
            return "enabled"
        else:
            self._wake_enabled = False
            save_wake_word_enabled(False)
            self.wake(reason="wake word disabled")
            return "disabled"

    def _ui_wake_manual(self) -> None:
        """Manual sleep/wake button in the UI."""
        if not self._wake_enabled and self._awake:
            return
        if self._awake:
            self.sleep(reason="you tapped sleep")
        else:
            self.wake(reason="you tapped wake")

    def _ui_wake_install(self) -> tuple[bool, str]:
        """Download Vosk and the FRIDAY wake model (runs in a UI worker thread)."""
        # Triggered by the user pressing the button, so its progress is exactly
        # what they are waiting to see.
        return wake_install(logger=lambda m: print(f"[Wake] {m}"),
                            notify=lambda m: self.ui.write_log(f"SYS: {m}"))

    def _tool_catalog(self) -> list[dict]:
        """Every tool a plugin could route work to: name, description, schema.

        Built from the same two registries the model's own tool list comes
        from, so a planner reading this sees exactly what the assistant can
        actually do — no second list to keep in step, and a plugin dropped in
        tomorrow appears here on the next launch without anybody editing this
        method.

        The budget metadata is left on. It is stripped before anything reaches
        a vendor API, but a planner choosing between tools benefits from the
        short `brief` when a description runs long.
        """
        try:
            return (self._action_registry.get_tool_declarations()
                    + self._plugin_registry.get_tool_declarations())
        except Exception as e:
            print(f"[ToolCatalog] {e}")
            return []

    def _run_tool_for_plugin(self, name: str, parameters: dict) -> str:
        """Run one of the assistant's tools on behalf of an orchestrating plugin.

        WHY THIS IS NOT `_execute_tool`
            That one belongs to the conversation: it feeds results back into the
            Live session, honours per-tool scheduling, and runs inside the
            receive loop. A plugin calling it would be injecting turns into the
            conversation from a worker thread on behalf of a step the user never
            asked about individually.

            This is the plain version: run the tool, hand back what it said, let
            the caller decide what any of it means. The plugin is already
            narrating its own progress.
        """
        # Failures are written in core/outcome's vocabulary, because that is what
        # the caller reads. A plain "Tool 'x' failed" sentence was counted as a
        # tool that RAN by the screen agent, which only recognises status lines.
        from core import outcome
        parameters = parameters or {}
        try:
            if self._action_registry.has(name):
                return self._action_registry.run(name, parameters,
                                                 {"player": self.ui})
            if self._plugin_registry.has(name):
                return self._plugin_registry.run(name, parameters,
                                                 player=self.ui,
                                                 session_memory=None)
        except Exception as e:
            return outcome.failed(name, f"the tool raised an error: {e}")
        return outcome.failed(name, "no tool with this name is available")

    # ── Leaving ─────────────────────────────────────────────────────────────────
    # Closing the window used to end the process on the spot: the thread holding
    # the conversation is a daemon and died with the window, so the session
    # summary — the "last time we talked about…" line the next briefing opens
    # with — was only written when the user said "shut down" out loud. Both ways
    # out now go through here, and every step on the way is bounded.

    def _keep_task(self, task: asyncio.Task) -> asyncio.Task:
        """Hold a reference to a fire-and-forget task: the event loop keeps only
        a weak one, and a task collected mid-run simply never finishes."""
        tasks = self.__dict__.setdefault("_bg_tasks", set())
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        return task

    async def _wrap_up(self) -> None:
        try:
            await asyncio.wait_for(self._save_session_summary(), timeout=12)
        except Exception as e:
            print(f"[FRIDAY] session summary not saved on exit: {e!r}")

    def _stop_engines(self) -> None:
        """Routines stop firing; a running background task stops after the round
        in flight and stays `running` on disk, which the next launch resumes."""
        try:
            if getattr(self, "_routines", None) is not None:
                self._routines.shutdown()
        except Exception as e:
            print(f"[Routines] shutdown: {e}")
        try:
            from core.tasks import desktop as _tasks_desktop
            eng = _tasks_desktop.engine()
            if eng is not None:
                eng.shutdown(wait=2.0)
        except Exception as e:
            print(f"[Tasks] shutdown: {e}")

    def finish(self, timeout: float = 15.0) -> None:
        """Called on the Qt thread after the window has closed. The window is
        already gone, so this wait is not something anybody sits through."""
        loop = getattr(self, "_loop", None)
        if loop is not None and loop.is_running():
            try:
                asyncio.run_coroutine_threadsafe(self._wrap_up(), loop).result(timeout)
            except Exception as e:
                print(f"[FRIDAY] wrap-up cut short: {e!r}")
        self._stop_engines()

    # ── Routines (core/routines) ─────────────────────────────────────────────────
    # The engine runs on its own thread and asks through these: can something be
    # said now, and how to say it. Everything reaches the session the way a
    # plugin's speech does.

    def _routine_ready(self) -> bool:
        if not getattr(self, "session", None) or not getattr(self, "_loop", None):
            return False
        if not getattr(self, "_awake", False):
            return False
        lock = getattr(self, "_speaking_lock", None)
        if lock is not None:
            with lock:
                if self._is_speaking:
                    return False
        return True

    def _routine_say(self, text: str) -> None:
        self.plugin_say(
            "[REMINDER — the user asked earlier to be reminded of this now]\n"
            f"{text}\n"
            "Remind them now, briefly, in the language they speak with you. Do not call any tools."
        )

    def _routine_builtin(self, name: str, options: dict) -> None:
        if name in ("night_review", "night_briefing"):
            from plugins import night_shift
            if name == "night_review":
                night_shift.build_report(options)
            else:
                self.ui.write_log("SYS: " + night_shift.show_report(self.ui))
            return
        loop = getattr(self, "_loop", None)
        if not loop or not self.session:
            raise RuntimeError("the assistant is not connected")
        if name == "briefing":
            coro = self._send_startup_briefing(options)
        elif name == "checkin":
            coro = self._routine_checkin(options)
        elif name == "news_watch":
            coro = self._routine_news_watch()
        else:
            raise ValueError(f"unknown built-in routine '{name}'")
        asyncio.run_coroutine_threadsafe(coro, loop)

    async def _routine_checkin(self, options: dict) -> None:
        """The proactive check-in, when the routine says the moment has come."""
        if not self.session or self._quiet():
            return
        self._proactive.mark_triggered()
        try:
            memory       = await asyncio.to_thread(load_memory)
            monitors     = await asyncio.to_thread(list_monitors)
            recent_turns = self._session_log[-8:] if self._session_log else []
            prompt = self._proactive.build_prompt(
                memory       = memory,
                monitors     = monitors or None,
                recent_turns = recent_turns or None,
                focuses      = [str(f) for f in (options.get("focuses") or []) if str(f).strip()] or None,
            )
            await self.session.send_client_content(
                turns={"role": "user", "parts": [{"text": prompt}]},
                turn_complete=True,
            )
            print("[FRIDAY] Proactive check-in.")
        except Exception as e:
            print(f"[Proactive] ⚠️ {e}")

    async def _routine_news_watch(self) -> None:
        """New headlines on the watched topics, said aloud — one routine run."""
        if self._quiet():
            return
        try:
            alerts = await asyncio.to_thread(monitor_check_all)
            if not alerts:
                return
            memory = load_memory()
            lang_e = memory.get("identity", {}).get("language", {})
            lang   = (lang_e.get("value", "") if isinstance(lang_e, dict) else str(lang_e)).strip() or "Turkish"
            for alert in alerts:
                if not self.session:
                    return
                msg = (
                    f"{alert}\n\n"
                    f"Inform the user about this development naturally in {lang}. "
                    "One brief sentence only."
                )
                await self.session.send_client_content(
                    turns={"role": "user", "parts": [{"text": msg}]},
                    turn_complete=True,
                )
                print("[FRIDAY] Monitor alert sent.")
                await asyncio.sleep(6)   # gap between consecutive alerts
        except Exception as e:
            print(f"[Monitor] ⚠️ Background check error: {e}")

    def plugin_say(self, instruction: str) -> None:
        """
        Thread-safe speech channel for plugins: lets a plugin ask FRIDAY to
        say something short WHILE its run() is still executing (plugins block
        their executor thread, so they can't speak through the tool response
        until they finish). The instruction is injected into the Live session
        exactly like a proactive check-in; Gemini phrases it naturally in the
        user's language. Silently a no-op when no session is connected.
        """
        if self._hold_for_later(instruction):
            return                                    # nobody would hear it: told when they are back
        loop = getattr(self, "_loop", None)
        if not loop or not self.session:
            self._outbox.append(instruction)          # said as soon as the session is back
            return
        # Never cut into a sentence: a user turn injected while FRIDAY is talking (or while
        # the user is) interrupts the reply. Queue it; _drain_say sends it at the next calm
        # moment, one at a time, a few seconds apart.
        self._say_queue.append((time.monotonic(), instruction))

    _SAY_GAP = 6.0          # seconds between two volunteered sentences
    _SAY_CALM = 2.5         # the user's own words must have ended this long ago
    _SAY_MAX_WAIT = 120.0   # past this it is said anyway — late beats never

    def _calm_for_say(self, now: float) -> bool:
        lock = getattr(self, "_speaking_lock", None)
        speaking = self._is_speaking
        if lock is not None:
            with lock:
                speaking = self._is_speaking
        if speaking or (self.audio_in_queue is not None and not self.audio_in_queue.empty()):
            return False
        if now - (self._last_user_speech or 0.0) < self._SAY_CALM:
            return False
        return now - self._last_said_at >= self._SAY_GAP

    async def _drain_say(self) -> None:
        """Send queued plugin/background sentences one by one, each at a calm moment."""
        from core import heartbeat
        while True:
            await asyncio.sleep(0.4)
            heartbeat.beat("say_queue")
            if not self._say_queue or not self.session:
                continue
            now = time.monotonic()
            queued_at, text = self._say_queue[0]
            if not self._calm_for_say(now) and now - queued_at < self._SAY_MAX_WAIT:
                continue
            self._say_queue.popleft()
            self._last_said_at = now
            try:
                await self.session.send_client_content(
                    turns={"role": "user", "parts": [{"text": text}]}, turn_complete=True)
            except Exception as e:
                print(f"[PluginSay] {e}")
                self._outbox.append(text)

    # ── stall watchdog ───────────────────────────────────────────────────────

    def _arm_stall(self) -> None:
        """A user turn has gone out; start the clock if one is not already running.

        Deliberately does NOT push an existing deadline forward. The question is
        "how long since the server last said anything while we were waiting",
        not "how long since the most recent send" — otherwise a burst of sends
        into a dead socket would keep resetting the very timer meant to catch it.
        """
        if self._rx_deadline is None:
            self._rx_deadline = time.monotonic() + _STALL_LIMIT

    def _clear_stall(self) -> None:
        """The server spoke, so the return path is alive."""
        self._rx_deadline = None

    async def _watch_stall(self) -> None:
        """Rebuild the session when a sent turn goes unanswered past the limit.

        The reconnect keeps the resumption handle, so the conversation survives:
        this costs a couple of seconds and a line in the log, where before it
        cost the rest of the session with no indication anything was wrong.
        """
        while True:
            await asyncio.sleep(2)
            deadline = self._rx_deadline
            if deadline is None or time.monotonic() < deadline:
                continue
            self._clear_stall()
            print(f"[FRIDAY] ⚠️  No response for {_STALL_LIMIT:.0f}s — "
                  f"the live session is not answering. Rebuilding it.")
            self.ui.write_log("SYS: The model stopped answering — reconnecting.")
            self.request_reconnect(keep_context=True, reason="no response")
            return          # this session is going away; the new one gets its own watcher

    def request_reconnect(self, keep_context: bool = True, reason: str = ""):
        """Thread-safe: ask the run loop to tear down and rebuild the Live
        session. Called from the Qt thread. No-op until the async loop and
        reconnect event exist.

        `keep_context=False` drops the resumption handle so the new session
        starts empty — only for changes the server cannot apply to a resumed
        session."""
        loop = getattr(self, "_loop", None)
        ev   = self._reconnect_event
        self._reconnect_keep   = keep_context
        self._reconnect_reason = reason
        if loop and ev is not None:
            loop.call_soon_threadsafe(ev.set)

    def _on_voice_change(self):
        """Voice picker applied.

        The voice is baked into the session at connect time, so a rebuild is
        required. It is rebuilt WITHOUT the resumption handle on purpose:
        resuming restores the server's own session state, and the safe reading
        is that it restores the voice with it — which would make the picker
        appear to do nothing. Losing context here is acceptable because changing
        voice is a deliberate, rare act; losing it on a dropped packet was not."""
        self.request_reconnect(keep_context=False, reason="new voice")

    def _on_audio_device_change(self):
        """Microphone or speaker changed. Both streams are opened inside the
        session TaskGroup, so they can only be re-opened by rebuilding it —
        but the conversation is kept, which is the whole reason resumption
        landed before this feature did."""
        self.request_reconnect(keep_context=True, reason="audio device")

    def _ensure_executor(self):
        """Give the loop a working thread pool before every connect.

        Reported: a reconnect died with "cannot schedule new futures after
        shutdown" while resolving Gemini's address — the loop's default pool
        had been shut down underneath a loop that was still running. Name
        resolution, every tool and every `to_thread` go through that pool, so
        once it is gone the assistant can never connect again and retries the
        same failure forever. Whatever shut it, a fresh pool here turns that
        into one lost attempt instead of a dead session.

        The loop owns a pool of our own rather than asyncio's default, sized so
        a long coding job or a slow tool cannot starve address lookups."""
        from concurrent.futures import ThreadPoolExecutor
        loop = asyncio.get_running_loop()
        ex = getattr(loop, "_default_executor", None)
        dead = ex is not None and (getattr(ex, "_shutdown", False)
                                   or getattr(ex, "_broken", False))
        if ex is None or dead or getattr(loop, "_executor_shutdown_called", False):
            if dead:
                print("[FRIDAY] ⚠️  Thread pool was shut down — replacing it")
                self.ui.write_log("SYS: Recovered from a stopped worker pool.")
            # Without this flag reset, asyncio refuses the new pool as well.
            if getattr(loop, "_executor_shutdown_called", False):
                loop._executor_shutdown_called = False
            loop.set_default_executor(
                ThreadPoolExecutor(max_workers=32, thread_name_prefix="aether"))

    async def _watch_reconnect(self):
        """Session-scoped task: when a voluntary reconnect is requested, raise a
        signal that unwinds the TaskGroup so the run loop rebuilds the session."""
        assert self._reconnect_event is not None
        await self._reconnect_event.wait()
        self._reconnect_event.clear()
        keep   = self._reconnect_keep
        reason = getattr(self, "_reconnect_reason", "") or "settings"
        self.ui.write_log(
            f"SYS: Applying {reason} — reconnecting"
            + ("..." if keep else " (starting a fresh conversation)...")
        )
        raise _ReconnectSignal(keep_context=keep)

    def _make_remote_key(self):
        """Called from Qt main thread when user presses Remote Control."""
        if self._dashboard is None:
            self.ui.write_log(
                "SYS: Dashboard unavailable. "
                "Run: pip install fastapi \"uvicorn[standard]\" cryptography"
            )
            return None
        # The firewall is fixed HERE, not at startup: this is the moment the
        # user asked for the phone dashboard, so a Windows admin prompt now has
        # an obvious reason. Once per run, and a no-op when nothing is blocked.
        try:
            from dashboard.server import PORT, SECURE_PORT, fix_network_access
            threading.Thread(target=fix_network_access, args=(PORT, SECURE_PORT),
                             daemon=True, name="dashboard-firewall").start()
        except Exception as e:
            print(f"[Dashboard] Firewall check skipped: {e}")
        key    = self._dashboard.new_key()
        url    = self._dashboard.get_url()
        manual = self._dashboard.get_manual_url()
        # The bind error travels with the URL because the UI has no reference to
        # this object — it only ever sees what this callback returns.
        return (url, key, f"{url}/auto-login?key={key}", manual,
                getattr(self._dashboard, "_bind_error", "") or "")

    def _resume_interrupted_work(self) -> None:
        time.sleep(25)                      # let the window and the session come up
        try:
            from datetime import datetime, timezone
            from memory.continuity import projects
            recent = []
            for p in projects(unfinished_only=True, limit=5):
                try:
                    age = (datetime.now(timezone.utc) - datetime.fromisoformat(p["updated"])).total_seconds()
                except Exception:
                    continue
                if p["status"] == "yarıda kaldı" and age < 6 * 3600:
                    recent.append(p)
            if not recent:
                return
            from actions import dev_agent
            p = recent[0]
            result = dev_agent._start_resume(str(p["id"]), player=self.ui)
            if str(result).startswith("[STARTED]"):
                self.ui.write_log(
                    f"SYS: '{p['title']}' projesi yarıda kalmıştı; "
                    f"kodlama görevi yeniden başlatıldı (#{p['id']}).")
            else:
                self.ui.write_log(
                    f"SYS: '{p['title']}' projesi sürdürülemedi: {str(result)[:180]}")
        except Exception as exc:
            print(f"[Resume] {exc}")

    def _persist_turn(self, role, text):
        if getattr(self, "_session_realtime", False):
            try:
                from memory.continuity import record_realtime
                record_realtime(role, text)
            except Exception:
                self.ui.write_log("SYS: Realtime yerel geçmiş kaydı başarısız.")
            return
        try:
            from core import sync_hub
            sync_hub.note_turn(role, text)
        except Exception:
            pass
        try:
            from memory import learner
            learner.turn(role, text)        # files lasting facts about the user now and then
        except Exception:
            pass
        try:
            from memory.continuity import record
            record(role, text)
        except Exception as exc:
            self.ui.write_log(f"SYS: Hafıza kaydı başarısız: {exc}")

    def _request_realtime_recall(self, query):
        """Preview exact bounded historical data and require local HUD approval."""
        from memory.config_manager import get_provider_config
        from providers.realtime_settings import PROVIDER_ID, enabled
        from providers.realtime_recall import recall_text, MAX_QUERY
        from memory.continuity import realtime_history
        engine = getattr(self, "_engine", None)
        loop = self._loop

        def allowed():
            return (engine is not None and self._engine is engine
                    and getattr(self, "_session_realtime", False)
                    and self._engine_mode() == "realtime"
                    and enabled(get_provider_config(PROVIDER_ID).get("cloud_consent")))

        send = getattr(engine, "send_approved_recall", None)
        if not allowed() or not callable(send) or not loop or not loop.is_running():
            self.ui.write_log("SYS: Önce Realtime bağlantısını açın.")
            return
        try:
            if len(query) > MAX_QUERY:
                raise ValueError("Hafıza araması en fazla 200 karakter olabilir.")
            payload = recall_text(query, realtime_history(query, limit=6))
        except ValueError as exc:
            self.ui.write_log(f"SYS: {exc}")
            return
        except Exception:
            self.ui.write_log("SYS: Realtime geçmişi okunamadı.")
            return

        def after_approval():
            if not allowed() or not loop.is_running():
                return "NOT EXECUTED: Realtime oturumu veya izin değişti."
            coroutine = send(payload, allowed)
            try:
                asyncio.run_coroutine_threadsafe(coroutine, loop)
            except RuntimeError:
                coroutine.close()
                return "NOT EXECUTED: Realtime oturumu kapandı."
            return "Hafıza aktarım isteği sıraya alındı; gönderim henüz doğrulanmadı."

        self.ui.show_content("OpenAI'ye aktarılacak geçmiş — önizleme", payload)
        from core import confirm
        result = confirm.request(
            key="realtime_recall", title="Geçmişi OpenAI'ye aktar",
            detail="Önizlemede gösterilen sınırlı geçmiş, yalnızca bu yanıt için OpenAI'ye gönderilecek. "
                   "Geçmiş komutlar çalıştırılmayacak. Onaylamazsanız aktarılmaz.",
            run=after_approval)
        self.ui.write_log("SYS: " + result)

    def _on_text_command(self, text: str):
        realtime_selected = self._engine_mode() == "realtime"
        realtime_active = getattr(self, "_session_realtime", False)
        raw = str(text).strip()
        command, _, query = raw.partition(" ")
        if command.casefold() == "/realtime-hatirla":
            self._request_realtime_recall(query)
            return
        if command.casefold() == "/realtime-hafiza" or (
                (realtime_selected or realtime_active)
                and raw.casefold() in ("/hafiza", "nerede kaldık", "nerede kaldik")):
            from memory.continuity import realtime_history
            try:
                self.ui.show_content("Realtime — Yerel konuşma geçmişi", realtime_history(query))
            except Exception:
                self.ui.write_log("SYS: Realtime geçmişi okunamadı.")
            return
        if not str(text).startswith("["):
            try:                                   # typed here: this computer answers
                from core import sync_hub
                sync_hub.claim()
                self._yield_voice = False
            except Exception:
                pass
        from memory.continuity import record, resume_text
        if not (realtime_selected or realtime_active) and not str(text).startswith("["):
            try:
                record("Kullanıcı", text)
            except Exception as exc:
                self.ui.write_log(f"SYS: Hafıza kaydı başarısız: {exc}")
        if text.strip().casefold() in ("/hafiza", "nerede kaldık", "nerede kaldik"):
            self.ui.show_content("Nerede kaldık", resume_text())
            return
        if not (realtime_selected or realtime_active) and not str(text).startswith("["):
            from core import activity as _activity
            _activity.record("chat", f"Yazdın: {str(text)[:80]}", "info")
        if is_close_command(text):
            self.ui.close_assistant()
            return
        from core import thinking_studio
        selected = thinking_studio.control_command(text)
        if selected is not None:
            before = thinking_studio.active()
            mode_result = thinking_studio.activate(selected)
            self.ui.show_content("FRIDAY Düşünce Stüdyosu — Mod Seçici" if selected == (-5,)
                                 else "FRIDAY Düşünce Stüdyosu", mode_result)
            self.ui.write_log("SYS: " + mode_result.split("\n")[0][:180])
            if thinking_studio.active() != before:
                # New session instruction; local continuity still supplies recent turns.
                self.request_reconnect(keep_context=False, reason="thinking studio mode")
            return
        from plugins.github_develop import local_command_mode

        if is_sleep_command(text):
            if self._loop and self._loop.is_running():
                self._loop.call_soon_threadsafe(self._sleep_until_snap)
            else:
                self.ui.write_log("SYS: Uyku modu için FRIDAY’ın ses oturumu hazır olmalı.")
            return

        command, _, instruction = text.strip().partition(" ")
        if command.casefold() in ("/friday-gelistir", "/friday-yayinla", "/aether-gelistir", "/aether-yayinla"):
            mode = "self_release" if command.casefold().endswith("-yayinla") else "self_edit"
            result = self._plugin_registry.run(
                "github_develop", {"mode": mode, "instruction": instruction}, player=self.ui
            )
            self.ui.write_log(f"SYS: {result}")
            return
        mode = local_command_mode(text)
        if mode:
            result = self._plugin_registry.run("github_develop", {"mode": mode}, player=self.ui)
            self.ui.write_log(f"SYS: {result}")
            return
        if realtime_selected or realtime_active:
            if not (realtime_selected and realtime_active):
                self.ui.write_log("SYS: Motor değişiyor; komutu bağlantı kurulduktan sonra tekrar yazın.")
                return
            # The shared input path also carries internal notes; never upload them.
            if str(text).startswith("["):
                self.ui.write_log("SYS: Realtime önizlemesinde dahili içerik gönderilmedi.")
                return
            send = getattr(self._engine, "send_user_content", None)
            if not self._loop or not send:
                self.ui.write_log("SYS: Realtime hazır değil; lütfen bağlantı kurulduktan sonra komutu tekrar yazın.")
                return
            if not self._awake:
                self.wake(reason="yazılı komut")
            self._persist_turn("Kullanıcı", text)
            self._last_out_logged = ""
            asyncio.run_coroutine_threadsafe(
                send(turns={"role": "user", "parts": [{"text": text}]}, turn_complete=True),
                self._loop)
            return
        if not self._loop or not self.session:
            # Reconnecting or offline: keep it and send it the moment the session is back.
            self._outbox.append(text)
            self.ui.write_log("SYS: Bağlantı yeniden kuruluyor — mesajını aldım, bağlanınca ileteceğim.")
            return
        # Typing to FRIDAY is as deliberate as saying its name: it wakes it. (The
        # sleep gate exists so overheard speech is never taken as a command — a
        # typed line cannot be overheard.)
        if not self._awake:
            self.wake(reason="yazılı komut")
        self._last_user_text, self._last_user_at = text, time.monotonic()
        from core.blender_commands import scene_command
        scene = scene_command(text)
        if scene is not None:
            result = self._plugin_registry.run("blender_studio", scene, player=self.ui)
            self.ui.write_log(f"SYS: {result}")
            return
        asyncio.run_coroutine_threadsafe(
            self.session.send_client_content(
                turns={"role": "user", "parts": [{"text": text}]},
                turn_complete=True
            ),
            self._loop
        )

    def _tail_active(self) -> bool:
        """True while the speakers may still be finishing our last sentence."""
        return time.monotonic() < self._tail_until

    def set_speaking(self, value: bool):
        with self._speaking_lock:
            self._is_speaking = value
        if value:
            self._tail_until = 0.0
        else:
            # Hold the guard open across the device's own output latency plus a
            # margin for the room. The microphone is NOT muted during it — the
            # guard still lets a genuine reply through, so answering instantly
            # still works. Only our own echo is dropped.
            self._tail_until = time.monotonic() + self._out_latency + _TAIL_MARGIN
        if not value:
            # The echo history is deliberately NOT cleared here: the tail above
            # still needs it to recognise our own voice. It is dropped when the
            # tail expires. What the guard learned about the room always stays.
            self._out_level = 0.0
        if value:
            self.ui.set_state("SPEAKING")
        elif not self.ui.muted:
            self.ui.set_state("LISTENING")
        dash = getattr(self, "_dashboard", None)
        if dash is not None:
            try:
                dash.set_state("speaking" if value else ("idle" if self._awake else "sleeping"))
            except Exception:
                pass

    def set_push_to_talk(self, enabled: bool) -> str:
        """Turn hold-to-talk on or off. Returns the scope actually achieved."""
        from core.hotkey import PushToTalk

        self._ptt_enabled = bool(enabled)
        self._ptt_held = False
        if getattr(self._engine, "send_user_content", None) and self._loop:
            engine = self._engine
            def reset_realtime_capture():
                engine.discard_capture()
                engine.auto_turn = not self._ptt_enabled
            self._loop.call_soon_threadsafe(reset_realtime_capture)
        if not enabled:
            if self._ptt is not None:
                self._ptt.stop()
                self._ptt = None
            return "off"

        if self._ptt is None:
            self._ptt = PushToTalk(self._on_ptt)
        scope = self._ptt.start()
        # A window-scoped chord is a real limitation, not a detail — say it once
        # in the log so nobody wonders why it does nothing while another app is
        # focused. Reporting it must never be able to undo the thing it reports.
        try:
            self.ui.write_log(
                f"SYS: Push-to-talk on — hold {self._ptt.label}"
                + ("." if scope == "global"
                   else " (works while this window is focused)."))
        except Exception:
            pass
        return scope

    def _on_ptt(self, held: bool) -> None:
        """Chord pressed or released — may arrive on the hotkey thread."""
        self._ptt_held = held
        if held:
            # Holding the key is also a way to wake it, so push-to-talk works
            # without having to say the wake word first.
            if not self._awake:
                self.wake(reason="push-to-talk")
        # Releasing the key ends the turn. On Live the server works that out from
        # the audio; a local pipeline has no server, so the release IS the
        # signal — which is also why it is the more reliable of the two ways to
        # talk to one. Scheduled onto the loop because this may arrive on the
        # hotkey thread.
        if not held and self._engine is not None and self._loop is not None:
            try:
                asyncio.run_coroutine_threadsafe(
                    self._engine.flush_microphone(SEND_SAMPLE_RATE), self._loop)
            except Exception as e:
                print(f"[FRIDAY] PTT flush failed: {e}")
        try:
            if held:
                state = "LISTENING"
            else:
                # Releasing the key does NOT mean the assistant went to sleep.
                #
                # This used to paint SLEEPING unconditionally, and SLEEPING in
                # this app means one specific thing — the wake-word gate is
                # closed, the lids are down, nothing is being listened to at all.
                # With push-to-talk on, every key release asserted that, so
                # tapping WAKE NOW appeared to do nothing: the assistant really
                # did wake, and the next release immediately painted it asleep
                # again. Two different ideas were sharing one state.
                state = ("SLEEPING" if not self._awake
                         else "LISTENING")
            self.ui.set_state(state)
        except Exception:
            pass

    def interrupt(self) -> None:
        """Stop FRIDAY mid-speech: drain queued audio and open mic immediately."""
        self._playback_epoch = getattr(self, "_playback_epoch", 0) + 1
        self._interrupted = True
        q = self.audio_in_queue
        if q:
            drained = 0
            while True:
                try:
                    q.get_nowait()
                    drained += 1
                except Exception:
                    break
            if drained:
                print(f"[FRIDAY] ✋ Interrupted — {drained} audio chunks discarded")
        self.set_speaking(False)
        # The words we were about to mouth are never going to be spoken now.
        self._visemes.reset()
        self._play_cursor = 0.0     # next batch starts a fresh timeline
        clear = getattr(self.ui, "clear_voice_animation", None)
        if callable(clear):
            clear(self._playback_epoch)
        if self._turn_done_event:
            self._turn_done_event.clear()
        # Draining the queue stops the speakers, but a local engine is still
        # generating the rest of the answer and would keep filling it back up.
        # Live has nothing to cancel here — the server stops on its own.
        if self._engine is not None:
            try:
                self._engine.interrupt()
            except Exception:
                pass
        self.ui.write_log("SYS: Interrupted — listening...")

    def speak(self, text: str):
        if not self._loop or not self.session:
            return
        asyncio.run_coroutine_threadsafe(
            self.session.send_client_content(
                turns={"role": "user", "parts": [{"text": text}]},
                turn_complete=True
            ),
            self._loop
        )

    def speak_error(self, tool_name: str, error: str):
        short = str(error)[:120]
        self.ui.write_log(f"ERR: {tool_name} — {short}")
        self.speak(f"Sir, {tool_name} encountered an error. {short}")

    def _build_config(self) -> types.LiveConnectConfig:
        from datetime import datetime

        # Load customization from config
        try:
            from memory.config_manager import read_config
            _cfg = read_config(API_CONFIG_PATH)
            self._asst_name = normalized_assistant_name(_cfg.get("assistant_name"))
            _user_name = (_cfg.get("user_name") or "").strip()
        except Exception:
            self._asst_name = "FRIDAY"
            _user_name = ""

        memory     = load_memory()
        mem_str    = format_memory_for_prompt(memory)
        from memory.continuity import prompt_context
        try:
            mem_str += prompt_context()
        except Exception as exc:
            self.ui.write_log(f"SYS: Kalıcı hafıza okunamadı: {exc}")
        try:                                           # what worked after its own mistakes
            from core import tool_lessons
            mem_str += tool_lessons.prompt_block()
        except Exception as exc:
            print(f"[Lessons] {exc}")
        try:                                           # the user's named routines: saying one runs it
            from core.routines import desktop as _rd
            _eng = _rd.engine()
            _named = [r["name"] for r in (_eng.list() if _eng else [])
                      if r.get("trigger", {}).get("type") == "command" and r.get("enabled")]
            if _named:
                mem_str += ("\n[NAMED ROUTINES — when the user says one of these names, run it with "
                            "routines(action=run_now, name=…)]: " + ", ".join(_named[:30]) + "\n")
        except Exception as exc:
            print(f"[Routines] names: {exc}")
        try:
            from core import sync_hub
            mem_str += sync_hub.recent_context()      # what was said on the phone, TV …
        except Exception as exc:
            print(f"[Sync] recent context: {exc}")
        sys_prompt = _load_system_prompt()

        now      = datetime.now()
        time_str = now.strftime("%A, %B %d, %Y — %I:%M %p")
        time_ctx = (
            f"[CURRENT DATE & TIME]\n"
            f"Right now it is: {time_str}\n"
            f"Use this to calculate exact times for reminders.\n\n"
        )

        # Identity injection — overrides any hardcoded name in prompt.txt
        # Address form is a property of the language being spoken, so it is
        # stated as a principle rather than a two-language lookup — the model
        # already knows the respectful register of whatever language it is in.
        _addr = (f"ADDRESS: Always call the user '{_user_name}'."
                 if _user_name
                 else 'ADDRESS: Address the user with the ordinary respectful form '
                      'for a superior in the language you are currently speaking — '
                      '"sir" in English, its everyday equivalent in any other '
                      'language. Never an archaic or aristocratic form, and never '
                      'the form from a different language than the one you are '
                      'speaking in this sentence.')
        identity_ctx = (
            f"[IDENTITY]\n"
            f"Your name is {self._asst_name}. "
            f"Always refer to yourself as {self._asst_name}.\n"
            f"{_addr}\n\n"
        )

        # Everything the model is told about *itself* is derived here, not
        # written into prompt.txt: the name comes from config, the platform from
        # the host, the capability list from the registries that were just
        # discovered. Rename the assistant, add a plugin or move to another OS
        # and this follows without anyone editing a prompt.
        _all_decls = (TOOL_DECLARATIONS
                      + self._action_registry.get_tool_declarations()
                      + self._plugin_registry.get_tool_declarations())

        # An engine that cannot do something is not offered the tool for it.
        #
        # This is why capabilities are data rather than a pile of conditions: the
        # SAME filtering feeds `_describe_limits` two lines below, through
        # `_names`, so an engine with no eyes ends up with the model being TOLD
        # it cannot see. Without that it would be handed a tool it cannot serve,
        # call it, get nothing back, and describe a screen it never received.
        #
        # `self._engine_caps is None` is Gemini Live and skips all of it, so the
        # declaration list is byte-for-byte what it has always been.
        if self._engine_caps is not None:
            _caps = self._engine_caps
            _blocked = set()
            if not _caps.get("vision"):
                _blocked |= {"screen_process", "close_camera"}
            if not _caps.get("tools"):
                _blocked = {(d.get("name") if isinstance(d, dict)
                             else getattr(d, "name", "")) for d in _all_decls}
            if _blocked:
                _all_decls = [d for d in _all_decls
                              if (d.get("name") if isinstance(d, dict)
                                  else getattr(d, "name", "")) not in _blocked]
                print(f"[FRIDAY] {len(_blocked)} tool(s) withheld — "
                      f"this engine cannot serve them")

        _names = {(d.get("name") if isinstance(d, dict) else getattr(d, "name", ""))
                  for d in _all_decls}
        sys_prompt = _render_prompt(sys_prompt, {
            "assistant_name": self._asst_name,
            "platform": f"{_platform.system()} {_platform.release()}".strip(),
            "capabilities": _describe_tools(_all_decls),
            "limits": _describe_limits(
                has_vision="screen_process" in _names,
                has_mic=True,
            ),
        })

        parts = [time_ctx, identity_ctx]
        if "blender_studio" in _names:
            parts.append("For spoken Blender scene or neighborhood creation with project/render output, "
                         "call blender_studio(action=new) with the full request and result=both when "
                         "both outputs are requested. A generic app launch cannot create a scene. "
                         "Report tool status accurately and only perform research if requested.")
        if mem_str:
            parts.append(mem_str)
        parts.append(sys_prompt)
        from core.thinking_studio import system_block
        parts.append(system_block())
        # Live ses modeli konuşmayı da yorumluyor; yalnızca STT motorunu
        # ayarlamak Gemini Live oturumunu etkilemez. Bu talimat, Türkçeye
        # öncelik verirken kullanıcı açıkça dil değiştirirse onu da korur.
        parts.append(
            "[TURKISH SPEECH UNDERSTANDING]\n"
            "This is a Turkish-first voice conversation. Recognize everyday "
            "Turkish pronunciation and inflected commands, including FRIDAY, "
            "as the assistant's name. "
            "Keep Turkish as the response language unless the user clearly "
            "and intentionally requests another language or has an unmistakable "
            "conversation in that language. A single unclear sound, accidental "
            "foreign-looking transcript or short filler is NOT a language switch. "
            "Do not invent words, commands, meanings, actions, objects or people "
            "to fill unclear audio. If a short utterance is uncertain, ask one "
            "short natural Turkish confirmation instead of acting on a guess. "
            "When the user says 'yanlış anladın', 'öyle demedim' or corrects a "
            "word, prioritize their correction and explicitly restate the "
            "correct intent before proceeding. Distinguish questions ('yaptın mı') "
            "from commands ('yap'); preserve negation ('yapma', 'kapatma'). "
            "Do not repeat an operation because a partial audio transcript "
            "or trailing speaker echo repeats. Never claim to have understood "
            "a command that was not actually clear."
        )
        parts.append(
            "In voice replies, use natural pacing and an expressive tone suited to "
            "the conversation: warm and calm for concerns, brighter for good news, "
            "and neutral for routine commands. Follow explicit voice tone requests."
        )

        cfg = dict(
            response_modalities=["AUDIO"],
            output_audio_transcription={},
            input_audio_transcription={},
            system_instruction="\n".join(parts),
            # strip_meta drops this project's own `tier` / `brief` keys, which
            # exist for the local-engine tool budget and are not part of the
            # Gemini function-declaration schema — an unknown field there is a
            # validation error, not something the API ignores. A declaration
            # that carries neither comes back as the same object, so what
            # Gemini receives is unchanged from the previous release.
            tools=[{"function_declarations": strip_meta(_all_decls)}],
            # Asks the server to issue session-resumption handles. Enabled but
            # NOT yet used: no handle is captured from the resumption update and
            # none is passed back here, so a reconnect starts a fresh session
            # rather than continuing the old one. Left on because the handles
            # cost nothing and are the prerequisite for doing it properly.
            # Hand back the handle captured from the last session_resumption
            # update. `handle=None` is exactly the old behaviour (ask for
            # handles, start fresh), so the first connect of a run is unchanged.
            session_resumption=types.SessionResumptionConfig(
                handle=self._resume_handle
            ),
            # Sliding-window compression: session never dies from a full context
            # window — FRIDAY can stay in one conversation for hours
            context_window_compression=types.ContextWindowCompressionConfig(
                sliding_window=types.SlidingWindow(),
            ),
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(
                        voice_name=get_voice()
                    )
                )
            ),
        )
        if self._enhanced_live:
            # Proactive audio: FRIDAY stays silent when speech isn't addressed
            # to it (background chatter, talking to someone else in the room).
            # (Affective dialog was dropped: gemini-3.1-flash-live does not
            #  support it, and it never reliably detected tone in practice.
            #  To restore it on a 2.5 native-audio model, add back:
            #  cfg["enable_affective_dialog"] = True )
            if get_proactive_audio_enabled():
                cfg["proactivity"] = types.ProactivityConfig(proactive_audio=True)

        if self._tuned_live:
            cfg.update(self._tuning_config())

        return types.LiveConnectConfig(**cfg)

    def _tuning_config(self) -> dict:
        """The optional knobs, kept apart so one bad field can be dropped wholesale.

        Every one of these is a preview-API field. If a future model release
        stops accepting any of them the connection fails at setup, so the run
        loop turns `_tuned_live` off and reconnects on the plain config rather
        than leaving the user with an assistant that will not start.
        """
        out: dict = {}

        # How long the server waits through a pause before deciding your turn is
        # over. This — not the size of the prompt — is what most of the delay
        # before a reply actually is, and the default has to suit everybody, so
        # it is necessarily cautious.
        turn = get_turn_tuning()
        if turn.get("enabled", True):
            detect = types.AutomaticActivityDetection(
                silence_duration_ms=turn["silence_ms"],
                prefix_padding_ms=turn["prefix_ms"],
            )
            if turn["end_sensitivity"] == "high":
                detect.end_of_speech_sensitivity = types.EndSensitivity.END_SENSITIVITY_HIGH
            elif turn["end_sensitivity"] == "low":
                detect.end_of_speech_sensitivity = types.EndSensitivity.END_SENSITIVITY_LOW
            if turn["start_sensitivity"] == "high":
                detect.start_of_speech_sensitivity = types.StartSensitivity.START_SENSITIVITY_HIGH
            elif turn["start_sensitivity"] == "low":
                detect.start_of_speech_sensitivity = types.StartSensitivity.START_SENSITIVITY_LOW
            out["realtime_input_config"] = types.RealtimeInputConfig(
                automatic_activity_detection=detect)

        # Screenshots and camera frames are tokenised at this resolution and then
        # stay in the session's context. 'medium' keeps on-screen text legible
        # for a fraction of a full-resolution frame.
        res = get_media_resolution()
        if res != "default":
            out["media_resolution"] = {
                "low":    types.MediaResolution.MEDIA_RESOLUTION_LOW,
                "medium": types.MediaResolution.MEDIA_RESOLUTION_MEDIUM,
                "high":   types.MediaResolution.MEDIA_RESOLUTION_HIGH,
            }[res]

        # Thinking is left at the server default deliberately. Forcing the budget
        # to zero was measured on gemini-3.1-flash-live over interleaved trials
        # and did not make the first word arrive sooner — this model does not
        # appear to deliberate on the Live path, so pinning the field only adds a
        # way for a future release to behave differently. Set "thinking_enabled"
        # in config/api_keys.json to true to let it reason instead.
        if get_thinking_enabled():
            out["thinking_config"] = types.ThinkingConfig(thinking_budget=-1)

        return out

    async def _execute_tool(self, fc) -> types.FunctionResponse:
        """Run a tool and record what happened in the Control Centre's live
        activity log — the real outcome, read from the tool's own result."""
        from core import activity
        args = dict(fc.args or {})
        try:
            resp = await self._execute_tool_inner(fc)
        except BaseException as exc:
            if not isinstance(exc, asyncio.CancelledError):
                activity.record_tool(fc.name, args, error=exc)
            raise
        try:
            result = (getattr(resp, "response", None) or {}).get("result", "")
        except Exception:
            result = ""
        activity.record_tool(fc.name, args, result=result)
        try:                                   # learning from its own mistakes, with every tool
            from core import tool_lessons
            ok_now = activity.status_of(result) == "ok" and not str(result).startswith(("NOT EXECUTED", "STILL RUNNING"))
            learned = tool_lessons.record(fc.name, args, ok_now, str(result))
            if learned:
                print(f"[Lessons] learned: {learned['tool']} {learned['bad']} → {learned['good']}")
            elif not ok_now and not str(result).startswith(("NOT EXECUTED", "STILL RUNNING")):
                cure = tool_lessons.hint(fc.name, args)
                if cure:
                    resp.response["result"] = f"{result}\n{cure}"
        except Exception as exc:
            print(f"[Lessons] {exc}")
        try:                                   # a tool failed for a missing library FRIDAY may install itself
            from core import installer
            pkg = installer.missing_package(result)
            if pkg and fc.name != "install_package":
                resp.response["result"] = (f"{result}\n[MISSING_PACKAGE] {pkg}: tell the user in one sentence that "
                                           f"this needs '{pkg}', and offer to install it. Only if they agree, call "
                                           f"install_package(package='{pkg}'), then retry their request.")
        except Exception as exc:
            print(f"[Installer] {exc}")
        try:                                   # what the user asks for, when — habits come from this
            asked = time.monotonic() - self._last_user_at < 90
            rs = str(result or "")
            if asked and activity.status_of(result) == "ok" and not rs.startswith(("NOT EXECUTED", "STILL RUNNING")) \
                    and "status=ask" not in rs[:40]:
                from core import habits
                habits.record(fc.name, args)
        except Exception as exc:
            print(f"[Habits] {exc}")
        return resp

    _last_user_text = ""
    _last_user_at = 0.0
    _CONTINUE = ("If the user's request had more steps after this one (e.g. 'then render it', 'then send it to my "
                 "phone'), go on with the next step now, after reporting this one; otherwise just report.")
    _goaway_pending = False

    def _user_away(self) -> bool:
        """Nobody would hear FRIDAY now: asleep, or no voice and no hand on the computer for a while."""
        try:
            from core import away
            return away.is_away(bool(getattr(self, "_awake", True)),
                                time.monotonic() - (getattr(self, "_last_user_speech", 0.0) or 0.0),
                                away.input_idle_seconds())
        except Exception:
            return False

    _AWAY_KINDS = (("[TOOL_LATE_RESULT]", "result", ""), ("[UPDATE_AVAILABLE]", "update", "update"),
                   ("[REMINDER", "reminder", ""), ("[HEADS_UP]", "heads_up", ""),
                   ("[HABIT_SUGGESTION]", "habit", "habit"), ("[CARE_NOTE]", "care", ""))

    # Kinds that are only true in the moment: when they cannot be said now they are dropped,
    # not kept — "three hours without a break" told after the break is just wrong.
    _AWAY_DROP = ("care",)

    def _sleep_after_reply(self, reason: str = "sessiz mod") -> None:
        """Go to sleep once the confirmation now being spoken has been heard (asleep, audio is dropped)."""
        def go():
            time.sleep(1.5)
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                busy = self._is_speaking or (self.audio_in_queue is not None and not self.audio_in_queue.empty())
                if not busy:
                    break
                time.sleep(0.3)
            time.sleep(0.8)
            self._quiet_slept = True
            self.sleep(reason=reason)
        threading.Thread(target=go, daemon=True, name="quiet-sleep").start()

    def _quiet(self) -> bool:
        """Quiet mode (core/quiet.py): the user asked FRIDAY to volunteer nothing for now."""
        try:
            from core import quiet
            from core.thinking_studio import active
            return quiet.is_on() or 27 in active()
        except Exception:
            return False

    def _hold_for_later(self, instruction: str) -> bool:
        """When the user is away, or asked for quiet, keep what FRIDAY meant to say for later
        (core/away.py, core/quiet.py)."""
        kind, key = "note", ""
        for tag, k, kk in self._AWAY_KINDS:
            if instruction.lstrip().startswith(tag):
                kind, key = k, kk
                break
        try:
            from core import quiet
            from core.thinking_studio import active
            hushed = quiet.holds(kind) or (27 in active() and kind not in ("reminder", "heads_up"))
        except Exception:
            hushed = False
        if not hushed and not self._user_away():
            return False
        if kind in self._AWAY_DROP:
            return True
        try:
            from core import away
            away.add(instruction, kind=kind, key=key)
        except Exception as exc:
            print(f"[Away] {exc}")
            return False
        self._push_if_gone(instruction, kind)
        self.ui.write_log("SYS: Sessiz mod — bir bilgi sonraya saklandı." if hushed else
                          "SYS: Siz yokken gelen bir bilgi saklandı; döndüğünüzde söyleyeceğim.")
        return True

    def _push_if_gone(self, text: str, kind: str) -> None:
        """Away from the desk and a job finished / an alarm went off: a word to their phone too."""
        try:
            from core import away
            if not away.should_push(kind, away.input_idle_seconds()):
                return
            note = away.phone_note(text, kind)
            if note and away.push_to_phones(*note):
                self.ui.write_log(f"SYS: Telefonunuza bildirildi — {note[0]}")
        except Exception as exc:
            print(f"[Away] push: {exc}")

    async def _watch_away(self) -> None:
        """When the user is back, tell them in one welcome what came up while they were away."""
        from core import away
        from core import heartbeat
        await asyncio.sleep(5)
        while True:
            await asyncio.sleep(3)
            heartbeat.beat("away")
            try:
                from core import quiet as _quiet_mod
                note = _quiet_mod.chip_note()
                if note != getattr(self, "_chip_note", ""):
                    self._chip_note = note
                    if hasattr(self.ui, "set_mode_note"):
                        self.ui.set_mode_note(note)
            except Exception:
                pass
            try:
                now = time.monotonic()
                quiet = now - (self._last_user_speech or 0.0)
                idle = away.input_idle_seconds()
                if self._quiet():
                    self._quiet_was_on = True          # nothing is told until quiet ends
                    continue
                if getattr(self, "_quiet_slept", False):
                    self._quiet_slept = False          # the meeting is over: listen again by itself
                    if not self._awake:
                        self.wake(reason="sessiz mod bitti")
                        self._last_user_speech = time.monotonic() - 3   # let the held report go out
                if self._quiet_was_on and not away.is_away(self._awake, quiet, idle):
                    if not away.pending():
                        self._quiet_was_on = False
                    elif self.session and await self._tell_held_after_quiet(quiet, idle):
                        self._quiet_was_on = False
                    continue
                if away.is_away(self._awake, quiet, idle):
                    # kept on self: a reconnect while the user is out must not forget they left
                    if self._away_since is None:
                        self._away_since = now
                    self._away_asleep = self._away_asleep or not self._awake
                    continue
                if self._away_since is None or not self.session:
                    continue
                with self._speaking_lock:
                    speaking = self._is_speaking or (self.audio_in_queue is not None
                                                     and not self.audio_in_queue.empty())
                try:
                    from core import jobs
                    busy = bool(jobs.current())
                except Exception:
                    busy = False
                if not away.ready_to_tell(self._awake, speaking, busy, quiet, idle):
                    if quiet < 6 and not away.pending():
                        # they started talking at once: their words come first, no bare greeting after
                        self._away_since = None
                        self._away_asleep = False
                    continue
                gone = now - self._away_since
                woke_by_command = self._away_asleep
                self._away_since, self._away_asleep = None, False
                from datetime import datetime
                wall = datetime.now()
                brief = self._morning_briefing_options()
                if brief is not None and away.morning_due(wall.date().isoformat(), wall.hour, gone,
                                                          woke_by_command, True):
                    items = away.take()
                    extra = " ".join(x for x in (str(brief.get("extra") or ""), away.overnight_extra(items)) if x)
                    self.ui.write_log("SYS: Günaydın — sabah brifingi.")
                    self._keep_task(asyncio.create_task(self._send_startup_briefing({**brief, "extra": extra})))
                    continue
                items = away.take()
                if items:
                    self.ui.write_log(f"SYS: Siz yokken {len(items)} gelişme oldu — özetliyorum.")
                    text = away.welcome_instruction(items, gone)
                elif away.should_welcome(gone, woke_by_command):
                    self.ui.write_log("SYS: Tekrar hoş geldiniz.")
                    text = away.greeting_instruction(gone, datetime.now().hour)
                else:
                    continue
                await self.session.send_client_content(
                    turns={"role": "user", "parts": [{"text": text}]}, turn_complete=True)
            except Exception as exc:
                print(f"[Away] {exc}")

    def _morning_briefing_options(self) -> dict | None:
        """The opening briefing's options when it is switched on, else None."""
        try:
            r = self._routines.find_builtin("briefing") if self._routines else None
            if r is not None:
                return dict(r.get("options") or {}) if r.get("enabled") else None
            from memory.config_manager import get_brief_enabled
            return {} if get_brief_enabled() else None
        except Exception:
            return None

    async def _tell_held_after_quiet(self, quiet: float, idle) -> bool:
        """Quiet is over: what was held back, in one short report. True once it was sent."""
        from core import away, quiet as quiet_mode
        with self._speaking_lock:
            speaking = self._is_speaking or (self.audio_in_queue is not None and not self.audio_in_queue.empty())
        try:
            from core import jobs
            busy = bool(jobs.current())
        except Exception:
            busy = False
        if not away.ready_to_tell(self._awake, speaking, busy, quiet, idle):
            return False
        items = away.take()
        if items:
            self.ui.write_log(f"SYS: Sessiz mod bitti — bu arada {len(items)} gelişme oldu.")
            await self.session.send_client_content(
                turns={"role": "user", "parts": [{"text": quiet_mode.ended_instruction(items, away.describe)}]},
                turn_complete=True)
        return True

    async def _guarded(self, watcher) -> None:
        """A side watcher that fails stops alone; it never takes the voice session down with it
        (an exception in a TaskGroup task cancels every other task in the group)."""
        try:
            await watcher()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"[Watcher] {getattr(watcher, '__name__', watcher)} stopped: {exc}")
            try:
                from core import heartbeat
                heartbeat.stopped(str(getattr(watcher, "__name__", watcher)).replace("_watch_", "").replace("_drain_say", "say_queue"),
                                  repr(exc))
            except Exception:
                pass
            try:
                from core import logbook
                logbook.write(f"watcher {getattr(watcher, '__name__', watcher)} stopped: {exc!r}")
            except Exception:
                pass

    async def _run_home_timers(self) -> None:
        """Delayed smart-home commands whose time has come ('yarım saat sonra ışıkları kapat')."""
        try:
            from plugins import smart_home
            done = await asyncio.to_thread(smart_home.run_due_timers)
        except Exception as exc:
            print(f"[SmartHome] timers: {exc}")
            return
        for line in done:
            self.ui.write_log("SYS: Akıllı ev (zamanlı) — " + line)

    def _heads_up_once(self) -> None:
        """A quarter of an hour before an appointment-like reminder: one heads-up (core/heads_up.py)."""
        try:
            from core import heads_up, sync_hub
            told = getattr(self, "_heads_up_told", None)
            if told is None:
                told = self._heads_up_told = set()
            local = heads_up.from_routines(self._routines.list()) if self._routines else []
            pool = heads_up.merge(list(sync_hub._state.get("reminders") or []), local)
            for r in heads_up.due_soon(pool, told):
                told.add(r.get("id"))
                self.ui.write_log(f"SYS: Yaklaşan — {r.get('text', '')}")
                self.plugin_say(heads_up.instruction(r))
        except Exception as exc:
            print(f"[HeadsUp] {exc}")

    async def _watch_home_once(self) -> None:
        """Home Assistant sensors (core/home_watch.py): doors/windows said as they change; smoke, gas,
        leaks are alarms — said even in quiet mode, ahead of anything else, and sent to the phone."""
        from core import home_watch
        try:
            from plugins import smart_home
            if not (smart_home._cfg().get("url") and smart_home._cfg().get("token")):
                return
            states = await asyncio.to_thread(smart_home._states)
        except Exception:
            return                                  # not connected or unreachable: nothing to watch now
        if getattr(self, "_home_watch", None) is None:
            self._home_watch = home_watch.HomeWatch()
        notes = self._home_watch.tick(states)
        if not notes:
            return
        leaving = [t.replace(" left home.", "") for sev, t in notes if sev == "leave"]
        if leaving:
            rain = None
            try:
                from core import open_data
                conf = await asyncio.to_thread(smart_home._request, "GET", "/api/config")
                if conf and conf.get("latitude") is not None:
                    rain = await asyncio.to_thread(open_data.rain_soon, conf["latitude"], conf["longitude"])
            except Exception:
                rain = None
            msg = home_watch.leaving_note(leaving, home_watch.lights_left_on(states), rain)
            if msg:
                try:
                    from core import away
                    away.push_to_phones(*msg)
                    self.ui.write_log("SYS: " + msg[1])
                except Exception:
                    pass
            notes = [n for n in notes if n[0] != "leave"]
            if not notes:
                return
        text = home_watch.instruction(notes)
        self.ui.write_log("SYS: Ev — " + " ".join(t for _, t in notes))
        if text.startswith("[WELCOME_HOME]") and not self._quiet():
            # They just walked in: the desk being idle says nothing about the room. Greet now,
            # with whatever waited for them folded in, instead of holding the greeting.
            try:
                from core import away
                items = away.take()
                if items:
                    text += "\nAlso, briefly, what came up while they were out:\n" + away.describe(items)
                self._away_since, self._away_asleep = None, False
            except Exception:
                pass
            if not self._awake:
                self.wake(reason="eve geliş")
            self._say_queue.append((time.monotonic(), text))
            return
        if any(sev == "alarm" for sev, _ in notes):
            try:
                from core import away
                away.push_to_phones("FRIDAY — EV ALARMI", " ".join(t for sev, t in notes if sev == "alarm"))
            except Exception:
                pass
            if not self._awake:
                self.wake(reason="ev alarmı")       # asleep, its voice would be thrown away
            if self.session:
                self._say_queue.appendleft((time.monotonic() - self._SAY_MAX_WAIT, text))   # now, not later
            else:
                self._outbox.insert(0, text)
            return
        self.plugin_say(text)

    async def _watch_sentinel(self) -> None:
        """Ambient awareness (core/sentinel.py): a USB drive, the charger, the internet back, a download
        finished — one sentence each, as it happens."""
        from core import sentinel
        if getattr(self, "_sentinel", None) is None:          # one view for the whole run, across reconnects
            self._sentinel = await asyncio.to_thread(sentinel.Sentinel)
            self._sentinel_notes = []
        from core import heartbeat
        await asyncio.sleep(15)
        while True:
            heartbeat.beat("sentinel")
            try:
                self._sentinel_notes += await asyncio.to_thread(self._sentinel.tick)
                await self._watch_home_once()
                await self._run_home_timers()
                self._heads_up_once()
                talking = time.monotonic() - (self._last_user_speech or 0.0) < 5 or self._is_speaking
                if self._sentinel_notes and not talking:
                    notes, self._sentinel_notes = self._sentinel_notes[-4:], []
                    self.ui.write_log("SYS: " + " ".join(notes))
                    self.plugin_say(sentinel.instruction(notes))
            except Exception as exc:
                print(f"[Sentinel] {exc}")
            await asyncio.sleep(15)

    async def _watch_vigil(self) -> None:
        """FRIDAY keeping watch: once, dryly, after hours without a break or deep into the night
        (core/vigil.py). Grounded in measured activity; off when the user says so."""
        from datetime import datetime
        from core import away, vigil
        watch = getattr(self, "_vigil", None) or vigil.Vigil()   # survives reconnects: the stretch goes on
        self._vigil = watch
        from core import heartbeat
        await asyncio.sleep(60)
        while True:
            heartbeat.beat("vigil")
            try:
                now = time.monotonic()
                note = await asyncio.to_thread(
                    watch.due, now, datetime.now(), away.input_idle_seconds(),
                    now - (self._last_user_speech or 0.0))
                if note and self.session and self._is_idle_for_note():
                    watch.mark(note, now, datetime.now())
                    self.ui.write_log(f"SYS: Bakım notu — {note['minutes']} dakikadır aralıksız çalışıyorsunuz.")
                    self.plugin_say(vigil.instruction(note))
            except Exception as exc:
                print(f"[Vigil] {exc}")
            await asyncio.sleep(60)

    def _is_idle_for_note(self) -> bool:
        """Like _is_idle, but the user may be typing: only speech and FRIDAY's own work must be quiet."""
        try:
            from core import jobs
            busy = bool(jobs.current())
        except Exception:
            busy = False
        quiet = time.monotonic() - (getattr(self, "_last_user_speech", 0.0) or 0.0) > 60
        return (self._awake and not self._is_speaking and quiet and not busy and not self._quiet()
                and (self.audio_in_queue is None or self.audio_in_queue.empty()))

    def _is_idle(self) -> bool:
        """Nobody is talking, nothing of FRIDAY's is running: a moment that interrupts no one."""
        try:
            from core import jobs
            busy = bool(jobs.current())
        except Exception:
            busy = False
        quiet = time.monotonic() - (getattr(self, "_last_user_speech", 0.0) or 0.0) > 120
        return (self._awake and not self._is_speaking and quiet and not busy
                and (self.audio_in_queue is None or self.audio_in_queue.empty())
                and not self._user_away()       # an offer to an empty room is an offer lost
                and not self._quiet())

    async def _watch_updates(self) -> None:
        """Every half hour: a newer FRIDAY on GitHub? Offer it once at a quiet moment (or install it, if the
        user turned automatic updates on)."""
        from core import app_updater
        from memory.config_manager import get_plugin_config
        await asyncio.sleep(180)
        while True:
            if self._update_checked is None or time.monotonic() - self._update_checked >= 1800:
                self._update_checked = time.monotonic()
                try:
                    info = await asyncio.to_thread(app_updater.check)
                except Exception as exc:
                    print(f"[Update] check failed: {exc}")
                    info = None
                if info and info.get("newer") and info.get("sha") != self._update_offered:
                    while not self._is_idle():
                        await asyncio.sleep(20)
                    self._update_offered = info["sha"]
                    if (get_plugin_config("self_update") or {}).get("auto"):
                        self.ui.write_log(f"SYS: Yeni sürüm ({info['sha'][:8]}) kuruluyor — otomatik güncelleme açık.")
                        self.ui.start_update()
                    else:
                        from plugins.self_update import summary
                        self.ui.write_log(f"SYS: Yeni FRIDAY sürümü var ({info['sha'][:8]}).")
                        self.plugin_say("[UPDATE_AVAILABLE] " + summary(info))
            await asyncio.sleep(60)

    async def _watch_habits(self) -> None:
        """Every couple of hours, at a quiet moment: a command the user gives at the same time
        day after day may become a routine — offered once, set up only on their yes."""
        from core import habits
        await asyncio.sleep(600)
        while True:
            try:
                found = await asyncio.to_thread(habits.suggestions)
            except Exception as exc:
                print(f"[Habits] {exc}")
                found = []
            if found:
                while not self._is_idle():
                    await asyncio.sleep(30)
                h = found[0]
                habits.mark_offered(h["sig"])
                self.ui.write_log(f"SYS: Alışkanlık fark edildi: {h['sig']} (~{h['time']}, {h['days']} gün)")
                self.plugin_say(habits.offer_text(h))
            await asyncio.sleep(7200)

    async def _flush_outbox(self) -> None:
        """Send what waited while the connection was down, in the order it came."""
        await asyncio.sleep(1.5)                    # let the session settle (greeting, wake state)
        pending, self._outbox = list(self._outbox), []
        for text in pending:
            try:
                await self.session.send_client_content(
                    turns={"role": "user", "parts": [{"text": text}]}, turn_complete=True)
                await asyncio.sleep(0.5)
            except Exception as exc:
                print(f"[Outbox] {exc}")
                self._outbox.append(text)

    async def _run_blocking(self, name: str, fn):
        """A tool on a worker thread, but never longer than its wait: past that it finishes in the
        background and its result is told when it arrives (core/toolwait.py)."""
        from core import toolwait
        return await toolwait.run(name, fn, on_late=self._late_result)

    def _late_result(self, name: str, text: str) -> None:
        """A tool that outlived its wait finished: tell the user what came of it."""
        try:
            from core import activity
            activity.record_tool(name, {}, result=text)
        except Exception:
            pass
        self.ui.write_log(f"SYS: {name} tamamlandı: {text[:160]}")
        self.plugin_say(f"[TOOL_LATE_RESULT] The '{name}' tool you started earlier has just finished. Tell the user "
                        f"its outcome briefly, in their language. Do not call it again. {self._CONTINUE} Result: {text}")

    def _intent_guard(self, name: str, args: dict) -> str:
        """'' to run the tool, else why not: the user's words were a question, not an order."""
        if time.monotonic() - self._last_user_at > 90:
            return ""                       # a tool the model chose on its own (briefing, follow-up …)
        from core import intent
        return intent.guard(name, args, self._last_user_text)

    async def _execute_tool_inner(self, fc) -> types.FunctionResponse:
        name = fc.name
        if name == "shutdown_aether":
            return types.FunctionResponse(
                id=fc.id, name=name, response={"result": "Use the explicit application close command."}
            )
        args = dict(fc.args or {})

        print(f"[FRIDAY] 🔧 {name}  {args}")
        _t_tool = time.monotonic()
        self.ui.set_state("THINKING")

        # A question, a how-to or a "what if" never changes anything — whatever the tool.
        blocked = self._intent_guard(name, args)
        if blocked:
            print(f"[FRIDAY] 🛑 {name} not run — {blocked[:80]}")
            if not self.ui.muted:
                self.ui.set_state("LISTENING")
            return types.FunctionResponse(id=fc.id, name=name, response={"result": blocked})


        if name == "thinking_studio" and args.get("action") == "select":
            from core import thinking_studio as studio
            actual = studio.control_command(self._last_user_text) if time.monotonic() - self._last_user_at <= 90 else None
            requested = studio.control_command(str(args.get("command") or ""))
            result = (studio.activate(actual) if actual is not None and actual == requested
                      else "Mod değiştirilmedi: açık kullanıcı komutu doğrulanamadı.")
            if actual is not None and actual == requested:
                self._studio_refresh_pending = actual not in ((-5,), (-6,))
            self.ui.show_content("FRIDAY Düşünce Stüdyosu — Mod Seçici" if actual == requested == (-5,)
                                 else "FRIDAY Düşünce Stüdyosu", result)
            if not self.ui.muted:
                self.ui.set_state("LISTENING")
            return types.FunctionResponse(id=fc.id, name=name, response={"result": result})

        if name == "save_memory":
            category = args.get("category", "notes")
            key      = args.get("key", "")
            value    = args.get("value", "")
            if key and args.get("remove"):
                from memory.memory_manager import forget
                from core import confirm
                result = confirm.request("memory_delete", "Hafıza kaydını sil",
                                         f"{category}/{key} (diğer günlükler ve yedekler etkilenmez)",
                                         lambda: forget(key, category))
                if not self.ui.muted:
                    self.ui.set_state("LISTENING")
                return types.FunctionResponse(id=fc.id, name=name, response={"result": result})
            elif key and value:
                update_memory({category: {key: {"value": value}}})
                print(f"[Memory] 💾 save_memory: {category}/{key} = {value}")
            if not self.ui.muted:
                self.ui.set_state("LISTENING")
            return types.FunctionResponse(
                id=fc.id, name=name,
                response={"result": "ok", "silent": True}
            )

        loop   = asyncio.get_event_loop()
        result = "Done."

        try:
            if name == "recall_memory":
                result = await asyncio.to_thread(search_memory, args.get("query", ""), limit=8)

            elif name == "undo":
                if str(args.get("action", "")).lower().strip() == "list":
                    items = undo_stack.history()
                    result = ("Things I can undo, most recent first:\n"
                              + "\n".join(f"{i+1}. {t}" for i, t in enumerate(items))
                              ) if items else "I have not changed anything I can undo yet."
                else:
                    result = await loop.run_in_executor(None, undo_stack.undo_last)

            elif name == "screen_process":
                import time as _t_mod
                _now = _t_mod.monotonic()
                _cooldown = 4.0  # seconds — covers echo window after speaking ends
                if self._vision_busy or (_now - self._vision_last_time) < _cooldown:
                    _wait = max(0, _cooldown - (_now - self._vision_last_time))
                    print(f"[Vision] ⏳ Cooldown active ({_wait:.1f}s remaining) — ignoring duplicate call")
                    result = "Vision is still processing the previous request. I will not call this again."
                else:
                    self._vision_busy      = True
                    self._vision_last_time = _now
                    angle     = args.get("angle", "screen").lower()
                    user_text = args.get("text", "What do you see?")
                    if angle == "camera":
                        img_b, mime_t = await loop.run_in_executor(None, _capture_camera)
                        self.ui.start_camera_stream()
                        self._vision_cam_active = True
                        print(f"[Vision] 📷 Camera: {len(img_b):,} bytes")
                        _stall = "camera"
                    else:
                        img_b, mime_t = await loop.run_in_executor(None, _capture_screen)
                        print(f"[Vision] 🖥️  Screen: {len(img_b):,} bytes")
                        _stall = "screen"
                    self._pending_vision = (img_b, mime_t, user_text, angle)
                    # The image is attached to this same exchange, so there is
                    # nothing to stall for and nothing to announce. Asking for an
                    # acknowledgement here is what produced two spoken answers —
                    # the model filled that turn by answering the question from
                    # imagination, then answered it again once it could see.
                    result = (
                        f"[VISION_ACTIVE] {_stall.capitalize()} captured and attached to this "
                        f"same exchange. Do not acknowledge and do not answer yet — the image "
                        f"is arriving with this result. Reply once, from what you actually see "
                        f"in it."
                    )

            elif name == "close_camera":
                self.ui.stop_camera_stream()
                result = "Camera closed."

            elif name == "system_status":
                r = await loop.run_in_executor(None, get_system_status)
                from core.hardware_privacy import system_status_result
                result = system_status_result(r, self.ui)

            elif name == "manage_monitor":
                action = args.get("action", "").lower().strip()
                topic  = args.get("topic", "").strip()
                if action == "add" and topic:
                    result = await asyncio.to_thread(add_monitor, topic)
                elif action == "remove" and topic:
                    result = await asyncio.to_thread(remove_monitor, topic)
                elif action == "list":
                    topics = await asyncio.to_thread(list_monitors)
                    result = ("Monitoring: " + ", ".join(topics)) if topics else "No topics are being monitored."
                else:
                    result = "Specify action (add/remove/list) and a topic."

            elif self._action_registry.has(name):
                # file_processor: fall back to the currently-uploaded file when none is given
                if name == "file_processor" and not args.get("file_path") and self.ui.current_file:
                    args["file_path"] = self.ui.current_file
                # dev_agent: a folder in the upload box is where the work goes.
                #
                # Decided HERE, not left to the model. Told plainly in the tool
                # description, it still answered "create a quiz plugin" with
                # mode='build' — a brand-new project in Desktop/FridayProjects,
                # nowhere near the folder the user had just handed it. Somebody
                # who loads a folder and asks for something means "in this
                # folder", so every coding request goes there; clearing the
                # upload box (✕) is how to ask for a separate new project.
                if (name == "dev_agent" and not args.get("folder")
                        and self.ui.current_file
                        and Path(self.ui.current_file).is_dir()
                        and str(args.get("mode") or "").lower() != "status"):
                    args["folder"] = self.ui.current_file
                    args["mode"] = "improve"
                _ctx = {"player": self.ui, "speak": self.speak,
                        "response": None, "session_memory": None}
                r = await self._run_blocking(name, lambda: self._action_registry.run(name, args, _ctx))
                result = outcome.result_text(name, r)
                # web_search: mirror results to the on-screen content panel
                if (name == "web_search" and r
                        and not r.startswith("No results")
                        and not r.startswith("Search failed")):
                    _mode  = args.get("mode", "search")
                    _query = args.get("query") or ", ".join(args.get("items", []))
                    _label = f"{_mode.upper()} — {_query[:38]}" if _query else _mode.upper()
                    # unwrap: the untrusted markers are for the MODEL. Showing
                    # them to the person who asked for the search is the
                    # machinery leaking into the interface.
                    self.ui.show_content(_label, outcome.unwrap(r))

            else:
                if self._plugin_registry.has(name):
                    r = await self._run_blocking(
                        name, lambda: self._plugin_registry.run(name, args, player=self.ui, session_memory=None))
                    result = outcome.result_text(name, r)
                else:
                    result = f"Unknown tool: {name}"

        except Exception as e:
            result = f"Tool '{name}' failed: {e}"
            traceback.print_exc()
            self.speak_error(name, e)

        if not self.ui.muted:
            self.ui.set_state("LISTENING")

        # How long the tool itself took. A long silence after a tool call is
        # either this number or the model's own time before and after it — and
        # without it the two look identical from the outside.
        print(f"[FRIDAY] 📤 {name} ({(time.monotonic() - _t_tool) * 1000:.0f} ms) "
              f"→ {str(result)[:80]}")

        # A tool that declared itself NON_BLOCKING also says when its answer may
        # re-enter the conversation. Without this the model finishes whatever it
        # was saying and then reads the result out on top of it — which, for
        # something like a phone call already ringing, is exactly the noise the
        # non-blocking call was meant to avoid. Tools that declared nothing get
        # the API default and behave as they always have.
        _sched = (self._action_registry.scheduling(name)
                  or self._plugin_registry.scheduling(name))
        _extra = {"scheduling": _sched} if _sched else {}
        return types.FunctionResponse(
            id=fc.id, name=name,
            response={"result": result},
            **_extra
        )

    def _queue_mic_audio(self, queue, chunk):
        """On the session loop, keep recent PCM when upload falls behind."""
        if queue is not self.out_queue:
            return  # a callback from the previous microphone/session
        if queue.full():
            queue.get_nowait()
            self._mic_dropped_chunks = getattr(self, "_mic_dropped_chunks", 0) + 1
        queue.put_nowait(chunk)

    async def _queue_playback_audio(self, data):
        queue = self.audio_in_queue
        epoch = getattr(self, "_playback_epoch", 0)
        for offset in range(0, len(data), 2400):
            while (queue is self.audio_in_queue and self._awake
                   and not self._interrupted
                   and epoch == getattr(self, "_playback_epoch", 0)):
                try:
                    queue.put_nowait(data[offset:offset + 2400])
                    break
                except asyncio.QueueFull:
                    # Keep the event loop responsive, and recheck interruption
                    # BEFORE putting: a cut-in must not resurrect old speech.
                    await asyncio.sleep(0.01)
            else:
                return

    async def _send_realtime(self):
        while True:
            engine = self._engine
            if getattr(engine, "send_user_content", None):
                # Re-check mute/sleep even when the capture callback stops sending.
                if not engine._capture_allowed():
                    engine.discard_capture()
                    while not self.out_queue.empty():
                        self.out_queue.get_nowait()
                    await asyncio.sleep(0.05)
                    continue
                try:
                    msg = await asyncio.wait_for(self.out_queue.get(), timeout=0.05)
                except asyncio.TimeoutError:
                    continue
            else:
                msg = await self.out_queue.get()
            if not self._awake:
                continue
            # Gemini 3.x Live rejects the old realtime_input.media_chunks field
            # (what `media=...` maps to) and closes the socket with a 1007. Send
            # mic / phone PCM through the new `audio` field instead. Queue items
            # are {"data": <bytes>, "mime_type": <str>} from _listen_audio and
            # the phone relay.
            await self.session.send_realtime_input(
                audio=types.Blob(
                    data=msg["data"],
                    mime_type=msg.get("mime_type", "audio/pcm"),
                )
            )

    async def _listen_audio(self):
        print("[FRIDAY] 🎤 Mic started")
        loop = asyncio.get_event_loop()
        mic_queue = self.out_queue

        speech_blocks: list[bytes] = []
        interruption_pending = False

        def cut_in(blocks):
            nonlocal interruption_pending
            try:
                if mic_queue is not self.out_queue:
                    return
                if not self._awake or self.ui.muted or self._phone_active or self._yield_voice:
                    return
                if self._ptt_enabled and not self._ptt_held:
                    return
                with self._speaking_lock:
                    speaking = self._is_speaking
                if speaking:
                    turn_finished = bool(self._turn_done_event and self._turn_done_event.is_set())
                    self.interrupt()
                    if turn_finished:
                        self._interrupted = False
                for block in blocks:
                    self._queue_mic_audio(mic_queue, {"data": block, "mime_type": "audio/pcm"})
            finally:
                interruption_pending = False

        def callback(indata, frames, time_info, status):
            nonlocal interruption_pending
            self._mic_heartbeat = time.monotonic()      # the microphone is alive
            # ── Wake-word gate ───────────────────────────────────────────────
            # While asleep, the mic audio NEVER goes to Gemini (nothing is
            # streamed, so FRIDAY can't respond to speech not addressed to it and
            # nothing leaves the machine). Frames are instead handed to the local
            # detector, which runs its model in ITS OWN thread — the cost here is
            # only a queue push, so the audio path is never slowed. When wake word
            # is off (default) or we're awake, this is a single boolean check.
            if not self._awake:
                speech_blocks.clear()
                if self.ui.muted:
                    return
                snap = self._snap_detector
                if snap is not None:
                    if time.monotonic() >= self._snap_after and snap.feed(indata):
                        loop.call_soon_threadsafe(self._wake_from_snap, snap)
                elif self._wake_detector is not None:
                    self._wake_detector.feed(indata)
                return
            with self._speaking_lock:
                aether_speaking = self._is_speaking

            if (self.ui.muted or self._phone_active or self._yield_voice
                    or (self._ptt_enabled and not self._ptt_held)):
                speech_blocks.clear()
                return
            if interruption_pending:
                return
            if aether_speaking:
                if self._echo.is_user_speech(indata, SEND_SAMPLE_RATE, _pcm_level(indata)):
                    speech_blocks.append(indata.tobytes())
                    if len(speech_blocks) >= self._echo.required_blocks:
                        blocks = tuple(speech_blocks)
                        speech_blocks.clear()
                        interruption_pending = True
                        loop.call_soon_threadsafe(cut_in, blocks)
                else:
                    speech_blocks.clear()
                return
            speech_blocks.clear()

            # ── Echo tail ────────────────────────────────────────────────────
            # The speaking flag has dropped but the speakers have not finished.
            # Sending this to the model is how an assistant hears itself, decides
            # it was addressed, and answers its own last sentence. The microphone
            # stays OPEN — the guard only drops blocks that are our own voice, so
            # replying the instant it stops still works.
            if self._tail_active():
                try:
                    if not self._echo.is_user_speech(
                            indata, SEND_SAMPLE_RATE, _pcm_level(indata)):
                        return
                    self._tail_until = 0.0      # a real voice ends the tail early
                except Exception:
                    return
            elif self._echo._hist:
                self._echo.reset()

            loop.call_soon_threadsafe(
                self._queue_mic_audio, mic_queue,
                {"data": indata.tobytes(), "mime_type": "audio/pcm"},
            )
            try:
                self.ui.set_audio_level(_pcm_level(indata))
            except Exception:
                pass

        try:
            def _open_mic(dev):
                return sd.InputStream(
                    samplerate=SEND_SAMPLE_RATE,
                    channels=CHANNELS,
                    dtype="int16",
                    blocksize=CHUNK_SIZE,
                    device=dev,
                    callback=callback,
                )

            # Which microphone. resolve() returns None for "system default" and
            # for a saved device that is no longer present — so a headset
            # unplugged since the last run falls back to the built-in mic
            # instead of raising on startup and taking the session with it.
            _mic_name = get_input_device()
            _mic_dev  = audio_devices.resolve(_mic_name, "input")
            if _mic_dev is not None:
                print(f"[FRIDAY] 🎤 Input device: {_mic_name}")
            try:
                _mic_stream = _open_mic(_mic_dev)
            except Exception as _e:
                # A device the picker listed but the driver will not open right
                # now — exclusive mode, a webcam already in use, a virtual mic
                # whose source went away. Chosen hardware failing must never
                # mean the assistant cannot hear at all.
                if _mic_dev is None:
                    raise
                print(f"[FRIDAY] ⚠️  Mic '{_mic_name}' failed: {_e} — using default")
                self.ui.write_log(
                    f"SYS: Microphone '{_mic_name}' unavailable — using system default."
                )
                _mic_stream = _open_mic(None)

            # Self-healing: a microphone pulled out mid-session (headset unplugged,
            # Bluetooth dropped) does not raise — the stream simply stops calling
            # back and FRIDAY would stay deaf for good. No audio for a few seconds
            # means: close it, find a microphone again (the chosen one, or the
            # default) and carry on.
            from core import selfheal
            fails = 0
            while True:
                self._mic_heartbeat = time.monotonic()
                with _mic_stream:
                    print("[FRIDAY] 🎤 Mic stream open")
                    while not selfheal.mic_dead(self._mic_heartbeat, getattr(_mic_stream, "active", True)):
                        await asyncio.sleep(0.25)
                fails += 1
                print("[FRIDAY] 🔧 Mic stopped sending audio — reopening")
                self.ui.write_log("SYS: Mikrofon sustu (çıkarılmış ya da bağlantısı kopmuş olabilir) — yeniden bağlanıyorum.")
                _mic_stream = None
                for attempt in range(1, 61):
                    await asyncio.sleep(min(2.0 * attempt, 10.0))
                    try:
                        dev = audio_devices.resolve(get_input_device(), "input")
                        _mic_stream = _open_mic(dev)
                        break
                    except Exception:
                        try:
                            _mic_stream = _open_mic(None)
                            break
                        except Exception as e2:
                            if attempt in (1, 10, 30):
                                print(f"[FRIDAY] Mic still unavailable: {e2}")
                if _mic_stream is None:
                    raise RuntimeError("no microphone could be opened for two minutes")
                self.ui.write_log("SYS: ✅ Mikrofon yeniden bağlandı.")
                try:
                    from core import activity
                    activity.record("voice", "Mikrofon kendiliğinden yeniden bağlandı", "ok", count=False)
                except Exception:
                    pass
        except Exception as e:
            print(f"[FRIDAY] ❌ Mic: {e}")
            raise

    async def _flush_pending_vision(self) -> bool:
        """Send a captured frame immediately after its tool response.

        The frame is already in hand by the time `screen_process` returns — the
        capture happened inside the tool call. The old flow still made the model
        speak a turn first and only injected the image on that turn's
        turn_complete, which cost a whole extra round trip AND produced two
        spoken answers: one improvised without the picture, then the real one.
        Sending it here means the model has the tool result and the image before
        it generates anything, so the user gets one answer, sooner.
        """
        if not (self._pending_vision and self.session):
            return False

        import base64 as _b64
        img_b, mime_t, question, angle = self._pending_vision
        self._pending_vision = None
        b64 = _b64.b64encode(img_b).decode("ascii")
        print(f"[Vision] 📤 {len(img_b):,} bytes (angle={angle}) → main session")

        # Label the source. Without it the image arrives carrying nothing but
        # the user's own sentence, and a screenshot of this app — which has a
        # face in the middle of it — got read as a photo of the user. What the
        # label *means* is explained once, in the generated [SELF] block.
        src = ("[IMAGE SOURCE: WEBCAM]" if angle == "camera"
               else "[IMAGE SOURCE: SCREEN CAPTURE]")
        await self.session.send_client_content(
            turns={"role": "user", "parts": [
                {"inline_data": {"mime_type": mime_t, "data": b64}},
                {"text": f"{src}\n\n{question}"},
            ]},
            turn_complete=True,
        )

        if self._vision_cam_active:
            # Camera: stay busy until FRIDAY has finished speaking the answer,
            # then close the preview.
            self._vision_cam_active    = False
            self._vision_close_pending = True
        else:
            self._vision_busy = False
        return True

    async def _receive_audio(self):
        print("[FRIDAY] 👂 Recv started")
        out_buf, in_buf = [], []

        try:
            while True:
                async for response in self.session.receive():
                    # Anything at all from the server proves the return path is
                    # alive, so the stall clock stops here rather than in any of
                    # the branches below — a tool call, a transcript or a bare
                    # keepalive all count.
                    self._clear_stall()

                    # ── Session resumption ───────────────────────────────────
                    # The server sends this periodically. `resumable` goes false
                    # while a turn is mid-flight — replaying a handle from that
                    # moment is what the flag exists to prevent — so only
                    # resumable handles are kept. This is three lines and it is
                    # the entire fix for "every reconnect forgets everything".
                    _sru = getattr(response, "session_resumption_update", None)
                    if _sru is not None:
                        if getattr(_sru, "resumable", False) and getattr(_sru, "new_handle", None):
                            if self._resume_handle is None:
                                print("[FRIDAY] 🔗 Session resumption armed")
                            self._resume_handle = _sru.new_handle

                    # ── The server is about to close this connection ──────────
                    # It says so in advance (go_away). Reconnect on our terms —
                    # at the next quiet moment, with the resumption handle — rather
                    # than being cut off in the middle of a sentence.
                    _ga = getattr(response, "go_away", None)
                    if _ga is not None and not self._goaway_pending:
                        self._goaway_pending = True
                        print(f"[FRIDAY] 🔁 Server will close the connection (time left: "
                              f"{getattr(_ga, 'time_left', '?')}) — reconnecting at the next pause")
                        if not self._is_speaking and self.audio_in_queue.empty():
                            self.request_reconnect(keep_context=True, reason="go_away")

                    sc = response.server_content
                    if sc and getattr(sc, "interrupted", False):
                        if not self._interrupted and (self._is_speaking or not self.audio_in_queue.empty()):
                            self.interrupt()
                        out_buf.clear()

                    if response.data:
                        if self._interrupted or not self._awake:
                            pass  # discard while asleep or interrupted
                        else:
                            if self._turn_done_event and self._turn_done_event.is_set():
                                self._turn_done_event.clear()
                            # Split into ~50 ms chunks so interrupt() stops audio within 50 ms
                            # (24000 Hz × 2 bytes/sample × 0.05 s = 2400 bytes per slice)
                            await self._queue_playback_audio(response.data)

                    if response.server_content:
                        sc = response.server_content

                        if sc.output_transcription and sc.output_transcription.text:
                            txt = _clean_transcript(sc.output_transcription.text)
                            # A turn that involves a tool call passes through
                            # several turn_completes, and the API re-sends the
                            # tail of the transcript across them. Comparing only
                            # against the previous chunk missed that — once
                            # out_buf had been flushed and emptied, the repeat
                            # sailed straight back in, which logged the answer
                            # twice AND made the avatar mouth it twice.
                            if txt and not _is_repeat_chunk(txt, out_buf):
                                out_buf.append(txt)
                                # Hand the words to the mouth as they arrive, so
                                # the avatar can form the consonants the audio
                                # alone cannot show. Pure string work — it adds
                                # nothing measurable to the response path.
                                self._visemes.feed_text(txt)

                        if sc.input_transcription and sc.input_transcription.text:
                            txt = _clean_transcript(sc.input_transcription.text)
                            if txt:
                                from core.live_transcript import merge_input_chunk, combined_text
                                # Live API kimi zaman tüm cümleyi tekrar gönderir.
                                # Düz metin parçalarını körü körüne biriktirmek
                                # komutun iki kez duyulmuş gibi görünmesine yol açar.
                                in_buf = merge_input_chunk(in_buf, txt)
                                self._last_user_speech = time.monotonic()
                                # Niyet koruması, tekrarsız konuşma metnini kullanır.
                                self._last_user_text = combined_text(in_buf)
                                self._last_user_at = self._last_user_speech

                        if sc.turn_complete:
                            user_text = " ".join(in_buf).strip()
                            if self._awake and is_close_command(user_text):
                                in_buf, out_buf = [], []
                                self.interrupt()
                                self.ui.close_assistant()
                                return
                            if self._awake and is_sleep_command(user_text):
                                in_buf, out_buf = [], []
                                self._sleep_until_snap()
                                self._interrupted = False  # this turn has already ended
                                continue
                            if self._turn_done_event:
                                self._turn_done_event.set()
                            if self._goaway_pending:          # the turn is over: now is the quiet moment
                                self.request_reconnect(keep_context=True, reason="go_away")

                            # If this turn_complete ends an interrupted response, clear the
                            # flag and skip all further processing for that turn.
                            if self._interrupted:
                                self._interrupted = False
                                in_buf  = []
                                out_buf = []
                                self._visemes.reset()
                                continue

                            full_in = " ".join(in_buf).strip()
                            if full_in:
                                from core import thinking_studio as studio
                                explicit_mode = studio.control_command(full_in)
                                if explicit_mode is not None and self._awake:
                                    wanted = () if explicit_mode == (0,) else explicit_mode
                                    if explicit_mode not in ((-5,), (-6,)) and wanted != studio.active():
                                        mode_result = studio.activate(explicit_mode)
                                        self.ui.show_content("FRIDAY Düşünce Stüdyosu", mode_result)
                                        self._studio_refresh_pending = True
                                self._last_out_logged = ""   # new exchange
                                self.ui.write_log(f"You: {full_in}")
                                if not getattr(self, "_session_realtime", False):
                                    from core import activity as _activity
                                    _activity.record("voice", f"FRIDAY'la konuştun: {full_in[:80]}", "info")
                                    self._session_log.append(f"User: {full_in}")
                                self._persist_turn("Kullanıcı", full_in)
                                if self._dashboard and not getattr(self, "_session_realtime", False):
                                    asyncio.create_task(self._dashboard.broadcast({
                                        "type": "log", "speaker": "user",
                                        "text": full_in,
                                        "ts": datetime.now().isoformat(),
                                    }))
                            if getattr(self, "_studio_refresh_pending", False):
                                self._studio_refresh_pending = False
                                self.request_reconnect(keep_context=False, reason="thinking studio voice mode")
                            in_buf = []

                            full_out = " ".join(out_buf).strip()
                            # Second line of defence: even if a repeat slips
                            # into a *fresh* buffer after a flush, never log the
                            # same answer (or a tail of it) twice in a row.
                            if full_out and len(full_out) >= _REPEAT_MIN and self._last_out_logged:
                                if full_out in self._last_out_logged:
                                    full_out = ""
                            if full_out and self._awake:
                                self._last_out_logged = full_out
                                self.ui.write_log(f"{self._asst_name}: {full_out}")
                                if not getattr(self, "_session_realtime", False):
                                    from core import activity as _activity
                                    _activity.record("voice", f"{self._asst_name} yanıtladı: {full_out[:80]}", "info")
                                    self._session_log.append(f"{self._asst_name}: {full_out}")
                                    try:
                                        from core import sync_hub
                                        sync_hub.note_reply(full_out)
                                    except Exception:
                                        pass
                                self._persist_turn("FRIDAY", full_out)
                                if self._dashboard and not getattr(self, "_session_realtime", False):
                                    asyncio.create_task(self._dashboard.broadcast({
                                        "type": "log", "speaker": "aether",
                                        "text": full_out,
                                        "ts": datetime.now().isoformat(),
                                    }))
                            out_buf = []

                            if self._vision_close_pending:
                                # This turn_complete IS the vision answer — close camera + release busy flag
                                self._vision_close_pending = False
                                self._vision_busy = False
                                async def _cam_close():
                                    await asyncio.sleep(2.0)
                                    self.ui.stop_camera_stream()
                                self._keep_task(asyncio.create_task(_cam_close()))

                    if response.tool_call:
                        fn_responses = []
                        for fc in response.tool_call.function_calls:
                            print(f"[FRIDAY] 📞 {fc.name}")
                            fr = await self._execute_tool(fc)
                            fn_responses.append(fr)
                        await self.session.send_tool_response(
                            function_responses=fn_responses
                        )
                        await self._flush_pending_vision()
        except Exception as e:
            print(f"[FRIDAY] ❌ Recv: {e}")
            traceback.print_exc()
            raise

    async def _play_audio(self):
        print("[FRIDAY] 🔊 Play started")

        _spk_name = get_output_device()
        _spk_dev  = audio_devices.resolve(_spk_name, "output")
        if _spk_dev is not None:
            print(f"[FRIDAY] 🔊 Output device: {_spk_name}")

        def _open_spk(dev):
            st = sd.RawOutputStream(
                samplerate=RECEIVE_SAMPLE_RATE,
                channels=CHANNELS,
                dtype="int16",
                blocksize=CHUNK_SIZE,
                device=dev,
            )
            st.start()
            return st

        try:
            stream = _open_spk(_spk_dev)
        except Exception as _e:
            # A chosen output that the host API accepts by name but refuses to
            # open (exclusive mode, wrong sample rate, device asleep) must not
            # cost the user their voice. Fall back to the default and say so.
            if _spk_dev is None:
                raise
            print(f"[FRIDAY] ⚠️  Output device '{_spk_name}' failed: {_e} — using default")
            self.ui.write_log(f"SYS: Speaker '{_spk_name}' unavailable — using system default.")
            stream = _open_spk(None)

        # Ask the device how far behind the speakers actually are, rather than
        # assuming. This is what the echo tail is sized from, so a machine with a
        # large audio buffer gets a correspondingly longer guard — and one with a
        # tiny buffer is not penalised with a delay it does not need.
        try:
            lat = float(getattr(stream, "latency", 0.0) or 0.0)
            if 0.0 < lat < 1.0:
                self._out_latency = lat
            print(f"[FRIDAY] 🔊 Output latency {self._out_latency*1000:.0f} ms "
                  f"→ echo tail {(self._out_latency + _TAIL_MARGIN)*1000:.0f} ms")
        except Exception:
            pass

        try:
            while True:
                try:
                    chunk = await asyncio.wait_for(
                        self.audio_in_queue.get(),
                        timeout=0.1
                    )
                except asyncio.TimeoutError:
                    if (
                        self._turn_done_event
                        and self._turn_done_event.is_set()
                        and self.audio_in_queue.empty()
                    ):
                        self.set_speaking(False)
                        self._turn_done_event.clear()
                    continue

                epoch = getattr(self, "_playback_epoch", 0)
                # A remote audio owner must not make the local core appear to speak.
                if self._yield_voice or self._interrupted:
                    self.set_speaking(False)
                    continue
                self.set_speaking(True)

                # Batch all immediately-available chunks into one write to reduce
                # thread-pool round-trips (was one asyncio.to_thread per 50ms slice).
                # Cap each write at ~100 ms to limit queued playback after a cut-in.
                batch = bytearray(chunk)
                while len(batch) < 4800:   # 4800 bytes = 100 ms at 24 kHz / 16-bit mono
                    try:
                        batch.extend(self.audio_in_queue.get_nowait())
                    except asyncio.QueueEmpty:
                        break

                # Drive the HUD waveform and the avatar's mouth from FRIDAY's
                # own voice. The batch is up to 100 ms long, so we hand over a
                # *schedule* of 20 ms viseme frames instead of a single averaged
                # level and let the HUD play it out in step with the audio.
                try:
                    pcm = np.frombuffer(bytes(batch), dtype=np.int16)
                    hop = _VIS_HOP / RECEIVE_SAMPLE_RATE
                    frames = _pcm_visemes(pcm, sr=RECEIVE_SAMPLE_RATE)
                    # When does this batch become audible? The stream was
                    # started at launch and its callback has been pulling
                    # silence ever since, so the first bytes of a reply reach
                    # the speaker about one callback period later — NOT one
                    # buffer later. `stream.latency` reports the buffer's
                    # capacity, which is how much can be queued ahead, and on
                    # Windows that is commonly 300-500 ms. Anchoring on it put
                    # the entire schedule a buffer late; that is the half second
                    # of lag, and it grew with whatever the device reported.
                    #
                    # After the anchor nothing needs measuring: the device
                    # consumes at exactly realtime, so each batch sounds one
                    # batch-duration after the one before it. The cursor is
                    # re-anchored only when it leaves the range physically
                    # possible — behind `now` means the device drained and this
                    # batch starts a fresh stretch of speech, while further
                    # ahead than the buffer can hold means it has drifted.
                    now = time.time()
                    horizon = self._out_latency + _CURSOR_SLACK
                    if not (now <= self._play_cursor <= now + horizon):
                        self._play_cursor = now + _FIRST_SOUND
                    at = self._play_cursor
                    # Advance by the batch's own duration whether or not it
                    # yielded frames, so a block too short to analyse cannot
                    # shift everything after it out of step with the audio.
                    self._play_cursor += pcm.size / RECEIVE_SAMPLE_RATE
                    if frames:
                        frames = self._visemes.frames(frames, hop)
                        self.ui.push_visemes(frames, hop, at, epoch=epoch)
                        # Barge-in needs to know what we are playing, not just
                        # how loud: the guard subtracts this from the microphone.
                        self._out_level = max(f[0] for f in frames)
                        if self._dashboard:
                            self._dashboard.level(self._out_level)
                        self._echo.note_output(pcm, RECEIVE_SAMPLE_RATE,
                                               self._out_level)
                    else:
                        lvl = _pcm_level(pcm)
                        self.ui.set_audio_level(lvl)
                        self._out_level = lvl
                        if self._dashboard:
                            self._dashboard.level(lvl)
                        self._echo.note_output(pcm, RECEIVE_SAMPLE_RATE, lvl)
                except Exception:
                    pass

                if (self._yield_voice or self._interrupted
                        or epoch != getattr(self, "_playback_epoch", 0)):
                    continue        # interrupted or handed to another device
                out_bytes = bytes(batch)
                try:
                    if time.monotonic() - self._gain_checked > 3:       # a new level, or the hour turned night
                        from core import voice_level
                        self._voice_gain = voice_level.gain()
                        self._gain_checked = time.monotonic()
                    if abs(self._voice_gain - 1.0) >= 0.01:
                        from core import voice_level
                        out_bytes = voice_level.apply(out_bytes, self._voice_gain)
                except Exception:
                    pass
                try:
                    await asyncio.to_thread(stream.write, out_bytes)
                except (RuntimeError, asyncio.CancelledError):
                    break   # executor shutting down — exit cleanly
                except Exception as e:
                    # The speaker went away (headset unplugged, Bluetooth dropped,
                    # HDMI switched). Reopen it here — the chosen device if it is
                    # back, else the default — instead of tearing down the session.
                    print(f"[FRIDAY] 🔧 Speaker error ({e}) — reopening")
                    try:
                        stream.stop()
                    except Exception:
                        pass
                    stream = None
                    for attempt in range(1, 31):
                        await asyncio.sleep(min(1.0 * attempt, 5.0))
                        try:
                            stream = _open_spk(audio_devices.resolve(get_output_device(), "output"))
                            break
                        except Exception:
                            try:
                                stream = _open_spk(None)
                                break
                            except Exception:
                                continue
                    if stream is None:
                        raise
                    self.ui.write_log("SYS: ✅ Hoparlör yeniden bağlandı.")
        except Exception as e:
            print(f"[FRIDAY] ❌ Play: {e}")
            raise
        finally:
            self._playback_epoch = getattr(self, "_playback_epoch", 0) + 1
            self._play_cursor = 0.0
            self._visemes.reset()
            clear = getattr(self.ui, "clear_voice_animation", None)
            if callable(clear):
                clear(self._playback_epoch)
            self.set_speaking(False)
            if stream is not None:
                try:
                    stream.stop()
                    stream.close()
                except Exception:
                    pass

    # ── Morning briefing ────────────────────────────────────────────────────────

    async def _send_startup_briefing(self, options: dict | None = None) -> None:
        """
        Two-phase briefing optimized for speed:
          Phase 1 — instant greeting (no tools) → speech starts in <1s
          Phase 2 — news pre-fetched in a background thread while Phase 1 plays,
                    delivered as ready text (no Gemini tool-call round-trip) and
                    shown on the UI content panel. Waits for turn_complete event
                    instead of a fixed sleep so there is no unnecessary gap.
        """
        try:
            from core import away as _away
            _away.mark_briefed(datetime.now().date().isoformat())   # one morning briefing a day
        except Exception:
            pass
        memory   = load_memory()
        identity = memory.get("identity", {})

        def _val(k: str) -> str:
            e = identity.get(k, {})
            return (e.get("value", "") if isinstance(e, dict) else str(e)).strip()

        lang = _val("language")
        name = _val("name")
        time_str = datetime.now().strftime("%H:%M")

        # What the briefing covers is the routine's to say (core/routines): the
        # news and its topic, and anything the user added to it. No options is
        # the briefing as it always was.
        options   = options or {}
        want_news = options.get("news", True) is not False
        topic     = str(options.get("news_topic") or "").strip() or "top world news today"
        extra     = str(options.get("extra") or "").strip()

        # Start fetching news immediately — runs in parallel while phase 1 plays
        loop = asyncio.get_event_loop()
        news_future = (loop.run_in_executor(None, _fetch_news_sync, topic)
                       if want_news else None)

        await asyncio.sleep(0.3)
        if not self.session:
            return

        # ── Phase 1: instant greeting ─────────────────────────────────────────
        # The briefing fires before the user has said anything, so the
        # remembered language is the only signal there is. It is a starting
        # point, not a setting: the moment they reply, their language wins.
        lang_clause = (f" Speak this greeting in {lang}, then follow the "
                       f"user's own language from their first reply onward."
                       if lang else "")
        name_clause = (f" Their name is {name}; address them as [ADDRESS AND MANNER] says "
                       f"('efendim' unless they set another form)." if name else "")

        # Inject last session context if available — pop removes it so it's never repeated
        last = await asyncio.to_thread(pop_last_session)
        session_clause = ""
        if last:
            try:
                _delta = (datetime.now() - datetime.strptime(last["date"], "%Y-%m-%d")).days
                _when  = "earlier today" if _delta == 0 else ("yesterday" if _delta == 1 else f"{_delta} days ago")
            except Exception:
                _when = "last time"
            session_clause = (
                f" Also briefly and naturally mention that {_when}: {last['summary']}"
            )

        p1 = (
            f"Greet the user in your usual style: calm, polite, faintly dry "
            f"(e.g. the feel of 'Günaydın, efendim'), mention it is {time_str}"
            f"{', and say you are fetching the news now' if want_news else ''}.{session_clause} "
            f"Keep it to 2 short sentences max. Do not call any tools.{lang_clause}{name_clause}"
        )

        # Clear the turn-done event so we can wait for Phase 1 to finish
        if self._turn_done_event:
            self._turn_done_event.clear()

        await self.session.send_client_content(
            turns={"role": "user", "parts": [{"text": p1}]},
            turn_complete=True,
        )
        print("[FRIDAY] Briefing phase 1 (greeting) sent.")
        if not want_news and not extra:
            return

        # ── Phase 2: fire as soon as Phase 1 audio is done ───────────────────
        async def _deliver_news():
            try:
                lang_str = (f" Speak in {lang} unless the user has since "
                            f"spoken another language, in which case use theirs."
                            if lang else "")

                # Wait for news fetch (already running) and Phase 1 turn-complete
                # in parallel — whichever takes longer determines the wait time
                news_done   = asyncio.wrap_future(news_future) if news_future else None
                turn_waited = False
                if self._turn_done_event:
                    try:
                        await asyncio.wait_for(self._turn_done_event.wait(), timeout=6.0)
                        turn_waited = True
                    except asyncio.TimeoutError:
                        pass

                # Extra buffer: turn_complete fires when Gemini finishes *generating*
                # Phase 1, but audio may still be playing.  Waiting a beat here
                # prevents Phase 2 audio from arriving while Phase 1 is mid-sentence
                # (which sounds like a "repeated first response" to the user).
                if turn_waited:
                    await asyncio.sleep(0.8)
                else:
                    await asyncio.sleep(1.0)

                news_text = ""
                if news_done is not None:
                    try:
                        news_text = await asyncio.wait_for(news_done, timeout=8.0)
                    except Exception as e:
                        self.ui.write_log(f"SYS: News fetch timed out/failed: {e!r}")
                        news_text = ""

                if not self.session:
                    return

                extra_clause = (f"\n\nThen also do this, which the user asked to be part of "
                                f"their briefing: {extra} — you may use tools for it."
                                if extra else "")
                no_tools = "" if extra else " Do not call any tools."

                failed = (not news_text) or news_text.startswith(
                    ("No news found", "Search failed", "Please provide")
                )
                if not want_news:
                    p2 = (f"[BRIEFING] The user asked for this to be part of their briefing: "
                          f"{extra} — do it now, using tools if it needs them.{lang_str}")
                elif not failed:
                    # Show on UI content panel immediately
                    default_topic = topic == "top world news today"
                    self.ui.show_content("NEWS — top world news today" if default_topic else "NEWS",
                                         news_text)

                    p2 = (
                        f"[BRIEFING] Here are today's news headlines ({topic}):\n{news_text}\n\n"
                        "Pick ONE headline, summarise it in one sentence, then say the full list "
                        f"is displayed on screen.{no_tools}{extra_clause}{lang_str}"
                    )
                else:
                    self.ui.write_log(
                        f"SYS: News unavailable — backend returned: {news_text[:120]!r}"
                    )
                    p2 = (
                        "News headlines could not be fetched right now. "
                        f"Let the user know briefly.{extra_clause}{lang_str}"
                    )

                await self.session.send_client_content(
                    turns={"role": "user", "parts": [{"text": p2}]},
                    turn_complete=True,
                )
                print("[FRIDAY] Briefing phase 2 (news) sent.")
            except Exception as e:
                print(f"[Briefing] Phase 2 error: {e}")
                print(f"[FRIDAY] Briefing phase 2 failed: {e}")
                self.ui.write_log("SYS: Could not fetch the news for the briefing.")

        self._keep_task(asyncio.create_task(_deliver_news()))

    # ── Session memory ──────────────────────────────────────────────────────────

    async def _save_session_summary(self) -> None:
        """Summarise the current session in 1-2 sentences and save to long_term.json."""
        log = self._session_log
        if len(log) < 3:          # need at least one exchange to be worth saving
            return
        self._session_log = []    # reset immediately so the next session starts clean

        memory = load_memory()
        lang_entry = memory.get("identity", {}).get("language", {})
        lang = (lang_entry.get("value", "") if isinstance(lang_entry, dict) else str(lang_entry)).strip()
        lang = lang or "English"

        convo = "\n".join(log[-40:])   # cap at last 40 turns to stay within token budget
        prompt = (
            f"Summarize this conversation in 1-2 sentences in {lang}. "
            "Focus on what the user accomplished or discussed. "
            "Output ONLY the summary text, nothing else:\n\n" + convo
        )
        try:
            from core import gemini
            summary = await asyncio.to_thread(
                gemini.text, prompt, gemini.SMART, None, 30_000,
            )
            if summary:
                save_session_summary(summary, lang)
        except Exception as e:
            print(f"[Memory] ⚠️ Session summary failed: {e}")

    # ── System monitor ──────────────────────────────────────────────────────────

    async def _run_system_monitor(self) -> None:
        """Keep detailed alerts local; optionally send a generic model warning."""
        from core.hardware_privacy import route_monitor_alert
        while True:
            await asyncio.sleep(10)
            alert = await asyncio.to_thread(self._sys_monitor.check)
            if not alert:
                continue
            send = None
            if self.session and self._awake and not (self._user_away() or self._quiet()):
                with self._speaking_lock:
                    speaking = self._is_speaking
                if not speaking and (time.monotonic() - self._last_user_speech) >= 10:
                    async def send(message):
                        await self.session.send_client_content(
                            turns={"role": "user", "parts": [{"text": message}]},
                            turn_complete=True,
                        )
            try:
                await route_monitor_alert(alert, self.ui, send)
            except Exception as e:
                print(f"[Monitor] ⚠️ Could not send alert: {e}")

    # ── Background monitor ──────────────────────────────────────────────────────

    async def _run_background_monitor(self) -> None:
        """Check user-configured topics once per day; speak alerts when new headlines appear."""
        await asyncio.sleep(300)          # wait 5 min after startup before first check
        while True:
            if self.session and self._awake and not self._quiet():
                # Don't interrupt if user spoke recently or FRIDAY is mid-sentence
                with self._speaking_lock:
                    speaking = self._is_speaking
                recent_speech = (time.monotonic() - self._last_user_speech) < 30
                if not speaking and not recent_speech:
                    try:
                        alerts = await asyncio.to_thread(monitor_check_all)
                        memory = load_memory()
                        lang_e = memory.get("identity", {}).get("language", {})
                        lang   = (lang_e.get("value", "") if isinstance(lang_e, dict) else str(lang_e)).strip() or "English"
                        for alert in alerts:
                            msg = (
                                f"{alert}\n\n"
                                f"Inform the user about this development naturally in {lang}. "
                                "One brief sentence only."
                            )
                            await self.session.send_client_content(
                                turns={"role": "user", "parts": [{"text": msg}]},
                                turn_complete=True,
                            )
                            print("[FRIDAY] Monitor alert sent.")
                            await asyncio.sleep(6)   # gap between consecutive alerts
                    except Exception as e:
                        print(f"[Monitor] ⚠️ Background check error: {e}")
            await asyncio.sleep(1800)     # check every 30 minutes

    # ── Proactive mode ──────────────────────────────────────────────────────────

    async def _run_proactive_mode(self) -> None:
        """
        Background task: periodically checks if the user has been silent long enough,
        then hands time + memory context to Gemini so it can decide what (if anything)
        to say proactively. No hardcoded rules — Gemini makes the call.
        """
        while True:
            await asyncio.sleep(60)   # evaluate once per minute

            if not self.session or not self._awake or self._quiet():
                continue

            with self._speaking_lock:
                speaking = self._is_speaking
            if speaking:
                continue

            if not self._proactive.should_trigger(self._last_user_speech):
                continue

            self._proactive.mark_triggered()

            try:
                memory       = await asyncio.to_thread(load_memory)
                monitors     = await asyncio.to_thread(list_monitors)
                recent_turns = self._session_log[-8:] if self._session_log else []
                prompt = self._proactive.build_prompt(
                    memory       = memory,
                    monitors     = monitors or None,
                    recent_turns = recent_turns or None,
                )
                await self.session.send_client_content(
                    turns={"role": "user", "parts": [{"text": prompt}]},
                    turn_complete=True,
                )
                print("[FRIDAY] Proactive check-in.")
            except Exception as e:
                print(f"[Proactive] ⚠️ {e}")

    # ── Phone audio relay ────────────────────────────────────────────────────────

    async def _relay_phone_audio(self) -> None:
        """Forward phone mic PCM chunks from dashboard queue into the Gemini Live session."""
        q = self._dashboard._phone_audio_queue
        while True:
            try:
                chunk = await asyncio.wait_for(q.get(), timeout=1.0)
            except asyncio.TimeoutError:
                # No audio for 1 s → phone mic inactive, give PC mic back
                self._phone_active = False
                continue
            self._phone_active = True   # phone is streaming — silence PC mic
            with self._speaking_lock:
                speaking = self._is_speaking
            if not speaking and not self.ui.muted:
                self._queue_mic_audio(self.out_queue, chunk)

    def _on_phone_connected(self) -> None:
        self.ui.write_log("SYS: Phone connected via Remote Dashboard.")
        self.ui.notify_phone_connected()

    # ── dashboard command relay ─────────────────────────────────────────────

    def _realtime_phone_active(self):
        return self._engine_mode() == "realtime" or getattr(self, "_session_realtime", False)

    def _phone_audio_allowed(self, token):
        from memory.config_manager import get_provider_config
        from providers.realtime_settings import PROVIDER_ID, enabled
        cfg = get_provider_config(PROVIDER_ID)
        return (self._engine_mode() == "realtime" and getattr(self, "_session_realtime", False)
                and self.session is not None and self.session is self._engine
                and self._awake and not self.ui.muted and self._dashboard is not None
                and self._dashboard._valid(token) and enabled(cfg.get("cloud_consent"))
                and enabled(cfg.get("phone_audio")))

    def _phone_reply_target(self, token, allowed):
        """Snapshot delivery target before HUD approval; no fallback to another device."""
        from memory.config_manager import get_provider_config
        from providers.realtime_settings import PROVIDER_ID, enabled
        if not enabled(get_provider_config(PROVIDER_ID).get("phone_reply")):
            return False, None, allowed
        dashboard = self._dashboard
        socket = dashboard.private_phone_socket(token)
        if socket is None:
            return True, None, lambda: False

        def still_allowed():
            return (allowed() and self._dashboard is dashboard
                    and enabled(get_provider_config(PROVIDER_ID).get("phone_reply"))
                    and dashboard.private_phone_socket(token) is socket)

        async def deliver(pcm):
            return await dashboard.deliver_private_phone_reply(socket, token, pcm, still_allowed)
        return True, deliver, still_allowed

    def _request_realtime_phone_audio(self, token, pcm):
        from providers.realtime_recall import valid_phone_pcm
        from core import confirm
        engine, loop = self._engine, self._loop

        def allowed():
            return self._engine is engine and self._phone_audio_allowed(token)

        send = getattr(engine, "send_approved_phone_audio", None)
        if not valid_phone_pcm(pcm) or not allowed() or not callable(send) or not loop or not loop.is_running():
            return {"ok": False, "status": "rejected"}
        if confirm.pending_title():
            return {"ok": False, "status": "busy"}

        private, reply, allowed = self._phone_reply_target(token, allowed)
        if private and reply is None:
            return {"ok": False, "status": "unavailable"}

        def after_approval():
            if not allowed() or not loop.is_running():
                return "NOT EXECUTED: Telefon kaydı izni veya oturumu sona erdi."
            coroutine = send(pcm, allowed, reply=reply) if private else send(pcm, allowed)
            try:
                asyncio.run_coroutine_threadsafe(coroutine, loop)
            except RuntimeError:
                coroutine.close()
                return "NOT EXECUTED: Realtime oturumu kapandı."
            return "Ses kaydı sıraya alındı; gönderim henüz doğrulanmadı."

        result = confirm.request(key="realtime_phone_audio", title="Telefon ses kaydını OpenAI'ye gönder",
            detail=f"Eşleştirilmiş telefondan {len(pcm)/32000:.1f} saniyelik ses kaydı alındı. "
                   "İçeriği henüz dinlenmedi. Onaylarsanız OpenAI'ye iletilir; "
                   + ("araçlar kapalı, yanıt yalnız telefonda. " if private else "araçlar kapalı, yanıt bilgisayarda. ") +
                   "Ücret oluşabilir.", run=after_approval)
        pending = result.startswith("[CONFIRMATION_PENDING]")
        return {"ok": pending, "status": "pending_confirmation" if pending else "unavailable"}

    def _request_realtime_phone_text(self, token, text):
        from memory.config_manager import get_provider_config
        from providers.realtime_settings import PROVIDER_ID, enabled
        from core import confirm
        engine, dashboard, loop = self._engine, self._dashboard, self._loop

        def allowed():
            if (engine is None or dashboard is None or self._engine is not engine
                    or self._dashboard is not dashboard or self.session is not engine
                    or not getattr(self, "_session_realtime", False)
                    or self._engine_mode() != "realtime" or not self._awake
                    or not dashboard._valid(token)):
                return False
            current = get_provider_config(PROVIDER_ID)
            return enabled(current.get("cloud_consent")) and enabled(current.get("phone_text"))

        send = getattr(engine, "send_approved_phone", None)
        if (not isinstance(text, str) or not 0 < len(text.strip()) <= 4000
                or not allowed() or not callable(send) or not loop or not loop.is_running()):
            return {"ok": False, "status": "rejected"}
        text = text.strip()
        if confirm.pending_title():
            return {"ok": False, "status": "busy"}

        private, reply, allowed = self._phone_reply_target(token, allowed)
        if private and reply is None:
            return {"ok": False, "status": "unavailable"}

        def after_approval():
            if not allowed() or not loop.is_running():
                return "NOT EXECUTED: Telefon oturumu veya izin sona erdi."
            coroutine = send(text, allowed, reply=reply) if private else send(text, allowed)
            try:
                asyncio.run_coroutine_threadsafe(coroutine, loop)
            except RuntimeError:
                coroutine.close()
                return "NOT EXECUTED: Realtime oturumu kapandı."
            return "Telefon sorusu sıraya alındı; gönderim henüz doğrulanmadı."

        self.ui.show_content("Telefondan gelen Realtime sorusu — önizleme", text)
        result = confirm.request(key="realtime_phone_text", title="Telefon sorusunu OpenAI'ye gönder",
            detail="Önizlemedeki soru yalnızca ekran onayından sonra gönderilir. "
                   + ("Araçlar kapalı; yanıt yalnız telefonda." if private else
                    "Araçlar kapalı; yanıt bilgisayarda. Telefona geçmiş veya ses aktarılmaz."),
            run=after_approval)
        pending = result.startswith("[CONFIRMATION_PENDING]")
        return {"ok": pending, "status": "pending_confirmation" if pending else "unavailable"}

    async def _process_dashboard_commands(self) -> None:
        while True:
            try:
                text = await asyncio.wait_for(
                    self._dashboard._command_queue.get(), timeout=0.5
                )
                if not text or self._realtime_phone_active():
                    continue
                # Wait up to 8s for session to become ready after a wake
                for _ in range(80):
                    if self.session:
                        break
                    await asyncio.sleep(0.1)
                if self._realtime_phone_active():
                    continue
                if self.session:
                    # A remote command is deliberate control and the phone user
                    # has no desktop WAKE button — so it wakes FRIDAY if asleep.
                    if not self._awake:
                        self.wake(reason="remote command")
                    await self.session.send_client_content(
                        turns={"role": "user", "parts": [{"text": text}]},
                        turn_complete=True,
                    )
                    self.ui.write_log(f"[Web]: {text}")
                else:
                    print(f"[Dashboard] Dropped command (no session): {text}")
            except asyncio.TimeoutError:
                pass
            except Exception as e:
                print(f"[Dashboard] Command error: {e}")
                await asyncio.sleep(0.5)

    # ── main loop ───────────────────────────────────────────────────────────

    # ── Which engine holds the conversation ──────────────────────────────────
    # Everything in this section is inert on a default install: `_engine_mode()`
    # reads one key out of the config that is already loaded, gets "gemini", and
    # returns before the providers package is imported. Delete the folder and
    # the import below raises ImportError, which is caught and reported as
    # "providers are not installed" — the assistant then runs exactly as it did
    # before any of this existed.
    def _engine_mode(self) -> str:
        try:
            from memory.config_manager import get_provider_mode
            return get_provider_mode()
        except Exception:
            return "gemini"

    def _resolve_engine_caps(self):
        """What the chosen engine can do — or None for Gemini Live.

        Called BEFORE `_build_config()`, because the tool declarations depend on
        the answer. Building the providers here rather than later is deliberate:
        the registry caches them by configuration, so the objects made now are
        the same ones the engine gets a moment later, and a misconfiguration is
        reported while there is still a Gemini session to fall back to.
        """
        if self._engine_mode() == "realtime":
            from providers.base import DEFAULT_CAPS
            return dict(DEFAULT_CAPS, audio_out=True)
        if self._engine_mode() != "pipeline":
            return None
        try:
            from memory.config_manager import get_pipeline, get_provider_config
            from providers import registry

            pipe = get_pipeline()
            llm_id = str(pipe.get("llm") or "").strip()
            if not llm_id:
                raise RuntimeError("no language model is chosen")
            missing = registry.missing_fields(llm_id, get_provider_config(llm_id))
            if missing:
                raise RuntimeError(f"{llm_id} needs: {', '.join(missing)}")
            llm = registry.build(llm_id, get_provider_config(llm_id))

            # Ask the model whether it can see, once, and remember the answer.
            #
            # This decides whether `screen_process` is declared at all, so it
            # has to be settled BEFORE the config is built. Leaving it to the
            # panel's TEST button meant that anybody who never pressed it ran a
            # vision model with its eyes switched off — silently, and for every
            # session. Measured once per model, in about a second, then read
            # from the settings for ever after.
            from memory.config_manager import save_provider_config
            ensure = getattr(llm, "ensure_vision_known", None)
            if ensure is not None:
                try:
                    seen = ensure(lambda v, _id=llm_id: save_provider_config(_id, v))
                    self.ui.write_log(
                        f"SYS: {llm_id} "
                        + ("can see images." if seen else "is text only."))
                except Exception as e:
                    print(f"[FRIDAY] vision check skipped: {e}")

            caps = dict(getattr(llm, "caps", {}) or {})
            caps["audio_out"] = bool(str(pipe.get("tts") or "").strip())
            return caps
        except Exception as e:
            # A local engine that will not start must never mean no assistant.
            # Falling back to Live is the whole reason the ladder exists, and
            # the reason is said out loud rather than left in a console.
            # Said once per reason, not on every reconnect attempt.
            note = (f"SYS: local engine unavailable ({e}) — using Gemini Live."
                    if _gemini_usable() else f"SYS: local engine unavailable ({e}).")
            if note != getattr(self, "_engine_fail_said", ""):
                self._engine_fail_said = note
                self.ui.write_log(note)
            print(f"[FRIDAY] Pipeline engine unavailable: {e}")
            return None

    @asynccontextmanager
    async def _open_session(self, live_model: str, config):
        """The conversation, from whichever engine is configured.

        Both branches yield an object with the same four methods and the same
        event shapes, which is the entire contract — see providers/base.py. The
        Live branch is unchanged from what it has always been, down to the
        client being rebuilt on every reconnect.
        """
        if self._engine_mode() == "realtime":
            from memory.config_manager import get_provider_config
            from providers.realtime_settings import PROVIDER_ID, validate_settings, check_dependency
            from providers.realtime_session import conversation
            from providers.engine_realtime import RealtimeEngine
            cfg = validate_settings(get_provider_config(PROVIDER_ID))
            check_dependency()
            from memory.config_manager import get_plugin_enabled
            from providers.realtime_settings import enabled
            def volume_allowed():
                current = get_provider_config(PROVIDER_ID)
                return (cfg["volume_control"] and self._engine_mode() == "realtime"
                        and enabled(current.get("cloud_consent"))
                        and enabled(current.get("volume_control")))
            def brightness_allowed():
                current = get_provider_config(PROVIDER_ID)
                return (cfg["brightness_control"] and self._engine_mode() == "realtime"
                        and enabled(current.get("cloud_consent"))
                        and enabled(current.get("brightness_control")))
            def media_allowed():
                current = get_provider_config(PROVIDER_ID)
                return (cfg["media_control"] and self._engine_mode() == "realtime"
                        and enabled(current.get("cloud_consent"))
                        and enabled(current.get("media_control")))
            def app_allowed():
                current = get_provider_config(PROVIDER_ID)
                return (cfg["app_control"] and self._engine_mode() == "realtime"
                        and enabled(current.get("cloud_consent"))
                        and enabled(current.get("app_control")))
            def save_voice_transcript(text):
                current = get_provider_config(PROVIDER_ID)
                if (not getattr(self, "_session_realtime", False)
                        or self._engine_mode() != "realtime"
                        or not all(enabled(current.get(k)) for k in
                                   ("cloud_consent", "microphone", "input_transcription"))):
                    return
                # A speech-to-text hypothesis is history, not a second command.
                # Do not inject it into the shared receive/intent or learner path.
                try:
                    from memory.continuity import record_realtime
                    record_realtime("Kullanıcı", text)
                    self.ui.write_log(f"You (ses dökümü): {text}")
                except Exception:
                    self.ui.write_log("SYS: Realtime ses dökümü kaydedilemedi.")
            async with conversation(
                cfg["api_key"], cfg["model"], cfg["voice"],
                guide_enabled=lambda: get_plugin_enabled("assistant_help"),
                volume_enabled=volume_allowed,
                brightness_enabled=brightness_allowed,
                media_enabled=media_allowed,
                app_enabled=app_allowed,
                input_transcript=save_voice_transcript if cfg["input_transcription"] else None,
            ) as rt:
                engine = RealtimeEngine(
                    rt, log=self.ui.write_log, explicit_only=True,
                    capture_allowed=lambda: cfg["microphone"] and self._awake
                        and not self.ui.muted and not self._phone_active
                        and not self._yield_voice and self._engine_mode() == "realtime",
                    reconnect=lambda: self.request_reconnect(
                        keep_context=False, reason="Realtime oturumu yenileniyor"),
                )
                engine.auto_turn = not self._ptt_enabled
                self._engine = engine
                try:
                    yield engine
                finally:
                    self._engine = None
                    await engine.close()
            return
        if self._engine_caps is None:
            client = genai.Client(
                api_key=_get_api_key(),
                http_options={"api_version":
                              "v1alpha" if self._enhanced_live else "v1beta"},
            )
            async with client.aio.live.connect(model=live_model,
                                               config=config) as session:
                yield session
            return

        from memory.config_manager import get_pipeline, get_provider_config
        from providers import registry
        from providers.engine_pipeline import PipelineEngine

        pipe = get_pipeline()

        def part(slot):
            pid = str(pipe.get(slot) or "").strip()
            if not pid:
                return None
            # `log` so a provider can say what it is doing — downloading a
            # voice, loading a model — in the activity log rather than only on a
            # console the user may not be watching.
            cfg = dict(get_provider_config(pid))
            cfg["log"] = self.ui.write_log
            return registry.build(pid, cfg)

        engine = PipelineEngine(part("llm"), part("stt"), part("tts"),
                                config=config, log=self.ui.write_log)
        # Without push-to-talk nothing else knows when a sentence ended, so the
        # engine finds it in the audio. With push-to-talk the key release is the
        # signal and the detector stays out of the way.
        engine.auto_turn = not self._ptt_enabled
        self._engine = engine
        try:
            yield engine
        finally:
            self._engine = None
            await engine.close()

    def _publish_engine_status(self, phase, mode):
        # Only fixed lifecycle identifiers leave the engine thread.
        notify = getattr(self.ui, "set_engine_status", None)
        if callable(notify):
            notify(phase, mode)

    async def run(self):
        self._loop = asyncio.get_event_loop()
        self._reconnect_event = asyncio.Event()

        # ── Wire the shared core services to the interface ───────────────────
        # The confirmation gate is useless without a way to ask, and a memory
        # trim is invisible without a way to say so. Both are bound once here
        # rather than passed down through every action signature.
        confirm_gate.bind(
            show = self.ui.show_confirm,
            hide = self.ui.hide_confirm,
            log  = self.ui.write_log,
        )
        set_trim_notifier(self.ui.write_log)

        # Tell the device picker the exact rates the streams open at, from the
        # constants that actually open them — so it can never list a device that
        # cannot be opened at them.
        audio_devices.configure(SEND_SAMPLE_RATE, RECEIVE_SAMPLE_RATE)

        # Enumerate audio devices off-thread. The settings drawer must never pay
        # for host-API enumeration on the Qt thread.
        audio_devices.prefetch()

        # Start dashboard (optional — needs: pip install fastapi "uvicorn[standard]" cryptography)
        try:
            from dashboard.server import DashboardServer
            self._dashboard = DashboardServer()
            self._dashboard.set_connect_callback(self._on_phone_connected)
            self._dashboard.set_scan_callback(self.ui.show_camera_scan)
            self._dashboard.set_update_callback(self.ui.start_update)
            self._dashboard.set_realtime_phone_callbacks(
                self._realtime_phone_active, self._request_realtime_phone_text,
                audio_allowed=self._phone_audio_allowed, audio_command=self._request_realtime_phone_audio)
            self._keep_task(asyncio.create_task(self._dashboard.serve()))
            # Runs for the whole lifetime, not just inside an active session
            self._keep_task(asyncio.create_task(self._process_dashboard_commands()))
        except Exception as e:
            print(f"[Dashboard] Disabled: {e}")
            self._dashboard = None

        # One FRIDAY on every device: shared memory and the command mailbox in
        # the user's private gist (core/sync_hub.py). Off until set up.
        try:
            from core import sync_hub
            _loop = asyncio.get_running_loop()

            def _inject_remote(text, _loop=_loop):
                if self._dashboard is None:
                    raise RuntimeError("uzaktan komut kanalı kapalı")
                _loop.call_soon_threadsafe(self._dashboard._command_queue.put_nowait, text)
            def _on_owner(mine, name):
                self._yield_voice = not mine
                self.ui.write_log("SYS: Sesli yanıt bu bilgisayarda." if mine else
                                  f"SYS: Sesli yanıtı {name or 'başka bir cihaz'} veriyor — "
                                  f"burada sessizim, yazdıklarını yine yaparım.")
            sync_hub.on_owner_change(_on_owner)
            sync_hub.on_update(self.ui.start_update)
            try:
                from actions.reminder import on_shared_reminder
                sync_hub.on_reminder(on_shared_reminder)     # set on the phone → said here too
            except Exception as e:
                print(f"[Sync] shared reminders off: {e}")
            def _on_item(kind, target, title, text, ui=self.ui):
                # a picture, code or link another device sent to this computer
                if kind == "image":
                    ui.show_image(target, title)
                elif kind in ("code", "text"):
                    ui.show_content(title, text)
                ui.write_log(f"SYS: {title or target}")
            sync_hub.on_item(_on_item)
            if sync_hub.start(_inject_remote):
                print("[Sync] Shared memory and device mailbox are on.")
        except Exception as e:
            print(f"[Sync] Disabled: {e}")

        while True:
            lifecycle_mode = "unknown"
            lifecycle_phase = "connecting"
            try:
                lifecycle_mode = self._engine_mode()
                self._publish_engine_status(lifecycle_phase, lifecycle_mode)
                self._ensure_executor()
                print("[FRIDAY] Connecting...")
                self.ui.set_state("INITIALISING")
                # Pick the rung to open the conversation on. A model resting
                # off a quota limit is skipped; the name is published back to
                # LIVE_MODEL so plugins follow whatever is actually in use.
                global LIVE_MODEL
                LIVE_MODEL = _gemini.live_model()
                live_model = LIVE_MODEL
                print(f"[FRIDAY] Live model: {live_model}")

                realtime_mode = self._engine_mode() == "realtime"
                if realtime_mode:
                    self._resume_handle = None
                _resumed_with = self._resume_handle is not None

                # Decided BEFORE the config is built, because the tool
                # declarations depend on what the engine can serve. On a default
                # install this returns None in a few microseconds and nothing
                # below behaves any differently.
                self._engine_caps = self._resolve_engine_caps()
                if self._engine_caps is None and not _gemini_usable():
                    # Nothing can hold the conversation: Gemini has no key (or the
                    # user chose not to use it) and no local engine is set up.
                    # Connecting anyway failed with a bare KeyError every few
                    # seconds and told nobody anything.
                    if not getattr(self, "_no_engine_said", False):
                        self._no_engine_said = True
                        self.ui.write_log(
                            "SYS: No Gemini key and no local engine set up yet — open ⚙ → "
                            "ENGINE & PROVIDERS and choose MY OWN SETUP, or add a Gemini key.")
                    lifecycle_phase = "configuration"
                    self._publish_engine_status(lifecycle_phase, lifecycle_mode)
                    self.ui.set_state("SLEEPING")
                    await asyncio.sleep(5)
                    continue
                self._no_engine_said = False
                config = None if realtime_mode else self._build_config()

                # The conversation itself. `_open_session` gives back a Gemini
                # Live session or a local pipeline wearing the same interface —
                # the Live branch still builds a fresh client on every reconnect
                # to avoid stale HTTP state, and still asks for v1alpha when
                # proactive audio is on.
                async with (
                    self._open_session(live_model, config) as session,
                    asyncio.TaskGroup() as tg,
                ):
                    # Every user turn arms the stall watchdog. Wrapping the
                    # session once covers all eleven send sites — and every one
                    # added later — where instrumenting them by hand would work
                    # until somebody adds the twelfth and it silently is not
                    # covered. The wrapper is per-session, so it goes away with
                    # the session it belongs to.
                    realtime_mode = callable(getattr(session, "send_user_content", None))
                    lifecycle_mode = ("realtime" if realtime_mode else
                                      "pipeline" if self._engine is session else "gemini")
                    _orig_send = session.send_client_content

                    async def _send_and_arm(*a, **kw):
                        result = await _orig_send(*a, **kw)
                        self._arm_stall()
                        return result

                    if not realtime_mode:
                        session.send_client_content = _send_and_arm

                    self._session_realtime = realtime_mode
                    self.session          = session
                    self.audio_in_queue   = asyncio.Queue(maxsize=128)
                    self.out_queue        = asyncio.Queue(maxsize=200)
                    self._turn_done_event = asyncio.Event()
                    self._rx_deadline     = None

                    # Reset transient state that must not carry over from a previous session
                    self._pending_vision       = None
                    self._vision_cam_active    = False
                    self._vision_close_pending = False
                    self._vision_busy          = False
                    self._vision_last_time     = 0.0
                    self._interrupted          = False
                    self._goaway_pending       = False

                    lifecycle_phase = "ready"
                    self._publish_engine_status(lifecycle_phase, lifecycle_mode)
                    print("[FRIDAY] Connected.")
                    if _resumed_with:
                        # Say it plainly: the difference between "it reconnected"
                        # and "it reconnected and still knows what we were doing"
                        # is the whole point, and it is invisible otherwise.
                        self.ui.write_log("SYS: Reconnected — conversation restored.")

                    # Wake word: if enabled, come up ASLEEP (mic gated, silent)
                    # until the user says "Hey FRIDAY" or taps wake in the UI.
                    #
                    # Only on the FIRST connect of a run. A reconnect — a dropped
                    # network, the server rotating the connection — used to put an
                    # assistant the user was talking to back to sleep mid-sentence.
                    #
                    # And never asleep with nothing listening. When the detector
                    # could not start (the package missing for the Python this
                    # launch used, a model that will not load), the assistant used
                    # to sleep for good and only a button could wake it — which
                    # reads exactly as "the wake word stopped working after a
                    # restart". It stays awake now and says why.
                    first_connect = not getattr(self, "_connected_once", False)
                    if first_connect:
                        from memory.continuity import resume_text
                        try:
                            self.ui.show_content("Nerede kaldık", resume_text())
                        except Exception as exc:
                            self.ui.write_log(f"SYS: Hafıza gösterilemedi: {exc}")
                    self._connected_once = True
                    wake_ok = False
                    if self._wake_enabled:
                        # Off the event loop: the first model load takes seconds.
                        wake_ok = await asyncio.to_thread(self._ensure_wake_detector)
                        if not wake_ok:
                            self.ui.write_log(
                                "SYS: Wake word could not start — listening normally instead. "
                                "Turn WAKE WORD off and on in CONTROLS to set it up again.")
                    if self._snap_detector is not None:
                        self._awake = False
                        self.ui.set_state("SLEEPING")
                    elif self._wake_enabled and wake_ok and (first_connect or not self._awake):
                        self._awake = False
                        self.ui.set_state("SLEEPING")
                        self.ui.write_log("SYS: FRIDAY online — sleeping. Say 'Hey FRIDAY' to wake me.")
                    else:
                        self._awake = True
                        self.ui.set_state("LISTENING")
                        self.ui.write_log("SYS: FRIDAY online.")

                    # What this machine will not permit, said once, on screen.
                    #
                    # A Wayland session or a macOS without Accessibility cannot
                    # be typed into, clicked or captured — and the APIs report
                    # success regardless. Telling the user at startup turns
                    # "the assistant is broken" into one sentence they can act
                    # on, and it is said once per session rather than on every
                    # attempt.
                    if not self._platform_notes_shown:
                        self._platform_notes_shown = True
                        try:
                            from core import platform_support
                            for _line in platform_support.describe_for_user(
                                    platform_support.detect()):
                                self.ui.write_log(_line)
                        except Exception as _e:
                            print(f"[Platform] capability notes unavailable: {_e}")

                    if self._dashboard:
                        await self._dashboard.broadcast({"type": "status", "state": "active"})
                        self._dashboard.set_state("idle")

                    self._reconnect_event.clear()  # ignore requests from before this session
                    tg.create_task(self._watch_reconnect())
                    tg.create_task(self._watch_stall())
                    if self._outbox and not realtime_mode:
                        tg.create_task(self._flush_outbox())
                    tg.create_task(self._guarded(self._watch_updates))
                    tg.create_task(self._guarded(self._watch_habits))
                    tg.create_task(self._guarded(self._watch_away))
                    tg.create_task(self._guarded(self._drain_say))
                    tg.create_task(self._guarded(self._watch_vigil))
                    tg.create_task(self._guarded(self._watch_sentinel))
                    tg.create_task(self._send_realtime())
                    tg.create_task(self._listen_audio())
                    tg.create_task(self._receive_audio())
                    tg.create_task(self._play_audio())
                    tg.create_task(self._run_system_monitor())
                    if self._routines is None:
                        # Routines did not load: the fixed schedules they replaced.
                        tg.create_task(self._run_background_monitor())
                        tg.create_task(self._run_proactive_mode())
                    tg.create_task(self._run_sleep_watch())
                    if self._dashboard and not realtime_mode:
                        tg.create_task(self._relay_phone_audio())

                    # Bring a local engine's speech model up before anybody
                    # speaks. Measured: without it the FIRST sentence waits 8.9
                    # seconds and every one after it 1.2 — and eight seconds of
                    # nothing is how a working assistant gets reported broken.
                    if self._engine is not None:
                        tg.create_task(self._engine.warmup())

                    # Morning briefing — fires once per process launch (if enabled).
                    # Skipped in wake-word mode: it comes up asleep, and a briefing
                    # would mean talking while "asleep".
                    # With routines it is the "Opening briefing" routine, which
                    # keeps the same rules (first connect only, not asleep).
                    if self._routines is not None:
                        self._routines.session_started(self._awake)
                    elif not self._briefing_sent and get_brief_enabled() and self._awake:
                        self._briefing_sent = True
                        tg.create_task(self._send_startup_briefing())

            except KeyboardInterrupt:
                raise
            except SystemExit:
                raise
            except BaseException as e:
                # Catches both Exception and BaseExceptionGroup (Python 3.11+
                # TaskGroup raises BaseExceptionGroup when tasks are cancelled
                # externally, which `except Exception` would miss, letting the
                # exception escape the while-loop and causing asyncio.run() to
                # start shutdown — resulting in "executor after shutdown" errors).
                # Voluntary reconnect (voice change) — not an error. Rebuild the
                # session immediately with no backoff and no scary logs.
                if _is_reconnect_signal(e):
                    lifecycle_phase = "retry"
                    self._publish_engine_status(lifecycle_phase, lifecycle_mode)
                    print("[FRIDAY] Voluntary reconnect requested.")
                    if not _keep_context_of(e):
                        # A deliberate clean slate (voice change) — drop the
                        # handle so the next connect really does start empty.
                        self._resume_handle = None
                    self._conn_backoff = 0
                    continue

                lifecycle_phase = "error"
                self._publish_engine_status(lifecycle_phase, lifecycle_mode)

                # A resumption handle the server will not accept — expired, or
                # belonging to a session it has since dropped. Without this, the
                # same dead handle would be replayed on every retry and the
                # assistant would never come back at all: the feature meant to
                # survive a reconnect would be the thing preventing one. Drop it
                # once and let the next attempt start clean.
                if _resumed_with and (
                    "resum" in str(e).lower()
                    or "handle" in str(e).lower()
                    or "INVALID_ARGUMENT" in str(e)
                    or "NOT_FOUND" in str(e)
                ):
                    print("[FRIDAY] 🔗 Resumption handle rejected — starting a fresh session")
                    self.ui.write_log("SYS: Could not restore the conversation — starting fresh.")
                    self._resume_handle = None
                    self._conn_backoff = 0
                    continue

                if lifecycle_mode == "realtime":
                    self.ui.write_log(f"SYS: Realtime bağlantısı tamamlanmadı ({type(e).__name__}); Gemini'ye geçilmedi.")
                    self.ui.set_state("SLEEPING")
                    await asyncio.sleep(5)
                    continue

                err_str = str(e)
                print(f"[FRIDAY] Error ({type(e).__name__}): {e}")
                traceback.print_exc()

                # Out of quota, or this model is not available to this key —
                # step down the ladder and reconnect straight away. This is the
                # difference between "FRIDAY is quieter today" and "FRIDAY does
                # not start today": one model means one daily limit, and the
                # limit always arrives mid-conversation.
                if _gemini.note_live_failure(live_model, err_str):
                    nxt = _gemini.live_model()
                    self.ui.write_log(
                        f"SYS: Switching to {nxt.split('/')[-1]} — the previous "
                        f"model is out of quota."
                        if nxt != live_model else
                        "SYS: Every live model is rate-limited — retrying.")
                    self._conn_backoff = 0 if nxt != live_model else 15
                    if nxt == live_model:
                        await asyncio.sleep(self._conn_backoff)
                    continue

                # Turn-taking / media / thinking knobs rejected by the server
                # (preview API drift) — drop them first, because they are the
                # newest fields and the cheapest to lose. Proactive audio is
                # tried again on the next pass if the error persists.
                if self._tuned_live and (
                    "INVALID_ARGUMENT" in err_str
                    or "Unknown name" in err_str
                    or "unexpected keyword" in err_str
                    or "realtime_input" in err_str.lower()
                    or "media_resolution" in err_str.lower()
                    or "thinking" in err_str.lower()
                ):
                    self._tuned_live = False
                    print("[FRIDAY] Live tuning rejected — reconnecting without it.")
                    continue

                # Proactive audio rejected by the server (preview API drift) —
                # drop it and reconnect with the plain config.
                if self._enhanced_live and (
                    "INVALID_ARGUMENT" in err_str
                    or "proactiv" in err_str.lower()
                    or "Unknown name" in err_str
                    or "unexpected keyword" in err_str
                ):
                    self._enhanced_live = False
                    self.ui.write_log(
                        "SYS: Proactive audio unavailable — reconnecting without it."
                    )
                    continue

                # Invalid API key — stop hammering the API, prompt re-configuration
                if "API key not valid" in err_str or "1007" in err_str:
                    lifecycle_phase = "configuration"
                    self._publish_engine_status(lifecycle_phase, lifecycle_mode)
                    self.ui.write_log("ERR: API key invalid — please re-enter your key.")
                    self.ui.set_state("SLEEPING")
                    self.ui.prompt_reconfig()
                    while not self.ui._win._ready:
                        await asyncio.sleep(1)
                    print("[FRIDAY] New API key saved — reconnecting...")
                    self._conn_backoff = 3
                    continue

                # Network / timeout errors — log clearly and back off
                is_net_err = any(k in err_str for k in (
                    "TimeoutError", "timed out", "getaddrinfo", "CancelledError",
                    "ConnectionRefusedError", "OSError", "Cannot connect",
                ))
                if is_net_err:
                    _conn_backoff = min(getattr(self, "_conn_backoff", 3) * 2, 60)
                    self._conn_backoff = _conn_backoff
                    self.ui.write_log(
                        f"NET: Connection failed — retrying in {_conn_backoff}s. "
                        "(a VPN may be required)"
                    )
                else:
                    self._conn_backoff = 3
            finally:
                self.session = None
                self._session_realtime = False
                if lifecycle_phase in ("connecting", "ready"):
                    self._publish_engine_status("offline", lifecycle_mode)
                # Only save if there was a real conversation (≥3 turns)
                if len(self._session_log) >= 3 and not locals().get("realtime_mode", False):
                    self._keep_task(asyncio.create_task(self._save_session_summary()))

            self.set_speaking(False)
            self.ui.set_state("SLEEPING")

            if self._dashboard:
                await self._dashboard.broadcast({"type": "status", "state": "sleeping"})
                self._dashboard.set_state("sleeping")

            delay = getattr(self, "_conn_backoff", 3)
            self._publish_engine_status("retry", lifecycle_mode)
            print(f"[FRIDAY] Reconnecting in {delay}s...")
            await asyncio.sleep(delay)

def _exit_process(code: int = 0) -> None:
    """End the process on purpose, after the atexit handlers.

    A normal interpreter exit waits on every worker thread still inside a tool —
    a plugin loop, a long download — so the window could close while the process
    stayed behind. The atexit handlers still run first: plugins hand things back
    there (cloud_agent returns Telegram to the server)."""
    import atexit
    import os as _os
    try:
        atexit._run_exitfuncs()
    except Exception:
        pass
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:
        pass
    _os._exit(code)


def main():
    try:                                   # everything printed and every crash, kept on disk
        from core import logbook
        print(f"[FRIDAY] Günlük: {logbook.install()}")
    except Exception as exc:
        print(f"[FRIDAY] Günlük dosyası açılamadı: {exc}")
    ui = FridayUI("face.png")
    # Observe very short-lived Qt dialogs and native console windows. This
    # never opens its own window, and makes otherwise invisible flickers
    # identifiable in FRIDAY's activity log and the local window_flash.log.
    try:
        from core.window_flash import start as start_flash_diagnostics
        start_flash_diagnostics(ui._app, ui._win, notify=ui.write_log)
    except Exception as exc:
        print(f"[window-flash] diagnostics unavailable: {type(exc).__name__}")
    from core.workspace_service import Controller, bind
    from memory.continuity import recover_jobs
    try:
        recover_jobs()
        ui._jobs_recovered = True
    except Exception as exc:
        ui.write_log(f"SYS: Görev günlüğü okunamadı: {exc}")
    second_brain = Controller(ui, ready=lambda: ui._win._ready)
    bind(second_brain)
    ui._win._brain_controller = second_brain
    ui._app.aboutToQuit.connect(second_brain.stop)
    # FRIDAY starts lazily when its panel opens; voice startup remains independent.
    holder: dict = {}

    def runner():
        ui.wait_for_api_key()
        aether = FridayLive(ui)
        holder["aether"] = aether
        try:
            asyncio.run(aether.run())
        except KeyboardInterrupt:
            print("\n🔴 Shutting down...")

    threading.Thread(target=runner, daemon=True).start()
    ui.root.mainloop()

    # os._exit below bypasses Python's usual wait for non-daemon threads.
    # The Qt loop has ended, but the updater may still be replacing files.
    worker = getattr(ui._win, "_update_worker", None)
    if worker is not None:
        worker.join()

    # The window is closed: write the session summary, stop the engines, go.
    aether = holder.get("aether")
    if aether is not None:
        try:
            aether.finish()
        except Exception as e:
            print(f"[FRIDAY] finish: {e!r}")
    _exit_process(75 if getattr(ui._win, "_restart_requested", False) else 0)

# Compatibility with existing integrations.
def __getattr__(name):
    from core.identity import LEGACY_LIVE_CLASS
    if name == LEGACY_LIVE_CLASS:
        return FridayLive
    raise AttributeError(name)

if __name__ == "__main__":
    main()
