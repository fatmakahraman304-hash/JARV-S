"""Approve FRIDAY's own signed release from the GÜNCELLE button.

Every new version on main is signed by the "FRIDAY signed source release"
workflow, and that workflow waits until the owner approves the
`friday-release` environment. Until now that meant opening GitHub and pressing
"Review deployments". This module lets the owner do the same thing from
FRIDAY: GÜNCELLE shows WHAT would be approved (the commits since the version
on this computer), and only after the owner says yes in that window does it
approve, wait for the signature and update.

What stays the same
    * The approval is still the owner's: GitHub accepts it only from a token
      of a required reviewer, and FRIDAY sends it only after the owner's click
      in the window that lists the changes. Nothing approves by itself — not
      a schedule, not the phone, not a voice command.
    * The token can only review deployments and read workflow runs (a
      fine-grained token with Actions: read and Deployments: read and write
      on this one repository). It cannot push code, so it cannot make a
      release on its own; the signing key never leaves GitHub.
    * It is stored like the other keys (memory/secret_storage.py: Windows
      DPAPI) under `github_release_token`, typed by the owner into FRIDAY —
      never written into a chat or a file in the repository.
    * The signature is still verified on this computer before anything is
      installed (core/update_security.py).
"""
from __future__ import annotations
from core.swallowed import note as _swallowed

import json
import re
import time
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

REPOSITORY = "fatmakahraman304-hash/FRIDAY"
API = f"https://api.github.com/repos/{REPOSITORY}"
WORKFLOW_NAME = "FRIDAY signed source release"
ENVIRONMENT = "friday-release"
TOKEN_KEY = "github_release_token"
TOKEN_HELP = ("GitHub → Settings → Developer settings → Fine-grained tokens → Generate new token. "
              f"Repository access: yalnız {REPOSITORY}. Permissions: Actions = Read-only, "
              "Deployments = Read and write. Süre: 1 yıl.")


class ApprovalError(RuntimeError):
    """A sentence for the user, in Turkish."""


class RateLimited(ApprovalError):
    """GitHub's hourly request allowance for this address is used up. Never a
    reason to forget the token."""

    def __init__(self, reset=None):
        self.reset = None
        minutes = ""
        try:
            self.reset = int(reset)
            left = max(1, round((self.reset - time.time()) / 60))
            minutes = f" Yaklaşık {left} dakika sonra yeniden açılır."
        except (TypeError, ValueError):
            minutes = " Bir saat içinde yeniden açılır."
        super().__init__("GitHub bu internet adresinden gelen saatlik istek sınırını doldurdu." + minutes +
                         " (Onay anahtarı kayıtlıysa FRIDAY artık anahtarla sorar; sınırı çok daha yüksek.)")


# ── the token ───────────────────────────────────────────────────────────────
def token() -> str:
    try:
        from memory.config_manager import read_config
        return str(read_config().get(TOKEN_KEY) or "").strip()
    except Exception as e:
        _swallowed(e)
        return ""


def looks_like_token(value: str) -> bool:
    return bool(re.fullmatch(r"(github_pat_[A-Za-z0-9_]{40,}|gh[pousr]_[A-Za-z0-9]{30,})", str(value or "").strip()))


def save_token(value: str) -> None:
    value = "".join(str(value or "").split())          # pasted with a space or line break
    if not looks_like_token(value):
        raise ApprovalError("Bu bir GitHub anahtarına benzemiyor (github_pat_… ile başlamalı).")
    from memory.config_manager import update_config
    update_config(**{TOKEN_KEY: value})


def forget_token() -> None:
    from memory.config_manager import update_config
    update_config(**{TOKEN_KEY: ""})


# ── GitHub ──────────────────────────────────────────────────────────────────
class _Stay(HTTPRedirectHandler):
    """A request that changes something is never sent on by urllib: it would arrive as a plain question, without its words."""

    def redirect_request(self, *_a, **_k):
        return None


_send = build_opener(_Stay).open


def _call(method: str, path: str, tok: str = "", body: dict | None = None, timeout: float = 20,
          step: str = "", _moved: bool = False):
    headers = {"User-Agent": "Friday-Updater", "Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28"}
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = Request(path if path.startswith("http") else API + path, data=data, headers=headers, method=method)
    try:
        with (urlopen if method == "GET" else _send)(req, timeout=timeout) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except HTTPError as e:
        to = (e.headers.get("Location") or "") if e.headers else ""
        if e.code in (301, 302, 307, 308) and method != "GET" and not _moved and to.startswith("https://api.github.com/"):
            e.close()                                  # the repository has a new name: the same words to where it stands now
            return _call(method, to, tok, body, timeout, step, _moved=True)
        detail = ""
        try:
            detail = json.loads(e.read() or b"{}").get("message", "")
        except Exception as _swallowed_exc:
            _swallowed(_swallowed_exc)
        reset = e.headers.get("X-RateLimit-Reset") if e.headers else None
        remaining = e.headers.get("X-RateLimit-Remaining") if e.headers else None
        e.close()
        where = f" ({step})" if step else ""
        if e.code in (403, 429) and (remaining == "0" or "rate limit" in detail.lower()):
            raise RateLimited(reset) from None
        if e.code in (401, 403) and tok and method == "GET" and not step:
            # a read that the token may not make: public data, try once without it
            return _call(method, path, "", body, timeout, step)
        if e.code in (401, 403) and tok:
            # The saved token cannot do this: forget it, so the next GÜNCELLE asks for a new one.
            try:
                forget_token()
            except Exception as _swallowed_exc:
                _swallowed(_swallowed_exc)
            why = {401: "anahtar geçersiz ya da süresi dolmuş"}.get(e.code, "anahtarın bu işe izni yok")
            raise ApprovalError(f"GitHub onay anahtarını reddetti{where}: {why} — GitHub'ın cevabı: "
                                f"\"{detail or e.reason}\". Kayıtlı anahtar silindi; GÜNCELLE'ye yeniden "
                                "basınca yenisi sorulur. " + TOKEN_HELP) from None
        raise ApprovalError(f"GitHub {e.code}{where}: {detail or e.reason}") from None


def signing_run(sha: str, tok: str = "") -> dict | None:
    """The signing workflow run for this commit, newest first, or None."""
    runs = _call("GET", f"/actions/runs?head_sha={sha}&per_page=30", tok).get("workflow_runs") or []
    runs = [r for r in runs if r.get("name") == WORKFLOW_NAME]
    runs.sort(key=lambda r: r.get("created_at") or "", reverse=True)
    return runs[0] if runs else None


GATE_JOBS = ("windows", "security", "lock")      # release-sign.yml: signing needs all three green


def checks(run_id, tok: str = "") -> list[dict]:
    """The signing run's test jobs for this commit: [{"name", "state"}], state = geçti | kaldı | sürüyor.
    The update screen shows them, so the owner sees the tests passed before approving."""
    try:
        jobs = _call("GET", f"/actions/runs/{int(run_id)}/jobs?per_page=100", tok).get("jobs") or []
    except (ApprovalError, TypeError, ValueError) as e:
        _swallowed(e)
        return []
    out = []
    for j in jobs:
        name = str(j.get("name") or "")
        if not name.split(" / ")[0].strip().lower() in GATE_JOBS:
            continue
        concl = j.get("conclusion")
        state = "geçti" if concl == "success" else "kaldı" if concl in ("failure", "cancelled", "timed_out") else "sürüyor"
        out.append({"name": name, "state": state})
    return out


def changes(base: str, head: str, tok: str = "") -> list[str]:
    """First lines of the commits that would arrive, oldest first (at most 30)."""
    try:
        cmp = _call("GET", f"/compare/{base}...{head}", tok)
    except ApprovalError as e:
        _swallowed(e)
        return []
    out = []
    for c in (cmp.get("commits") or [])[-30:]:
        msg = ((c.get("commit") or {}).get("message") or "").splitlines()
        if msg:
            out.append(msg[0][:120])
    return out


def pending(sha: str, current: str = "") -> dict:
    """What GÜNCELLE should do for `sha`:
    {"state": "waiting" | "running" | "done" | "failed" | "none", "run_id", "changes": [...]}"""
    run = signing_run(sha, token())      # with the token: 5000 requests an hour instead of 60
    if run is None:
        return {"state": "none", "run_id": None, "changes": []}
    st, concl = run.get("status"), run.get("conclusion")
    if st == "waiting":
        state = "waiting"
    elif st in ("queued", "requested", "pending"):
        state = "queued"
    elif st == "in_progress":
        state = "running"
    elif st == "completed":
        state = "done" if concl == "success" else "failed"
    else:
        state = "running"
    return {"state": state, "run_id": run.get("id"), "url": run.get("html_url", ""),
            "conclusion": concl, "changes": changes(current, sha, token()) if current and state == "waiting" else [],
            "checks": checks(run.get("id"), token()) if state in ("waiting", "failed") else []}


def approve(run_id: int, comment: str = "FRIDAY GÜNCELLE düğmesinden onaylandı") -> int:
    """Approve every environment this run waits for that the token's owner may approve."""
    tok = token()
    if not tok:
        raise ApprovalError("GitHub onay anahtarı kayıtlı değil.")
    waits = _call("GET", f"/actions/runs/{int(run_id)}/pending_deployments", tok,
                  step="bekleyen onayı okuma — Actions: Read-only izni gerekir") or []
    ids = [w["environment"]["id"] for w in waits
           if w.get("current_user_can_approve") and (w.get("environment") or {}).get("name") == ENVIRONMENT]
    if not ids:
        if waits:
            raise ApprovalError("Bu anahtarın sahibi bu sürümü onaylayamıyor (friday-release ortamında "
                                "onaylayıcı olarak ekli olmalı).")
        raise ApprovalError("Onay bekleyen bir imzalama yok.")
    _call("POST", f"/actions/runs/{int(run_id)}/pending_deployments", tok,
          {"environment_ids": ids, "state": "approved", "comment": comment},
          step="onayı gönderme — Deployments: Read and write izni gerekir")
    return len(ids)


def wait_signed(sha: str, progress=lambda m: None, timeout_s: float = 900, poll_s: float = 15,
                sleep=time.sleep) -> None:
    """Block until the signing run for `sha` finished successfully."""
    end = time.monotonic() + timeout_s
    shown = ""
    queued_since = 0.0
    while True:
        p = pending(sha)
        if p["state"] == "done":
            return
        if p["state"] == "failed":
            raise ApprovalError(f"İmzalama başarısız oldu ({p.get('conclusion')}); sürüm kurulmadı. {p.get('url', '')}")
        if p["state"] == "none":
            raise ApprovalError("Bu sürüm için imzalama çalışması bulunamadı.")
        if p["state"] == "queued":
            queued_since = queued_since or time.monotonic()
            if time.monotonic() - queued_since > 120:
                raise ApprovalError("GitHub'da daha eski bir imzalama sırayı tutuyor; yeni sürüm başlayamadı. "
                                    "Actions sayfasında bekleyen eski 'FRIDAY signed source release' çalışmasını "
                                    "iptal et ya da onayla, sonra GÜNCELLE'ye yeniden bas.")
        msg = {"waiting": "İmza bekleniyor (onay gerekli)…", "queued": "İmzalama sırada bekliyor…"}.get(
            p["state"], "Sürüm imzalanıyor…")
        if msg != shown:
            progress(msg)
            shown = msg
        if time.monotonic() > end:
            raise ApprovalError("İmzalama zamanında bitmedi; birazdan GÜNCELLE'ye yeniden bas.")
        sleep(poll_s)
