"""Which scenarios reach a model (real Gemini only).

Every paid call passes the container's `ModelCallRecorder`; the harness wraps the engine's
own recorder (the `model_call` audit rows) to count them per scenario. A call attempted
without `GOOGLE_API_KEY` raises `ModelNotConfigured` before any record exists; the driver
reports that as `blocked`. A scenario whose turns all bind in Layer 1 and whose graph phrases
nothing with a model shows zero calls and runs without the key.
"""

from dataclasses import dataclass, field

from engine.models.audit import ModelCallRecord, ModelCallRecorder, NoOpModelCallRecorder


@dataclass
class ModelUse:
    """Model use of one scenario, over all its runs."""

    calls: int = 0
    blocked: bool = False
    """A model call was needed but `GOOGLE_API_KEY` is not set."""

    @property
    def needs_model(self) -> bool:
        return self.calls > 0 or self.blocked


@dataclass
class CountingModelRecorder:
    """Counts records into `use`, then hands each to `inner` (the engine's audit recorder,
    set once the container exists)."""

    use: ModelUse
    inner: ModelCallRecorder = field(default_factory=NoOpModelCallRecorder)

    async def record(self, record: ModelCallRecord) -> None:
        self.use.calls += 1
        await self.inner.record(record)
