import functools
import json
import os
import sys
import time
import tempfile
from contextlib import contextmanager, ExitStack
from pathlib import Path
from memory.process_lock import FileRLock
from memory import secret_storage as _storage

def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

BASE_DIR    = get_base_dir()
CONFIG_DIR  = BASE_DIR / "config"
CONFIG_FILE = CONFIG_DIR / "api_keys.json"

def ensure_config_dir() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)

def config_exists() -> bool:
    return CONFIG_FILE.exists()


# ── Reading and writing the file ─────────────────────────────────────────────
# Many threads use this file at once: the interface, the conversation loop,
# plugins polling a server, background tasks. Every setter read the file,
# changed one key and rewrote it IN PLACE, which failed two ways:
#
#   * a reader that arrived mid-write saw half a file, parsed nothing, and
#     treated every setting as unset — wake word off, no key, Gemini mode;
#   * a SETTER that arrived mid-write did the same, then wrote its one key into
#     an otherwise empty dict — erasing every other setting for good.
#
# Writes now go to a temporary file that replaces the real one in a single step,
# so a reader sees the old file or the new one and never half of either, and
# setters in cooperating local processes take turns across the whole change.
_lock = FileRLock(lambda: CONFIG_FILE.with_name(CONFIG_FILE.name + ".lock"))


def _locked(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with _lock:
            return fn(*args, **kwargs)
    return wrapper


def _backup_file() -> Path:
    return CONFIG_FILE.with_name(CONFIG_FILE.name + ".bak")


def _from_backup() -> dict | None:
    """The last good settings (kept before every write) — keys and all."""
    try:
        data = _storage.read_document(_backup_file())
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


@contextmanager
def _staged_config(path, data):
    temporary = None
    try:
        # Encryption finishes before any staging file is opened. Plaintext
        # credentials must never be written to a protected mode's temp file.
        stored = _storage.encode(data)
        # api_keys.json.* is already ignored by Git, including while staged.
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                dir=path.parent, prefix=path.name + ".", suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(stored, handle, indent=4)
            handle.flush()
            os.fsync(handle.fileno())
        yield temporary
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _replace_config(temporary, target):
    for attempt in range(20):
        try:
            os.replace(temporary, target)
            return
        except PermissionError:
            # Windows: an antivirus scan or a reader can hold the file for a
            # moment. Worth a short wait, never a lost setting.
            if attempt == 19:
                raise
            time.sleep(0.05)


def _atomic_config(path, data):
    with _staged_config(path, data) as temporary:
        _replace_config(temporary, path)


def _write_config(data: dict) -> None:
    data = _purged_abacus_data(data)
    ensure_config_dir()
    previous = None
    if CONFIG_FILE.exists():
        try:
            previous = _storage.read_document(CONFIG_FILE)
        except (OSError, ValueError):
            pass  # A damaged primary must not replace a valid backup.
    inherited_backup = _from_backup()
    if (_storage.protected(data) or (previous is not None and _storage.protected(previous))
            or (inherited_backup is not None and _storage.protected(inherited_backup))):
        data = dict(data, **{_storage.MARKER: dict(_storage.POLICY)})
        if previous is not None:
            previous = dict(previous, **{_storage.MARKER: dict(_storage.POLICY)})
    with _staged_config(CONFIG_FILE, data) as temporary:
        if isinstance(previous, dict):
            _atomic_config(_backup_file(), _purged_abacus_data(previous))
        _replace_config(temporary, CONFIG_FILE)


def read_config(path=None) -> dict:
    """Read-only settings/backup access for consumers, including protected fields."""
    return _storage.read_settings(CONFIG_FILE if path is None else path)


@_locked
def configure_credential_storage(enabled: bool) -> bool:
    """Explicit local opt-in/out. Preserve primary and backup values separately."""
    if enabled and not _storage.available():
        raise _storage.StorageError('Credential protection is available only on Windows')
    primary = _storage.read_document(CONFIG_FILE)
    backup_path = _backup_file()
    backup = _storage.read_document(backup_path) if backup_path.exists() else dict(primary)
    if (_storage.protected(primary) == enabled and _storage.protected(backup) == enabled
            and backup_path.exists()):
        return False
    def changed(data):
        result = dict(data)
        if enabled:
            result[_storage.MARKER] = dict(_storage.POLICY)
        else:
            result.pop(_storage.MARKER, None)
        return result
    # Stage both complete files first. No plaintext staging files when enabling.
    with ExitStack() as stack:
        staged_primary = stack.enter_context(_staged_config(CONFIG_FILE, changed(primary)))
        staged_backup = stack.enter_context(_staged_config(backup_path, changed(backup)))
        _replace_config(staged_backup, backup_path)
        _replace_config(staged_primary, CONFIG_FILE)
    return True


def credential_storage_status() -> dict:
    def state(path):
        if not path.exists():
            return 'missing'
        return 'windows-dpapi' if _storage.protected(_storage.read_document(path)) else 'plaintext'
    return {'primary': state(CONFIG_FILE), 'backup': state(_backup_file()),
            'native_protection_available': _storage.available()}


def _read_for_write() -> dict:
    """The current settings, for a setter to change one of them.

    A file that exists but cannot be parsed is set aside as
    api_keys.json.broken-<time> rather than silently replaced by one key — it
    may be a hand edit with a missing comma, and it still holds the user's key."""
    if not CONFIG_FILE.exists():
        return _from_backup() or {}
    last = None
    for _ in range(3):
        try:
            data = _storage.read_document(CONFIG_FILE)
            if not isinstance(data, dict):
                raise ValueError("Settings file must contain a JSON object")
            return data
        except (OSError, ValueError) as e:
            last = e
            time.sleep(0.05)
    backup = CONFIG_FILE.with_name(f"{CONFIG_FILE.name}.broken-{time.time_ns()}")
    try:
        os.replace(CONFIG_FILE, backup)
        print(f"[Config] api_keys.json could not be read ({last}) - kept as {backup.name}")
    except Exception:
        pass
    good = _from_backup()
    if good is not None:
        print("[Config] Settings restored from the last good copy")
        return good
    return {}

@_locked
def save_api_keys(gemini_api_key: str) -> None:
    ensure_config_dir()

    data = _read_for_write()

    data["gemini_api_key"] = gemini_api_key.strip()
    if data["gemini_api_key"]:
        data.pop("local_only", None)     # a key given is a choice to use Gemini again
    _write_config(data)

def normalized_assistant_name(value):
    """FRIDAY is the single assistant identity, including upgraded settings."""
    return "FRIDAY"

def _normalize_identity(data):
    data = _purged_abacus_data(data) if isinstance(data, dict) else {}
    if isinstance(data, dict) and "assistant_name" in data:
        data["assistant_name"] = normalized_assistant_name(data["assistant_name"])
    return data if isinstance(data, dict) else {}


def load_api_keys() -> dict:
    if not CONFIG_FILE.exists():
        return _normalize_identity(_from_backup())
    for attempt in range(3):
        try:
            data = _storage.read_document(CONFIG_FILE)
            if not isinstance(data, dict):
                raise ValueError("Settings file must contain a JSON object")
            return _normalize_identity(data)
        except _storage.StorageError:
            raise  # Never turn a locked/unreadable vault into fresh empty settings.
        except Exception as e:
            if attempt == 2:
                # Plain text: an emoji here raised UnicodeEncodeError on a
                # Windows console, turning a failed read into a crash.
                print(f"[Config] Failed to load api_keys.json: {e}")
                good = _from_backup()            # the key and settings from the last good copy
                if good is not None:
                    print("[Config] Using the last good copy of the settings")
                    return _normalize_identity(good)
                return {}
            time.sleep(0.05)
    return {}

def get_gemini_key() -> str | None:
    return load_api_keys().get("gemini_api_key")

def is_configured() -> bool:
    key = get_gemini_key()
    return bool(key and len(key) > 15)


def get_assistant_name() -> str:
    """Return the configured assistant name, or 'FRIDAY' if not set."""
    return load_api_keys().get("assistant_name", "FRIDAY") or "FRIDAY"


def get_user_name() -> str:
    """Return the configured user name for addressing."""
    return load_api_keys().get("user_name", "")


@_locked
def save_assistant_config(assistant_name: str, user_name: str) -> None:
    """Persist assistant name and user name to config."""
    ensure_config_dir()
    data = _read_for_write()
    data["assistant_name"] = normalized_assistant_name(assistant_name)
    data["user_name"] = user_name.strip()
    _write_config(data)


# ── Assistant voice ──────────────────────────────────────────────────────────
# Gemini Live prebuilt voices. Names are proper nouns — identical in every
# language, so this list is safe to show verbatim in any locale.
AVAILABLE_VOICES = ["Charon", "Puck", "Kore", "Fenrir", "Aoede"]
DEFAULT_VOICE    = "Aoede"


def get_voice() -> str:
    """Return the configured Live voice, falling back to the default if unset
    or if the stored value is not a voice we recognise."""
    v = load_api_keys().get("voice_name", DEFAULT_VOICE) or DEFAULT_VOICE
    return v if v in ("Aoede", "Kore") else DEFAULT_VOICE


@_locked
def save_voice(voice_name: str) -> None:
    """Persist the chosen Live voice. Unknown names collapse to the default so a
    bad value can never reach the API and break the session."""
    ensure_config_dir()
    data = _read_for_write()
    v = (voice_name or "").strip()
    data["voice_name"] = v if v in AVAILABLE_VOICES else DEFAULT_VOICE
    _write_config(data)


def get_wake_word_enabled() -> bool:
    """Whether local wake-word gating is on (assistant sleeps until 'Hey FRIDAY')."""
    return load_api_keys().get("wake_word_enabled", False)


@_locked
def save_wake_word_enabled(enabled: bool) -> None:
    ensure_config_dir()
    data = _read_for_write()
    data["wake_word_enabled"] = bool(enabled)
    _write_config(data)


def get_push_to_talk_enabled() -> bool:
    """Hold-a-key-to-speak. When on, the mic is closed unless the chord is held."""
    return load_api_keys().get("push_to_talk_enabled", False)


def save_push_to_talk_enabled(enabled: bool) -> None:
    _save_flag("push_to_talk_enabled", enabled)


HUD_STYLES = ("core", "face")


def get_hud_style() -> str:
    """Which centrepiece the HUD draws: the animated head, or the reactor core.

    Taste, not capability — both render in the same software painter and cost
    about the same. Defaults to the animated reactor; the user can choose the code-rendered
    female hologram in Controls and the choice persists after a restart.
    """
    v = str(load_api_keys().get("hud_style", "core")).strip().lower()
    return v if v in HUD_STYLES else "core"


def save_hud_style(style: str) -> None:
    s = str(style or "").strip().lower()
    _save_flag("hud_style", s if s in HUD_STYLES else "core")


def get_ui_scale() -> float:
    """How much larger than designed the whole interface is drawn, or 0 for
    'work it out from the screen'.

    Read once, before the window exists — Qt only takes a scale factor at
    start-up, so a change here applies on the next launch."""
    try:
        v = float(load_api_keys().get("ui_scale", 0) or 0)
    except (TypeError, ValueError):
        return 0.0
    return min(v, 3.0) if v >= 0.5 else 0.0


def save_ui_scale(scale: float) -> None:
    _save_flag("ui_scale", float(scale or 0))


# ── Live-session tuning ──────────────────────────────────────────────────────
# Everything here is optional and has a working default, so an untouched
# config behaves exactly like a configured one. Each value is also a way out:
# if a future model dislikes one of these, set it back and nothing else changes.

def get_thinking_enabled() -> bool:
    """Whether the Live model may spend tokens thinking before it answers.

    Off by default. A voice assistant is judged on how fast it starts talking,
    and the reasoning that actually needs deliberation in this app is delegated
    to the planning tools, which run on a separate non-Live model.
    """
    return bool(load_api_keys().get("thinking_enabled", False))


def save_thinking_enabled(enabled: bool) -> None:
    _save_flag("thinking_enabled", enabled)


def get_turn_tuning() -> dict:
    """How eagerly the server decides you have stopped speaking.

    OFF by default, and that default was earned. Cutting turns shorter looks
    like a free speed win and is not: proactive audio has to judge whether an
    utterance was even addressed to the assistant, and a turn clipped early
    gives it less to judge, so it stays quiet — and the reply to your first
    sentence only arrives once your second one has given it enough context.
    That reads as the assistant being a turn behind, which is far worse than
    the fraction of a second the tuning saves.

    Turn it on with "turn_tuning": {"enabled": true} if your own microphone and
    speaking pace suit it. `silence_ms` is the one that is felt: the pause the
    server sits through before accepting your turn is over.
    """
    cfg = load_api_keys().get("turn_tuning")
    cfg = cfg if isinstance(cfg, dict) else {}

    def _int(key, default, lo, hi):
        try:
            return max(lo, min(hi, int(cfg.get(key, default))))
        except (TypeError, ValueError):
            return default

    return {
        "enabled":    bool(cfg.get("enabled", False)),
        "silence_ms": _int("silence_ms", 550, 200, 3000),
        "prefix_ms":  _int("prefix_ms", 150, 0, 1000),
        # "high" = quicker to decide speech has ended.
        "end_sensitivity":   str(cfg.get("end_sensitivity", "high")).lower(),
        "start_sensitivity": str(cfg.get("start_sensitivity", "default")).lower(),
    }


@_locked
def save_turn_tuning(values: dict) -> None:
    ensure_config_dir()
    data = _read_for_write()
    cur = data.get("turn_tuning")
    cur = dict(cur) if isinstance(cur, dict) else {}
    cur.update(values or {})
    data["turn_tuning"] = cur
    _write_config(data)


def get_proactive_audio_enabled() -> bool:
    """Whether the model gets to decide an utterance was not aimed at it and
    stay quiet.

    On by default — it is what stops the assistant answering the room. But it
    is also the first thing to switch off if replies ever seem to arrive a turn
    late: what looks like lag is usually the model having judged your previous
    sentence as not addressed to it, and only changing its mind once the next
    one arrives.
    """
    return bool(load_api_keys().get("proactive_audio", True))


def save_proactive_audio_enabled(enabled: bool) -> None:
    _save_flag("proactive_audio", enabled)


MEDIA_RESOLUTIONS = ("default", "low", "medium", "high")


def get_media_resolution() -> str:
    """How finely the model tokenises the screenshots and camera frames it is
    sent. 'medium' keeps on-screen text readable at a fraction of the tokens a
    full-resolution frame costs; 'low' is cheaper still but starts losing small
    text, which is most of what screen captures are for."""
    v = str(load_api_keys().get("media_resolution", "medium")).strip().lower()
    return v if v in MEDIA_RESOLUTIONS else "medium"


def save_media_resolution(value: str) -> None:
    v = str(value or "").strip().lower()
    _save_flag("media_resolution", v if v in MEDIA_RESOLUTIONS else "medium")


@_locked
def _save_flag(key: str, value) -> None:
    """Read-modify-write one key without disturbing the rest of the config."""
    ensure_config_dir()
    data = _read_for_write()
    data[key] = bool(value) if isinstance(value, bool) else value
    _write_config(data)


def get_brief_enabled() -> bool:
    return load_api_keys().get("morning_brief_enabled", True)


@_locked
def save_brief_enabled(enabled: bool) -> None:
    ensure_config_dir()
    data = _read_for_write()
    data["morning_brief_enabled"] = enabled
    _write_config(data)


# ── Audio devices ────────────────────────────────────────────────────────────
# Stored as device NAMES, not sounddevice indices. Indices shift every time a
# USB device is plugged in or removed, so a saved index silently starts pointing
# at a different microphone. The empty string means "system default", which is
# both the factory setting and what an unresolvable saved device falls back to —
# so unplugging a headset degrades to the built-in speakers instead of crashing.

@_locked
def _patch_config(**fields) -> None:
    """Read-modify-write one or more keys in api_keys.json.

    Every setter in this file open-coded this. Collapsing it here means a new
    setting is one line, and there is one place where a corrupt config file is
    handled instead of nine."""
    ensure_config_dir()
    data = _read_for_write()
    data.update(fields)
    _write_config(data)


def update_config(**fields) -> None:
    """Set one or more top-level settings, leaving every other one as it is.
    For code outside this file that used to rewrite api_keys.json itself."""
    _patch_config(**fields)


def get_hardware_model_sharing() -> bool:
    """Require current primary opt-in; an old backup must not restore consent."""
    try:
        data = _storage.read_document(CONFIG_FILE)
    except (OSError, ValueError, _storage.StorageError):
        return False
    return isinstance(data, dict) and data.get("hardware_model_sharing") is True


def save_hardware_model_sharing(enabled: bool) -> None:
    _patch_config(hardware_model_sharing=enabled is True)


def get_cognitive_review_sharing() -> bool:
    """A stale backup must never restore permission to disclose task results."""
    try:
        data = _storage.read_document(CONFIG_FILE)
    except (OSError, ValueError, _storage.StorageError):
        return False
    return isinstance(data, dict) and data.get("cognitive_review_sharing") is True


def save_cognitive_review_sharing(enabled: bool) -> None:
    _patch_config(cognitive_review_sharing=enabled is True)


def get_input_device() -> str:
    """Microphone device name, or '' for the system default."""
    return (load_api_keys().get("input_device", "") or "").strip()


def save_input_device(name: str) -> None:
    _patch_config(input_device=(name or "").strip())


def get_output_device() -> str:
    """Speaker device name, or '' for the system default."""
    return (load_api_keys().get("output_device", "") or "").strip()


def save_output_device(name: str) -> None:
    _patch_config(output_device=(name or "").strip())


def get_plugin_enabled(plugin_name: str) -> bool:
    """Plugins are enabled by default the moment they're discovered (opt-out model)."""
    return load_api_keys().get("plugins_enabled", {}).get(plugin_name, True)


# ── Per-plugin settings ("tokens" / connection details) ───────────────────────
# Generic store so a plugin can declare its own config fields (PLUGIN_SETTINGS)
# and the settings UI renders + persists them WITHOUT any core edit — keeping the
# drop-in model intact. Values live under plugin_config[<namespace>][<key>].
# A namespace defaults to the plugin name, but a suite of plugins (e.g. the
# several printer plugins) can share ONE namespace.
def get_plugin_config(namespace: str) -> dict:
    """All stored values for a namespace (empty dict if none set yet)."""
    cfg = load_api_keys().get("plugin_config")
    val = cfg.get(namespace) if isinstance(cfg, dict) else None
    values = dict(val) if isinstance(val, dict) else {}
    if namespace == "coding":
        return {k: v for k, v in values.items() if not str(k).casefold().startswith("deepseek")}
    return values


def get_plugin_setting(namespace: str, key: str, default=None):
    """A single value from a namespace, or `default` if unset."""
    return get_plugin_config(namespace).get(key, default)


@_locked
def save_plugin_config(namespace: str, values: dict) -> None:
    """Merge `values` into a namespace's stored config (read-modify-write, like
    every other helper here). Only the provided keys are touched."""
    ensure_config_dir()
    data = _read_for_write()
    pc = data.get("plugin_config")
    if not isinstance(pc, dict):
        pc = {}
    cur = pc.get(namespace)
    if not isinstance(cur, dict):
        cur = {}
    if namespace == "coding":
        cur = {k: v for k, v in cur.items()
               if not str(k).casefold().startswith("deepseek")}
        values = {k: v for k, v in (values or {}).items()
                  if not str(k).casefold().startswith("deepseek")}
    cur.update(values)
    pc[namespace] = cur
    data["plugin_config"] = pc
    _write_config(data)


@_locked
def save_plugin_enabled(plugin_name: str, enabled: bool) -> None:
    ensure_config_dir()
    data = _read_for_write()
    plugins_cfg = data.get("plugins_enabled")
    if not isinstance(plugins_cfg, dict):
        plugins_cfg = {}
    plugins_cfg[plugin_name] = enabled
    data["plugins_enabled"] = plugins_cfg
    _write_config(data)

# ── Providers: local STT/LLM/TTS and non-Gemini APIs ─────────────────────────
# Stored here rather than in a file of their own, for the same reason plugin
# settings are: one config to back up, one already in .gitignore, one place a
# user knows to look.
#
# The important property is what happens when nobody has configured anything.
# `get_provider_mode()` returns "gemini" on a config that has never heard of
# providers, and every caller checks that BEFORE importing the providers
# package — so an ordinary install never executes a line of it. This is the
# whole basis of the claim that the folder costs nothing when unused.
PROVIDER_MODE_GEMINI = "gemini"      # the conversation runs on the Live API
PROVIDER_MODE_PIPELINE = "pipeline"  # STT -> LLM -> TTS, assembled from providers
PROVIDER_MODE_REALTIME = "realtime"  # explicit OpenAI cloud voice preview


def _upgrade_ids(block: dict) -> dict:
    """Give every catalog service its own id and its own stored settings.

    One provider serves Ollama, OpenAI, MiniMax and a dozen more, and they used
    to share ONE block of settings under "openai_compat" — so the fallback and
    ② THINKING could not be two different services, picking one overwrote the
    other's address, and an API key typed for MiniMax was sent to OpenAI after
    a switch. Each service is now "<provider>@<entry>", e.g.
    "openai_compat@minimax", with settings of its own.

    An older config is converted as it is read, not by a migration step: the
    shared block moves to the service its "catalog" key names (its key belonged
    to that service and nothing else), and every reference to it follows.
    Writing the providers block back persists it; until then nothing on disk
    changes."""
    creds = block.get("creds")
    if not isinstance(creds, dict):
        return block
    creds = dict(creds)
    moved: dict = {}
    for pid, cfg in list(creds.items()):
        if "@" in pid or not isinstance(cfg, dict):
            continue
        eid = str(cfg.get("catalog") or "").strip()
        if not eid:
            continue
        new = f"{pid}@{eid}"
        creds.setdefault(new, dict(cfg))
        del creds[pid]
        moved[pid] = new
    if not moved:
        return block
    block = dict(block)
    block["creds"] = creds
    pipe = block.get("pipeline")
    if isinstance(pipe, dict):
        block["pipeline"] = {k: moved.get(v, v) for k, v in pipe.items()}
    for key in ("sidecar", "coding"):
        if block.get(key) in moved:
            block[key] = moved[block[key]]
    return block


def _without_deepseek(block: dict) -> dict:
    """Eski DeepSeek ayarları hiçbir aktif sağlayıcıya yönlenmesin.

    Yalnızca DeepSeek servislerini, bağlantılarını ve seçili model id'lerini
    ayıklar. Diğer sağlayıcıların gizli anahtarlarını ve tercihlerini korur.
    Kayda yazma işlemleri sırasında da bu filtre uygulanır.
    """
    block = dict(block or {})
    creds = block.get("creds")
    if not isinstance(creds, dict):
        creds = {}

    def old_service(pid, settings=None) -> bool:
        pid = str(pid or "").casefold()
        if "deepseek" in pid:
            return True
        if not isinstance(settings, dict):
            return False
        return (str(settings.get("catalog") or "").casefold() == "deepseek"
                or "api.deepseek.com" in str(settings.get("base_url") or "").casefold())

    removed = {pid for pid, values in creds.items() if old_service(pid, values)}
    block["creds"] = {pid: values for pid, values in creds.items() if pid not in removed}
    for key in ("sidecar", "coding"):
        if block.get(key) in removed or old_service(block.get(key)):
            block[key] = ""
    pipe = block.get("pipeline")
    if isinstance(pipe, dict):
        updated = dict(pipe)
        for slot, value in updated.items():
            if value in removed or old_service(value):
                updated[slot] = ""
                if slot == "llm" and block.get("mode") != PROVIDER_MODE_REALTIME:
                    block["mode"] = PROVIDER_MODE_GEMINI
        block["pipeline"] = updated
    return block



def _purged_deepseek_data(data: dict) -> dict:
    """Yalnızca kaldırılan sağlayıcının anahtar/ayarlarını temizle."""
    data = dict(data or {})
    data.pop("deepseek_api_key", None)
    data.pop("deepseek_key", None)
    pc = data.get("plugin_config")
    if isinstance(pc, dict):
        pc = dict(pc)
        pc.pop("deepseek", None)
        coding = pc.get("coding")
        if isinstance(coding, dict):
            pc["coding"] = {
                key: value for key, value in coding.items()
                if not str(key).casefold().startswith("deepseek")
            }
        data["plugin_config"] = pc
    providers = data.get("providers")
    if isinstance(providers, dict):
        data["providers"] = _without_deepseek(_upgrade_ids(dict(providers)))
    return data


@_locked
def purge_deepseek_settings() -> bool:
    """FRIDAY'ın kaldırılan DeepSeek ayarlarını bir kez yerel dosyadan temizle.

    Başka modellerin anahtarlarına veya uygulama ayarlarına dokunmaz.
    Kullanıcının eski yedek dosyasında da kaldırılan anahtar kalmamasını sağlar.
    """
    if not CONFIG_FILE.exists():
        return False
    data = _read_for_write()
    cleaned = _purged_deepseek_data(data)
    changed = cleaned != data
    if changed:
        _write_config(cleaned)
    backup = _backup_file()
    if backup.exists():
        try:
            original = _storage.read_document(backup)
            if isinstance(original, dict):
                safe = _purged_deepseek_data(original)
                if safe != original:
                    _atomic_config(backup, safe)
        except (OSError, ValueError, TypeError):
            pass  # Hatalı yedek dosyayı silmeyelim.
    return changed


def _without_abacus(block: dict) -> dict:
    from core.retired_providers import is_retired_provider
    block = dict(block or {})
    creds = block.get("creds")
    creds = creds if isinstance(creds, dict) else {}
    removed = {pid for pid, values in creds.items() if is_retired_provider(pid, values)}
    if removed:
        block["creds"] = {pid: values for pid, values in creds.items() if pid not in removed}
    for key in ("sidecar", "coding"):
        if (isinstance(block.get(key), str) and block.get(key) in removed) or is_retired_provider(block.get(key)):
            block[key] = ""
    pipe = block.get("pipeline")
    if isinstance(pipe, dict):
        block["pipeline"] = {slot: "" if (isinstance(value, str) and value in removed) or is_retired_provider(value) else value
                             for slot, value in pipe.items()}
    return block


def _purged_abacus_data(data: dict) -> dict:
    from core.retired_providers import is_retired_provider
    data = dict(data or {})
    for key in ("abacus_api_key", "abacus_key", "abacus_ai_key", "routellm_api_key", "abacus_config"):
        data.pop(key, None)
    pc = data.get("plugin_config")
    if isinstance(pc, dict):
        pc = {key: value for key, value in pc.items() if not is_retired_provider(key)}
        coding = pc.get("coding")
        if isinstance(coding, dict):
            pc["coding"] = {key: value for key, value in coding.items()
                            if not str(key).casefold().startswith(("abacus_", "routellm_"))}
        data["plugin_config"] = pc
    block = data.get("providers")
    if isinstance(block, dict):
        block = dict(block)
        old_llm = (block.get("pipeline") or {}).get("llm") if isinstance(block.get("pipeline"), dict) else None
        clean = _without_abacus(block)
        if (old_llm and not (clean.get("pipeline") or {}).get("llm") and
                data.get("gemini_api_key") and not data.get("local_only") and
                block.get("mode") == PROVIDER_MODE_PIPELINE):
            clean["mode"] = PROVIDER_MODE_GEMINI
        data["providers"] = clean
    return data


@_locked
def purge_abacus_settings() -> bool:
    """Remove only retired credentials, including the last valid backup."""
    changed = False
    if CONFIG_FILE.exists():
        data = _read_for_write()
        clean = _purged_abacus_data(data)
        if clean != data:
            _write_config(clean)
            changed = True
    backup = _backup_file()
    if backup.exists():
        try:
            original = _storage.read_document(backup)
            if isinstance(original, dict):
                clean = _purged_abacus_data(original)
                if clean != original:
                    _atomic_config(backup, clean)
                    changed = True
        except (OSError, ValueError, TypeError):
            pass  # Preserve malformed files for manual recovery, never delete them.
    return changed


def get_providers() -> dict:
    """Aktif sağlayıcılar (kaldırılan DeepSeek ayarları hariç)."""
    val = _purged_abacus_data(load_api_keys()).get("providers")
    if not isinstance(val, dict):
        return {}
    return _without_deepseek(_upgrade_ids(dict(val)))


def get_provider_mode() -> str:
    """Which engine holds the conversation. Defaults to Gemini Live."""
    mode = str(get_providers().get("mode", "") or "").strip().lower()
    return mode if mode in (PROVIDER_MODE_GEMINI, PROVIDER_MODE_PIPELINE, PROVIDER_MODE_REALTIME) \
        else PROVIDER_MODE_GEMINI


def get_provider_config(provider_id: str) -> dict:
    """Stored settings for one provider — address, model, key, limits."""
    creds = get_providers().get("creds")
    val = creds.get(provider_id) if isinstance(creds, dict) else None
    return dict(val) if isinstance(val, dict) else {}


def get_pipeline() -> dict:
    """Which provider fills each slot of the pipeline engine."""
    val = get_providers().get("pipeline")
    return dict(val) if isinstance(val, dict) else {}


def get_sidecar_provider() -> str:
    """The provider id used for one-shot calls when Gemini cannot answer them,
    or '' for none.

    Separate from the conversation on purpose: these are different jobs with
    different failure modes. Gemini's Live quota and its text quota are separate
    pools, and on the free tier it is the text pool that runs out first — which
    kills document reading, screen reasoning and code generation while the
    conversation carries on. Being able to point only those at another model,
    without changing the voice at all, is the cheapest useful thing this whole
    folder does.
    """
    return str(get_providers().get("sidecar", "") or "").strip()


@_locked
def _patch_providers(**fields) -> None:
    p = get_providers()
    p.update(fields)
    _patch_config(providers=_without_deepseek(p))


def save_provider_mode(mode: str) -> None:
    mode = (mode or "").strip().lower()
    _patch_providers(mode=mode if mode in (PROVIDER_MODE_GEMINI,
                                           PROVIDER_MODE_PIPELINE, PROVIDER_MODE_REALTIME)
                     else PROVIDER_MODE_GEMINI)


@_locked
def save_provider_config(provider_id: str, values: dict) -> None:
    """Merge settings for one provider. Only the given keys are touched, so the
    panel can save one field without reading and rewriting the rest."""
    p = get_providers()
    creds = p.get("creds")
    if not isinstance(creds, dict):
        creds = {}
    cur = creds.get(provider_id)
    cur = dict(cur) if isinstance(cur, dict) else {}
    cur.update(values or {})
    creds[provider_id] = cur
    p["creds"] = creds
    _patch_config(providers=p)


@_locked
def save_pipeline(stt: str = None, llm: str = None, tts: str = None) -> None:
    """Set one or more pipeline slots. `None` leaves a slot alone; '' clears it."""
    p = get_providers()
    pipe = p.get("pipeline")
    pipe = dict(pipe) if isinstance(pipe, dict) else {}
    for slot, value in (("stt", stt), ("llm", llm), ("tts", tts)):
        if value is not None:
            pipe[slot] = str(value).strip()
    p["pipeline"] = pipe
    _patch_config(providers=p)


def save_sidecar_provider(provider_id: str) -> None:
    _patch_providers(sidecar=(provider_id or "").strip())


def get_coding_provider() -> str:
    """Explicit coding choice; otherwise reuse an active Aether API sidecar.

    Friday's role-aware free model selection lets coding use MiniMax M3 Free
    without a second key. Never override an explicitly configured provider or
    enable Friday when it is not actually selected and configured locally.
    """
    chosen = str(get_providers().get("coding", "") or "").strip()
    if chosen:
        return chosen
    # FRIDAY may be using the gateway for background requests OR as the
    # primary language model in the STT -> LLM -> TTS pipeline.
    if (get_sidecar_provider() != "openai_compat@aether" and
            get_pipeline().get("llm") != "openai_compat@aether"):
        return ""
    cfg = get_provider_config("openai_compat@aether")
    if not str(cfg.get("api_key") or "").strip():
        return ""
    # The automatic model option must be enabled. Legacy users on the
    # shipped GPT OSS default are eligible; manual model choices are not.
    from providers.llm_openai import aether_role_model, AETHER_FREE_ROLES
    enabled = cfg.get("aether_auto_models")
    if enabled is not None and str(enabled).strip().lower() not in (
            "1", "true", "yes", "on"):
        return ""
    if (aether_role_model(cfg, "coding") ==
            AETHER_FREE_ROLES["coding"]):
        return "openai_compat@aether"
    return ""


def save_coding_provider(provider_id: str) -> None:
    _patch_providers(coding=(provider_id or "").strip())


def get_sidecar_first() -> bool:
    """Whether the side-call provider is tried BEFORE Gemini rather than after.

    Off by default: measured in core/gemini.py, the Gemini rungs answer a short
    request in well under a second, and a local model on ordinary hardware does
    not. On means something specific — 'I would rather this stayed on my
    machine, and I accept it being slower' — so it is a choice someone makes,
    never a default they inherit.
    """
    return bool(get_providers().get("sidecar_first", False))


def save_sidecar_first(enabled: bool) -> None:
    _patch_providers(sidecar_first=bool(enabled))


@_locked
def save_providers(mode: str = None, pipeline: dict = None, creds: dict = None,
                   sidecar: str = None, sidecar_first: bool = None,
                   coding: str = None, free_multi: bool = None) -> None:
    """Write the whole providers block in ONE file write.

    The settings panel used to call five setters in a row — one per provider's
    credentials, then the mode, then the pipeline, then the two side-call
    keys — and every one of them was a separate read-modify-write of
    api_keys.json. Five reads and five writes of the same file, in sequence,
    while the panel's own APPLY was already triggering a reconnect that makes
    main.py write to it too. Any interleaving loses whichever key was written
    first, and the one people noticed was the mode: set MY OWN SETUP, save,
    reopen, and it says Gemini again.

    `None` leaves a section alone; `creds` is merged per provider so a panel
    that only edited one does not have to send the others.
    """
    ensure_config_dir()
    data = _read_for_write()

    block = data.get("providers")
    block = _upgrade_ids(dict(block)) if isinstance(block, dict) else {}

    if mode is not None:
        m = str(mode).strip().lower()
        block["mode"] = m if m in (PROVIDER_MODE_GEMINI,
                                   PROVIDER_MODE_PIPELINE, PROVIDER_MODE_REALTIME) else PROVIDER_MODE_GEMINI
    if pipeline is not None:
        current = block.get("pipeline")
        current = dict(current) if isinstance(current, dict) else {}
        current.update({k: str(v or "").strip() for k, v in pipeline.items()})
        block["pipeline"] = current
    if creds is not None:
        store = block.get("creds")
        store = dict(store) if isinstance(store, dict) else {}
        for pid, values in (creds or {}).items():
            one = store.get(pid)
            one = dict(one) if isinstance(one, dict) else {}
            one.update(values or {})
            store[pid] = one
        block["creds"] = store
    if sidecar is not None:
        block["sidecar"] = str(sidecar or "").strip()
    if sidecar_first is not None:
        block["sidecar_first"] = bool(sidecar_first)
    if coding is not None:
        block["coding"] = str(coding or "").strip()

    if free_multi is not None:
        block["free_multi"] = bool(free_multi)

    data["providers"] = _without_deepseek(block)
    _write_config(data)


def get_workspace_routing() -> dict:
    config=load_api_keys()
    value = config.get('workspace_routing',config.get('umay_routing'))
    return dict(value) if isinstance(value, dict) else {}


def save_workspace_routing(values: dict) -> None:
    from core.workspace_models import ROLES, providers
    if not isinstance(values, dict):
        raise ValueError('Görev dağılımı nesne olmalı')
    ids = {row['id'] for row in providers()}
    if any(role not in ROLES or not isinstance(pid,str) or (pid and pid not in ids) for role,pid in values.items()):
        raise ValueError('Görev veya sağlayıcı kullanılamıyor')
    _patch_config(workspace_routing=dict(values))
