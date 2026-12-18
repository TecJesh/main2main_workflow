"""Pipeline step: Run pytest unit tests with retry/fix loop.

Handles OOM detection and automatic concurrency reduction on retries.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from TA_main2main_workflow.utils.config import TAConfig
from TA_main2main_workflow.utils.context import WorkflowContext
from TA_main2main_workflow.utils.logging import get_logger
from TA_main2main_workflow.utils.tracker import timed
from TA_main2main_workflow.utils import WORKSPACE_DIR
from TA_main2main_workflow.pipeline.build import build_triton, commit_fixes
from TA_main2main_workflow.pipeline.fix import ai_fix
from TA_main2main_workflow.pipeline.ta_patch import regen_ai_fixes

log = get_logger(__name__)

# Single-file pre-test to smoke-check before running the full suite.
# Must pass before any other tests are attempted.
_PRETEST_FILE = "third_party/ascend/unittest/pytest_ut/test_add.py"


def test_and_fix_loop(ctx: WorkflowContext, config: TAConfig) -> WorkflowContext:
    """Test + AI fix loop with OOM detection and reduced concurrency retry.

    Used in single-step mode.  After each test failure:
    1. Check for OOM → rerun with halved concurrency (up to 5 retries)
    2. If still failing: AI fix → rebuild TA → retest
    """
    if config.skip_e2e_test:
        log.info("SKIP_E2E_TEST=true — treating tests as passed")
        return ctx.copy_with(test_passed=True, pytest_passed=True)

    ascend_path = Path(ctx.triton_ascend_path)

    attempt = 0
    while attempt <= config.max_retries:
        ctx = ctx.copy_with(retry_count=attempt)

        # ── Pre-test: smoke check before every test run ──────────────
        ctx = _run_pretest_and_fix(ctx, config, ascend_path)
        if not ctx.test_passed:
            return ctx.copy_with(test_passed=False, pytest_passed=False)

        if attempt > 0:
            # ── OOM detection: check BEFORE AI fix ──────────────────
            if detect_oom_in_tests(ctx):
                log.warning("OOM detected in test output — reducing concurrency")
                oom_ctx = rerun_tests_reduced_concurrency(ascend_path, config)
                if oom_ctx is not None and oom_ctx.test_passed:
                    return ctx.copy_with(
                        test_passed=True,
                        pytest_passed=True,
                        test_fix_count=ctx.test_fix_count,
                    )

            log.header(f"Test Fix Attempt {attempt}/{config.max_retries}")
            ctx = ai_fix(ctx, config, attempt=attempt, mode="fix")
            # Fixes on patch-touched files must flow into the .patch
            # files before the rebuild (setup.py restores touched files
            # to HEAD before applying patches).
            ctx = regen_ai_fixes(ctx, config)

            # Rebuild TA after AI fix (old behavior: rebuild before retest)
            with timed("test-fix-rebuild"):
                ctx = build_triton(ctx, config, clean=False)
            if not ctx.build_passed:
                log.error("Rebuild after AI test fix failed")
                continue

        # Run tests
        with timed("test"):
            ctx = run_tests(ctx, config)

        if ctx.test_passed:
            # Commit AI test fixes with AI-authored message
            if attempt > 0:
                commit_fixes(ctx, config)
            return ctx.copy_with(
                test_passed=True,
                pytest_passed=True,
                test_fix_count=ctx.test_fix_count + (1 if attempt > 0 else 0),
            )

        log.info(f"Tests failed (attempt {attempt + 1}) — retrying")
        attempt += 1

    return ctx.copy_with(test_passed=False, pytest_passed=False)


# ═══════════════════════════════════════════════════════════════════════════
# Internal
# ═══════════════════════════════════════════════════════════════════════════


def _run_pretest_and_fix(
    ctx: WorkflowContext,
    config: TAConfig,
    ascend_path: Path,
) -> WorkflowContext:
    """Run a single-file pre-test with its own fix loop.

    Path defaults to ``third_party/ascend/unittest/pytest_ut/test_add.py``;
    ``TA_PRETEST_FILE`` overrides it and an empty value disables the
    pre-test.  Must pass before the full test suite runs.  Uses the same
    OOM detection → AI fix → rebuild pattern as the main loop.
    """
    pretest_file = getattr(config, "pretest_file", _PRETEST_FILE)
    if not pretest_file:
        log.info("TA_PRETEST_FILE is empty — skipping pre-test")
        return ctx.copy_with(test_passed=True)
    pretest_path = ascend_path / pretest_file
    if not pretest_path.exists():
        log.warning(f"Pre-test file not found: {pretest_file} — skipping")
        return ctx.copy_with(test_passed=True)

    # Preserve errors from the previous outer test attempt: when this is a
    # retry, the pre-test passes first and ai_fix must still see the failed
    # main-suite logs from the previous iteration.
    incoming_errors = list(ctx.fix_errors)

    log.section("Pre-Test (smoke check)")
    for pretest_attempt in range(config.max_retries + 1):
        if pretest_attempt > 0:
            if detect_oom_in_tests(ctx):
                log.warning("OOM in pre-test — reducing concurrency")
                oom_ctx = rerun_tests_reduced_concurrency(ascend_path, config)
                if oom_ctx is not None and oom_ctx.test_passed:
                    log.status(True, "Pre-test passed (OOM rerun)")
                    return ctx.copy_with(test_passed=True, fix_errors=incoming_errors)

            log.header(f"Pre-Test Fix {pretest_attempt}/{config.max_retries}")
            ctx = ai_fix(ctx, config, attempt=pretest_attempt, mode="fix")
            ctx = regen_ai_fixes(ctx, config)
            with timed("pretest-fix-rebuild"):
                ctx = build_triton(ctx, config, clean=False)
            if not ctx.build_passed:
                continue

        with timed("pretest"):
            ctx = _run_pytest(
                ctx, config, [pretest_file], test_procs=1, label="pretest"
            )
        if ctx.test_passed:
            if pretest_attempt > 0:
                commit_fixes(ctx, config)
            log.status(True, "Pre-test passed")
            return ctx.copy_with(test_passed=True, fix_errors=incoming_errors)

        log.info(f"Pre-test failed (attempt {pretest_attempt + 1})")

    log.error(f"Pre-test failed after {config.max_retries} retries")
    return ctx.copy_with(test_passed=False)


def run_tests(
    ctx: WorkflowContext, config: TAConfig, python_exe: str = "", test_procs: int = 0
) -> WorkflowContext:
    """Execute tests sequentially.

    1. Default pytest UT (primary test dir) — always runs first
    2. Extra test dirs — each runs individually, one after another
    3. Additional shell commands (``TA_TEST_COMMANDS`` list) — each runs
       independently with its own log/result files
    4. Legacy single custom command (``TA_TEST_COMMAND``) — runs last

    Test results and error logs accumulate across all runs so AI fix
    steps can see the full failure picture.
    """
    test_dirs = list(config.test_dirs)
    custom_commands = list(getattr(config, "test_commands", []) or [])
    if not test_dirs and not config.test_command and not custom_commands:
        log.warning("No test directories or test command configured")
        return ctx.copy_with(
            test_passed=True,
            fix_errors=[],
            test_log_dir=str(WORKSPACE_DIR / "test-logs"),
        )

    primary = test_dirs[0] if test_dirs else None
    extras = test_dirs[1:] if len(test_dirs) > 1 else []

    all_passed = True
    all_errors: list[str] = []

    # ── Step 1: Default pytest UT ─────────────────────────────────────
    if primary:
        log.section("Default pytest UT")
        ctx = _run_pytest(
            ctx,
            config,
            [primary],
            python_exe=python_exe,
            test_procs=test_procs,
            label="primary",
        )
        all_passed = all_passed and ctx.test_passed
        if not ctx.test_passed:
            all_errors.extend(ctx.fix_errors)

    # ── Step 2: Extra test dirs — one by one ──────────────────────────
    for i, extra_dir in enumerate(extras):
        log.section(f"Extra Tests ({i + 1}/{len(extras)}): {extra_dir}")
        extra_ctx = _run_pytest(
            ctx,
            config,
            [extra_dir],
            python_exe=python_exe,
            test_procs=test_procs,
            label=f"extra-{i + 1}",
        )
        if not extra_ctx.test_passed:
            all_passed = False
            all_errors.extend(extra_ctx.fix_errors)

    # ── Step 3: Additional shell command list (TA_TEST_COMMANDS) ──────
    for i, cmd in enumerate(custom_commands):
        log.section(f"Custom Test Command {i + 1}/{len(custom_commands)}")
        cmd_ctx = _run_custom_test(
            ctx, config, command=cmd, label=f"cmd-{i + 1}"
        )
        if not cmd_ctx.test_passed:
            all_passed = False
            all_errors.extend(cmd_ctx.fix_errors)

    # ── Step 4: Legacy single custom test command ─────────────────────
    if config.test_command:
        log.section("Custom Test Command (TA_TEST_COMMAND)")
        custom_ctx = _run_custom_test(ctx, config)
        if not custom_ctx.test_passed:
            all_passed = False
            all_errors.extend(custom_ctx.fix_errors)

    # Merge: pass only if ALL suites pass; accumulate all error paths
    ctx = ctx.copy_with(
        test_passed=all_passed,
        fix_errors=all_errors,
        test_log_dir=str(WORKSPACE_DIR / "test-logs"),
    )

    if all_passed:
        log.status(True, "All test suites passed")
    else:
        log.error(f"Tests FAILED — {len(all_errors)} error log(s)")
    return ctx


def _run_custom_test(
    ctx: WorkflowContext,
    config: TAConfig,
    command: str = "",
    label: str = "custom",
) -> WorkflowContext:
    """Execute a user-supplied shell command and capture results.

    The command is run via ``bash -c`` in the ascend repo root (so it
    supports multi-line shell scripts, pipes, substitutions, ``&&`` etc.).
    stdout and stderr are captured to its own log file.  If the command
    contains ``--junitxml=...`` (one or more), those JUnit XML files are
    parsed for detailed pass/fail/counts; otherwise the exit code decides.

    The legacy single-command label ``custom`` keeps the historical names
    ``test-output.log`` / ``test-result-custom.json``; ``TA_TEST_COMMANDS``
    entries use ``test-cmd-<N>.log`` / ``test-result-cmd-<N>.json``.
    On failure the AI always receives the full output log, plus JUnit XML
    when present, plus the result JSON.
    """
    ascend_path = Path(ctx.triton_ascend_path)
    test_log_dir = WORKSPACE_DIR / "test-logs"
    test_log_dir.mkdir(parents=True, exist_ok=True)

    cmd = command or config.test_command
    if label == "custom":
        output_log = test_log_dir / "test-output.log"
    else:
        output_log = test_log_dir / f"test-{label}.log"
    result_file = test_log_dir / f"test-result-{label}.json"

    junit_xmls: list[Path] = []
    for m in re.finditer(
        r"--junitxml(?:\s*=\s*|\s+)(?:\"([^\"]+)\"|'([^']+)'|([^\s;&|]+))",
        cmd,
    ):
        junit_arg = m.group(1) or m.group(2) or m.group(3)
        junit_path = Path(junit_arg)
        if not junit_path.is_absolute():
            junit_path = ascend_path / junit_path
        if junit_path not in junit_xmls:
            junit_xmls.append(junit_path)
    for jx in junit_xmls:
        # Remove stale XML so a crash/timeout in this run cannot be
        # misread as the previous run's result.
        try:
            jx.unlink(missing_ok=True)
        except OSError:
            pass

    log.section(f"Run Tests (custom command: {label})")
    log.key_value("command", cmd)
    log.key_value("output log", str(output_log))

    _start = time.time()
    with open(output_log, "w", encoding="utf-8") as fh:
        fh.write(f"=== TA_TEST_COMMAND ({label}) ===\n{cmd}\n\n")
        fh.flush()
        try:
            proc = subprocess.Popen(
                ["bash", "-c", cmd],
                cwd=str(ascend_path),
                stdout=fh,
                stderr=subprocess.STDOUT,
            )
        except OSError as exc:
            fh.write(f"\n=== FAILED TO START: {exc} ===\n")
            rc = 127
        else:
            try:
                rc = proc.wait(timeout=7200)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    pass
                fh.write("\n=== TIMEOUT after 7200s ===\n")
                rc = -1
                log.warning(f"[{label}] Test command timed out after 7200s")

    elapsed = time.time() - _start
    log.info(f"[{label}] Test command finished in {elapsed:.0f}s, exit={rc}")

    # Parse all JUnit XMLs that exist after the run
    pf = pe = tp = 0
    existing_junit: list[Path] = []
    for jx in junit_xmls:
        if not jx.exists():
            continue
        existing_junit.append(jx)
        try:
            tree = ET.parse(str(jx))
            root = tree.getroot()
            suites = (
                [root] if root.tag != "testsuites" else root.findall("testsuite")
            )
            for s in suites:
                tp += int(s.get("tests", 0))
                pf += int(s.get("failures", 0))
                pe += int(s.get("errors", 0))
        except Exception:
            log.warning(f"[{label}] Could not parse JUnit XML: {jx}")

    passed = rc == 0 and pf == 0 and pe == 0

    first_junit = existing_junit[0] if existing_junit else None
    summary = {
        "label": label,
        "exit_code": rc,
        "passed": passed,
        "test_log": str(first_junit if first_junit else output_log),
        "output_log": str(output_log),
        "junit_xml": str(first_junit) if first_junit else None,
        "junit_xmls": [str(jx) for jx in existing_junit],
        "test_command": cmd,
        "passed_count": tp,
        "failed_count": pf,
        "error_count": pe,
    }
    result_file.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    if not passed:
        log.error(
            f"[{label}] Tests FAILED (exit={rc}, {pf} failed, {pe} errors)"
        )
        err_paths = [str(output_log)]
        err_paths.extend(str(jx) for jx in existing_junit)
        err_paths.append(str(result_file))
        return ctx.copy_with(
            test_passed=False,
            fix_errors=err_paths,
            test_log_dir=str(test_log_dir),
        )
    log.status(
        True,
        f"[{label}] All tests passed ({tp} passed)"
        if tp
        else f"[{label}] Tests passed (exit 0)",
    )
    return ctx.copy_with(
        test_passed=True, fix_errors=[], test_log_dir=str(test_log_dir)
    )


# ---------------------------------------------------------------------------
# Default pytest runner (used when TA_TEST_COMMAND is not set)
# ---------------------------------------------------------------------------


def _run_pytest(
    ctx: WorkflowContext,
    config: TAConfig,
    test_dirs: list[str],
    python_exe: str = "",
    test_procs: int = 0,
    label: str = "pytest",
) -> WorkflowContext:
    """Execute pytest for the given *test_dirs* in a single invocation.

    Each call with a unique *label* writes to a separate JUnit XML file
    (``pytest-junit-{label}.xml``) and full stdout/stderr log
    (``pytest-{label}.log``) so results from different test suites don't
    clobber each other and the AI always has the raw failure output.
    Configured targets may be directories, files, or pytest node IDs
    (``path/to/test_x.py::test_name``).  Missing configured targets fail
    the suite instead of silently passing.
    """
    ascend_path = Path(ctx.triton_ascend_path)
    test_log_dir = WORKSPACE_DIR / "test-logs"
    test_log_dir.mkdir(parents=True, exist_ok=True)

    python_exe = python_exe or config.python_exe or os.getenv("PYTHON", "python3.10")
    procs = test_procs or config.test_procs

    junit_xml = test_log_dir / f"pytest-junit-{label}.xml"
    pytest_log = test_log_dir / f"pytest-{label}.log"
    result_file = test_log_dir / f"test-result-{label}.json"

    # Remove stale JUnit XML first: if pytest times out/crashes before
    # writing a new file, an old zero-failure XML must not mark a failed
    # run as passed.
    try:
        junit_xml.unlink(missing_ok=True)
    except OSError:
        pass

    # Resolve configured targets; support file paths and node IDs.
    test_targets: list[str] = []
    missing: list[str] = []
    for spec in test_dirs:
        raw_path, sep, node = spec.partition("::")
        p = (ascend_path / raw_path).resolve()
        if p.exists():
            test_targets.append(str(p) if not sep else f"{p}::{node}")
        else:
            log.warning(f"Test path not found: {p}")
            missing.append(spec)

    def _fail_missing() -> WorkflowContext:
        msg = f"Configured test target(s) not found: {', '.join(missing)}"
        log.error(f"[{label}] {msg}")
        pytest_log.write_text(
            f"=== {label} pytest ===\n{msg}\n", encoding="utf-8"
        )
        summary = {
            "label": label,
            "exit_code": 2,
            "passed": False,
            "test_log": str(pytest_log),
            "pytest_log": str(pytest_log),
            "junit_xml": None,
            "test_dirs": test_dirs,
            "missing_test_targets": missing,
            "passed_count": 0,
            "failed_count": 0,
            "error_count": 1,
        }
        result_file.write_text(
            json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return ctx.copy_with(
            test_passed=False,
            fix_errors=[str(pytest_log), str(result_file)],
            test_log_dir=str(test_log_dir),
        )

    if missing:
        return _fail_missing()

    pytest_bin = shutil.which("pytest")
    cmd = [pytest_bin] if pytest_bin else [python_exe, "-m", "pytest"]
    cmd += test_targets
    cmd += ["-n", str(procs), f"--junitxml={junit_xml}"]
    if config.skip_test_keywords:
        k_expr = " and ".join(f"not {kw}" for kw in config.skip_test_keywords)
        cmd += ["-k", k_expr]
        log.key_value(f"[{label}] pytest -k", k_expr)

    log.key_value(f"[{label}] test dirs", ", ".join(test_dirs))
    log.key_value(f"[{label}] pytest log", str(pytest_log))
    log.info(f"[{label}] cmd: {' '.join(cmd)}")
    _start = time.time()
    rc = -1
    with open(pytest_log, "w", encoding="utf-8") as fh:
        fh.write(f"=== {label} pytest ===\n{' '.join(cmd)}\n\n")
        fh.flush()
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(ascend_path),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
        except OSError as exc:
            fh.write(f"\n=== FAILED TO START: {exc} ===\n")
            fh.flush()
            rc = 127
            log.error(f"[{label}] could not start pytest: {exc}")
        else:
            # Tee output to the log file and preserve the original
            # streaming console behavior.
            def _drain() -> None:
                assert proc.stdout is not None
                for line in proc.stdout:
                    fh.write(line)
                    fh.flush()
                    sys.stdout.write(line)
                    sys.stdout.flush()

            reader = threading.Thread(target=_drain, daemon=True)
            reader.start()
            timed_out = False
            try:
                rc = proc.wait(timeout=3000)
            except subprocess.TimeoutExpired:
                timed_out = True
                proc.kill()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    pass
                rc = -1
                log.warning(f"[{label}] pytest timed out after 3000s")
            reader.join(timeout=10)
            if proc.stdout is not None:
                proc.stdout.close()
            if timed_out:
                fh.write("\n=== TIMEOUT after 3000s ===\n")
                fh.flush()

    elapsed = time.time() - _start
    log.info(f"[{label}] pytest finished in {elapsed:.0f}s, returncode={rc}")

    pf = pe = tp = 0
    if junit_xml.exists():
        try:
            tree = ET.parse(junit_xml)
            root = tree.getroot()
            suites = [root] if root.tag != "testsuites" else root.findall("testsuite")
            for s in suites:
                tp += int(s.get("tests", 0))
                pf += int(s.get("failures", 0))
                pe += int(s.get("errors", 0))
        except Exception as exc:
            log.warning(f"[{label}] Could not parse JUnit XML: {exc}")

    # rc must be zero too: collection/usage errors, no-tests-collected
    # (exit 5), timeouts, or crashes are failures even when JUnit counts 0.
    passed = rc == 0 and pf == 0 and pe == 0

    # Write per-suite result file (unique name so they don't clobber)
    summary = {
        "label": label,
        "exit_code": rc,
        "passed": passed,
        "test_log": str(junit_xml if junit_xml.exists() else pytest_log),
        "pytest_log": str(pytest_log),
        "junit_xml": str(junit_xml) if junit_xml.exists() else None,
        "test_dirs": test_targets,
        "passed_count": tp,
        "failed_count": pf,
        "error_count": pe,
    }
    result_file.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    if not passed:
        log.error(
            f"[{label}] Tests FAILED (exit={rc}, {pf} failed, {pe} errors)"
        )
        err_paths = [str(pytest_log)]
        if junit_xml.exists():
            err_paths.append(str(junit_xml))
        err_paths.append(str(result_file))
        return ctx.copy_with(
            test_passed=False,
            fix_errors=err_paths,
            test_log_dir=str(test_log_dir),
        )
    log.status(True, f"[{label}] All tests passed ({tp} passed)")
    return ctx.copy_with(
        test_passed=True, fix_errors=[], test_log_dir=str(test_log_dir)
    )

def detect_oom_in_tests(ctx: WorkflowContext) -> bool:
    """Check test output for Out-Of-Memory indicators.

    Only the JUnit files written by THIS workflow's pytest suites are
    scanned (primary / pretest / extra-N).  Other suites share the
    test-logs dir — external operator repos (e.g.
    pytest-junit-external-flash-linear-attention.xml) and unrelated
    runners must NOT influence the UT OOM decision.
    """
    test_log_dir = Path(ctx.test_log_dir) if ctx.test_log_dir else None
    if not test_log_dir or not test_log_dir.exists():
        return False

    oom_keywords = [
        "OutOfMemoryError",
        "out of memory",
        "MemoryError",
        "Cannot allocate memory",
        "OOM",
        "Killed",
        "Exit code 137",
        "exit code 137",
        "CUDA error",
        "cuMemAlloc",
        "NPU error",
    ]
    # Own-suite JUnit files only; each run overwrites these names, so
    # no stale files from previous runs are picked up either.
    suite_globs = [
        "pytest-junit-primary.xml",
        "pytest-junit-pretest.xml",
        "pytest-junit-extra-*.xml",
        "pytest-*.log",
        "test-*.log",
    ]
    xml_files: list[Path] = []
    for pattern in suite_globs:
        xml_files.extend(test_log_dir.glob(pattern))
    for junit_xml in sorted(set(xml_files)):
        try:
            content = junit_xml.read_text(encoding="utf-8", errors="replace").lower()
            for kw in oom_keywords:
                needle = kw.lower()
                if needle in ("oom", "killed"):
                    matched = re.search(rf"\b{re.escape(needle)}\b", content)
                else:
                    matched = needle in content
                if matched:
                    log.warning(f"OOM indicator '{kw}' found in: {junit_xml.name}")
                    return True
        except Exception:
            pass
    return False


def rerun_tests_reduced_concurrency(
    ascend_path: Path, config: TAConfig, max_reruns: int = 5
) -> WorkflowContext | None:
    """Rerun pytest with progressively halved concurrency.

    Returns a new WorkflowContext with test results, or None if all fail.

    Stops early when OOM indicators disappear from test output — remaining
    failures are real code issues, not memory-related (matches pre-refactor).
    """
    original_procs = config.test_procs
    for r in range(max_reruns):
        procs = max(1, original_procs // (2 ** (r + 1)))
        if procs >= original_procs:
            break
        log.info(
            f"Rerunning tests with {procs} workers (attempt {r + 1}/{max_reruns})..."
        )

        ascend_path_str = str(ascend_path)
        ctx = WorkflowContext(triton_ascend_path=ascend_path_str)
        ctx = run_tests(ctx, config, test_procs=procs)
        if ctx.test_passed:
            log.status(True, f"Tests passed with {procs} workers")
            return ctx
        # Stop if OOM is gone — remaining failures are code issues
        if not detect_oom_in_tests(ctx):
            log.info(
                "OOM resolved — remaining failures are not memory-related, stopping rerun"
            )
            return ctx

    log.error(f"Tests still failing after {max_reruns} concurrency reductions")
    return None
