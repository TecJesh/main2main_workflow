"""Pipeline step: manage TA source patches (the build auto-applies them).

The TA repo keeps intrusive source modifications as patch files under
``third_party/ascend/patch/`` and ``setup.py`` applies them at build
time (checking each target file out to HEAD first).  After every merge
the code line positions drift, so this module:

1. Adjusts each patch via AI (``patch_fix`` mode) until
   ``git apply --check`` passes, then commits that adjustment
   immediately (before build).
2. Parses patch headers statically to derive the files each patch
   touches — the workflow never applies patches itself (the build
   does; re-applying here would conflict with it).
3. Regenerates patch content from working-tree diffs after AI fixes
   (fix-then-regenerate: the AI fixes source code, the fix flows back
   into the ``.patch`` file, and the touched source is restored).
   AscendNPU-IR fixes flow into the npuir patch; restored frontend op
   files (the deleted-frontend-op strategy) and fixes on parent
   patch-touched files flow into ``triton-ascend-*.patch``.  The
   regenerated patches are only validated with ``git apply --check``
   here — the build applies them itself, and the patch-file edits are
   committed only after build/test passes.
4. Restores touched source files to HEAD so commits stay clean.

The npuir patch is special: its internal paths are relative to the
AscendNPU-IR submodule and setup.py applies it with ``--directory``
from the repo root.  All git operations here mirror that.

Works in ALL merge modes — the build applies the patches regardless
of ``TA_MERGE_MODE``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from TA_main2main_workflow.agent.opencode_adapter import run_opencode_adapter
from TA_main2main_workflow.utils.config import TAConfig
from TA_main2main_workflow.utils.context import WorkflowContext
from TA_main2main_workflow.utils.logging import get_logger
from TA_main2main_workflow.utils.git import run_git, run_git_no_check
from TA_main2main_workflow.utils.submodule import SUBMODULE_DIR
from TA_main2main_workflow.utils import STEPS_DIR, WORKSPACE_DIR
from TA_main2main_workflow.utils.version_info import (
    read_llvm_major_version,
    read_triton_version,
)

log = get_logger(__name__)
_REF = str(Path(__file__).parent.parent / "reference")

# Patch files to maintain, relative to the TA repo root.
# llvm_patch_*.patch files are LLVM-project patches handled only by the
# IR patch flow (build.py / ir_patch.py) when the LLVM version changes —
# they are NEVER managed here.
_TA_PATCH_DIR = "third_party/ascend/patch"
_TA_PATCH_GLOB = "triton-ascend-*.patch"
_NPUIR_PATCH_PREFIX = "npuir"
_LLVM_PATCH_PREFIX = "llvm_patch_"

# Max AI adjustment attempts per patch file before giving up.
_MAX_ADJUST_RETRIES = 3


@dataclass
class PatchTouchInfo:
    """Files touched by the managed patches, split by repository."""

    parent: list[str] = field(default_factory=list)  # repo-root relative paths
    submodule: list[str] = field(default_factory=list)  # submodule-relative paths


# ═══════════════════════════════════════════════════════════════════════════
# Public API
# ═══════════════════════════════════════════════════════════════════════════


def resolve_source_patches(ascend_path: Path, config: TAConfig) -> list[Path]:
    """Return the managed patch files that exist in the repo.

    Uses the explicit ``TA_SOURCE_PATCHES`` list when available; falls
    back to glob discovery.  Missing files are skipped with a warning —
    a version bump may legitimately leave old names behind.
    """
    patch_dir = ascend_path / _TA_PATCH_DIR
    if not patch_dir.is_dir():
        log.info(f"No '{_TA_PATCH_DIR}' directory — nothing to manage")
        return []

    if config.source_patches:
        patches: list[Path] = []
        seen: set[Path] = set()
        for name in config.source_patches:
            p = patch_dir / name
            if not p.is_file():
                # The AI may rename versioned patches (e.g.
                # npuir_adapter_to_llvm_23 -> _24, triton-ascend-3.8.0 ->
                # 3.9.0 / triton-ascend-main).  Resolve a unique flexible
                # match instead of hard-failing on the configured name.
                fallback = _resolve_renamed_patch(patch_dir, name, ascend_path)
                if fallback is None:
                    log.warning(f"Source patch not found, skipping: {name}")
                    continue
                log.info(
                    f"Source patch '{name}' not found; using "
                    f"'{fallback.name}' instead"
                )
                p = fallback
            if p.name.startswith(_LLVM_PATCH_PREFIX):
                # LLVM patches are managed exclusively by the IR patch
                # flow (build.py / ir_patch.py) — never here.
                log.warning(f"Skipping LLVM patch in TA_SOURCE_PATCHES: {name}")
                continue
            if p not in seen:
                patches.append(p)
                seen.add(p)
        return patches

    log.warning("TA_SOURCE_PATCHES empty — falling back to glob discovery")
    found = sorted(patch_dir.glob(_TA_PATCH_GLOB))
    found += sorted(patch_dir.glob(f"{_NPUIR_PATCH_PREFIX}_*.patch"))
    return list(dict.fromkeys(found))


def _version_sort_key(path: Path) -> tuple:
    """Sort patch filenames by numeric version segments (3.9.0 < 3.10.0)."""
    nums = tuple(int(x) for x in re.findall(r"\d+", path.name))
    return (nums, path.name)


def _resolve_renamed_patch(
    patch_dir: Path, name: str, ascend_path: Path
) -> Path | None:
    """Resolve a renamed/version-adapted patch for a missing configured name."""
    if name.startswith(_LLVM_PATCH_PREFIX):
        return None
    if name.startswith(_NPUIR_PATCH_PREFIX):
        cands = sorted(
            patch_dir.glob("npuir_adapter_to_llvm_*.patch"),
            key=_version_sort_key,
        )
        if not cands:
            cands = sorted(
                patch_dir.glob(f"{_NPUIR_PATCH_PREFIX}_*.patch"),
                key=_version_sort_key,
            )
        if not cands:
            return None
        try:
            major = read_llvm_major_version(ascend_path, allow_fetch=False)
        except Exception:
            major = ""
        if major:
            target = patch_dir / f"npuir_adapter_to_llvm_{major}.patch"
            if target.is_file():
                return target
        return cands[-1]
    if name.startswith("triton-ascend"):
        is_dev = name.startswith("triton-ascend-dev-")
        cands = [
            p
            for p in sorted(
                patch_dir.glob("triton-ascend-*.patch"),
                key=_version_sort_key,
            )
            if p.name.startswith("triton-ascend-dev-") == is_dev
        ]
        if not cands:
            return None
        try:
            tver = read_triton_version(ascend_path)
        except Exception:
            tver = ""
        prefixes = []
        if tver:
            prefixes.append(
                f"triton-ascend-{'dev-' if is_dev else ''}{tver}.patch"
            )
        prefixes.append(
            f"triton-ascend-{'dev-' if is_dev else ''}main.patch"
        )
        for cand_name in prefixes:
            p = patch_dir / cand_name
            if p.is_file():
                return p
        return cands[-1]
    return None


def adjust_patches(
    ctx: WorkflowContext,
    config: TAConfig,
    patch_files: list[Path],
) -> WorkflowContext:
    """Check/adjust each patch so ``git apply --check`` passes.

    The workflow does NOT apply the patches — setup.py does at build
    time.  Adjustment edits the patch files in the working tree; the
    caller commits those edits (``commit_patch_adjustments``) right
    after.  Returns the context with ``ta_patch_ok`` and the list of
    ready patches.
    """
    if not patch_files:
        return ctx

    ascend_path = Path(ctx.triton_ascend_path)
    log.section(f"Adjust Source Patches ({len(patch_files)} file(s))")

    # A previous build leaves patch-applied content in the working tree
    # (setup.py applies the patches in place; old runs never reverted
    # it).  Restore the touched files to HEAD BEFORE checking — parsing
    # is static so it can run first — otherwise every hunk fails
    # spuriously against already-patched files and the AI "adjusts" a
    # patch that is actually fine.
    touched = parse_patches(patch_files)
    if touched.parent:
        _restore_from_head(ascend_path, touched.parent, "parent repo")
        log.info(
            f"Restored {len(touched.parent)} patch-touched file(s) to HEAD "
            "before patch checks"
        )
    if touched.submodule:
        _sync_submodule(ascend_path)

    all_ok = True
    ready: list[str] = []
    for patch_file in patch_files:
        log.key_value("patch", str(patch_file))
        if _check_applies(ascend_path, patch_file):
            log.status(True, f"{patch_file.name} applies cleanly")
            ready.append(str(patch_file))
            continue
        # Only reach here when `git apply --check` failed — capture the
        # failure so the log shows the check-then-adjust chain explicitly.
        _, err = _check_applies_with_error(ascend_path, patch_file)
        log.warning(
            f"{patch_file.name} does NOT apply (git apply --check failed): "
            f"{err[-200:]}"
        )
        log.info("AI will adjust hunk positions only (semantics preserved)")
        _adjust_patch_with_ai(ctx, config, ascend_path, patch_file)
        if _check_applies(ascend_path, patch_file):
            log.status(True, f"{patch_file.name} applies after adjustment")
            ready.append(str(patch_file))
        else:
            _, err = _check_applies_with_error(ascend_path, patch_file)
            log.error(
                f"Patch {patch_file.name} still does not apply after "
                "AI adjustment — build will fail to apply it"
            )
            log.error(f"Last check error: {err[-400:]}")
            all_ok = False

    return ctx.copy_with(
        ta_patch_ok=all_ok,
        ta_patch_applied=ready,
        ta_patch_touched_files=touched.parent,
        ta_patch_submodule_files=touched.submodule,
    )


def commit_patch_adjustments(
    ascend_path: Path,
    step_id: str,
    target_commit: str,
    merge_mode: str = "upstream",
) -> bool:
    """Commit the patch-file adjustments made by ``adjust_patches``.

    Runs right after adjustment succeeds and before build, so the
    rebased patches are locked in even if build/test later fails.
    Only files under the patch dir are staged (hard gate).  Returns
    True when a commit was created.
    """
    patch_dir = ascend_path / _TA_PATCH_DIR
    existing, removed = _managed_source_patch_status(ascend_path)
    candidates = [
        f
        for f in existing + removed
        if f.startswith(_TA_PATCH_DIR + "/")
        and (ascend_path / f).resolve().is_relative_to(patch_dir.resolve())
    ]
    if not candidates:
        log.info("No patch-file adjustments to commit")
        return False

    if existing:
        run_git(ascend_path, "add", "--", *existing)
    if removed:
        run_git_no_check(ascend_path, "add", "-u", "--", *removed)
    staged = run_git(ascend_path, "diff", "--cached", "--name-only").strip()
    if not staged:
        return False

    target_short = target_commit[:12] if target_commit else "HEAD"
    target_label = "TA main target" if merge_mode == "ta_main" else "Upstream target"
    msg = (
        f"[Sync](fix) Rebase ascend patches onto merged tree ({step_id})\n\n"
        f"Adjusted hunk positions so the patches apply after the merge.\n"
        f"{target_label}: {target_short}\n"
    )
    try:
        run_git(ascend_path, "commit", "-s", "-m", msg)
        log.status(True, f"Committed patch adjustments ({len(candidates)} file(s))")
        return True
    except Exception as e:
        # Non-fatal: commit_step's add -A at step end will pick them up.
        log.warning(f"Could not commit patch adjustments: {e}")
        return False


def parse_patches(patch_files: list[Path]) -> PatchTouchInfo:
    """Statically derive the files each patch touches (never applies).

    npuir patch paths are submodule-relative (setup.py applies them
    with ``--directory``) and are classified as such.
    """
    info = PatchTouchInfo()
    for patch_file in patch_files:
        in_submodule = patch_file.name.startswith(_NPUIR_PATCH_PREFIX)
        for path in _parse_patch_paths(patch_file):
            target = info.submodule if in_submodule else info.parent
            if path not in target:
                target.append(path)
    log.key_value(
        "touched files",
        f"parent={len(info.parent)}, submodule={len(info.submodule)}",
    )
    return info


def regenerate_npuir_patch(
    ascend_path: Path,
    patch_files: list[Path],
    ctx: WorkflowContext,
    ai_modified_files: list[str],
) -> WorkflowContext:
    """fix-then-regenerate: flow AI fixes on AscendNPU-IR files into
    the npuir patch.

    ALL submodule (AscendNPU-IR) files the AI modified are
    regenerated — npu-ir modifications live in
    ``npuir_adapter_to_llvm_23.patch`` per the project's scheme,
    whether or not the patch covered them before.  Files the npuir
    patch did not touch get a new section appended.  Fixes everywhere
    else (Ascend backend code etc.) are committed normally and never
    touch a patch file.

    Only files the AI actually modified (``ai_modified_files``) are
    considered — the submodule working tree also carries the
    build-applied npuir patch content, which must NOT be regenerated.
    For each hit:

    1. its ``git diff HEAD`` is captured in the submodule repo and
       merged into the npuir patch (the diff naturally contains old
       patch content + the AI fix),
    2. the touched files are restored to HEAD,
    3. the updated npuir patch is validated with ``git apply --check``.

    The workflow NEVER applies the npuir patch itself — the next build
    (setup.py) applies it, and the patch-file edit stays uncommitted
    until the build/tests pass, when ``commit_fixes`` commits it
    together with the other fixes.  Fixes therefore accumulate across
    fix attempts: each round's regeneration builds on the previous
    rounds' patch content, and only the final passing state is
    committed.

    Returns the context with ``ta_patch_submodule_files`` extended by
    any newly covered files (so later restore/exclusion covers them).
    On validation failure the patch-file edits are reverted, the tree
    is restored, and the context is returned unchanged.
    """
    if not patch_files:
        return ctx

    sub_prefix = f"{SUBMODULE_DIR}/"
    hits_submodule = [
        f[len(sub_prefix) :] for f in ai_modified_files if f.startswith(sub_prefix)
    ]
    if not hits_submodule:
        return ctx

    npuir_patches = [p for p in patch_files if p.name.startswith(_NPUIR_PATCH_PREFIX)]
    if not npuir_patches:
        log.warning(
            "AI modified AscendNPU-IR files but no npuir patch is managed — "
            "the build will restore those files and the fixes will be lost"
        )
        return ctx

    log.section("Regenerate npuir Patch From AI Fixes")
    sub_path = ascend_path / SUBMODULE_DIR
    untracked_new: list[str] = []
    for patch_file in npuir_patches:
        sections: dict[str, str] = {}
        for f in hits_submodule:
            diff = run_git_no_check(sub_path, "diff", "HEAD", "--", f).stdout
            if not diff.strip():
                # Likely a brand-new (untracked) file: intent-to-add so
                # the diff shows it as a new-file section.
                run_git_no_check(sub_path, "add", "-N", "--", f)
                diff = run_git_no_check(sub_path, "diff", "HEAD", "--", f).stdout
                if diff.strip():
                    untracked_new.append(f)
            if diff.strip():
                sections[f] = diff
        _replace_patch_sections(patch_file, sections)
        log.info(
            f"Regenerated {patch_file.name} from {len(sections)} AscendNPU-IR file(s)"
        )

    # Restore EVERY file the npuir patch touches — not just the AI's
    # hits — otherwise sections for already-patched files fail the
    # check spuriously.  The next build applies the updated patch.
    to_restore = list(dict.fromkeys(ctx.ta_patch_submodule_files + hits_submodule))
    restore_workspace(ascend_path, [], to_restore)
    if untracked_new:
        # New-file sections cannot apply while the untracked file still
        # exists — drop the file and its intent-to-add index entry so
        # `git apply` can create it fresh from the patch.
        for f in untracked_new:
            (sub_path / f).unlink(missing_ok=True)
        run_git_no_check(sub_path, "reset", "--", *untracked_new)

    # Validation gate: a patch that cannot apply here would fail the
    # build's own apply too, so fail fast with the real error output.
    check_failed: list[str] = []
    for patch_file in npuir_patches:
        ok, err = _check_applies_with_error(ascend_path, patch_file)
        if not ok:
            check_failed.append(f"{patch_file.name}:\n{err}")
    if check_failed:
        log.error(
            "npuir patch does not apply cleanly after regeneration — discarding the fix"
        )
        for detail in check_failed:
            log.error(f"git apply --check failure:\n{detail}")
        revert_patch_files(ascend_path, npuir_patches)
        restore_workspace(ascend_path, [], to_restore)
        return ctx
    log.status(
        True,
        f"Regenerated {len(npuir_patches)} npuir patch file(s) — "
        "the next build will apply them",
    )
    # Extend the touched list so the step-end restore and commit
    # exclusion also cover files the npuir patch did not cover before.
    return ctx.copy_with(ta_patch_submodule_files=to_restore)


def regenerate_source_patch(
    ascend_path: Path,
    patch_files: list[Path],
    ctx: WorkflowContext,
    parent_files: list[str],
) -> WorkflowContext:
    """fix-then-regenerate for parent-repo TA source patches.

    Mirrors ``regenerate_npuir_patch`` for the parent repository:
    restored frontend op files (the deleted-frontend-op strategy) and
    AI fixes on files the parent patches already touch are regenerated
    into the matching ``triton-ascend-*.patch``, the touched sources
    are restored to HEAD, and the updated patches are validated with
    ``git apply --check``.  The workflow NEVER applies the patches
    itself — the next build (setup.py) does, and the patch-file edits
    stay uncommitted until the build/tests pass.

    Returns the context with ``ta_patch_touched_files`` extended by
    any newly covered files (so later restore/exclusion covers them).
    On validation failure the patch-file edits are reverted, the tree
    is restored, and the context is returned unchanged.
    """
    if not patch_files or not parent_files:
        return ctx

    parent_patches = [
        p
        for p in patch_files
        if not p.name.startswith(_NPUIR_PATCH_PREFIX)
        and not p.name.startswith(_LLVM_PATCH_PREFIX)
    ]
    if not parent_patches:
        log.warning(
            "AI restored frontend op files but no parent source patch is "
            "managed — the restored code cannot be preserved via a patch"
        )
        return ctx

    log.section("Regenerate TA Source Patch From AI Fixes")
    sections: dict[Path, dict[str, str]] = {}
    untracked_new: list[str] = []
    for f in parent_files:
        patch_file = _pick_parent_patch(parent_patches, f)
        if patch_file is None:
            continue
        diff = run_git_no_check(ascend_path, "diff", "HEAD", "--", f).stdout
        if not diff.strip():
            # Likely a brand-new (untracked) file: intent-to-add so the
            # diff shows it as a new-file section.
            run_git_no_check(ascend_path, "add", "-N", "--", f)
            diff = run_git_no_check(ascend_path, "diff", "HEAD", "--", f).stdout
            if diff.strip():
                untracked_new.append(f)
        if diff.strip():
            sections.setdefault(patch_file, {})[f] = diff

    for patch_file, secs in sections.items():
        _replace_patch_sections(patch_file, secs)
        log.info(f"Regenerated {patch_file.name} from {len(secs)} parent file(s)")

    # Restore EVERY file the parent patches touch — not just the hits —
    # otherwise sections for already-patched files fail the check
    # spuriously.  The next build applies the updated patches.
    to_restore = list(dict.fromkeys(ctx.ta_patch_touched_files + parent_files))
    restore_workspace(ascend_path, to_restore, [])
    if untracked_new:
        # New-file sections cannot apply while the untracked file still
        # exists — drop the file and its intent-to-add index entry so
        # `git apply` can create it fresh from the patch.
        for f in untracked_new:
            (ascend_path / f).unlink(missing_ok=True)
        run_git_no_check(ascend_path, "reset", "--", *untracked_new)

    # Validation gate: a patch that cannot apply here would fail the
    # build's own apply too, so fail fast with the real error output.
    check_failed: list[str] = []
    for patch_file in sections:
        ok, err = _check_applies_with_error(ascend_path, patch_file)
        if not ok:
            check_failed.append(f"{patch_file.name}:\n{err}")
    if check_failed:
        log.error(
            "TA source patch does not apply cleanly after regeneration — "
            "discarding the fix"
        )
        for detail in check_failed:
            log.error(f"git apply --check failure:\n{detail}")
        revert_patch_files(ascend_path, list(sections))
        restore_workspace(ascend_path, to_restore, [])
        return ctx
    log.status(
        True,
        "Regenerated TA source patch section(s) — the next build will apply them",
    )
    # Extend the touched list so the step-end restore and commit
    # exclusion also cover files the patches did not cover before.
    return ctx.copy_with(ta_patch_touched_files=to_restore)


def regen_ai_fixes(ctx: WorkflowContext, config: TAConfig) -> WorkflowContext:
    """Flow the latest AI fixes into the managed patches.

    Per the project's scheme, AscendNPU-IR fixes live in
    ``npuir_adapter_to_llvm_23.patch``, and restored frontend op files
    (the deleted-frontend-op strategy) live in ``triton-ascend-*.patch``;
    fixes anywhere else are committed normally.  No-op when the last
    ai_fix modified no patch-relevant file.  Must run BEFORE the next
    build — setup.py checks the touched files out to HEAD before
    applying the patches, which wipes fixes left in the source tree.

    The patch-file edits stay in the working tree (scratchpad) until
    the build/tests pass; the workflow never applies the patches itself
    and never commits them from here — ``commit_fixes`` does that with
    the regular fix-commit rules.

    Returns the context with the touched lists extended when the AI
    fixed files the patches did not cover before.
    """
    if not ctx.last_fix_modified_files and not ctx.last_fix_op_restore_files:
        return ctx
    ascend_path = Path(ctx.triton_ascend_path)
    patch_files = resolve_source_patches(ascend_path, config)
    if not patch_files:
        return ctx

    # ── Parent-repo source patch regeneration ──────────────────────────
    # Op restorations always regenerate; AI edits on files the parent
    # patches already touch do too (setup.py wipes them otherwise).
    parent_hits = list(ctx.last_fix_op_restore_files)
    touched_set = set(ctx.ta_patch_touched_files)
    for f in ctx.last_fix_modified_files:
        if f in touched_set and f not in parent_hits:
            parent_hits.append(f)
    if parent_hits:
        ctx = regenerate_source_patch(ascend_path, patch_files, ctx, parent_hits)

    # ── npuir patch regeneration (submodule files) ─────────────────────
    ctx = regenerate_npuir_patch(
        ascend_path, patch_files, ctx, ctx.last_fix_modified_files
    )
    return refresh_patch_touched(ctx, config)


def refresh_patch_touched(
    ctx: WorkflowContext, config: TAConfig
) -> WorkflowContext:
    """Re-parse managed patches and merge their touched files into ctx.

    Needed after AI edits/renames/adds sections in a TA source patch so
    the new patch targets are restored at build end and excluded from
    commits (the patch file carries the change).
    """
    ascend_path = Path(ctx.triton_ascend_path)
    try:
        patch_files = resolve_source_patches(ascend_path, config)
        touched = parse_patches(patch_files)
    except Exception as exc:
        log.warning(f"Could not refresh patch-touched files: {exc}")
        return ctx
    parent = list(dict.fromkeys(ctx.ta_patch_touched_files + touched.parent))
    submodule = list(
        dict.fromkeys(ctx.ta_patch_submodule_files + touched.submodule)
    )
    return ctx.copy_with(
        ta_patch_touched_files=parent,
        ta_patch_submodule_files=submodule,
    )


def restore_workspace(
    ascend_path: Path,
    touched_parent: list[str],
    touched_submodule: list[str],
) -> None:
    """Restore patch-touched files to HEAD (parent repo + submodule).

    The applied patch content is discarded from the working tree — the
    next build re-applies the patches automatically.
    """
    if touched_parent:
        _restore_from_head(ascend_path, touched_parent, "parent repo")
        log.info(f"Restored {len(touched_parent)} patch-touched file(s)")
    if touched_submodule:
        sub_path = ascend_path / SUBMODULE_DIR
        if sub_path.is_dir():
            _restore_from_head(sub_path, touched_submodule, "AscendNPU-IR submodule")
            log.info(
                f"Restored {len(touched_submodule)} patch-touched file(s) in submodule"
            )
    if touched_parent or touched_submodule:
        from TA_main2main_workflow.pipeline.pre_ci import cleanup_temp_files

        cleanup_temp_files(ascend_path)


def _restore_from_head(repo: Path, paths: list[str], label: str) -> None:
    """Restore *paths* to HEAD in *repo* — explicitly, never via the index.

    ``git checkout -- <paths>`` restores from the INDEX, not HEAD:
    stale staged content or leftover ``git add -N`` intent-to-add
    entries silently restore the wrong content, and patches then fail
    their ``git apply --check`` against that stale tree (the fix is
    discarded even though it was mechanically sound).  Restoring with
    an explicit ``HEAD`` also heals the index back to HEAD.

    Paths absent from HEAD (files that exist only via a new-file patch
    section) are removed from the working tree instead — a pathspec
    missing from HEAD makes ``git checkout`` abort the whole command.
    """
    if not paths:
        return
    tracked = set(
        run_git_no_check(repo, "ls-tree", "-r", "--name-only", "HEAD").stdout.split()
    )
    tracked_hits = [f for f in paths if f in tracked]
    missing_hits = [f for f in paths if f not in tracked]
    if tracked_hits:
        result = run_git_no_check(repo, "checkout", "HEAD", "--", *tracked_hits)
        if result.returncode != 0:
            # Loud, not silent: a failed restore leaves stale content
            # that makes every later patch check / commit misbehave.
            log.error(
                f"{label}: restore to HEAD failed — files may still carry "
                f"patch content and later checks will see a stale tree: "
                f"{(result.stderr or result.stdout or '').strip()[-400:]}"
            )
    for f in missing_hits:
        try:
            (repo / f).unlink(missing_ok=True)
        except OSError as e:
            log.warning(f"{label}: could not remove {f}: {e}")
    # Drop any intent-to-add / stale index entries left by regeneration.
    run_git_no_check(repo, "reset", "-q", "--", *paths)


def _managed_source_patch_status(repo: Path) -> tuple[list[str], list[str]]:
    """Return (existing_changed, removed) managed source patch paths.

    Includes untracked new patch files and deletions so version-adapted
    patch renames can be staged/committed.
    """
    raw = run_git_no_check(
        repo, "status", "--porcelain", "--", _TA_PATCH_DIR
    ).stdout
    existing: list[str] = []
    removed: list[str] = []

    def _add(path: str, status: str) -> None:
        path = path.strip().strip('"')
        if not path.startswith(_TA_PATCH_DIR + "/"):
            return
        name = Path(path).name
        if not name.endswith(".patch") or name.startswith(_LLVM_PATCH_PREFIX):
            return
        if "D" in status or not (repo / path).exists():
            if path not in removed:
                removed.append(path)
        elif path not in existing:
            existing.append(path)

    for line in raw.splitlines():
        if len(line) < 4:
            continue
        status = line[:2]
        rest = line[3:].strip().strip('"')
        if " -> " in rest:
            old_path, new_path = rest.split(" -> ", 1)
            _add(old_path, "D")
            _add(new_path, "A")
        else:
            _add(rest, status)
    return sorted(existing), sorted(removed)


def stage_managed_source_patches(repo: Path) -> list[str]:
    """Stage changed managed source patch files (incl. new/deleted renames)."""
    existing, removed = _managed_source_patch_status(repo)
    if existing:
        run_git(repo, "add", "--", *existing)
    if removed:
        run_git_no_check(repo, "add", "-u", "--", *removed)
    return sorted(set(existing + removed))


def dirty_source_patch_paths(ascend_path: Path) -> list[str]:
    """Repo-root-relative managed source patch files with uncommitted edits.

    All ``third_party/ascend/patch/*.patch`` files except the LLVM
    patches (those are managed exclusively by the IR patch flow and are
    never regenerated here), including newly added or deleted files from
    patch renames.  Used by ``commit_fixes`` to make sure the accumulated
    AI fixes / patch version adaptations land in the fix commit even when
    the AI's commit whitelist missed them.
    """
    existing, removed = _managed_source_patch_status(ascend_path)
    return sorted(set(existing + removed))


def revert_patch_files(ascend_path: Path, patch_files: list[Path]) -> None:
    """Discard uncommitted edits to the patch files themselves."""
    changed = _diff_names(ascend_path)
    dirty = [
        str(p.relative_to(ascend_path))
        for p in patch_files
        if str(p.relative_to(ascend_path)) in changed
    ]
    if dirty:
        run_git_no_check(ascend_path, "checkout", "--", *dirty)
        log.info(f"Reverted {len(dirty)} patch file(s) to HEAD")


def exclude_patch_files_from_index(
    ascend_path: Path,
    touched_parent: list[str],
    touched_submodule: list[str],
) -> None:
    """Unstage patch-touched changes so commits keep the tree clean.

    Defensive fallback for commits that use ``git add -A``: the
    working tree may carry applied patch content, which must never
    enter a commit.

    NOTE: the parent-index gitlink entry for the submodule is NOT
    unstaged here — a merge may legitimately move the submodule
    pointer and that change must reach the commit.  ``git add -A``
    does not stage submodule worktree dirt anyway (only pointer
    changes), so leaving the gitlink staged is always safe.
    """
    if touched_parent:
        run_git_no_check(ascend_path, "restore", "--staged", "--", *touched_parent)
    if touched_submodule:
        # Only the submodule's own index needs defense — for the
        # (removed) commit_submodule path.
        sub_path = ascend_path / SUBMODULE_DIR
        if sub_path.is_dir():
            run_git_no_check(sub_path, "restore", "--staged", "--", *touched_submodule)
    if touched_parent or touched_submodule:
        log.info("Excluded patch-touched changes from the index")


# ═══════════════════════════════════════════════════════════════════════════
# Internal helpers
# ═══════════════════════════════════════════════════════════════════════════


def _check_applies(ascend_path: Path, patch_file: Path) -> bool:
    """Return True if *patch_file* applies cleanly to the current tree."""
    ok, _ = _check_applies_with_error(ascend_path, patch_file)
    return ok


def _check_applies_with_error(ascend_path: Path, patch_file: Path) -> tuple[bool, str]:
    """Like ``_check_applies`` but also returns git's error output.

    npuir patches are checked against an LF-normalized copy of the
    touched AscendNPU-IR files, mirroring the build's apply path
    (setup_patch.py::_apply_npuir_patch LF-normalizes the submodule
    files before applying).  The pristine submodule can carry CRLF files
    (root CMakeLists.txt is CRLF at HEAD), so a literal check would fail
    on line endings alone and patch_fix would then "fix" the patch in a
    way that breaks the real build apply.
    """
    if patch_file.name.startswith(_NPUIR_PATCH_PREFIX):
        return _check_npuir_applies_lf(ascend_path, patch_file)
    result = run_git_no_check(ascend_path, "apply", "--check", str(patch_file))
    return result.returncode == 0, (result.stderr or result.stdout or "").strip()


def _check_npuir_applies_lf(ascend_path: Path, patch_file: Path) -> tuple[bool, str]:
    """``git apply --check`` for an npuir patch against LF-normalized files.

    Mirrors the build: setup_patch.py::_apply_npuir_patch converts the
    touched AscendNPU-IR files CRLF→LF and applies the patch with
    ``--directory`` from the repo root.  The touched files are copied
    (LF-normalized) into a temp tree and checked there, so the pristine
    submodule is never mutated and the result matches what the real
    build apply will do.
    """
    sub_path = ascend_path / SUBMODULE_DIR
    if not sub_path.is_dir():
        return False, "AscendNPU-IR submodule directory missing"
    touched = list(dict.fromkeys(_parse_patch_paths(patch_file)))
    # Rename sections need the old (a/) side present too.
    for old in _parse_patch_old_paths(patch_file):
        if old not in touched:
            touched.append(old)
    if not touched:
        return False, "patch touches no AscendNPU-IR files"
    import tempfile

    with tempfile.TemporaryDirectory(prefix="ta-npuir-check-") as tmp:
        prefix = Path(tmp) / SUBMODULE_DIR
        for rel in touched:
            src = sub_path / rel
            if not src.is_file():
                continue
            dst = prefix / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(src.read_bytes().replace(b"\r\n", b"\n"))
        result = run_git_no_check(
            Path(tmp),
            "apply",
            "--check",
            "--directory",
            SUBMODULE_DIR,
            str(patch_file),
        )
        return result.returncode == 0, (result.stderr or result.stdout or "").strip()


def _sync_submodule(ascend_path: Path) -> bool:
    """Restore the AscendNPU-IR submodule working tree to its HEAD.

    The build (setup.py) applies the npuir patch directly into the
    submodule working tree; older runs never reverted it, so a fresh
    run can start with stale patch content.  Patch checks must run
    against the pristine submodule content (the recorded gitlink) —
    otherwise every hunk fails spuriously and the AI "adjusts" a
    patch that is actually fine.

    Returns True when the submodule is usable afterwards.
    """
    sub = ascend_path / SUBMODULE_DIR
    if not sub.is_dir():
        log.warning("AscendNPU-IR submodule directory missing")
        return False
    if not (sub / ".git").exists():
        log.info("AscendNPU-IR submodule not initialized — trying init")
        run_git_no_check(
            ascend_path, "submodule", "update", "--init", "--", SUBMODULE_DIR
        )
    if not (sub / ".git").exists():
        log.error("AscendNPU-IR submodule unavailable — npuir patch checks will fail")
        return False
    status = run_git_no_check(sub, "status", "--porcelain")
    if status.stdout.strip():
        log.warning(
            "AscendNPU-IR working tree is dirty (stale build-applied patch "
            "content?) — restoring to HEAD before patch checks"
        )
        run_git_no_check(sub, "checkout", "-f", "HEAD")
    return True


def _diff_names(ascend_path: Path) -> set[str]:
    """Repo-root-relative paths with uncommitted changes."""
    raw = run_git(ascend_path, "diff", "--name-only").strip()
    return {f for f in raw.splitlines() if f}


def _parse_patch_paths(patch_file: Path) -> list[str]:
    """Extract target paths from git-diff patch headers (static)."""
    text = patch_file.read_text(encoding="utf-8", errors="replace")
    paths: list[str] = []
    for m in re.finditer(r"^diff --git a/(\S+) b/(\S+)$", text, re.MULTILINE):
        b_path = m.group(2)
        if b_path != "/dev/null":
            paths.append(b_path)
    if not paths:
        # Plain unified diff fallback: the --- a/<path> side.
        for m in re.finditer(r"^--- a/(\S+)$", text, re.MULTILINE):
            if m.group(1) != "/dev/null":
                paths.append(m.group(1))
    return paths


def _parse_patch_old_paths(patch_file: Path) -> list[str]:
    """Extract the ``a/`` (old-side) target paths from git-diff headers."""
    text = patch_file.read_text(encoding="utf-8", errors="replace")
    paths: list[str] = []
    for m in re.finditer(r"^diff --git a/(\S+) b/(\S+)$", text, re.MULTILINE):
        a_path = m.group(1)
        if a_path != "/dev/null":
            paths.append(a_path)
    return paths


def _pick_parent_patch(parent_patches: list[Path], path: str) -> Path | None:
    """Choose the parent patch that should carry *path*'s section.

    Prefers the patch that already has a section for the path; otherwise
    the main patch (a non-dev ``triton-ascend-*.patch``); otherwise the
    first candidate.
    """
    for p in parent_patches:
        if path in _parse_patch_paths(p):
            return p
    for p in parent_patches:
        if "-dev" not in p.name:
            return p
    return parent_patches[0] if parent_patches else None


def _replace_patch_sections(patch_file: Path, sections: dict[str, str]) -> None:
    """Replace/append per-file sections inside *patch_file*."""
    text = patch_file.read_text(encoding="utf-8", errors="replace")
    for path, new_diff in sections.items():
        if not new_diff.strip():
            log.warning(f"Empty diff for {path} — skipping section replacement")
            continue
        text = _replace_one_section(text, path, new_diff)
    patch_file.write_text(text, encoding="utf-8")


def _replace_one_section(text: str, path: str, new_diff: str) -> str:
    """Replace the ``diff --git a/<path> b/<path>`` section in *text*."""
    pattern = re.compile(
        rf"^diff --git a/{re.escape(path)} b/{re.escape(path)}[ \t]*$.*?"
        rf"(?=^diff --git |\Z)",
        re.MULTILINE | re.DOTALL,
    )
    new_section = new_diff.rstrip("\n") + "\n"
    if pattern.search(text):
        return pattern.sub(lambda _: new_section, text, count=1)
    # New file section: append at the end.
    return text.rstrip("\n") + "\n\n" + new_section


def _adjust_patch_with_ai(
    ctx: WorkflowContext,
    config: TAConfig,
    ascend_path: Path,
    patch_file: Path,
) -> None:
    """AI-adjust hunk positions in *patch_file* until ``git apply --check`` passes.

    The AI is instructed to change ONLY hunk line numbers/context so the
    patch applies to the merged tree — never the semantic content.
    """
    if config.skip_ai_analysis:
        log.warning(f"SKIP_AI_ANALYSIS=true — cannot adjust patch {patch_file.name}")
        return

    step = ctx.steps[ctx.current_step] if ctx.current_step < len(ctx.steps) else None
    step_id = step["id"] if step else "step-0"
    step_dir = WORKSPACE_DIR / STEPS_DIR / step_id
    step_dir.mkdir(parents=True, exist_ok=True)

    for attempt in range(1, _MAX_ADJUST_RETRIES + 1):
        ok, err = _check_applies_with_error(ascend_path, patch_file)
        if ok:
            log.status(True, f"{patch_file.name} applies after adjustment")
            return

        log.header(
            f"Adjust Patch {patch_file.name} — attempt {attempt}/{_MAX_ADJUST_RETRIES}"
        )
        fix_dir = (
            WORKSPACE_DIR / "fixes" / f"{step_id}-patch-{patch_file.stem}-{attempt}"
        )
        fix_dir.mkdir(parents=True, exist_ok=True)
        try:
            result = run_opencode_adapter(
                {
                    "step_id": f"{step_id}-patch-{attempt}",
                    "previous_step_id": "",
                    "previous_step_summary_path": "",
                    "is_last_step": "true",
                    "step_dir": str(step_dir),
                    "fix_dir": str(fix_dir),
                    "conflict_dir": "",
                    "ascend_path": str(ascend_path),
                    "triton_path": ctx.triton_ascend_path,
                    "reference_dir": _REF,
                    "mode": "patch_fix",
                    "patch_file": str(patch_file),
                    "apply_error": err[-4000:],
                    "merge_mode": ctx.merge_mode,
                    "base_rev": ctx.step_start_ascend_head,
                    "error_logs": json.dumps([str(patch_file)], ensure_ascii=False),
                    "target_commit": ctx.target_commit,
                    "step_index": f"{ctx.current_step + 1}/{ctx.total_steps}",
                    "ascend_npu_ir_fix": "false",
                    "ascend_npu_ir_compat_ref": "",
                    "llvm_project_path": str(config.llvm_project),
                }
            )
            log.ai_result(
                bool(result.modified_files),
                result.modified_files,
                (result.step_summary or "")[:500],
            )
        except Exception as exc:
            log.error(f"AI patch adjustment failed: {exc}")

    log.error(
        f"Patch {patch_file.name} could not be adjusted after "
        f"{_MAX_ADJUST_RETRIES} attempts"
    )
