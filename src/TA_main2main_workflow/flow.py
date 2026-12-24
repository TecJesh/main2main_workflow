"""TA Main2Main Workflow — Triton-Ascend sync orchestrator.

Assembles pipeline steps for single-step mode::

    prepare → detect → plan → [build_baseline_llvm] → for each step:
      merge → [resolve] → adjust_patches → commit_patch_adjustments →
        parse_patches →
        if LLVM hash changed: per_step_ir_patch (apply existing → build LLVM →
          build TA → test → supplement IR → loop)
        else: build_and_fix_loop → test_and_fix_loop
      → restore_workspace → commit
    → finalize → [push_pr]

Source patches (``third_party/ascend/patch/``) are applied by the
triton-ascend build itself (setup.py), in ALL merge modes.  The
workflow adjusts them after every merge (line drift), commits the
adjustment immediately, parses the files they touch, regenerates them
from AI fixes, and restores the touched files so the committed tree
stays clean.

Merge modes (``TA_MERGE_MODE``):
    ``upstream`` (default) — merge triton-upstream/main into the work branch.
    ``ta_main``             — merge TA origin/main evolution back into the
                             work branch; conflicts favor the incoming TA
                             code (-X theirs).
"""

from __future__ import annotations

from pathlib import Path

from TA_main2main_workflow.utils.config import TAConfig
from TA_main2main_workflow.utils.context import WorkflowContext
from TA_main2main_workflow.utils.git import run_git
from TA_main2main_workflow.utils.logging import get_logger
from TA_main2main_workflow.utils.tracker import timed, total_elapsed
from TA_main2main_workflow.utils import (
    UpgradeCompleted,
    UpgradeFailed,
    WORKSPACE_DIR,
)
from TA_main2main_workflow.pipeline.prepare import prepare
from TA_main2main_workflow.pipeline.detect import run_detect
from TA_main2main_workflow.pipeline.plan import run_plan, llvm_hash_changed_after_merge
from TA_main2main_workflow.pipeline.merge import merge_upstream_commit
from TA_main2main_workflow.pipeline.resolve import resolve_conflicts
from TA_main2main_workflow.pipeline.setup_sync import sync_setup_ascend
from TA_main2main_workflow.pipeline.build import build_and_fix_loop
from TA_main2main_workflow.pipeline.test import test_and_fix_loop
from TA_main2main_workflow.pipeline.commit import commit_step
from TA_main2main_workflow.pipeline.ta_patch import (
    adjust_patches,
    commit_patch_adjustments,
    resolve_source_patches,
    restore_workspace,
)
from TA_main2main_workflow.pipeline.finalize import finalize
from TA_main2main_workflow.pipeline.ir_patch import (
    build_baseline_llvm,
    per_step_ir_patch,
    llvm20compat_and_fix,
)
from TA_main2main_workflow.pipeline import resume

log = get_logger(__name__)


class TA_Main2MainFlow:
    """Orchestrator — builds context, runs pipeline steps, handles PR.

    Single-step mode is the only supported mode.  Each step runs the full
    pipeline: merge → resolve conflicts → build → fix → test → fix → commit.
    """

    def __init__(self, config: TAConfig | None = None) -> None:
        self.config = config or TAConfig.from_env()

    def run(self) -> str:
        """Execute the full sync pipeline. Returns UpgradeCompleted or UpgradeFailed."""
        log.header("Triton-Ascend Upstream Sync (Single-Step Mode)")
        log.key_value("AI Backend", self.config.ai_backend)
        log.key_value("Max Retries", str(self.config.max_retries))
        log.key_value("Line Budget", str(self.config.line_budget))

        # ── Phase 0: Prepare workspace ──────────────────────────────
        with timed("prepare"):
            ctx = prepare(WorkflowContext(), self.config)

        # ── Phase 1: Detect ─────────────────────────────────────────
        log.header("Phase 1: Detect Upstream Commits")
        with timed("detect"):
            ctx = run_detect(ctx, self.config)
        if not ctx.has_new_commits:
            log.status(True, "Already up to date")
            ctx = ctx.copy_with(final_status=UpgradeCompleted)
            ctx.summary_rows.append(("Detect", "SKIP", "No new upstream commits"))
            return UpgradeCompleted
        log.status(True, f"Found {ctx.upstream_commits_count} upstream commits")

        # ── Phase 2: Plan ───────────────────────────────────────────
        log.header("Phase 2: Plan Steps")
        with timed("plan"):
            ctx = run_plan(ctx, self.config)
        log.status(True, f"Planned {ctx.total_steps} step(s)")

        # Checkpoint init: fresh runs reset the checkpoint; resumed runs
        # validate it against git/artifacts and skip completed work.
        resume_active = self.config.resume
        if resume_active:
            ctx = resume.initialize_resume(ctx, self.config)
        else:
            resume.start_fresh_run(ctx, self.config)

        # ── Phase 2.5: Build baseline LLVM (pre-merge) ──────────────
        log.header("Build Baseline LLVM")
        if resume_active and resume.baseline_llvm_ready(ctx, self.config):
            log.status(True, "Resume: baseline LLVM already built — skipping")
            ctx = ctx.copy_with(build_passed=True)
        else:
            with timed("baseline-llvm"):
                ctx = build_baseline_llvm(ctx, self.config)
            if not ctx.build_passed:
                log.error("Baseline LLVM build failed — cannot proceed")
                return UpgradeFailed
            resume.mark_baseline_llvm(ctx, self.config)
        log.status(True, "Baseline LLVM ready")

        # ── Phase 3: Per-step loop ──────────────────────────────────
        log.header("Single-Step Mode — Per-Step Full Pipeline")
        log.key_value("Total steps", str(ctx.total_steps))

        # On a resumed run only the step the checkpoint stopped at may
        # reuse the saved pre-merge HEAD; later steps record a fresh one.
        resumed_step_index = ctx.current_step if resume_active else -1

        while ctx.current_step < ctx.total_steps:
            step = ctx.steps[ctx.current_step]
            step_id = step["id"]
            ctx = ctx.copy_with(retry_count=0)
            phase = "start"
            merge_in_progress = False
            if resume_active:
                phase = resume.resume_phase(ctx, self.config)
                merge_in_progress = phase == "start" and resume.merge_in_progress(
                    ctx.ascend_path, step
                )
                if phase != "start":
                    log.status(True, f"Resume: {step_id} resumes at phase '{phase}'")
                    ctx = resume.restore_phase_context(ctx, self.config, phase)
                elif merge_in_progress:
                    log.status(
                        True,
                        "Resume: merge already in progress — continuing conflict resolution",
                    )
                    ctx = resume.restore_in_progress_merge_context(ctx, self.config)

            log.header(f"Step {ctx.current_step + 1}/{ctx.total_steps}: {step_id}")
            log.key_value("commits in step", str(step["commit_count"]))
            log.key_value("end commit", step["end_commit"][:12])
            reason = step.get("reason", "line_budget")
            log.key_value("step reason", reason)

            # Record ascend HEAD before this step (restored on resume for
            # the resumed step only)
            ascend_path = Path(ctx.triton_ascend_path)
            resumed_step = (
                resume_active
                and ctx.current_step == resumed_step_index
                and phase != "start"
                and bool(ctx.step_start_ascend_head)
            )
            if not resumed_step:
                if resume_active:
                    if resume.is_ancestor(
                        ascend_path, step["end_commit"], "HEAD"
                    ):
                        start_head = (
                            resume.derive_step_start_head(ascend_path, step)
                            or resume.head_sha(ascend_path)
                        )
                    else:
                        start_head = resume.head_sha(ascend_path)
                else:
                    start_head = run_git(
                        ascend_path, "rev-parse", "HEAD"
                    ).strip()
                ctx = ctx.copy_with(step_start_ascend_head=start_head)
                resume.mark_step_start(ctx, self.config, start_head)

            # ── Step A/B: Merge (and resolve conflicts if needed) ──
            if not resume_active or phase == "start":
                if resume_active and merge_in_progress:
                    with timed("resolve"):
                        ctx = resolve_conflicts(ctx, self.config)
                    if ctx.merge_has_conflicts:
                        log.error(f"Conflicts unresolved for {step_id}")
                        ctx = ctx.copy_with(final_status=UpgradeFailed)
                        return UpgradeFailed
                    log.status(True, "Conflicts resolved")
                    resume.mark_phase(ctx, self.config, "merged")
                    phase = "merged"
                elif resume_active and resume.is_ancestor(
                    ascend_path, step["end_commit"], "HEAD"
                ):
                    log.info(
                        f"Resume: merge for {step_id} already complete — skipping merge"
                    )
                    ctx = resume.restore_phase_context(ctx, self.config, "merged")
                    resume.mark_phase(ctx, self.config, "merged")
                    phase = "merged"
                else:
                    with timed("merge"):
                        ctx = merge_upstream_commit(ctx, self.config)
                    if ctx.merge_has_conflicts:
                        log.status(
                            False, f"Merge has {len(ctx.conflict_files)} conflict(s)"
                        )
                    else:
                        log.status(True, "Merge clean")

                    if ctx.merge_has_conflicts:
                        with timed("resolve"):
                            ctx = resolve_conflicts(ctx, self.config)
                        if ctx.merge_has_conflicts:
                            log.error(f"Conflicts unresolved for {step_id}")
                            ctx = ctx.copy_with(final_status=UpgradeFailed)
                            return UpgradeFailed
                        log.status(True, "Conflicts resolved")
                    resume.mark_phase(ctx, self.config, "merged")
                    phase = "merged"

            # ── Step B2: Sync Ascend setup layer with setup.py ───
            # Current branches keep Ascend setup logic in
            # third_party/ascend/build/ (setup.py only has two hook calls);
            # older branches keep it in setup_ascend.py.  When the merge
            # changes setup.py, the AI checks/adapts that layer.
            if not resume_active or resume.phase_rank(
                phase
            ) < resume.phase_rank("setup_synced"):
                with timed("setup-sync"):
                    ctx = sync_setup_ascend(ctx, self.config)
                resume.mark_phase(ctx, self.config, "setup_synced")
                phase = "setup_synced"
            else:
                log.info(
                    "Resume: setup_ascend.py sync already completed — skipping"
                )

            # ── Step C: Source patches (all merge modes) ─────────
            # The build applies third_party/ascend/patch/*.patch itself,
            # so the workflow only adjusts them after the merge (line
            # drift), commits the adjustment right away, and parses the
            # files they touch (for commit exclusion + regeneration).
            # If a patch cannot be adjusted, the step FAILS — the build
            # would fail applying it.
            if not resume_active or resume.phase_rank(
                phase
            ) < resume.phase_rank("patches_adjusted"):
                patch_files = resolve_source_patches(ascend_path, self.config)
                if patch_files:
                    with timed("ta-patch"):
                        ctx = adjust_patches(ctx, self.config, patch_files)
                    if not ctx.ta_patch_ok:
                        log.error(
                            f"Source patch failed to apply for {step_id} "
                            "— cannot proceed to build/test"
                        )
                        ctx = ctx.copy_with(final_status=UpgradeFailed)
                        return UpgradeFailed
                    commit_patch_adjustments(
                        ascend_path,
                        step_id,
                        ctx.target_commit,
                        merge_mode=ctx.merge_mode,
                    )
                resume.mark_phase(ctx, self.config, "patches_adjusted")
                phase = "patches_adjusted"
            else:
                log.info(
                    "Resume: source patch adjustment already completed — skipping"
                )

            # ── Step D: Build/Test — IR patch or standard ───────
            recorded_pipeline = resume.get_pipeline(ctx, self.config)
            if (
                resume_active
                and recorded_pipeline
                and resume.phase_rank(phase)
                >= resume.phase_rank("ir_llvm_ready")
            ):
                llvm_hash_changed = recorded_pipeline == "ir"
            else:
                llvm_hash_changed = reason == "llvm_version"
                if not llvm_hash_changed:
                    llvm_hash_changed = llvm_hash_changed_after_merge(ctx)
                resume.set_pipeline(
                    ctx,
                    self.config,
                    "ir" if llvm_hash_changed else "standard",
                )
            if llvm_hash_changed:
                if reason != "llvm_version":
                    log.info(
                        f"[{step_id}] LLVM hash changed during merge "
                        f"(post-merge detection) — routing to IR patch pipeline"
                    )
                log.section(f"LLVM Version Change in {step_id} — IR Patch Pipeline")
                with timed("ir-patch"):
                    ctx = per_step_ir_patch(ctx, self.config, step)
                if not ctx.build_passed:
                    log.error(f"IR patch pipeline failed for {step_id}")
                    ctx = ctx.copy_with(final_status=UpgradeFailed)
                    return UpgradeFailed
            else:
                # Standard build + fix
                if not resume_active or resume.phase_rank(
                    phase
                ) < resume.phase_rank("build_passed"):
                    log.section(f"Build & Fix — {step_id}")
                    with timed("build"):
                        ctx = build_and_fix_loop(ctx, self.config)
                    if not ctx.build_passed:
                        log.error(f"Build failed for {step_id}")
                        ctx = ctx.copy_with(final_status=UpgradeFailed)
                        return UpgradeFailed
                    resume.mark_phase(ctx, self.config, "build_passed")
                    phase = "build_passed"
                else:
                    log.info(
                        "Resume: build already passed (tree unchanged) — skipping"
                    )
                    ctx = ctx.copy_with(build_passed=True)

                # LLVM20Compat FileCheck guard (before pytest)
                if not resume_active or resume.phase_rank(
                    phase
                ) < resume.phase_rank("llvm20compat_passed"):
                    log.section(f"LLVM20Compat FileCheck Guard — {step_id}")
                    with timed("llvm20compat"):
                        ctx = llvm20compat_and_fix(ctx, self.config, step)
                    if not ctx.llvm20compat_passed:
                        log.error(
                            f"LLVM20Compat FileCheck guard failed for {step_id}"
                        )
                        ctx = ctx.copy_with(final_status=UpgradeFailed)
                        return UpgradeFailed
                    phase = "llvm20compat_passed"
                else:
                    log.info(
                        "Resume: LLVM20Compat guard already passed — skipping"
                    )
                    ctx = ctx.copy_with(llvm20compat_passed=True)

                # Standard test + fix
                if not resume_active or resume.phase_rank(
                    phase
                ) < resume.phase_rank("test_passed"):
                    log.section(f"Test & Fix — {step_id}")
                    with timed("test"):
                        ctx = test_and_fix_loop(ctx, self.config)
                    if not ctx.test_passed:
                        log.error(f"Tests failed for {step_id}")
                        ctx = ctx.copy_with(final_status=UpgradeFailed)
                        return UpgradeFailed
                    resume.mark_phase(ctx, self.config, "test_passed")
                    phase = "test_passed"
                else:
                    log.info(
                        "Resume: tests already passed (tree unchanged) — skipping"
                    )
                    ctx = ctx.copy_with(test_passed=True, pytest_passed=True)

            # ── Step D.5: LLVM20Compat guard hard gate (IR path) ──
            # The IR patch pipeline runs the guard internally
            # (per_step_ir_patch, Phase 2.5); the standard path checked
            # it right after the guard above and returned on failure.
            # A False value here fails the step.
            if not ctx.llvm20compat_passed:
                log.error(f"LLVM20Compat FileCheck guard failed for {step_id}")
                ctx = ctx.copy_with(final_status=UpgradeFailed)
                return UpgradeFailed

            # ── Step E: Restore workspace, then commit ──────────
            # Drop the build-applied patch content (parent + submodule)
            # so the step commit contains only the merge result, the
            # patch-file adjustments, and AI fixes.  The next build
            # re-applies the patches automatically.
            if ctx.ta_patch_touched_files or ctx.ta_patch_submodule_files:
                restore_workspace(
                    ascend_path,
                    ctx.ta_patch_touched_files,
                    ctx.ta_patch_submodule_files,
                )
            with timed("commit"):
                ctx = commit_step(ctx, self.config)

            # Record step description for PR body
            desc = (
                f"✅ **{step_id}**: {step['commit_count']} commits, "
                f"end_commit=`{step['end_commit'][:12]}`, "
                f"source lines={step.get('source_changed_lines', '?')}, "
                f"reason={reason}"
            )
            ctx.step_pr_descriptions.append(desc)

            # Record per-step detail for sync report
            detail = {
                "step_id": step_id,
                "step_index": ctx.current_step + 1,
                "commits": step["commit_count"],
                "end_commit": step["end_commit"][:12],
                "source_lines": step.get("source_changed_lines", 0),
                "conflict_files": len(ctx.conflict_files),
                "build_fixes": ctx.build_fix_count,
                "test_fixes": ctx.test_fix_count,
                "retries": ctx.retry_count,
                "reason": reason,
            }
            ctx.step_details.append(detail)
            resume.complete_step(ctx, self.config, step, detail, desc)

            # Advance to next step
            ctx = ctx.copy_with(current_step=ctx.current_step + 1)
            log.status(
                True,
                f"Step {step_id} completed ({ctx.current_step}/{ctx.total_steps})",
            )

        # ── Phase 4: Finalize ───────────────────────────────────────
        if resume_active and resume.finalize_done(ctx, self.config):
            log.info("Resume: finalize already completed — skipping")
        else:
            log.header("Phase 4: Finalize")
            with timed("finalize"):
                ctx = finalize(ctx, self.config)
            resume.mark_finalized(ctx, self.config)

        # ── Phase 5: Push PR ────────────────────────────────────────
        if self.config.push_to_github:
            already_pr = resume.get_pr_url(ctx, self.config)
            if already_pr:
                log.status(
                    True,
                    f"Resume: PR already created: {already_pr} — skipping push",
                )
            else:
                self._push_pr(ctx)

        ctx.summary_rows.append(
            (
                "Single-Step Sync",
                "PASS",
                f"{ctx.total_steps} step(s), branch: {ctx.work_branch}",
            )
        )
        log.table(ctx.summary_rows)
        log.elapsed(total_elapsed())

        ctx = ctx.copy_with(final_status=UpgradeCompleted)
        return UpgradeCompleted

    def _push_pr(self, ctx: WorkflowContext) -> None:
        """Push work branch and create GitHub PR."""
        from TA_main2main_workflow.pipeline.push_pr import push_and_create_pr

        try:
            pr_url = push_and_create_pr(
                ascend_path=ctx.ascend_path,
                github_repo=self.config.github_repo,
                summary_path=WORKSPACE_DIR / "final_summary.md",
                target_commit=ctx.target_commit,
                work_branch=ctx.work_branch,
                merge_mode=ctx.merge_mode,
            )
            log.status(True, f"PR created: {pr_url}")
            resume.mark_pr_url(ctx, self.config, pr_url)
        except Exception as e:
            log.error(f"Failed to create PR: {e}")
