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
"""

from __future__ import annotations

import os
from pathlib import Path

from TA_main2main_workflow.agent.opencode_adapter import run_opencode_adapter
from TA_main2main_workflow.utils.config import TAConfig
from TA_main2main_workflow.utils.context import WorkflowContext
from TA_main2main_workflow.utils.logging import get_logger
from TA_main2main_workflow.utils.git import run_git, run_git_no_check
from TA_main2main_workflow.utils import STEPS_DIR, WORKSPACE_DIR

log = get_logger(__name__)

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

    No-op when ``setup.py`` was not changed by the step's merge or no
    Ascend setup layer exists.  AI edits are restricted to the layer's
    files; anything else is reverted.  Edits stay in the working tree and
    are committed with the step.
    """
    ascend_path = Path(ctx.triton_ascend_path)

    # Did this step's merge (including AI conflict resolution, already
    # committed) change setup.py at all?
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
        if not changed:
            log.info(f"{SETUP_FILE} unchanged this step — sync not needed")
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
    if not setup_diff:
        log.info(f"{SETUP_FILE} has no upstream diff this step — sync not needed")
        return ctx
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
                    "reference_dir": "",
                    "mode": "setup_sync",
                    "setup_arch": arch,
                    "python_exe": python_exe,
                    "merge_mode": ctx.merge_mode,
                    "error_logs": str(diff_path),
                    "target_commit": ctx.target_commit,
                    "step_index": f"{ctx.current_step + 1}/{ctx.total_steps}",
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
        if legacy:
            illegal = sorted(f for f in modified if f != SETUP_ASCEND_FILE)
        else:
            illegal = sorted(f for f in modified if not _is_hooks_file(f))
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


def _is_hooks_file(path: str) -> bool:
    """Files the AI may edit in hooks mode.

    ``setup.py`` is included only so the two hook calls can be re-anchored
    if upstream moved the surrounding code; upstream build logic must never
    be ported into setup.py.
    """
    return path == SETUP_FILE or path.startswith(SETUP_HOOKS_PREFIX)


def _diff_names(ascend_path: Path) -> set[str]:
    """Repo-root-relative paths with uncommitted changes."""
    raw = run_git(ascend_path, "diff", "--name-only").strip()
    return {f for f in raw.splitlines() if f}
