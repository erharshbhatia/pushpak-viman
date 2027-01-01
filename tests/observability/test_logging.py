import io
import json
import logging
from uuid import UUID

from engine.observability.logging import configure_logging, get_logger
from engine.observability.trace_ids import current_trace_ids, trace_scope
from engine.settings import LoggingSettings

TRAVERSAL = UUID("01926f00-0000-7000-8000-000000000001")
TURN = UUID("01926f00-0000-7000-8000-000000000002")


def json_logs(stream: io.StringIO) -> list[dict[str, object]]:
    return [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]


def test_events_carry_the_trace_ids_in_scope() -> None:
    stream = io.StringIO()
    configure_logging(LoggingSettings(format="json"), stream=stream)
    log = get_logger("tests")

    with trace_scope(traversal_id=TRAVERSAL, node_id="ask_amount", visit_seq=3):
        log.info("visit.completed", edge_label="next")
    log.info("outside")

    inside, outside = json_logs(stream)
    assert inside["event"] == "visit.completed"
    assert inside["traversal_id"] == str(TRAVERSAL)
    assert inside["node_id"] == "ask_amount"
    assert inside["visit_seq"] == 3
    assert inside["edge_label"] == "next"
    assert inside["level"] == "info"
    assert inside["logger"] == "tests"
    assert "traversal_id" not in outside


def test_scopes_nest_and_restore() -> None:
    with trace_scope(traversal_id=TRAVERSAL):
        with trace_scope(turn_id=TURN):
            assert current_trace_ids().traversal_id == TRAVERSAL
            assert current_trace_ids().turn_id == TURN
        assert current_trace_ids().turn_id is None
    assert current_trace_ids().traversal_id is None


def test_explicit_event_fields_win_over_bound_ids() -> None:
    stream = io.StringIO()
    configure_logging(LoggingSettings(format="json"), stream=stream)

    with trace_scope(node_id="outer"):
        get_logger().info("event", node_id="explicit")

    assert json_logs(stream)[0]["node_id"] == "explicit"


def test_level_filter_drops_lower_events() -> None:
    stream = io.StringIO()
    configure_logging(LoggingSettings(format="json", level="WARNING"), stream=stream)

    get_logger().info("dropped")
    get_logger().warning("kept")

    assert [e["event"] for e in json_logs(stream)] == ["kept"]


def test_console_format_renders_ids() -> None:
    stream = io.StringIO()
    configure_logging(LoggingSettings(format="console"), stream=stream)

    with trace_scope(traversal_id=TRAVERSAL):
        get_logger().info("visit.completed")

    assert "visit.completed" in stream.getvalue()
    assert str(TRAVERSAL) in stream.getvalue()


def test_stdlib_logs_render_as_json_with_bound_ids() -> None:
    stream = io.StringIO()
    configure_logging(LoggingSettings(format="json"), stream=stream)

    with trace_scope(traversal_id=TRAVERSAL):
        logging.getLogger("sqlalchemy.pool").warning("pool exhausted")

    event = json_logs(stream)[0]
    assert event["event"] == "pool exhausted"
    assert event["traversal_id"] == str(TRAVERSAL)


def test_explicit_uuid_fields_render_as_plain_strings() -> None:
    stream = io.StringIO()
    configure_logging(LoggingSettings(format="json"), stream=stream)

    get_logger().info("event", traversal_id=TRAVERSAL)

    assert json_logs(stream)[0]["traversal_id"] == str(TRAVERSAL)


def test_module_loggers_created_before_configure_follow_it() -> None:
    """Modules bind `log = get_logger(__name__)` at import, before bootstrap calls
    `configure_logging`; they must still honour `RE_LOGGING__LEVEL` and `RE_LOGGING__FORMAT`."""
    from engine.application.builder import announce

    stream = io.StringIO()
    configure_logging(LoggingSettings(format="json", level="WARNING"), stream=stream)

    announce.log.info("module.info.dropped")
    announce.log.warning("module.warning.kept", detail="x")

    (event,) = json_logs(stream)
    assert event["event"] == "module.warning.kept"
    assert event["logger"] == "engine.application.builder.announce"
    assert event["level"] == "warning"


def test_logger_created_before_configure_uses_the_later_stream() -> None:
    early = get_logger("tests.early")
    first, second = io.StringIO(), io.StringIO()
    configure_logging(LoggingSettings(format="json"), stream=first)
    early.info("to.first")
    configure_logging(LoggingSettings(format="json"), stream=second)
    early.info("to.second")

    assert [e["event"] for e in json_logs(first)] == ["to.first"]
    assert [e["event"] for e in json_logs(second)] == ["to.second"]
    assert json_logs(second)[0]["logger"] == "tests.early"


def test_the_request_log_leaves_out_the_query_string() -> None:
    configure_logging(LoggingSettings(), stream=io.StringIO())
    access = logging.getLogger("uvicorn.access")
    record = access.makeRecord(
        access.name,
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:1", "GET", "/v1/chat/messages?user_key=5550100001", "1.1", 200),
        None,
    )
    assert access.filter(record)
    assert record.getMessage() == '127.0.0.1:1 - "GET /v1/chat/messages HTTP/1.1" 200'
