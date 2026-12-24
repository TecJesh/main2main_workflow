"""Pipeline step: keep the Ascend setup layer in sync with upstream setup.py.

Two architectures are supported:

* **hooks** (current branches) — ``setup.py`` carries two Ascend hook calls
  (``_ascend_prepare()`` / ``_ascend_activate()``) and the Ascend-specific
  setup overrides live under ``third_party/ascend/build/`` (mainly
  ``setup_patch.py``).  When a merge step changes ``setup.py``, the AI
  compares the upstream diff against that override layer and adjusts it
  when upstream renamed, moved, or reshaped the names it depends on.
* **legacy** (older branches) — ``setup_ascend.py`` is the Ascend fork of
  setup.py; upstream setup.py changes must be ported into it.

Both paths are no-ops when ``setup.py`` was not changed by the step's merge.

In hooks mode ``setup.py`` is a read-only community build entry: the AI may
only minimally re-anchor the two pre-existing hook calls if upstream moved
their anchor; any Ascend setup/build logic must go through
``third_party/ascend/build/setup_patch.py`` monkey patching.
"""

from __future__ import annotations

import os
from pathlib import Path

from TA_main2main_workflow.agent.opencode_adapter import run_opencode_adapter
from TA_main2main_workflow.utils.config import TAConfig
from TA_main2main_workflow.utils.context import WorkflowContext
from TA_main2main_workflow.utils.logging import get_logger
from TA_main2main_workflow.utils.git import run_git, run_git_no_check
from TA_main2main_workflow.utils.llvm_hash import llvm_hash_at_rev, read_llvm_hash
from TA_main2main_workflow.utils.version_info import (
    read_triton_version,
    read_triton_version_at_rev,
)
from TA_main2main_workflow.utils import STEPS_DIR, WORKSPACE_DIR

log = get_logger(__name__)
_REF = str(Path(__file__).parent.parent / "reference")

SETUP_FILE = "setup.py"
SETUP_ASCEND_FILE = "setup_ascend.py"
SETUP_HOOKS_PREFIX = "third_party/ascend/build/"
SETUP_HOOKS_ENTRY = SETUP_HOOKS_PREFIX + "setup_patch.py"

# Max AI sync attempts (same spirit as the patch adjustment loop).
_MAX_SYNC_ATTEMPTS = 3


def sync_setup_ascend(ctx: WorkflowContext, config: TAConfig) -> WorkflowContext:
    """Sync the Ascend setup layer with this step's upstream setup.py diff.

    Legacy branches: port the diff into ``setup_ascend.py``.
    Current branches: review ``third_party/ascend/build/`` (mainly
    ``setup_patch.py``) against the diff and adjust the overrides only
    when the upstream change invalidates them.

    No-op when ``setup.py`` was not changed by the step's merge AND the
    LLVM pin / Triton version did not change, or no Ascend setup layer
    exists.  AI edits are restricted to the layer's files plus managed
    patch version adaptation; anything else is reverted.  Edits stay in
    the working tree and are committed with the step.
    """
    ascend_path = Path(ctx.triton_ascend_path)

    # Did this step's merge (including AI conflict resolution, already
    # committed) change setup.py, the LLVM pin, or the Triton version?
    setup_changed = not bool(ctx.step_start_ascend_head)
    if ctx.step_start_ascend_head:
        changed = run_git(
            ascend_path,
            "diff",
            "--name-only",
            ctx.step_start_ascend_head,
            "HEAD",
            "--",
            SETUP_FILE,
        ).strip()
        setup_changed = bool(changed)

    llvm_old = llvm_new = triton_old = triton_new = ""
    if ctx.step_start_ascend_head:
        try:
            llvm_old = llvm_hash_at_rev(
                ascend_path, ctx.step_start_ascend_head
            )
            llvm_new = read_llvm_hash(ascend_path)
            triton_old = read_triton_version_at_rev(
                ascend_path, ctx.step_start_ascend_head
            )
            triton_new = read_triton_version(ascend_path)
        except Exception:
            pass
    llvm_changed = bool(llvm_new) and llvm_new != llvm_old
    triton_changed = bool(triton_new) and triton_new != triton_old
    version_changed = llvm_changed or triton_changed

    if not setup_changed and not version_changed:
        log.info(
            f"{SETUP_FILE} unchanged and LLVM/Triton version unchanged "
            "this step — sync not needed"
        )
        return ctx

    legacy = (ascend_path / SETUP_ASCEND_FILE).exists()
    if not legacy and not (ascend_path / SETUP_HOOKS_ENTRY).exists():
        log.info("No Ascend setup layer found — nothing to sync")
        return ctx

    step = ctx.steps[ctx.current_step] if ctx.current_step < len(ctx.steps) else None
    if not step:
        return ctx
    step_id = step["id"]
    step_dir = WORKSPACE_DIR / STEPS_DIR / step_id
    step_dir.mkdir(parents=True, exist_ok=True)

    # Upstream-range diff of setup.py — the AI's reference for what changed.
    setup_diff = run_git(
        ascend_path,
        "diff",
        step.get("start_commit", ""),
        step.get("end_commit", ""),
        "--",
        SETUP_FILE,
    ).strip()
    if not setup_diff and not version_changed:
        log.info(f"{SETUP_FILE} has no upstream diff this step — sync not needed")
        return ctx
    if not setup_diff:
        setup_diff = (
            "(setup.py has no upstream diff in this step; this sync was "
            "triggered by an LLVM/Triton version change.)\n"
            f"LLVM pin: {llvm_old or '(unknown)'} -> "
            f"{llvm_new or '(unknown)'}\n"
            f"Triton version: {triton_old or '(unknown)'} -> "
            f"{triton_new or '(unknown)'}\n"
            "Apply the 'patch version adaptation' strategy: check and "
            "update patch filenames\n"
            "(npuir_adapter_to_llvm_<LLVM_MAJOR>.patch / "
            "triton-ascend-<ver>.patch or triton-ascend-main.patch),\n"
            "version macros inside patch content, setup_patch.py references, "
            "and remove stale old patch files.\n"
        )
    diff_path = step_dir / "setup_diff.txt"
    diff_path.write_text(setup_diff + "\n", encoding="utf-8")

    if config.skip_ai_analysis:
        log.warning("SKIP_AI_ANALYSIS=true — skipping Ascend setup layer sync")
        return ctx

    arch = "legacy" if legacy else "hooks"
    target = SETUP_ASCEND_FILE if legacy else SETUP_HOOKS_PREFIX.rstrip("/")
    log.section(f"Sync Ascend setup layer ({arch}) with setup.py")
    python_exe = config.python_exe or os.getenv("PYTHON", "python3")

    for attempt in range(1, _MAX_SYNC_ATTEMPTS + 1):
        log.step(attempt, _MAX_SYNC_ATTEMPTS, f"AI setup sync ({arch})")
        fix_dir = WORKSPACE_DIR / "fixes" / f"{step_id}-setup-sync-{attempt}"
        fix_dir.mkdir(parents=True, exist_ok=True)
        try:
            result = run_opencode_adapter(
                {
                    "step_id": f"{step_id}-setup-sync-{attempt}",
                    "previous_step_id": "",
                    "previous_step_summary_path": "",
                    "is_last_step": "true",
                    "step_dir": str(step_dir),
                    "fix_dir": str(fix_dir),
                    "conflict_dir": "",
                    "ascend_path": str(ascend_path),
                    "triton_path": ctx.triton_ascend_path,
                    "reference_dir": _REF,
                    "mode": "setup_sync",
                    "setup_arch": arch,
                    "python_exe": python_exe,
                    "merge_mode": ctx.merge_mode,
                    "base_rev": ctx.step_start_ascend_head,
                    "error_logs": str(diff_path),
                    "target_commit": ctx.target_commit,
                    "step_index": f"{ctx.current_step + 1}/{ctx.total_steps}",
                    "llvm_project_path": str(config.llvm_project),
                }
            )
            log.ai_result(
                bool(result.modified_files),
                result.modified_files,
                (result.step_summary or "")[:500],
            )
        except Exception as exc:
            log.error(f"AI setup sync failed: {exc}")
            continue

        modified = _diff_names(ascend_path)
        illegal = sorted(
            f for f in modified if not _is_allowed_setup_change(f, legacy)
        )
        # setup.py is a read-only community build entry: allow only a
        # minimal re-anchor of the two pre-existing Ascend hook calls.
        # Any Ascend setup/build logic must go through setup_patch.py
        # monkey patching, never setup.py.
        if (
            not legacy
            and SETUP_FILE in modified
            and SETUP_FILE not in illegal
            and not _setup_py_change_is_hook_only(ascend_path)
        ):
            log.warning(
                "AI modified setup.py beyond re-anchoring the Ascend hook "
                "calls — reverting setup.py (use setup_patch.py monkey patch)"
            )
            illegal.append(SETUP_FILE)
            illegal = sorted(set(illegal))
        if illegal:
            log.warning(
                f"AI modified disallowed files during setup sync — reverting: {illegal}"
            )
            run_git_no_check(ascend_path, "checkout", "--", *illegal)

        synced = sorted(modified - set(illegal))
        if synced:
            log.status(True, f"Ascend setup layer synced: {', '.join(synced)}")
            return ctx

    log.warning(
        f"{target} was not updated after {_MAX_SYNC_ATTEMPTS} attempts "
        "— the build may fail; the build-fix loop can repair it"
    )
    return ctx


def _is_patch_file(path: str) -> bool:
    """Managed TA source patch file (version-adapted renames allowed)."""
    return (
        path.startswith("third_party/ascend/patch/")
        and path.endswith(".patch")
        and not Path(path).name.startswith("llvm_patch_")
    )


def _is_allowed_setup_change(path: str, legacy: bool) -> bool:
    if _is_patch_file(path):
        # Patch version adaptation (rename + version macro sync) may run
        # alongside setup_patch.py updates in setup_sync mode.
        return True
    if legacy:
        return path == SETUP_ASCEND_FILE
    return _is_hooks_file(path)


def _is_hooks_file(path: str) -> bool:
    """Files the AI may edit in hooks mode.

    ``setup.py`` is included by path only so the two hook calls can be
    re-anchored if upstream moved the surrounding code; content is
    additionally gated by ``_setup_py_change_is_hook_only``.  Ascend
    setup/build logic belongs in ``setup_patch.py`` monkey patching and
    must never be ported into setup.py.
    """
    return path == SETUP_FILE or path.startswith(SETUP_HOOKS_PREFIX)


def _setup_py_change_is_hook_only(ascend_path: Path) -> bool:
    """True iff the AI's setup.py diff only re-anchors the hook calls.

    Everything else in setup.py (imports, CMake args, helper methods,
    setup kwargs, etc.) is forbidden — those belong in setup_patch.py.
    """
    diff = run_git_no_check(
        ascend_path, "diff", "HEAD", "--unified=0", "--", SETUP_FILE
    ).stdout
    if not diff.strip():
        return True
    for line in diff.splitlines():
        if line.startswith(("+++", "---", "diff ", "index ", "@@")):
            continue
        if not line.startswith(("+", "-")):
            continue
        content = line[1:].strip()
        if not content:
            continue
        if (
            "_ascend_prepare" in content
            or "_ascend_activate" in content
            or "third_party.ascend.build" in content
        ):
            continue
        return False
    return True


def _diff_names(ascend_path: Path) -> set[str]:
    """Repo-root-relative paths changed vs HEAD (staged + unstaged)."""
    raw = run_git(
        ascend_path, "diff", "HEAD", "--name-only", "--no-renames"
    ).strip()
    return {f for f in raw.splitlines() if f}
