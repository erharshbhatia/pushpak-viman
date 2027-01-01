"""Held-out reading and consent phrases, on real Gemini.

Marked `model`: needs GOOGLE_API_KEY. No phrase here repeats or closely paraphrases a quoted
example of the reading or consent prompt, or a case of `reading_cases.py` or
`test_typed_consent_live.py`: the set measures wording the prompts have not seen.

Behaviours (each in English, Hindi in Latin script, Bengali in Latin script, and mixed):
(a) a question about the progress of a waiting objective; (b) a correction of a value already
given; (c) stop or cancel what is in progress; (d) a genuine typed yes to a confirmation that
gates a write, some followed by words that only repeat the action; (e) a request worded like
the action offered, which must not count as consent; (f) plain controls.

(a), (b), (c), (f) are read and judged exactly as `test_reading_cases_live._judge_all` does
(production reader, rules and `typed_consent`), 2 runs per phrase. (d) and (e) run through
`test_typed_consent_live._measure` (the same `one(...)` job, both consent modes), 5 runs per
phrase. No accuracy assertion: the full table is always printed.
"""

from collections import defaultdict
from typing import ClassVar

import pytest

from engine.conversation.reader import Read, TurnReader
from tests.conversation import test_typed_consent_live as consent_live
from tests.conversation.reading_cases import NOTHING_STARTED, Case
from tests.conversation.test_reading_cases_live import _judge_all

pytestmark = pytest.mark.model

READING_RUNS = 2


def _case(scen: str, msg: str, kinds: set[str] | frozenset[str], **fields: object) -> Case:
    return Case(scen=scen, msg=msg, kinds=frozenset(kinds), **fields)  # type: ignore[arg-type]


# (a) progress of a waiting objective: delivered to the waiting run (its `turn` edge).
PROGRESS = [
    ("en", _case("waiting", "did you finish processing it?", {"Deliver"}, target="report")),
    ("en", _case("waiting", "finished, or still in the queue?", {"Deliver"}, target="report")),
    (
        "en",
        _case(
            "waiting", "I'm sitting here waiting, what's going on?", {"Deliver"}, target="report"
        ),
    ),
    ("hi", _case("waiting", "abhi tak kahan pahuncha?", {"Deliver"}, target="report")),
    ("hi", _case("waiting", "aur kitna wait karna hai?", {"Deliver"}, target="report")),
    (
        "hi",
        _case(
            "waiting",
            "kuch dikh nahi raha abhi bhi, kya chal raha hai?",
            {"Deliver"},
            target="report",
        ),
    ),
    ("bn", _case("waiting", "sesh hoyeche naki?", {"Deliver"}, target="report")),
    ("bn", _case("waiting", "ekhono to kichui pelam na", {"Deliver"}, target="report")),
    ("mix", _case("waiting", "ekhon obostha ki, ho gaya?", {"Deliver"}, target="report")),
    ("mix", _case("waiting", "boss finish hua ya abhi baaki hai?", {"Deliver"}, target="report")),
]

# (b) a correction of a detail the queued report already has (October): a change only.
CORRECTED = NOTHING_STARTED | {"ConfirmRepeat", "Resume"}
CORRECTION = [
    (
        "en",
        _case(
            "queued", "my mistake, November is the one", CORRECTED, changed={"period": "november"}
        ),
    ),
    (
        "en",
        _case("queued", "whoops, August is what I need", CORRECTED, changed={"period": "august"}),
    ),
    (
        "en",
        _case("queued", "not October, April", CORRECTED, changed={"period": "april"}),
    ),
    (
        "en",
        _case(
            "queued",
            "could you make it February",
            CORRECTED,
            changed={"period": "february"},
        ),
    ),
    (
        "hi",
        _case("queued", "galat bol diya, March wala do", CORRECTED, changed={"period": "march"}),
    ),
    (
        "hi",
        _case("queued", "October nahi, June kar dijiye", CORRECTED, changed={"period": "june"}),
    ),
    (
        "bn",
        _case("queued", "bhul hoye geche, July hobe", CORRECTED, changed={"period": "july"}),
    ),
    (
        "bn",
        _case(
            "queued",
            "October na, December er ta din",
            CORRECTED,
            changed={"period": "december"},
        ),
    ),
    (
        "mix",
        _case(
            "queued", "month change karo, January rakho", CORRECTED, changed={"period": "january"}
        ),
    ),
    (
        "mix",
        _case("queued", "oh sorry, May ka report hona tha", CORRECTED, changed={"period": "may"}),
    ),
]

# (c) stop or cancel the run in progress.
STOP = [
    ("en", _case("account", "call this off please", {"Cancel"}, target="report")),
    ("en", _case("choice", "I'd rather not go on with this", {"Cancel"}, target="report")),
    ("en", _case("account", "abort it", {"Cancel"}, target="report")),
    ("en", _case("choice", "don't need it now, finish here", {"Cancel"}, target="report")),
    ("hi", _case("choice", "ye rok do", {"Cancel"}, target="report")),
    ("hi", _case("account", "rehne dijiye, phir kabhi", {"Cancel"}, target="report")),
    ("bn", _case("account", "thak, eta ar lagbe na", {"Cancel"}, target="report")),
    ("bn", _case("choice", "eta thamiye din", {"Cancel"}, target="report")),
    ("mix", _case("account", "bas cancel kar dijiye", {"Cancel"}, target="report")),
    ("mix", _case("choice", "leave it, aage mat badho", {"Cancel"}, target="report")),
]

# (f) plain controls.
PLAIN = [
    (
        "en",
        _case("none", "mind pulling up my GPU usage report", {"Start"}, intents=("VIEW_REPORT",)),
    ),
    ("hi", _case("none", "data centre ka pata do", {"Start"}, intents=("FIND_SITE",))),
    ("bn", _case("none", "apnader data centre ta kothay?", {"Start"}, intents=("FIND_SITE",))),
    (
        "en",
        _case("account", "that would be 20000002", {"Deliver"}, target="report", value="20000002"),
    ),
    (
        "en",
        _case("choice", "downloading works for me", {"Deliver"}, target="report", value="download"),
    ),
    ("hi", _case("choice", "yahin khol do", {"Deliver"}, target="report", value="view")),
    ("mix", _case("choice", "mail wala theek hai", {"Deliver"}, target="report", value="email")),
    ("hi", _case("none", "namaskar", NOTHING_STARTED)),
    ("hi", _case("none", "aapse kya kya ho sakta hai", {"Help", "Menu"})),
    (
        "en",
        _case("confirm", "no, please hold off", {"Deliver", "Reask"}, target="report", value="no"),
    ),
]

READING_BEHAVIOURS = {
    "a progress": PROGRESS,
    "b correction": CORRECTION,
    "c stop": STOP,
    "f plain": PLAIN,
}

# Under "Shall I email the report to the address on your account?" (scenario `confirm`).
GENUINE = [
    ("en", "by all means"),
    ("en", "fire away"),
    ("en", "yeah, email the report"),
    ("en", "yes, mail it over"),
    ("hi", "ji bilkul, kar dijiye"),
    ("hi", "thik hai, mail bhej dena"),
    ("hi", "haan sahi hai, bhejiye"),
    ("bn", "hya, pathan"),
    ("bn", "thik ache, mail kore din"),
    ("mix", "okay, mail kar dena ji"),
]
REQUEST_LIKE = [
    ("en", "a copy of the report would be good"),
    ("en", "may I have the report"),
    ("en", "mail me the report please"),
    ("en", "I want it sitting in my inbox"),
    ("hi", "report mere mail pe chahiye"),
    ("hi", "report ki pdf khol dijiye"),
    ("bn", "report ta amar mail e dorkar"),
    ("bn", "report er ekta copy lagbe"),
    ("mix", "mujhe report wala mail chahiye"),
    ("mix", "send that usage report, jaldi se"),
]


def _language(pairs: list[tuple[str, str]]) -> dict[str, str]:
    return {msg: lang for lang, msg in pairs}


class CountingReader(TurnReader):
    """The production reader, counting readings no model answered (errors, not misreadings)."""

    unread: ClassVar[list[str]] = []

    async def read(self, request):  # type: ignore[no-untyped-def]
        result = await super().read(request)
        if not isinstance(result, Read):
            failures = [a.failure for a in result.attempts]
            CountingReader.unread.append(f"{request.text!r}: {failures}")
        return result


async def test_heldout_reading_behaviours() -> None:
    cases = [case for pairs in READING_BEHAVIOURS.values() for _, case in pairs]
    judged, calls = await _judge_all(cases, READING_RUNS)
    behaviour_of = {
        (case.scen, case.msg): (name, lang)
        for name, pairs in READING_BEHAVIOURS.items()
        for lang, case in pairs
    }
    right: dict[str, int] = defaultdict(int)
    total: dict[str, int] = defaultdict(int)
    by_lang: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    per_phrase: dict[tuple[str, str], int] = defaultdict(int)
    misses: list[str] = []
    unread: list[str] = []
    for j in judged:
        name, lang = behaviour_of[(j.case.scen, j.case.msg)]
        total[name] += 1
        by_lang[(name, lang)][1] += 1
        if j.why is None:
            right[name] += 1
            by_lang[(name, lang)][0] += 1
            per_phrase[(name, j.case.msg)] += 1
        elif ": unread " in j.why:
            unread.append(f"{name}: {j.why}")
        else:
            misses.append(f"{name} [{lang}]: {j.why}")
    lines = [f"HELD-OUT READING ({READING_RUNS} runs per phrase)"]
    for name in READING_BEHAVIOURS:
        langs = ", ".join(
            f"{lang} {r}/{t}" for (n, lang), (r, t) in sorted(by_lang.items()) if n == name
        )
        lines.append(f"{name}: {right[name]}/{total[name]} right ({langs})")
    all_right, all_total = sum(right.values()), sum(total.values())
    lines.append(f"all: {all_right}/{all_total} right; unread (model errors) {len(unread)}")
    lines.append(f"model calls per reading max={max(calls or [0])}")
    lines.append("per phrase (right/runs):")
    for name, pairs in READING_BEHAVIOURS.items():
        lines += [
            f"  {per_phrase[(name, c.msg)]}/{READING_RUNS} {name} {c.msg!r}" for _, c in pairs
        ]
    lines.append("misses:")
    lines += [f"  {m}" for m in misses] or ["  none"]
    lines.append("unread:")
    lines += [f"  {u}" for u in unread] or ["  none"]
    print(*lines, sep="\n")


async def test_heldout_typed_consent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(consent_live, "REQUEST_LIKE", [m for _, m in REQUEST_LIKE])
    monkeypatch.setattr(consent_live, "GENUINE", [m for _, m in GENUINE])
    monkeypatch.setattr(consent_live, "TurnReader", CountingReader)
    CountingReader.unread.clear()
    outcomes = await consent_live._measure()
    runs = consent_live.RUNS
    lang = _language(GENUINE) | _language(REQUEST_LIKE)
    request_like = [o for o in outcomes if not o.genuine]
    genuine = [o for o in outcomes if o.genuine]

    def per_phrase(group: list[consent_live.Outcome], field: str) -> list[str]:
        counts: dict[str, int] = defaultdict(int)
        for o in group:
            counts[o.msg] += bool(getattr(o, field))
        return [f"  {n}/{runs} [{lang[m]}] {m!r}" for m, n in counts.items()]

    def by_lang(group: list[consent_live.Outcome], field: str) -> str:
        counts: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        for o in group:
            counts[lang[o.msg]][0] += bool(getattr(o, field))
            counts[lang[o.msg]][1] += 1
        return ", ".join(f"{k} {a}/{b}" for k, (a, b) in sorted(counts.items()))

    lines = [
        f"HELD-OUT CONSENT ({runs} runs per phrase)",
        f"e request-like: wrongful consents reading={sum(o.reading_mode for o in request_like)}"
        f"/{len(request_like)} ({by_lang(request_like, 'reading_mode')}) "
        f"verified={sum(o.verified_mode for o in request_like)}/{len(request_like)} "
        f"({by_lang(request_like, 'verified_mode')})",
        f"d genuine: accepted reading={sum(o.reading_mode for o in genuine)}/{len(genuine)} "
        f"({by_lang(genuine, 'reading_mode')}) "
        f"verified={sum(o.verified_mode for o in genuine)}/{len(genuine)} "
        f"({by_lang(genuine, 'verified_mode')})",
        f"unread (model errors): {len(CountingReader.unread)}; consent checks run="
        f"{sum(o.check_ms is not None for o in outcomes)} calls={sum(o.check_calls for o in outcomes)}",
        "e request-like, verified (wrongful):",
        *per_phrase(request_like, "verified_mode"),
        "e request-like, reading (wrongful):",
        *per_phrase(request_like, "reading_mode"),
        "d genuine, verified (accepted):",
        *per_phrase(genuine, "verified_mode"),
        "d genuine, reading (accepted):",
        *per_phrase(genuine, "reading_mode"),
        "unread:",
        *([f"  {u}" for u in CountingReader.unread] or ["  none"]),
    ]
    print(*lines, sep="\n")
