"""LLM provider selection and the protections for a public deployment (no network)."""
import pytest
from fastapi.testclient import TestClient

from backend import api
from backend.config import llm_config
from backend.scheduling import Scheduler

LLM_VARS = ["GROQ_API_KEY", "OPENAI_API_KEY", "OPENAI_BASE_URL", "LLM_MODEL", "CALLER_MODEL"]


@pytest.fixture()
def clean_llm_env(monkeypatch):
    for k in LLM_VARS:
        monkeypatch.delenv(k, raising=False)
    return monkeypatch


def test_groq_key(clean_llm_env):
    clean_llm_env.setenv("GROQ_API_KEY", "gsk_x")
    c = llm_config()
    assert (c["provider"], c["model"], c["base_url"]) == ("groq", "openai/gpt-oss-120b",
                                                         "https://api.groq.com/openai/v1")


def test_openai_key(clean_llm_env):
    clean_llm_env.setenv("OPENAI_API_KEY", "sk-x")
    c = llm_config()
    assert (c["provider"], c["model"], c["base_url"]) == ("openai", "gpt-4.1-mini", "https://api.openai.com/v1")


def test_old_env_groq_key_in_openai_var(clean_llm_env):
    clean_llm_env.setenv("OPENAI_API_KEY", "gsk_old")
    assert llm_config()["provider"] == "groq"


def test_custom_provider_and_model(clean_llm_env):
    clean_llm_env.setenv("OPENAI_API_KEY", "k")
    clean_llm_env.setenv("OPENAI_BASE_URL", "https://example.test/v1")
    clean_llm_env.setenv("LLM_MODEL", "m")
    c = llm_config()
    assert (c["provider"], c["model"], c["base_url"]) == ("custom", "m", "https://example.test/v1")


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("CLINIC_TODAY", "2026-11-16")
    monkeypatch.setattr(api, "_sched", Scheduler(str(tmp_path / "t.db")))
    api._starts.clear()
    return TestClient(api.app)


@pytest.fixture()
def logins(monkeypatch):
    for k, v in {"STAFF_USERNAME": "frontdesk", "STAFF_PASSWORD": "s-pass", "ADMIN_USERNAME": "admin",
                 "ADMIN_PASSWORD": "a-pass"}.items():
        monkeypatch.setenv(k, v)


def test_pages_redirect_to_login(client, logins):
    for path in ("/staff", "/admin"):
        r = client.get(path, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == f"/login?next={path}"
    assert client.get("/login").status_code == 200


def test_front_desk_login(client, logins):
    assert client.get("/api/frontdesk").status_code == 401
    assert client.post("/api/login", json={"username": "frontdesk", "password": "nope"}).status_code == 401
    r = client.post("/api/login", json={"username": "FrontDesk", "password": "s-pass"})
    assert r.status_code == 200 and r.json()["home"] == "/staff"
    assert client.get("/api/frontdesk").status_code == 200
    assert client.get("/staff", follow_redirects=False).status_code == 200
    assert client.get("/api/dashboard").status_code == 403  # admin only
    assert client.get("/admin", follow_redirects=False).status_code == 303
    client.post("/api/logout")
    assert client.get("/api/frontdesk").status_code == 401


def test_admin_login_opens_everything(client, logins):
    assert client.post("/api/login", json={"username": "admin", "password": "a-pass"}).json()["role"] == "admin"
    for path in ("/api/dashboard", "/api/frontdesk", "/api/test-results", "/api/appointments"):
        assert client.get(path).status_code == 200, path
    assert client.get("/admin", follow_redirects=False).status_code == 200


def test_changed_password_ends_old_sessions(client, logins, monkeypatch):
    client.post("/api/login", json={"username": "frontdesk", "password": "s-pass"})
    monkeypatch.setenv("STAFF_PASSWORD", "new-pass")
    assert client.get("/api/frontdesk").status_code == 401


def test_frontdesk_lists_patients_with_ids(client, logins):
    client.post("/api/login", json={"username": "frontdesk", "password": "s-pass"})
    body = client.get("/api/frontdesk").json()
    assert {p["patient_id"] for p in body["patients"]} >= {"CB-100001"}
    assert all(a["patient_id"] for a in body["appointments"])


def test_caller_sees_only_own_record(client, logins):
    call = api.sched().start_call("voice")
    assert len(call) >= 14  # unguessable id
    body = client.get(f"/api/calls/{call}").json()
    assert set(body) == {"call_id", "status", "record"}


def test_patient_signin_gates_the_call_page(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/signin"
    assert client.get("/signin").status_code == 200
    assert client.post("/api/voice/token", json={}).status_code in (401, 503)
    assert client.post("/api/patient/signin", json={"name": "A", "phone": "9502081268"}).status_code == 422
    assert client.post("/api/patient/signin", json={"name": "Praveen K", "phone": "12345"}).status_code == 422
    r = client.post("/api/patient/signin", json={"name": "praveen kumar", "phone": "+91 95020 81268"})
    assert r.status_code == 200 and r.json()["patient_id"].startswith("CB-")
    pid = r.json()["patient_id"]
    assert client.get("/", follow_redirects=False).status_code == 200
    assert client.get("/api/patient/me").json() == {"patient_id": pid, "name": "Praveen Kumar", "phone_last4": "1268",
                                                     "email": None}
    # same person signing in again keeps the same id
    assert client.post("/api/patient/signin", json={"name": "Praveen Kumar", "phone": "9502081268"}).json()["patient_id"] == pid
    client.post("/api/patient/signout")
    assert client.get("/api/patient/me").status_code == 401


def test_forged_patient_cookie_is_rejected(client):
    client.cookies.set("cedarbrook_patient", "CB-100001.deadbeef")
    assert client.get("/api/patient/me").status_code == 401


def test_google_disabled_without_client_id(client, monkeypatch):
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    assert client.get("/api/patient/config").json() == {"google_client_id": None}
    r = client.post("/api/patient/signin", json={"phone": "9502081268", "google_credential": "x"})
    assert r.status_code == 400


def test_voice_token_limits(client, monkeypatch):
    client.post("/api/patient/signin", json={"name": "Asha Verma", "phone": "9876501234"})
    for k, v in {"LIVEKIT_URL": "wss://x.livekit.cloud", "LIVEKIT_API_KEY": "k", "LIVEKIT_API_SECRET": "s" * 32,
                 "MAX_CALLS_PER_IP_PER_HOUR": "2", "MAX_LIVE_CALLS": "0"}.items():
        monkeypatch.setenv(k, v)
    assert [client.post("/api/voice/token", json={}).status_code for _ in range(3)] == [200, 200, 429]

    api._starts.clear()
    monkeypatch.setenv("MAX_CALLS_PER_IP_PER_HOUR", "0")
    monkeypatch.setenv("MAX_LIVE_CALLS", "2")  # the two calls above are still open
    assert client.post("/api/voice/token", json={}).status_code == 429


def test_email_signin_and_history(client):
    assert client.post("/api/patient/signin", json={"name": "Asha Verma", "email": "not-an-email"}).status_code == 422
    r = client.post("/api/patient/signin", json={"name": "Asha Verma", "email": "Asha@Example.com"})
    assert r.status_code == 200
    pid = r.json()["patient_id"]
    me = client.get("/api/patient/me").json()
    assert me["email"] == "asha@example.com" and me["phone_last4"] is None
    s = api.sched()
    call = s.start_call("voice", patient_id=pid)
    slot = s.get_slots(call, "D09", "2026-11-17")["slots"][0]
    hold = s.hold_slot(call, slot["slot_id"])
    s.prepare_confirmation(call, "book", hold_id=hold["hold_id"], patient_name="Asha Verma", patient_phone="9876501234")
    s.record_caller_reply(call, "yes")
    assert s.commit_confirmed(call)["patient_id"] == pid  # the email account adopted its phone
    s.end_call(call, "agent_end")
    hist = client.get("/api/patient/history").json()
    assert hist["calls"][0]["outcome"] == "booked" and hist["appointments"][0]["patient_id"] == pid
    detail = client.get(f"/api/patient/calls/{call}").json()
    assert detail["receipts"][0]["doctor"] == "Dr. Meenal Joshi" and detail["receipts"][0]["fee_inr"] == 600
    other = s.start_call("voice", patient_id="CB-100001")
    assert client.get(f"/api/patient/calls/{other}").status_code == 404  # someone else's call


def test_availability_and_admin_system(client, logins):
    client.post("/api/login", json={"username": "frontdesk", "password": "s-pass"})
    a = client.get("/api/availability").json()
    assert len(a["doctors"]) == 14 and len(a["doctors"][0]["days"]) == 14
    kul = next(x for x in a["doctors"] if x["id"] == "D03")
    assert any(dd["reason"] == "doctor_on_leave" for dd in kul["days"])  # 17-21 Nov leave
    assert client.get("/api/admin/system").status_code == 403
    client.post("/api/login", json={"username": "admin", "password": "a-pass"})
    sysinfo = client.get("/api/admin/system").json()
    assert sysinfo["pipeline"]["llm"]["model"] and "table_rows" in sysinfo["all_time"]
