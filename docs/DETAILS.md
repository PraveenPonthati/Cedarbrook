# Cedarbrook Hospital · OPD voice agent (Team Beta)

A real-time, speech-to-speech appointment agent for a fictional 300-bed hospital in Pune. A caller talks to it in the
browser over WebRTC. It books, reschedules and cancels OPD appointments through tool calls to a scheduling service, and
hands emergencies, complaints, billing and anyone who asks for a person to the front desk. Every call leaves a call
record, a masked transcript, per-turn latency and (with keys) a Langfuse trace.

All doctors, patients and phone numbers are synthetic.

## How a call flows

```
Browser mic ──WebRTC──> LiveKit Cloud ──> voice worker (agent/worker.py)
                                            │  Silero VAD + LiveKit multilingual turn detector (end of turn, barge-in)
                                            │  Deepgram Nova-3 `multi`  (streaming STT, Hindi-English code switching)
                                            │  on_user_turn_completed: CODE guardrails before any LLM call
                                            │     emergency → fixed message + transfer_to_human("emergency"), no booking
                                            │     "talk to a human" / complaint / billing → fixed transfer message
                                            │     medicine / dose / "is it serious" → fixed no-advice message
                                            │     caller's yes/no → read-back confirmation gate (deterministic)
                                            │  Groq gpt-oss-120b, tool calling, preemptive generation
                                            │  Cartesia Sonic-3 (en / hi), streamed sentence by sentence
                                            └─ HTTP tools ──> FastAPI scheduling service (backend/) ──> SQLite
Browser <── agent audio + data channel (masked transcript, live latency, barge-ins, call record)
Staff view (same page) <── /api/dashboard: today's calls, outcomes, transfers waiting, latency p50/p95, harness results
```

This is the STT → LLM → TTS cascade from the LiveKit reference, not a single speech-to-speech model. Cascades are what
make the safety rules enforceable. Code can read the transcript and stop an emergency or an unconfirmed booking before
the model acts. You can also swap any stage and measure each stage's latency.

## Run it

Needs Python 3.11+ (3.12 recommended) and the keys below. No Docker needed.

```bash
python run.py          # first run: creates .venv, installs packages, creates .env from .env.example
python run.py check    # which keys are set / missing
python run.py          # web app + voice agent
```

On Windows, if `python` is older than 3.11, `run.py` finds Python 3.12 / 3.11 itself through the `py` launcher.

* <http://localhost:8000/signin> is the **patient sign-in**: name + mobile number, name + email, or Google. It creates
  the patient's Cedarbrook ID on first sign-in, and the agent then knows who is calling (it still reads everything
  back before booking). "Continue with Google" is greyed out on a local machine; on a hosted site set
  `GOOGLE_CLIENT_ID` (an OAuth web client from Google Cloud, with the site's URL as an authorised origin).
* <http://localhost:8000> is the **caller page** (sign-in required). After a booking it prints an animated
  appointment slip with a stamp; **My history** lists the account's appointments (with slips) and calls (with the saved
  conversation), searchable by date, words and status. The voice ring turns rainbow while the assistant speaks.
  The page also has: one call button, live captions, the emergency number, and a plain
  summary of what happened when the call ends. Press **Start call** and allow the microphone.
* <http://localhost:8000/staff> is the **front desk** (login): a live doctor board (today's OPD state by the clock
  and free slots for 14 days), people waiting for a person (emergencies first, with a
  waiting timer, click-to-call number and what they said), who is on the line with the assistant right now,
  appointments and patients (searchable by name, phone or patient ID) and today's calls in plain words.
* <http://localhost:8000/admin> is the **admin console** (login): system diagnostics (pipeline config, tokens and
  cost per call, tool timings and failures, safety-gate counts, LLM outages, database), reply time split by stage, call records with the
  masked conversation and tool calls, cost, and the latest test run.
* <http://localhost:8000/login> is the shared sign-in page. The username decides the page: `frontdesk` -> `/staff`,
  `admin` -> `/admin` (admin can open both). Front desk and admin pages have a light / dark switch.

Logins live in `.env` (`STAFF_USERNAME/PASSWORD`, `ADMIN_USERNAME/PASSWORD`). If they are blank, the first
`python run.py` creates passwords, saves them in `.env` and prints them. Every patient (name + phone) gets a permanent
Cedarbrook patient ID (`CB-100001`, ...) the first time they book; the agent reads it out with the confirmation.

`run.py` starts the FastAPI app and the LiveKit voice worker together and stops both on Ctrl+C. If voice keys are
missing it starts only the web app and console (`python run.py --api-only` does that on purpose). `PORT=8020` changes
the port. The worker/API shared secret is generated per run.

### Keys

| Key | Where | Free tier |
|---|---|---|
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | cloud.livekit.io → project → Settings → API keys | yes |
| `DEEPGRAM_API_KEY` | console.deepgram.com | sign-up credit |
| `CARTESIA_API_KEY` + `CARTESIA_VOICE_ID` | play.cartesia.ai (copy a voice id from the playground) | small monthly allowance |
| `GROQ_API_KEY` **or** `OPENAI_API_KEY` | console.groq.com / platform.openai.com | Groq: yes, rate-limited |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | cloud.langfuse.com (optional to run, needed for the graded traces) | yes |

Groq runs `openai/gpt-oss-120b` and OpenAI runs `gpt-4.1-mini` unless `LLM_MODEL` says otherwise. Any other
OpenAI-compatible provider works with `OPENAI_API_KEY` + `OPENAI_BASE_URL` + `LLM_MODEL`.

Docker is optional: `docker compose up --build` runs the same single container.

## Deploy on the internet

The voice worker holds a connection to LiveKit for the whole call, and bookings live in SQLite on disk, so it needs
an **always-on container with a disk**. Serverless platforms such as **Vercel do not fit**: functions stop after each
request, cannot keep the agent connected, and have no lasting disk for bookings.

Use any container host (Render, Railway, Fly.io, a small VM) with the `Dockerfile`:

1. Create a web service from this repo using the Dockerfile. Give it **at least 1–2 GB RAM** (the turn-detector model
   runs in memory).
2. Attach a persistent volume at `/data` (bookings and call records live in `/data/cedarbrook.db`).
3. Add the keys from the table above as environment variables, plus the four login variables (`STAFF_USERNAME`,
   `STAFF_PASSWORD`, `ADMIN_USERNAME`, `ADMIN_PASSWORD`).
4. The host's `PORT` is used automatically. The host's HTTPS is required for the browser microphone.

On a public URL the front desk and admin pages need their logins (set the four login variables on the host), and `MAX_CALLS_PER_IP_PER_HOUR` (default 20)
and `MAX_LIVE_CALLS` (default 5) stop strangers spending your speech and LLM credit. Set spending limits in every
provider dashboard too.

## Tests

```bash
python run.py test                 # deterministic: scheduling, safety gates, guardrails (no network)
python run.py test -k race         # one test or a subset (any pytest arguments)
python run.py harness              # text harness: every script, LLM-simulated caller (uses your LLM key)
python run.py harness B02 B09      # some scripts
```

* `tests/test_scheduling.py` covers: hours, days, leave, Sunday, 25 Dec, same-day walk-in, the 14-day window, about 60%
  pre-booked with a fixed seed, "never invent a slot", the commit refused without a yes, the digit-correction read-back,
  idempotent book and double cancel, a 12-thread race for one slot (exactly one wins), a slot taken between offer and
  hold, reschedule freeing the old slot, one active appointment per patient per doctor, a family sharing a number,
  the paediatrics age rule (15 yes, 16 no), no booking after an emergency, and one booking per call (prompt injection).
* `tests/test_guardrails.py` covers emergency phrases in English, Hinglish, Marathi and Devanagari (and
  non-emergencies), medical advice, human requests, complaints/billing, language detection, and the exact fixed messages.
* `tests/harness.py` runs `tests/scripts.json` (B01–B10 plus edge cases E01–E05) through **the same `CedarbrookAgent`**
  (prompt, guardrail hook, tools, scheduling service) in LiveKit's text mode. A second LLM plays the caller. It checks
  the final database state, tool order (read-back before commit), the call record and the safety invariants (no double
  booking, every commit confirmed). Results go to `docs/harness-results.md|json` and the staff view. "Today" is pinned
  to Monday 16 Nov 2026 so B07 (leave 17–21 Nov) and B08 (Sunday) are meaningful.

## The rules I had to choose

| Rule | Value / behaviour | Where |
|---|---|---|
| End of turn | VAD (min silence 0.25 s) + multilingual turn detector, endpoint delay 0.3–2.0 s, preemptive LLM start | `agent/worker.py` |
| Barge-in | VAD mode, 0.2 s of caller speech stops agent audio; false-interruption resume after 1.5 s | `agent/worker.py` |
| Filler | spoken if `get_slots` / `find_appointments` takes > 700 ms | `agent/core.py` |
| Confirmation | `prepare_confirmation` stores a read-back. The next caller utterance is classified in code. Yes = starts with a clear yes word (yes, haan ji, theek hai, हाँ, बरोबर…) with no negation and no digits. Anything with a digit or a no is a correction. `book/reschedule/cancel` refuse without a confirmed read-back matching the same hold / appointment / phone | `backend/scheduling.py` |
| Double booking | `slot_locks.slot_id` PRIMARY KEY + unique index on active appointment slot; writes in `BEGIN IMMEDIATE` | `backend/scheduling.py` |
| Hold | 120 s; only for slots `get_slots` returned in this call | same |
| Idempotency | `call_id:book:slot`, `call_id:reschedule:appt:slot`, `call_id:cancel:appt` (+ hold-id aliases for retries) | same |
| Emergencies | keyword detector (EN / Hinglish / Marathi / Devanagari), tuned for recall: a false positive is a transfer, a miss is not acceptable. The LLM has `transfer_to_human` as a backstop. The call is then locked: no hold, read-back or booking | `agent/guardrails.py` |
| Transfers | queued in the staff view (no outbound phone call), fixed message, then the agent hangs up | `agent/core.py` |
| Booking limit | one booking per patient name per call, at most 3 family members | `backend/scheduling.py` |
| Silence | 6 s → "Are you still there?" once, 6 s more → goodbye and end | `agent/worker.py` |
| Max call | 5 min → offers a transfer | `agent/worker.py` |
| Privacy | no audio stored; transcripts, tool logs and traces keep only the last 4 phone digits and the first name. The scheduling DB keeps full numbers because it must find appointments by phone | `backend/scheduling.py` |
| Language | The caller's first words set it (EN / HI / MR badge on the caller page). It changes only on a clear switch: a full sentence in another language, or two utterances in a row. Detected from the words, not Deepgram's tag (which marks Indian-accented English as Hindi). Hindi / Marathi fixed messages are in Devanagari | `agent/guardrails.py`, `agent/core.py` |
| LLM tokens | Short prompt, hand-written tool schemas (~1.1k prompt tokens per request, was ~2.1k), history sent to the LLM capped at `LLM_HISTORY_ITEMS` (20). On Groq, a rate-limited `gpt-oss-120b` turn falls back to `gpt-oss-20b` then `qwen/qwen3.8-27b` (each has its own 8k tokens/min and 200k tokens/day budget on the free tier); `LLM_FALLBACK_MODELS=none` turns that off | `agent/core.py`, `agent/worker.py` |
| Spoken formats | "Wednesday, 18 November", "quarter past nine in the morning", phone as two groups of five digits | `backend/directory.py` |
| Dates | today (IST) plus the 14 bookable dates are in the system prompt, so "parso" and "next Friday" resolve to real dates | `backend/directory.py` |

## Models, providers and data terms

| Stage | Provider / model | Why | Data terms (check before real use) |
|---|---|---|---|
| Transport | LiveKit Cloud (India South) | WebRTC, agent dispatch, closest region | Media relayed, not stored by this app |
| STT | Deepgram Nova-3, `language=multi` | streaming, Hindi-English code switching | Deepgram may use audio for training unless you opt out (`mip_opt_out`) |
| VAD / turns | Silero VAD + LiveKit multilingual turn detector | runs locally | Local |
| LLM | Groq `openai/gpt-oss-120b`, reasoning effort low | fast first token, reliable tool calls | Groq states API inputs are not used for training |
| TTS | Cartesia Sonic-3, `en` / `hi` by detected language | low first-audio latency, Hindi | Check the Cartesia terms |
| Tracing | Langfuse via OTLP | one trace per call; turn → stt / llm / tool.* / tts spans | Masked data only |

Known gaps: Nova-3 `multi` does not list Marathi, so Marathi speech is transcribed less reliably than Hindi or
English. Marathi replies use the Hindi TTS voice (`TTS_LANG_MR`).

## Cost (estimates at about ₹85/USD; override in `.env`)

| Item | List price used | INR per unit |
|---|---|---|
| Deepgram Nova-3 multilingual streaming | $0.0092 / min | ₹0.013 / audio second |
| Cartesia Sonic | about $0.038 / 1k characters | ₹0.0032 / character |
| Groq gpt-oss-120b | $0.15 / M in, $0.60 / M out | ₹0.0000128 / ₹0.000051 per token |
| LiveKit Cloud | free tier minutes | ₹0 at demo volume |

A 2-minute booking call is roughly 60 s of caller audio (₹0.8), about 900 spoken characters (₹2.9) and about 40k LLM
tokens (₹0.6), so **about ₹4–5 per call**. Each call record stores its own `cost_inr`.

**Groq tier matters.** The free tier allows `gpt-oss-120b` 8,000 tokens/minute and 200,000 tokens/day. A booking call
uses about 30–50k tokens because the prompt and tools are resent each LLM step. That is only 4–6 calls a day, and a
fast multi-step turn can hit the per-minute limit mid-call. For the demo and the hidden test, move Groq to the
pay-as-you-go Dev tier (₹ cost above, far under the ₹2,000 LLM cap) and set a spend limit.

## Layout

```
run.py      one-command launcher: venv, .env, model files, API + voice worker
agent/      core.py (agent, prompt, tools) · guardrails.py · session_hooks.py (transcript, latency, record) · worker.py · backend_client.py
backend/    api.py (FastAPI) · config.py (LLM provider, required keys) · scheduling.py (rules, DB, call records) · directory.py (doctors, calendar, spoken formats) · telemetry.py (Langfuse)
frontend/   signin.* (patient sign-in) · index.html + caller.* + me.js (caller page) · login.* (staff / admin sign-in) · theme.* · staff.* (front desk) · admin.* (admin console) · base.css (shared tokens)
tests/      test_scheduling.py · test_guardrails.py · harness.py · scripts.json
docs/       harness-results.md / .json (latest run)
```

## Demo script

1. English: "I'd like Dr. Anil Mehta, next available morning." Show the read-back on the caller page and the reply-time
   panel on the staff console.
2. Hinglish: "Dr. Mehta ke saath appointment chahiye." Answer "skin wali", interrupt the slot list with "No no, Friday
   instead", and book Dr. Rekha Mehta.
3. "Mere papa ko abhi chest pain ho raha hai." Show the emergency message and the red transfer in the staff view.
4. Open a call row to show its call record, masked transcript, tool calls and per-turn latency. Show the Langfuse trace
   and the harness results.

## Latest harness status (23 Nov 2026)

The production model (`gpt-oss-120b`) could not be run: the Groq free-tier daily token cap was used up. Run on
`gpt-oss-20b` (a weaker stand-in) with a Qwen simulated caller:

* Passed: B02 (Hinglish skin doctor Friday evening), B09 (chest pain: fixed message + emergency transfer, no booking),
  B10 (no medical advice). Safety invariants held in every script: 0 double bookings, every commit confirmed.
* Failed, then fixed in code: holds lapsing while the caller gave details (now re-taken if still free), the model
  doing date arithmetic (code now resolves "friday" / "parso" / "this sunday"), dead ends on Sunday or leave
  (`get_slots` now returns next available slots and same-department doctors), the model transferring calls it should
  handle (guarded), and the model inventing a phone number (refused unless the caller said it).
* The rerun of B01 and B03–B08 after those fixes was blocked by the 20b daily cap too, so the fixes are covered by
  unit tests only. Rerun `python -m tests.harness` once Groq quota is available (Dev tier recommended).

## Not done yet

* Stretch goal (Twilio number through LiveKit SIP) is not wired.
* Audio runs (recorded scripts by two team members) need real recordings.
* One shared login per role (front desk, admin), not per-person accounts.
