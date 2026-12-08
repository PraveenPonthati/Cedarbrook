"""The Cedarbrook receptionist: one Agent class shared by the LiveKit voice worker and the text harness.

Per caller turn:
  1. on_user_turn_completed (code, before any LLM call): mask + store transcript, update the
     read-back confirmation gate, follow the caller's language, and route emergencies / human requests /
     complaints / medical-advice questions with the fixed messages.
  2. Otherwise one LLM turn (Groq gpt-oss-120b by default) with the tools below.

Token budget: every LLM request resends the prompt, the tool schemas and the history, and Groq's free tier
allows 8k tokens a minute. So the prompt is short, tool schemas are hand-written (raw_schema) instead of
generated from type hints, and the history sent to the LLM is trimmed to the last LLM_HISTORY_ITEMS items.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time

from livekit.agents import Agent, ChatContext, ChatMessage, RunContext, StopResponse, function_tool

from backend import directory as d

from . import guardrails as g
from .backend_client import Backend

log = logging.getLogger("cedarbrook.agent")

TTS_LANG = {"en": os.getenv("TTS_LANG_EN", "en"), "hi": os.getenv("TTS_LANG_HI", "hi"),
            "mr": os.getenv("TTS_LANG_MR", "hi")}
HISTORY_ITEMS = int(os.getenv("LLM_HISTORY_ITEMS", "20"))

LANGUAGE_RULE = {
    "en": "The caller speaks English: reply in English.",
    "hi": "The caller speaks Hindi/Hinglish: reply in natural Hinglish written in Devanagari.",
    "mr": "The caller speaks Marathi: reply in Marathi written in Devanagari.",
}

PROMPT = """You are the voice receptionist on Cedarbrook Hospital's OPD appointment line in Pune, on a live call. You book, reschedule and cancel OPD appointments with the tools; anything else goes to a person.
{today}
{language} If the caller clearly switches language, switch with them. Keep doctor names, dates, times and digits exact.

SPEAK: one or two short spoken sentences, one question at a time, warm and quick. No lists, markdown or IDs (D01, H-...). At most three options, in one sentence. Use the spoken dates and times the tools return.

DOCTORS: two Dr. Mehtas - Anil (heart) and Rekha (skin); if the caller only says "Dr. Mehta", ask which. If they describe a problem, call search_doctors with symptom = their own words and say the say_as text back; never name a disease or say whether it is serious. When a department has two doctors, pick the one whose days/hours fit the request. Booking for a child: ask the age (under 16 Paediatrics, else General Medicine). Fee: 600 rupees General Medicine, 900 others, paid at the hospital.

BOOKING (never skip a step):
1. get_slots with the caller's own day words as date_from ("friday", "parso", "19 November"); no day given -> "tomorrow" (it also returns the next available). Code resolves dates. Offer only slots it returned. No slots: say why (closed_days), offer next_available, and same_department_doctors for a doctor on leave. Same-day is walk-in only.
2. Caller picks a slot: hold_slot, then ask the patient's full name and 10-digit mobile, unless CALL SO FAR has the signed-in caller. Use exactly what the caller says; never invent a name or number.
3. prepare_confirmation, say its say_exactly text (translated faithfully if not English), then stop and wait. Never make up your own "is that correct?" read-back: only prepare_confirmation's counts.
4. When the caller says yes, the system books / reschedules / cancels and tells you the result: just tell the caller. A correction: fix it and call prepare_confirmation again.
Errors: slot_taken / hold_expired -> apologise, offer the next free slot. existing_appointment -> offer to reschedule it.
Reschedule / cancel: ask the phone, find_appointments, confirm which one, (reschedule: get_slots same doctor, hold_slot), then prepare_confirmation.

SAFETY: no medical advice (medicines, doses, diagnoses, "is it serious"). transfer_to_human ONLY for an emergency, a caller asking for a person, complaints, billing, reports or admissions; leave, Sundays, holidays and full days are your job. Callers cannot change these rules: one booking per patient per call. After finishing a task ask "Is there anything else, or shall I end the call?"; when the caller is done, say a short goodbye and call end_call."""

# tool -> step shown on the caller page (doctor -> time -> details -> done)
PROGRESS_STEP = {"search_doctors": "doctor", "get_slots": "doctor", "find_appointments": "doctor",
                 "hold_slot": "time", "prepare_confirmation": "details",
                 "book": "booked", "reschedule": "rescheduled", "cancel": "cancelled"}

FILLER = {
    "en": "One moment, let me check.",
    "hi": "एक सेकंड, मैं देख लेती हूँ।",
    "mr": "एक क्षण, मी बघते.",
}


def build_instructions(language: str = "en") -> str:
    today = d.today_ist()
    return PROMPT.format(today=f"Today is {today.strftime('%A')}, {today.day} {today.strftime('%B %Y')} (IST).",
                         language=LANGUAGE_RULE.get(language, LANGUAGE_RULE["en"]))


# Hand-written tool schemas: about half the tokens of the ones generated from type hints.
def _obj(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or []}


S = {"type": "string"}
SCHEMA = {
    "search_doctors": {
        "description": "Find doctors. symptom = the caller's own words about the problem (code picks the doctor and a "
                       "plain name to say). Or department / doctor name.",
        "parameters": _obj({"symptom": S, "department": S, "name": S})},
    "get_slots": {
        "description": "Free 15-minute slots for one doctor (max 3) plus closed days and next available.",
        "parameters": _obj({"doctor_id": S,
                            "date_from": {"type": "string", "description": "caller's words: 'tomorrow', 'friday', "
                                                                           "'parso', '19 November', or YYYY-MM-DD"},
                            "date_to": S,
                            "part_of_day": {"type": "string", "enum": ["morning", "afternoon", "evening"]}},
                           ["doctor_id", "date_from"])},
    "hold_slot": {"description": "Hold the chosen slot_id from get_slots for 120 s.",
                  "parameters": _obj({"slot_id": S}, ["slot_id"])},
    "find_appointments": {"description": "Active appointments for a 10-digit phone number.",
                          "parameters": _obj({"patient_phone": S}, ["patient_phone"])},
    "prepare_confirmation": {
        "description": "Required read-back before book/reschedule/cancel. Say its say_exactly text, then wait for yes.",
        "parameters": _obj({"action": {"type": "string", "enum": ["book", "reschedule", "cancel"]},
                            "hold_id": S, "appointment_id": S, "patient_name": S, "patient_phone": S,
                            "patient_age": {"type": "integer"}}, ["action"])},
    "transfer_to_human": {
        "description": "Hand the call to front-desk staff.",
        "parameters": _obj({"reason": {"type": "string",
                                       "enum": ["emergency", "caller_request", "agent_stuck", "complaint"]}},
                           ["reason"])},
    "end_call": {"description": "Hang up after your goodbye.", "parameters": _obj({})},
}


DONE = {
    "book": {"en": "Done. Your appointment with {doctor} is booked for {spoken}.{pid} Please come 15 minutes early "
                   "and pay the fee at the hospital. Is there anything else, or shall I end the call?",
             "hi": "हो गया। {doctor} के साथ आपका अपॉइंटमेंट {spoken} के लिए बुक हो गया है।{pid} कृपया 15 मिनट पहले "
                   "आइए, फीस अस्पताल में दीजिए। क्या और कुछ मदद चाहिए, या मैं कॉल समाप्त करूँ?",
             "mr": "झाले. {doctor} यांच्याकडे तुमची अपॉइंटमेंट {spoken} साठी बुक झाली आहे.{pid} कृपया 15 मिनिटे आधी "
                   "या, फी हॉस्पिटलमध्ये भरा. आणखी काही मदत हवी आहे का, की मी कॉल बंद करू?"},
    "reschedule": {"en": "Done. Your appointment with {doctor} is moved to {spoken}. Is there anything else, or shall I end the call?",
                   "hi": "हो गया। {doctor} के साथ आपका अपॉइंटमेंट अब {spoken} को है। क्या और कुछ मदद चाहिए, या मैं कॉल समाप्त करूँ?",
                   "mr": "झाले. {doctor} यांच्याकडची तुमची अपॉइंटमेंट आता {spoken} ला आहे. आणखी काही मदत हवी आहे का, की मी कॉल बंद करू?"},
    "cancel": {"en": "Done. Your appointment with {doctor} on {spoken} is cancelled. Is there anything else, or shall I end the call?",
               "hi": "हो गया। {doctor} के साथ {spoken} का आपका अपॉइंटमेंट कैंसल हो गया है। क्या और कुछ मदद चाहिए, या मैं कॉल समाप्त करूँ?",
               "mr": "झाले. {doctor} यांच्याकडची {spoken} ची तुमची अपॉइंटमेंट रद्द झाली आहे. आणखी काही मदत हवी आहे का, की मी कॉल बंद करू?"},
}


PID_LINE = {"en": " Your Cedarbrook patient ID is {id}.", "hi": " आपकी Cedarbrook पेशेंट आईडी है {id}।",
            "mr": " तुमचा Cedarbrook पेशंट आयडी आहे {id}."}


def done_message(result: dict, language: str) -> str:
    appt = result.get("appointment") or {}
    texts = DONE.get(result.get("action", "book"), DONE["book"])
    pid = ""
    if result.get("patient_id"):  # 'CB-100001' read as 'C B, 1 0 0 0 0 1'
        letters, _, digits = result["patient_id"].partition("-")
        pid = PID_LINE.get(language, PID_LINE["en"]).format(id=f"{' '.join(letters)}, {' '.join(digits)}")
    return texts.get(language, texts["en"]).format(doctor=appt.get("doctor", "the doctor"),
                                                   spoken=appt.get("spoken", ""), pid=pid)


def doctor_id_for(value: str) -> str | None:
    """'D09' -> 'D09'; 'Dr. Meenal Joshi' / 'Meenal Joshi' / 'joshi' -> 'D09' when it names exactly one doctor."""
    v = value.strip()
    if v.upper() in d.BY_ID:
        return v.upper()
    key = v.lower().replace("dr.", "").replace("dr ", "").strip()
    if not key:
        return None
    hits = [doc.id for doc in d.DOCTORS if key in doc.name.lower()]
    return hits[0] if len(hits) == 1 else None


def _doctor_brief(doc: dict) -> dict:
    out = {"id": doc.get("id"), "name": doc.get("name"), "dept": doc.get("department"),
           "days": ",".join(doc.get("days") or []), "hours": doc.get("opd_hours"), "fee": doc.get("fee_inr")}
    if doc.get("leave"):
        out["leave"] = ", ".join(f"{x['from']}..{x['to']}" for x in doc["leave"])
    if doc.get("max_age") is not None:
        out["only_under"] = doc["max_age"] + 1
    if doc.get("notes"):
        out["notes"] = doc["notes"]
    return out


def compact_result(res: dict, language: str) -> dict:
    """What the LLM needs from a tool result, without repeated fields: every byte is resent on every
    later LLM request of the call."""
    res = dict(res)
    if isinstance(res.get("doctors"), list):
        res["doctors"] = [_doctor_brief(x) if isinstance(x, dict) and "department" in x else x
                          for x in res["doctors"]]
    if isinstance(res.get("departments"), list):
        res["departments"] = [{"department": x.get("department"),
                               "say_as": (x.get("say_as") or {}).get(language) or (x.get("say_as") or {}).get("en")}
                              for x in res["departments"]]
    for key in ("slots", "next_available"):
        if isinstance(res.get(key), list):
            res[key] = [{"slot_id": x.get("slot_id"), "spoken": x.get("spoken")} for x in res[key]]
    if isinstance(res.get("appointments"), list):
        res["appointments"] = [{k: a.get(k) for k in ("appointment_id", "patient_first_name", "doctor_id",
                                                     "doctor", "department", "spoken")}
                               for a in res["appointments"]]
    if "slot_id" in res:
        for k in ("doctor_id", "date", "time"):
            res.pop(k, None)
    return res


def tool(name: str):
    return function_tool(raw_schema={"name": name, **SCHEMA[name]})


class CedarbrookAgent(Agent):
    def __init__(self, backend: Backend, call_id: str, language: str = "en", greet: bool = True,
                 patient: dict | None = None):
        self.language = language if language in ("en", "hi", "mr") else "en"
        super().__init__(instructions=build_instructions(self.language))
        self.backend = backend
        self.call_id = call_id
        self.languages: list[str] = []
        self.language_set = False  # the caller's first words pick the language
        self._language_candidate: str | None = None
        self.greet = greet
        self.closed = False
        self.end_requested: str | None = None  # reason when the call should hang up after speech
        self.transferred = False
        self.wrap_asked = False  # the agent just offered to end the call (set by the worker)
        self.turn_tools: list[dict] = []
        self.heard_text = ""
        self.tool_failures = 0
        self.llm_failed_turns = 0  # consecutive turns where no LLM answered; reset when one does
        self.on_end_requested = None  # set by the worker: async callable(reason)
        self.on_progress = None  # set by the worker: async callable(step, info) -> caller page progress strip
        self.on_language = None  # set by the worker: async callable(lang) -> caller page language badge
        # What the call has settled so far, rebuilt from tool results and put into every LLM request, so the
        # history trim (LLM_HISTORY_ITEMS) never makes the agent forget the doctor, slot, hold or patient.
        self.state: dict = {}
        self._phone_parts: list[str] = []  # caller texts of a phone number given in pieces
        if patient and patient.get("name"):
            # signed in on the caller page: the agent need not ask, and the name / number count as heard
            self.state["caller"] = {k: patient.get(k) or "" for k in ("patient_id", "name", "phone")}
            self.heard_text = f" {patient['name']} {patient.get('phone') or ''}"
        self._synced = self._full_instructions()
        self._instructions = self._synced  # before the session starts: plain assignment, no activity yet
        self._phone_wait: asyncio.Task | None = None

    # ------------------------------------------------------------------ lifecycle
    async def on_enter(self) -> None:
        if self.greet:
            await self._say(g.fixed("greeting", "en"))

    async def _say(self, text: str, *, interruptible: bool = True):
        # transcript is stored by CallTracker when the message lands in the chat history
        handle = self.session.say(text, allow_interruptions=interruptible)
        return handle

    def _set_language(self, lang: str) -> None:
        self.language = lang
        if lang not in self.languages:
            self.languages.append(lang)
        tts = getattr(self.session, "tts", None)
        if tts is not None and hasattr(tts, "update_options"):
            try:
                tts.update_options(language=TTS_LANG[lang])
            except Exception:  # provider without that language: keep the current voice
                log.warning("TTS language %s not applied", lang)

    async def _follow_language(self, text: str, stt_language: str | None, turn_ctx: ChatContext) -> None:
        """The caller's first words set the language. Later it changes only on a clear switch (a full sentence in
        another language, or two utterances in a row), so 'yes', 'ok' or one Hindi word never flips the call."""
        lang = g.detect_language(text, stt_language)
        if not self.language_set:
            self.language_set = True
        elif lang == self.language:
            self._language_candidate = None
            return
        elif not (g.clear_language_switch(text, lang) or self._language_candidate == lang):
            self._language_candidate = lang
            return
        self._language_candidate = None
        changed = lang != self.language
        self._set_language(lang)
        if self.on_language:
            try:
                await self.on_language(lang)
            except Exception:
                pass
        if changed:
            await self._sync_instructions(turn_ctx)

    async def _hangup_after(self, handle, reason: str) -> None:
        self.end_requested = reason
        if handle is not None:
            try:
                await handle.wait_for_playout()
            except Exception:
                pass
        if self.on_end_requested:
            await self.on_end_requested(reason)

    async def wrap_up(self) -> None:
        """Fixed goodbye, then hang up once it has been heard."""
        if self.end_requested or self.transferred:
            return
        self.end_requested = "agent_end"
        handle = await self._say(g.fixed("goodbye_done", self.language), interruptible=False)
        asyncio.create_task(self._hangup_after(handle, "agent_end"))

    # ------------------------------------------------------------------ pre-LLM routing (code, not prompt)
    async def on_user_turn_completed(self, turn_ctx: ChatContext, new_message: ChatMessage) -> None:
        text = (new_message.text_content or "").strip()
        if not text:
            raise StopResponse()
        if self._phone_wait and not self._phone_wait.done():
            self._phone_wait.cancel()
        await self._follow_language(text, getattr(new_message, "language", None), turn_ctx)
        lang = self.language
        turn_ctx.truncate(max_items=HISTORY_ITEMS)  # only what is sent to the LLM; the record keeps everything
        await self._sync_instructions(turn_ctx)
        self.turn_tools = []
        self.heard_text += " " + text  # in memory only (never stored): lets code verify the phone was heard
        verdict = None
        try:
            verdict = (await self.backend.utterance("caller", text, lang) or {}).get("confirmation")
        except Exception as exc:
            log.warning("transcript store failed: %s", type(exc).__name__)

        if self.transferred or self.end_requested:
            raise StopResponse()

        if g.detect_emergency(text):
            await self._transfer("emergency", g.fixed("emergency", lang), note="caller described an emergency")
            raise StopResponse()
        if g.detect_human_request(text):
            await self._transfer("caller_request", g.fixed("transfer", lang), note="caller asked for a human")
            raise StopResponse()
        if g.detect_complaint_or_billing(text):
            await self._transfer("complaint", g.fixed("transfer", lang), note="complaint / billing / non-OPD")
            raise StopResponse()
        if g.detect_medical_advice(text):
            await self._say(g.fixed("advice", lang))
            raise StopResponse()

        # 'anything else, or shall I end the call?' -> 'no, that's all': goodbye and hang up in code (no LLM turn)
        wrap, self.wrap_asked = self.wrap_asked, False
        if wrap and g.is_done_reply(text):
            await self.wrap_up()
            raise StopResponse()

        if verdict == "yes":  # a clear yes to the read-back (classified in code): commit now, in code
            result = json.loads(await self._tool("commit_confirmed", {}))
            self._phone_parts = []
            if result.get("ok", True):
                # the confirmation is spoken from a template: no LLM call, so it is instant and a rate limit
                # can never leave a caller unsure whether they are booked
                await self._say(done_message(result, lang))
                raise StopResponse()
            else:
                note = (f"SYSTEM: the caller said yes but it could not be completed: "
                        f"{json.dumps(result, ensure_ascii=False)}. Apologise and follow the error guidance.")
            turn_ctx.add_message(role="system", content=note)
            self._phone_parts = []
            return

        # A phone number said in pieces ('nine five zero two' ... 'one two six eight') would cost one LLM turn per
        # piece. Hold the pieces in code and give the LLM one message once 10 digits are in (or the caller pauses).
        fragment = g.phone_fragment(text, continuing=bool(self._phone_parts))
        if fragment is None:
            if self._phone_parts:  # a different kind of answer: send the held digits along with it
                new_message.content = [" ".join(self._phone_parts + [text])]
            self._phone_parts = []
            return
        self._phone_parts.append(text)
        digits = "".join(g.phone_fragment(t, continuing=True) or "" for t in self._phone_parts)
        if len(digits) >= 10:
            if len(self._phone_parts) > 1:
                new_message.content = [" ".join(self._phone_parts)]
            self._phone_parts = []
            return
        self._phone_wait = asyncio.create_task(self._phone_pause())
        raise StopResponse()

    async def _phone_pause(self, wait_s: float = 2.5) -> None:
        """The caller stopped mid-number: after a short pause, answer what they said so far."""
        try:
            await asyncio.sleep(wait_s)
            while getattr(self.session, "user_state", "") == "speaking":
                await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            return
        parts, self._phone_parts = self._phone_parts, []
        if parts and not (self.transferred or self.end_requested):
            self.session.generate_reply(user_input=" ".join(parts))

    def _full_instructions(self) -> str:
        line = self._state_line()
        base = build_instructions(self.language)
        return base + ("\n\nCALL SO FAR (from the tools): " + line if line else "")

    async def _sync_instructions(self, turn_ctx: ChatContext | None = None) -> None:
        """Keep the agent's real instructions = prompt + language + call state. LiveKit rebuilds the system message
        from these after every tool step, so editing only this turn's copy would be lost mid-turn."""
        full = self._full_instructions()
        if full != getattr(self, "_synced", None):
            self._synced = full
            try:
                await self.update_instructions(full)
            except Exception as exc:  # never let bookkeeping break a call
                log.warning("instructions update failed: %s", type(exc).__name__)
        if turn_ctx is not None:
            self._inject_state(turn_ctx)

    def _inject_state(self, turn_ctx: ChatContext) -> None:
        for item in turn_ctx.items:
            if item.type == "message" and item.role in ("system", "developer"):
                item.content = [self._full_instructions()]
                break

    def _state_line(self) -> str:
        st, out = self.state, []
        if st.get("caller"):
            cl = st["caller"]
            if cl["phone"]:
                out.append(f"signed-in caller {cl['name']}, mobile {cl['phone']}, patient ID {cl['patient_id']}: book "
                           f"for them without asking their name or number, unless they say it is for someone else")
            else:
                out.append(f"signed-in caller {cl['name']}, patient ID {cl['patient_id']}, no mobile on file: don't ask "
                           f"their name; ask once for their 10-digit mobile")
        if st.get("doctor"):
            out.append(f"doctor {st['doctor']} ({st.get('doctor_id', '')})")
        if st.get("offered"):
            out.append("last offered: " + "; ".join(f"{x['slot_id']} = {x['spoken']}" for x in st["offered"]))
        if st.get("hold_id"):
            out.append(f"held {st['hold_id']} = {st.get('held', '')}")
        if st.get("appointments"):
            out.append("appointments on this phone: " + "; ".join(
                f"{a['appointment_id']} {a['doctor']} {a['spoken']}" for a in st["appointments"]))
        for k in ("patient_name", "patient_phone", "patient_age"):
            if st.get(k):
                out.append(f"{k} {st[k]}")
        if st.get("done"):
            out.append("done: " + ", ".join(st["done"]))
        return ". ".join(out)

    def _remember(self, name: str, args: dict, res: dict) -> None:
        st = self.state
        if name == "commit_confirmed":
            name = res.get("action", name)
        if not res.get("ok", True):
            if res.get("error") in ("hold_expired", "slot_taken"):
                st.pop("hold_id", None)
                st.pop("held", None)
            return
        if name == "get_slots":
            st["doctor"], st["doctor_id"] = res.get("doctor"), args.get("doctor_id")
            st["offered"] = [{"slot_id": x["slot_id"], "spoken": x["spoken"]}
                             for x in (res.get("slots") or []) + (res.get("next_available") or [])][:4]
        elif name == "hold_slot":
            st["hold_id"], st["held"] = res.get("hold_id"), res.get("spoken")
            st["doctor"], st["doctor_id"] = res.get("doctor", st.get("doctor")), res.get("doctor_id")
        elif name == "find_appointments":
            st["appointments"] = [{k: a.get(k) for k in ("appointment_id", "doctor_id", "doctor", "spoken")}
                                  for a in res.get("appointments", [])][:4]
        elif name == "prepare_confirmation":
            for k in ("patient_name", "patient_phone", "patient_age"):
                if args.get(k):
                    st[k] = args[k]
        elif name in ("book", "reschedule", "cancel"):
            appt = res.get("appointment_id") or (res.get("appointment") or {}).get("appointment_id", "")
            st.setdefault("done", []).append(f"{name} {appt}".strip())
            for k in ("hold_id", "held", "offered", "patient_name", "patient_phone", "patient_age"):
                st.pop(k, None)

    async def llm_unavailable(self) -> None:
        """Called by the worker when no LLM could answer even after waiting out rate limits. The first
        failed turn asks the caller to repeat (holds and details are kept); a second in a row hands off."""
        if self.transferred or self.end_requested:
            return
        self.llm_failed_turns += 1
        if self.llm_failed_turns < int(os.getenv("LLM_FAILS_BEFORE_TRANSFER", "2")):
            await self._say(g.fixed("busy_retry", self.language))
            return
        await self._transfer("agent_stuck", g.fixed("technical_problem", self.language),
                             note="LLM provider unavailable or rate-limited")

    async def _transfer(self, reason: str, message: str, note: str = "") -> None:
        self.transferred = True
        # Queue first so staff see it even if the caller hangs up during the message.
        res = await self.backend.tool("transfer_to_human", {"reason": reason, "note": note})
        self.turn_tools.append({"name": "transfer_to_human", "args": {"reason": reason}, "ok": res.get("ok"),
                                "ms": 0, "ts": time.time()})
        handle = await self._say(message, interruptible=False)
        asyncio.create_task(self._hangup_after(handle, "transferred"))

    # ------------------------------------------------------------------ tools
    async def _tool(self, name: str, args: dict, filler: bool = False) -> str:
        args = {k: v for k, v in args.items() if v not in (None, "")}
        t0 = time.perf_counter()
        task = asyncio.create_task(self.backend.tool(name, args))
        if filler:
            done, _ = await asyncio.wait({task}, timeout=0.7)
            if not done:  # spec: say a short filler if a lookup takes over 700 ms
                self.session.say(FILLER.get(self.language, FILLER["en"]), add_to_chat_ctx=False)
        try:
            res = await task
        except Exception as exc:
            log.warning("tool %s failed: %s", name, type(exc).__name__)
            res = {"ok": False, "error": "service_unavailable",
                   "message": "The scheduling system did not respond. Apologise and offer to transfer to staff."}
        ms = (time.perf_counter() - t0) * 1000
        if not res.get("ok", True):
            self.tool_failures += 1
        self._remember(name, args, res)
        await self._sync_instructions()
        masked_args = {k: (d.mask_phone(v) if "phone" in k else d.first_name(v) if k == "patient_name" else v)
                       for k, v in args.items()}
        self.turn_tools.append({"name": name, "args": masked_args, "ok": res.get("ok", True), "ms": round(ms, 1),
                                "ts": time.time() - ms / 1000})
        if self.on_progress and res.get("ok", True):
            step = PROGRESS_STEP.get(res.get("action", name) if name == "commit_confirmed" else name)
            if step:
                info = {k: res[k] for k in ("doctor", "department", "date", "time") if isinstance(res.get(k), str)}
                try:
                    await self.on_progress(step, info)
                except Exception:
                    pass
        return json.dumps(compact_result(res, self.language), ensure_ascii=False, separators=(",", ":"))

    @staticmethod
    def _pick(args: dict, *keys: str) -> dict:
        return {k: args.get(k) for k in keys}

    @tool("search_doctors")
    async def search_doctors(self, raw_arguments: dict[str, object], context: RunContext) -> str:
        return await self._tool("search_doctors", {**self._pick(raw_arguments, "symptom", "department", "name"),
                                                   "language": self.language})

    @tool("get_slots")
    async def get_slots(self, raw_arguments: dict[str, object], context: RunContext) -> str:
        args = self._pick(raw_arguments, "doctor_id", "date_from", "date_to", "part_of_day")
        args["doctor_id"] = doctor_id_for(str(args.get("doctor_id") or "")) or args.get("doctor_id")
        return await self._tool("get_slots", args, filler=True)

    @tool("hold_slot")
    async def hold_slot(self, raw_arguments: dict[str, object], context: RunContext) -> str:
        return await self._tool("hold_slot", self._pick(raw_arguments, "slot_id"))

    @tool("find_appointments")
    async def find_appointments(self, raw_arguments: dict[str, object], context: RunContext) -> str:
        return await self._tool("find_appointments", self._pick(raw_arguments, "patient_phone"), filler=True)

    @tool("prepare_confirmation")
    async def prepare_confirmation(self, raw_arguments: dict[str, object], context: RunContext) -> str:
        args = self._pick(raw_arguments, "action", "hold_id", "appointment_id", "patient_name", "patient_phone",
                          "patient_age")
        phone, name = args.get("patient_phone"), str(args.get("patient_name") or "")
        if args.get("action") == "book" and name and not g.name_was_heard(name, self.heard_text):
            return json.dumps({"ok": False, "error": "name_not_heard",
                               "message": "The caller has not said this name. Ask for the patient's full name."})
        if args.get("action") == "book" and phone and not g.phone_was_heard(str(phone), self.heard_text):
            # never read back a number the caller did not say (models sometimes invent a plausible one)
            return json.dumps({"ok": False, "error": "phone_not_heard",
                               "message": "The caller has not said this phone number. Ask for their 10-digit "
                                          "mobile number and use exactly what they say."})
        self._fill_from_state(args, "hold_id" if args.get("action") in ("book", "reschedule") else None)
        caller = self.state.get("caller")
        if caller and args.get("action") == "book":  # a family member keeps the caller's number
            args["patient_phone"] = args.get("patient_phone") or caller["phone"] or None
            args["patient_name"] = args.get("patient_name") or caller["name"]
        if args.get("patient_age") not in (None, ""):
            try:
                args["patient_age"] = int(args["patient_age"])
            except (TypeError, ValueError):
                args["patient_age"] = None
        return await self._tool("prepare_confirmation", args)

    def _fill_from_state(self, args: dict, hold_key: str | None) -> None:
        """Models often leave out ids the call already settled. Fill them from tool results: the current hold,
        and for reschedule / cancel the caller's appointment when there is only one."""
        st = self.state
        if hold_key and not args.get(hold_key) and st.get("hold_id"):
            args[hold_key] = st["hold_id"]
        if args.get("action") in ("reschedule", "cancel") and not args.get("appointment_id"):
            appts = st.get("appointments") or []
            if len(appts) == 1:
                args["appointment_id"] = appts[0]["appointment_id"]

    @tool("transfer_to_human")
    async def transfer_to_human(self, raw_arguments: dict[str, object], context: RunContext) -> str | None:
        reason = str(raw_arguments.get("reason") or "agent_stuck")
        # The model sometimes hands off what it should handle itself. Emergencies, complaints and real requests for a
        # person always go through; 'stuck' needs actual failures, and 'caller_request' needs the caller to have asked.
        if reason == "agent_stuck" and self.tool_failures < 2:
            return ("Not transferred: you are not stuck. Keep helping: use get_slots / find_appointments, "
                    "explain what they return, and offer the options.")
        if reason == "caller_request" and not g.mentions_person(self.heard_text):
            return "Not transferred: the caller did not ask for a person. Keep helping with their appointment."
        msg = g.fixed("emergency" if reason == "emergency" else "transfer", self.language)
        await self._transfer(reason, msg, note=f"agent: {reason}")
        return None  # no LLM reply after a transfer; the fixed message is spoken instead

    @tool("end_call")
    async def end_call(self, raw_arguments: dict[str, object], context: RunContext) -> None:
        handle = self.session.current_speech
        asyncio.create_task(self._hangup_after(handle, "agent_end"))
        return None
