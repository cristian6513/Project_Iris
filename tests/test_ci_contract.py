import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
NIGHTLY = ROOT / ".github" / "workflows" / "windows-nightly.yml"


def _workflow() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def test_ci_uses_read_only_pinned_actions_without_secrets() -> None:
    workflow = _workflow()

    assert "permissions:\n  contents: read" in workflow
    assert "persist-credentials: false" in workflow
    assert "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1" in workflow
    assert "astral-sh/setup-uv@c771a70e6277c0a99b617c7a806ffedaca235ff9" in workflow
    assert "actions/setup-node@820762786026740c76f36085b0efc47a31fe5020" in workflow
    assert "secrets." not in workflow
    assert "continue-on-error" not in workflow


def test_ci_runs_every_automated_release_gate() -> None:
    workflow = _workflow()

    expected_commands = (
        "uv sync --locked --extra dev",
        "uv run --no-sync pytest -q",
        "uv build",
        "uv run --no-sync python scripts/verify_distribution.py dist",
        "uv run --no-sync ruff check --select F core wizard",
        "node --test tests/js/*.test.mjs",
        "node --test apps/*/tests/*.test.mjs",
        "node scripts/build_app_catalog.mjs --check",
        "npm --prefix companion ci",
        "npm --prefix companion run build",
        "cargo test --locked --manifest-path companion/src-tauri/Cargo.toml",
    )
    for command in expected_commands:
        assert command in workflow


def test_ci_covers_primary_runtime_and_portability_floor() -> None:
    workflow = _workflow()

    assert "os: windows-latest\n            python-version: \"3.11\"" in workflow
    assert "os: ubuntu-latest\n            python-version: \"3.13\"" in workflow
    assert (ROOT / ".node-version").read_text(encoding="utf-8").strip() == "22"
    rust_toolchain = (ROOT / "rust-toolchain.toml").read_text(encoding="utf-8")
    assert 'channel = "1.97.1"' in rust_toolchain


def test_ci_has_manual_and_change_driven_entry_points() -> None:
    workflow = _workflow()

    assert "push:" in workflow
    assert "pull_request:" in workflow
    assert "workflow_dispatch:" in workflow
    # QA23 and QA25 lived only on the 0.9.4 branch and never ran CI (2026-11-17).
    # Version branches and release tags must trigger it, so each candidate has a
    # result for the commit it ships.
    push = workflow[workflow.index("push:"):workflow.index("pull_request:")]
    assert '- "[0-9]+.[0-9]+.[0-9]+"' in push
    assert '- "v[0-9]+.[0-9]+.[0-9]+*"' in push
    assert workflow.count("timeout-minutes:") == 3


def test_the_nightly_job_only_reads_and_every_action_is_pinned_by_commit() -> None:
    workflow = NIGHTLY.read_text(encoding="utf-8")

    assert "permissions:\n  contents: read" in workflow
    assert "secrets." not in workflow and "continue-on-error" not in workflow
    assert workflow.count("persist-credentials: false") == workflow.count("actions/checkout@")
    # The same reviewed commits as CI, never a tag that can move.
    for used in re.findall(r"uses: (\S+)", workflow):
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", used) and used in _workflow(), used
    triggers = workflow[workflow.index("\non:"):workflow.index("\npermissions:")]
    assert "schedule:" in triggers and "workflow_dispatch:" in triggers
    assert "push:" not in triggers and "pull_request:" not in triggers


def test_the_nightly_job_runs_what_ci_skips_and_a_skip_fails_it() -> None:
    workflow = NIGHTLY.read_text(encoding="utf-8")

    for name in ("tests/js/os_window_focus.test.mjs", "tests/js/pagina_iris_demo_browser.test.mjs",
                 "tests/js/pagina_iris_interactions.test.mjs", "tests/test_avatar_archives.py",
                 "tests/test_engine_contract.py", "tests/test_engine_skill_policy.py",
                 "tests/test_engine_skill_installs.py",
                 "tests/test_hermes_microphone_release.py",
                 "tests/test_google_worker.py", "tests/test_google_worker_review.py"):
        assert name in workflow and (ROOT / name).is_file(), name
    assert 'PERFT_COMPLETO: "1"' in workflow and "PERFT_COMPLETO" in (
        ROOT / "games/iris-chess/tests/test_chess.py").read_text(encoding="utf-8")
    assert workflow.count("was skipped: see its reason above") == 2
    # Side by side they starve each other on a machine without a graphics card (2026-12-30).
    assert "node --test --test-concurrency=1 " in workflow
    # Every browser test that needs Playwright is in the list.
    for test in (ROOT / "tests/js").glob("*.test.mjs"):
        if "IRIS_SITE_PLAYWRIGHT" in test.read_text(encoding="utf-8"):
            assert f"tests/js/{test.name}" in workflow, test.name


def test_the_nightly_playwright_is_locked_with_its_hashes() -> None:
    folder = ROOT / "tests" / "browser"
    package = json.loads((folder / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((folder / "package-lock.json").read_text(encoding="utf-8"))["packages"]

    assert lock[""]["dependencies"] == package["dependencies"]
    assert lock["node_modules/playwright"]["version"] == package["dependencies"]["playwright"]
    for name, item in lock.items():
        assert not name or (item["integrity"].startswith("sha512-")
                            and item["resolved"].startswith("https://registry.npmjs.org/")), name
