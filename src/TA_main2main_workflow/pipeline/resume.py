"""Resume support: checkpoint tracking + git/artifact probing.

Every run (with or without ``TA_RESUME``) records its progress in
``workspace/resume_state.json``.  When ``TA_RESUME=true``, the workflow
loads that checkpoint, validates it against the current work branch
(git history + working-tree fingerprints + generated artifacts) and
resumes the current step from the first incomplete phase.

Design principles
-----------------
- **Never trust the checkpoint blindly.**  A phase is only skipped when
  its recorded proof still matches the repo: the step's upstream commit
  is an ancestor of the work branch, the recorded HEAD is still an
  ancestor, the working-tree fingerprint (HEAD + tracked diff +
  submodule diff) is unchanged for build/test phases, or the relevant
  artifact (LLVM install hash, LLVM patch hash, setup_ascend.py hash)
  still matches.
- **Never modify completed step results.**  Probing is read-only.  The
  checkpoint itself lives under ``workspace/`` and is written atomically.
- **Fallback for branches without a checkpoint.**  When no usable
  checkpoint exists, completed steps are inferred from git alone:
  steps whose merge is followed by a later step's merge (or which have
  a ``commit_step`` marker commit) are complete; the last merged step
  is treated as merged-only and re-enters from the cacheable phases.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path
from typing import Any

from TA_main2main_workflow.utils import (
    WORKSPACE_DIR,
    RESUME_STATE_FILE,
    STEPS_DIR,
)
from TA_main2main_workflow.utils.config import TAConfig
from TA_main2main_workflow.utils.context import WorkflowContext
from TA_main2main_workflow.utils.git import run_git, run_git_no_check
from TA_main2main_workflow.utils.logging import get_logger

log = get_logger(__name__)

STATE_VERSION = 1

# Ordered per-step phases.  A phase may only be skipped when all phases
# before it are also complete (the flow walks the list in order).
PHASES = [
    "merged",
    "setup_synced",
    "patches_adjusted",
    "ir_llvm_ready",
    "build_passed",
    "llvm20compat_passed",
    "test_passed",
]

# Phases whose validity depends on the exact working-tree content (build
# output / test results correspond to the tree that was built/tested).
_FINGERPRINT_PHASES = {
    "build_passed",
    "llvm20compat_passed",
    "test_passed",
}


def phase_rank(phase: str | None) -> int:
    """Return the ordering index of *phase*; ``start``/None => -1."""
    if not phase or phase == "start":
        return -1
    try:
        return PHASES.index(phase)
    except ValueError:
        return -1


# ═══════════════════════════════════════════════════════════════════════════
# State persistence
# ═══════════════════════════════════════════════════════════════════════════


def state_path() -> Path:
    return WORKSPACE_DIR / RESUME_STATE_FILE


def load_state() -> dict | None:
    p = state_path()
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        log.warning(f"Resume: could not parse {p}: {exc}")
        return None
    if not isinstance(data, dict) or data.get("version") != STATE_VERSION:
        log.warning(f"Resume: unsupported checkpoint version in {p}")
        return None
    return data


def save_state(state: dict) -> None:
    p = state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(
        json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    os.replace(tmp, p)


# ═══════════════════════════════════════════════════════════════════════════
# Git / artifact probes
# ═══════════════════════════════════════════════════════════════════════════


def current_branch(repo: Path) -> str:
    r = run_git_no_check(repo, "branch", "--show-current")
    return r.stdout.strip() if r.returncode == 0 else ""


def head_sha(repo: Path) -> str:
    r = run_git_no_check(repo, "rev-parse", "HEAD")
    return r.stdout.strip() if r.returncode == 0 else ""


def is_ancestor(repo: Path, ancestor: str, descendant: str = "HEAD") -> bool:
    if not ancestor:
        return False
    return (
        run_git_no_check(
            repo, "merge-base", "--is-ancestor", ancestor, descendant
        ).returncode
        == 0
    )


def merge_head(repo: Path) -> str:
    r = run_git_no_check(repo, "rev-parse", "--verify", "-q", "MERGE_HEAD")
    return r.stdout.strip() if r.returncode == 0 else ""


def merge_in_progress(repo: Path, step: dict) -> bool:
    mh = merge_head(repo)
    if not mh:
        return False
    end = step.get("end_commit", "")
    return mh == end or is_ancestor(repo, mh, end)


def unmerged_files(repo: Path) -> list[str]:
    r = run_git_no_check(repo, "diff", "--name-only", "--diff-filter=U")
    return [ln for ln in r.stdout.splitlines() if ln.strip()]


def derive_step_start_head(repo: Path, step: dict) -> str:
    """Find the pre-merge HEAD for *step* from its merge commit.

    The workflow merges with ``--no-ff``, so the merge commit in the
    first-parent chain has ``step['end_commit']`` as a parent and its
    first parent is the step-start HEAD.
    """
    end = step.get("end_commit", "")
    if not end:
        return ""
    out = run_git_no_check(
        repo, "log", "--first-parent", "--format=%H %P", "-n", "1000"
    ).stdout
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 3 and end in parts[1:]:
            return parts[1]
    return ""


def branch_exists(repo: Path, name: str) -> bool:
    if not name:
        return False
    return (
        run_git_no_check(
            repo, "rev-parse", "--verify", "-q", f"refs/heads/{name}"
        ).returncode
        == 0
    )


def resolve_resume_branch(repo: Path, config: TAConfig) -> str:
    """Determine which work branch a resumed run should continue on."""
    cur = current_branch(repo)
    if cur and cur != config.base_branch:
        return cur

    state = load_state()
    candidate = (state or {}).get("work_branch", "")
    if candidate and branch_exists(repo, candidate):
        if cur != candidate:
            _checkout_branch(repo, candidate)
        return candidate

    out = run_git_no_check(
        repo,
        "for-each-ref",
        "--sort=-committerdate",
        "--format=%(refname:short)",
        "refs/heads/sync/main2main-*",
    ).stdout
    branches = [ln.strip() for ln in out.splitlines() if ln.strip()]
    if branches:
        candidate = branches[0]
        log.warning(
            f"Resume: no saved work branch; using most recent work branch '{candidate}'"
        )
        if cur != candidate:
            _checkout_branch(repo, candidate)
        return candidate

    raise RuntimeError(
        "TA_RESUME=true requires an existing work branch. "
        f"Current branch is '{cur or '(detached)'}' "
        f"(base branch: '{config.base_branch}') and no sync/main2main-* "
        "branch was found. Checkout the work branch, or unset TA_RESUME."
    )


def _checkout_branch(repo: Path, branch: str) -> None:
    dirty = run_git_no_check(repo, "status", "--porcelain").stdout.strip()
    if dirty:
        raise RuntimeError(
            f"TA_RESUME=true: cannot switch from '{current_branch(repo)}' to "
            f"work branch '{branch}' because the working tree is dirty. "
            "Commit/stash or checkout the work branch manually first."
        )
    log.info(f"Resume: checking out work branch '{branch}'")
    run_git(repo, "checkout", branch)


def cached_metadata(work_branch: str = "") -> dict[str, str]:
    """Metadata cached by a previous run (checkpoint + detect.json).

    When *work_branch* is given, ignore checkpoint metadata that belongs
    to a different branch.
    """
    meta: dict[str, str] = {}
    state = load_state()
    state_ok = bool(state)
    if state and work_branch:
        sw = state.get("work_branch", "")
        if sw and sw != work_branch:
            state_ok = False
    if state_ok and state:
        for key in ("work_branch", "ascend_head", "target_commit", "merge_mode"):
            if state.get(key):
                meta[key] = state[key]
    detect_file = WORKSPACE_DIR / "detect.json"
    if detect_file.exists():
        try:
            data = json.loads(detect_file.read_text(encoding="utf-8"))
        except Exception:
            data = {}
        if data and (state_ok or state is None):
            if not meta.get("target_commit") and data.get("target_commit"):
                meta["target_commit"] = data["target_commit"]
            if not meta.get("ascend_head") and data.get("ascend_head"):
                meta["ascend_head"] = data["ascend_head"]
    return meta


def _read_llvm_hash_safe(repo: Path) -> str:
    from TA_main2main_workflow.utils.llvm_hash import read_llvm_hash

    try:
        return read_llvm_hash(repo)
    except Exception:
        return ""


def _file_hash(path: Path) -> str:
    if not path.is_file():
        return ""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def _llvm_patch_hash(repo: Path) -> str:
    patch_dir = repo / "third_party/ascend/patch"
    files = (
        sorted(patch_dir.glob("llvm_patch_*.patch")) if patch_dir.exists() else []
    )
    h = hashlib.sha256()
    for p in files:
        h.update(p.name.encode("utf-8"))
        h.update(b"\0")
        try:
            h.update(p.read_bytes())
        except OSError:
            pass
    return h.hexdigest()


def tree_fingerprint(repo: Path) -> str:
    """Hash of HEAD + tracked working-tree state (+ submodule diff).

    Survives unrelated untracked runtime artifacts while changing if
    tracked source content, index state or submodule contents change.
    """
    from TA_main2main_workflow.utils.submodule import SUBMODULE_DIR

    head = head_sha(repo)
    status = run_git_no_check(
        repo, "status", "--porcelain", "--untracked-files=no"
    ).stdout
    diff = run_git_no_check(repo, "diff", "HEAD").stdout
    sub_diff = ""
    sub_path = repo / SUBMODULE_DIR
    if (sub_path / ".git").exists():
        sub_diff = run_git_no_check(sub_path, "diff", "HEAD").stdout
    h = hashlib.sha256()
    for part in (head, status, diff, sub_diff):
        h.update(part.encode("utf-8", errors="replace"))
        h.update(b"\0")
    return h.hexdigest()


def _steps_fingerprint(steps: list[dict]) -> str:
    sig = [
        (s.get("id"), s.get("start_commit"), s.get("end_commit")) for s in steps
    ]
    return hashlib.sha256(
        json.dumps(sig, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _step_commit_exists(repo: Path, step: dict) -> bool:
    """Probe for commit_step's marker commit on the work branch."""
    step_id = step.get("id", "")
    end_short = step.get("end_commit", "")[:12]
    if not step_id or not end_short:
        return False
    out = run_git_no_check(
        repo, "log", "--first-parent", "--format=%s", "-n", "500"
    ).stdout
    needles = (
        f"Merge upstream commits for step {step_id}(",
        f"Merge TA main commits for step {step_id}(",
    )
    return any(
        any(needle in line for needle in needles) and end_short in line
        for line in out.splitlines()
    )


def _merge_result_path(step: dict) -> Path:
    return WORKSPACE_DIR / STEPS_DIR / step["id"] / "merge_result.json"


def _read_merge_result_conflicts(step: dict) -> list[str]:
    p = _merge_result_path(step)
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return []
    files = data.get("conflict_files", [])
    return list(files) if isinstance(files, list) else []


# ═══════════════════════════════════════════════════════════════════════════
# State helpers
# ═══════════════════════════════════════════════════════════════════════════


def _new_state(ctx: WorkflowContext, config: TAConfig) -> dict[str, Any]:
    repo = ctx.ascend_path
    branch = ctx.work_branch or current_branch(repo)
    if branch == config.base_branch:
        branch = ""
    return {
        "version": STATE_VERSION,
        "work_branch": branch,
        "ascend_head": ctx.ascend_head,
        "target_commit": ctx.target_commit,
        "merge_mode": ctx.merge_mode,
        "steps_signature": _steps_fingerprint(ctx.steps) if ctx.steps else "",
        "current_step": ctx.current_step,
        "phases": {},
        "step_start_head": ctx.step_start_ascend_head,
        "pipeline": "",
        "completed_steps": [],
        "counters": {
            "conflict_files_resolved": ctx.conflict_files_resolved,
            "build_fix_count": ctx.build_fix_count,
            "test_fix_count": ctx.test_fix_count,
        },
        "baseline_llvm_done": False,
        "baseline_llvm_hash": "",
        "finalized": False,
        "finalized_head": "",
        "pr_url": "",
    }


def _load_or_create(ctx: WorkflowContext, config: TAConfig) -> dict[str, Any]:
    state = load_state()
    if state is None:
        state = _new_state(ctx, config)
    _sync_metadata(state, ctx, config, ctx.ascend_path)
    return state


def _sync_metadata(
    state: dict, ctx: WorkflowContext, config: TAConfig, repo: Path
) -> None:
    branch = ctx.work_branch or current_branch(repo)
    if branch and branch != config.base_branch:
        state["work_branch"] = branch
    if ctx.ascend_head:
        state["ascend_head"] = ctx.ascend_head
    if ctx.target_commit:
        state["target_commit"] = ctx.target_commit
    if ctx.merge_mode:
        state["merge_mode"] = ctx.merge_mode
    if ctx.steps and not state.get("steps_signature"):
        state["steps_signature"] = _steps_fingerprint(ctx.steps)
    state["current_step"] = ctx.current_step


def _counters(ctx: WorkflowContext) -> dict[str, int]:
    return {
        "conflict_files_resolved": ctx.conflict_files_resolved,
        "build_fix_count": ctx.build_fix_count,
        "test_fix_count": ctx.test_fix_count,
    }


def start_fresh_run(ctx: WorkflowContext, config: TAConfig) -> None:
    """Reset the checkpoint for a brand-new (non-resume) run.

    Also wipes per-step artifacts (``steps/<step_id>/`` analysis.md,
    step_summary.md, review.md, build/test logs, opencode transcripts) left
    by a previous run, so a fresh run never feeds stale context to the AI.
    Resume runs are unaffected — they go through ``initialize_resume``.
    """
    steps_dir = WORKSPACE_DIR / STEPS_DIR
    if steps_dir.exists():
        shutil.rmtree(steps_dir, ignore_errors=True)
    steps_dir.mkdir(parents=True, exist_ok=True)
    save_state(_new_state(ctx, config))


def mark_step_start(ctx: WorkflowContext, config: TAConfig, head: str) -> None:
    state = _load_or_create(ctx, config)
    state["step_start_head"] = head
    save_state(state)


def mark_phase(
    ctx: WorkflowContext,
    config: TAConfig,
    phase: str,
    extra: dict[str, Any] | None = None,
) -> None:
    """Record that *phase* completed for the current step."""
    repo = ctx.ascend_path
    state = _load_or_create(ctx, config)
    rec: dict[str, Any] = {
        "head": head_sha(repo),
        "counters": _counters(ctx),
    }
    if phase in _FINGERPRINT_PHASES:
        rec["fingerprint"] = tree_fingerprint(repo)
    if phase == "merged":
        rec["conflict_files"] = list(ctx.conflict_files)
    elif phase == "setup_synced":
        rec["setup_ascend_hash"] = _file_hash(repo / "setup_ascend.py")
    elif phase == "ir_llvm_ready":
        rec["llvm_hash"] = _read_llvm_hash_safe(repo)
        rec["llvm_patch_hash"] = _llvm_patch_hash(repo)
    if extra:
        rec.update(extra)
    phases = state.setdefault("phases", {})
    phases[phase] = rec
    rank = phase_rank(phase)
    for p in list(phases):
        if phase_rank(p) > rank:
            del phases[p]
    save_state(state)


def set_pipeline(ctx: WorkflowContext, config: TAConfig, pipeline: str) -> None:
    state = _load_or_create(ctx, config)
    state["pipeline"] = pipeline
    save_state(state)


def get_pipeline(ctx: WorkflowContext, config: TAConfig) -> str:
    state = load_state()
    if not state:
        return ""
    if state.get("current_step") != ctx.current_step:
        return ""
    return state.get("pipeline", "") or ""


def complete_step(
    ctx: WorkflowContext,
    config: TAConfig,
    step: dict,
    detail: dict,
    desc: str,
) -> None:
    """Record a finished step and advance the checkpoint cursor."""
    repo = ctx.ascend_path
    state = _load_or_create(ctx, config)
    record = {
        "id": step["id"],
        "step_index": ctx.current_step + 1,
        "step": {
            "id": step["id"],
            "commit_count": step.get("commit_count", 0),
            "end_commit": step.get("end_commit", ""),
            "source_changed_lines": step.get("source_changed_lines", 0),
            "reason": step.get("reason", "line_budget"),
        },
        "detail": detail,
        "desc": desc,
        "head": head_sha(repo),
    }
    completed = list(state.get("completed_steps") or [])
    # Replace/truncate any stale suffix at or after this step.
    completed = completed[: ctx.current_step]
    while len(completed) < ctx.current_step:
        completed.append({})
    completed.append(record)
    state["completed_steps"] = completed
    state["current_step"] = ctx.current_step + 1
    state["phases"] = {}
    state["step_start_head"] = ""
    state["pipeline"] = ""
    state["counters"] = _counters(ctx)
    save_state(state)


def mark_baseline_llvm(ctx: WorkflowContext, config: TAConfig) -> None:
    from TA_main2main_workflow.utils.llvm_hash import (
        llvm_hash_at_rev,
        read_llvm_hash,
    )

    repo = ctx.ascend_path
    try:
        base_hash = (
            llvm_hash_at_rev(repo, ctx.ascend_head)
            if ctx.ascend_head
            else read_llvm_hash(repo)
        )
    except Exception:
        base_hash = ""
    state = _load_or_create(ctx, config)
    state["baseline_llvm_done"] = True
    state["baseline_llvm_hash"] = base_hash
    save_state(state)


def baseline_llvm_ready(ctx: WorkflowContext, config: TAConfig) -> bool:
    """Probe whether baseline LLVM was already built for this run."""
    if config.skip_baseline_llvm:
        return True
    from TA_main2main_workflow.utils.llvm_hash import (
        llvm_hash_at_rev,
        read_llvm_hash,
    )

    repo = ctx.ascend_path
    try:
        base_hash = (
            llvm_hash_at_rev(repo, ctx.ascend_head)
            if ctx.ascend_head
            else read_llvm_hash(repo)
        )
    except Exception:
        base_hash = ""
    if not base_hash:
        return False
    installed = config.llvm_install / ".llvm_hash"
    try:
        if installed.is_file():
            return installed.read_text(encoding="utf-8").strip() == base_hash
    except OSError:
        pass
    state = load_state()
    return bool(
        state
        and state.get("baseline_llvm_done")
        and state.get("baseline_llvm_hash") == base_hash
    )


def mark_finalized(ctx: WorkflowContext, config: TAConfig) -> None:
    state = _load_or_create(ctx, config)
    state["finalized"] = True
    state["finalized_head"] = head_sha(ctx.ascend_path)
    save_state(state)


def finalize_done(ctx: WorkflowContext, config: TAConfig) -> bool:
    if not config.resume:
        return False
    state = load_state()
    if not state or not state.get("finalized"):
        return False
    if state.get("finalized_head") != head_sha(ctx.ascend_path):
        return False
    return (WORKSPACE_DIR / "final_summary.md").exists() and (
        WORKSPACE_DIR / "final_target.patch"
    ).exists()


def mark_pr_url(ctx: WorkflowContext, config: TAConfig, pr_url: str) -> None:
    state = _load_or_create(ctx, config)
    state["pr_url"] = pr_url
    save_state(state)


def get_pr_url(ctx: WorkflowContext, config: TAConfig) -> str:
    if not config.resume:
        return ""
    state = load_state()
    return (state or {}).get("pr_url", "") or ""


# ═══════════════════════════════════════════════════════════════════════════
# Phase validity / resume initialization
# ═══════════════════════════════════════════════════════════════════════════


def _phase_record_valid(
    ctx: WorkflowContext,
    config: TAConfig,
    repo: Path,
    step: dict,
    phase: str,
    rec: dict,
) -> bool:
    if not isinstance(rec, dict):
        return False
    if not is_ancestor(repo, step.get("end_commit", ""), "HEAD"):
        return False
    if phase == "merged":
        return True
    if phase == "setup_synced":
        return _file_hash(repo / "setup_ascend.py") == rec.get(
            "setup_ascend_hash", "\x00"
        )
    if phase == "patches_adjusted":
        rec_head = rec.get("head", "")
        return bool(rec_head) and is_ancestor(repo, rec_head, "HEAD")
    if phase == "ir_llvm_ready":
        if rec.get("llvm_hash") != _read_llvm_hash_safe(repo):
            return False
        if rec.get("llvm_patch_hash") != _llvm_patch_hash(repo):
            return False
        installed = config.llvm_install / ".llvm_hash"
        try:
            if installed.is_file():
                installed_hash = installed.read_text(encoding="utf-8").strip()
                if installed_hash != rec.get("llvm_hash", ""):
                    return False
        except OSError:
            pass
        return True
    if phase in _FINGERPRINT_PHASES:
        if rec.get("head") != head_sha(repo):
            return False
        return rec.get("fingerprint") == tree_fingerprint(repo)
    return False


def _highest_valid_phase(
    ctx: WorkflowContext,
    config: TAConfig,
    repo: Path,
    step: dict,
    phases: dict,
) -> str | None:
    for p in reversed(PHASES):
        rec = phases.get(p)
        if rec is not None and _phase_record_valid(
            ctx, config, repo, step, p, rec
        ):
            return p
    return None


def _validate_completed_records(
    state: dict, ctx: WorkflowContext, repo: Path
) -> list[dict]:
    raw = state.get("completed_steps") or []
    valid: list[dict] = []
    for i, rec in enumerate(raw):
        if not isinstance(rec, dict) or not rec:
            break
        step = ctx.steps[i] if i < len(ctx.steps) else None
        if step is None:
            break
        rec_step = rec.get("step") or {}
        if rec_step.get("id") and rec_step.get("id") != step.get("id"):
            log.warning(
                f"Resume: checkpoint step {i} id mismatch "
                f"({rec_step.get('id')} != {step.get('id')}) — truncating"
            )
            break
        end = step.get("end_commit", "")
        if not is_ancestor(repo, end, "HEAD"):
            log.warning(
                f"Resume: checkpoint step {step.get('id')} merge is not in "
                "current branch history — truncating"
            )
            break
        valid.append(rec)
    return valid


def _reconstruct_record(
    ctx: WorkflowContext, step: dict, index: int
) -> dict:
    """Minimal record for a step completed before checkpointing existed."""
    detail = {
        "step_id": step["id"],
        "step_index": index + 1,
        "commits": step.get("commit_count", 0),
        "end_commit": step.get("end_commit", "")[:12],
        "source_lines": step.get("source_changed_lines", 0),
        "conflict_files": 0,
        "build_fixes": 0,
        "test_fixes": 0,
        "retries": 0,
        "reason": step.get("reason", "line_budget"),
    }
    desc = (
        f"✅ **{step['id']}**: {step.get('commit_count', 0)} commits, "
        f"end_commit=`{step.get('end_commit', '')[:12]}`, "
        f"source lines={step.get('source_changed_lines', '?')}, "
        f"reason={step.get('reason', 'line_budget')}"
    )
    return {
        "id": step["id"],
        "step_index": index + 1,
        "step": {
            "id": step["id"],
            "commit_count": step.get("commit_count", 0),
            "end_commit": step.get("end_commit", ""),
            "source_changed_lines": step.get("source_changed_lines", 0),
            "reason": step.get("reason", "line_budget"),
        },
        "detail": detail,
        "desc": desc,
        "head": head_sha(ctx.ascend_path),
    }


def _state_matches_run(
    state: dict | None,
    ctx: WorkflowContext,
    config: TAConfig,
    repo: Path,
) -> bool:
    if not state or state.get("version") != STATE_VERSION:
        return False
    sw = state.get("work_branch", "")
    cur = ctx.work_branch or current_branch(repo)
    if sw and cur and sw != cur:
        log.warning(
            f"Resume: checkpoint work branch '{sw}' does not match current "
            f"branch '{cur}' — ignoring checkpoint"
        )
        return False
    st = state.get("target_commit", "")
    if st and ctx.target_commit and st != ctx.target_commit:
        log.warning(
            f"Resume: checkpoint target {st[:12]} does not match resolved "
            f"target {ctx.target_commit[:12]} — ignoring checkpoint"
        )
        return False
    sa = state.get("ascend_head", "")
    if sa and ctx.ascend_head and sa != ctx.ascend_head:
        log.warning(
            "Resume: checkpoint ascend_head does not match current base "
            "head — ignoring checkpoint"
        )
        return False
    sm = state.get("merge_mode", "")
    if sm and ctx.merge_mode and sm != ctx.merge_mode:
        log.warning(
            f"Resume: checkpoint merge_mode '{sm}' != '{ctx.merge_mode}' — "
            "ignoring checkpoint"
        )
        return False
    sig = state.get("steps_signature", "")
    if sig and ctx.steps and sig != _steps_fingerprint(ctx.steps):
        raise RuntimeError(
            "Resume: current step plan differs from the plan recorded in the "
            "checkpoint. Refusing to continue on this work branch with a "
            "different plan (unset TA_RESUME to start a fresh run)."
        )
    return True


def _restore_patch_touched(
    ctx: WorkflowContext, config: TAConfig
) -> WorkflowContext:
    """Recompute the patch-touched file lists from the patch files.

    These lists are in-memory only; losing them on interruption would
    make restore/exclude/regeneration miss the patch targets.
    """
    from TA_main2main_workflow.pipeline.ta_patch import (
        parse_patches,
        resolve_source_patches,
    )

    try:
        patch_files = resolve_source_patches(ctx.ascend_path, config)
        touched = parse_patches(patch_files)
    except Exception as exc:
        log.warning(f"Resume: could not parse source patches: {exc}")
        return ctx
    return ctx.copy_with(
        ta_patch_touched_files=touched.parent,
        ta_patch_submodule_files=touched.submodule,
        ta_patch_applied=[str(p) for p in patch_files],
    )


def initialize_resume(
    ctx: WorkflowContext, config: TAConfig
) -> WorkflowContext:
    """Restore resume state after detect/plan; returns updated ctx.

    Only called when ``config.resume`` is true.
    """
    if not config.resume:
        return ctx
    repo = ctx.ascend_path
    state = load_state()
    if state is not None and not _state_matches_run(state, ctx, config, repo):
        state = None
    had_valid_state = state is not None
    prior_completed_len = (
        len(state.get("completed_steps") or []) if had_valid_state else 0
    )
    if state is None:
        state = _new_state(ctx, config)
        state["work_branch"] = ctx.work_branch or current_branch(repo)

    records = _validate_completed_records(state, ctx, repo)

    # Merge-completion probe: steps are merged strictly in order, so if
    # step i+1's merge exists, step i is complete even without a marker.
    merged_prefix = 0
    for s in ctx.steps:
        if is_ancestor(repo, s.get("end_commit", ""), "HEAD"):
            merged_prefix += 1
        else:
            break
    git_completed = 0
    for i, s in enumerate(ctx.steps[:merged_prefix]):
        if i < merged_prefix - 1 or _step_commit_exists(repo, s):
            git_completed = i + 1

    completed_count = max(len(records), git_completed)
    while len(records) < completed_count:
        i = len(records)
        records.append(_reconstruct_record(ctx, ctx.steps[i], i))
    records = records[:completed_count]
    completed_count = len(records)

    phases: dict[str, Any] = {}
    step_start_head = ""
    pipeline = ""
    effective = "committed" if completed_count >= len(ctx.steps) else "start"

    if completed_count < len(ctx.steps):
        step = ctx.steps[completed_count]
        if state.get("current_step") == completed_count:
            phases = dict(state.get("phases") or {})
            step_start_head = state.get("step_start_head") or ""
            pipeline = state.get("pipeline") or ""

        effective = _highest_valid_phase(ctx, config, repo, step, phases) or "start"

        # Implicit merge detection (interruption between merge commit and
        # checkpoint write, or a legacy branch without a checkpoint).
        if effective == "start" and is_ancestor(
            repo, step.get("end_commit", ""), "HEAD"
        ):
            effective = "merged"

        # Drop stale phases above the validated resume point.
        phases = {
            p: r
            for p, r in phases.items()
            if phase_rank(p) <= phase_rank(effective)
        }
        if effective == "merged" and "merged" not in phases:
            phases["merged"] = {
                "head": head_sha(repo),
                "conflict_files": _read_merge_result_conflicts(step),
                "counters": {
                    "conflict_files_resolved": sum(
                        int(r.get("detail", {}).get("conflict_files", 0))
                        for r in records
                        if isinstance(r, dict)
                    ),
                    "build_fix_count": ctx.build_fix_count,
                    "test_fix_count": ctx.test_fix_count,
                },
            }
        if phase_rank(effective) < phase_rank("patches_adjusted"):
            pipeline = ""

        if not step_start_head:
            if phase_rank(effective) >= phase_rank("merged"):
                step_start_head = derive_step_start_head(repo, step) or head_sha(repo)
            else:
                # Merge not started (or in progress): current HEAD is the
                # pre-merge step start.
                step_start_head = head_sha(repo)

    completed_count = len(records)
    state.update(
        {
            "version": STATE_VERSION,
            "work_branch": ctx.work_branch or current_branch(repo),
            "ascend_head": ctx.ascend_head or state.get("ascend_head", ""),
            "target_commit": ctx.target_commit or state.get("target_commit", ""),
            "merge_mode": ctx.merge_mode or state.get("merge_mode", "upstream"),
            "steps_signature": _steps_fingerprint(ctx.steps),
            "current_step": completed_count,
            "phases": phases,
            "step_start_head": step_start_head,
            "pipeline": pipeline,
            "completed_steps": records,
        }
    )
    recorded_completed = len(records)
    counters = {}
    if (
        had_valid_state
        and 0 < recorded_completed <= prior_completed_len
        and (state.get("counters") or {})
    ):
        counters = dict(state["counters"])
    if not counters and records:
        details = [
            r.get("detail", {})
            for r in records
            if isinstance(r, dict) and isinstance(r.get("detail"), dict)
        ]
        counters = {
            "conflict_files_resolved": sum(
                int(d.get("conflict_files", 0)) for d in details
            ),
            "build_fix_count": max(
                (int(d.get("build_fixes", 0)) for d in details), default=0
            ),
            "test_fix_count": max(
                (int(d.get("test_fixes", 0)) for d in details), default=0
            ),
        }
    elif not counters:
        counters = {
            "conflict_files_resolved": ctx.conflict_files_resolved,
            "build_fix_count": ctx.build_fix_count,
            "test_fix_count": ctx.test_fix_count,
        }
    state["counters"] = counters
    save_state(state)

    # Restore context fields for the resumed run.
    ctx = ctx.copy_with(
        work_branch=state.get("work_branch") or ctx.work_branch,
        current_step=completed_count,
        step_start_ascend_head=step_start_head,
        conflict_files_resolved=counters.get(
            "conflict_files_resolved", ctx.conflict_files_resolved
        ),
        build_fix_count=counters.get("build_fix_count", ctx.build_fix_count),
        test_fix_count=counters.get("test_fix_count", ctx.test_fix_count),
    )
    for i, rec in enumerate(records):
        step = ctx.steps[i]
        detail = rec.get("detail") if isinstance(rec, dict) else None
        if not isinstance(detail, dict):
            detail = _reconstruct_record(ctx, step, i)["detail"]
        desc = rec.get("desc") if isinstance(rec, dict) else None
        if not desc:
            desc = _reconstruct_record(ctx, step, i)["desc"]
        ctx.step_details.append(detail)
        ctx.step_pr_descriptions.append(desc)

    ctx = _restore_patch_touched(ctx, config)
    if completed_count < len(ctx.steps):
        ctx = restore_phase_context(ctx, config, effective)

    log.section("Resume Checkpoint")
    log.key_value("work branch", ctx.work_branch or "(unknown)")
    log.key_value("completed steps", f"{completed_count}/{len(ctx.steps)}")
    if completed_count < len(ctx.steps):
        log.key_value("current step", ctx.steps[completed_count]["id"])
        log.key_value("resume phase", effective)
    else:
        log.key_value("current step", "(all steps done)")
    return ctx


def resume_phase(ctx: WorkflowContext, config: TAConfig) -> str:
    """Return the highest validated phase for the current step."""
    if not config.resume:
        return "start"
    state = load_state()
    if not state or state.get("current_step") != ctx.current_step:
        return "start"
    if ctx.current_step >= len(ctx.steps):
        return "start"
    step = ctx.steps[ctx.current_step]
    phases = state.get("phases") or {}
    phase = _highest_valid_phase(
        ctx, config, ctx.ascend_path, step, phases
    )
    if phase:
        return phase
    if is_ancestor(ctx.ascend_path, step.get("end_commit", ""), "HEAD"):
        return "merged"
    return "start"


def restore_phase_context(
    ctx: WorkflowContext, config: TAConfig, phase: str
) -> WorkflowContext:
    """Restore ctx fields implied by *phase* without touching the repo."""
    if not config.resume or phase in ("start", ""):
        return ctx
    repo = ctx.ascend_path
    state = load_state() or {}
    phases = state.get("phases") or {}
    merged = phases.get("merged") or {}
    conflict_files = merged.get("conflict_files")
    if conflict_files is None and ctx.current_step < len(ctx.steps):
        conflict_files = _read_merge_result_conflicts(
            ctx.steps[ctx.current_step]
        )
    if not isinstance(conflict_files, list):
        conflict_files = []

    updates: dict[str, Any] = {
        "merge_has_conflicts": False,
        "conflict_files": conflict_files,
    }
    rec = phases.get(phase) or {}
    counters = rec.get("counters") or {}
    for key in ("conflict_files_resolved", "build_fix_count", "test_fix_count"):
        if key in counters:
            updates[key] = counters[key]
    rank = phase_rank(phase)
    if rank >= phase_rank("build_passed"):
        updates["build_passed"] = True
    if rank >= phase_rank("llvm20compat_passed"):
        updates["llvm20compat_passed"] = True
    if rank >= phase_rank("test_passed"):
        updates["test_passed"] = True
        updates["pytest_passed"] = True
    return ctx.copy_with(**updates)


def restore_in_progress_merge_context(
    ctx: WorkflowContext, config: TAConfig
) -> WorkflowContext:
    """Continue an interrupted conflicted merge without re-running merge."""
    repo = ctx.ascend_path
    cf = unmerged_files(repo)
    updates: dict[str, Any] = {
        "merge_has_conflicts": True,
        "conflict_files": cf,
    }
    if not ctx.step_start_ascend_head:
        updates["step_start_ascend_head"] = head_sha(repo)
    return ctx.copy_with(**updates)
