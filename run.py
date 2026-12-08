"""One command to run Cedarbrook on any machine (Windows, macOS, Linux):

    python run.py              set up on first run, then start the web app + voice agent
    python run.py --api-only   web app and staff console only (no voice keys needed)
    python run.py check        show which keys are set / missing
    python run.py test         deterministic tests (no network)
    python run.py harness [B01 B09 ...]   LLM text harness (uses your LLM key)

First run: creates .venv with Python 3.11+ (finds 3.12 / 3.11 / 3.13 itself), installs requirements.txt,
creates .env from .env.example, and downloads the local VAD / turn-detector model files.
Nothing here needs Docker. Only the standard library is used until the virtualenv exists.
"""
from __future__ import annotations

import hashlib
import os
import secrets
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
VENV_PY = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
REQS = ROOT / "requirements.txt"
OK_PY = (3, 11)


def say(msg: str = "") -> None:
    print(msg, flush=True)


def die(msg: str) -> None:
    say("\n" + msg)
    sys.exit(1)


# ---------------------------------------------------------------- stage 1: virtualenv (stdlib only)
def find_python() -> list[str]:
    """A Python >= 3.11 to build the venv with."""
    if sys.version_info >= OK_PY:
        return [sys.executable]
    if os.name == "nt" and shutil.which("py"):
        for v in ("3.12", "3.11", "3.13"):
            if subprocess.run(["py", f"-{v}", "-c", "pass"], capture_output=True).returncode == 0:
                return ["py", f"-{v}"]
    for name in ("python3.12", "python3.11", "python3.13"):
        if shutil.which(name):
            return [name]
    die(f"Python 3.11 or newer is needed (this is {sys.version.split()[0]}). Install Python 3.12 from "
        "python.org, then run this again.")
    return []


def in_venv() -> bool:
    try:
        return Path(sys.prefix).resolve() == VENV.resolve()
    except OSError:
        return False


def ensure_venv() -> None:
    """Create .venv and install requirements (again when requirements.txt changes), then re-run inside it."""
    if os.getenv("CEDARBROOK_NO_VENV") == "1" or in_venv():
        return
    if not VENV_PY.exists():
        say("First run: creating .venv ...")
        subprocess.check_call(find_python() + ["-m", "venv", str(VENV)])
    stamp = VENV / ".requirements.sha256"
    want = hashlib.sha256(REQS.read_bytes()).hexdigest()
    if not stamp.exists() or stamp.read_text().strip() != want:
        say("Installing packages (a few minutes the first time) ...")
        subprocess.check_call([str(VENV_PY), "-m", "pip", "install", "-q", "--upgrade", "pip"])
        subprocess.check_call([str(VENV_PY), "-m", "pip", "install", "-q", "-r", str(REQS)])
        stamp.write_text(want)
    sys.exit(subprocess.call([str(VENV_PY), str(Path(__file__).resolve()), *sys.argv[1:]], cwd=ROOT))


# ---------------------------------------------------------------- stage 2: inside the venv
def load_env() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists() and (ROOT / ".env.example").exists() and os.getenv("CEDARBROOK_NO_VENV") != "1":
        shutil.copy(ROOT / ".env.example", env_file)
        say("Created .env from .env.example. Put your API keys in it (see README 'Keys').")
    from dotenv import load_dotenv
    load_dotenv(env_file)  # real environment variables (e.g. on a host) win over .env


LOGIN_KEYS = {"STAFF_USERNAME": "frontdesk", "ADMIN_USERNAME": "admin"}


def ensure_logins() -> None:
    """Front desk (/staff) and admin (/admin) logins. Created once and saved in .env, so they stay the same
    (change them there any time). On a host, set them as environment variables instead."""
    import secrets as _s
    env_file = ROOT / ".env"
    new = {}
    for user_key, default_user in LOGIN_KEYS.items():
        pw_key = user_key.replace("USERNAME", "PASSWORD")
        if not os.getenv(user_key, "").strip():
            new[user_key] = default_user
        if not os.getenv(pw_key, "").strip():
            new[pw_key] = "-".join(_s.token_hex(2) for _ in range(3))  # e.g. 3f9a-07bc-e21d
    if not os.getenv("SESSION_SECRET", "").strip():  # signs patient sign-in cookies; kept so sign-ins survive restarts
        new["SESSION_SECRET"] = _s.token_hex(32)
    if not new:
        return
    os.environ.update(new)
    if env_file.exists() and os.getenv("CEDARBROOK_NO_VENV") != "1":
        lines = env_file.read_text(encoding="utf-8").splitlines()
        kept = [ln for ln in lines if ln.split("=", 1)[0].strip() not in new]
        kept += ["", "# --- Logins (created by run.py; change any time) ---"] + [f"{k}={v}" for k, v in new.items()]
        env_file.write_text("\n".join(kept) + "\n", encoding="utf-8")
        say("Created logins and saved them in .env:")
    else:
        say("Logins for this run (set them as environment variables to keep them):")
    for user_key in LOGIN_KEYS:
        pw_key = user_key.replace("USERNAME", "PASSWORD")
        say(f"  {'/staff' if 'STAFF' in user_key else '/admin'}  user {os.environ[user_key]}  password {os.environ[pw_key]}")


def check(verbose: bool = True) -> list[str]:
    sys.path.insert(0, str(ROOT))
    from backend.config import VOICE_KEYS, llm_config, missing_voice_keys
    missing = missing_voice_keys()
    if verbose:
        cfg = llm_config()
        say("Keys for the voice line:")
        for k, why in VOICE_KEYS.items():
            say(f"  {'ok     ' if os.getenv(k, '').strip() else 'MISSING'}  {k:<20} {why}")
        say(f"  {'ok     ' if cfg['api_key'] else 'MISSING'}  {'LLM':<20} "
            + (f"{cfg['provider']}: {cfg['model']}" if cfg["api_key"] else "set GROQ_API_KEY or OPENAI_API_KEY"))
        lf = os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")
        say(f"  {'ok     ' if lf else 'off    '}  {'Langfuse (optional)':<20} one trace per call")
    return missing


def models_ready_marker() -> Path:
    return Path(sys.prefix) / ".cedarbrook-models-ok"


def ensure_models() -> None:
    marker = models_ready_marker()
    if marker.exists():
        return
    say("Downloading voice model files (Silero VAD, turn detector; once) ...")
    subprocess.check_call([sys.executable, "-m", "agent.worker", "download-files"], cwd=ROOT)
    try:
        marker.write_text(time.strftime("%Y-%m-%d"))
    except OSError:
        pass


def wait_for_api(port: int, proc: subprocess.Popen, timeout: float = 60) -> None:
    url = f"http://127.0.0.1:{port}/api/health"
    t0 = time.time()
    while time.time() - t0 < timeout:
        if proc.poll() is not None:
            die("The web app stopped while starting (see the error above).")
        try:
            urllib.request.urlopen(url, timeout=1)
            return
        except Exception:
            time.sleep(0.4)
    die(f"The web app did not answer on {url}.")


def serve(api_only: bool) -> int:
    ensure_logins()
    missing = check(verbose=True)
    if missing and not api_only:
        say("\nVoice line is OFF until these are set in .env: " + ", ".join(missing))
        say("Starting the web app and staff console only.\n")
        api_only = True

    port = int(os.getenv("PORT", "8000"))
    host = os.getenv("HOST", "127.0.0.1")
    env = dict(os.environ)
    # worker <-> API shared secret: generated per run unless you set one (needed only if they run apart)
    if not env.get("AGENT_INTERNAL_TOKEN", "").strip():
        env["AGENT_INTERNAL_TOKEN"] = secrets.token_urlsafe(32)
    env.setdefault("API_URL", f"http://127.0.0.1:{port}")
    env.setdefault("PYTHONUNBUFFERED", "1")
    if not env.get("DATABASE_PATH"):
        (ROOT / "data").mkdir(exist_ok=True)

    procs: list[subprocess.Popen] = []
    # behind a host's HTTPS proxy: trust X-Forwarded-* (an env var, since click expands a bare * on Windows)
    env.setdefault("FORWARDED_ALLOW_IPS", "*")
    api = subprocess.Popen([sys.executable, "-m", "uvicorn", "backend.api:app", "--host", host, "--port", str(port),
                            "--proxy-headers"], cwd=ROOT, env=env)
    procs.append(api)
    try:
        wait_for_api(port, api)
        if not api_only:
            ensure_models()
            procs.append(subprocess.Popen([sys.executable, "-m", "agent.worker", "start"], cwd=ROOT, env=env))
        shown = "localhost" if host in ("127.0.0.1", "0.0.0.0", "localhost") else host
        say("\n" + "=" * 60)
        say(f"  Caller page    http://{shown}:{port}")
        say(f"  Front desk     http://{shown}:{port}/staff   (login)")
        say(f"  Admin          http://{shown}:{port}/admin   (login)")
        say(f"  Voice agent    {'running' if not api_only else 'off (web app only)'}")
        say("  Stop with Ctrl+C")
        say("=" * 60 + "\n")
        while all(p.poll() is None for p in procs):
            time.sleep(0.5)
        return next(p.returncode for p in procs if p.poll() is not None) or 1
    except KeyboardInterrupt:
        return 0
    finally:
        for p in procs:
            if p.poll() is None:
                p.terminate()
        for p in procs:
            try:
                p.wait(timeout=8)
            except subprocess.TimeoutExpired:
                p.kill()


def main() -> None:
    ensure_venv()
    os.chdir(ROOT)
    load_env()
    args = sys.argv[1:]
    cmd = args[0] if args and not args[0].startswith("-") else "serve"
    if cmd == "check":
        sys.exit(1 if check() else 0)
    if cmd == "test":
        sys.exit(subprocess.call([sys.executable, "-m", "pytest", "-q", "tests", *args[1:]], cwd=ROOT))
    if cmd == "harness":
        sys.exit(subprocess.call([sys.executable, "-m", "tests.harness", *args[1:]], cwd=ROOT))
    if cmd == "download":  # used by the Dockerfile at build time
        ensure_models()
        return
    if cmd != "serve":
        die(__doc__)
    sys.exit(serve(api_only="--api-only" in args))


if __name__ == "__main__":
    main()
