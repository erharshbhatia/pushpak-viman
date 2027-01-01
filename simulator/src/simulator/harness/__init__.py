"""The in-process simulation harness: engine container + the tenant's mock + one frozen clock,
implementing `SimulationDriver` and `SimulationProbe`. Entry: `open_harness(HarnessConfig)`."""

from simulator.harness.config import HarnessConfig
from simulator.harness.models import ModelUse
from simulator.harness.session import Harness, open_harness

__all__ = ["Harness", "HarnessConfig", "ModelUse", "open_harness"]
