# Code Structure Guide — Triton-Ascend

Use this guide as a routing reference when mapping upstream Triton changes
to likely triton-ascend files.

---

> **Upstream path constraint (see `07-sync-code-constraints.md`)**: except
> `third_party/ascend/`, upstream paths may NOT be edited directly. Only
> `python/triton/extension/`, `python/triton/runtime/code_cache.py`,
> `python/triton/runtime/libentry.py`, and `setup.py` are direct-edit
> exceptions. Other upstream changes are carried by
> `triton-ascend-<ver>.patch` / `triton-ascend-dev-<ver>.patch` (applied by
> `setup_patch.py` at build time); files in `patch_touched_parent` /
> `op_restore_files.txt` are regenerated into patches and restored.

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
| Ascend NPU backend (C++), build, tests, patches | `third_party/ascend/` |
| Ascend kernel library | `third_party/ascend/kernels/` |
| Ascend unit tests (pytest) | `third_party/ascend/unittest/pytest_ut/` |
| Top-level CMake | `CMakeLists.txt` |
| Version tracking | `version.txt` |

---

## File Mapping Table

| Upstream Triton path | Triton-Ascend path(s) | What to check |
|:---|:---|:---|
| `python/triton/runtime/jit.py` (kernel launch, cache, autotuning) | `python/triton/extension/`, `python/triton/runtime/code_cache.py`, `python/triton/runtime/libentry.py`; other changes via TA source patch | Kernel launch, device binding, runtime cache |
| `python/triton/__init__.py` | `third_party/ascend/` overrides or TA source patch | Backend registration |
| `python/triton/runtime/` | `python/triton/runtime/code_cache.py`, `python/triton/runtime/libentry.py` (allowed), other files via TA source patch / `third_party/ascend/` | Device driver, cache |
| `python/triton/compiler/` | TA source patch / `third_party/ascend/` | Compilation flags |
| `python/triton/language/` | TA source patch / `third_party/ascend/` | Language builtins |
| `lib/` / `include/triton/` | TA source patch / `third_party/ascend/` (no direct upstream edits) | Dialect / codegen / headers |
| `third_party/nvidia/` | `third_party/ascend/` (never modify vendor dirs) | Backend structure |
| `CMakeLists.txt` | TA source patch / `third_party/ascend/build/` | Build targets |
| `setup.py` | `setup.py` | Directly editable Ascend build entry (`python setup.py install`, hooks in `third_party/ascend/build/`); preserve hooks + upstream changes |
| `setup_ascend.py` | — | Legacy Ascend build entry in older branches; removed from current branches |

**Setup hooks (current branches).** `setup.py` only carries two hook calls —
`_ascend_prepare()` near the top and `_ascend_activate()` before `setup(...)`.
The Ascend-specific setup overrides live in `third_party/ascend/build/`
(mainly `setup_patch.py`). When upstream `setup.py` changes, check that
override layer against the diff (the workflow's `setup_sync` step does this).
