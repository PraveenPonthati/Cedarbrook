"""LiveKit voice worker: browser WebRTC audio -> Deepgram Nova-3 (multi) + Silero VAD + multilingual turn
detector -> Groq LLM with tools -> Cartesia Sonic-3, streamed sentence by sentence.

Run:  python -m agent.worker dev      (or `start` in production, `download-files` once at build time)
"""
from __future__ import annotations

import asyncio
import json
import logging
import os

from dotenv import load_dotenv

load_dotenv()

from livekit.agents import AgentServer, AgentSession, APIConnectOptions, JobContext, JobProcess, cli, llm  # noqa: E402
from livekit.agents.voice.agent_session import SessionConnectOptions  # noqa: E402
from livekit.plugins import cartesia, deepgram, openai, silero  # noqa: E402
from livekit.plugins.turn_detector.multilingual import MultilingualModel  # noqa: E402

from backend.config import llm_config  # noqa: E402

from . import guardrails as g  # noqa: E402
from .backend_client import HttpBackend  # noqa: E402
from .core import TTS_LANG, CedarbrookAgent  # noqa: E402
from .session_hooks import CallTracker  # noqa: E402

log = logging.getLogger("cedarbrook.worker")
SILENCE_S = float(os.getenv("SILENCE_SECONDS", "6"))
WRAP_SILENCE_S = float(os.getenv("WRAP_SILENCE_SECONDS", "10"))  # no answer to "shall I end the call?" -> hang up
MAX_CALL_S = float(os.getenv("MAX_CALL_SECONDS", "300"))


def build_llm(model: str | None = None) -> openai.LLM:
    cfg = llm_config()
    if not cfg["api_key"]:
        raise RuntimeError("No LLM key: set GROQ_API_KEY or OPENAI_API_KEY in .env")
    model = model or cfg["model"]
    kwargs = dict(model=model, base_url=cfg["base_url"], api_key=cfg["api_key"], temperature=0.3,
                  parallel_tool_calls=False,
                  _strict_tool_schema=False)
    if "gpt-oss" in model:
        kwargs["reasoning_effort"] = os.getenv("LLM_REASONING_EFFORT", "low")
    return openai.LLM(**kwargs)


def fallback_models() -> list[str]:
    """Groq's free tier allows 8k tokens/min and 200k tokens/day *per model*, so on Groq each extra model is an
    extra budget: when gpt-oss-120b is rate-limited the turn goes to gpt-oss-20b, then qwen3.8-27b. LLM_FALLBACK_MODELS overrides
    (comma separated); set it to 'none' to use one model only."""
    raw = os.getenv("LLM_FALLBACK_MODELS")
    if raw is None:
        cfg = llm_config()
        if cfg["provider"] != "groq":
            return []
        # each Groq model has its own per-minute AND per-day token budget (200k/day on the free tier)
        return [m for m in ("openai/gpt-oss-20b", "qwen/qwen3.8-27b") if m != cfg["model"]]
    return [m.strip() for m in raw.split(",") if m.strip() and m.strip().lower() != "none"]


def _cooldown_recovery(self, failed_llm) -> None:
    """LiveKit's FallbackAdapter checks whether a failed model is back by re-sending the whole turn's request to
    it in the background and discarding the answer. On a tokens-per-minute limit that spends the very budget we
    are short of. Instead, mark the model available again after a cooldown, without any request."""
    adapter = self._fallback_adapter
    status = adapter._status[adapter._llm_instances.index(failed_llm)]
    if status.recovering_task is None or status.recovering_task.done():
        async def back() -> None:
            await asyncio.sleep(float(os.getenv("LLM_FALLBACK_COOLDOWN_S", "20")))
            status.available = True

        status.recovering_task = asyncio.create_task(back())


def build_voice_llm():
    from livekit.agents.llm import fallback_adapter as fa
    fa.FallbackLLMStream._try_recovery = _cooldown_recovery
    names = [llm_config()["model"]] + fallback_models()
    models = [build_llm(m) for m in dict.fromkeys(names)]
    if len(models) == 1:
        return models[0]
    return llm.FallbackAdapter(models, attempt_timeout=float(os.getenv("LLM_ATTEMPT_TIMEOUT_S", "6")),
                               max_retry_per_llm=0)  # rate-limited: go straight to the next model


def llm_retry_options() -> SessionConnectOptions:
    # 429 retries: 0.1 s, then every LLM_RETRY_S, up to LLM_MAX_RETRY times (about 10 s in all by default)
    return SessionConnectOptions(llm_conn_options=APIConnectOptions(
        max_retry=int(os.getenv("LLM_MAX_RETRY", "5")), retry_interval=float(os.getenv("LLM_RETRY_S", "2.5")),
        timeout=15.0))


def stt_keyterms() -> list[str]:
    """Words Deepgram Nova-3 should listen for (keyterm prompting): doctor names, departments and common
    complaints. Without them 'hair fall' was heard as 'health fall' and treated as an injury. STT_KEYTERMS adds more
    (comma separated)."""
    from backend import directory as d
    names = [doc.name.replace("Dr. ", "") for doc in d.DOCTORS]
    terms = ["Cedarbrook", "OPD", "appointment", "reschedule", "Mehta", "Dr. Mehta",
             "Cardiology", "Dermatology", "Orthopaedics", "Paediatrics", "Gynaecology", "ENT", "General Medicine",
             "hair fall", "skin", "rash", "itching", "acne", "knee pain", "back pain", "joint pain", "fever", "cough",
             "cold", "ear pain", "sore throat", "chest pain", "breathing", "pregnancy", "periods", "child",
             "chahiye", "parso", "kal", "shaam", "subah", "doctor sahab"]
    extra = [t.strip() for t in os.getenv("STT_KEYTERMS", "").split(",") if t.strip()]
    return list(dict.fromkeys(names + terms + extra))


def build_session(vad, language: str) -> AgentSession:
    return AgentSession(
        stt=deepgram.STT(model="nova-3", language="multi", smart_format=True, punctuate=True, interim_results=True,
                         keyterm=stt_keyterms()),
        llm=build_voice_llm(),
        tts=cartesia.TTS(model=os.getenv("CARTESIA_MODEL", "sonic-3"), voice=os.getenv("CARTESIA_VOICE_ID", ""),
                         language=TTS_LANG.get(language, "en")),
        vad=vad,
        turn_handling={
            "turn_detection": MultilingualModel(),
            # start thinking on a likely end of turn instead of a long fixed pause
            "endpointing": {"mode": "fixed", "min_delay": float(os.getenv("MIN_ENDPOINT_S", "0.3")),
                            "max_delay": float(os.getenv("MAX_ENDPOINT_S", "2.0"))},
            # barge-in: stop agent audio quickly on caller speech
            "interruption": {"enabled": True, "mode": "vad", "min_duration": float(os.getenv("MIN_INTERRUPT_S", "0.2")),
                             "resume_false_interruption": True, "false_interruption_timeout": 1.5},
            # preemptive generation sends an extra LLM request per turn that is often thrown away; on an
            # 8k tokens/min tier that alone trips the limit. Turn on with PREEMPTIVE=1 on a paid tier.
            "preemptive_generation": {"enabled": os.getenv("PREEMPTIVE", "0") == "1"},
        },
        max_tool_steps=6,
        user_away_timeout=SILENCE_S,
        conn_options=llm_retry_options(),
    )


def prewarm(proc: JobProcess) -> None:
    proc.userdata["vad"] = silero.VAD.load(min_silence_duration=0.25, activation_threshold=0.5)


server = AgentServer()
server.setup_fnc = prewarm


@server.rtc_session(agent_name=os.getenv("AGENT_NAME", "cedarbrook-voice"))
async def entrypoint(ctx: JobContext) -> None:
    meta = json.loads(ctx.job.metadata or "{}")
    call_id = meta.get("call_id")
    if not call_id:
        raise ValueError("call_id missing from dispatch metadata (start calls through /api/voice/token)")
    language = meta.get("language", "en")
    backend = HttpBackend(call_id)
    await backend.start("voice")

    session = build_session(ctx.proc.userdata["vad"], language)
    patient = None
    if meta.get("patient_id"):
        try:
            patient = await backend.patient(meta["patient_id"])
        except Exception as exc:
            log.warning("patient lookup failed: %s", type(exc).__name__)
    agent = CedarbrookAgent(backend, call_id, language, patient=patient)

    async def publish(payload: dict) -> None:
        try:
            await ctx.room.local_participant.publish_data(json.dumps(payload, ensure_ascii=False).encode(),
                                                          reliable=True, topic="cedarbrook.events")
        except Exception:
            pass

    tracker = CallTracker(session, agent, publish)
    silence = {"prompted": False, "task": None, "wrap": None}

    async def finish(reason: str) -> None:
        if tracker.ended:
            return
        for t in (silence["task"], silence["wrap"]):
            if t and t is not asyncio.current_task() and not t.done():
                t.cancel()
        await tracker.finish(reason)
        session.shutdown()
        await asyncio.sleep(0.5)
        ctx.shutdown(reason=reason)

    agent.on_end_requested = finish

    async def progress(step: str, info: dict) -> None:
        await publish({"type": "progress", "step": step, **info})

    agent.on_progress = progress

    async def language(lang: str) -> None:
        await publish({"type": "language", "lang": lang})

    agent.on_language = language
    log.info("call %s: llm=%s fallbacks=%s tts=%s voice=%s", call_id, llm_config()["model"], fallback_models(),
             os.getenv("CARTESIA_MODEL", "sonic-3"), os.getenv("CARTESIA_VOICE_ID", ""))

    async def silence_watch() -> None:
        handle = session.say(g.fixed("still_there", agent.language))
        await handle.wait_for_playout()
        await asyncio.sleep(SILENCE_S)
        if session.user_state != "speaking" and not tracker.ended:
            bye = session.say(g.fixed("goodbye_silence", agent.language), allow_interruptions=False)
            await bye.wait_for_playout()
            await finish("silence_timeout")

    async def wrap_watch() -> None:
        """The agent asked 'anything else, or shall I end the call?': no answer in WRAP_SILENCE_S -> goodbye."""
        await asyncio.sleep(WRAP_SILENCE_S)
        while session.agent_state in ("speaking", "thinking"):
            await asyncio.sleep(0.5)
        if agent.wrap_asked and session.user_state != "speaking" and not tracker.ended:
            await agent.wrap_up()

    @session.on("conversation_item_added")
    def _wrap_offer(ev) -> None:
        item = ev.item
        if getattr(item, "role", None) != "assistant" or getattr(item, "interrupted", False):
            return
        if g.asks_to_end(getattr(item, "text_content", None) or "") and not agent.end_requested and not tracker.ended:
            agent.wrap_asked = True
            if silence["wrap"] and not silence["wrap"].done():
                silence["wrap"].cancel()
            silence["wrap"] = tracker.launch(wrap_watch())

    @session.on("user_state_changed")
    def _user_state(ev) -> None:
        if ev.new_state == "speaking":
            silence["prompted"] = False
            for key in ("task", "wrap"):
                if silence[key] and not silence[key].done():
                    silence[key].cancel()
        elif agent.wrap_asked:
            # the wrap-up timer owns this silence; a noise with no words restarts it (a real answer clears wrap_asked)
            if ev.new_state == "listening" and (not silence["wrap"] or silence["wrap"].done()) and not tracker.ended:
                silence["wrap"] = tracker.launch(wrap_watch())
        elif ev.new_state == "away" and not tracker.ended and not agent.end_requested:
            if session.agent_state in ("speaking", "thinking"):
                return
            if not silence["prompted"]:
                silence["prompted"] = True
                silence["task"] = tracker.launch(silence_watch())

    async def max_duration() -> None:
        await asyncio.sleep(MAX_CALL_S)
        if not tracker.ended and not agent.end_requested:
            session.say(g.fixed("max_duration", agent.language))

    @session.on("error")
    def _error(ev) -> None:
        # only a final failure (all retries spent) counts; a recoverable 429 is still being retried
        if getattr(ev.error, "recoverable", False):
            return
        if isinstance(ev.source, llm.LLM) or type(ev.error).__name__ == "LLMError":
            log.warning("LLM unavailable for this turn (%s)", type(getattr(ev.error, "error", ev.error)).__name__)
            tracker.launch(agent.llm_unavailable())

    @session.on("metrics_collected")
    def _llm_ok(ev) -> None:
        # an LLM request completed, so the provider is answering again
        if type(getattr(ev, "metrics", None)).__name__ == "LLMMetrics":
            agent.llm_failed_turns = 0

    @session.on("close")
    def _closed(_ev) -> None:
        async def _end() -> None:
            await tracker.finish(agent.end_requested or "caller_hangup")
            ctx.shutdown(reason="session closed")
        asyncio.create_task(_end())

    async def on_shutdown(reason: str = "") -> None:
        await tracker.finish("caller_hangup")

    ctx.add_shutdown_callback(on_shutdown)
    await session.start(room=ctx.room, agent=agent)
    tracker.launch(max_duration())


if __name__ == "__main__":
    cli.run_app(server)
