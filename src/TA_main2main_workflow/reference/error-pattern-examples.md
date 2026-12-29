# Common Error Patterns Reference — Triton-Ascend

These are the most frequently seen failure patterns when upstream Triton evolves.
Use this reference when diagnosing build/test failures or applying fixes.

---

## Import / Module Path Change

**Error:** `ImportError: cannot import name 'X' from 'triton.old.path'` or
`ModuleNotFoundError: No module named 'triton.old.path'`

**Cause:** Upstream Triton moved/renamed a module or removed a symbol.

**Fix:** Update imports to match the new upstream path:
```python
# Old import
from triton.old.path import SomeClass

# New import (after merge)
from triton.new.path import SomeClass
```

Check for all references to the old import path in triton-ascend code
(`third_party/ascend/`, plus allowed direct-edit paths
`python/triton/extension/`, `python/triton/runtime/code_cache.py`, and
`python/triton/runtime/libentry.py`).
Other upstream paths are read-only upstream baseline (including community files
such as `python/triton/runtime/autotuner.py` and `setup.py`); put adaptations
into the owning TA source patch (`triton-ascend-dev-<ver>.patch` for dev-only
behavior), never edit the source directly. `setup.py` is a read-only community
build entry (upstream content + the two existing hook calls only — re-anchoring
them if a merge dropped/moved them is the sole permitted edit); all Ascend
setup/build behavior changes go through `third_party/ascend/build/setup_patch.py`
monkey patch (prepare/activate/patch_module, CMakeBuild/global overrides).

---

## Function/Method Signature Change

**Error:** `TypeError: function_name() got an unexpected keyword argument 'X'` or
`TypeError: function_name() missing 1 required positional argument: 'X'`

**Cause:** Upstream changed a function signature — parameter added, removed, or renamed.

**Fix:** Compare the upstream signature change with the triton-ascend call site or
override. Update the call site or override to match the new signature:
```python
# If upstream added a new parameter with a default
def ascend_override(self, existing_param, new_param=None):
    ...
```

---

## Attribute/Class Change

**Error:** `AttributeError: 'SomeClass' object has no attribute 'X'`

**Cause:** Upstream renamed/removed a class attribute, method, or property.

**Fix:** Update triton-ascend references to use the new name/location. If the
attribute was moved to a different class, update the reference chain.

---

## New Abstract Method

**Error:** `TypeError: Can't instantiate abstract class AscendBackend with abstract method X`

**Cause:** Upstream added a new abstract method to a base class or interface that
the Ascend backend implements.

**Fix:** Implement the new method in the Ascend backend class:
```cpp
// In third_party/ascend/
ReturnType newMethod(ParamType param) override {
    // Ascend-appropriate implementation
}
```

---

## CMake / Build Configuration Change

**Error:** CMake configuration error, undefined reference, missing target

**Cause:** Upstream changed CMakeLists.txt — new targets, renamed variables,
moved source files, or changed compiler requirements.

**Fix:** Update triton-ascend's CMake configuration to match:
- Add new source files to Ascend build targets
- Update variable names if upstream renamed them
- Add new required CMake dependencies

---

## C++ Interface Change

**Error:** Compilation error in `third_party/ascend/` —
undefined reference, virtual function override mismatch, type mismatch

**Cause:** Upstream changed a C++ interface that the Ascend backend implements
or references.

**Fix:** Update the Ascend C++ implementation to match the new interface:
- Update function signatures to match new virtual methods
- Update type references if upstream changed types
- Add/remove includes if headers were reorganized

---

## MLIR Op Rename: ToBufferOp ↔ ToMemrefOp

**Error:** `error: 'ToBufferOp' is not a member of 'mlir::bufferization'`
or `error: unknown type name 'ToBufferOp'`

**Cause:** LLVM renamed `bufferization::ToBufferOp` back to
`bufferization::ToMemrefOp` (the direction depends on the LLVM version).

**Fix — when compiler cannot find ToBufferOp (→ use ToMemrefOp):**
```bash
# Find all references
grep -rn "ToBufferOp" third_party/ascend/ \
  --include="*.cpp" --include="*.h"
```
Replace all `bufferization::ToBufferOp` with `bufferization::ToMemrefOp`.

**Fix — when compiler cannot find ToMemrefOp (→ use ToBufferOp):**
Replace all `bufferization::ToMemrefOp` with `bufferization::ToBufferOp`.

Also check for `using` aliases and `isa<>` / `dyn_cast<>` templates:
```cpp
// Old
isa<bufferization::ToBufferOp>(op)
// New
isa<bufferization::ToMemrefOp>(op)
```

---

## Backend Registration Change

**Error:** Ascend backend not found, device initialization failure, or
backend-specific pass registration error

**Cause:** Upstream changed how backends are registered or discovered.

**Fix:** Update the Ascend backend registration code under
`third_party/ascend/` to match the new registration pattern; if an upstream
registration file must change, write it into the TA source patch instead of
editing the upstream file directly.

---

## setup.py Change Needed → setup_patch.py Monkey Patch

**Error / review finding:** A fix adds or edits Ascend logic in `setup.py`
(e.g. `import pybind11` / `import nanobind`, `get_pybind11_cmake_args()`,
CMake args, setup kwargs/packages) or setup sync edits `setup.py` beyond the
two existing hook calls.

**Cause:** `setup.py` is a read-only community build entry; Ascend behavior is
implemented by the hook layer `third_party/ascend/build/setup_patch.py`
(`prepare` / `activate` / `patch_module`, `CMakeBuild`/global overrides) plus
the two pre-existing hook calls `_ascend_prepare()` / `_ascend_activate()`.
PR #3954 review: setup.py pybind11/nanobind plumbing had to move out of the
community file.

**Fix:** Keep `setup.py` as upstream content + the two existing hooks only.
Implement the needed Ascend setup/build behavior via `setup_patch.py` monkey
patching (override `CMakeBuild` methods/CMake args, patch setup globals/kwargs,
etc.). In fix/conflict NEVER edit `setup.py`; in setup_sync only minimally
re-anchor the two hook lines if upstream moved them. See 07 §1 / adapt-guide.

---

## Triton-Distributed Build Failure (Pinned Third-Party Module)

**Error:** Build/CMake/link errors under
`third_party/ascend/Triton-distributed-ascend/...` or targets `TritonDistributed`
/ `triton_dist` after enabling `TRITON_BUILD_TD=ON` (e.g. renamed Triton header
`triton/Tools/Sys/GetEnv.hpp` -> `GetEnv.h`, missing MLIR headers, LLVM TableGen
`useStrictPropertiesInAssemblyFormat`/`-dialect=` doc options, binding API
changes).

**Cause:** `Triton-distributed-ascend` is a third-party module cloned/fetched by
`setup_patch.py::_ensure_distributed_submodule()` at a pinned commit
(`commit_id`); upstream Triton/LLVM sync changes can break its pinned sources.

**Fix:** Do NOT direct-edit `third_party/ascend/Triton-distributed-ascend/` (it
is a nested pinned checkout, reset/re-cloned at build time; fix validator rejects
direct TD source edits), and do NOT disable `TRITON_BUILD_TD` or edit community
`setup.py`. Carry all TD source changes in
`third_party/ascend/patch/triton-distributed-ascend.patch` (paths relative to the
TD repo root) generated against the clean pinned baseline, validate with
clean-baseline `git apply --check`, and ensure
`third_party/ascend/build/setup_patch.py::_ensure_distributed_submodule()`
restores touched TD files to pinned HEAD and applies the patch after checkout
(mirror `_apply_npuir_patch`; skip if patch absent; fail loudly on apply error;
do NOT use `_TD_SOURCE_REWRITES` inline rewrites). Keep existing tests'
behavior unchanged; TD Ascend tests under
`python/triton_dist/test/ascend` (if configured) can run via normal test env.
See `09-triton-distributed-build-and-patch.md`.

---

## LLVM Version-Compat Macro Misuse (Non-AscendNPU-IR Code)

**Error / review finding:** LLVM 24 syntax/API adaptation in `third_party/ascend/`
costmodel, TritonAscend dialect, or Ascend passes is wrapped in
`#ifdef __LLVM_MAJOR_VERSION_24_COMPATIBLE__` / `#if defined(__LLVM_MAJOR_VERSION_...)`
or `if(LLVM_MAJOR_VERSION_24_COMPATIBLE) list(APPEND tblgen_feat_list -D__LLVM_MAJOR_VERSION_24_COMPATIBLE__)`
in its CMakeLists/.td.

**Cause:** `LLVM_MAJOR_VERSION_<N>_COMPATIBLE` / `__LLVM_MAJOR_VERSION_<N>_COMPATIBLE__`
is only for AscendNPU-IR (bishengir) multi-version compatibility; the rest of
`third_party/ascend/` builds against the merged LLVM version only.

**Fix:** Directly adapt the non-AscendNPU-IR code/TableGen/CMake to the merged
high LLVM syntax/API (e.g. set the LLVM 24 TableGen attribute directly or fix
`assemblyFormat`). Remove compat macro guards/TableGen flags from costmodel,
TritonAscend dialect, passes, and their CMakeLists. Keep compat macros only in
`third_party/ascend/AscendNPU-IR/`, `npuir_adapter_to_llvm_<N>.patch`, root
CMakeLists NPUIR option, and `setup_patch.py`. See 02 §7.1 / 07 §2.1.

---

## Frontend Op Removed / Switched to Soft Lowering (e.g. `tl.cat`)

**Error:** Backend lowering/compilation or test failures after an upstream
frontend op is removed or replaced by a soft/composed lowering — e.g.
`tl.cat`: upstream `8e1e807dc5` (#11293) deleted `TT_CatOp` and the frontend
now emits `tt.join -> tt.trans -> tt.reshape`; the old Ascend CatOp rewrite
no longer matches (`unsupported scalar pointer producer 'tensor.extract'`,
etc.).

**Forbidden:** Do NOT invent/implement a new backend lowering, rewrite,
pattern matcher, analysis or conversion pass in the sync loop (e.g.
`matchCatPointerParts`, `parseJoin`/`parseTrans`, join-chain rewrites).
Feature-level forward adaptation must be done manually/later under a proper
requirement — PR #3954 review lesson.

**Fix:** Choose ONE conservative fallback (prefer A when small/mechanical):
- **A. Restore old definition/path to keep old functionality**: restore old
  op definition (`.td`/C++) via `op_restore_files.txt` + TA source patch,
  and/or restore old frontend emission/lowering path in the owning TA source
  patch against clean HEAD baseline (never edit community files directly).
- **B. Remove old implementation, mark unsupported**: remove/disable the
  obsolete Ascend implementation/rewrite tied to the old op/lowering so the
  tree builds; skip affected tests unconditionally on all Ascend platforms
  with explicit reason naming the upstream commit/lowering change and
  "unsupported pending manual forward adaptation"; record under
  `Manual adaptation required` / `Known Issues / Skipped Tests`.
Allowed: minimal mechanical compile/API fixes and dead-reference cleanup.
See 06 §2.6.

---

## Frontend API Removed / dtype Contract Narrowed (All-Platform Skip)

**Error:** `CompilationError` / `ValueError` / `AttributeError` / `TypeError`
in `third_party/ascend/unittest/` tests that call a removed frontend API or use
a dtype/parameter no longer accepted by upstream (e.g.
`test_load_strided.py::test_block_ptr_boundary_load` after `tl.make_block_ptr`
was removed; `test_histogram.py::test_histogram_uint[uint64-...]` after
`tl.histogram` narrowed to a 32-bit integer input contract).

**Cause:** Upstream **frontend behavior/contract change** — removed frontend
API, narrowed dtype/type contract, or removed/changed parameter. This is
hardware-independent: the old usage is invalid on every Ascend target
(A2/A3/950/A5), not just A3.

**Fix:** Follow upstream; never add compatibility code (aliases, wrappers,
shims, relaxed checks, dtype fallbacks). Skip ONLY affected cases/parameters
with `pytest.mark.skip` unconditionally on ALL Ascend targets:
- do NOT gate with `skipif(...is_compile_on_910_95...)`, A3-only conditions,
  or `xfail(not is_compile_on_910_95(...))` / non-strict xfail;
- if an existing architecture-specific marker (`a3_known_boundary_load_issue`
  etc.) masked the failure on other targets, remove/replace it with an
  unconditional skip for affected cases/parameters;
- keep unaffected cases (e.g. supported `int32`/`uint32` histogram cases)
  running; reason must name the removed API/dtype/parameter or runtime root
  cause (e.g. `CompiledKernel._init_lock` RLock unpicklable), upstream
  commit/SHA, all Ascend platforms, and pending manual/forward adaptation;
- do NOT bluntly rewrite the test or add unrelated workarounds: never route a
  Triton UT through `torch._inductor` / `torch.compile` / inductor config
  (e.g. `compile_threads=1`), never silently delete/trim failing dtype/param
  entries (bf16/int64), never comment assertions/test bodies. Keep test
  intent/body, skip explicitly with reason, and record a forward-adaptation
  follow-up for the proper root-cause fix later.
See `03-unit-test-failure-diagnosis-and-fixes.md` case 3.11.

---

## Test Assertion Change

**Error:** pytest assertion failure in `third_party/ascend/unittest/pytest_ut/`

**Cause:** Upstream changed behavior that existing Ascend tests assert on, or
changed test infrastructure (conftest, fixtures, markers).

**Fix:** Update the test assertion or test setup to match the new expected
behavior. If the upstream change intentionally modified the behavior, update
the test. If the test failure reveals a real bug in Ascend code, fix the source.

---

## Pre-CI Check Failure

**Error source:** `{step_dir}/pre_ci_check.json`

**Cause:** Static check failure detected after an AI attempt:
- Remaining merge conflict markers
- Temporary/debug artifacts in repo
- Python syntax errors in modified files

**Fix:** Read the structured JSON and inspect the affected source files. Apply a
static code fix, then update `analysis.md` and `step_summary.md`. Do not rerun
pre_ci_check manually.

---

## Environment Flakes (NO FIX NEEDED)

These are transient infrastructure issues — note them in the report but require
no code changes:

- `TimeoutError` — network/resource timeout
- `ConnectionResetError` — transient network failure
- `torch.cuda.OutOfMemoryError` — resource exhaustion (on GPU CI)
- **NPU Out of Memory** — `npu.OutOfMemoryError`, `ACL_ERROR_FAILURE` memory,
  `device memory allocation failed`, etc. → see [`npu-oom-handling.md`](npu-oom-handling.md)
  for the full rerun-until-clear strategy
- NPU device not available — CI environment issue
- `FileNotFoundError` for runtime dependencies — environment setup issue
- Disk full, stale file handles, filelock contention

---

## Local Environment Missing Dependencies (NO FIX NEEDED)

**Error:** `ModuleNotFoundError: No module named 'triton'`, missing `triton_ascend`,
missing NPU/CANN/runtime libraries, or device discovery failures

**Cause:** The AI adaptation environment may contain source code only. Runtime
imports and device checks are not meaningful during the AI step.

**Fix:** Do not add dependency hacks, fallback imports, or code workarounds for
local environment failures. Use static source inspection only.
