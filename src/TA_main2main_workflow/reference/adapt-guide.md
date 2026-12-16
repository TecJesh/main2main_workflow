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
  `python/triton/runtime/code_cache.py`, `python/triton/runtime/libentry.py`,
  and `setup.py`. All other upstream adaptations go through TA source patches
  (`triton-ascend-*.patch`, applied by `setup_patch.py`) — files in
  `patch_touched_parent`/`op_restore_files.txt` are regenerated into patches
  and restored; other upstream changes are written into patch files.
- Version facts come from repo config (`cmake/llvm-info.json` /
  `LLVMVersion.cmake` / `llvm-hash.txt`), not old docs; follow 08 for patch
  names and version macros.
- Upstream behavior changes (new validations/semantics/nanobind) are not "pure
  formatting" — verify minimally and fix when real.
- Removed upstream features: keep tests with a real `skip(reason=...)` matching
  the actual error/upstream change (see 03/06).
- Comments: final behavior + why only; evaluate block-style launch impact of
  upstream validation/assertion changes and guard/comment when needed.

> The upstream path policy above applies to all branches: only
> `third_party/ascend/`, `python/triton/extension/`,
> `python/triton/runtime/code_cache.py`, `python/triton/runtime/libentry.py`,
> and `setup.py` may be edited directly; any other upstream file change must
> live in TA source patches (see 07/08).

---

## Understanding Triton-Ascend's Architecture

Triton-Ascend is a **fork** of upstream Triton that adds Ascend NPU backend support.

1. **Upstream code lives alongside Ascend code**: `python/triton/` is upstream
   code; Ascend backend code lives under `third_party/ascend/`
   (`python/triton/extension/`, `python/triton/runtime/code_cache.py`,
   `python/triton/runtime/libentry.py`, `setup.py` are direct-edit exceptions
   among upstream paths).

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
   `python/triton/runtime/libentry.py`, `setup.py`) — Preserve/adapt as needed.

2. **Other upstream paths** (`python/triton/` rest, `lib/`, `include/`,
   `bin/`, `python/src/`, `CMakeLists.txt`, etc.) — accept upstream changes in
   conflicts; do NOT add Ascend edits directly. Any needed Ascend adaptation
   must be carried by the TA source patches (`triton-ascend-*.patch`) or
   implemented under `third_party/ascend/`.

3. **Vendor backends** (`third_party/nvidia/`, `third_party/amd/`) — Never
   modify; treat failures as environment issues.

### Conflict Resolution Process

For each conflicted file:
1. Read the full conflict content from snapshot files in `{conflict_dir}/`
2. Identify which side is upstream (incoming) and which is current (triton-ascend)
3. Determine if the current side has Ascend-specific additions
4. When both sides modify the same region, integrate both
5. After resolving, verify no remaining conflict markers
6. Stage the resolved file: `git add <filepath>`

---

## Test Fixing Strategy

| Symptom | Likely Cause | Fix |
|---------|-------------|-----|
| Undefined reference | Upstream added/removed a symbol | Update Ascend backend |
| CMake configuration error | Upstream changed CMake variables | Adapt `third_party/ascend/build/` or TA source patch (do not edit upstream CMakeLists.txt directly) |
| Header not found | Upstream moved/renamed a header | Update Ascend include paths / TA source patch |
| ImportError | Upstream moved a module | Update imports in allowed Ascend paths / TA source patch |
| AttributeError | Upstream changed a class/function | Update Ascend references in `third_party/ascend/` or patch-managed files |
| TypeError | Upstream changed a signature | Update Ascend callers/overrides / TA source patch |

---

## Key Directories and Their Roles

| Directory | Role | Merge Strategy |
|-----------|------|---------------|
| `python/triton/` | Upstream Triton Python package | Accept upstream; direct-edit exceptions: `python/triton/extension/`, `python/triton/runtime/code_cache.py`, `python/triton/runtime/libentry.py` — other adaptations via TA source patches |
| `lib/` | C++ compiler and runtime | Accept upstream; do not direct-edit — Ascend adaptations via TA source patches / `third_party/ascend/` |
| `include/triton/` | C++ public headers | Accept upstream; do not direct-edit — patch-only |
| `third_party/ascend/` | Ascend NPU backend + tests + patches | Directly editable Ascend area |
| `third_party/nvidia/`, `third_party/amd/` | Vendor GPU backends | Accept upstream; never modify |
| `CMakeLists.txt` | Build configuration | Accept upstream; Ascend additions live in TA source patches |
| `setup.py` | Ascend build entry (hooks) | Directly editable (fix/setup_sync); keep two hook calls + upstream content |
| `cmake/llvm-hash.txt` | LLVM version pin (legacy) | **Always accept upstream** (upstream controls LLVM version) |
| `cmake/llvm-info.json` | LLVM version pin (newer format, `llvm_hash` field) | **Always accept upstream** (upstream controls LLVM version) |
