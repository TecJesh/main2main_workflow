# Code Structure Guide — Triton-Ascend

Use this guide as a routing reference when mapping upstream Triton changes
to likely triton-ascend files.

---

> **Upstream path constraint (see `07-sync-code-constraints.md` §1 and
> `08-patch-version-adaptation.md` §4)**: except `third_party/ascend/`,
> upstream paths may NOT be edited directly. Only
> `python/triton/extension/`, `python/triton/runtime/code_cache.py`, and
> `python/triton/runtime/libentry.py` are direct-edit exceptions. All other
> upstream paths are **read-only upstream baseline** — including community
> files under `python/triton/` such as `python/triton/runtime/autotuner.py`,
> plus `lib/`, `include/`, `bin/`, `python/src/`, `python/build_helpers.py`,
> `CMakeLists.txt`, and `setup.py` (read-only community build entry: only
> re-anchoring the two pre-existing hook calls if a merge dropped/moved them
> is allowed; all Ascend setup/build behavior changes go through
> `third_party/ascend/build/setup_patch.py` monkey patch, never other setup.py
> logic). `third_party/ascend/Triton-distributed-ascend/` is a pinned
> third-party nested checkout (built when `TRITON_BUILD_TD=ON`) and is NOT a
> direct-edit target despite its path — TD fixes go into
> `third_party/ascend/patch/triton-distributed-ascend.patch` applied by
> `setup_patch.py` after checkout (see 09). Even files in
> `patch_touched_parent` must NOT be edited in source; write adaptations
> into the owning patch under `third_party/ascend/patch/`
> (`triton-ascend-dev-<ver>.patch` for dev-only behavior, else
> `triton-ascend-<ver>.patch` / `triton-ascend-main.patch`; applied by
> `setup_patch.py` at build time) generated against the clean HEAD baseline
> and validated with clean-baseline `git apply --check`. The only
> temporary source-edit flow is `op_restore_files.txt` (deleted frontend op
> strategy). Before commit, `git diff <UPSTREAM_REF> HEAD -- python/` must
> show zero out-of-bounds community files.

## Triton Key Areas

1. **Triton Language Frontend** (`python/triton/`)
   - Core Triton APIs: `triton.jit`, `triton.autotune`, `triton.heuristics`
   - Changes here affect all backends including Ascend

2. **Triton Compiler** (`lib/`)
   - Core compilation pipeline: `lib/Conversion/`, `lib/Dialect/`, `lib/Analysis/`
   - Target-specific backends: `lib/Target/`
   - Ascend backend: `third_party/ascend/` (patch-managed upstream `lib/`/`include/` files are not direct-edit targets)

3. **C++ Public Headers** (`include/triton/`)
   - Dialect definitions, conversion passes, target interfaces

4. **Third-Party Backends** (`third_party/`)
   - NVIDIA backend: `third_party/nvidia/`
   - AMD backend: `third_party/amd/`
   - **Ascend backend**: `third_party/ascend/`

5. **Build System** (`CMakeLists.txt`, `cmake/`, `setup.py`)

6. **Testing** (`python/test/`, `test/`, `unittest/`)

---

## Triton-Ascend Key File Locations

| Component | Path |
|-----------|------|
| Ascend C extension bindings (direct-edit allowed) | `python/triton/extension/` |
| Ascend runtime cache adapter (direct-edit allowed) | `python/triton/runtime/code_cache.py` |
| Ascend runtime entry glue (direct-edit allowed) | `python/triton/runtime/libentry.py` |
| Community Python files — read-only baseline (e.g. `runtime/autotuner.py`; dev adaptation lives in `third_party/ascend/patch/triton-ascend-dev-<ver>.patch`) | `python/triton/` (except the three exceptions above) |
| Ascend NPU backend (C++), build, tests, patches | `third_party/ascend/` |
| Ascend kernel library | `third_party/ascend/kernels/` |
| Ascend unit tests (pytest) | `third_party/ascend/unittest/pytest_ut/` |
| Triton-distributed third-party module (pinned checkout; changes via source patch) | `third_party/ascend/Triton-distributed-ascend/` (tests: `python/triton_dist/test/ascend/`) |
| Triton-distributed source patch | `third_party/ascend/patch/triton-distributed-ascend.patch` |
| Triton-distributed setup/build integration | `third_party/ascend/build/setup_patch.py` (`_ensure_distributed_submodule`), `third_party/ascend/CMakeLists.txt` (`TRITON_BUILD_TD`) |
| Top-level CMake | `CMakeLists.txt` |
| Version tracking | `version.txt` |

---

## File Mapping Table

| Upstream Triton path | Triton-Ascend path(s) | What to check |
|:---|:---|:---|
| `python/triton/runtime/jit.py` (kernel launch, cache, autotuning) | `python/triton/extension/`, `python/triton/runtime/code_cache.py`, `python/triton/runtime/libentry.py`; other changes via TA source patch | Kernel launch, device binding, runtime cache |
| `python/triton/__init__.py` | `third_party/ascend/` overrides or TA source patch | Backend registration |
| `python/triton/runtime/` | `python/triton/runtime/code_cache.py`, `python/triton/runtime/libentry.py` (allowed); other community files (e.g. `autotuner.py`) are read-only baseline — dev-only adaptations via `triton-ascend-dev-<ver>.patch`, general via TA source patch / `third_party/ascend/` | Device driver, cache |
| `python/triton/compiler/` | TA source patch / `third_party/ascend/` | Compilation flags |
| `python/triton/language/` | TA source patch / `third_party/ascend/` | Language builtins |
| `lib/` / `include/triton/` | TA source patch / `third_party/ascend/` (no direct upstream edits) | Dialect / codegen / headers |
| `third_party/nvidia/` | `third_party/ascend/` (never modify vendor dirs) | Backend structure |
| `CMakeLists.txt` | TA source patch / `third_party/ascend/build/` | Build targets |
| `setup.py` | `third_party/ascend/build/setup_patch.py` | **Read-only** community build entry: keep upstream content + two existing hook calls (`_ascend_prepare`/`_ascend_activate`); never add Ascend logic to setup.py — implement setup/build changes via `setup_patch.py` monkey patch (prepare/activate/patch_module, CMakeBuild/global overrides); setup_sync may only minimally re-anchor existing hook lines if upstream moved them |
| `setup_ascend.py` | — | Legacy Ascend build entry in older branches; removed from current branches |

**Setup hooks (current branches).** `setup.py` only carries two hook calls —
`_ascend_prepare()` near the top and `_ascend_activate()` before `setup(...)`.
`setup.py` itself is a read-only community build entry: only re-anchoring the
two hook calls (if a merge dropped/moved them) is permitted — never add
pybind11/nanobind imports, CMake args, methods, setup kwargs or dependency
logic there. All Ascend setup/build overrides live
in `third_party/ascend/build/` (mainly `setup_patch.py` monkey patching:
`prepare`/`activate`/`patch_module`, `CMakeBuild`/global overrides; review
lesson PR #3954). When upstream `setup.py` changes, check that override layer
against the diff (the workflow's `setup_sync` step does this); in setup_sync
only minimally re-anchor the two existing hook calls if upstream moved them.
