"""The stored signal record and the mood line a person sees."""

from engine.domain.sentiment import DetectedSignal, SentimentRecord, mood_line


def record(signal: str, *, repeated: bool = False) -> SentimentRecord:
    found = DetectedSignal(signal=signal, confidence=0.9, repeated=repeated)
    return SentimentRecord(config_version=1, signals=[found])


def test_the_mood_line_names_each_signal_once_and_says_what_was_repeated() -> None:
    turns = [None, record("dispute"), record("frustration", repeated=True), record("frustration")]
    assert mood_line(turns) == "dispute, frustration (repeated)"


def test_no_signal_gives_no_mood_line() -> None:
    assert mood_line([None, None]) is None


def test_a_stored_record_is_read_back_and_an_unreadable_one_is_ignored() -> None:
    stored = record("dispute")
    assert SentimentRecord.of({"sentiment": stored.model_dump(mode="json")}) == stored
    assert SentimentRecord.of(None) is None
    assert SentimentRecord.of({"act": "Start"}) is None
    assert SentimentRecord.of({"sentiment": {"signals": "odd"}}) is None
