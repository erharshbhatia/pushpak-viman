"""All engine settings (pydantic-settings). The only module that reads the environment.

Variables use the `RE_` prefix with `__` for nesting (`RE_DB__URL`, `RE_LOGGING__FORMAT`).
A `.env` file in the working directory is loaded too. The vendor-standard `GOOGLE_API_KEY`
(no prefix) is mapped into `models.google_api_key` (real Gemini needs the key).
"""

import ipaddress
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from pydantic.fields import FieldInfo
from pydantic_settings import (
    BaseSettings,
    EnvSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from engine.domain.contact import ContactChannel
from engine.graph.spec.common import GRAPH_REF

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]


class DatabaseSettings(BaseModel):
    """Postgres connection and pool."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    # repr=False: the URL carries the password; keep it out of reprs and logs.
    url: str = Field(
        default="postgresql+psycopg://engine:engine@localhost:55433/engine", repr=False
    )
    pool_size: int = Field(default=5, ge=1)
    max_overflow: int = Field(default=5, ge=0)
    pool_timeout_s: float = Field(default=10.0, gt=0)
    connect_timeout_s: int = Field(default=5, ge=1)
    statement_timeout_ms: int = Field(default=15_000, ge=0)
    # Off by default: a pre-ping is one extra round trip on every unit-of-work checkout. A
    # connection the server dropped fails its next use once and is then discarded.
    pool_pre_ping: bool = False
    # Connections older than this are replaced at checkout (-1: never); bounds how long a pooled
    # connection can outlive a server-side idle timeout or failover.
    pool_recycle_s: int = Field(default=1800, ge=-1)
    echo_sql: bool = False


class LoggingSettings(BaseModel):
    """Terminal logging: human-readable console locally, JSON by setting."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    level: LogLevel = "INFO"
    format: Literal["console", "json"] = "console"


ThinkingLevel = Literal["minimal", "low", "medium", "high"]
SafetyThreshold = Literal[
    "BLOCK_NONE", "BLOCK_ONLY_HIGH", "BLOCK_MEDIUM_AND_ABOVE", "BLOCK_LOW_AND_ABOVE"
]


class ModelTierSettings(BaseModel):
    """One model tier. Override with e.g. `RE_MODELS__REASONING__MODEL_ID`.

    Changing a tier's model is a settings change gated by the eval suite.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    model_id: str = Field(min_length=1)
    thinking_level: ThinkingLevel | None = None
    # Temperature 0 for low run-to-run variance.
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    max_output_tokens: int = Field(ge=1)
    timeout_s: float = Field(gt=0)
    # Hazard language must not be filtered away.
    safety_threshold: SafetyThreshold = "BLOCK_ONLY_HIGH"


class AgentBudgetSettings(BaseModel):
    """Budgets for one agent run: tool calls, model round trips, wall clock."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    max_tool_calls: int = Field(ge=0)
    max_model_calls: int = Field(ge=1)
    timeout_s: float = Field(gt=0)


class UnderstandingTierSettings(ModelTierSettings):
    """Binding agent and text `EXTRACT`: Flash-class, low thinking, short outputs."""

    model_id: str = Field(default="gemini-3.8-flash", min_length=1)
    thinking_level: ThinkingLevel | None = "low"
    max_output_tokens: int = Field(default=2048, ge=1)
    timeout_s: float = Field(default=8.0, gt=0)


class BindingTierSettings(ModelTierSettings):
    """The reading of each customer message: the primary model of the reading's
    chain (`models.binding_fallbacks` follow it; `models.reading` is its budget).
    Flash-Lite-class, short outputs, its own tier so text `EXTRACT` keeps the `understanding`
    model.

    The defaults were measured for the binding agent the reading replaced, on 60
    labelled binding cases (two runs each, no read tools, prompt `engine.binding@3`):
    `gemini-3.5-flash-lite` at thinking `low` was correct on 118/120 with
    p50 0.87 s and p95 1.6 s; `gemini-3.8-flash` was correct on 113-114/120 with p95 ~10 s and
    3-5 Gemini 503/504s per 120 calls.
    `minimal` thinking misread Hindi in Latin script and slot names, so `low` is the default.
    """

    model_id: str = Field(default="gemini-3.5-flash-lite", min_length=1)
    thinking_level: ThinkingLevel | None = "low"
    max_output_tokens: int = Field(default=2048, ge=1)
    timeout_s: float = Field(default=8.0, gt=0)
    """Each call's HTTP deadline (`http_deadline_ms`), on top of the caller's own budget: 8 s
    so the reading's, placement's and the deeper reading's 8 s limits are
    not cut short by this one."""


class VisionTierSettings(ModelTierSettings):
    """`EXTRACT` from photos: Flash-class multimodal."""

    model_id: str = Field(default="gemini-3.8-flash", min_length=1)
    thinking_level: ThinkingLevel | None = "low"
    max_output_tokens: int = Field(default=2048, ge=1)
    timeout_s: float = Field(default=20.0, gt=0)


class ReasoningTierSettings(ModelTierSettings):
    """`AGENT` node and `LLM_PHRASED`: Pro-class, high thinking."""

    model_id: str = Field(default="gemini-3.1-pro-preview", min_length=1)
    thinking_level: ThinkingLevel | None = "high"
    max_output_tokens: int = Field(default=8192, ge=1)
    timeout_s: float = Field(default=60.0, gt=0)


class SpeakingTierSettings(ModelTierSettings):
    """The speaking step: a composed reply said in the customer's language.
    Flash-Lite-class and its own tier, so retuning the reading model (`models.binding`) never
    changes it. Indic scripts take several tokens per word, hence the larger output budget.
    The defaults are not measured for Bengali or Hindi output yet. `timeout_s`
    is the most any one attempt may take: the step asks for less on a phone call
    (`conversation.speaking.spoken_timeout_s`) and never for more than
    `conversation.speaking.attempt_timeout_s`, so keep it at or above that."""

    model_id: str = Field(default="gemini-3.5-flash-lite", min_length=1)
    thinking_level: ThinkingLevel | None = "low"
    max_output_tokens: int = Field(default=4096, ge=1)
    timeout_s: float = Field(default=4.0, gt=0)


class FallbackModelSettings(BaseModel):
    """One fallback model of the reading's chain: a model id and its thinking
    level; temperature, output tokens and safety are inherited from `models.binding`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    model_id: str = Field(min_length=1)
    thinking_level: ThinkingLevel | None = "low"


class ReadingBudgetSettings(BaseModel):
    """The budget of one reading: the whole chain shares `timeout_s`; the
    primary model gets at most `primary_attempt_s` (its measured p95 is 1.6 s), so
    a second attempt has the 5 s left; no
    attempt starts with less than `min_attempt_s` left. `max_model_calls` per attempt: one
    `submit_result`, plus one corrected call after a schema error."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    timeout_s: float = Field(default=8.0, gt=0)
    primary_attempt_s: float = Field(default=3.0, gt=0)
    min_attempt_s: float = Field(default=0.8, gt=0)
    max_model_calls: int = Field(default=2, ge=1)


class SecondReadingSettings(BaseModel):
    """The deeper reading: the same message read once more, by the
    binding model with more thinking, only when the rules would otherwise say we are already
    on what the customer asked, or deliver an answer beside a request for the same
    workflow (`rules.reads_again`). Measured on 440 conversations (20 runs of
    the another account / reference / period / item kind cases): thinking `low` told "another one"
    from "the same one again" in 161/240, `medium` in 232/240, at a typed-turn p50 of 5.8 s
    instead of 2.6 s, so only this rare path pays for it. One model, no fallbacks: when it
    fails, the first plan stands."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    thinking_level: ThinkingLevel = "medium"
    max_output_tokens: int = Field(default=8192, ge=1)
    """Thinking counts against the output cap: at `medium` the binding tier's 2048 was cut
    short (`TRUNCATED`) on about 1 deeper reading in 40 in testing, and the first
    plan ("already on it") then stood."""
    timeout_s: float = Field(default=8.0, gt=0)
    primary_attempt_s: float = Field(default=8.0, gt=0)
    min_attempt_s: float = Field(default=0.8, gt=0)
    max_model_calls: int = Field(default=2, ge=1)


class AgentNodeBudgetSettings(AgentBudgetSettings):
    """Default budget of an `AGENT` node visit (a node may lower it)."""

    max_tool_calls: int = Field(default=8, ge=0)
    max_model_calls: int = Field(default=12, ge=1)
    timeout_s: float = Field(default=60.0, gt=0)


class ModelSettings(BaseModel):
    """Model gateway settings: API key, tiers, and agent budgets.

    Model ids are pinned from Google's Gemini model list:
    Flash-class `gemini-3.8-flash` (stable) for understanding and vision, Pro-class
    `gemini-3.1-pro-preview` for reasoning. The binding agent
    has its own tier, Flash-Lite-class `gemini-3.5-flash-lite`. Each
    field of a tier or budget is overridable on its own, e.g. `RE_MODELS__BINDING__MODEL_ID`.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    google_api_key: SecretStr | None = None
    understanding: UnderstandingTierSettings = UnderstandingTierSettings()
    binding: BindingTierSettings = BindingTierSettings()
    vision: VisionTierSettings = VisionTierSettings()
    reasoning: ReasoningTierSettings = ReasoningTierSettings()
    speaking: SpeakingTierSettings = SpeakingTierSettings()
    binding_fallbacks: list[FallbackModelSettings] | None = None
    """Models tried in order after `binding` fails or times out. Unset, the
    `binding` model itself is tried once more, whichever model that is: its
    failures are single slow calls, and the other Flash models were slower. `[]`
    leaves the word screen to decide when the primary fails. E.g.
    `RE_MODELS__BINDING_FALLBACKS='[{"model_id": "..."}]'`."""
    reading: ReadingBudgetSettings = ReadingBudgetSettings()
    second_reading: SecondReadingSettings = SecondReadingSettings()
    agent_node: AgentNodeBudgetSettings = AgentNodeBudgetSettings()


class RuntimeSettings(BaseModel):
    """Graph runtime."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tenant_id: str = "default"
    worker_id: str | None = None
    """Lease owner name; None = `<host>:<pid>:<random>` chosen at startup."""
    lease_ttl_s: float = Field(default=30.0, gt=0)
    lease_extend_after_s: float = Field(default=10.0, gt=0)
    """A node running longer than this gets its lease extended in the background."""
    visit_budget: int = Field(default=200, ge=1)
    """Visits per wake; a backstop for loops that slipped past V015."""
    traversal_notice_timeout_s: float = Field(default=15.0, gt=0)
    """Longest one call of a connector's traversal-notice hook may run before the attempt
    counts as failed."""
    traversal_notice_retry_s: float = Field(default=5.0, gt=0)
    """Wait before a failed traversal notice is tried again; doubled after each failure."""
    traversal_notice_retry_cap_s: float = Field(default=3600.0, gt=0)
    """Longest wait between two attempts of a traversal notice."""
    traversal_notice_max_attempts: int = Field(default=12, ge=1)
    """Attempts before a traversal notice is given up (`DEAD`); with the defaults about 2.4 hours
    after the first attempt."""
    traversal_export_interval_s: float = Field(default=3600.0, gt=0)
    """How often the traversals that changed are sent to a connector that wants them."""
    traversal_export_retry_s: float = Field(default=300.0, gt=0)
    """Wait before a page of the export the connector did not take is sent again."""
    traversal_export_timeout_s: float = Field(default=15.0, gt=0)
    """Longest one call of the connector's traversal-export hook may run."""
    traversal_export_page_size: int = Field(default=100, ge=1, le=500)
    """Traversals sent per call."""
    chat_signals_interval_s: float = Field(default=2.0, ge=0)
    """How often the worker looks for new moods and guardrail hits to send
    at once; 0 turns it off, and only the moods are then still sent, by the traversal export."""
    phrasing_timeout_s: float = Field(default=20.0, gt=0)
    """Longest a turn wake waits for the model to phrase one `LLM_PHRASED` message before it
    sends the fallback text."""
    poll_interval_s: float = Field(default=1.0, gt=0)
    """Worker safety-net poll next to LISTEN/NOTIFY."""
    default_prompt_ttl_s: float = Field(default=86_400.0, gt=0)
    """Used when neither the node nor the root graph sets `prompt_ttl` (24 h)."""
    busy_wait_s: float = Field(default=2.0, ge=0)
    """How long `deliver_turn`/`cancel` wait for another holder's lease before `TraversalBusy`."""
    batch_size: int = Field(default=50, ge=1)
    """Timers, recoveries, and deliverable traversals handled per worker tick."""
    max_wake_failures: int = Field(default=3, ge=1)
    """Consecutive wakes of one traversal that may raise before it fails with
    `WAKE_FAILED_REPEATEDLY` (a checkpoint resets the count)."""
    wake_failed_message: str = (
        "Sorry, something went wrong on our side and we could not complete this request. "
        "Please try again later."
    )
    """What the customer is told when a traversal fails after `max_wake_failures` (plain apology,
    no hand-off, no model call)."""
    wake_concurrency: int = Field(default=4, ge=1)
    """Wakes a worker tick runs at once; 1 = one at a time. A running wake can hold
    two pooled connections at once (a checkpoint's unit of work open across the outcome's
    phrasing call, whose audit row takes a second; or a node's own unit of work beside the
    lease keeper's), so keep `2 * wake_concurrency + 2 <= db.pool_size + db.max_overflow`
    (4 with the default pool of 5 + 5); the worker warns at startup when it is higher."""


class ToolSettings(BaseModel):
    """Tool gateway and connectors."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    extension_hooks: list[str] = Field(default_factory=list)
    """Connector extension hooks `package.module:function` that bootstrap loads for graph
    validation and the runtime (types, tool signatures, expression functions), e.g.
    `RE_TOOLS__EXTENSION_HOOKS='["acme_connector.extension:install"]'`. `-x` adds more."""
    connectors: list[str] = Field(default_factory=list)
    """Connector factories `package.module:function` (`(ConnectorDeps) -> Connector`) the tool
    gateway runs, e.g. `RE_TOOLS__CONNECTORS='["acme_connector.connector:from_settings"]'`."""
    target: Literal["local", "uat", "prod"] = "local"
    """Environment the gateway runs in: operations not ready here fail `NOT_READY` (V014)."""
    write_in_flight_margin_s: float = Field(default=15.0, ge=0)
    """Added to a write's timeout before recovery may reconcile its `PENDING` intent: a call
    whose process lost its lease can still be running at the provider."""
    correlation_ttl_s: int = Field(default=7 * 86400, gt=0)
    """How long an `ACT` `correlate` registration routes callbacks (`correlation.expires_at`);
    `RE_TOOLS__CORRELATION_TTL_S`. Longer than any graph's event wait."""
    turn_reuse: bool = True
    """Answer a READ repeated while one turn is handled from that turn's earlier result.
    `RE_TOOLS__TURN_REUSE=false` makes every read call its operation."""


class EventSettings(BaseModel):
    """Webhook intake. Source definitions live in `sources_file`; each source names its
    HMAC secret variable (`secret_env: RE_SECRET_<NAME>`), and every `RE_SECRET_*` variable in
    the environment or `.env` is collected into `secrets` (keyed by the variable name)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sources_file: str = "config/event_sources.yaml"
    unmatched_ttl_s: float = Field(default=86_400.0, gt=0)
    """How long an event with no registered correlation is held (24 h)."""
    secrets: dict[str, SecretStr] = Field(default_factory=dict, repr=False)


class CustomerContextSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    operation: str | None = None
    # VOICE remains opt-in until the channel provides a verified calling number.
    # WEB: the lookup reads by the conversation's mobile on web chat; a web
    # contact without a mobile gets no context.
    channels: tuple[str, ...] = ("WHATSAPP", "WEB")
    timeout_s: float = Field(default=3.0, gt=0, allow_inf_nan=False)
    max_age_s: float = Field(default=3600, gt=0, allow_inf_nan=False)
    wait_s: float = Field(default=0.5, ge=0, allow_inf_nan=False)
    retry_after_s: float = Field(default=60, gt=0, allow_inf_nan=False)


class PlacementSettings(BaseModel):
    """Limits of the workflow map and the placement reading. Placement, jumps,
    listed options, option paths, one quote per menu, placing ahead and value reading always
    apply; only these limits are settings."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    timeout_s: float = Field(default=8.0, gt=0, allow_inf_nan=False)
    """Limit of the one attempt on the reading's first model for typed text that does not
    fit the run's pending question (raised from 1.2 s: placements timed out on about 1 in 20 typed
    messages and values the customer gave were asked for again)."""
    start_timeout_s: float = Field(default=8.0, gt=0, allow_inf_nan=False)
    """Limit when the message starts a workflow (raised from 2.5 s: a timed-out start placement
    drops what the first message said, so it is asked for again)."""
    thinking_level: ThinkingLevel = "low"
    """The placement reading's thinking on the reading's first model.
    Measured over full test runs: `medium` placed details said in
    romanised Bengali more often, but also guessed details the message does not give (6 in 15)
    and added about 1.5 s to typed starts (p50 2.9 → 4.4 s), so it stays
    `low`, as the reading."""
    brief: bool = True
    """On: questions after a boundary (sign-in, confirmation, options from data, gated
    write) are sent in brief (short prompt, option ids and labels). Off: all in full."""
    brief_prompt_chars: int = Field(default=80, ge=0)
    """The most characters of a question's prompt sent in brief."""
    max_questions: int = Field(default=16, ge=1)
    """The most questions sent; questions before the first boundary come first."""
    max_age_s: float = Field(default=3600, gt=0, allow_inf_nan=False)
    """How long a placed answer may be used after the message that gave it."""


LINES_TIMEOUT_S = 2.5
"""Measured on `gemini-3.5-flash-lite` (thinking low) with
`engine.lines@4`, one wording of one line per call, 5 line shapes: over 400 calls p50 0.83 s,
p95 1.0-1.1 s, 2-5 in 100 over 1.2 s, max 2.4 s once. With one model it gets
all 2.5 s; with two, the first 1.3 s and the second the 1.2 s left (above its p95)."""
LINES_PRIMARY_S = 1.3
"""1 in 100 calls of the run of 100 over 1.3 s (2 over 1.2 s)."""


class LinesSettings(BaseModel):
    """The conversation's own lines, worded by the reading's
    first model, then its second, on turns a model read and, for lines about
    another request, on every turn (always on); only the limits are
    settings."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    timeout_s: float = Field(default=LINES_TIMEOUT_S, gt=0, allow_inf_nan=False)
    """Limit of one wording, every model together; past it the configured lines are sent."""
    primary_attempt_s: float = Field(default=LINES_PRIMARY_S, gt=0, allow_inf_nan=False)
    """The most the first model may take when the reading chain has a second one (which gets
    what is left of `timeout_s`); with one model it gets all of `timeout_s`."""


class CoversSettings(BaseModel):
    """Each intent in the reading's catalog also lists what its workflow covers
    (always on); only the label limit is a setting."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    max_labels: int = Field(default=12, ge=1)
    """The most labels listed per intent."""


class SpeakingSettings(BaseModel):
    """The speaking step at Kafka delivery: a composed reply is said in the
    customer's language by the `speaking` model tier, checked, and sent in place of the
    source text. Off by default: with it off no model is called and outbound records are
    what they were."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    enabled: bool = False
    default_language: Literal["bn", "hi", "en"] = "bn"
    """The reply language when the conversation gives none."""
    timeout_s: float = Field(default=8.0, gt=0)
    """Deadline of the whole step for a chat reply (web chat, WhatsApp): the first call and
    at most one further call (the same request again after a failed or slow call, or the
    option labels asked again). Past it the source text is sent."""
    attempt_timeout_s: float = Field(default=4.0, gt=0)
    """The most one call of a chat reply may take. `models.speaking.timeout_s` caps every
    call, so a value above that has no effect."""
    spoken_timeout_s: float = Field(default=3.0, gt=0)
    """Deadline of the step on a phone call: one attempt, never a further call, because a
    caller must not sit in silence. Past it the source text is spoken."""
    profile_file: str = "config/conversation/speaking.yaml"
    """Words kept in Latin letters, voice and chat style, and the phone menu frames."""


class ConversationSettings(BaseModel):
    """Conversation layer: config files, binding thresholds, lease, delivery.

    Thresholds and depth (route ≥ 0.75, clarify 0.45-0.75, menu below).
    Paths are relative to the working directory (the repository root locally)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    customer_context: CustomerContextSettings = CustomerContextSettings()

    safety_dir: str = "config/safety"
    """Lexicons `lexicon.<lang>.yaml`."""
    claims_file: str = "config/response/claims.en.yaml"
    """Claim rules for the `LLM_PHRASED` validator."""
    guardrails_file: str = "config/guardrails/policy.en.yaml"
    """Restricted topics, their replies and what no reply may carry."""
    guardrails_refresh_s: float = Field(default=60.0, gt=0)
    """How often the live rules are asked of a connector that has them."""
    guardrails_timeout_s: float = Field(default=5.0, gt=0)
    """Longest one ask may take; it runs beside the turns, never in one."""
    messages_dir: str = "config/conversation"
    """Conversation-level texts `messages.<lang>.yaml`."""
    sentiment_file: str = "config/conversation/sentiment.yaml"
    """Mood signals, thresholds and tone hints; `enabled: false` in it turns them off."""
    language: str = "en"
    route_threshold: float = Field(default=0.75, ge=0.0, le=1.0)
    clarify_threshold: float = Field(default=0.45, ge=0.0, le=1.0)
    max_unclear_turns: int = Field(default=2, ge=0)
    """After this many clarifications in a row the menu is shown."""
    max_unfit_answers: int = Field(default=2, ge=0)
    """A workflow question whose slot declares a pattern is asked again at most this many
    times in a row for a message nothing of which could fit it; then the message is delivered
    and the workflow's own attempts take over (0 turns the guard off)."""
    # Greetings, stop with a want, refusal stops, go back, choice beside a
    # request and pressed labels read as messages always apply; they are not settings.
    placement: PlacementSettings = PlacementSettings()
    lines: LinesSettings = LinesSettings()
    covers: CoversSettings = CoversSettings()
    speaking: SpeakingSettings = SpeakingSettings()
    reading_examples_per_intent: int = Field(default=30, ge=0)
    """The most declared examples of one intent the reading model is shown."""
    reading_examples_total: int = Field(default=600, ge=0)
    """The most examples of all intents together; above it every intent is cut to the same
    number, and it is logged (`reading_input.examples_trimmed`)."""
    emergency_graph: str = "emergency@1"
    handoff_graph: str = "handoff@1"
    voice_handoff_graph: str | None = Field(default=None, pattern=GRAPH_REF.pattern)
    """Pinned voice support graph for explicit requests for a person."""
    voice_handoff_routes: dict[str, str] = Field(default_factory=dict)
    """Intent to route value for the voice support graph's optional start input."""
    lease_ttl_s: float = Field(default=120.0, gt=0)
    """Conversation lease; covers a turn's model calls and walks."""
    coalesce_window_s: float = Field(default=1.5, ge=0)
    """Free-text turns arriving this close together are handled as one."""
    phrase_with_model: bool = True
    """`LLM_PHRASED` responses are phrased by the reasoning tier (else their fallback)."""
    delivery_retry_s: float = Field(default=5.0, gt=0)
    delivery_max_attempts: int = Field(default=5, ge=1)
    repeat_window_s: float = Field(default=86_400.0, gt=0)
    """An objective finished this recently (or still open) counts as a repeat."""
    typed_consent: Literal["reading", "verified", "form_only"] = "verified"
    """How a typed yes to a confirmation that gates a write is taken:
    `reading` (the reading's yes), `verified` (plus one narrow model check),
    `form_only` (only a button, the option number or the exact label). The default was
    a deployment's to change."""
    confirmation_idle_s: float = Field(default=3_600.0, gt=0)
    """An account confirmation lapses after this long between two customer
    messages."""
    chat_mock_url: str = "http://127.0.0.1:8081"
    """Dev only: the mock backend whose `/_control/scenario` `rengine chat --fixture` loads."""


class WebSettings(BaseModel):
    """The `web` channel on `engine-api` (the web demo): the chat page and its API.

    Dev only: the page is served from a local directory and CORS is off unless origins are
    listed. Paths are relative to the working directory (the repository root locally)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    static_dir: str | None = "playground/web"
    """Directory served at `/chat/` (`index.html`); None or a missing directory serves none."""
    cors_origins: list[str] = Field(default_factory=list)
    """Origins allowed to call `engine-api` from a browser (empty: CORS off)."""
    feed_limit: int = Field(default=200, ge=1, le=1000)
    """Most recent turns a `GET /v1/chat/messages` read looks at."""


class KafkaSettings(BaseModel):
    """The Kafka channel: customer messages arrive on `inbound_topic`, replies leave on
    `outbound_topic` (`rengine kafka run`, off unless `enabled`)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    enabled: bool = False
    bootstrap_servers: str = "localhost:9092"
    inbound_topic: str = "turn.inbound"
    outbound_topic: str = "turn.outbound"
    group_id: str = "workflow-engine.turns"
    security_protocol: Literal["PLAINTEXT", "SSL", "SASL_PLAINTEXT", "SASL_SSL"] = "PLAINTEXT"
    sasl_mechanism: str | None = None
    sasl_username: str | None = None
    sasl_password: SecretStr | None = Field(default=None, repr=False)
    channel_map: dict[str, str] = Field(
        default_factory=lambda: {"WHATSAPP": "whatsapp", "VOICE": "voice", "WEB": "webchat"}
    )
    """Platform channel (the upstream's `channel`) -> the engine channel name; platforms not
    listed are skipped."""
    poll_timeout_s: float = Field(default=1.0, gt=0)
    fetch_max_records: int = Field(default=100, ge=1)
    delivery_poll_s: float = Field(default=0.5, gt=0)
    retry_backoff_max_s: float = Field(default=30.0, gt=0)
    max_attempts: int = Field(default=5, ge=1)
    """Attempts at a record failing with a transient error before it is dead-lettered."""
    dead_letter_topic: str | None = None
    """Where records the engine gives up on are published (None: logged and skipped only)."""

    @field_validator("channel_map")
    @classmethod
    def valid_channel_map(cls, value: dict[str, str]) -> dict[str, str]:
        for channel in value:
            ContactChannel(channel)
        return value


class BuilderSettings(BaseModel):
    """Stored graphs and the graph builder.

    Every process loads its graphs from the database and reloads them when told (Postgres
    `LISTEN/NOTIFY`, channel `engine_graphs`) or every `reload_poll_s` as a safety net.
    `enabled`, `scenario_checker`, `check_lease_s`, `check_poll_s` and `check_max_attempts`
    serve the builder API and its scenario checks; the `preview_*` fields its
    preview sessions."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    teams_file: str = "config/teams.yaml"
    """Hand-off teams the builder offers (`GET /v1/builder/catalog/teams`); relative to the
    working directory. A missing file means no teams."""
    enabled: bool = False
    """Mount the `/v1/builder` API in `engine-api` (local only, no auth)."""
    bind_host: str = "127.0.0.1"
    """The host `engine-api` is served on: keep it equal to `uvicorn --host` (the Procfile
    binds 127.0.0.1). The app factory cannot read uvicorn's flag, so with `enabled` startup
    refuses (`BuilderNotLocal`) unless this is a loopback address (127.0.0.0/8, ::1,
    localhost); every builder request must also come from a loopback peer."""
    cors_origins: list[str] = Field(default_factory=list)
    """Origins allowed to call `/v1/builder` from a browser (empty: no CORS there, whatever
    `RE_WEB__CORS_ORIGINS` allows elsewhere). Loopback origins only
    (`http(s)://127.0.0.1|localhost|[::1][:port]`); `*` and `null` are refused."""
    allowed_hosts: list[str] = Field(default_factory=list)
    """Extra `Host` header names a builder request may carry, besides 127.0.0.1, localhost
    and ::1 (a DNS-rebinding page sends its own domain). Loopback names only."""
    max_body_bytes: int = Field(default=2 * 1024 * 1024, ge=1024)
    """Largest request body `/v1/builder` reads; larger is 413."""
    trusted_proxy: str | None = None
    """The one reverse proxy trusted to name the original client: an IP or a
    small CIDR (at most 256 addresses) that is not globally routable, e.g. the builder UI's
    nginx in the docker compose stack. Its requests are judged on the client it names in
    `X-Builder-Peer` (loopback or `trusted_proxy_clients`) instead of its own address, and
    `bind_host` may then be a private IP (not `0.0.0.0`) that proxy reaches. Unset (the
    default): no proxy is trusted and `X-Builder-Peer` is refused like any forwarding header."""
    trusted_proxy_clients: list[str] = Field(default_factory=list)
    """Original clients the trusted proxy may name besides loopback IPs: IP literals, not
    globally routable, e.g. the Docker network gateway that a browser's connections to a
    port published on 127.0.0.1 arrive from. Needs `trusted_proxy`."""
    reload_poll_s: float = Field(default=30.0, gt=0)
    """How often a process reloads stored graphs without a notification."""
    scenario_checker: str | None = None
    fixture_synthesizer: str | None = None
    generation_use_model: bool = False
    """`module:function` returning the `ScenarioChecker` publish gate."""
    check_lease_s: float = Field(default=900.0, gt=0)
    """Lease of a worker running one scenario check."""
    check_poll_s: float = Field(default=5.0, gt=0)
    """How often `engine-worker` looks for pending scenario checks."""
    check_max_attempts: int = Field(default=3, ge=1)
    """Claims of one check before a worker that keeps dying on it gives up: the run is then
    finished ERROR ("attempts exhausted")."""
    preview_worlds: str | None = None
    """`module:function` returning the `PreviewWorlds` adapter that builds one isolated world
    per preview session (e.g. `simulator.preview:create`); unset, previews are off.
    No setting gives a world a live connector."""
    connected_test_worlds: str | None = None
    """Separate opt-in `module:function` adapter for explicit connected test chats. Unset: connected
    tests are refused. Ordinary previews/checks remain mock-only."""
    preview_ttl_s: float = Field(default=1800.0, gt=0)
    """Idle time after which the sweep ends a preview."""
    preview_max_sessions: int = Field(default=4, ge=1)
    """Open previews per `engine-api` process; one more is refused `PREVIEW_LIMIT`."""
    preview_max_turns: int = Field(default=200, ge=1)
    """Inbound turns per preview; one more is refused `PREVIEW_LIMIT`."""
    preview_sweep_s: float = Field(default=60.0, gt=0)
    """How often `engine-api` looks for expired previews."""
    transcript_retention_days: int = Field(default=30, ge=1)
    """Days a saved test chat transcript is kept after the chat ended; the preview
    sweep deletes older ones."""

    @field_validator("cors_origins")
    @classmethod
    def _loopback_origins(cls, origins: list[str]) -> list[str]:
        for origin in origins:
            if not _LOOPBACK_ORIGIN.fullmatch(origin):
                raise ValueError(
                    f"builder CORS origin {origin!r} is not a loopback origin "
                    "(http(s)://127.0.0.1, localhost or [::1], optional port): the builder "
                    "API has no auth"
                )
        return origins

    @field_validator("allowed_hosts")
    @classmethod
    def _loopback_hosts(cls, hosts: list[str]) -> list[str]:
        for host in hosts:
            if not _is_loopback_name(host):
                raise ValueError(f"builder allowed host {host!r} is not a loopback name")
        return hosts

    @field_validator("trusted_proxy")
    @classmethod
    def _narrow_private_proxy(cls, proxy: str | None) -> str | None:
        if proxy is None:
            return None
        try:
            network = ipaddress.ip_network(proxy.strip().strip("[]"))
        except ValueError as error:
            raise ValueError(
                f"builder trusted proxy {proxy!r} is not an IP or CIDR (names are never trusted)"
            ) from error
        if network.num_addresses > _MAX_TRUSTED_PROXY_ADDRESSES or not _is_private(network):
            raise ValueError(
                f"builder trusted proxy {proxy!r} must be a private IP or CIDR of at most "
                f"{_MAX_TRUSTED_PROXY_ADDRESSES} addresses: the builder API has no auth"
            )
        return str(network)

    @field_validator("trusted_proxy_clients")
    @classmethod
    def _private_clients(cls, clients: list[str]) -> list[str]:
        for client in clients:
            try:
                address = ipaddress.ip_address(client.strip().strip("[]"))
            except ValueError as error:
                raise ValueError(
                    f"builder trusted proxy client {client!r} is not an IP literal"
                ) from error
            if not _is_private(address):
                raise ValueError(
                    f"builder trusted proxy client {client!r} is not a private address"
                )
        return clients

    @model_validator(mode="after")
    def _clients_need_a_proxy(self) -> "BuilderSettings":
        if self.trusted_proxy_clients and self.trusted_proxy is None:
            raise ValueError("RE_BUILDER__TRUSTED_PROXY_CLIENTS needs RE_BUILDER__TRUSTED_PROXY")
        return self


PUBLISHED_SECRET_PREFIX = "dev-"
"""Every `RE_SECRET_*` value published in this repository starts with this; it protects nothing."""

_MAX_TRUSTED_PROXY_ADDRESSES = 256


def _is_private(
    value: ipaddress.IPv4Address
    | ipaddress.IPv6Address
    | ipaddress.IPv4Network
    | ipaddress.IPv6Network,
) -> bool:
    """Not globally routable, and not an unspecified or multicast address (`0.0.0.0/0` and
    `::/0` are global, so they fail too)."""
    return not (value.is_global or value.is_unspecified or value.is_multicast)


_LOOPBACK_ORIGIN = re.compile(r"https?://(127\.0\.0\.1|localhost|\[::1\])(:[0-9]{1,5})?")


def _is_loopback_name(host: str) -> bool:
    text = host.strip().lower()
    if text in ("localhost", "localhost.localdomain") or text.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(text.strip("[]")).is_loopback
    except ValueError:
        return False


class TracingSettings(BaseModel):
    """Langfuse tracing. Off unless `enabled` and both keys are set; a missing key
    turns tracing off with a warning rather than failing startup. `host` is vendor-agnostic:
    Langfuse Cloud (EU) or a self-hosted URL."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    enabled: bool = False
    host: str = "https://cloud.langfuse.com"
    public_key: SecretStr | None = None
    secret_key: SecretStr | None = None
    sample_rate: float = Field(default=1.0, ge=0.0, le=1.0)
    """Fraction of traces sent (1.0 = all)."""
    capture_content: bool = True
    """Send prompts, replies and customer message text. Off: spans carry structure only."""
    mask_identifiers: bool = True
    """Mask emails, phone numbers and long digit runs in sent text and metadata; hash the
    user id."""
    user_hash_salt: SecretStr = SecretStr("")
    """Secret key of the user id hash. Empty with masking on: startup logs a warning, as the
    hash of a phone number can then be reversed by trying every number."""
    environment: str | None = None
    release: str | None = None

    @property
    def active(self) -> bool:
        return bool(
            self.enabled
            and self.public_key is not None
            and self.public_key.get_secret_value()
            and self.secret_key is not None
            and self.secret_key.get_secret_value()
        )


class Settings(BaseSettings):
    """One settings object, nested per module; built once and passed via the container."""

    model_config = SettingsConfigDict(
        env_prefix="RE_",
        env_nested_delimiter="__",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    db: DatabaseSettings = DatabaseSettings()
    logging: LoggingSettings = LoggingSettings()
    models: ModelSettings = ModelSettings()
    runtime: RuntimeSettings = RuntimeSettings()
    tools: ToolSettings = ToolSettings()
    events: EventSettings = EventSettings()
    conversation: ConversationSettings = ConversationSettings()
    web: WebSettings = WebSettings()
    kafka: KafkaSettings = KafkaSettings()
    builder: BuilderSettings = BuilderSettings()
    tracing: TracingSettings = TracingSettings()

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        vendor_keys = _VendorKeySource(settings_cls, env=env_settings, dotenv=dotenv_settings)
        secrets = _SecretVariablesSource(settings_cls, env=env_settings, dotenv=dotenv_settings)
        # Precedence: explicit init > RE_* env > .env > unprefixed vendor keys > secrets dir.
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            vendor_keys,
            secrets,
            file_secret_settings,
        )


class _VendorKeySource(PydanticBaseSettingsSource):
    """Maps unprefixed vendor variables (from the environment or `.env`) into nested settings."""

    _MAPPING: tuple[tuple[str, str, str], ...] = (("google_api_key", "models", "google_api_key"),)

    def __init__(
        self,
        settings_cls: type[BaseSettings],
        *,
        env: PydanticBaseSettingsSource,
        dotenv: PydanticBaseSettingsSource,
    ) -> None:
        super().__init__(settings_cls)
        self._env = env
        self._dotenv = dotenv

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        return None, field_name, False

    def __call__(self) -> dict[str, Any]:
        values: dict[str, Any] = {}
        for variable, section, field in self._MAPPING:
            value = self._lookup(variable)
            if value:
                values.setdefault(section, {})[field] = value
        return values

    def _lookup(self, variable: str) -> str | None:
        for source in (self._env, self._dotenv):
            # DotEnvSettingsSource subclasses EnvSettingsSource; both expose `env_vars`.
            if isinstance(source, EnvSettingsSource):
                value = source.env_vars.get(variable)
                if value:
                    return value
        return None


class _SecretVariablesSource(PydanticBaseSettingsSource):
    """Collects every `RE_SECRET_*` variable (environment first, then `.env`) into
    `events.secrets`, so event sources can name their secret without an engine field per
    source."""

    PREFIX = "re_secret_"

    def __init__(
        self,
        settings_cls: type[BaseSettings],
        *,
        env: PydanticBaseSettingsSource,
        dotenv: PydanticBaseSettingsSource,
    ) -> None:
        super().__init__(settings_cls)
        self._sources = (env, dotenv)

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        return None, field_name, False

    def __call__(self) -> dict[str, Any]:
        found: dict[str, str] = {}
        for source in self._sources:
            if not isinstance(source, EnvSettingsSource):
                continue
            for name, value in source.env_vars.items():
                if name.lower().startswith(self.PREFIX) and value:
                    found.setdefault(name.upper(), value)
        return {"events": {"secrets": found}} if found else {}
