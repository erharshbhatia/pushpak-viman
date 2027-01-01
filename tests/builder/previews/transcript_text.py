"""What a saved test chat said, read from its JSON entries."""

from engine.domain.test_chat_transcript import TestChatTranscript


def said_in(transcript: TestChatTranscript) -> list[str]:
    """Each entry's words in order: the customer's text, or the reply's text."""
    words: list[str] = []
    for entry in transcript.entries:
        message = entry.get("message")
        text = message.get("text") if isinstance(message, dict) else entry.get("text")
        assert isinstance(text, str), entry
        words.append(text)
    return words


def replies_of(transcript: TestChatTranscript) -> list[str]:
    """Only the replies' texts."""
    replies: list[str] = []
    for entry in transcript.entries:
        message = entry.get("message")
        if isinstance(message, dict) and isinstance(message.get("text"), str):
            replies.append(str(message["text"]))
    return replies
