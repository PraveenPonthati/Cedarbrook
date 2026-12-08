"""The call's language follows the caller's first words and only changes on a clear switch (no network)."""
import asyncio

import pytest
from livekit.agents import ChatContext

from agent.core import CedarbrookAgent, build_instructions
from agent.guardrails import clear_language_switch, detect_language


@pytest.mark.parametrize("text", [
    "Hi, can you book me an appointment with the doctor?", "I want to see a doctor for my papa",
    "Yes", "ok ya", "my number is 98765 43210", "Namaste, I need a cardiologist",
])
def test_english_with_shared_words_stays_english(text):
    assert detect_language(text) == "en"


def test_clear_switch_needs_a_full_sentence():
    assert clear_language_switch("Mujhe skin doctor chahiye, Friday shaam ko", "hi")
    assert not clear_language_switch("haan ji", "hi")
    assert clear_language_switch("Can I book for Friday instead please", "en")
    assert not clear_language_switch("yes ok", "en")


def run(agent, *lines):
    async def go():
        seen = []
        for line in lines:
            ctx = ChatContext.empty()
            ctx.add_message(role="system", content=build_instructions(agent.language))
            await agent._follow_language(line, None, ctx)
            seen.append(agent.language)
        return seen
    return asyncio.run(go())


@pytest.fixture()
def agent(monkeypatch):
    a = CedarbrookAgent(None, "c_test")
    events = []

    async def on_language(lang):
        events.append(lang)

    async def no_update(_):
        return None

    monkeypatch.setattr(a, "_set_language", lambda lang: setattr(a, "language", lang))
    monkeypatch.setattr(a, "update_instructions", no_update)
    a.on_language = on_language
    a.events = events
    return a


def test_greeting_sets_language_and_short_words_do_not_flip(agent):
    assert run(agent, "Hello, I need a doctor", "haan", "yes please", "book me with the doctor") == ["en"] * 4
    assert agent.events == ["en"]  # badge shown once


def test_hindi_greeting(agent):
    assert run(agent, "Namaste ji", "kal subah", "theek hai")[0] == "hi"


def test_clear_switch_follows_caller(agent):
    assert run(agent, "Hello there", "Mujhe skin doctor chahiye Friday shaam ko") == ["en", "hi"]
    assert agent.events == ["en", "hi"]


def test_two_short_lines_in_a_row_switch(agent):
    assert run(agent, "Namaste ji, mujhe doctor chahiye", "ok fine", "thank you") == ["hi", "hi", "en"]
