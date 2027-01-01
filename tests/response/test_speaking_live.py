"""The speaking step against real Gemini: marked `model`, failing
without GOOGLE_API_KEY, never part of the offline run. Assertions are on what the gate
guarantees (numbers, identifiers, script), never on wording; wording is reviewed by a native
speaker from `scripts/speaking_review.py`."""

from pathlib import Path
from uuid import UUID

import pytest

from engine.bootstrap import build_container
from engine.response.speaking import (
    ModelReplySpeaker,
    Segment,
    SpeakRequest,
    in_script,
    load_speaking_profile,
    numerals,
)
from engine.settings import Settings

pytestmark = pytest.mark.model

SEGMENTS = (
    Segment(id="0", text="Your complaint 0340123 is registered. We will update you by 6 pm."),
    Segment(id="1", text="Please keep away from the wires and do not touch them."),
    Segment(id="2", text="Talk to a person", kind="label"),
)
MENU = (
    Segment(id="0", text="Change my name", kind="label", max_chars=24),
    Segment(id="1", text="Monthly", kind="label", max_chars=24),
    Segment(id="2", text="Talk to a person", kind="label", max_chars=24),
    Segment(id="3", text="Jan 2026", kind="label", max_chars=24),
)


@pytest.mark.parametrize("language", ["bn", "hi"])
@pytest.mark.parametrize("spoken", [True, False], ids=["voice", "chat"])
async def test_a_reply_is_said_in_the_language_with_its_numbers_intact(
    language: str, spoken: bool
) -> None:
    settings = Settings()
    container = build_container(settings, persistence="memory", configure_logs=False)
    speaker = ModelReplySpeaker(
        client=container.models.client,
        profile=load_speaking_profile(Path(settings.conversation.speaking.profile_file)),
        tenant_id=settings.runtime.tenant_id,
        timeout_s=30.0,
        spoken_timeout_s=30.0,
    )
    try:
        spoken_reply = await speaker.speak(
            SpeakRequest(
                conversation_id=UUID(int=1),
                turn_id=None,
                language=language,  # type: ignore[arg-type]
                spoken=spoken,
                segments=SEGMENTS,
            )
        )
    finally:
        await speaker.aclose()
        await container.aclose()

    said = spoken_reply.texts
    assert set(said) == {"0", "1", "2"}, "a segment was refused by the gate or the call failed"
    assert numerals(said["0"]) == numerals(SEGMENTS[0].text)
    for segment in SEGMENTS:
        assert in_script(segment.text, said[segment.id], language, segment.kind)  # type: ignore[arg-type]


@pytest.mark.parametrize("language", ["bn", "hi"])
@pytest.mark.parametrize("roman", [False, True], ids=["native", "latin"])
async def test_a_chat_menu_is_said_in_the_language_within_its_limits(
    language: str, roman: bool
) -> None:
    # Option labels are translated and fit; a date stays as written.
    settings = Settings()
    container = build_container(settings, persistence="memory", configure_logs=False)
    speaker = ModelReplySpeaker(
        client=container.models.client,
        profile=load_speaking_profile(Path(settings.conversation.speaking.profile_file)),
        tenant_id=settings.runtime.tenant_id,
        timeout_s=30.0,
    )
    try:
        spoken_reply = await speaker.speak(
            SpeakRequest(
                conversation_id=UUID(int=1),
                turn_id=None,
                language=language,  # type: ignore[arg-type]
                spoken=False,
                roman=roman,
                segments=MENU,
            )
        )
    finally:
        await speaker.aclose()
        await container.aclose()

    said = spoken_reply.texts
    assert set(said) == {"0", "1", "2", "3"}, f"refused: {spoken_reply.refused}"
    assert said["3"] == "Jan 2026"
    for segment in MENU[:3]:
        assert len(said[segment.id]) <= 24
        assert said[segment.id].casefold() != segment.text.casefold()
