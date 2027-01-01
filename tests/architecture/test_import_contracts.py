"""The `.importlinter` contracts catch real violations.

A copy of the engine package with deliberately bad modules is put first on PYTHONPATH and
the repository's own contracts are run against it. The bad modules exist only in tmp, so the
normal `make imports` run never sees them.
"""

import shutil
import subprocess
import sys
from pathlib import Path

from tests.conftest import REPO_ROOT

ENGINE_SRC = REPO_ROOT / "engine" / "src" / "engine"

BAD_MODULES = {
    "engine/domain/_probe_io.py": "import sqlalchemy\n",
    "engine/domain/_probe_adapter.py": "from engine.persistence.postgres import db\n",
    "engine/runtime/_probe_impl.py": "from engine.persistence.memory import uow\n",
    "engine/nodes/_probe_storage.py": "import engine.persistence.ports.uow\n",
    "engine/tools/_probe_vendor.py": "import google.genai\n",
    "engine/channels/_probe_kafka.py": "import aiokafka\n",
    "engine/models/adk_agent_runner.py": "from google import genai\n",
    "engine/conversation/_probe_tenant.py": "import connectors_gpucloud\n",
    "engine/runtime/_probe_sql.py": "import sqlalchemy\n",
    "engine/application/_probe_upward.py": "import engine.entrypoints\n",
    "engine/persistence/ports/_probe_settings.py": "import engine.settings\n",
    "engine/domain/_probe_http.py": "import httpx\n",
    "engine/conversation/_probe_langfuse.py": "import langfuse\n",
    "engine/models/_probe_otel.py": "import opentelemetry\n",
}


def run_lint_imports(src_root: Path) -> subprocess.CompletedProcess[str]:
    lint_imports = Path(sys.executable).with_name("lint-imports")
    return subprocess.run(
        [str(lint_imports), "--config", str(REPO_ROOT / ".importlinter"), "--no-cache"],
        cwd=REPO_ROOT,
        env={"PYTHONPATH": str(src_root), "PATH": str(lint_imports.parent)},
        capture_output=True,
        text=True,
        check=False,
    )


def test_contracts_break_on_deliberately_bad_imports(tmp_path: Path) -> None:
    src_root = tmp_path / "src"
    shutil.copytree(ENGINE_SRC, src_root / "engine", ignore=shutil.ignore_patterns("__pycache__"))
    for relative, source in BAD_MODULES.items():
        (src_root / relative).write_text(source)
    # A stand-in `google.genai` (namespace package `google`) so the vendor contract can fire.
    (src_root / "google" / "genai").mkdir(parents=True)
    (src_root / "google" / "genai" / "__init__.py").write_text("")
    for stand_in in ("langfuse", "opentelemetry"):
        (src_root / stand_in).mkdir()
        (src_root / stand_in / "__init__.py").write_text("")
    (src_root / "httpx").mkdir()
    (src_root / "httpx" / "__init__.py").write_text("")

    result = run_lint_imports(src_root)
    output = " ".join(result.stdout.split())

    assert result.returncode != 0, output
    for contract in (
        "Engine layers point inward (entrypoints -> application -> domain; only bootstrap wires) BROKEN",
        "Persistence ports import only the domain BROKEN",
        "Only engine.persistence.postgres imports sqlalchemy / psycopg / alembic (migrations/ is an Alembic script dir, not a package) BROKEN",
        "Domain is pure: no I/O, vendors, adapters, settings, or logging BROKEN",
        "Only engine.bootstrap picks persistence implementations BROKEN",
        "Vendor isolation: google.* only in the two model adapters BROKEN",
        "Vendor isolation: google.genai only in engine.models.genai_client BROKEN",
        "Vendor isolation: aiokafka only in engine.channels.kafka.aiokafka_broker BROKEN",
        "Vendor isolation: langfuse / opentelemetry only in the Langfuse tracing adapter BROKEN",
        "Node executors never touch storage BROKEN",
        "Engine and builtin connectors never import tenant code, mocks, or the simulator BROKEN",
    ):
        assert contract in output, output
    assert "engine.domain._probe_io -> sqlalchemy" in output
    assert "engine.domain._probe_http -> httpx" in output
    assert "engine.runtime._probe_sql -> sqlalchemy" in output
    assert "engine.models.adk_agent_runner -> google.genai" in output
    assert "engine.conversation._probe_langfuse -> langfuse" in output
    assert "engine.models._probe_otel -> opentelemetry" in output
    assert "Vendor isolation: google.adk only in engine.models.adk_agent_runner KEPT" in output


def test_contracts_are_kept_on_the_real_tree() -> None:
    result = run_lint_imports(REPO_ROOT / "engine" / "src")

    assert result.returncode == 0, result.stdout
