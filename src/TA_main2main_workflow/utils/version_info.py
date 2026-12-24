"""Version detection helpers for patch/version-aware AI context.

Resolves the current merged LLVM major version and Triton version from the
triton-ascend working tree (and the LLVM repo at the pinned commit), plus the
managed patch filenames.  These values are injected into the AI prompt so the
agent can keep patch filenames, version macros and setup_patch.py references
in sync across upstream version bumps.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

from TA_main2main_workflow.utils.git import run_git_no_check
from TA_main2main_workflow.utils.llvm_hash import LLVM_INFO_FILE, read_llvm_hash

_LLVM_MAJOR_CACHE: dict[str, str] = {}
_FETCH_ATTEMPTED: set[str] = set()

_LLVM_VERSION_CMAKE_REPO_CANDIDATES = (
    "cmake/LLVMVersion.cmake",
    "LLVMVersion.cmake",
    "third_party/ascend/LLVMVersion.cmake",
    "third_party/ascend/cmake/LLVMVersion.cmake",
)
_LLVM_VERSION_CMAKE_IN_PROJECT = "cmake/Modules/LLVMVersion.cmake"
_LLVM_INFO_JSON_CANDIDATES = (
    LLVM_INFO_FILE,
    "cmake/llvm-build-info.json",
)


def _parse_llvm_major_from_cmake(text: str) -> str:
    m = re.search(
        r"set\s*\(\s*LLVM_VERSION_MAJOR\s+[\"']?([0-9]+)", text
    )
    if m:
        return m.group(1)
    m = re.search(r"LLVM_VERSION_MAJOR\s+[\"']?([0-9]+)", text)
    return m.group(1) if m else ""


def _parse_llvm_major_from_json(path: Path) -> str:
    if not path.is_file():
        return ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return ""
    if not isinstance(data, dict):
        return ""
    for key in (
        "llvm_major_version",
        "llvm_major",
        "major_version",
        "llvm_version",
        "version",
    ):
        value = data.get(key)
        if value:
            m = re.search(r"(\d+)", str(value))
            if m:
                return m.group(1)
    return ""


def _try_fetch_llvm_commit(llvm_project: Path, pin: str) -> None:
    """Best-effort fetch of the pinned LLVM commit so its version is readable.

    Attempted at most once per (project, pin) per process.  Failures are
    ignored — callers fall back to repo config / AI verification.
    """
    if not llvm_project.is_dir() or not (llvm_project / ".git").exists():
        return
    key = f"{llvm_project}:{pin}"
    if key in _FETCH_ATTEMPTED:
        return
    _FETCH_ATTEMPTED.add(key)
    try:
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
        subprocess.run(
            ["git", "-C", str(llvm_project), "fetch", "--quiet", "origin", pin],
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
        )
    except (subprocess.TimeoutExpired, OSError):
        pass


def read_llvm_major_version(
    repo: Path,
    llvm_project_path: str | Path | None = None,
    *,
    allow_fetch: bool = True,
) -> str:
    """Resolve the LLVM major version for the repo's current LLVM pin."""
    # 1. Repo-local version config (preferred if present).
    major = ""
    for rel in _LLVM_INFO_JSON_CANDIDATES:
        major = _parse_llvm_major_from_json(repo / rel)
        if major:
            return major
    for rel in _LLVM_VERSION_CMAKE_REPO_CANDIDATES:
        p = repo / rel
        if p.is_file():
            try:
                major = _parse_llvm_major_from_cmake(
                    p.read_text(encoding="utf-8", errors="replace")
                )
            except OSError:
                major = ""
            if major:
                return major

    pin = read_llvm_hash(repo)
    if not pin:
        return ""

    # 2. LLVM project at the pinned commit: cmake/Modules/LLVMVersion.cmake.
    project_str = str(llvm_project_path or "").strip()
    if not project_str:
        project_str = os.getenv("LLVM_PROJECT_PATH", "~/llvm-project")
    llvm_project = Path(os.path.expanduser(project_str))
    cache_key = f"{llvm_project}:{pin}"
    if cache_key in _LLVM_MAJOR_CACHE:
        return _LLVM_MAJOR_CACHE[cache_key]

    def _read_from_project() -> str:
        if not llvm_project.is_dir():
            return ""
        r = run_git_no_check(
            llvm_project, "show", f"{pin}:{_LLVM_VERSION_CMAKE_IN_PROJECT}"
        )
        if r.returncode == 0 and r.stdout:
            return _parse_llvm_major_from_cmake(r.stdout)
        return ""

    major = _read_from_project()
    if not major and allow_fetch:
        _try_fetch_llvm_commit(llvm_project, pin)
        major = _read_from_project()
    if not major:
        # Fall back to the working tree only when it is the pinned commit.
        head = run_git_no_check(llvm_project, "rev-parse", "HEAD")
        if head.returncode == 0 and head.stdout.strip() == pin:
            p = llvm_project / _LLVM_VERSION_CMAKE_IN_PROJECT
            if p.is_file():
                try:
                    major = _parse_llvm_major_from_cmake(
                        p.read_text(encoding="utf-8", errors="replace")
                    )
                except OSError:
                    major = ""

    if major:
        _LLVM_MAJOR_CACHE[cache_key] = major
    return major


def _extract_triton_version(text: str) -> str:
    patterns = [
        r"__version__\s*=\s*['\"]([^'\"]+)['\"]",
        r"TRITON_VERSION\s*=\s*['\"]([^'\"]+)['\"]",
        r"^\s*version\s*=\s*['\"]([^'\"]+)['\"]",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.MULTILINE)
        if not m:
            continue
        m2 = re.search(r"(\d+\.\d+(?:\.\d+)?)", m.group(1))
        if m2:
            return m2.group(1)
    return ""


def read_triton_version(repo: Path) -> str:
    """Resolve the merged Triton version (e.g. ``3.9.0``) from the repo."""
    candidates = [
        repo / "python/triton/__init__.py",
        repo / "setup.py",
        repo / "pyproject.toml",
    ]
    for path in candidates:
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        version = _extract_triton_version(text)
        if version:
            return version
    return ""


def read_triton_version_at_rev(repo: Path, rev: str) -> str:
    """Resolve the Triton version at a git revision (e.g. pre-step HEAD)."""
    if not rev:
        return ""
    for rel in ("python/triton/__init__.py", "setup.py", "pyproject.toml"):
        r = run_git_no_check(repo, "show", f"{rev}:{rel}")
        if r.returncode == 0 and r.stdout:
            version = _extract_triton_version(r.stdout)
            if version:
                return version
    return ""


def _list_patch_files(repo: Path) -> tuple[list[str], list[str], list[str]]:
    patch_dir = repo / "third_party/ascend/patch"
    if not patch_dir.is_dir():
        return [], [], []
    npuir: list[str] = []
    triton_src: list[str] = []
    distributed: list[str] = []
    for p in sorted(patch_dir.glob("*.patch")):
        if p.name.startswith("npuir"):
            npuir.append(p.name)
        elif p.name.startswith("triton-ascend-"):
            triton_src.append(p.name)
        elif p.name.startswith(("triton-distributed", "triton_distributed")):
            distributed.append(p.name)
    return npuir, triton_src, distributed


def read_distributed_pin(repo: Path) -> str:
    """Read the pinned Triton-distributed commit from setup_patch.py."""
    setup_patch = repo / "third_party/ascend/build/setup_patch.py"
    if not setup_patch.is_file():
        return ""
    try:
        text = setup_patch.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    m = re.search(r'commit_id\s*=\s*["\']([0-9a-fA-F]{7,40})["\']', text)
    return m.group(1) if m else ""


def read_patch_files_at_rev(repo: Path, rev: str) -> list[str]:
    """List source patch basenames under third_party/ascend/patch at *rev*."""
    if not rev:
        return []
    r = run_git_no_check(
        repo,
        "ls-tree",
        "-r",
        "--name-only",
        rev,
        "--",
        "third_party/ascend/patch",
    )
    if r.returncode != 0:
        return []
    return sorted(
        Path(line.strip()).name
        for line in r.stdout.splitlines()
        if line.strip().endswith(".patch")
    )


def detect_base_version_context(repo: Path, rev: str) -> dict[str, str]:
    """Best-effort pre-merge target branch version/patch context."""
    if not rev or not repo.is_dir():
        return {}
    version = read_triton_version_at_rev(repo, rev)
    patches = read_patch_files_at_rev(repo, rev)
    target = f"triton-ascend-{version}.patch" if version else ""
    if not target:
        non_dev = [
            n
            for n in patches
            if n.startswith("triton-ascend-")
            and "-dev-" not in n
            and not n.startswith("triton-ascend-main")
        ]
        if non_dev:
            target = non_dev[-1]
    return {
        "base_triton_version": version,
        "base_triton_patch_files": ", ".join(patches) if patches else "(none)",
        "base_triton_patch_target": target,
    }


def detect_version_context(
    ascend_path: str | Path,
    llvm_project_path: str | Path | None = None,
) -> dict[str, str]:
    """Best-effort version/patch context injected into the AI prompt."""
    repo = Path(ascend_path)
    if not repo.is_dir():
        return {}
    llvm_hash = read_llvm_hash(repo)
    llvm_major = read_llvm_major_version(repo, llvm_project_path)
    triton_version = read_triton_version(repo)
    npuir_patches, triton_patches, distributed_patches = _list_patch_files(repo)
    distributed_pin = read_distributed_pin(repo)
    npuir_target = (
        f"npuir_adapter_to_llvm_{llvm_major}.patch" if llvm_major else ""
    )
    triton_target = (
        f"triton-ascend-{triton_version}.patch"
        if triton_version
        else "triton-ascend-main.patch"
    )
    return {
        "llvm_hash": llvm_hash,
        "llvm_major_version": llvm_major,
        "triton_version": triton_version,
        "npuir_patch_files": ", ".join(npuir_patches) if npuir_patches else "(none)",
        "triton_patch_files": (
            ", ".join(triton_patches) if triton_patches else "(none)"
        ),
        "distributed_patch_files": (
            ", ".join(distributed_patches) if distributed_patches else "(none)"
        ),
        "distributed_patch_target": "triton-distributed-ascend.patch",
        "distributed_pin": distributed_pin,
        "npuir_patch_target": npuir_target,
        "triton_patch_target": triton_target,
    }
