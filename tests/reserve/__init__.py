"""A small, invented tenant for tests: renewing reserved GPU capacity.

It has what the engine's tests need from a business and nothing else: a connector (reads,
writes, a write with a callback, one operation whose contract is only assumed), its graph
extension hook, an in-process backend that signs webhooks, a `TenantProvider` for the
simulator, and a fixture synthesizer. The graphs in `tests/fixtures/demo_graphs` use it.
"""
