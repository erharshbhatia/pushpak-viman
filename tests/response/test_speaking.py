"""The speaking step: the deterministic gate, the profile, and the speaker's
fallbacks. No test here gets an answer from a model or a model stand-in: the gate
and the bookkeeping of a request (`Round`) are checked as pure code on written
answers, and the `ModelClient` stubs only fail."""

import asyncio
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from pydantic import BaseModel, ValidationError

from engine.domain.language import fold_digits
from engine.models.port import (
    Capabilities,
    ModelFailure,
    ModelFailureKind,
    ModelNotConfigured,
    ModelPurpose,
    ModelResult,
    ModelSuccess,
    StructuredRequest,
    Usage,
)
from engine.models.tiers import Tier
from engine.response.speaking import (
    BATCH_CHARS,
    LABEL_RETRY_REF,
    MenuFrames,
    ModelReplySpeaker,
    NoReplySpeaker,
    Refused,
    Round,
    Segment,
    SpeakingProfile,
    SpeakingStyle,
    SpeakRequest,
    SpokenReply,
    SpokenSegment,
    Verdict,
    accepted,
    batches,
    codes,
    in_script,
    judged,
    links,
    load_speaking_profile,
    numerals,
    quoted,
    refusal,
    translatable,
)
from engine.response.speaking_prompt import SPEAKING_PROMPT_VERSION, speaking_instructions

CONVERSATION = UUID(int=7)
PROFILE_FILE = Path("config/conversation/speaking.yaml")


def seg(text: str, *, kind: str = "text", max_chars: int | None = None, id: str = "0") -> Segment:
    return Segment(id=id, text=text, kind=kind, max_chars=max_chars)  # type: ignore[arg-type]


def reply(*texts: str) -> SpokenReply:
    return SpokenReply(segments=[SpokenSegment(id=str(i), text=t) for i, t in enumerate(texts)])


def ask(*segments: Segment, language: str = "bn", spoken: bool = True) -> SpeakRequest:
    return SpeakRequest(
        conversation_id=CONVERSATION,
        turn_id=None,
        language=language,  # type: ignore[arg-type]
        spoken=spoken,
        segments=segments,
    )


# --- digits ------------------------------------------------------------------------------------


def test_bengali_and_devanagari_digits_fold_to_ascii() -> None:
    assert fold_digits("০১২৩৪৫৬৭৮৯ and ०१२३४५६७८९ and 42") == "0123456789 and 0123456789 and 42"


# --- the gate ----------------------------------------------------------------------------------


def test_numbers_are_exact_digit_strings_with_commas_dropped() -> None:
    assert numerals("Rs. 1,23,456.50 by 27 Dec") == numerals("২৭ Dec-এর মধ্যে 123456.50 টাকা")
    assert numerals("Pay 1,240") == numerals("1240 দিন")


def test_a_lost_leading_zero_is_a_different_number() -> None:
    source = seg("Your account number is 0340123.")
    assert refusal(source, "আপনার account number 340123।", "bn") == "numbers"
    assert refusal(source, "আপনার account number 0340123।", "bn") is None
    assert numerals("09") != numerals("9")


def test_a_number_that_is_dropped_added_or_spelt_out_is_refused() -> None:
    source = seg("Your invoice is Rs. 1,240, due on 15 January 2026.")
    assert refusal(source, "আপনার invoice 1240 টাকা, 15 January 2026-এর মধ্যে দিন।", "bn") is None
    assert refusal(source, "আপনার invoice বারোশো চল্লিশ টাকা, 15 January 2026।", "bn") == "numbers"
    assert refusal(source, "আপনার invoice 1240 টাকা, 16 January 2026।", "bn") == "numbers"
    assert refusal(source, "আপনার invoice 1240 টাকা, 15 January 2026, 3 দিন বাকি।", "bn") == "numbers"


def test_codes_mix_letters_and_digits_and_ordinals_are_not_codes() -> None:
    assert codes("Due on the 27th, your 2nd reminder, by 5pm") == {}
    assert codes("Ticket SR-2041, flat 12-A, ref ab12345") == {
        "SR-2041": 1,
        "12-A": 1,
        "AB12345": 1,
    }
    assert codes("Ticket AB12345 is open") == {"AB12345": 1}
    source = seg("Your ticket AB12345 is registered on the 27th.")
    assert refusal(source, "আপনার ticket AB12345 27 তারিখে নেওয়া হয়েছে।", "bn") is None
    assert refusal(source, "আপনার ticket AC12345 27 তারিখে নেওয়া হয়েছে।", "bn") == "codes"


def test_a_number_joined_to_a_plain_word_is_a_number_not_a_code() -> None:
    assert codes("Enter the 8-digit account ID, or the 6-digit passcode, within 24-hour") == {}
    source = seg("Enter the 8-digit account ID printed on the report you want to open.")
    for answer in (
        "যে report টা দেখতে চান, তাতে ছাপা 8 সংখ্যার account ID টা দিন।",
        "যে report টা দেখতে চান, তাতে ছাপা 8-সংখ্যার account ID টা দিন।",
        "যে report টা দেখতে চান, সেই report-এ ছাপা 8-digit account ID টা দিন।",
    ):
        assert refusal(source, answer, "bn") is None
    assert (
        refusal(source, "जिस report को देखना है, उस पर छपा 8 अंकों का account ID बताइए।", "hi") is None
    )
    assert (
        refusal(source, "যে report টা দেখতে চান, তাতে ছাপা 9 সংখ্যার account ID টা দিন।", "bn") == "numbers"
    )


def test_a_code_is_found_whatever_stands_before_or_after_it() -> None:
    source = seg("Your ticket AB12345 is registered.")
    assert codes("ticket-এ AB12345-এর") == codes("AB12345") == {"AB12345": 1}
    assert refusal(source, "আপনার ticket-এ AB12345-এর কাজ শুরু হয়েছে।", "bn") is None
    assert refusal(source, "आपकी ticket AB12345 दर्ज हो गई है।", "hi") is None


def test_a_month_name_must_stay_the_same_month() -> None:
    source = seg("Your invoice of Rs. 1,234.50 is due on 27 Jan 2026.")
    assert refusal(source, "আপনার 1234.50 টাকার invoice 2026 সালের 27 জানুয়ারি দিতে হবে।", "bn") is None
    assert refusal(source, "আপনার 1234.50 টাকার invoice 27 Jan 2026-এর মধ্যে দিতে হবে।", "bn") is None
    assert refusal(source, "आपका 1234.50 रुपये का invoice 27 जनवरी 2026 तक भरना है।", "hi") is None
    assert (
        refusal(source, "আপনার 1234.50 টাকার invoice 2026 সালের 27 ফেব্রুয়ারি দিতে হবে।", "bn") == "dates"
    )
    assert refusal(source, "आपका 1234.50 रुपये का invoice 27 फ़रवरी 2026 तक भरना है।", "hi") == "dates"
    assert refusal(source, "আপনার 1234.50 টাকার invoice 2026 সালের 27 তারিখে দিতে হবে।", "bn") == "dates"


def test_am_and_pm_must_stay_the_same_half_of_the_day() -> None:
    source = seg("The server will be back by 5 pm.")
    assert refusal(source, "বিকেল 5টার মধ্যে server চালু হয়ে যাবে।", "bn") is None
    assert refusal(source, "5 pm-এর মধ্যে server চালু হয়ে যাবে।", "bn") is None
    assert refusal(source, "शाम 5 बजे तक server चालू हो जाएगा।", "hi") is None
    assert refusal(source, "সকাল 5টার মধ্যে server চালু হয়ে যাবে।", "bn") == "times"
    assert refusal(source, "5টার মধ্যে server চালু হয়ে যাবে।", "bn") == "times"
    assert refusal(source, "सुबह 5 बजे तक server चालू हो जाएगा।", "hi") == "times"
    desk = seg("Our visitor desk is open from 10 am to 6 pm.")
    assert refusal(desk, "আমাদের visitor desk সকাল 10টা থেকে সন্ধ্যা 6টা পর্যন্ত খোলা।", "bn") is None
    assert refusal(desk, "আমাদের visitor desk সকাল 10টা থেকে সকাল 6টা পর্যন্ত খোলা।", "bn") == "times"
    # A greeting is not a clock time: nothing is compared when the source has no am or pm.
    assert refusal(seg("Good morning, how can I help?"), "সুপ্রভাত, কী সাহায্য করব?", "bn") is None


def test_links_and_addresses_must_survive() -> None:
    assert links("See https://example.com/pay?id=1. Or write to help@example.com.") == {
        "https://example.com/pay?id=1": 1,
        "help@example.com": 1,
    }
    source = seg("Open https://example.com/pay to continue.")
    assert refusal(source, "এগোতে https://example.com/pay খুলুন।", "bn") is None
    assert refusal(source, "এগোতে https://example.org/pay খুলুন।", "bn") == "links"


def test_an_apostrophe_is_not_a_quotation_mark() -> None:
    assert quoted("The customer's number isn't here, and we don't know the users' names") == {}
    assert quoted("Say 'menu' or \"stop\" or “help”.") == {
        "menu": 1,
        "stop": 1,
        "help": 1,
    }


def test_quoted_text_stays_exactly_as_written() -> None:
    source = seg("To start again at any time, say 'menu'.")
    assert refusal(source, "আবার শুরু করতে যে কোনো সময় 'menu' বলুন।", "bn") is None
    assert refusal(source, "আবার শুরু করতে যে কোনো সময় 'মেনু' বলুন।", "bn") == "quoted"


def test_each_language_is_written_in_its_own_script() -> None:
    source = "Please tell me your registered mobile number."
    bengali = "আপনার registered mobile number-টা বলুন।"
    hindi = "अपना registered mobile number बताइए।"
    assert in_script(source, bengali, "bn", "text")
    assert in_script(source, hindi, "hi", "text")
    assert not in_script(source, hindi, "bn", "text")
    assert not in_script(source, bengali, "hi", "text")
    assert not in_script(source, bengali, "en", "text")
    assert in_script(source, "Tell me your registered mobile number.", "en", "text")
    # The danda both scripts end a sentence with is not a Devanagari letter.
    assert in_script(source, "আপনার mobile number বলুন।", "bn", "text")


def test_one_native_character_in_an_english_sentence_is_not_a_translation() -> None:
    source = "Please tell me your registered mobile number today."
    assert not in_script(
        source, "Please tell me your registered mobile number today আ", "bn", "text"
    )
    assert not in_script(source, source, "bn", "text")


def test_a_label_or_short_text_kept_as_written_passes() -> None:
    assert in_script("E-invoice", "E-invoice", "bn", "label")
    assert in_script("WhatsApp", "whatsapp", "hi", "label")
    assert not in_script("Pay now", "Pay it now", "bn", "label")
    assert in_script("12345", "12345", "bn", "text")


def test_length_and_the_channel_limit_are_checked() -> None:
    assert refusal(seg("Pay now", kind="label", max_chars=8), "এখনই payment করুন", "bn") == "length"
    assert refusal(seg("Pay now", kind="label", max_chars=20), "এখন দিন", "bn") is None
    long_source = seg("This is a long reply that explains what happens next in some detail.")
    assert refusal(long_source, "ঠিক।", "bn") == "length"
    assert refusal(seg("Okay."), "   ", "bn") == "length"
    assert refusal(seg("Okay."), "ঠিক আছে। " * 30, "bn") == "length"


def test_accepted_takes_exactly_one_answer_per_segment_and_folds_digits() -> None:
    segments = [seg("Pay 120 now.", id="0"), seg("Thank you.", id="1"), seg("Goodbye.", id="2")]
    answer = SpokenReply(
        segments=[
            SpokenSegment(id="0", text=" এখন ১২০ দিন। "),
            SpokenSegment(id="1", text="ধন্যবাদ।"),
            SpokenSegment(id="1", text="অনেক ধন্যবাদ।"),
            SpokenSegment(id="9", text="বাড়তি।"),
        ]
    )
    assert accepted(segments, answer, "bn") == {"0": "এখন 120 দিন।"}


def test_segments_are_batched_under_the_character_limit_in_order() -> None:
    segments = [seg("a" * 700, id=str(i)) for i in range(5)]
    groups = batches(segments, 1500)
    assert [[s.id for s in group] for group in groups] == [["0", "1"], ["2", "3"], ["4"]]


# --- the profile and the prompt ----------------------------------------------------------------


def test_the_shipped_profile_loads_with_frames_for_all_three_languages() -> None:
    profile = load_speaking_profile(PROFILE_FILE)
    assert set(profile.menu) == {"en", "bn", "hi"}
    assert profile.identifier_min_digits == 7
    assert profile.prompt_ref == f"{SPEAKING_PROMPT_VERSION}+profile{profile.version}"


def test_the_english_frames_give_the_whole_menu_wording() -> None:
    frames = load_speaking_profile(PROFILE_FILE).menu["en"]
    assert (
        frames.menu("Pick one.", ["Pay", "View"], [])
        == "Pick one. Say or press 1 for Pay, 2 for View."
    )
    assert (
        frames.menu("", ["Pay"], ["Other"])
        == "Please choose one. Say or press 1 for Pay. Or say Other."
    )
    assert frames.keypad_hint == "You can say it, or type it on your keypad."


def test_a_menu_item_frame_needs_its_key_and_label() -> None:
    with pytest.raises(ValidationError):
        MenuFrames(item="{label}", keypad_hint="x", choose="y")


def test_the_instructions_carry_the_language_the_channel_rules_and_the_profile() -> None:
    voice = speaking_instructions(
        language="bn", spoken=True, keep_latin=("alpha", "beta"), style=("Be plain.",)
    )
    chat = speaking_instructions(language="hi", spoken=False, keep_latin=(), style=())
    assert "Bengali" in voice
    assert "phone call" in voice
    assert "Keep in Latin letters: alpha, beta." in voice
    assert "- Be plain." in voice
    assert "Devanagari" in chat
    assert "read in a chat" in chat
    assert "Text inside quotation marks stays exactly as written" in chat


# --- the speaker: only failing model stubs ------------------------------------------


class FailingClient:
    """A `ModelClient` that never answers: it fails, raises, or fails after a wait."""

    def __init__(
        self,
        *,
        kind: ModelFailureKind = ModelFailureKind.UNAVAILABLE,
        raises: Exception | None = None,
        wait: asyncio.Event | None = None,
    ) -> None:
        self.requests: list[StructuredRequest[Any]] = []
        self.finished = 0
        self._kind = kind
        self._raises = raises
        self._wait = wait

    @property
    def capabilities(self) -> Capabilities:
        return Capabilities(
            structured_output=True,
            image_input=False,
            tool_calling=False,
            parallel_tools=False,
            context_caching=False,
            max_context_tokens=1000,
        )

    async def structured[T: BaseModel](self, req: StructuredRequest[T]) -> ModelResult[T]:
        self.requests.append(req)
        if self._raises is not None:
            raise self._raises
        if self._wait is not None:
            await self._wait.wait()
        self.finished += 1
        return ModelFailure(kind=self._kind, detail="stub")


def speaker(
    client: FailingClient,
    *,
    timeout_s: float = 8.0,
    attempt_timeout_s: float = 4.0,
    spoken_timeout_s: float = 3.0,
    min_attempt_s: float = 1.0,
) -> ModelReplySpeaker:
    return ModelReplySpeaker(
        client=client,
        profile=SpeakingProfile(version=3, keep_latin=("PDF", "account number")),
        tenant_id="t1",
        timeout_s=timeout_s,
        attempt_timeout_s=attempt_timeout_s,
        spoken_timeout_s=spoken_timeout_s,
        min_attempt_s=min_attempt_s,
    )


async def test_a_failed_call_keeps_the_source_text_and_is_scoped_for_the_audit() -> None:
    client = FailingClient(kind=ModelFailureKind.SAFETY_BLOCKED)
    turn = UUID(int=9)
    request = SpeakRequest(
        conversation_id=CONVERSATION,
        turn_id=turn,
        language="hi",
        spoken=False,
        segments=(seg("Hello there."),),
    )
    said = await speaker(client).speak(request)
    assert said.texts == {}
    assert said.refused == (Refused("0", "text", "SAFETY_BLOCKED"),)
    # A chat reply is asked once more after a failed call, with the same segments.
    sent, again = client.requests
    assert again.context == sent.context
    assert (said.calls, said.retry, said.timed_out) == (2, "SAFETY_BLOCKED", False)
    assert sent.tier is Tier.SPEAKING
    assert sent.scope.purpose is ModelPurpose.TRANSLATION
    assert sent.scope.prompt_ref == f"{SPEAKING_PROMPT_VERSION}+profile3"
    assert (sent.scope.conversation_id, sent.scope.turn_id) == (CONVERSATION, turn)
    assert sent.scope.tenant_id == "t1"
    assert (sent.timeout_s, again.timeout_s) == (4.0, 4.0)


async def test_a_missing_key_or_an_adapter_bug_keeps_the_source_text() -> None:
    for error in (ModelNotConfigured("no key"), RuntimeError("bug")):
        assert (
            await speaker(FailingClient(raises=error)).speak(ask(seg("Hello there.")))
        ).texts == {}


async def test_past_the_deadline_the_caller_falls_back_and_the_call_still_finishes() -> None:
    release = asyncio.Event()
    client = FailingClient(wait=release)
    slow = speaker(client, spoken_timeout_s=0.05)
    assert (await slow.speak(ask(seg("Hello there.")))).texts == {}
    assert client.finished == 0  # not cancelled: it is still running for its audit row
    release.set()
    await slow.aclose()
    assert client.finished == 1


async def test_an_answer_that_comes_after_the_deadline_is_kept_for_the_next_reply() -> None:
    # The late answer is written here, as in the gate tests; no model stand-in answers.
    remembering = speaker(FailingClient())
    segment = seg("Please choose one.")
    late = ModelSuccess(
        value=reply("একটা বেছে নিন।"), usage=Usage(), model_id="m", finish_reason="stop"
    )
    remembering.take_late(ask(segment), [segment], late)
    assert (await remembering.speak(ask(segment))).texts == {"0": "একটা বেছে নিন।"}

    refused = seg("Pay 120 now.")
    wrong = ModelSuccess(
        value=reply("এখন 130 দিন।"), usage=Usage(), model_id="m", finish_reason="stop"
    )
    remembering.take_late(ask(refused), [refused], wrong)
    remembering.take_late(
        ask(refused), [refused], ModelFailure(kind=ModelFailureKind.TIMEOUT, detail="stub")
    )
    assert (await remembering.speak(ask(refused))).texts == {}


async def test_a_late_failure_is_read_and_remembers_nothing() -> None:
    release = asyncio.Event()
    client = FailingClient(wait=release)
    slow = speaker(client, spoken_timeout_s=0.05)
    segment = seg("Hello there.")
    assert (await slow.speak(ask(segment))).texts == {}
    release.set()
    await slow.aclose()
    await asyncio.sleep(0)  # the done callbacks run
    release.clear()
    assert (await slow.speak(ask(segment))).texts == {}
    assert len(client.requests) == 2  # nothing was remembered: it is asked again
    release.set()
    await slow.aclose()


async def test_a_segment_over_the_batch_limit_is_never_sent() -> None:
    client = FailingClient()
    assert (await speaker(client).speak(ask(seg("word " * (BATCH_CHARS // 5 + 1))))).texts == {}
    assert client.requests == []


async def test_more_text_than_one_batch_goes_in_parallel_calls() -> None:
    client = FailingClient()
    segments = [seg("a" * 1000, id=str(i)) for i in range(3)]
    assert (await speaker(client).speak(ask(*segments))).texts == {}
    assert len(client.requests) == 3


async def test_an_accepted_text_is_remembered_and_not_asked_again() -> None:
    client = FailingClient()
    remembering = speaker(client)
    segment = seg("Please choose one.")
    request = ask(segment)
    kept = remembering.take(request, [segment], reply("একটা বেছে নিন।"))
    assert kept == {"0": "একটা বেছে নিন।"}

    again = await remembering.speak(ask(seg("Please choose one.", id="5")))
    assert again.texts == {"5": "একটা বেছে নিন।"}
    assert (again.memo_hits, again.calls) == (frozenset({"5"}), 0)
    assert client.requests == []
    # Another language, channel or kind is another wording.
    assert (await remembering.speak(ask(seg("Please choose one."), language="hi"))).texts == {}
    assert (await remembering.speak(ask(seg("Please choose one."), spoken=False))).texts == {}
    assert (await remembering.speak(ask(seg("Please choose one.", kind="label")))).texts == {}
    assert len(client.requests) == 4  # the chat one is asked twice


async def test_a_refused_text_is_not_remembered() -> None:
    client = FailingClient()
    remembering = speaker(client)
    segment = seg("Pay 120 now.")
    assert remembering.take(ask(segment), [segment], reply("এখন 130 দিন।")) == {}
    assert (await remembering.speak(ask(segment))).texts == {}
    assert len(client.requests) == 1


async def test_no_reply_speaker_says_nothing() -> None:
    assert (await NoReplySpeaker().speak(ask(seg("Hello.")))).texts == {}


# --- Latin letters for a customer who types Bengali or Hindi that way --------------------


def test_roman_hindi_passes_and_keeps_its_numbers() -> None:
    segment = Segment(id="0", text="Your invoice of Rs. 1,234.50 is due on 27 Jan 2026.")
    said = "Aapka 1234.50 rupaye ka invoice 27 Jan 2026 tak bharna hai."
    assert refusal(segment, said, "hi", roman=True) is None
    assert refusal(segment, said, "hi") == "script"


def test_roman_refuses_indic_script_and_the_source_handed_back() -> None:
    segment = Segment(id="0", text="Please tell me your account number.")
    assert refusal(segment, "कृपया अपना account number बताइए।", "hi", roman=True) == "script"
    assert refusal(segment, "Please tell me your account number.", "hi", roman=True) == "script"
    assert refusal(segment, "Apna account number bata dijiye.", "hi", roman=True) is None
    assert refusal(segment, "Apnar account number ta bolun.", "bn", roman=True) is None


def test_roman_still_refuses_a_changed_number() -> None:
    segment = Segment(id="0", text="Your ticket number is SR-2041 and the amount is Rs. 500.")
    assert (
        refusal(
            segment,
            "Aapka ticket number SR-2041 hai aur amount 300 rupaye hai.",
            "hi",
            roman=True,
        )
        == "numbers"
    )


def test_roman_keeps_a_short_label_as_it_is() -> None:
    assert (
        refusal(Segment(id="0", text="Pay invoice", kind="label"), "Pay invoice", "hi", roman=True)
        is None
    )


def test_roman_instructions_ask_for_latin_letters_only_on_chat() -> None:
    from engine.response.speaking_prompt import speaking_instructions

    roman = speaking_instructions(language="hi", spoken=False, keep_latin=(), style=(), roman=True)
    native = speaking_instructions(language="hi", spoken=False, keep_latin=(), style=())
    assert "in Latin letters too" in roman
    assert "Never write it in Latin letters" not in roman
    assert "Never write it in Latin letters" in native
    english = speaking_instructions(
        language="en", spoken=False, keep_latin=(), style=(), roman=True
    )
    assert "in Latin letters too" not in english


def test_a_letter_of_a_third_script_is_refused() -> None:
    segment = Segment(id="0", text="Please keep away from the rack and any cables.")
    assert refusal(segment, "দمه করে rack এবং যে কোনো cables থেকে দূরে থাকুন।", "bn") == "script"
    assert refusal(segment, "দয়া করে rack এবং যে কোনো cables থেকে দূরে থাকুন।", "bn") is None
    assert refusal(segment, "Kripaya rack aur cables se дур rahein.", "hi", roman=True) == "script"


# --- option labels: the limit, a label handed back, one more call --------------------

KEPT = frozenset({"pdf", "account", "number", "whatsapp"})


def label(text: str, *, id: str = "0", max_chars: int | None = 24) -> Segment:
    return Segment(id=id, text=text, kind="label", max_chars=max_chars)


def answer(*texts: str, shorter: tuple[str, ...] = ()) -> SpokenReply:
    return SpokenReply(
        segments=[
            SpokenSegment(id=str(index), text=text, shorter=list(shorter))
            for index, text in enumerate(texts)
        ]
    )


def one(id: str, text: str) -> SpokenReply:
    return SpokenReply(segments=[SpokenSegment(id=id, text=text)])


def test_a_label_has_an_ordinary_word_or_is_only_names_codes_dates_and_numbers() -> None:
    for text in ("Pay now", "Monthly", "Rename", "GPU Application", "Yes", "No", "Asha Roy"):
        assert translatable(text, KEPT), text
    for text in (
        "55501234567",
        "Jan 2026",
        "May",
        "Rs. 1,240.50",
        "PDF",
        "WhatsApp",
        "Account number",
        "A/C 0340-12",
        "10:30 am",
        "SR-2041",
        "iPhone",
    ):
        assert not translatable(text, KEPT), text


def test_the_limit_of_a_label_is_counted_in_code_points() -> None:
    # 9 code points: each vowel sign and the virama of a joined consonant count as one.
    assert len("नाम बदलें") == 9
    assert refusal(label("Rename", max_chars=9), "नाम बदलें", "hi") is None
    assert refusal(label("Rename", max_chars=8), "नाम बदलें", "hi") == "length"


def test_a_label_over_its_limit_or_handed_back_is_marked_for_one_more_call() -> None:
    segments = [label("Open the statement", id="0"), label("Monthly", id="1"), label("PDF", id="2")]
    verdicts = judged(
        segments, answer("यहाँ अपना पूरा विवरण खोलकर देखें", "Monthly", "PDF"), "hi", kept=KEPT
    )
    assert [(v.reason, v.again) for v in verdicts] == [
        ("length", True),
        ("echo", True),
        (None, False),  # only a listed word: handed back is right
    ]
    assert verdicts[0].text == "यहाँ अपना पूरा विवरण खोलकर देखें"
    # None of the two is among the accepted answers.
    assert accepted(segments, answer("विवरण खोलें", "Monthly", "PDF"), "hi", kept=KEPT) == {
        "0": "विवरण खोलें",
        "2": "PDF",
    }


def test_a_shorter_wording_offered_with_the_answer_is_used_when_the_first_is_too_long() -> None:
    (verdict,) = judged(
        [label("Open the statement", max_chars=12)],
        answer("यहाँ अपना पूरा विवरण खोलें", shorter=("अपना विवरण खोलें", "विवरण खोलें")),
        "hi",
    )
    assert (verdict.text, verdict.reason, verdict.again) == ("विवरण खोलें", None, False)
    # A shorter wording that is the source handed back, or breaks the gate, is not used.
    (refused,) = judged(
        [label("Open 2 statements", max_chars=17)],
        answer("यहाँ अपने 2 विवरण खोलें", shorter=("Open 2 statements", "विवरण खोलें")),
        "hi",
    )
    assert (refused.reason, refused.again) == ("length", True)


def test_a_label_of_listed_words_in_the_languages_order_passes() -> None:
    segment = label("Download PDF")
    kept = frozenset({"download", "pdf"})
    assert refusal(segment, "PDF download", "hi", kept=kept) is None
    assert refusal(segment, "PDF download करें", "hi", kept=kept) is None
    # Without the list, or with an ordinary English word, it is not Hindi.
    assert refusal(segment, "PDF download", "hi") == "script"
    assert refusal(segment, "Get PDF download", "hi", kept=kept) == "script"
    assert refusal(seg("Download the PDF here."), "PDF download", "hi", kept=kept) == "script"


def test_english_and_text_segments_are_never_asked_again() -> None:
    assert not judged([label("Monthly")], answer("Monthly"), "en")[0].again
    long_text = seg("This is a long reply that explains what happens next in some detail.")
    (verdict,) = judged([long_text], answer("ठीक।"), "hi")
    assert (verdict.reason, verdict.again) == ("length", False)


def test_a_dynamic_label_handed_back_is_accepted_after_one_more_call() -> None:
    remembered: dict[str, str] = {}
    menu = [label("Asha Roy", id="0"), label("Monthly", id="1")]
    state = Round(
        ask(*menu, language="hi", spoken=False),
        roman=False,
        kept=KEPT,
        remember=lambda segment, text: remembered.__setitem__(segment.text, text),
    )
    state.first(menu, answer("Asha Roy", "Monthly"))
    assert remembered == {}  # nothing is remembered before the further call decided it
    (call,) = state.further()
    assert [s.text for s in call.segments] == ["Asha Roy", "Monthly"]
    assert (call.why, [v.reason for v in call.labels]) == (LABEL_RETRY_REF, ["echo", "echo"])
    state.second(call, answer("Asha Roy", "मासिक"))
    said = state.spoken()
    assert said.texts == {"0": "Asha Roy", "1": "मासिक"}
    assert (said.refused, said.retry, said.calls) == ((), "labels", 2)
    # Sent as written and reported, but not remembered: it may be a name, or an ordinary
    # word the model would not translate, so the next reply asks afresh.
    assert said.echoed == frozenset({"0"})
    assert remembered == {"Monthly": "मासिक"}


def test_a_label_still_too_long_after_the_further_call_is_refused() -> None:
    remembered: list[str] = []
    menu = [label("Open the statement", id="0", max_chars=12), label("Pay now", id="1")]
    state = Round(
        ask(*menu, language="hi", spoken=False),
        roman=False,
        remember=lambda segment, text: remembered.append(segment.text),
    )
    state.first(menu, answer("यहाँ अपना पूरा विवरण खोलें", "अभी भरें"))
    (call,) = state.further()
    assert [s.text for s in call.segments] == ["Open the statement"]
    state.second(call, answer("अपना पूरा विवरण खोलें"))
    said = state.spoken()
    assert said.texts == {"1": "अभी भरें"}
    assert said.refused == (Refused("0", "label", "length"),)
    assert remembered == ["Pay now"]


def test_a_too_long_label_that_comes_back_in_english_is_not_taken_for_a_name() -> None:
    menu = [label("Open the statement", max_chars=20)]
    state = Round(ask(*menu, language="hi", spoken=False), roman=False)
    state.first(menu, answer("यहाँ अपना पूरा विवरण खोलें"))
    (call,) = state.further()
    state.second(call, answer("open the statement"))
    assert state.spoken().refused == (Refused("0", "label", "echo"),)


def test_the_further_round_asks_an_unanswered_batch_again_and_never_a_third_time() -> None:
    first, second = [seg("Hello there.", id="0")], [label("Monthly", id="1")]
    state = Round(ask(*first, *second, language="hi", spoken=False), roman=False)
    state.first(first, "deadline")
    state.first(second, one("1", "Monthly"))
    calls = state.further()
    assert [(c.why, [s.id for s in c.segments], bool(c.labels)) for c in calls] == [
        ("deadline", ["0"], False),
        ("labels", ["1"], True),
    ]
    state.second(calls[0], answer("नमस्ते।"))
    state.second(calls[1], "UNAVAILABLE")
    said = state.spoken()
    assert said.texts == {"0": "नमस्ते।"}
    assert said.refused == (Refused("1", "label", "echo"),)
    assert (said.retry, said.calls, said.timed_out) == ("deadline+labels", 4, False)
    # A label first answered in the further round is not asked a third time: on a chat it
    # is refused, so the delivery keeps the whole menu in the source language.
    late = Round(ask(*second, language="hi", spoken=False), roman=False)
    late.first(second, "UNAVAILABLE")
    (again,) = late.further()
    late.second(again, one("1", "Monthly"))
    assert late.spoken().refused == (Refused("1", "label", "echo"),)


def test_without_a_further_call_a_chat_label_is_refused_and_a_phone_label_is_said() -> None:
    menu = [label("Monthly", max_chars=None)]
    chat = Round(ask(*menu, language="bn", spoken=False), roman=False)
    chat.first(menu, answer("Monthly"))
    chat.close()
    assert chat.spoken().refused == (Refused("0", "label", "echo"),)

    remembered: list[str] = []
    phone = Round(
        ask(*menu, language="bn", spoken=True),
        roman=False,
        remember=lambda segment, text: remembered.append(text),
    )
    phone.first(menu, answer("Monthly"))
    phone.close()
    assert phone.spoken().texts == {"0": "Monthly"}
    assert phone.spoken().echoed == frozenset({"0"})
    # A phone call has no further call, so the label is remembered as it always was.
    assert remembered == ["Monthly"]

    unanswered = Round(ask(seg("Hello."), language="bn"), roman=False)
    unanswered.first([seg("Hello.")], "deadline")
    unanswered.close()
    said = unanswered.spoken()
    assert (said.refused, said.timed_out) == ((Refused("0", "text", "deadline"),), True)


def test_latin_letter_replies_treat_labels_the_same_way() -> None:
    menu = [label("Pay now", id="0"), label("Monthly", id="1", max_chars=6)]
    state = Round(ask(*menu, language="hi", spoken=False), roman=True)
    state.first(menu, answer("Pay now", "mahine ka"))
    (call,) = state.further()
    assert [v.reason for v in call.labels] == ["echo", "length"]
    state.second(call, answer("abhi bharein", "maasik"))
    assert state.spoken().texts == {"0": "abhi bharein", "1": "maasik"}
    # Devanagari in a Latin-letter label is refused, as in a text.
    assert refusal(label("Pay now"), "अभी भरें", "hi", roman=True) == "script"


def test_the_call_for_labels_says_what_was_wrong_and_has_its_own_prompt_ref() -> None:
    import json

    asking = speaker(FailingClient())
    menu = [label("Open the statement", id="3", max_chars=12), label("Monthly", id="4")]
    request = ask(*menu, language="hi", spoken=False)
    labels = [
        Verdict(menu[0], "यहाँ अपना पूरा विवरण खोलें", "length", again=True),
        Verdict(menu[1], "Monthly", "echo", again=True),
    ]
    sent = asking.structured_request(request, menu, 2.5, labels)
    (part,) = sent.context
    payload = json.loads(part.text)  # type: ignore[union-attr]
    assert payload["segments"] == [
        {
            "id": "3",
            "kind": "label",
            "max_chars": 12,
            "text": "Open the statement",
            "problem": "too_long",
            "rejected_answer": "यहाँ अपना पूरा विवरण खोलें",
            "rejected_answer_chars": 26,
        },
        {
            "id": "4",
            "kind": "label",
            "max_chars": 24,
            "text": "Monthly",
            "problem": "not_translated",
        },
    ]
    assert sent.scope.prompt_ref == f"{SPEAKING_PROMPT_VERSION}+profile3+labels"
    assert sent.timeout_s == 2.5
    assert "second request, for the labels and descriptions of options only" in sent.instructions
    plain = asking.structured_request(request, menu, 4.0)
    assert plain.scope.prompt_ref == f"{SPEAKING_PROMPT_VERSION}+profile3"
    assert "second request" not in plain.instructions
    assert "problem" not in json.loads(plain.context[0].text)["segments"][0]  # type: ignore[union-attr]


async def test_a_chat_label_with_nothing_to_translate_stays_as_written_without_a_call() -> None:
    client = FailingClient()
    menu = (
        label("Jan 2026", id="0"),
        label("55501234567", id="1"),
        label("Rs. 1,240.50", id="2"),
        label("PDF", id="3"),
        label("May", id="4"),
    )
    said = await speaker(client).speak(ask(*menu, language="hi", spoken=False))
    assert said.texts == {
        "0": "Jan 2026",
        "1": "55501234567",
        "2": "Rs. 1,240.50",
        "3": "PDF",
        "4": "May",
    }
    assert (client.requests, said.refused, said.calls) == ([], (), 0)
    # Over its limit it cannot stay as written, and on a phone call a voice still says it.
    await speaker(client).speak(ask(label("55501234567", max_chars=8), language="hi", spoken=False))
    await speaker(client).speak(ask(label("Jan 2026"), language="hi"))
    assert len(client.requests) == 3
    # A label of listed words alone is still asked (two calls: a failed chat call is asked
    # again): the language may add its own verb to it.
    await speaker(client).speak(ask(label("Account number"), language="hi", spoken=False))
    assert len(client.requests) == 5


# --- time limits: chat and phone ----------------------------------------------------


async def test_a_phone_reply_gets_one_attempt_and_no_further_call() -> None:
    client = FailingClient()
    said = await speaker(client).speak(ask(seg("Hello there."), language="hi", spoken=True))
    (sent,) = client.requests
    assert sent.timeout_s == 3.0
    assert (said.calls, said.retry) == (1, None)
    assert said.refused == (Refused("0", "text", "UNAVAILABLE"),)


async def test_a_slow_chat_call_is_asked_again_inside_the_deadline() -> None:
    release = asyncio.Event()
    client = FailingClient(wait=release)
    slow = speaker(client, timeout_s=0.3, attempt_timeout_s=0.05, min_attempt_s=0.01)
    said = await slow.speak(ask(seg("Hello there."), language="hi", spoken=False))
    assert len(client.requests) == 2
    assert [request.timeout_s for request in client.requests] == [0.05, 0.05]
    assert (said.calls, said.retry, said.timed_out) == (2, "deadline", True)
    assert said.refused == (Refused("0", "text", "deadline"),)
    release.set()
    await slow.aclose()
    assert client.finished == 2  # both calls still finish, for their audit rows


async def test_no_further_call_is_started_when_the_deadline_is_nearly_spent() -> None:
    release = asyncio.Event()
    client = FailingClient(wait=release)
    slow = speaker(client, timeout_s=0.06, attempt_timeout_s=0.05, min_attempt_s=0.05)
    said = await slow.speak(ask(seg("Hello there."), language="hi", spoken=False))
    assert len(client.requests) == 1
    assert (said.calls, said.retry, said.timed_out) == (1, None, True)
    release.set()
    await slow.aclose()


async def test_the_further_call_gets_only_what_is_left_of_the_deadline() -> None:
    release = asyncio.Event()
    client = FailingClient(wait=release)
    # Wide margins: a coarse timer (Windows ticks at about 16 ms) must not decide the outcome.
    slow = speaker(client, timeout_s=0.3, attempt_timeout_s=0.2, min_attempt_s=0.01)
    await slow.speak(ask(seg("Hello there."), language="hi", spoken=False))
    first, second = (request.timeout_s for request in client.requests)
    assert first == 0.2
    assert second is not None
    assert 0.01 <= second < 0.2
    release.set()
    await slow.aclose()


# --- the prompt and the profile -----------------------------------------------------


def test_the_prompt_asks_for_translated_labels_that_fit_and_for_less_english() -> None:
    chat = speaking_instructions(language="bn", spoken=False, keep_latin=("PDF",), style=())
    assert "A label is never handed back in English" in chat
    assert "Unicode code points" in chat
    assert '"do not drop" in rule 2 does not cover helper words' in chat
    assert "English stays only" in chat
    assert 'never written as "one"' in chat
    assert '"shorter"' in chat
    english = speaking_instructions(language="en", spoken=True, keep_latin=(), style=())
    assert "A label is never handed back in English" not in english
    assert "English stays only" not in english
    retry = speaking_instructions(
        language="hi", spoken=False, keep_latin=(), style=(), label_retry=True
    )
    assert '"too_long"' in retry
    assert '"not_translated"' in retry


def test_latin_letter_replies_use_their_own_style_lines_when_the_profile_has_them() -> None:
    style = SpeakingStyle(voice=("v",), chat=("c",), chat_latin=("l",))
    assert style.lines(spoken=False, roman=True) == ("l",)
    assert style.lines(spoken=False, roman=False) == ("c",)
    assert style.lines(spoken=True, roman=True) == ("v",)
    assert SpeakingStyle(chat=("c",)).lines(spoken=False, roman=True) == ("c",)
    shipped = load_speaking_profile(PROFILE_FILE)
    assert shipped.style.chat_latin
    for line in shipped.style.chat_latin:
        assert not any("\u0900" <= char <= "\u09ff" for char in line), line


def test_the_shipped_profile_and_prompt_versions_make_one_reference() -> None:
    profile = load_speaking_profile(PROFILE_FILE)
    assert SPEAKING_PROMPT_VERSION == "engine.speaking@4"
    assert profile.version == 1
    assert profile.prompt_ref == "engine.speaking@4+profile1"
    phone = profile.kept_words(spoken=True, roman=False)
    assert {"gpu", "id", "ticket", "restart"} <= phone
    assert "registered" not in phone
    assert profile.kept_words(spoken=False, roman=True) == phone


def test_a_chat_reply_in_its_own_script_keeps_only_names_and_abbreviations_in_latin() -> None:
    profile = load_speaking_profile(PROFILE_FILE)
    chat = profile.kept_words(spoken=False, roman=False)
    assert {"akasha", "gpu", "id", "cuda"} <= chat
    assert not {"instance", "account", "ticket", "restart"} & chat
    plain = SpeakingProfile(keep_latin=("PDF", "server"))
    assert plain.kept(spoken=False, roman=False) == ("PDF", "server")


def test_may_as_a_month_passes_for_a_label_and_a_sentence() -> None:
    sentence = seg("Your statement for May is ready.")
    assert refusal(sentence, "आपका मई का statement तैयार है।", "hi") is None
    assert refusal(sentence, "আপনার মে মাসের statement তৈরি।", "bn") is None
    assert refusal(sentence, "Aapka May ka statement taiyar hai.", "hi", roman=True) is None
    assert refusal(sentence, "आपका जून का statement तैयार है।", "hi") == "dates"
    assert refusal(label("May"), "मई", "hi") is None
    assert refusal(label("May"), "মে", "bn") is None
    assert refusal(label("May"), "जून", "hi") == "dates"
    # The verb needs no month, and a dated May still needs one.
    assert refusal(seg("May I help you with anything else?"), "क्या मैं और मदद करूँ?", "hi") is None
    dated = seg("Pay by 5 May to avoid a late fee.")
    assert refusal(dated, "देर से बचने के लिए 5 मई तक भरें।", "hi") is None
    assert refusal(dated, "देर से बचने के लिए 5 तारीख तक भरें।", "hi") == "dates"


# --- review findings: phone memo, descriptions, echoed labels ---------------------------------


async def test_a_phone_label_handed_back_is_remembered_and_not_asked_again() -> None:
    # The answer is written here, as in the gate tests; no model stand-in answers.
    client = FailingClient()
    phone = speaker(client)
    request = ask(label("Asha Roy", max_chars=None), language="hi", spoken=True)
    assert phone.take(request, request.segments, answer("Asha Roy")) == {"0": "Asha Roy"}
    again = await phone.speak(request)
    assert (again.texts, again.calls) == ({"0": "Asha Roy"}, 0)
    assert again.memo_hits == frozenset({"0"})
    assert client.requests == []


async def test_a_chat_label_handed_back_is_not_remembered() -> None:
    client = FailingClient()
    chat = speaker(client)
    request = ask(label("Relocation"), language="hi", spoken=False)
    assert chat.take(request, request.segments, answer("Relocation")) == {}
    again = await chat.speak(request)
    assert again.memo_hits == frozenset()
    assert len(client.requests) == 2  # asked, and asked again after the failed call


def description(text: str, *, id: str = "0", max_chars: int = 30) -> Segment:
    return Segment(id=id, text=text, kind="description", max_chars=max_chars)


def test_a_description_over_its_limit_is_asked_again_and_may_come_back_shorter() -> None:
    remembered: dict[str, str] = {}
    menu = [label("Pay now", id="0"), description("Pay the whole amount today", id="1")]
    state = Round(
        ask(*menu, language="hi", spoken=False),
        roman=False,
        remember=lambda segment, text: remembered.__setitem__(segment.text, text),
    )
    long = "आज ही अपनी पूरी बकाया रकम एक साथ भरें"
    assert len(long) > 30
    state.first(menu, answer("अभी भरें", long))
    assert remembered == {"Pay now": "अभी भरें"}
    (call,) = state.further()
    assert [(s.id, s.kind) for s in call.segments] == [("1", "description")]
    assert [v.reason for v in call.labels] == ["length"]
    state.second(call, one("1", "आज पूरी रकम भरें"))
    said = state.spoken()
    assert said.texts == {"0": "अभी भरें", "1": "आज पूरी रकम भरें"}
    assert (said.refused, said.retry, said.calls) == ((), "labels", 2)
    assert remembered["Pay the whole amount today"] == "आज पूरी रकम भरें"


def test_a_description_is_never_asked_again_for_anything_but_its_limit() -> None:
    # Handed back in English it is refused by the script check like any text, and a shorter
    # wording offered with the first answer is used without a further call.
    segment = description("Pay the whole amount today")
    (echo,) = judged([segment], answer("Pay the whole amount today"), "hi")
    assert (echo.reason, echo.again) == ("script", False)
    (fitted,) = judged(
        [segment], answer("आज ही अपनी पूरी बकाया रकम एक साथ भरें", shorter=("आज पूरी रकम भरें",)), "hi"
    )
    assert (fitted.text, fitted.again) == ("आज पूरी रकम भरें", False)
    # Still over the limit after the further call: refused, with its kind.
    state = Round(ask(segment, language="hi", spoken=False), roman=False)
    state.first([segment], answer("आज ही अपनी पूरी बकाया रकम एक साथ भरें"))
    (call,) = state.further()
    state.second(call, answer("आज ही अपनी पूरी बकाया रकम एक साथ भरें"))
    assert state.spoken().refused == (Refused("0", "description", "length"),)
    # A message text over a limit is still not asked again: nothing may be dropped from it.
    text = seg("Pay the whole amount today", max_chars=30)
    assert not judged([text], answer("आज ही अपनी पूरी बकाया रकम एक साथ भरें"), "hi")[0].again


def test_the_prompt_lets_a_description_be_worded_briefly_to_fit() -> None:
    chat = speaking_instructions(language="hi", spoken=False, keep_latin=(), style=())
    assert 'A segment of kind "description" is the one line under an option' in chat


def test_the_latin_letter_style_asks_for_no_more_english_than_the_native_one() -> None:
    lines = " ".join(load_speaking_profile(PROFILE_FILE).style.chat_latin)
    assert "a little more English" not in lines
    for language in ("Hindi", "Bengali"):
        assert language in lines
    assert "never an English one" in lines
    assert "only the listed words, names and codes are English" in lines
