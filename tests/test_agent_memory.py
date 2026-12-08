"""Phone numbers given in pieces, the call state kept across the history trim, compact tool results (no network)."""
import asyncio

import pytest
from livekit.agents import ChatContext, ChatMessage, StopResponse

from agent.core import CedarbrookAgent, compact_result


class StubBackend:
    async def utterance(self, *a, **k):
        return {}

    async def tool(self, name, args):
        return {"ok": True}


@pytest.fixture()
def agent(monkeypatch):
    a = CedarbrookAgent(StubBackend(), "c_test")
    monkeypatch.setattr(a, "_set_language", lambda lang: setattr(a, "language", lang))

    async def no_update(_):
        return None

    monkeypatch.setattr(a, "update_instructions", no_update)
    return a


def say(agent, text):
    """Run one caller turn; returns the text the LLM would get, or None if the turn was held back."""
    async def go():
        ctx = ChatContext.empty()
        ctx.add_message(role="system", content="x")
        msg = ChatMessage(role="user", content=[text])
        try:
            await agent.on_user_turn_completed(ctx, msg)
        except StopResponse:
            return None
        finally:
            if agent._phone_wait:
                agent._phone_wait.cancel()
        return msg.text_content
    return asyncio.run(go())


def test_phone_in_pieces_becomes_one_llm_turn(agent):
    assert say(agent, "My name is Praveen") == "My name is Praveen"
    assert say(agent, "Nine five zero two zero eight") is None
    assert say(agent, "one two six eight") == "Nine five zero two zero eight one two six eight"


def test_whole_number_goes_straight_through(agent):
    assert say(agent, "my number is 9502081268") == "my number is 9502081268"


def test_other_answer_after_a_piece_carries_the_piece(agent):
    assert say(agent, "nine five zero two") is None
    assert say(agent, "sorry, I forgot the rest") == "nine five zero two sorry, I forgot the rest"


def test_state_survives_and_is_injected(agent):
    agent._remember("get_slots", {"doctor_id": "D09"}, {"ok": True, "doctor": "Dr. Meenal Joshi", "slots": [
        {"slot_id": "D09-20261125-1015", "spoken": "Wednesday, 25 November at quarter past ten in the morning"}]})
    agent._remember("hold_slot", {"slot_id": "D09-20261125-1015"}, {
        "ok": True, "hold_id": "H-1", "doctor": "Dr. Meenal Joshi", "doctor_id": "D09",
        "spoken": "Wednesday, 25 November at quarter past ten in the morning"})
    line = agent._state_line()
    assert "Dr. Meenal Joshi (D09)" in line and "held H-1" in line
    ctx = ChatContext.empty()
    ctx.add_message(role="system", content="x")
    agent._inject_state(ctx)
    assert "CALL SO FAR" in ctx.items[0].text_content and "H-1" in ctx.items[0].text_content
    agent._remember("book", {}, {"ok": True, "appointment_id": "AP-1"})
    assert "held" not in agent._state_line() and "book AP-1" in agent._state_line()


def test_compact_result_keeps_what_the_llm_needs():
    res = {"ok": True, "doctor": "Dr. X", "slots": [{"slot_id": "D01-1", "doctor_id": "D01", "doctor": "Dr. X",
                                                    "department": "Cardiology", "date": "2026-11-18",
                                                    "time": "09:00", "spoken": "Wed at nine"}]}
    assert compact_result(res, "en")["slots"] == [{"slot_id": "D01-1", "spoken": "Wed at nine"}]
    docs = {"ok": True, "departments": [{"department": "ENT", "say_as": {"en": "an ear doctor", "hi": "कान"}}],
            "doctors": [{"id": "D05", "name": "Dr. P", "department": "Paediatrics", "days": ["Mon", "Tue"],
                         "opd_hours": "09:30-12:30", "fee_inr": 900, "leave": [], "max_age": 15, "notes": ""}]}
    out = compact_result(docs, "hi")
    assert out["departments"][0]["say_as"] == "कान"
    assert out["doctors"][0] == {"id": "D05", "name": "Dr. P", "dept": "Paediatrics", "days": "Mon,Tue",
                                 "hours": "09:30-12:30", "fee": 900, "only_under": 16}


class YesBackend(StubBackend):
    def __init__(self):
        self.calls = []

    async def utterance(self, *a, **k):
        return {"confirmation": "yes"}

    async def tool(self, name, args):
        self.calls.append(name)
        return {"ok": True, "action": "book", "appointment": {"appointment_id": "AP-1"}}


def test_clear_yes_commits_in_code_and_confirms_without_llm(monkeypatch):
    a = CedarbrookAgent(YesBackend(), "c_yes")
    said = []
    monkeypatch.setattr(a, "_set_language", lambda lang: setattr(a, "language", lang))

    async def fake_say(text, **k):
        said.append(text)

    monkeypatch.setattr(a, "_say", fake_say)

    async def go():
        ctx = ChatContext.empty()
        ctx.add_message(role="system", content="x")
        with pytest.raises(StopResponse):  # no LLM turn
            await a.on_user_turn_completed(ctx, ChatMessage(role="user", content=["Yes, book it"]))
    asyncio.run(go())
    assert a.backend.calls == ["commit_confirmed"]
    assert said and said[0].startswith("Done.")
    assert "book AP-1" in a._state_line()


def test_signed_in_caller_is_known_and_filled_in():
    a = CedarbrookAgent(StubBackend(), "c_in", patient={"patient_id": "CB-100009", "name": "Praveen Kumar",
                                                         "phone": "9502081268"})
    assert "signed-in caller Praveen Kumar" in a._state_line() and "CB-100009" in a._state_line()

    seen = {}

    async def fake_tool(name, args, filler=False):
        seen.update(args)
        return "{}"

    a._tool = fake_tool
    a.state["hold_id"] = "H-1"
    asyncio.run(a.prepare_confirmation.__wrapped__(a, {"action": "book"}, None)
                if hasattr(a.prepare_confirmation, "__wrapped__") else
                CedarbrookAgent.prepare_confirmation(a, {"action": "book"}, None))
    assert seen["patient_name"] == "Praveen Kumar" and seen["patient_phone"] == "9502081268" and seen["hold_id"] == "H-1"


class HoldBackend(StubBackend):
    async def tool(self, name, args):
        return {"ok": True, "hold_id": "H-9", "slot_id": "D02-20261201-1615", "doctor": "Dr. Rekha Mehta",
                "doctor_id": "D02", "spoken": "Tuesday, 1 December at quarter past four in the evening"}


def test_tool_results_reach_the_real_instructions():
    """LiveKit rebuilds the system message from agent.instructions after each tool step, so the call state must
    live there, not only in one turn's copy."""
    a = CedarbrookAgent(HoldBackend(), "c_sync")
    asyncio.run(a._tool("hold_slot", {"slot_id": "D02-20261201-1615"}))
    assert "held H-9 = Tuesday, 1 December" in a.instructions
