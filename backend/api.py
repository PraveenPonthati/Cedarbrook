"""FastAPI: scheduling tools for the agent, LiveKit tokens for the browser, staff dashboard."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

try:  # local runs read .env; Docker passes env_file
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from . import directory as d
from .config import llm_config, missing_voice_keys
from . import clock, symptoms, telemetry
from .scheduling import Scheduler, ToolError

app = FastAPI(title="Cedarbrook Hospital appointments", version="2.0")
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:8000").split(","),
                   allow_methods=["*"], allow_headers=["*"])

_sched: Scheduler | None = None


def sched() -> Scheduler:
    global _sched
    if _sched is None:
        # the 4 fictional demo bookings (for the reschedule / cancel scripts) only when asked for
        _sched = Scheduler(seed_demo=os.getenv("SEED_DEMO_DATA", "0").strip().lower() in ("1", "true", "yes"))
    return _sched


def internal(authorization: str = Header(default="")) -> None:
    """Agent-only endpoints (tool calls, metrics) need the shared AGENT_INTERNAL_TOKEN."""
    token = os.getenv("AGENT_INTERNAL_TOKEN", "")
    if not token or not secrets.compare_digest(authorization, f"Bearer {token}"):
        raise HTTPException(401, "agent token required")


# ---------------- logins: front desk (/staff) and admin (/admin) ----------------
# Two roles with credentials in .env (run.py creates them on first run). A login sets an HttpOnly cookie
# "<role>.<signature>"; the signature is keyed by that role's password, so changing a password logs everyone out.
# admin can open everything staff can.
SESSION_COOKIE = "cedarbrook_session"
ROLES = {"staff": ("STAFF_USERNAME", "STAFF_PASSWORD"), "admin": ("ADMIN_USERNAME", "ADMIN_PASSWORD")}


def _creds(role: str) -> tuple[str, str]:
    u, p = ROLES[role]
    return os.getenv(u, "").strip(), os.getenv(p, "").strip()


def _sign(role: str) -> str:
    user, pw = _creds(role)
    return hmac.new(f"{user}:{pw}".encode(), f"cedarbrook-{role}-v2".encode(), hashlib.sha256).hexdigest()


def session_role(request: Request) -> str | None:
    role, _, sig = request.cookies.get(SESSION_COOKIE, "").partition(".")
    if role in ROLES and all(_creds(role)) and secrets.compare_digest(sig, _sign(role)):
        return role
    return None


def is_staff(request: Request) -> bool:
    return session_role(request) in ("staff", "admin")


def is_admin(request: Request) -> bool:
    return session_role(request) == "admin"


def require_staff(request: Request) -> None:
    if not is_staff(request):
        raise HTTPException(401, "front desk login required")


def require_admin(request: Request) -> None:
    if not is_admin(request):
        raise HTTPException(401 if not is_staff(request) else 403, "admin login required")


class Login(BaseModel):
    username: str
    password: str


@app.post("/api/login")
def login(req: Login, request: Request, response: Response):
    for role in ("admin", "staff"):
        user, pw = _creds(role)
        if user and pw and secrets.compare_digest(req.username.strip().lower().encode(), user.lower().encode()) \
                and secrets.compare_digest(req.password.encode(), pw.encode()):
            https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "") == "https"
            response.set_cookie(SESSION_COOKIE, f"{role}.{_sign(role)}", max_age=12 * 3600, httponly=True,
                                samesite="strict", secure=https)
            return {"ok": True, "role": role, "home": "/admin" if role == "admin" else "/staff"}
    time.sleep(1)  # slow down guessing
    raise HTTPException(401, "Wrong username or password")


# ---------------- patient sign-in (caller page) ----------------
# Every caller signs in with name + mobile (or Google, then mobile). The cookie holds only the patient ID, signed
# with SESSION_SECRET; the agent looks the patient up itself, so name and phone never travel through LiveKit.
PATIENT_COOKIE = "cedarbrook_patient"
_SESSION_SECRET_FALLBACK = secrets.token_hex(32)  # used only if SESSION_SECRET is unset (sessions end on restart)


def _patient_sig(pid: str) -> str:
    key = (os.getenv("SESSION_SECRET") or _SESSION_SECRET_FALLBACK).encode()
    return hmac.new(key, f"patient:{pid}".encode(), hashlib.sha256).hexdigest()


def session_patient(request: Request) -> dict | None:
    pid, _, sig = request.cookies.get(PATIENT_COOKIE, "").partition(".")
    if pid and secrets.compare_digest(sig, _patient_sig(pid)):
        return sched().get_patient(pid)
    return None


class PatientSignin(BaseModel):
    name: str = ""
    phone: str | None = None
    email: str | None = None
    google_credential: str | None = None


def _google_profile(credential: str) -> dict:
    """Verify a Google Identity Services ID token for our client id and return its profile."""
    client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    if not client_id:
        raise HTTPException(400, "Google sign-in is not set up on this server.")
    import httpx
    r = httpx.get("https://oauth2.googleapis.com/tokeninfo", params={"id_token": credential}, timeout=10)
    info = r.json() if r.status_code == 200 else {}
    if info.get("aud") != client_id or info.get("email_verified") not in ("true", True):
        raise HTTPException(401, "Google sign-in could not be verified. Please try again.")
    return info


@app.get("/api/patient/config")
def patient_config():
    return {"google_client_id": os.getenv("GOOGLE_CLIENT_ID", "").strip() or None}


@app.post("/api/patient/signin")
def patient_signin(req: PatientSignin, request: Request, response: Response):
    name, email = req.name, req.email
    if req.google_credential:
        profile = _google_profile(req.google_credential)
        name = name or profile.get("name", "")
        email = profile.get("email") or email
    try:
        patient = sched().patient_signin(name, req.phone, email)
    except ToolError as e:
        raise HTTPException(422, e.message) from None
    https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "") == "https"
    response.set_cookie(PATIENT_COOKIE, f"{patient['patient_id']}.{_patient_sig(patient['patient_id'])}",
                        max_age=30 * 24 * 3600, httponly=True, samesite="lax", secure=https)
    return {"ok": True, "patient_id": patient["patient_id"], "name": patient["name"]}


@app.get("/api/patient/me")
def patient_me(request: Request):
    p = session_patient(request)
    if not p:
        raise HTTPException(401, "not signed in")
    return {"patient_id": p["patient_id"], "name": p["name"], "phone_last4": (p["phone"] or "")[-4:] or None,
            "email": p.get("email")}


@app.get("/api/patient/history")
def patient_history(request: Request):
    p = session_patient(request)
    if not p:
        raise HTTPException(401, "not signed in")
    return sched().account_history(p["patient_id"])


@app.get("/api/patient/calls/{call_id}")
def patient_call(call_id: str, request: Request):
    p = session_patient(request)
    if not p:
        raise HTTPException(401, "not signed in")
    detail = sched().account_call(p["patient_id"], call_id)
    if not detail:
        raise HTTPException(404, "call not found")
    return detail


@app.post("/api/patient/signout")
def patient_signout(response: Response):
    response.delete_cookie(PATIENT_COOKIE)
    return {"ok": True}


@app.post("/api/logout")
def logout(response: Response):
    response.delete_cookie(SESSION_COOKIE)
    return {"ok": True}


@app.get("/api/me")
def me(request: Request):
    return {"role": session_role(request)}


# ---------------- call limits for a public URL (each call spends STT / LLM / TTS credit) ----------------
_starts: dict[str, deque] = defaultdict(deque)
_starts_lock = threading.Lock()


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "?")


def check_call_limits(request: Request) -> None:
    per_ip = int(os.getenv("MAX_CALLS_PER_IP_PER_HOUR", "20"))
    max_live = int(os.getenv("MAX_LIVE_CALLS", "5"))
    now = time.time()
    if max_live > 0 and sched().live_calls(within_s=float(os.getenv("MAX_CALL_SECONDS", "300")) + 60) >= max_live:
        raise HTTPException(429, "All lines are busy. Please try again in a minute.")
    if per_ip > 0:
        with _starts_lock:
            q = _starts[client_ip(request)]
            while q and q[0] < now - 3600:
                q.popleft()
            if len(q) >= per_ip:
                raise HTTPException(429, "Too many calls from this connection. Please try again later.")
            q.append(now)


@app.exception_handler(ToolError)
async def tool_error(_req, exc: ToolError):
    return JSONResponse(exc.as_dict(), status_code=409)


# ---------------- public ----------------
@app.get("/api/health")
def health():
    missing = missing_voice_keys()
    return {"ok": True, "today_ist": d.today_ist().isoformat(), "voice_ready": not missing, "missing": missing,
            "langfuse": telemetry.enabled(), "llm_model": llm_config()["model"]}


@app.get("/api/doctors")
def doctors():
    return [doc.public() for doc in d.DOCTORS]


class TokenReq(BaseModel):
    language: str = "en"


@app.post("/api/voice/token")
async def voice_token(req: TokenReq, request: Request):
    url, key, secret = os.getenv("LIVEKIT_URL"), os.getenv("LIVEKIT_API_KEY"), os.getenv("LIVEKIT_API_SECRET")
    if not (url and key and secret):
        raise HTTPException(503, "LiveKit is not configured (LIVEKIT_URL / LIVEKIT_API_KEY / LIVEKIT_API_SECRET).")
    patient = session_patient(request)
    if not patient:
        raise HTTPException(401, "Please sign in first.")
    check_call_limits(request)
    from livekit import api as lk

    call_id = sched().start_call("voice", patient_id=patient["patient_id"])
    room = f"cedarbrook-{call_id}"
    identity = f"caller-{call_id}"
    token = (lk.AccessToken(key, secret).with_identity(identity).with_name("Caller")
             .with_grants(lk.VideoGrants(room_join=True, room=room, can_publish=True, can_subscribe=True,
                                         can_publish_data=True))
             .with_room_config(lk.RoomConfiguration(agents=[
                 lk.RoomAgentDispatch(agent_name=os.getenv("AGENT_NAME", "cedarbrook-voice"),
                                      metadata=json.dumps({"call_id": call_id, "language": req.language,
                                                           "patient_id": patient["patient_id"]}))]))
             .to_jwt())
    return {"call_id": call_id, "room": room, "url": url, "token": token}


@app.get("/api/dashboard", dependencies=[Depends(require_admin)])
def dashboard():
    return sched().dashboard()


@app.get("/api/calls/{call_id}")
def call_detail(call_id: str, request: Request):
    detail = sched().call_detail(call_id)
    if is_staff(request):
        return detail
    # the caller page only needs its own outcome; transcript and tool log are for staff
    return {k: detail[k] for k in ("call_id", "status", "record")}


@app.on_event("startup")
def _clock_sync() -> None:
    clock.start_background()  # background thread; the system clock is used until (and unless) it calibrates


@app.get("/api/time")
def server_time():
    """The clinic clock, so every page shows the same time and expires bookings on time."""
    return {"now": clock.now(), "tz": "Asia/Kolkata", "today": d.today_ist().isoformat(), "source": clock.status()["source"]}


@app.get("/api/frontdesk", dependencies=[Depends(require_staff)])
def frontdesk():
    return sched().frontdesk()


@app.get("/api/availability", dependencies=[Depends(require_staff)])
def availability():
    return sched().availability()


_STARTED = time.time()


@app.get("/api/admin/system", dependencies=[Depends(require_admin)])
def admin_system():
    """Everything needed to analyse the system: configuration, usage, tools, gates, database."""
    import platform
    from importlib import metadata
    from datetime import datetime as _dt

    def ver(pkg):
        try:
            return metadata.version(pkg)
        except metadata.PackageNotFoundError:
            return None

    cfg = llm_config()
    raw_fb = os.getenv("LLM_FALLBACK_MODELS")
    fallbacks = ([m.strip() for m in raw_fb.split(",") if m.strip() and m.strip().lower() != "none"] if raw_fb is not None
                 else ([m for m in ("openai/gpt-oss-20b", "qwen/qwen3.8-27b") if m != cfg["model"]]
                       if cfg["provider"] == "groq" else []))
    db = Path(sched().path)
    today_start = _dt.combine(_dt.now(d.IST).date(), _dt.min.time(), d.IST).timestamp()
    lk = os.getenv("LIVEKIT_URL", "")
    return {
        "server": {"uptime_s": round(time.time() - _STARTED), "clock": clock.status(), "python": platform.python_version(),
                   "platform": platform.platform(terse=True), "today_ist": d.today_ist().isoformat(),
                   "clinic_today_pinned": bool(os.getenv("CLINIC_TODAY")),
                   "packages": {k: ver(k) for k in ("livekit-agents", "livekit", "fastapi", "uvicorn", "openai")}},
        "pipeline": {
            "transport": {"provider": "LiveKit Cloud", "host": lk.split("//")[-1] if lk else None},
            "stt": {"provider": "Deepgram", "model": "nova-3", "language": "multi",
                    "keyterms": True, "key_set": bool(os.getenv("DEEPGRAM_API_KEY"))},
            "llm": {"provider": cfg["provider"], "model": cfg["model"], "fallbacks": fallbacks,
                    "base_url": cfg["base_url"], "reasoning_effort": os.getenv("LLM_REASONING_EFFORT", "low"),
                    "history_items": int(os.getenv("LLM_HISTORY_ITEMS", "20")), "key_set": bool(cfg["api_key"])},
            "tts": {"provider": "Cartesia", "model": os.getenv("CARTESIA_MODEL", "sonic-3"),
                    "voice_id": os.getenv("CARTESIA_VOICE_ID", ""), "key_set": bool(os.getenv("CARTESIA_API_KEY"))},
            "turns": {"min_endpoint_s": float(os.getenv("MIN_ENDPOINT_S", "0.3")),
                      "max_endpoint_s": float(os.getenv("MAX_ENDPOINT_S", "2.0")),
                      "min_interrupt_s": float(os.getenv("MIN_INTERRUPT_S", "0.2")),
                      "preemptive": os.getenv("PREEMPTIVE", "0") == "1",
                      "silence_s": float(os.getenv("SILENCE_SECONDS", "6")),
                      "max_call_s": float(os.getenv("MAX_CALL_SECONDS", "300"))},
            "tracing": {"langfuse": telemetry.enabled(), "host": os.getenv("LANGFUSE_BASE_URL", "")},
        },
        "limits": {"calls_per_ip_per_hour": int(os.getenv("MAX_CALLS_PER_IP_PER_HOUR", "20")),
                   "max_live_calls": int(os.getenv("MAX_LIVE_CALLS", "5")),
                   "google_signin": bool(os.getenv("GOOGLE_CLIENT_ID"))},
        "database": {"path": str(db), "size_kb": round(db.stat().st_size / 1024) if db.exists() else None},
        "today": sched().diagnostics(today_start),
        "all_time": sched().diagnostics(0),
    }


@app.get("/api/appointments", dependencies=[Depends(require_staff)])
def appointments(active_only: bool = True):
    return sched().appointments(active_only)


@app.post("/api/transfers/{transfer_id}/handled", dependencies=[Depends(require_staff)])
def transfer_handled(transfer_id: str):
    sched().resolve_transfer(transfer_id)
    return {"ok": True}


@app.get("/api/test-results", dependencies=[Depends(require_admin)])
def test_results():
    p = Path(os.getenv("TEST_RESULTS_PATH", "docs/harness-results.json"))
    if not p.exists():
        return {"available": False}
    return {"available": True, **json.loads(p.read_text(encoding="utf-8"))}


# ---------------- agent-only (tool layer) ----------------
class StartCall(BaseModel):
    call_id: str | None = None
    transport: str = "voice"


class ToolCall(BaseModel):
    name: str
    args: dict = Field(default_factory=dict)


class Utterance(BaseModel):
    role: str
    text: str
    language: str | None = None


class TurnMetrics(BaseModel):
    data: dict


class Usage(BaseModel):
    usage: dict = Field(default_factory=dict)
    barge_in: bool = False


class EndCall(BaseModel):
    end_reason: str = "caller_hangup"
    trace: dict | None = None


@app.post("/api/internal/calls", dependencies=[Depends(internal)])
def start_call(req: StartCall):
    return {"call_id": sched().start_call(req.transport, req.call_id)}


@app.get("/api/internal/patients/{patient_id}", dependencies=[Depends(internal)])
def internal_patient(patient_id: str):
    return sched().get_patient(patient_id) or {}


@app.post("/api/internal/calls/{call_id}/tool", dependencies=[Depends(internal)])
def run_tool(call_id: str, req: ToolCall):
    return dispatch(sched(), call_id, req.name, req.args)


@app.post("/api/internal/calls/{call_id}/utterance", dependencies=[Depends(internal)])
def utterance(call_id: str, req: Utterance):
    s = sched()
    masked = s.add_transcript(call_id, req.role, req.text)
    verdict = None
    if req.role == "caller":
        verdict = s.record_caller_reply(call_id, req.text)
        if req.language:
            s.add_language(call_id, req.language)
    return {"masked": masked, "confirmation": verdict}


@app.post("/api/internal/calls/{call_id}/turn", dependencies=[Depends(internal)])
def turn(call_id: str, req: TurnMetrics):
    sched().add_turn(call_id, req.data)
    return {"ok": True}


@app.post("/api/internal/calls/{call_id}/usage", dependencies=[Depends(internal)])
def usage(call_id: str, req: Usage):
    s = sched()
    if req.usage:
        s.add_usage(call_id, req.usage)
    if req.barge_in:
        s.add_barge_in(call_id)
    return {"ok": True}


@app.post("/api/internal/calls/{call_id}/end", dependencies=[Depends(internal)])
def end_call(call_id: str, req: EndCall):
    s = sched()
    record = s.end_call(call_id, req.end_reason)
    trace_id = telemetry.export_call(s.call_detail(call_id), record, req.trace or {})
    return {"record": record, "trace_id": trace_id}


def search_doctors_tool(s: Scheduler, args: dict) -> dict:
    """search_doctors, plus symptom routing: the caller's own words ("ghutnon mein dard") pick the
    department in code, with a plain name to say back. Routing only, never a diagnosis."""
    dept, name, lang, symptom = (args.get(k) for k in ("department", "name", "language", "symptom"))
    if not symptom or dept or name:
        return {"ok": True, "doctors": s.search_doctors(dept, name, lang)}
    t = symptoms.triage(symptom)
    res: dict = {"ok": True}
    if t["maybe_child"]:
        res["ask_age_first"] = ("The patient may be a child. Ask their age first: under 16 -> Paediatrics "
                                "(children's doctor); 16 or older -> the department below.")
    if t["not_available"] and not t["departments"]:
        res.update(doctors=[], not_available=t["not_available"],
                   guide=("This OPD line has no doctor for that. Say so simply and offer the front desk "
                          "(transfer_to_human reason caller_request) or a general physician."))
        return res
    depts = t["departments"] or ["General Medicine"]
    if t["maybe_child"]:
        depts = list(dict.fromkeys(depts + ["Paediatrics"]))
    res["departments"] = [{"department": dep, "say_as": symptoms.PLAIN[dep]} for dep in depts]
    res["doctors"] = [doc for dep in depts for doc in s.search_doctors(dep, None, lang)]
    if not t["departments"]:
        res["guide"] = ("No body part or problem recognised. Ask in simple words where it hurts or what the "
                        "problem is; if still unclear, the general physician is the right first doctor.")
    elif len(t["departments"]) > 1:
        res["guide"] = "More than one problem: ask which one they want to see a doctor for first."
    else:
        res["guide"] = "Tell the caller in plain words which doctor (say_as), then offer a time."
    return res


def dispatch(s: Scheduler, call_id: str, name: str, args: dict) -> dict:
    """Single entry point for every agent tool, so HTTP and in-process harness share behaviour."""
    t0 = time.perf_counter()
    try:
        if name == "search_doctors":
            res = search_doctors_tool(s, args)
        elif name == "get_slots":
            res = s.get_slots(call_id, args["doctor_id"], args["date_from"], args.get("date_to"),
                              args.get("part_of_day"))
        elif name == "hold_slot":
            res = s.hold_slot(call_id, args["slot_id"])
        elif name == "find_appointments":
            res = {"ok": True, "appointments": s.find_appointments(args["patient_phone"])}
        elif name == "prepare_confirmation":
            res = s.prepare_confirmation(call_id, args["action"], hold_id=args.get("hold_id"),
                                         appointment_id=args.get("appointment_id"),
                                         patient_name=args.get("patient_name"),
                                         patient_phone=args.get("patient_phone"),
                                         patient_age=args.get("patient_age"))
        elif name == "book":
            res = s.book(call_id, args["hold_id"], args.get("patient_name"), args.get("patient_phone"))
        elif name == "reschedule":
            res = s.reschedule(call_id, args["appointment_id"], args["new_hold_id"])
        elif name == "cancel":
            res = s.cancel(call_id, args["appointment_id"])
        elif name == "commit_confirmed":  # agent code, after the caller's clear yes (not an LLM tool)
            res = s.commit_confirmed(call_id)
        elif name == "transfer_to_human":
            res = s.transfer_to_human(call_id, args.get("reason", "agent_stuck"), args.get("note"))
        else:
            raise ToolError("unknown_tool", f"Unknown tool {name}")
        ok = bool(res.get("ok", True))
    except ToolError as e:
        res, ok = e.as_dict(), False
    except (KeyError, ValueError) as e:
        res, ok = {"ok": False, "error": "bad_arguments", "message": f"Bad or missing argument: {e}"}, False
    s.log_tool(call_id, name, args, ok, (time.perf_counter() - t0) * 1000, res)
    return res


# ---------------- frontend ----------------
FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
if FRONTEND.exists():
    app.mount("/static", StaticFiles(directory=FRONTEND), name="static")

    @app.get("/")
    def index(request: Request):
        if not session_patient(request):
            return RedirectResponse("/signin", status_code=303)
        return FileResponse(FRONTEND / "index.html", headers={"Cache-Control": "no-store"})

    @app.get("/signin")
    def signin_page(request: Request):
        if session_patient(request):
            return RedirectResponse("/", status_code=303)
        return FileResponse(FRONTEND / "signin.html")

    def _page(name: str, allowed: bool, path: str):
        if not allowed:
            return RedirectResponse(f"/login?next={path}", status_code=303)
        return FileResponse(FRONTEND / name, headers={"Cache-Control": "no-store"})

    @app.get("/login")
    def login_page():
        return FileResponse(FRONTEND / "login.html")

    @app.get("/staff")
    def staff_page(request: Request):
        return _page("staff.html", is_staff(request), "/staff")

    @app.get("/admin")
    def admin_page(request: Request):
        return _page("admin.html", is_admin(request), "/admin")
