"""Held-out set 2: progress questions on a waiting objective, on real Gemini.

Marked `model`: needs GOOGLE_API_KEY. Set 2 measures one behaviour only, (a) of set 1: a
question about the progress of a waiting objective. Its 16 phrases are new. None repeats or
closely paraphrases a quoted example of the reading prompt, a case of `reading_cases.py` or
`test_reading_cases_live.py`, or a phrase of held-out set 1. They were written without sight
of any rewritten prompt sentence. There are 4 phrases in each of English, Hindi in Latin
script, Bengali in Latin script, and mixed.

Each phrase is read and judged exactly as `test_reading_cases_live._judge_all` does
(production reader, rules and `typed_consent`), in scenario `waiting`: a report is active and
waits for a one-time password to be verified. Right means the plan is `Deliver` to the
waiting run. There are 2 runs per phrase and no accuracy assertion: the full table is always
printed.
"""

from collections import defaultdict

import pytest

from tests.conversation.reading_cases import Case
from tests.conversation.test_reading_cases_live import _judge_all

pytestmark = pytest.mark.model

READING_RUNS = 2


def _case(scen: str, msg: str, kinds: set[str] | frozenset[str], **fields: object) -> Case:
    return Case(scen=scen, msg=msg, kinds=frozenset(kinds), **fields)  # type: ignore[arg-type]


def _progress(msg: str) -> Case:
    return _case("waiting", msg, {"Deliver"}, target="report")


# (a) progress of a waiting objective: delivered to the waiting run (its `turn` edge).
PROGRESS = [
    ("en", _progress("roughly when will the check be over?")),
    ("en", _progress("should I be doing something to speed this up?")),
    ("en", _progress("a quarter of an hour now and my screen hasn't changed")),
    ("en", _progress("how far along is it?")),
    ("hi", _progress("code check ho chuka kya?")),
    ("hi", _progress("meri taraf se koi kaam baaki hai kya?")),
    ("hi", _progress("aur kitne minute rukna hai?")),
    ("hi", _progress("itni der se yahin ruka hai, phas gaya kya?")),
    ("bn", _progress("code ta mile geche?")),
    ("bn", _progress("ar koto somoy opekkha korte hobe?")),
    ("bn", _progress("amake ki ar kichu dite hobe?")),
    ("bn", _progress("anek somoy dhore boshe achi")),
    ("mix", _progress("boss code verify hua kya, kahan tak hai?")),
    ("mix", _progress("roughly kitne baje tak finish hoga?")),
    ("mix", _progress("ekhono waiting likha dekhachhe screen e")),
    ("mix", _progress("main kuch karun, or is it automatic?")),
]

NAME = "a progress"


async def test_heldout_set2_progress() -> None:
    cases = [case for _, case in PROGRESS]
    judged, calls = await _judge_all(cases, READING_RUNS)
    lang_of = {case.msg: lang for lang, case in PROGRESS}
    right = total = 0
    by_lang: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    per_phrase: dict[str, int] = defaultdict(int)
    misses: list[str] = []
    unread: list[str] = []
    for j in judged:
        lang = lang_of[j.case.msg]
        total += 1
        by_lang[lang][1] += 1
        if j.why is None:
            right += 1
            by_lang[lang][0] += 1
            per_phrase[j.case.msg] += 1
        elif ": unread " in j.why:
            unread.append(f"set 2 {NAME}: {j.why}")
        else:
            misses.append(f"set 2 {NAME} [{lang}]: {j.why}")
    langs = ", ".join(f"{lang} {r}/{t}" for lang, (r, t) in sorted(by_lang.items()))
    lines = [f"HELD-OUT SET 2 READING ({READING_RUNS} runs per phrase)"]
    lines.append(f"set 2 {NAME}: {right}/{total} right ({langs})")
    lines.append(f"set 2 unread (model errors) {len(unread)}")
    lines.append(f"set 2 model calls per reading max={max(calls or [0])}")
    lines.append("set 2 per phrase (right/runs):")
    lines += [f"  {per_phrase[c.msg]}/{READING_RUNS} [{lang}] {c.msg!r}" for lang, c in PROGRESS]
    lines.append("set 2 misses:")
    lines += [f"  {m}" for m in misses] or ["  none"]
    lines.append("set 2 unread:")
    lines += [f"  {u}" for u in unread] or ["  none"]
    print(*lines, sep="\n")
