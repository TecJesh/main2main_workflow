# Adapt Guide — Triton-Ascend Upstream Sync

Use this guide during the merge conflict resolution and test fixing phases
of each main2main sync step. The goal is to successfully merge upstream Triton
changes into triton-ascend while preserving all Ascend-specific functionality.

---

## Re-orient (every step)

Re-read this file at the start of every step. For code-structure routing, use
`reference/code-structure-guide.md` when you need to map changed upstream
paths/symbols to likely triton-ascend locations.

## Sync Code Constraints (mandatory — from code review lessons)

Before editing, read `reference/07-sync-code-constraints.md` and
`reference/08-patch-version-adaptation.md`.  Key points:

- Upstream paths outside `third_party/ascend/` must not be edited directly;
  direct-edit exceptions are `python/triton/extension/`,
  `python/triton/runtime/code_cache.py`, and
  `python/triton/runtime/libentry.py`. Community files (all other
  `python/triton/` files — especially `python/triton/runtime/autotuner.py` —
  plus `lib/`, `include/`, `bin/`, `python/src/`,
  `python/build_helpers.py`, `CMakeLists.txt`, etc.) are read-only upstream
  baseline; `patch_touched_parent` is NOT permission to edit them. Write every adaptation into `third_party/ascend/patch/*.patch`
  (dev-only behavior -> `triton-ascend-dev-<ver>.patch`; general ->
  `triton-ascend-<ver>.patch` / `triton-ascend-main.patch`; AscendNPU-IR ->
  npuir patch) against the clean HEAD baseline. HEAD-dirty community files
  make `setup_patch.py`'s `checkout_file + git apply` fail.
- Patch edits must be validated with clean-baseline `git apply --check`
  (use `git show HEAD:<path>` temp copies, not a build-applied worktree).
  Before commit, run the out-of-bounds gate
  `git diff <UPSTREAM_REF> HEAD -- python/`: every community file must match
  upstream baseline (zero out-of-bounds). See 07 §1 / 08 §4.
- Version facts come from repo config (`cmake/llvm-info.json` /
  `LLVMVersion.cmake` / `llvm-hash.txt`), not old docs; follow 08 for patch
  names and version macros.
- **`setup.py` is read-only — use `setup_patch.py` monkey patch (review lesson)**:
  `setup.py` is a community build entry that carries only upstream content +
  the two pre-existing Ascend hook calls (`_ascend_prepare` / `_ascend_activate`).
  Re-anchoring exactly those two hook calls (if a merge dropped/moved them) is
  the ONLY permitted setup.py edit; NEVER add Ascend setup/build
  logic there (no pybind11/nanobind imports, no `get_*_cmake_args` methods, no
  CMake args/kwargs/packages/dependency logic). Implement all Ascend setup/build
  behavior changes in `third_party/ascend/build/setup_patch.py` via monkey
  patching (`prepare`/`activate`/`patch_module`, `CMakeBuild`/global overrides).
  In setup_sync only minimally re-anchor the two existing hook lines if upstream
  moved their anchor. PR #3954 review: setup.py pybind11 plumbing had to move
  out of the community file.
- **Triton-distributed build & source patch (review lesson)**: workflow builds
  with `TRITON_BUILD_TD=ON`; `setup_patch.py::_ensure_distributed_submodule()`
  clones/fetches `third_party/ascend/Triton-distributed-ascend` at its pinned
  commit, and `third_party/ascend/CMakeLists.txt` builds the `TritonDistributed`
  plugin/TD targets and `triton_dist` package. `third_party/ascend/
  Triton-distributed-ascend/` is a pinned third-party checkout — NEVER edit its
  source directly (validator rejects it). Carry all TD changes in
  `third_party/ascend/patch/triton-distributed-ascend.patch` (paths relative to
  the TD repo root) and make `setup_patch.py` restore touched TD files to pinned
  HEAD and `git apply` the patch after checkout (mirror `_apply_npuir_patch`;
  skip cleanly if patch absent; do not reintroduce `_TD_SOURCE_REWRITES`
  inline rewrites). Patch must pass clean-baseline `git apply --check`. Never
  disable `TRITON_BUILD_TD`, never edit community `setup.py`, and never change
  existing test cases/skips just because TD is enabled. See 09.
- **LLVM compat macro scope (review lesson)**: `LLVM_MAJOR_VERSION_<N>_COMPATIBLE` /
  `__LLVM_MAJOR_VERSION_<N>_COMPATIBLE__` (and matching CMake/TableGen option
  plumbing) are ONLY for AscendNPU-IR (bishengir): `AscendNPU-IR/` +
  `npuir_adapter_to_llvm_<N>.patch` + root CMakeLists NPUIR option + `setup_patch.py`.
  Every other `third_party/ascend/` area — Ascend passes, TritonAscend dialect,
  costmodel/AscendModel, TritonToLinalg/TritonToStructured/TritonToUnstructure —
  must directly adapt to the merged high LLVM syntax/API. Never add
  `#ifdef __LLVM_MAJOR_VERSION_<N>_COMPATIBLE__`, `if(LLVM_MAJOR_VERSION_<N>_COMPATIBLE)`
  or `tblgen_feat_list -D__LLVM_MAJOR_VERSION_<N>_COMPATIBLE__` there.
- Upstream behavior changes (new validations/semantics/nanobind) are not "pure
  formatting" — verify minimally and fix when real.
- Removed upstream features / frontend or runtime behavior changes: keep tests
  with a real `skip(reason=...)` matching the actual error/upstream change;
  skip affected cases unconditionally on all Ascend targets (A2/A3/950/A5),
  never with A3-only / `is_compile_on_910_95` skipif/xfail. Do NOT bluntly
  rewrite tests or add unrelated workarounds (e.g. `torch._inductor` /
  `torch.compile` / inductor config in a Triton UT, silently trimming failing
  dtype/param entries, commenting assertions). Keep test intent/body, mark
  affected cases/params with explicit skip, and record a forward-adaptation
  follow-up (proper root-cause fix later) in Known Issues / step_summary
  (see 03 case 3.11).
- **Frontend op removed / switched to soft/composed lowering (review lesson,
  PR #3954 cat)**: NEVER let AI invent/implement a new backend lowering,
  rewrite, pattern matcher, analysis or conversion pass in the sync loop
  (e.g. for `tl.cat` -> `join->trans->reshape`: do NOT write
  `matchCatPointerParts`, `parseJoin/parseTrans`, join-chain rewrites).
  Choose ONE conservative fallback: A) restore the old op definition and/or
  old frontend emission/lowering path via TA source patch to keep old
  functionality working (small/mechanical only), or B) remove/disable the
  obsolete Ascend implementation and mark the feature unsupported — skip
  affected tests unconditionally on all Ascend platforms with explicit
  reason + record manual forward adaptation. See 06 §2.6.
- Comments: final behavior + why only; evaluate block-style launch impact of
  upstream validation/assertion changes and guard/comment when needed.

> The upstream path policy above applies to all branches: only
> `third_party/ascend/`, `python/triton/extension/`,
> `python/triton/runtime/code_cache.py`, and
> `python/triton/runtime/libentry.py` may be edited directly; any other
> upstream file change must live in TA source patches (see 07/08).
> `setup.py` is read-only: keep upstream content + the two existing Ascend
> hook calls (re-anchor them if a merge dropped/moved them); all Ascend
> setup/build behavior changes go through
> `third_party/ascend/build/setup_patch.py` monkey patch.

---

## Understanding Triton-Ascend's Architecture

Triton-Ascend is a **fork** of upstream Triton that adds Ascend NPU backend support.

1. **Upstream code lives alongside Ascend code**: `python/triton/` is upstream
   code; Ascend backend code lives under `third_party/ascend/`
   (`python/triton/extension/`, `python/triton/runtime/code_cache.py`,
   `python/triton/runtime/libentry.py` are direct-edit exceptions among
   upstream paths; `setup.py` is read-only and carries only the two existing
   Ascend hook calls (re-anchor them if a merge dropped/moved them), all
   setup behavior goes through `setup_patch.py`).

2. **Ascend backend in third_party**: `third_party/ascend/` contains the
   Ascend NPU backend implementation.

3. **Build system integration**: Ascend-specific CMake configurations are
   integrated into the upstream build system.

4. **Test infrastructure**: Ascend-specific tests live in
   `third_party/ascend/unittest/`.

---

## Conflict Resolution Strategy

### Priority Order

1. **Directly editable Ascend paths** (`third_party/ascend/`,
   `python/triton/extension/`, `python/triton/runtime/code_cache.py`,
   `python/triton/runtime/libentry.py`) — Preserve/adapt as needed.  For
   `setup.py` conflicts keep upstream content + the two existing Ascend hook
   calls only; put Ascend setup/build behavior in `setup_patch.py` monkey patch.

2. **Other upstream paths** (`python/triton/` rest including
   `runtime/autotuner.py`, `lib/`, `include/`, `bin/`, `python/src/`,
   `python/build_helpers.py`, `CMakeLists.txt`, etc.) — read-only upstream
   baseline: accept upstream/incoming changes verbatim in conflicts; do NOT
   add or keep Ascend source edits directly (even if listed in
   `patch_touched_parent`). Carry adaptations in the TA source patches
   (`triton-ascend-dev-<ver>.patch` for dev-only behavior such as autotuner;
   `triton-ascend-<ver>.patch` / `triton-ascend-main.patch` otherwise) or
   implement them under `third_party/ascend/`.

3. **Vendor backends** (`third_party/nvidia/`, `third_party/amd/`) — Never
   modify; treat failures as environment issues.

### Conflict Resolution Process

For each conflicted file:
1. Read the full conflict content from snapshot files in `{conflict_dir}/`
2. Identify which side is upstream (incoming) and which is current (triton-ascend)
3. Determine whether the file is a directly editable Ascend path or a
   read-only community baseline file
4. For community files (`python/triton/` except `extension/`,
   `runtime/code_cache.py`, `runtime/libentry.py`; plus `lib/`, `include/`,
   `bin/`, `python/src/`, `python/build_helpers.py`, `CMakeLists.txt`, etc.):
   take the upstream/incoming version VERBATIM (e.g.
   `git show MERGE_HEAD:<path> > <path>`). Do NOT integrate Ascend edits into
   the community file; put any needed adaptation into the owning patch
   (`triton-ascend-dev-<ver>.patch` for dev-only behavior) against the new
   baseline.
5. For directly editable Ascend paths, preserve Ascend additions and
   integrate both sides when both changed the same region.
6. Verify no remaining conflict markers.
7. Run the baseline gate before staging: `git diff MERGE_HEAD -- python/`
   shows zero out-of-bounds community files; regenerate/validate any edited
   patch against clean baseline with `git apply --check`.
8. Stage the resolved file: `git add <filepath>`

---

## Test Fixing Strategy

| Symptom | Likely Cause | Fix |
|---------|-------------|-----|
| Undefined reference | Upstream added/removed a symbol | Update Ascend backend |
| CMake configuration error | Upstream changed CMake variables | Adapt `third_party/ascend/build/` or TA source patch (do not edit upstream CMakeLists.txt directly) |
| Header not found | Upstream moved/renamed a header | Update Ascend include paths / TA source patch |
| ImportError | Upstream moved a module | Update imports in allowed Ascend paths / TA source patch |
| AttributeError | Upstream changed a class/function | Update Ascend references in `third_party/ascend/` or the owning TA source patch (community files are read-only baseline) |
| TypeError | Upstream changed a signature | Update Ascend callers/overrides / TA source patch |
| Upstream removed frontend API / narrowed dtype contract / removed parameter | Frontend behavior change, all platforms affected | Skip affected UT cases/params unconditionally on all Ascend platforms with explicit reason + forward-adaptation follow-up; no compatibility code; never bluntly rewrite the test (e.g. inductor workaround / silently dropping params) or gate skip to A3 |
| Upstream op removed or switched to soft/composed lowering (e.g. `tl.cat` -> `join/trans/reshape`) | Old Ascend backend lowering/rewrite no longer matches | Do NOT invent/implement a new lowering/rewrite/pattern matcher in sync; choose A) restore old definition/path via TA source patch (if small/mechanical) or B) remove old implementation + skip affected tests with explicit reason on all Ascend platforms + record manual forward adaptation (06 §2.6) |
| Setup/build behavior needs change (e.g. pybind11/nanobind CMake args, CMakeBuild override, setup kwargs) | Upstream setup.py changes / build wiring | NEVER edit `setup.py`; implement in `third_party/ascend/build/setup_patch.py` via monkey patch (prepare/activate/patch_module, class/global overrides); setup.py keeps upstream content + two existing hooks only (review lesson PR #3954) |
| Triton-distributed (`Triton-distributed-ascend` / `TritonDistributed` / `triton_dist`) build failure | Upstream Triton/LLVM changes break pinned TD third-party checkout | Put TD compatibility changes in `third_party/ascend/patch/triton-distributed-ascend.patch` (paths relative to TD root) + make `setup_patch.py` restore/apply it after pin checkout; never direct-edit TD source, never disable `TRITON_BUILD_TD`, never alter existing test case behavior; verify clean-baseline `git apply --check` (09) |
| LLVM syntax/API error in non-AscendNPU-IR Ascend code (costmodel/dialect/passes) | LLVM version change | Directly adapt to merged high LLVM syntax/API; do NOT add `LLVM_MAJOR_VERSION_*_COMPATIBLE` / `__LLVM_MAJOR_VERSION_*_COMPATIBLE__` macros or TableGen feature flags (only AscendNPU-IR uses them) |

---

## Key Directories and Their Roles

| Directory | Role | Merge Strategy |
|-----------|------|---------------|
| `python/triton/` | Upstream Triton Python package | Accept upstream verbatim for community files (including `runtime/autotuner.py` — read-only baseline); dev-only adaptations in `triton-ascend-dev-<ver>.patch`, general ones via TA source patches, never direct source edits. Direct-edit exceptions: `python/triton/extension/`, `python/triton/runtime/code_cache.py`, `python/triton/runtime/libentry.py` |
| `lib/` | C++ compiler and runtime | Accept upstream; do not direct-edit — Ascend adaptations via TA source patches / `third_party/ascend/` |
| `include/triton/` | C++ public headers | Accept upstream; do not direct-edit — patch-only |
| `third_party/ascend/` | Ascend NPU backend + tests + patches | Directly editable Ascend area |
| `third_party/ascend/Triton-distributed-ascend/` | Pinned Triton-distributed third-party checkout (`TRITON_BUILD_TD=ON`) | **Read-only pinned checkout** (not parent-tracked): never direct-edit; TD changes via `third_party/ascend/patch/triton-distributed-ascend.patch` applied by `setup_patch.py` after checkout (09) |
| `third_party/nvidia/`, `third_party/amd/` | Vendor GPU backends | Accept upstream; never modify |
| `CMakeLists.txt` | Build configuration | Accept upstream; Ascend additions live in TA source patches |
| `setup.py` | Community build entry + existing Ascend hook calls | **Read-only**: never edit in fix/conflict; keep upstream content + two hook calls only; all Ascend setup/build behavior goes through `third_party/ascend/build/setup_patch.py` monkey patch; setup_sync may only minimally re-anchor the two existing hooks if upstream moved them |
| `cmake/llvm-hash.txt` | LLVM version pin (legacy) | **Always accept upstream** (upstream controls LLVM version) |
| `cmake/llvm-info.json` | LLVM version pin (newer format, `llvm_hash` field) | **Always accept upstream** (upstream controls LLVM version) |
