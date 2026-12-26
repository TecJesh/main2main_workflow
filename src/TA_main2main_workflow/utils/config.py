"""Configuration for TA_main2main_workflow.

Only user-configurable parameters.  Fixed paths inside triton-ascend
repo are defined where they're used, not here.

Priority:  CLI args  >  env vars  >  defaults
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, cast


AIBackendChoice = Literal["opencode", "claude", "auto"]


@dataclass
class TAConfig:
    """User-configurable parameters for a workflow run."""

    # ── Repository ────────────────────────────────────────────────────────
    triton_ascend_path: str = ""  # local path (skip clone if set)
    triton_ascend_url: str = "https://github.com/triton-lang/triton-ascend.git"
    triton_path: str = ""  # local triton checkout (for offline/separate-history)
    triton_upstream_url: str = "https://github.com/triton-lang/triton.git"
    target_commit: str = ""

    # ── AI Backend ────────────────────────────────────────────────────────
    ai_backend: AIBackendChoice = "auto"
    ai_timeout_minutes: int = 60
    ai_stale_seconds: int = 3600
    ai_max_stale_retries: int = 5

    # ── Retry / Budget ────────────────────────────────────────────────────
    max_retries: int = 10
    line_budget: int = 1000

    # ── Build / Test parallelism ──────────────────────────────────────────
    llvm_install_prefix: str = ""
    llvm_repo_url: str = "https://github.com/llvm/llvm-project.git"
    build_procs: int = 32
    test_procs: int = 16
    # Full shell command override for building triton-ascend (TA_BUILD_COMMAND).
    # When set, run as-is via `bash -c` (env assignments + ${...} expansion
    # supported, e.g. "LLVM_SYSPATH=${LLVM_INSTALL_PREFIX} ... python3 setup.py
    # install") instead of the default `python3 setup.py install` with
    # build_env.  Empty = default build.
    build_command: str = ""

    # ── Skip flags ────────────────────────────────────────────────────────
    resume: bool = False  # resume interrupted run via checkpoint + git probes
    skip_ai_analysis: bool = False
    skip_build: bool = False
    skip_e2e_test: bool = False
    skip_llvm_rebuild: bool = False  # skip LLVM rebuild when version changes (IR patch)
    skip_baseline_llvm: bool = (
        False  # skip initial baseline LLVM build at workflow start
    )
    skip_ir_patch: bool = False  # skip entire IR patch phase (SKIP_IR_PATCH)
    skip_llvm20compat: bool = False  # skip LLVM20Compat FileCheck guard

    # ── LLVM20Compat FileCheck guard ───────────────────────────────────────
    # OpCompat/*.mlir FileCheck tests validating that the patched LLVM
    # prints LLVM-20-compatible IR.  On failure the loop adjusts the
    # LLVM patch and rebuilds LLVM + TA — each iteration costs an LLVM
    # rebuild (~hours), so the retry cap is deliberately small.
    llvm20compat_max_retries: int = 3

    # ── Git / Branch ──────────────────────────────────────────────────────
    base_branch: str = "upstream_sync"
    work_branch_base: str = "upstream-ascend"
    progressive_merge: bool = True

    # ── Merge mode ────────────────────────────────────────────────────────
    # "upstream": merge triton-upstream/main into the work branch (default)
    # "ta_main":  merge TA origin/main evolution into the work branch,
    #             conflicts resolved in favor of the incoming TA code
    merge_mode: str = "upstream"
    ta_main_branch: str = "main"  # branch on origin merged in ta_main mode

    # ── Source patches (auto-applied by the build) ─────────────────────────
    # Intrusive source modifications live in patch files under
    # third_party/ascend/patch/ and are applied by setup.py at build time.
    # The workflow adjusts these patches after every merge (line drift),
    # parses the files they touch, and flows AI fixes back into them.
    source_patches: list[str] = field(
        default_factory=lambda: [
            "triton-ascend-3.7.0.patch",
            "triton-ascend-dev-3.7.0.patch",
            "npuir_adapter_to_llvm_23.patch",
        ]
    )

    # ── PR / Push ─────────────────────────────────────────────────────────
    push_to_github: bool = False
    github_repo: str = "triton-lang/triton-ascend"

    # ── LLVM workspace ────────────────────────────────────────────────────
    llvm_project_path: str = "~/llvm-project"
    llvm_install_prefix_sync: str = "~/llvm-install-sync"

    # ── Conda / Python ────────────────────────────────────────────────────
    conda_env: str = "ta-upgrade"
    test_dir: str = "third_party/ascend/unittest/pytest_ut"
    test_dirs: list[str] = field(default_factory=list)  # resolved from env
    test_command: str = ""  # legacy single additional shell command (TA_TEST_COMMAND)
    test_commands: list[str] = field(default_factory=list)  # TA_TEST_COMMANDS list
    # Single-file smoke pre-test run before every suite.  TA_PRETEST_FILE
    # overrides the path; set it to an empty string to disable the pre-test.
    pretest_file: str = "third_party/ascend/unittest/pytest_ut/test_add.py"
    python_exe: str = ""
    # pytest -k exclusion keywords (node-id substrings) — default skips
    # the topk UT (test_topk.py), per TA_SKIP_TEST_KEYWORDS.
    skip_test_keywords: list[str] = field(default_factory=lambda: ["topk"])

    # ── Single-step mode (always enabled) ─────────────────────────────────
    single_step_mode: bool = True

    # ── IR patch ──────────────────────────────────────────────────────────
    ir_max_iterations: int = 3

    # ═══════════════════════════════════════════════════════════════════════
    @classmethod
    def from_env(cls) -> TAConfig:
        return cls(
            triton_ascend_path=os.getenv("TRITON_ASCEND_PATH", ""),
            triton_ascend_url=os.getenv(
                "TRITON_ASCEND_URL", "https://github.com/triton-lang/triton-ascend.git"
            ),
            triton_path=os.getenv("TRITON_PATH", ""),
            triton_upstream_url=os.getenv(
                "TRITON_UPSTREAM_URL", "https://github.com/triton-lang/triton.git"
            ),
            target_commit=os.getenv("TRITON_TARGET_COMMIT", ""),
            ai_backend=cast(
                AIBackendChoice,
                _env_choice("AI_BACKEND", ["opencode", "claude", "auto"], "auto"),
            ),
            ai_timeout_minutes=_env_int("TA_AI_TIMEOUT_MINUTES", 60),
            ai_stale_seconds=_env_int("TA_AI_STALE_SECONDS", 3600),
            ai_max_stale_retries=_env_int("TA_AI_MAX_STALE_RETRIES", 5),
            max_retries=_env_int("TA_MAX_RETRIES", 10),
            line_budget=_env_int("TA_LINE_BUDGET", 1000),
            llvm_install_prefix=os.getenv("LLVM_INSTALL_PREFIX", ""),
            llvm_repo_url=os.getenv(
                "LLVM_REPO_URL", "https://github.com/llvm/llvm-project.git"
            ),
            build_procs=_env_int_fallback("BUILD_PROCS", "MAX_JOBS", 32),
            test_procs=_env_int_fallback("TEST_PROCS", "NUM_PROCS", 16),
            build_command=os.getenv("TA_BUILD_COMMAND", "").strip(),
            resume=_env_bool("TA_RESUME", False),
            skip_ai_analysis=_env_bool("SKIP_AI_ANALYSIS", False),
            skip_build=_env_bool("SKIP_BUILD", False),
            skip_e2e_test=_env_bool("SKIP_E2E_TEST", False),
            skip_llvm_rebuild=_env_bool("SKIP_LLVM_REBUILD", False),
            skip_baseline_llvm=_env_bool("SKIP_BASELINE_LLVM", False),
            skip_ir_patch=_env_bool("SKIP_IR_PATCH", False),
            skip_llvm20compat=_env_bool("SKIP_LLVM20COMPAT", False),
            llvm20compat_max_retries=_env_int("TA_LLVM20COMPAT_MAX_RETRIES", 3),
            base_branch=os.getenv("TA_BASE_BRANCH", "upstream_sync"),
            work_branch_base=os.getenv("TA_WORK_BRANCH_BASE", "upstream-ascend"),
            progressive_merge=_env_bool("TA_PROGRESSIVE_MERGE", True),
            merge_mode=_env_choice(
                "TA_MERGE_MODE", ["upstream", "ta_main"], "upstream"
            ),
            ta_main_branch=os.getenv("TA_MAIN_BRANCH", "main"),
            source_patches=_resolve_source_patches(),
            push_to_github=_env_bool("PUSH_TO_GITHUB", False),
            github_repo=os.getenv("GITHUB_REPO", "triton-lang/triton-ascend"),
            llvm_project_path=os.getenv("LLVM_PROJECT_PATH", "~/llvm-project"),
            llvm_install_prefix_sync=os.getenv(
                "LLVM_INSTALL_PREFIX_SYNC", "~/llvm-install-sync"
            ),
            conda_env=os.getenv("CONDA_ENV", "ta-upgrade"),
            test_dir=os.getenv("TA_TEST_DIR", "third_party/ascend/unittest/pytest_ut"),
            test_dirs=_resolve_test_dirs(),
            test_command=os.getenv("TA_TEST_COMMAND", ""),
            test_commands=_resolve_test_commands(),
            pretest_file=os.getenv(
                "TA_PRETEST_FILE",
                "third_party/ascend/unittest/pytest_ut/test_add.py",
            ),
            python_exe=os.getenv("PYTHON", ""),
            skip_test_keywords=_resolve_skip_test_keywords(),
            single_step_mode=_env_bool("TA_SINGLE_STEP_MODE", True),
            ir_max_iterations=_env_int("TA_IR_MAX_ITERATIONS", 3),
        )

    @property
    def llvm_project(self) -> Path:
        if self.llvm_project_path:
            return Path(os.path.expanduser(self.llvm_project_path))
        return Path(
            os.path.expanduser(os.getenv("LLVM_PROJECT_PATH", "~/llvm-project"))
        )

    @property
    def llvm_install(self) -> Path:
        if self.llvm_install_prefix_sync:
            return Path(os.path.expanduser(self.llvm_install_prefix_sync))
        return Path(
            os.path.expanduser(
                os.getenv("LLVM_INSTALL_PREFIX_SYNC", "~/llvm-install-sync")
            )
        )


def _env_bool(name: str, default: bool) -> bool:
    val = os.getenv(name, "").lower()
    if val in ("true", "1", "yes"):
        return True
    if val in ("false", "0", "no"):
        return False
    return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _env_int_fallback(name: str, legacy_name: str, default: int) -> int:
    """Read *name* first; if unset, fall back to *legacy_name*."""
    val = os.getenv(name, "")
    if val:
        try:
            return int(val)
        except (TypeError, ValueError):
            pass
    val = os.getenv(legacy_name, "")
    if val:
        try:
            return int(val)
        except (TypeError, ValueError):
            pass
    return default


def _resolve_test_dirs(primary: str = "", extra: str = "") -> list[str]:
    """Build the ordered list of test directories to run.

    ``TA_TEST_DIR`` provides the primary directory (default
    ``third_party/ascend/unittest/pytest_ut``).  ``TA_EXTRA_TEST_DIRS``
    adds additional directories, comma- or space-separated.

    When called from main.py with CLI args, *primary* and *extra* override
    the env vars.
    """
    _primary = primary or os.getenv(
        "TA_TEST_DIR", "third_party/ascend/unittest/pytest_ut"
    )
    dirs = [_primary] if _primary else []

    extra_raw = extra or os.getenv("TA_EXTRA_TEST_DIRS", "")
    if extra_raw:
        for part in extra_raw.replace(",", " ").split():
            part = part.strip()
            if part and part not in dirs:
                dirs.append(part)

    return dirs


def _env_choice(name: str, choices: list[str], default: str) -> str:
    val = os.getenv(name, default).lower()
    return val if val in choices else default


def _resolve_test_commands() -> list[str]:
    """Parse ``TA_TEST_COMMANDS`` into an ordered list of shell commands.

    Accepted forms:
    * JSON array of command strings (recommended — supports multi-line
      shell commands such as variable assignment + lit invocation):
        TA_TEST_COMMANDS='["pytest -q ...", "lit -v ..."]'
    * Otherwise, newline-separated non-empty lines (one command per line).

    The legacy ``TA_TEST_COMMAND`` env var remains supported (single
    command, runs after these commands as label ``custom``).
    """
    raw = os.getenv("TA_TEST_COMMANDS", "").strip()
    if not raw:
        return []
    if raw.startswith("["):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            data = None
        if isinstance(data, list):
            commands = [
                item.strip()
                for item in data
                if isinstance(item, str) and item.strip()
            ]
            if commands:
                return commands
    return [line.strip() for line in raw.splitlines() if line.strip()]


def _resolve_skip_test_keywords() -> list[str]:
    """Parse TA_SKIP_TEST_KEYWORDS (comma/space separated).

    Defaults to ["topk"] — the topk UT is skipped in workflow runs.
    """
    raw = os.getenv("TA_SKIP_TEST_KEYWORDS", "topk")
    return [p.strip() for p in raw.replace(",", " ").split() if p.strip()]


_DEFAULT_SOURCE_PATCHES = [
    "triton-ascend-3.7.0.patch",
    "triton-ascend-dev-3.7.0.patch",
    "npuir_adapter_to_llvm_23.patch",
]


def _resolve_source_patches() -> list[str]:
    """Parse TA_SOURCE_PATCHES (comma/space separated, relative to the
    patch dir) or fall back to the known default list."""
    raw = os.getenv("TA_SOURCE_PATCHES", "")
    if raw:
        parts = [p.strip() for p in raw.replace(",", " ").split() if p.strip()]
        if parts:
            return parts
    return list(_DEFAULT_SOURCE_PATCHES)
