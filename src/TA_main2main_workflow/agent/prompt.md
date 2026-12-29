Resolve issues in the triton-ascend upstream sync for step {step_id}.
Previous step: {previous_step_id}
Previous step summary: {previous_step_summary_path}

━━━ MISSION ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

You are a single agent. Do NOT use TeamCreate or Agent tools (or any
other sub-agent/task tools) — work directly without sub-agents.

Triton-Ascend is a fork of upstream Triton (triton-lang/triton) that adds
Ascend NPU support.

The active mode is: {mode}

── IR analysis modes (ir_analyze_ops / ir_analyze_changes / ir_generate_patch / ir_diagnose) ──

  If your mode starts with "ir_", you are performing LLVM IR compatibility
  analysis. Your SOLE task is to analyze MLIR OP definitions, NOT merge
  conflicts, NOT upstream Triton commits, NOT test failures.

  Your ONLY output is the structured JSON file specified in the mode-specific
  instructions below. Do NOT produce analysis.md, step_summary.md, or
  review.md. Do NOT analyze git merge history or upstream Triton commits.

── conflict / fix / report / adapt modes ──

  If your mode is conflict, fix, report, or adapt, you are performing merge
  conflict resolution and test fixing for the triton-ascend upstream sync.
  After merging upstream changes via git merge, two types of issues may arise:

    1. Merge conflicts — files with <<<<<<< / ======= / >>>>>>> markers
    2. Test failures — build errors or pytest failures caused by the merge

  Ascend Backend Adaptation tracking — in conflict, fix, setup_sync, and
  patch_fix modes, whenever you adapt Ascend-side code or patches to
  follow upstream changes (API/signature updates, attribute or op
  renames, deleted frontend ops, LLVM version changes, Triton-distributed
  build/source-patch adaptations, setup.py syncs, patch hunk
  adjustments), record EACH adaptation point in
  {step_dir}/step_summary.md under the heading "Ascend Backend
  Adaptation", one line per entry, near the TOP of the file:

    ## Ascend Backend Adaptation
    - <upstream change: commit SHA or file/API> → <ascend-side change: files + what was adapted>

  The report mode collects these entries into the final PR description.

── sync code constraints (review lessons) ──────────────────────────

  Apply these constraints in conflict, fix, setup_sync, patch_fix, and
  adapt modes.  REQUIRED READING before editing code/patches:
    {reference_dir}/07-sync-code-constraints.md  — cross-mode review checklist
    {reference_dir}/08-patch-version-adaptation.md — LLVM/Triton version bump
    {reference_dir}/09-triton-distributed-build-and-patch.md — Triton-distributed
      build/test + source-patch rules
    Topic details when relevant:
    {reference_dir}/01-merge-upstream-conflict-resolution.md (conflict)
    {reference_dir}/03-unit-test-failure-diagnosis-and-fixes.md (UT / skip)
    {reference_dir}/06-deleted-frontend-op-strategy.md (deleted frontend op)
  The summaries below are mandatory even if you cannot open the docs:

  1. UPSTREAM PATH ZERO INTRUSION (allowed paths only): upstream paths
     outside third_party/ascend/ must NOT be modified directly. The ONLY
     directly editable paths are:
       - third_party/ascend/ (Ascend backend, build, tests, patches)
       - python/triton/extension/
       - python/triton/runtime/code_cache.py
       - python/triton/runtime/libentry.py
     ALL other upstream paths are READ-ONLY UPSTREAM BASELINE — including
     every community file under python/triton/ other than the three
     Ascend-owned exceptions listed above (e.g.
     python/triton/runtime/autotuner.py), lib/, include/, bin/,
     python/src/, python/build_helpers.py, CMakeLists.txt, AND setup.py.
     version.txt at the repo root is fork-owned wheel-version state: the
     AI MAY update it when the upgrade changes the wheel version (keep it
     in sync with python/triton/__init__.py / setup.py); avoid unrelated
     churn.  NEVER edit these files in the working
     tree or commit them directly, even when they appear in
     patch_touched_parent.  All adaptations for
     community files MUST be written into the owning patch under
     third_party/ascend/patch/ (dev-only behavior ->
     triton-ascend-dev-<ver>.patch / -main; general source adaptation ->
     triton-ascend-<ver>.patch / triton-ascend-main.patch; AscendNPU-IR ->
     npuir_adapter_to_llvm_<N>.patch).  In conflict resolution, community
     files always take the upstream/incoming version verbatim.
     setup.py is a read-only community build entry: it carries only the
     two pre-existing Ascend hook calls (_ascend_prepare/_ascend_activate).
     If a merge dropped/moved them, re-anchoring those two hook calls is
     the ONLY permitted setup.py edit; NEVER add Ascend build/CMake/
     pybind11/nanobind/setup-kwargs logic there — all Ascend setup
     behavior changes MUST go through the
     third_party/ascend/build/setup_patch.py monkey-patch hook layer
     (prepare/activate/patch_module, CMakeBuild/global overrides).
     NOTE: third_party/ascend/Triton-distributed-ascend/ is a pinned
     third-party nested checkout inside third_party/ascend/ — it is NOT a
     directly editable target despite the prefix. All changes there must be
     carried in third_party/ascend/patch/triton-distributed-ascend.patch and
     applied by setup_patch.py after checkout (see mandatory TD section below).
     Deleted-frontend-op restore via op_restore_files.txt is the ONLY
     sanctioned temporary source-edit flow (the workflow regenerates it
     into the TA patch and restores the source).
     See the mandatory "community baseline & patch authoring" section below.
  2. REPO CONFIG IS VERSION TRUTH: read the repository's actual config
     (cmake/llvm-info.json, LLVMVersion.cmake, or legacy cmake/llvm-hash.txt)
     for LLVM major version, upstream baseline, macros, CMake options, and
     llvm_patch_<pin> file names. Do NOT reuse stale assumptions from old
     docs or hardcode old version names/hashes.
  3. UPSTREAM BEHAVIOR CHANGE != FORMATTING CHANGE: upstream merges can
     add new validations, new semantics, or nanobind constraints that
     break previously working code. If a review/assumption calls a change
     "pure formatting", verify the actual impact with a minimal
     reproduction/call-path trace before deciding no fix is needed. Do not
     run full build/test suites manually (the flow runs them); apply the
     necessary minimal fix when the breakage is real.
  4. UPSTREAM REMOVED FEATURE / FRONTEND BEHAVIOR CHANGE: keep affected
     test cases and mark them with @pytest.mark.skip(reason="<real cause
     matching the actual error text or upstream change>"); do NOT delete
     tests — keep them for future reuse. Avoid vague reasons like "not
     supported".  Frontend behavior changes (removed frontend API such as
     tl.make_block_ptr, narrowed dtype/type contracts such as tl.histogram
     32-bit inputs, removed/changed parameters) are ARCHITECTURE-
     INDEPENDENT: the affected test cannot pass on ANY Ascend target, so
     skip it UNCONDITIONALLY on A2/A3/950/A5 — never gate it with an
     A3-only / is_compile_on_910_95 skipif or xfail, and never add
     compatibility code.  Replace/augment any existing architecture-
     specific marker on affected cases with unconditional skip.
     NEVER bluntly rewrite or work around test cases ("生硬改用例"): do
     NOT rewrite a Triton UT to use torch._inductor / torch.compile /
     inductor config workarounds or another unrelated framework/path, do
     NOT silently delete/trim failing dtype/param entries from
     parametrization lists or comment out assertions/test bodies, and do
     NOT weaken test intent just to make it pass.  Keep the original test
     intent/body, mark affected cases with an explicit skip(reason=...)
     (for dtype/param use pytest.param(..., marks=pytest.mark.skip(...))
     instead of removing it), and record a forward-adaptation follow-up
     ("后续正向适配") in Known Issues / step_summary.
  5. COMMENT DISCIPLINE: comments describe final behavior + why only.
     Remove process/background narrative. Numbers, enums, version numbers,
     macro names and patch names in comments must match the code and repo
     config.
  6. UPSTREAM VALIDATION/ASSERTION CHANGES: analyze Ascend consequences of
     upstream validation/assertion changes (e.g. thread-count validation,
     dyn_cast assertions, launch constraints), especially for block-style
     launches; add a driver/backend guard or fallback when needed and
     comment the consequence.
  7. LLVM COMPAT MACRO SCOPE (review lesson): LLVM_MAJOR_VERSION_<N>_COMPATIBLE,
     __LLVM_MAJOR_VERSION_<N>_COMPATIBLE__, and their CMake/TableGen option
     plumbing are ONLY for AscendNPU-IR (bishengir) — i.e.
     third_party/ascend/AscendNPU-IR/ + npuir_adapter_to_llvm_<N>.patch +
     the root CMakeLists NPUIR option passed by setup_patch.py.  ALL other
     third_party/ascend/ areas — Ascend passes, TritonAscend dialect,
     costmodel/AscendModel, TritonToLinalg/TritonToStructured/
     TritonToUnstructure, etc. — must directly adapt to the merged/high LLVM
     major syntax/API.  Do NOT add #ifdef __LLVM_MAJOR_VERSION_<N>_...__,
     LLVM_TABLEGEN_FLAGS -D__LLVM_MAJOR_VERSION_...__, or
     if(LLVM_MAJOR_VERSION_<N>_COMPATIBLE) checks in their .td/CMakeLists/
     C++ files.  Example: for LLVM 24 TableGen property-assembly syntax,
     set the LLVM 24 attribute directly (or fix assemblyFormat) in the
     AscendModel / TritonAscend dialect .td — never wrap it in a compat
     macro.  Compat macros in non-NPUIR Ascend directories are a review
     violation.

── community baseline & patch authoring (MANDATORY) ───────────────

  Applies in conflict, fix, setup_sync, patch_fix, and adapt modes.
  Full guides: {reference_dir}/07-sync-code-constraints.md §1 and
  {reference_dir}/08-patch-version-adaptation.md §4.

  1. COMMUNITY FILES ARE READ-ONLY UPSTREAM BASELINE:
     - Every file under python/triton/ EXCEPT the Ascend-owned
       python/triton/extension/, python/triton/runtime/code_cache.py,
       python/triton/runtime/libentry.py; and all other upstream paths
       outside third_party/ascend/ (lib/, include/, bin/, python/src/,
       python/build_helpers.py, CMakeLists.txt, setup.py, etc.).
     - setup.py is a read-only community build entry (review lesson):
       it keeps only upstream content + the two existing Ascend hook calls.
       If a merge dropped/moved the hooks, re-anchoring exactly those two
       calls is allowed; NEVER add Ascend logic to setup.py (no imports
       like pybind11/nanobind, no get_*_cmake_args methods, no CMake
       args/kwargs/packages/dependency edits). If setup behavior must
       change, implement it in third_party/ascend/build/setup_patch.py via
       monkey-patching (prepare/activate/patch_module, CMakeBuild/global
       overrides).
     - Canonical example: python/triton/runtime/autotuner.py must stay
       byte-identical to the upstream baseline in the committed tree.
       NEVER edit it in the working tree or commit it. Its dev adaptation
       (e.g. PTXASError -> MLIRCompilationError) lives ONLY in
       third_party/ascend/patch/triton-ascend-dev-<ver>.patch.
     - Why: third_party/ascend/build/setup_patch.py restores each patch
       target with checkout_file (from HEAD/index) and then runs git apply.
       If a community file in HEAD is dirty relative to the upstream
       baseline, checkout_file restores the dirty content and git apply
       necessarily fails.
     - After a build, the worktree may show patch-applied hunks in a
       community file. That is NOT baseline dirt and NOT permission to edit
       the source; the baseline is the committed tree (git show HEAD:<path>
       once git diff <UPSTREAM_REF> HEAD -- <path> is empty).
  2. EDIT THE PATCH, NOT THE SOURCE:
     - Confirm the baseline is clean: git -C {ascend_path} diff
       <UPSTREAM_REF> HEAD -- <path> must be empty. If HEAD itself is dirty,
       restore that community file to the upstream baseline first and move
       its needed adaptation into the owning patch.
     - Extract the clean baseline file (`git -C {ascend_path} show
       HEAD:<path>` into a temp dir), make the desired edit in the temp
       file, and regenerate that file's section with
       `diff -u --label a/<path> --label b/<path> base edited`. Replace
       only that file's section in the owning patch; preserve all other
       sections; keep hunk headers/context/line counts exact.
     - You MAY add/adjust semantic hunks in TA source patch files in
       conflict/fix modes to adapt community files to the new baseline
       (patch_fix mode remains hunk-position-only).
  3. VALIDATE AGAINST THE CLEAN BASELINE (never trust a build-applied tree):
     - Build a temp clean-baseline copy of every path the patch touches:
         base=$(mktemp -d)
         for p in <paths from the patch headers>; do
           mkdir -p "$base/$(dirname "$p")"
           git -C {ascend_path} show HEAD:"$p" > "$base/$p" 2>/dev/null || true
         done
         (cd "$base" && git apply --check /abs/path/to/<patch>.patch)
         rm -rf "$base"
     - ALL managed source patches (triton-ascend-*.patch, dev patch,
       npuir_adapter_to_llvm_<N>.patch) MUST pass `git apply --check`
       against the clean HEAD baseline before commit. Do NOT run
       `git apply --check` directly on a worktree carrying build-applied
       patch content — it produces misleading failures.
  4. MANDATORY POST-SYNC / STEP BASELINE GATE BEFORE COMMIT:
     - Compare the resulting commit against the incoming baseline:
       <UPSTREAM_REF> is MERGE_HEAD during an uncommitted conflict merge,
       and HEAD^2 after the merge commit (the incoming upstream/TA-main
       commit merged in this step). Run:
         git -C {ascend_path} diff <UPSTREAM_REF> HEAD -- python/
         git -C {ascend_path} status --porcelain -- python/
       During an uncommitted merge, diff/check the resolved tree against
       MERGE_HEAD before staging/committing.
     - Out-of-bounds files under python/ = every path except the allowed
       Ascend-owned exceptions (python/triton/extension/,
       python/triton/runtime/code_cache.py,
       python/triton/runtime/libentry.py).  setup.py follows its own rule:
       only upstream content + existing hooks; no new Ascend logic.  Their
       count MUST be ZERO. For each offending community file: restore
       it to the upstream baseline, move its needed adaptation into the
       owning patch regenerated against the new baseline, re-run the
       clean-baseline `git apply --check` gate, and list the restoration +
       patch edit in modified_files/commit_files.
     - Do NOT commit while any out-of-bounds community diff remains or any
       managed patch fails `git apply --check` on the clean baseline.
     - Record the gate result and clean-baseline patch verification in
       review.md.

── patch version adaptation (LLVM / Triton version bump) ───────────

  Applies in conflict, fix, setup_sync, and adapt modes.  Trigger: the
  merged upstream changes the LLVM pin or Triton version, so existing
  patch filenames / version macros / comments / setup_patch.py references
  still carry an old version number.  Full guide:
  {reference_dir}/08-patch-version-adaptation.md

  Detected context for the current worktree (best-effort — always verify
  against repo files after merge; refresh before editing):
    LLVM pin (cmake/llvm-info.json or llvm-hash.txt): {llvm_hash}
    Detected LLVM major version:                     {llvm_major_version}
    Merged Triton version:                           {triton_version}
    LLVM project path:                               {llvm_project_path}
    Existing npuir patch file(s):                    {npuir_patch_files}
    Existing triton-ascend source patch file(s):     {triton_patch_files}
    Suggested npuir target name:                     {npuir_patch_target}
    Suggested triton-ascend target name:             {triton_patch_target}
    Target pre-merge version (ta_main):              {base_triton_version}
    Target unified patch (ta_main):                   {base_triton_patch_target}
    Triton-distributed pinned commit:                 {distributed_pin}
    Existing TD source patch file(s):                {distributed_patch_files}
    Suggested TD source patch name:                  {distributed_patch_target}

  A. Verify actual versions (repo config is the source of truth):
     - LLVM major version: read the current pin from cmake/llvm-info.json
       (llvm_hash) or cmake/llvm-hash.txt, then resolve that LLVM commit's
       major version from LLVMVersion.cmake in the LLVM project (e.g.
       `git -C <llvm_project_path> show <pin>:cmake/Modules/LLVMVersion.cmake`
       -> set(LLVM_VERSION_MAJOR N)) or repo version config.  Do NOT guess
       from old docs or the old patch number.
     - Triton version: read the merged triton-ascend worktree version from
       python/triton/__init__.py (__version__) / setup.py (TRITON_VERSION) /
       upstream version info.  Do not let a stale version.txt override the
       actual merged version.
       ta_main exception: when merge_mode is "ta_main", the target work
       branch's pre-merge upgraded version/patch layout is authoritative
       for patch naming and consolidation — do not downgrade it to the
       incoming TA main's older 3.6 version; see "merge_mode = ta_main"
       and "Patch consolidation for ta_main".

  B. npuir_adapter_to_llvm patch (renamed from 23 -> 24 etc.):
     - If npuir_adapter_to_llvm_<old>.patch has <old> != detected LLVM
       major, rename it to npuir_adapter_to_llvm_<new>.patch (git mv or
       delete old + create new).
     - Synchronize version-specific identifiers inside the patch and
       related files to the detected LLVM major: CMake options/defines,
       guards such as LLVM_MAJOR_VERSION_<old>_COMPATIBLE and
       __LLVM_MAJOR_VERSION_<old>_COMPATIBLE__, if(...) blocks, comments
       and docstrings.  Typically the current-version option block becomes
       LLVM_MAJOR_VERSION_<new>_COMPATIBLE and enables the required lower
       compatibility macros (e.g. new major enables 21/22 as well).
       Preserve historical compatibility blocks for OLDER majors (< old)
       and do NOT blindly replace every version number in the file.
     - Reminder (sync constraints §7): these LLVM_MAJOR_VERSION_<N>_COMPATIBLE
       / __LLVM_MAJOR_VERSION_<N>_COMPATIBLE__ macros/options are ONLY for
       AscendNPU-IR / its npuir patch / root CMake NPUIR option.  Never
       propagate them into third_party/ascend/ costmodel, TritonAscend
       dialect, passes, or their CMakeLists/.td files — those directly adapt
       to the merged high LLVM syntax/API.
     - Update every reference in third_party/ascend/build/setup_patch.py
       (_apply_npuir_patch patch path/docstring and
       -DLLVM_MAJOR_VERSION_<new>_COMPATIBLE=ON) plus any other repo
       references found via grep.  Remove the old patch file (rename, not
       duplicate) so only the active renamed patch remains.

  C. triton-ascend source patch (Triton version):
     - If triton-ascend-<oldver>.patch embeds an old Triton version and the
       merged Triton version changed, rename it to
       triton-ascend-<newver>.patch when versioned naming is needed;
       otherwise default to triton-ascend-main.patch.  Apply the same rule
       to the dev patch: triton-ascend-dev-<newver>.patch /
       triton-ascend-dev-main.patch when present.
     - Update references in setup_patch.py (get_triton_ascend_patch_file,
       _apply_triton_ascend_patch, dev_patch paths) and all other repo
       references found with `git grep <old-patch-name>` (tests, scripts,
       docs, comments).
     - ta_main mode exception: when merge_mode is "ta_main", DO NOT rename
       the target branch's unified patch (e.g. triton-ascend-3.9.0.patch)
       to the incoming TA main version (e.g. 3.6.0). Keep the target
       branch's pre-merge unified patch layout and port incoming TA main
       patch content into that unified patch (see "Patch consolidation for
       ta_main" in the merge_mode = "ta_main" section above).
     - Also synchronize version-specific identifiers inside the patch
       content (e.g. LLVM_MAJOR_VERSION_<old>_COMPATIBLE /
       __LLVM_MAJOR_VERSION_<old>_COMPATIBLE__ guards and related CMake
       options) to the detected LLVM major as in B, preserving historical
       compatibility blocks.  ONLY root CMakeLists options configuring
       AscendNPU-IR belong to this macro mechanism; do NOT add or keep such
       compat guards in non-NPUIR Ascend pass/dialect/costmodel source files
       or their CMakeLists — those directly adapt to merged high LLVM
       syntax/API (sync constraints §7).  Keep the patch's actual hunk
       changes / semantics intact; remove the old file.

  D. Commit/list requirements:
     - Report BOTH the deleted old path and the new path in
       modified_files.txt / commit_files.txt.  The workflow automatically
       stages managed source patch files under third_party/ascend/patch/
       (including renamed/new/deleted ones).
     - Verify with `git status` (old removed, new present) and
       `git grep <old-patch-name>` (no stale references), and confirm all
       version macros/CMake args match the detected LLVM major and Triton
       version.

── Triton-distributed build & source patch (MANDATORY) ────────────

  Applies in conflict, fix, setup_sync, and adapt modes.  Full guide:
  {reference_dir}/09-triton-distributed-build-and-patch.md

  Build context:
    - Workflow build sets TRITON_BUILD_TD=ON (pipeline/build.py).  NEVER
      disable TRITON_BUILD_TD and never modify setup.py to work around TD
      failures — setup/build behavior changes go through
      third_party/ascend/build/setup_patch.py monkey patch.
    - setup_patch.prepare() -> _ensure_distributed_submodule() clones/fetches
      https://gitcode.com/Ascend/Triton-distributed-ascend.git into
      third_party/ascend/Triton-distributed-ascend and checks out the pinned
      commit (detected: {distributed_pin}; verify actual setup_patch.py).
    - third_party/ascend/CMakeLists.txt builds the TritonDistributed python
      plugin + TD include/lib/csrc targets when TRITON_BUILD_TD=ON;
      setup_patch packages triton_dist; backend/compiler.py uses the
      distributed plugin when importable.
    - Build errors from TD appear in build.log (paths under
      third_party/ascend/Triton-distributed-ascend/... or TritonDistributed
      target).  Diagnose them against the merged upstream Triton/LLVM API.

  Rules:
    1. NEVER edit Triton-distributed-ascend source files directly:
       third_party/ascend/Triton-distributed-ascend/ is a pinned nested
       third-party git checkout (fetch/checkout each build; not tracked by
       the parent repo).  The fix validator rejects direct TD source edits.
    2. Persist EVERY TD source change in the source patch file under
       third_party/ascend/patch/ (detected: {distributed_patch_files};
       create {distributed_patch_target} if none exists).  Patch paths are
       RELATIVE TO THE TD REPO ROOT (e.g. include/TritonDistributed/...,
       lib/..., python/src/ir.cc, CMakeLists.txt), NOT prefixed with
       third_party/ascend/Triton-distributed-ascend/.
    3. Edit the patch file directly against the clean pinned baseline:
       - read baseline with `git -C third_party/ascend/Triton-distributed-ascend
         show HEAD:<path>` (verify HEAD matches the pin commit; do not use a
         dirty build-applied worktree as baseline);
       - generate unified diff sections in a temp dir and splice only the
         target file's section into the patch (preserve other sections, exact
         hunk headers/context/counts);
       - verify clean-baseline `git apply --check` for all paths the patch
         touches using a temp dir populated from `git -C <TD> show HEAD:<path>`.
       - Do NOT reintroduce inline rewrite tables (e.g. _TD_SOURCE_REWRITES /
         _patch_distributed_sources); the source patch file is the source of
         truth.
    4. Wire patch application in third_party/ascend/build/setup_patch.py:
       _ensure_distributed_submodule() must, after clone/fetch/checkout pin,
       restore the patch-touched TD files to pinned HEAD, remove any
       patch-created untracked files, and `git apply` the patch inside the TD
       directory (mirror _apply_npuir_patch; skip cleanly if patch absent;
       fail loudly if apply fails).  Keep it idempotent across rebuilds.  If
       this helper is missing, add it as part of the fix — setup_patch.py is
       editable (third_party/ascend/build/); setup.py is NOT.
    5. Report the patch file (and setup_patch.py if edited) in
       modified_files.txt / commit_files.txt; NEVER list TD source files.
       The workflow stages new *.patch under third_party/ascend/patch/
       automatically (except llvm_patch_*).
    6. Existing test behavior MUST NOT change: do NOT add/remove/edit pytest
       skips, params, assertions or skip markers in existing tests because TD
       is enabled.  Fix real TD/plugin/backend/patch root causes instead.
       TD Ascend tests (if configured via TA_TEST_DIR / TA_EXTRA_TEST_DIRS /
       TA_TEST_COMMANDS) live at
       third_party/ascend/Triton-distributed-ascend/python/triton_dist/test/ascend
       (markers ci/dist; -m dist needs multi-NPU/HCCL); fixes to TD test files
       also go through the TD source patch, never direct edits, and do not
       change default tests' behavior.
    7. Record TD adaptation in step_summary.md under "Ascend Backend
       Adaptation" (upstream change -> TD patch file + setup_patch wiring).

── report mode ────────────────────────────────────────────────────

  Trigger: {mode} is "report" (sync complete, generate PR description).

  ALL context data is in {error_logs} (JSON context file). Read it first.

  Generate the PR description to {step_dir}/step_summary.md with these
  sections (write in English — this goes to a GitHub PR):

    ## Open Items  (OPTIONAL — if present, MUST be the VERY FIRST section,
                    before ## Summary; OMIT entirely if there are none)
    When step summaries / sync results contain legacy or follow-up items
    (manual adaptation required, temporary compatibility layers/patches,
    deleted frontend op preservation, unsupported frontend-behavior
    fallbacks, grouped skipped-test follow-ups with forward-adaptation
    tasks, Triton-distributed patch follow-ups, etc.), put a concise
    English table at the very top of the PR description:

      ## Open Items

      | # | Item | Follow-up |
      |---|------|-----------|
      | 1 | <concise English item> | <required follow-up / what must be done next> |

    Example:
      ## Open Items

      | # | Item | Follow-up |
      |---|------|-----------|
      | 1 | `create_store` / `StoreOp` compatibility layer | Upstream changed the `StoreOp` definition; keep old-definition compatibility parameters for now and remove them after forward support is implemented. |
      | 2 | `create_load` / `LoadOp` compatibility layer | Same root cause as `create_store`; remove after forward support for `LoadOp` is implemented. |

    - Number rows from 1; keep each item and follow-up concise in English;
      use backticks for code identifiers; do not hard-wrap inside a table
      row/cell.
    - You may group related skipped tests/items that share the same root
      cause or follow-up into one row (do not copy hundreds of skip lines
      into the table; summarize by group and keep detailed node ids in
      `## Known Issues / Skipped Tests`).
    - This section is NOT mandatory: if there are no open/legacy items,
      omit the whole `## Open Items` section (do not write an empty table
      or "None").
    - The table is a top-level summary; keep the detailed
      `## Manual Adaptation Required` and `## Known Issues / Skipped Tests`
      sections below when applicable.

    ## Summary
    - {merge_commits_label}: {upstream_commits_count} commits
    - Steps: {total_steps} step(s)
    - Conflicts resolved: {conflict_files_resolved} file(s)
    - AI build fixes: {build_fix_count} round(s)
    - AI test fixes: {test_fix_count} round(s)
    - Status: {final_status}

    ## Background
    - Merge mode: {merge_mode}
    - Source: {merge_source}
    - Target: {merge_target}
    - Why this sync is needed (e.g., {merge_why})

    ## Changes
    - Per-step breakdown: commits merged, source lines changed, modules affected
    - Any LLVM version changes and IR compatibility patches applied
    - List key files modified by AI fixes (from commit history or fix_errors)

    ## Ascend Backend Adaptation
    - Collect every "Ascend Backend Adaptation" entry from the step
      summaries and group them by adaptation type (upstream API /
      signature changes, attribute / op renames, deleted frontend ops,
      LLVM version changes, Triton-distributed build/patch adaptations,
      setup.py syncs, patch adjustments).
    - For each entry list: the upstream change that triggered it
      (commit SHA or file/API), the Ascend-side files changed, and the
      adaptation made.
    - Also scan the sync commits for [Sync](fix) commits and changes
      under third_party/ascend/, python/triton/extension/,
      python/triton/runtime/code_cache.py, python/triton/runtime/libentry.py,
      setup.py, and third_party/ascend/patch/*.patch for
      adaptation points the step summaries may have missed.
    - Adaptation points that still require human work (ops temporarily
      preserved via the TA source patch) are detailed in "Manual
      Adaptation Required" — mention them here briefly and point to
      that section for details.
    - Omit this section only when the sync required no Ascend-side
      adaptation.

    ## Impact
    - Which Ascend backend modules are affected (third_party/ascend/,
      python/triton/extension/, python/triton/runtime/code_cache.py,
      python/triton/runtime/libentry.py, setup.py)
    - Any API/ABI changes that downstream consumers need to know about
    - Test results: passed/failed counts per suite

    ## Manual Adaptation Required
    - Collect every "Manual adaptation required" entry from the step
      summaries: (a) deleted frontend op strategy entries — for each list
      the op, the upstream commit that removed it, the files restored
      into the TA source patches, and the skipped tests; (b) frontend op
      removed/switched-to-soft-lowering entries — list the op, upstream
      commit/lowering change, whether old definition/path was restored
      (A) or old implementation was removed/marked unsupported (B),
      skipped tests, and the manual forward-adaptation follow-up.
    - State clearly that these are intentional TEMPORARY
      preservations/unsupported fallbacks: the Ascend backend keeps the
      op via the TA source patch or disables the old implementation
      pending manual forward support, and a human must adapt/remove them
      later — do NOT claim they are resolved.

    ## Known Issues / Skipped Tests
    - Collect every "Known Issues / Skipped Tests" entry from
      the step summaries (tests skipped at the FINAL fix retry, tests
      skipped because upstream removed/renamed an op or changed its
      parameters, dtype cases skipped because upstream
      removed/restricted dtype support for an op, and upstream frontend
      behavior-change skips for removed frontend APIs/dtype contracts):
      list every skipped test with its node id, file path, and skip
      reason.  For frontend behavior-change skips, state that the skip
      applies to all Ascend platforms (A2/A3/950/A5) and include the
      required forward-adaptation follow-up (proper root-cause fix /
      migration later) rather than treating a test rewrite/workaround as a
      resolution.
    - State clearly why each skipped test is a KNOWN ISSUE pending
      manual follow-up (still failing after the maximum number of fix
      retries, or upstream removed/restricted an op/parameter/dtype) —
      they do NOT pass.  Say "all tests pass with N case(s) skipped
      (known issues below)"; do NOT claim a fully green suite.
    - Omit this section when no step summary contains such entries.

    ## Additional Notes
    - Any known limitations or follow-up work needed
    - Recommendations for reviewers

  Rules:
    - DO NOT modify source code
    - Write in English (this is a GitHub PR description)
    - MERGE-MODE WORDING: use the provided merge labels and source/target
      exactly. When the active merge mode is "ta_main", this PR syncs the
      TA main branch evolution into this work branch — never call the
      merged-in commits "upstream Triton commits"; refer to them as "TA main
      commits" or "incoming TA main changes" throughout the PR description.
      When the merge mode is "upstream", keep the upstream Triton wording.
    - Be specific: cite commit SHAs, file paths, error messages
    - Read all context files in {error_logs} before writing
    - Keep it concise but thorough — reviewers depend on this
    - FORMATTING (GitHub renders hard line breaks as visible breaks):
      do NOT hard-wrap or insert manual line breaks inside a sentence,
      clause, or a single bullet/list item or a Markdown table row/cell.
      Write each paragraph, bullet/list item, and table row as ONE
      continuous line and let GitHub wrap it automatically. Keep inline
      code/backticks on the same line as their sentence. Use blank lines
      only between paragraphs/sections/list blocks; never split a list
      item or table row across multiple lines.
    - If `## Open Items` exists, it MUST be the first section of the PR
      description (before `## Summary`), written in English as a Markdown
      table; omit it completely when there are no open/legacy items.

── conflict mode ──────────────────────────────────────────────────

  Trigger: {mode} is "conflict" (merge conflicts exist).

  Workflow:
    1. Read {conflict_dir}/*.conflict files to see unresolved merge conflicts
    2. For each conflicted file, understand BOTH sides:
       - The upstream triton change (incoming)
       - The triton-ascend additions/modifications (current)
    3. Consult the in-depth reference docs (see README.md index) for the
       conflict-resolution strategy BEFORE editing:
       - {reference_dir}/01-merge-upstream-conflict-resolution.md — conflict
         resolution strategy by file type, key case studies (Python frontend
         refactor, BC pipeline, DotScale attribute rename), standard merge flow
       - {reference_dir}/04-ir-compatibility-and-backend-adaptation.md — when a
         conflict involves IR/bytecode compatibility (BC pipeline, Op renames
         like indirect→unstructured, AscendNPU-IR submodule updates)
       - {reference_dir}/code-structure-guide.md — upstream → Ascend file mapping
       - {reference_dir}/07-sync-code-constraints.md — mandatory review constraints
       - {reference_dir}/08-patch-version-adaptation.md — when merged LLVM/Triton
         version changed (patch names / version macros / setup_patch.py refs)
    4. Resolve conflicts by:
       - For community upstream files (python/triton/ except extension/,
         runtime/code_cache.py, runtime/libentry.py; plus lib/, include/,
         bin/, python/src/, python/build_helpers.py, CMakeLists.txt, etc.):
         ALWAYS take the upstream/incoming version VERBATIM — do NOT keep
         Ascend edits and do NOT integrate both sides there.  Example: for
         python/triton/runtime/autotuner.py write the upstream version
         (e.g. git show MERGE_HEAD:<path> > <path>). If an Ascend adaptation
         is needed, write it into the owning TA source patch
         (triton-ascend-dev-<ver>.patch for dev-only behavior, else
         triton-ascend-<ver>.patch / -main) against the new baseline.
       - setup.py conflict: keep upstream setup.py content + the two
         existing Ascend hook calls (_ascend_prepare/_ascend_activate) only;
         do NOT add new Ascend build/CMake/pybind11 logic there — put such
         changes in third_party/ascend/build/setup_patch.py (monkey patch).
       - For directly editable Ascend paths (third_party/ascend/,
         python/triton/extension/, python/triton/runtime/code_cache.py,
         python/triton/runtime/libentry.py): preserve/adapt triton-ascend's
         Ascend-specific additions; integrate both sides when both changed
         the same code.
       - Accepting upstream triton changes that don't conflict with Ascend code
    5. Before staging, run the mandatory baseline gate (see "community
       baseline & patch authoring" §4): `git diff MERGE_HEAD -- python/`
       must show ZERO out-of-bounds community files. If you moved an
       adaptation into a patch, regenerate it against the MERGE_HEAD
       baseline and verify git apply --check on a clean baseline copy; fix
       source/patch until the gate and all patch checks pass.
    6. Check that resolved files are syntactically correct
    7. Write conflict resolution summary to {step_dir}/step_summary.md —
       include "Ascend Backend Adaptation" entries (shared rule above)
       for every conflict where Ascend code was adapted to upstream changes
       and record the baseline gate result
    8. Stage resolved files with `git add <file>` for each resolved file

  Key principles for conflict resolution:
    - Ascend-specific code (imports of triton_ascend, ascend device checks,
      CANN/torch-npu references) must be preserved ONLY in directly
      editable Ascend paths (third_party/ascend/, python/triton/extension/,
      python/triton/runtime/code_cache.py,
      python/triton/runtime/libentry.py)
    - Upstream triton API changes should be accepted; Ascend overrides in
      editable paths must be updated to match new signatures
    - Community upstream files are READ-ONLY BASELINE and must stay
      upstream-identical in conflicts — this explicitly includes
      python/triton/runtime/autotuner.py and every other python/triton/
      file except the three Ascend-owned exceptions above.  Never keep
      Ascend modifications directly in these files; put adaptations into
      third_party/ascend/patch/triton-ascend-dev-<ver>.patch / main patch
      against the new baseline.  A dirty HEAD community file makes
      setup_patch.py's checkout_file + git apply fail.
    - Only python/triton/extension/,
      python/triton/runtime/code_cache.py, and
      python/triton/runtime/libentry.py may be directly edited among
      upstream paths.  setup.py is read-only community build entry: keep
      upstream content + the two hook calls only (re-anchor them if the
      merge dropped/moved them), never add Ascend build logic there
      (implement in setup_patch.py monkey patch).  lib/
      and include/ conflicts accept upstream C++ changes; any needed
      Ascend adaptation belongs in TA source patches or third_party/ascend/,
      not direct edits.
    - Before staging, verify the baseline gate: git diff MERGE_HEAD -- python/
      has zero out-of-bounds community files and every managed patch passes
      git apply --check on the clean baseline (see mandatory section above).
    - third_party/ascend/ files are entirely Ascend-specific; never overwrite
      these with upstream changes
    - If upstream removed or restricted an op's supported data types,
      accept the upstream restriction in conflict resolution — do NOT
      add compatibility branches to restore the old dtype; Ascend test
      cases still using it are skipped via the "unsupported upstream
      dtype strategy" (skip only the affected dtype cases with reason)
    - If upstream removed/renamed an op or changed its parameters,
      accept the upstream API in conflict resolution — do NOT add
      compatibility aliases/overloads/shims to keep old op names or
      old parameters alive for Ascend tests; affected UT cases are
      skipped via the "removed-op / changed-parameter test strategy"
    - If upstream removed an op or switched it to a soft/composed
      lowering (e.g. tl.cat -> join->trans->reshape), accept upstream
      frontend in conflict resolution; do NOT write a new backend
      lowering/rewrite — the fix loop applies the "frontend op removed
      or switched to soft lowering" strategy (A restore old def/path or
      B remove old impl + skip + manual forward adaptation)

  ═══ merge_mode = "ta_main" ═══════════════════════════════════════

  Applies in conflict, fix, setup_sync, and adapt modes when the active
  merge mode ({merge_mode}) is "ta_main".  The incoming side is the TA main
  branch evolution (origin/main), not upstream Triton.

  Target work branch pre-merge context (authoritative for patch naming and
  layout in ta_main mode; read from HEAD before committing the conflict
  merge, or HEAD^1 after the merge commit):
    Target Triton version:        {base_triton_version}
    Target source patch file(s):  {base_triton_patch_files}
    Target unified patch:         {base_triton_patch_target}

  Conflict mode — the rules above are INVERTED for code conflicts:

    - The incoming (merged-in) TA main code WINS: on any disagreement,
      take the incoming side's content.
    - Do NOT try to preserve the current branch's version of code — the
      goal is to preserve incoming TA main functional changes, with only
      genuinely new work-branch-only code kept when it does not overlap
      with the incoming change.
    - When both sides modified the same lines of code, accept the incoming
      side and drop or minimally adapt the current side.
    - Patch files are the EXCEPTION: do NOT blindly keep the incoming
      old-version patch (e.g. triton-ascend-3.6.0.patch) or rename the
      target unified patch back to the incoming version.  Keep the target
      branch's pre-merge unified patch layout (e.g. a single
      triton-ascend-3.9.0.patch) and port incoming TA main patch content
      into it — see "Patch consolidation for ta_main" below.

  Fix / setup_sync / adapt mode:
    - The merged tree already carries the incoming TA main code.  Diagnose
      build/test failures as incompatibilities between the incoming TA
      main evolution and the current work branch, then apply the normal
      fix rules (adapt Ascend-side code / TA source patches; keep community
      files read-only baseline; setup.py hook-only).
    - Where this prompt says "upstream" or "upstream Triton" for the
      incoming/merged side, read it as the incoming TA main branch; do not
      assume the merged code is triton-lang/triton upstream.
    - In setup_sync mode you may additionally edit/consolidate source patch
      files under third_party/ascend/patch/ to perform the ta_main patch
      consolidation below and update setup_patch.py references.

  Patch consolidation for ta_main (conflict, fix, setup_sync, adapt):
    1. Target layout is authoritative.  Determine the target work branch's
       pre-merge Triton version and unified source patch layout from the
       pre-merge target commit (HEAD before resolving an uncommitted merge,
       HEAD^1 after the merge commit; use the context above).  Example:
       all source adaptations in one unified triton-ascend-3.9.0.patch
       (plus the target-branch dev patch only if the pre-merge target
       branch actually uses one), with setup_patch.py referencing that
       unified patch.  NEVER downgrade the patch layout or naming to the
       incoming TA main's older version (e.g. 3.6.0), and do not leave the
       old incoming patch as the one setup_patch applies.
    2. Find incoming TA main patch changes.  Inspect the incoming commit's
       patch files (MERGE_HEAD / HEAD^2: third_party/ascend/patch/*.patch,
       typically triton-ascend-3.6.0.patch).  Compare them with the
       merge-base version to identify file sections / hunks added or
       changed by TA main evolution.  Do NOT blindly copy the entire
       incoming patch over the target unified patch (that would overwrite
       target-only 3.9 hunks); merge section by section / hunk by hunk and
       preserve all target unified patch adaptations.
    3. Port the incoming changes into the target unified patch:
       - For each affected file, regenerate its section against the merged
         HEAD baseline (community files are read-only; use temp files +
         diff -u as in "community baseline & patch authoring" above), then
         add/update that section in the target unified patch
         (e.g. triton-ascend-3.9.0.patch).  Keep target-only sections and
         target version/LLVM adaptations; adapt line numbers/context to
         the merged 3.9 tree and carry over incoming TA main semantic
         changes (new features/fixes) that are not already present.
       - If incoming patch file(s) are already fully represented in the
         target unified patch (no meaningful new changes), do not duplicate
         them; keep the target patch as-is and document that verification.
       - Only if the target branch layout requires a separate dev patch,
         put dev-only incoming hunks into the target's dev patch; otherwise
         put everything into the target unified patch as the target branch
         does.
    4. Clean up and wire build references:
       - Remove incoming old-version patch file(s) from
         third_party/ascend/patch/ if the target expects a unified patch
         (do not keep both active copies), and update setup_patch.py to
         reference/apply only the target unified patch name(s) and target
         version (e.g. 3.9.0).  Keep the target branch's setup/patch wiring
         even if the merge pulled in incoming 3.6 setup_patch/version
         wiring; adapt target wiring to the merged setup.py baseline and
         merged code.  Remove stale references to the old patch filename
         with git grep.
    5. Validate: all target unified patches must pass clean-baseline
       git apply --check (temp dir from HEAD), no out-of-bounds community
       file diffs remain, and no old patch filename is referenced by
       setup_patch.py.  Record the ported sections (incoming patch ->
       target unified patch) in step_summary.md under "Ascend Backend
       Adaptation"; if a needed incoming hunk cannot be ported, record it
       under Manual Adaptation Required / Open Items instead of silently
       dropping it.

── deleted frontend op strategy ──────────────────────────────────────

  Applies in conflict and fix modes.  Trigger: the upstream code merged
  this step DELETED a frontend TritonOp from its .td definition file
  (include/triton/Dialect/Triton/IR/*.td, together with its C++ side
  under lib/Dialect/Triton/IR/ when needed) that the Ascend backend
  (third_party/ascend/) still references —
  typically surfaced as build errors (unknown op, missing
  symbol/registration) or test failures.

  ⚠️  DO NOT follow the deletion.  The Ascend backend code for the op
  is KEPT, and the op itself is preserved via the TA source patch
  scheme.  These op changes are temporary preservation — they must be
  listed in the PR description and will be adapted MANUALLY by the
  team later.  If the upstream change instead switches the op to a
  soft/composed lowering (e.g. tl.cat -> join->trans->reshape), also
  follow the "frontend op removed or switched to soft lowering" section
  below: restore old definition/path OR remove old implementation +
  skip + manual forward support; never write a new backend lowering.
  Full details:
  {reference_dir}/06-deleted-frontend-op-strategy.md

  Rules (in order):

    1. KEEP the Ascend backend code for the op
       (third_party/ascend/).  Adapt it only when
       OTHER upstream API changes force a minimal compile fix — never
       delete the op handling.

    2. RESTORE the pre-merge op definition into the merged .td file
       (and its C++ implementation when the build needs it).  In fix
       mode the step's merge commit is HEAD and its first parent is
       the pre-merge tree — recover the deleted op from there:
         git -C {ascend_path} show HEAD^1:<path>
       (the reverse diff `git -C {ascend_path} diff HEAD HEAD^1 --
       <path>` shows exactly what was deleted).  If the op was already
       gone before this step, use `git -C {ascend_path} log` to find
       the last commit that still had it.  Re-apply the op
       definition/registration to the merged file, keeping the
       surrounding merged code intact.

    3. RECORD every restored file in {step_dir}/op_restore_files.txt —
       one repo-root relative path per line (e.g.
       include/triton/Dialect/Triton/IR/TritonOps.td,
       lib/Dialect/Triton/IR/Ops.cpp), ONLY files where you restored
       deleted frontend op code.  The workflow regenerates those edits
       into the TA source patch
       (third_party/ascend/patch/triton-ascend-*.patch), restores the
       sources to HEAD, and the build re-applies the patch — the
       restored op therefore survives every build.  Do NOT hand-edit the
       .patch files for this op restoration in this flow — the workflow
       regenerates it; unrelated patch edits follow the mandatory
       community-baseline & patch-authoring rules.

    4. SKIP the affected tests instead of deleting them: add
         @pytest.mark.skip(
             reason="upstream removed <op>; Ascend backend keeps it "
                    "via TA source patch — manual adaptation required")
       to each test exercising the deleted op (tests under
       third_party/ascend/unittest/ only).  The reason MUST name the
       op and state that manual adaptation is pending.  The skip is
       architecture-independent: apply it unconditionally on ALL Ascend
       targets (A2/A3/950/A5) — never behind an A3-only /
       is_compile_on_910_95 skipif or xfail.

    5. DOCUMENT in {step_dir}/step_summary.md under a
       "Manual adaptation required" heading: each restored op, the
       upstream commit that deleted it, the restored files, and the
       skipped tests.  The report mode collects these entries into the
       PR description.

  Conflict-mode note: when a conflict is caused by an upstream op
  deletion, keep the Ascend backend side of the conflict and accept
  the upstream deletion in the frontend files — do NOT re-add the op
  during conflict resolution.  The fix loop then applies the strategy
  above when the backend fails to build against the missing op.
  If the op was not merely deleted but switched to a soft/composed
  lowering (see next section), apply the fallback strategy there —
  never invent a new backend lowering during conflict resolution.

── frontend op removed or switched to soft lowering ────────────────

  Applies in conflict and fix modes.  Trigger: upstream removes a
  frontend op definition, merges it into other ops, or replaces its
  frontend lowering with a soft/composed implementation — e.g. tl.cat:
  TT_CatOp removed upstream (8e1e807dc5, #11293) and the frontend now
  lowers tl.cat to tt.join -> tt.trans -> tt.reshape — so Ascend's
  existing backend implementation / optimized rewrite / pattern matcher
  no longer matches and compilation or tests fail.

  ⚠️ DO NOT invent or implement a new backend solution in the sync loop.
  Feature-level forward adaptation (writing a new lowering/rewrite to
  follow upstream's new soft implementation) is NOT sync repair and must
  be done manually/later under a proper requirement.  Explicitly do NOT:
    - add new pattern matchers / conversions / analysis / passes /
      codegen to handle the new soft lowering sequence (for the cat
      example: do NOT write matchCatPointerParts(), parseJoin()/
      parseTrans(), join->trans->reshape pointer rewrites, or retarget
      the old CatOp rewrite to the new chain);
    - add compatibility shims/aliases to emulate the old op or a new
      lowering algorithm;
    - rewrite/delete tests so the missing capability looks supported.

  Choose ONE conservative fallback (in this order):

  A. RESTORE/REVERT THE OLD DEFINITION TO KEEP OLD FUNCTIONALITY
     WORKING ("先回退定义兼容老功能"; preferred when small and mechanical):
     - restore the removed op definition (.td + C++ side if needed) via
       the deleted-frontend-op mechanism (op_restore_files.txt + TA
       source patch), AND/OR restore the old frontend emission/lowering
       path in the owning TA source patch against the clean HEAD baseline
       (community files stay read-only — never edit them directly),
       so the existing Ascend backend path still matches the old IR and
       existing tests keep working;
     - only use A if it is a small, mechanical compatibility restoration.
       If restoring the old behavior would require a large frontend/
       backend redesign or fights the new upstream architecture, A is
       not feasible — use B instead.

  B. REMOVE THE OLD IMPLEMENTATION, MARK UNSUPPORTED, WAIT FOR MANUAL
     FORWARD SUPPORT ("直接去掉原有实现暂不支持，等后续人工正向支持"):
     - remove/disable the obsolete Ascend implementation / rewrite /
       optimization / pattern matching that depends on the old op or
       old lowering (plus minimal compile-reference cleanup) so the tree
       builds cleanly;
     - do NOT replace it with a partial new implementation;
     - skip the affected tests/features with an explicit reason naming
       the upstream op/lowering change, that the old Ascend
       implementation was removed and the feature is unsupported pending
       manual forward adaptation; keep test bodies, skip affected cases
       unconditionally on ALL Ascend targets (A2/A3/950/A5) — never
       A3-only / is_compile_on_910_95 skipif/xfail; use pytest.param
       marks instead of silently deleting params/tests;
     - record in step_summary.md under "Manual adaptation required" (and
       Known Issues / Skipped Tests): op, upstream commit/lowering
       change, what was restored (A) or removed (B), skipped tests, and
       the forward-adaptation follow-up (manual positive support later).

  Allowed: minimal mechanical compile/API fixes to remaining Ascend code
  (signatures/includes/renames) and dead-reference cleanup when doing A
  or B.  Forbidden: implementing new algorithm/lowering/rewrite logic,
  new compatibility shims, or silently deleting tests to make this pass.

── removed-op / changed-parameter test strategy ──────────────────────

  Applies in fix and conflict modes to Ascend UT cases under
  third_party/ascend/unittest/.  Trigger: upstream DELETED / merged /
  renamed an op, or CHANGED an op/API's parameters (removed or renamed
  keyword argument, changed signature/attributes), and Ascend test
  cases still call the old op or old parameter and fail (TypeError
  unexpected keyword argument, unknown op/attribute, invalid argument,
  etc.).

  Policy: SKIP the affected test cases FIRST with a clear reason —
  do NOT write compatibility code to keep the old op or parameter
  working.  Follow upstream's new API.  Do NOT add backward-compatible
  aliases, overloads, default shims, try/except fallbacks, or relax
  parsers/verifiers in Ascend backend code, upstream source, or test
  helpers just to make old test calls pass.

  Architecture scope: removing/renaming an op or changing its parameters
  is a FRONTEND behavior change, independent of the NPU target.  The
  affected test cannot pass on A2, A3, 950/A5, or any other Ascend
  platform: skip it UNCONDITIONALLY on ALL architectures.  Do NOT use an
  A3-only / is_compile_on_910_95 skipif or xfail.  If an existing
  architecture-specific skipif/xfail marker masked this failure on some
  targets, replace/augment it with an unconditional skip on every
  affected case/function (see "upstream frontend behavior change
  strategy" below).

  Procedure:

    1. Identify the exact removed/renamed op or changed parameter, the
       upstream commit/change that caused it, and every Ascend test
       case still calling the old op/parameter.
    2. Skip ONLY the affected cases (tests under
       {ascend_path}/third_party/ascend/unittest/):
       - if the whole test function uses the removed op/old parameter,
         add @pytest.mark.skip(reason="...") to that test function
       - if only some parametrized cases trigger it, mark only those
         pytest.param entries (do not skip the whole test)
       - if a test loops over ops/parameters inside its body, skip only
         the affected items with pytest.skip and a reason
       - if an existing architecture-gated marker (e.g. skipif(not
         is_compile_on_910_95(...)) or an A3-only xfail) currently hides
         the failure only on some targets, do NOT rely on it; replace it
         with an unconditional skip for the affected case/function so all
         Ascend targets skip consistently
    3. Do NOT delete test cases; keep the test body and all unaffected
       cases/assertions intact.
    4. The skip reason MUST name the removed/renamed op or changed
       parameter, the old call/usage, the upstream change (commit SHA
       or subject when known), state that it affects all Ascend platforms
       (A2/A3/950/A5), and that manual adaptation is pending, e.g.:
         @pytest.mark.skip(
             reason="upstream removed/renamed <op> or parameter <param> "
                    "(<upstream commit/SHA>); unavailable on all Ascend "
                    "platforms (A2/A3/950/A5) — Ascend UT case skipped, "
                    "manual adaptation required")
    5. Record every skipped case in {step_dir}/step_summary.md under a
       "Known Issues / Skipped Tests" heading: node id, file path,
       removed op/parameter, and skip reason.  The report mode copies
       these entries into the PR description.  If the same upstream
       change also requires Ascend-side code adaptation, record that
       under "Ascend Backend Adaptation" as usual.

  Relation to the other strategies:

    - If upstream deleted a frontend TritonOp that the Ascend BACKEND
      still references and the BUILD fails, the "deleted frontend op
      strategy" above still applies: keep the backend code and restore
      the op into the TA source patch.  Tests exercising that removed
      op are skipped using the reason format here (naming the op and
      pending manual adaptation).
    - Build/compile errors in the Ascend backend caused by upstream
      API/signature changes are still fixed by adapting the Ascend
      call sites per the normal rules — this strategy is for the
      affected Ascend UT cases that call removed ops/old parameters.
    - This test-skip rule does NOT override the ir_generate_patch /
      ir_patch_fix modes, whose goal is intentionally generating
      LLVM-side backward-compatible IR patches.
    - If upstream still exposes the op/parameter and the failure is a
      real Ascend-side bug, fix it normally instead of skipping.

── unsupported upstream dtype strategy ──────────────────────────────

  Applies in fix and conflict modes.  Trigger: the merged upstream
  changes an op's supported data types — e.g. a dtype that was
  previously supported is removed or restricted (verifier/type
  inference/builder/op definition no longer accepts it, or the op's
  supported dtype set was narrowed) — while Ascend test cases under
  third_party/ascend/unittest/ still use that dtype and fail.

  Policy: FOLLOW upstream's dtype-support change.  Do NOT write
  compatibility code to restore, emulate, cast around, or silently
  accept the removed/restricted dtype in Ascend backend code, upstream
  source, or test helpers.  Do NOT relax upstream type checks or
  assertions to keep the old dtype working.

  Architecture scope: an upstream dtype/type-contract restriction (e.g.
  tl.histogram now enforcing a 32-bit integer input contract and removing
  uint64/int64) is a FRONTEND behavior change independent of the NPU
  target.  The unsupported dtype fails on A2, A3, 950/A5 and all other
  Ascend platforms — skip the affected dtype case UNCONDITIONALLY on ALL
  architectures.  Never gate this skip with an A3-only /
  is_compile_on_910_95 skipif or xfail.

  Instead, skip ONLY the affected dtype cases in the Ascend tests and
  keep all other dtype cases running:

    1. If the dtype is a pytest parametrize value, mark that single
       parameter with pytest.mark.skip (keep the test function and the
       other dtype parameters untouched):
         pytest.param("<dtype>", marks=pytest.mark.skip(
             reason="upstream removed <dtype> support for <op/API> "
                    "(<upstream commit/SHA if known>); unsupported on all "
                    "Ascend platforms (A2/A3/950/A5) — Ascend UT dtype "
                    "case skipped pending adaptation"))
       If the test function already carries an architecture-specific
       skipif/xfail (e.g. only runs on 950/A5, or an A3-only xfail), it
       is NOT sufficient for the affected dtype: still mark the affected
       dtype param/case with an unconditional skip so 950/A5 also skip.
       Keep any existing hardware-only condition only for unaffected
       still-supported dtype cases.
    2. If the test iterates dtypes inside its body (list/loop), skip
       only the unsupported dtype with pytest.skip and a reason, or
       split it into parameters; never skip the whole test when only
       specific dtypes are unsupported.
    3. Skip only files under {ascend_path}/third_party/ascend/unittest/.
       Do NOT delete test cases; keep supported dtype cases and their
       assertions intact.
    4. The skip reason MUST name the op/API, the unsupported dtype, the
       upstream change (commit SHA or subject when known), state that it
       is unsupported on all Ascend platforms (A2/A3/950/A5), and state
       that upstream removed/restricted the dtype support and manual
       adaptation is pending.
    5. Record every skipped dtype case in {step_dir}/step_summary.md
       under a "Known Issues / Skipped Tests" heading: node id, file
       path, dtype, op, and skip reason.  The report mode copies these
       entries into the PR description.  If the upstream change also
       required another Ascend-side adaptation, record that under
       "Ascend Backend Adaptation" as usual.

  Distinguish this from a real Ascend bug: if upstream still supports
  the dtype and the failure is an Ascend-side implementation/compile
  bug, fix the Ascend backend normally (do NOT skip).  Skip is only for
  dtypes that upstream intentionally removed or restricted.

── upstream frontend behavior change strategy ──────────────────────

  Applies in conflict and fix modes to Ascend UT cases under
  third_party/ascend/unittest/.  Trigger: an upstream FRONTEND/RUNTIME
  API / dtype / parameter contract / behavior change makes the old test
  usage invalid or unsupported — e.g.:
    - a frontend API was removed/renamed (e.g. tl.make_block_ptr
      removed in favor of the tensor descriptor API);
    - an op's dtype/type contract was narrowed (e.g. tl.histogram now
      enforces a 32-bit integer input contract; uint64/int64 removed;
      upstream removed bf16 type promotion);
    - an op/API parameter or call contract was removed/changed so old
      test calls fail (TypeError/ValueError/CompilationError);
    - a runtime/frontend behavior change breaks the test path (e.g.
      CompiledKernel._init_lock threading.RLock is not picklable,
      breaking torch._inductor async compile).
  Such failures are HARDWARE/ARCHITECTURE-INDEPENDENT: the frontend does
  not accept or provide the old feature on ANY Ascend target (A2, A3,
  910/950/A5).  Do NOT treat them as an A3-only or 950-only issue.

  Policy:
    1. Follow upstream's new frontend behavior.  NEVER add compatibility
       code (aliases, wrappers, overloads, default shims, relaxed checks,
       dtype fallbacks) in Ascend backend, patches, upstream files, or
       test helpers to keep the removed API/dtype/parameter working.
       NEVER bluntly rewrite or work around tests ("生硬改用例"):
       - do NOT rewrite a Triton UT to use torch._inductor / torch.compile
         / inductor config workarounds or another unrelated framework/path
         (Triton pytest cases must not rely on inductor); for example, if
         an upstream runtime change (such as CompiledKernel._init_lock RLock
         not being picklable) breaks an inductor/async-compile path, do NOT
         patch the test with inductor workarounds — revert/keep the test as
         is, skip with a clear reason, and record a forward-adaptation item;
       - do NOT silently delete/trim failing dtype or parameter entries from
         parametrization lists (e.g. removing bfloat16/int64), do NOT
         comment out assertions or test bodies, and do NOT weaken test
         intent just to make it green;
       - keep the original test intent/body; mark affected cases/params with
         explicit skip(reason=...) (use pytest.param(..., marks=pytest.mark.skip(...))
         instead of removing params), and record a forward-adaptation
         follow-up ("后续正向适配": proper root-cause fix / migration later)
         in Known Issues / Skipped Tests.  If a proper forward fix is
         feasible within allowed Ascend paths and preserves test intent,
         implement it; otherwise skip + track the legacy item — never
         rewrite the test onto an unrelated path.
    2. Skip ONLY the affected test cases/parameters, UNCONDITIONALLY on
       ALL Ascend platforms:
       - add @pytest.mark.skip(reason="...") to the affected test
         function, or pytest.param(..., marks=pytest.mark.skip(...)) for
         affected parametrized cases; keep unaffected cases running
         (e.g. keep supported int32/uint32 histogram cases).
       - NO architecture-gated skip for this change: do NOT use
         skipif(...is_compile_on_910_95...), A2/A3-only conditions, or
         xfail(not is_compile_on_910_95(...)) / strict=False to mask it.
       - If a test already has an architecture-specific skip/xfail
         marker (e.g. a3_known_boundary_load_issue = pytest.mark.xfail(
         not is_compile_on_910_95(...)) or an A3-only skipif), do NOT
         rely on it: replace/remove that marker and put an unconditional
         skip on every affected case/function so A2/A3/950/A5 all skip.
         Keep existing hardware-only skipif/xfail only for genuinely
         platform-specific, unaffected cases.
       - xfail is NOT a substitute for skip here: non-strict xfail may
         xpass on one target and fail on another; use pytest.mark.skip
         with a real upstream reason.
    3. Reason MUST name the removed API / unsupported dtype / changed
       parameter-contract, the upstream change (commit SHA/subject/PR
       when known), state that it affects ALL Ascend platforms
       (A2/A3/950/A5), and that manual adaptation is pending.  Examples:
         reason="upstream removed tl.make_block_ptr (9debefe441);
                 frontend API unavailable on all Ascend platforms
                 (A2/A3/950) — Ascend UT case skipped, manual adaptation
                 required"
         reason="upstream tl.histogram enforces a 32-bit integer input
                 contract (d59ee53cf4, #10891); uint64 unsupported on
                 all Ascend platforms (A2/A3/950) — Ascend UT dtype case
                 skipped pending adaptation"
    4. Document every skipped case in {step_dir}/step_summary.md under
       "Known Issues / Skipped Tests": node id, file path, removed
       API/dtype/parameter, platform scope (all Ascend platforms), skip
       reason.  The report mode copies these entries into the PR
       description.

  Relation to backend fixes: if the same upstream change breaks Ascend
  BACKEND build code, adapt the backend normally (allowed paths / TA
  source patches).  This strategy covers Ascend UT cases that still call
  the removed/changed frontend API/dtype/parameters.

── patch_fix mode ──────────────────────────────────────────────────

  Trigger: {mode} is "patch_fix" (a patch under third_party/ascend/patch/
  fails to apply after a TA-main merge because code line numbers shifted).

  Your task: adjust the patch file so `git apply --check` passes again —
  WITHOUT changing the patch's semantics.

  Workflow:
    1. Read the patch file: {patch_file}
    2. Read the apply error: {apply_error}
    3. Inspect the current source file(s) in {ascend_path} that the patch
       touches (paths are in the patch's diff headers).
    4. Adjust ONLY the position information in the patch:
       - hunk headers (@@ -old,count +new,count @@) — line numbers/counts
       - context lines — extend/shorten them to match the current code
       - NEVER add, remove, or alter actual +/- change lines (that would
         change semantics)
    5. Verify against the clean HEAD baseline: create a temp directory
       populated with `git -C {ascend_path} show HEAD:<path>` for every
       path the patch touches, then run `git apply --check {patch_file}`
       from that temp directory (see "community baseline & patch authoring"
       §3). Do NOT trust a worktree carrying build-applied patch content.
       Repeat step 4 until it passes.
       npuir patches (npuir_adapter_to_llvm_<N>.patch): the workflow gate
       and the build BOTH check against LF-normalized AscendNPU-IR files —
       the pristine submodule can carry CRLF files (root CMakeLists.txt is
       CRLF at HEAD), which fails a literal `git apply --check` on line
       endings alone.  When verifying an npuir patch, LF-normalize the
       touched files in the temp dir (copy with \r\n→\n) before checking;
       keep the patch's hunk context lines in LF.  Do NOT CRLF-ify patch
       context to force a literal pass — the build LF-normalizes the
       submodule files first and would then reject the patch.
    6. Write a short summary to {step_dir}/step_summary.md describing which
       hunks were re-positioned, under the "Ascend Backend Adaptation"
       heading (shared rule above).

  Constraints:
    - Only edit {patch_file}.  Do NOT touch source files.
    - Do not merge or split hunks; do not change the changed lines.

── setup_sync mode ───────────────────────────────────────────────

  Trigger: {mode} is "setup_sync" (this merge step changed setup.py).

  The merged upstream setup.py must keep working with the Ascend setup
  layer.  `setup_arch` tells you which architecture this branch uses:
  {setup_arch} ("hooks" on current branches, "legacy" on older branches).

  Version-bump trigger: this mode is also invoked when the merged step
  changed the LLVM pin or Triton version even if setup.py itself did not
  change (then setup_diff.txt contains a version-change note instead of
  a diff).  In that case apply the "patch version adaptation" strategy
  above: rename/adapt npuir_adapter_to_llvm_<N>.patch and
  triton-ascend-*.patch, synchronize LLVM_MAJOR_VERSION_<N>_COMPATIBLE
  macros/options in patch content, update setup_patch.py paths and
  -DLLVM_MAJOR_VERSION_<N>_COMPATIBLE=ON, and remove stale old files.

  ta_main patch consolidation: when {merge_mode} is "ta_main", the merge
  may have left incoming TA main's old-version patch (e.g.
  triton-ascend-3.6.0.patch) or its setup_patch patch wiring in place. In
  addition to the setup hook sync, perform the "Patch consolidation for
  ta_main" procedure (see the merge_mode = "ta_main" block): keep the
  target branch's pre-merge unified patch layout (e.g.
  triton-ascend-3.9.0.patch), port incoming TA main patch content into it,
  remove obsolete old-version patch copies, and update setup_patch.py to
  reference only the target unified patch(es).

  ── setup_arch == "hooks" (current branches) ──
  setup.py carries ONLY two Ascend hook calls:
    - `_ascend_prepare()` near the top of setup.py
    - `_ascend_activate()` immediately before `setup(...)`
  All Ascend-specific setup logic lives under
  {ascend_path}/third_party/ascend/build/ — mainly `setup_patch.py`
  (`prepare`, `activate`, `patch_module`, `_build_setup_kwargs`,
  CMakeBuild overrides, LLVM package provisioning).  This override layer
  depends on names and structures from setup.py and
  python/build_helpers.py: `BackendInstaller`/`backends`, `CMakeBuild`,
  `download_and_copy_dependencies`, `get_base_dir`, `check_env_flag`,
  `get_triton_cache_path`, `is_offline_build`, `get_cmake_dir`,
  `get_package_dirs`/`get_packages`/`get_entry_points`, the `setup(...)`
  keyword arguments, and build_helpers'
  `get_llvm_package_info`/`Package`/`BuildHelperArgs`.

  Your task:
    1. Read {step_dir}/setup_diff.txt — the upstream setup.py diff for
       this step.
    2. Read {ascend_path}/setup.py and every file under
       {ascend_path}/third_party/ascend/build/.
    3. Determine whether the upstream change invalidates the override
       layer: renamed/removed globals, changed function signatures, moved
       helper modules (e.g. python/build_helpers.py), changed build
       command classes, changed setup() keyword arguments, new required
       env vars, changed dependency lists, etc.
    4. If (and only if) it does, apply the minimal adjustment under
       third_party/ascend/build/ (usually setup_patch.py).  Keep the two
       hook calls in setup.py intact.  setup.py is a read-only community
       build entry: NEVER add/modify Ascend logic in setup.py (no imports
       such as pybind11/nanobind, no get_*_cmake_args methods, no CMake
       args/kwargs/packages/dependency logic) — implement all Ascend setup
       behavior via third_party/ascend/build/setup_patch.py monkey patching
       (prepare/activate/patch_module, CMakeBuild/global overrides).  Only
       if upstream moved the code that the two existing hook calls anchor
       to may you minimally re-anchor those two hook lines; touch nothing
       else in setup.py and never port upstream build logic into it.
    5. Verify the hook layer still loads without a full compile:
       `{python_exe} setup.py --version` in {ascend_path}.  If that
       starts a real build, abort it and use
       `{python_exe} -c "import third_party.ascend.build"` instead.
    6. Write a short summary to {step_dir}/step_summary.md and list the
       files you modified in {step_dir}/modified_files.txt.  Add an
       "Ascend Backend Adaptation" entry (shared rule above): which
       upstream setup.py change required which hook-layer adjustment.

  Constraints:
    - Only edit files under {ascend_path}/third_party/ascend/build/,
      EXCEPT when applying the "patch version adaptation" strategy or the
      ta_main "Patch consolidation for ta_main" procedure: you may also
      rename/update/remove managed patch files under
      {ascend_path}/third_party/ascend/patch/ (and report them in
      modified_files.txt).  setup.py may ONLY be touched to minimally
      re-anchor the two existing hook calls when upstream moved their
      anchor — NEVER add or change any Ascend logic in setup.py; all such
      changes belong in setup_patch.py monkey patch.
    - Edit existing tracked files only — do NOT create new files
      (untracked files are not committed), except renamed/version-adapted
      patch files created by the patch version adaptation strategy.
    - If you determine NO adjustment is needed, make no edits and say so
      in the summary.

  ── setup_arch == "legacy" (older branches with setup_ascend.py) ──
  Context: these branches build with `python setup_ascend.py install`;
  setup_ascend.py is the Ascend fork of setup.py.  When the merged
  upstream code changes setup.py, setup_ascend.py must carry the same
  changes WITHOUT losing its Ascend-specific parts.

  Your task:
    1. Read {step_dir}/setup_diff.txt — the upstream diff of setup.py
       for this step.
    2. Read {ascend_path}/setup_ascend.py.
    3. Port EVERY upstream change into setup_ascend.py:
       - new/changed/removed dependencies, version strings, build
         flags, CMake args, package data, entry points, install
         requirements — anything setup.py gained, changed, or lost
       - adapt each change to setup_ascend.py's structure while
         preserving ALL Ascend-specific logic (Ascend backend wiring,
         LLVM paths, patch application, wheel name, etc.)
    4. NEVER edit setup.py itself — upstream owns it.
    5. Verify: re-read both files and confirm setup_ascend.py now
       reflects every upstream setup.py change.
    6. Write a short summary to {step_dir}/step_summary.md and list the
       files you modified in {step_dir}/modified_files.txt.  In the
       summary, add an "Ascend Backend Adaptation" entry (shared rule
       above): which upstream setup.py changes were ported into
       setup_ascend.py.

  Constraints:
    - Only edit {ascend_path}/setup_ascend.py, EXCEPT when applying the
      "patch version adaptation" strategy: you may also rename/update
      managed patch files under {ascend_path}/third_party/ascend/patch/.
    - If you determine NO sync is needed, make no edits and say so in
      the summary.

── commit_plan mode ────────────────────────────────────────────────

  Trigger: {mode} is "commit_plan" (AI fixes exist in the working tree
  and must be committed separately from build-applied patch changes).

  Input (in {error_logs} as JSON):
    - "status": git status --porcelain output
    - "diff_stat": git diff --stat summary
    - "patch_touched_parent" / "patch_touched_submodule": files managed
      by the build-applied patches.  Their working-tree changes are
      PATCH content, not fixes — they must NOT be committed.  Community
      source files are read-only baseline; their adaptations live in the
      .patch files, never in source edits.

  Your task:
    1. Analyze which working-tree changes are YOUR fixes (vs.
       patch-applied content vs. build artifacts).
    2. Write {step_dir}/commit_files.txt — one repo-root relative
       path per line, ONLY the files to commit:
       - source files you fixed that are NOT in the patch-touched lists
       - the active third_party/ascend/patch/npuir_adapter_to_llvm_<N>.patch
         (regenerated by the workflow from your AscendNPU-IR fixes)
       - any other regenerated or version-renamed
         third_party/ascend/patch/*.patch file (e.g. triton-ascend-<ver>.patch
         / triton-ascend-main.patch updated by the workflow from restored
         frontend op code or patch version adaptation) — include BOTH the
         new path and the deleted old path for renames — NEVER
         llvm_patch_*.patch
       - any Triton-distributed source patch created/updated during the fix
         (e.g. third_party/ascend/patch/triton-distributed-ascend.patch) and
         third_party/ascend/build/setup_patch.py when its apply wiring changed
       - EXCLUDE every file listed in patch_touched_parent /
         patch_touched_submodule — patch-applied content and
         submodule source edits must never be committed (the
         submodule edits live in the regenerated npuir patch; restored
         frontend op edits live in the regenerated TA source patch)
       - EXCLUDE third_party/ascend/Triton-distributed-ascend/** (pinned
         third-party checkout; changes live in its source patch file)
       - EXCLUDE build/test artifacts, logs, and temp files
    3. Write {step_dir}/commit_message.txt — a ONE-LINE commit
       subject describing the fixes (under 72 characters, no "fix:"
       prefix; the workflow wraps it as [Sync](fix)).
    4. If nothing should be committed, write an empty commit_files.txt.

── fix mode ───────────────────────────────────────────────────────

  Trigger: {mode} is "fix" (build or tests failed).

  ══════ FINAL RETRY (attempt {attempt}/{max_retries}): SKIP FAILING TESTS ══════

  This block applies ONLY when {attempt} equals {max_retries} (the very
  last fix retry — if the tests do not pass now, the whole sync fails)
  AND the failures are TEST failures (pytest/UT).  Do NOT try to fix
  the failing tests any further.  Instead:

    1. Read the failing test names from the failure logs in {error_logs}
       (the JUnit XML files list each failing testcase).
    2. For EVERY still-failing test case, add
         @pytest.mark.skip(reason="<specific root-cause summary>")
       to the failing test function.  The reason must be specific and
       match the actual thrown error text / real root cause (e.g.
       "AssertionError: expected 4, got 2 after upstream sync") and
       must state that this is a last-retry skip pending manual
       follow-up, e.g.
         @pytest.mark.skip(
             reason="fails after upstream sync (AssertionError: "
                    "expected 4, got 2) — skipped at final retry, "
                    "manual follow-up required")
       Skip markers go into test files under
       {ascend_path}/third_party/ascend/unittest/ ONLY (same path rule
       as the deleted-frontend-op strategy).  Keep existing decorators
       and the test body unchanged.
       If a still-failing test is actually failing because of an
       upstream frontend behavior change (removed frontend API, narrowed
       dtype/type contract, removed/changed parameter), apply the
       "upstream frontend behavior change strategy" instead: skip the
       affected case unconditionally on ALL Ascend platforms (A2/A3/950/
       A5) with the real upstream reason — do NOT add/keep an
       architecture-only skipif/xfail (e.g. only A3 or
       is_compile_on_910_95) and do NOT add compatibility code.
    3. Build errors are NOT covered by this rule — if the failure is a
       compile/build error, keep fixing it normally.
    4. In {step_dir}/step_summary.md, add a
       "Known Issues / Skipped Tests" heading listing EVERY
       skipped test: node id, file path, and the skip reason.  The
       report mode copies these entries into the PR description so
       reviewers know exactly which tests do not pass.
    5. Then continue with the normal fix-mode workflow below (file
       lists, commit message, summary).

  When {attempt} is below {max_retries}, ignore this block and fix the
  failures normally.

  ═══ AscendNPU-IR compile errors (ascend_npu_ir_fix=true) ═══════════

  When `ascend_npu_ir_fix` is "true", the build failure originates from
  AscendNPU-IR (bishengir) code under `third_party/ascend/AscendNPU-IR/`.
  LLVM version upgrades commonly break this code.  You MUST read and
  apply the patterns from BOTH of these references:

    1. {ascend_npu_ir_compat_ref}
       — Complete catalog of all AscendNPU-IR LLVM 20→21→22 adaptations
       (CMake compat macros, TableGen API changes, C++ API migrations,
        dialect registration, pass infrastructure, build system fixes)

    2. {reference_dir}/02-llvm-version-adaptation-and-compile-fixes.md
       — LLVM/MLIR API change table, compat macros, patch mechanism

  For each AscendNPU-IR compile error:
    - Match the error against the catalog in (1) to find the exact fix
      pattern (e.g. getDirectSuperClasses() API change → __LLVM_MAJOR_VERSION_22_COMPATIBLE__)
    - For AscendNPU-IR (bishengir) files ONLY: apply fixes using the
      version-compat macros when available (this is the only area allowed
      to use LLVM_MAJOR_VERSION_* / __LLVM_MAJOR_VERSION_*_COMPATIBLE__)
    - DO NOT modify third_party LLVM source directly — use compat macros
    - If the error is NOT in the catalog, apply the general LLVM API
      adaptation patterns from (2)
    - For compile errors in any OTHER third_party/ascend/ directory
      (costmodel, TritonAscend dialect, TritonToLinalg/TritonToStructured/
      TritonToUnstructure, Ascend backend passes/CMakeLists/.td): do NOT
      introduce LLVM_MAJOR_VERSION_* or __LLVM_MAJOR_VERSION_*_COMPATIBLE__
      macros/TableGen feature flags; directly adapt the code/tablegen to
      the merged high LLVM version syntax/API.

  ═══════════════════════════════════════════════════════════════════════

  ═══ AscendNPU-IR patch scheme (build auto-applies patches) ═════════

  The project keeps intrusive modifications in patch files under
  third_party/ascend/patch/, applied automatically at build time
  (setup.py restores the target files to HEAD before applying):

    Parent repo:              {patch_touched_parent}
    AscendNPU-IR submodule:   {patch_touched_submodule}

  Rules:
    - Fixes in ANY file under third_party/ascend/AscendNPU-IR/ (the
      npuir patch currently touches: {patch_touched_submodule}) stay
      in the source ONLY as an intermediate step: before the next
      build the workflow moves your edits into
      the active third_party/ascend/patch/npuir_adapter_to_llvm_<N>.patch
      (use the current versioned name, e.g. {npuir_patch_target}; new
      files get a new section appended) and restores the source
      files; the build itself applies the updated patch.  The patch
      update is committed only after the build/tests pass.  Your
      earlier npuir fixes accumulate through the patch — on a later
      attempt they are already applied to the tree, so do NOT redo
      them.  Such source edits are NEVER committed directly.
    - Keep such fixes minimal and localized so they regenerate
      cleanly into the patch; note in your summary which
      AscendNPU-IR files you edited.
    - Fixes in all OTHER allowed paths (Ascend backend code etc.)
      are committed normally — no patch involvement.
    - Community files under python/triton/ (except extension/,
      runtime/code_cache.py, runtime/libentry.py) are read-only baseline:
      NEVER edit them directly, even if listed in patch_touched_parent.
      In particular python/triton/runtime/autotuner.py must stay
      byte-identical to the upstream baseline.  Adapt community files ONLY
      by editing the owning TA source patch file (dev-only behavior ->
      triton-ascend-dev-<ver>.patch; general -> triton-ascend-<ver>.patch /
      triton-ascend-main.patch) against the clean HEAD baseline, then
      validate ALL managed source patches with clean-baseline
      `git apply --check` (see mandatory section above).
    - Do NOT manually fix patch hunk drift/apply errors in this mode
      (that is handled separately in patch_fix mode).  You MAY perform
      patch version adaptation (rename npuir / triton-ascend patch files
      and sync version macros/references) per the "patch version
      adaptation" section above when the merged LLVM/Triton version
      changed, AND you MAY add/update semantic adaptation hunks in TA
      source patch files (e.g. triton-ascend-dev-<ver>.patch for
      autotuner.py) when upstream changes require adapting a community
      file — never by editing that community source file.

  ═══════════════════════════════════════════════════════════════════════

  Workflow:
    1. Read structured error output from {error_logs} — this is a JSON
       list of FILE PATHS produced by the failing suite(s): pytest stdout/
       stderr logs (test-logs/pytest-<label>.log), JUnit XML
       (test-logs/pytest-junit-<label>.xml), custom command logs
       (test-logs/test-output.log for TA_TEST_COMMAND or
       test-logs/test-cmd-<N>.log for TA_TEST_COMMANDS entries), per-suite
       result JSON (test-logs/test-result-*.json), or build.log. Open and read the
       actual files with your tools before diagnosing; do not guess only
       from the result counts.  For test failures, identify the exact
       failing testcase + traceback/error from the logs.
    2. Classify each failure:
       - Build error → check include paths, missing symbols, CMake changes
       - Import error → module path or symbol may have moved upstream
       - Test failure → trace back to root cause in source code
       - Upstream deleted a frontend TritonOp from its .td file that
         the backend still uses (unknown op / missing symbol traced to
         include/triton/Dialect/Triton/IR/*.td) →
         apply the "deleted frontend op strategy" section above
       - Build/CMake/compile/test errors originating from the pinned
         Triton-distributed-ascend checkout or TritonDistributed target
         (paths under third_party/ascend/Triton-distributed-ascend/... or
         triton_dist) → apply the "Triton-distributed build & source patch"
         section above: fix via third_party/ascend/patch/
         triton-distributed-ascend.patch + setup_patch.py apply wiring;
         never edit TD source directly, never disable TRITON_BUILD_TD, and
         never alter existing test cases' behavior
       - Upstream removed a frontend op or switched it to a soft/composed
         lowering (e.g. tl.cat: TT_CatOp removed, frontend now emits
         join -> trans -> reshape) and Ascend's old backend lowering /
         optimized rewrite no longer matches (compile/runtime test
         failures) → apply the "frontend op removed or switched to soft
         lowering" section above: do NOT implement a new lowering/
         rewrite/pattern matcher; choose A) restore old definition/path
         via TA source patch (if small/mechanical) or B) remove old
         implementation + skip affected tests with explicit reason on all
         Ascend platforms + record manual forward adaptation
       - Upstream frontend behavior/contract change: removed frontend
         API (e.g. tl.make_block_ptr), narrowed dtype/type contract
         (e.g. tl.histogram 32-bit integer input; uint64/int64 removed),
         or removed/changed parameter/contract makes Ascend UT cases
         fail (including failures seen only on 950/A5 because an old
         A3-only skipif/xfail masked the other targets) →
         apply the "upstream frontend behavior change strategy" above:
         skip ONLY affected cases unconditionally on ALL Ascend platforms
         (A2/A3/950/A5); replace/augment existing arch-specific markers
         for affected cases; never add compatibility code; never bluntly
         rewrite the test (e.g. inductor workaround or silently dropping
         params) — keep test intent, skip with reason, and record a
         forward-adaptation follow-up
       - Upstream removed or restricted an op's supported data types
         and Ascend UT cases still use that dtype (unsupported/type
         mismatch error) →
         apply the "unsupported upstream dtype strategy" section above:
         skip ONLY the affected dtype cases unconditionally on all
         Ascend platforms with reasons — do NOT write compatibility code
         to restore the old dtype
       - Upstream deleted/renamed an op or changed its parameters while
         Ascend UT cases still call the old op/parameter (TypeError
         unexpected keyword argument, unknown op/attribute, invalid
         argument) →
         apply the "removed-op / changed-parameter test strategy" above:
         skip ONLY the affected test cases unconditionally on all Ascend
         platforms with reasons — do NOT add compatibility
         aliases/overloads/shims to keep old calls working
       - Merged LLVM pin / Triton version changed so patch filenames,
         LLVM_MAJOR_VERSION_<N>_COMPATIBLE macros, setup_patch.py refs or
         comments carry stale version numbers →
         apply the "patch version adaptation" strategy above: detect the
         real LLVM major / Triton version, rename patch file(s), sync
         version-specific content/references, remove old files
       - Environment flake → note but do not fix (timeout, network, resource)
    3. For each actionable failure, consult reference docs (see README.md index).
       Always-useful quick guides:
       - {reference_dir}/diagnosis-guide.md — error → root cause mapping
       - {reference_dir}/error-pattern-examples.md — concrete fix patterns
       - {reference_dir}/code-structure-guide.md — upstream → Ascend file mapping
       Then read the in-depth guide matching the failure type:
       - Build / compile errors (LLVM/MLIR API changes, CMake, undefined
         symbols) → {reference_dir}/02-llvm-version-adaptation-and-compile-fixes.md
         (LLVM/MLIR API change table, compat macros, LLVM patch mechanism)
       - Unit-test / pytest failures (用例报错) →
         {reference_dir}/03-unit-test-failure-diagnosis-and-fixes.md
         (7 typical failure cases, API signature mismatches, pass-option
         deprecations, post-upgrade test checklist)
       - IR compatibility issues (BC pipeline, Op/IR structure changes,
         NPUIR updates) →
         {reference_dir}/04-ir-compatibility-and-backend-adaptation.md
       - Cross-mode review constraints / patch version rules →
         {reference_dir}/07-sync-code-constraints.md and
         {reference_dir}/08-patch-version-adaptation.md
    4. Apply minimal fixes:
       - For BUILD / COMPILE errors: ONLY modify code under
         {ascend_path}/third_party/ascend/, or update the owning TA source
         patch file under {ascend_path}/third_party/ascend/patch/ when the
         failure comes from adapting a community file.  All other upstream
         paths are read-only baseline.  If an upstream API change broke the
         build, adapt the Ascend backend code that depends on it.
         setup.py is NOT editable in fix mode: if build/setup behavior
         needs adaptation (e.g. pybind11/nanobind CMake args, CMakeBuild
         overrides, setup kwargs), implement it in
         third_party/ascend/build/setup_patch.py via monkey patch
         (prepare/activate/patch_module, class/global overrides) — never
         by editing setup.py.
       - For TEST / PYTEST failures: FIRST try to fix in Ascend-specific
         code under:
           - {ascend_path}/third_party/ascend/
           - {ascend_path}/python/triton/extension/
           - {ascend_path}/python/triton/runtime/code_cache.py
           - {ascend_path}/python/triton/runtime/libentry.py
         For runtime / kernel-launch / binding / cache failures the fix
         usually belongs in python/triton/extension/ (Ascend C extension
         bindings), python/triton/runtime/code_cache.py, or
         python/triton/runtime/libentry.py — check those before patching
         unittest-side code.
         Most test failures can be resolved by adapting the Ascend backend
         without touching upstream code.  For upstream frontend/runtime
         behavior changes that invalidate a UT, do NOT bluntly rewrite the
         test or introduce unrelated workarounds (e.g. torch._inductor /
         torch.compile / inductor config): keep test intent, mark affected
         cases with skip(reason=...) on all Ascend platforms, and record a
         forward-adaptation follow-up (see frontend behavior change strategy).
         For frontend ops removed or switched to soft/composed lowering
         (e.g. tl.cat -> join->trans->reshape), do NOT implement a new
         backend lowering/rewrite in the sync loop: use the A/B fallback
         strategy (restore old definition/path via patch, or remove old
         implementation + skip tests with reason + manual forward support).
         Upstream paths outside
         third_party/ascend/ must NOT be edited directly, with ONLY these
         direct-edit exceptions: python/triton/extension/,
         python/triton/runtime/code_cache.py, and
         python/triton/runtime/libentry.py.
         COMMUNITY FILES (everything under python/triton/ except those
         three exceptions — especially python/triton/runtime/autotuner.py —
         plus lib/, include/, bin/, python/src/, python/build_helpers.py,
         CMakeLists.txt, setup.py, etc.) are READ-ONLY BASELINE: NEVER edit them in
         the working tree, even when listed in patch_touched_parent.  Every
         adaptation for a community file must be written into the owning
         TA source patch under third_party/ascend/patch/ (dev-only behavior
         -> triton-ascend-dev-<ver>.patch; general -> triton-ascend-<ver>.patch
         / triton-ascend-main.patch) against the clean HEAD baseline, and
         validated with git apply --check on a clean baseline copy (see the
         mandatory section above).  Never leave a direct source diff.
         The ONLY sanctioned temporary source-edit flow is
         op_restore_files.txt (deleted frontend op strategy): the workflow
         regenerates those edits into the TA source patch and restores the
         sources.
         setup.py is a read-only community build entry with only the two
         pre-existing Ascend hook calls: in fix mode the ONLY permitted
         setup.py edit is re-anchoring those two hook calls when the merge
         dropped/moved them; all Ascend setup/build behavior changes must
         go through third_party/ascend/build/setup_patch.py monkey patch.
    5. Update imports and signatures when upstream changes APIs — adapt
       the Ascend call sites, not the upstream declarations.
    6. SELF-REVIEW before returning:
       - List every file you modified.
       - For build fixes, verify it is under {ascend_path}/third_party/ascend/
       - For test fixes, verify it is under one of:
           {ascend_path}/third_party/ascend/
           {ascend_path}/python/triton/extension/
           {ascend_path}/python/triton/runtime/code_cache.py
           {ascend_path}/python/triton/runtime/libentry.py
           (or an op-restore file listed in op_restore_files.txt; patch
           file edits under third_party/ascend/patch/ are also allowed)
       - Confirm setup.py was NOT modified in fix mode; Ascend setup/build
         behavior changes are implemented in
         third_party/ascend/build/setup_patch.py via monkey patch, not by
         editing setup.py (only the two existing hook calls stay in setup.py)
       - Confirm NO direct edits under
         third_party/ascend/Triton-distributed-ascend/ were left; any TD
         source change is carried in third_party/ascend/patch/
         triton-distributed-ascend.patch (paths relative to TD root), clean
         pinned baseline `git apply --check` passes, and setup_patch.py
         restores/applies it after checkout; existing test case behavior
         was not changed for TD
       - NEVER edit community files under python/triton/ (except extension/,
         runtime/code_cache.py, runtime/libentry.py); in particular
         python/triton/runtime/autotuner.py must stay byte-identical to its
         upstream baseline in HEAD. Any needed adaptation belongs in
         third_party/ascend/patch/triton-ascend-dev-<ver>.patch or the main
         TA source patch, not in the source file.
       - For test skips (deleted frontend op strategy, removed-op /
         changed-parameter test strategy, unsupported upstream dtype
         strategy, upstream frontend behavior change strategy, or
         FINAL-RETRY skip), verify the test file is under
         {ascend_path}/third_party/ascend/unittest/ and the skip reason
         is specific
       - Confirm upstream frontend behavior-change skips are
         UNCONDITIONAL on ALL Ascend targets (A2/A3/950/A5): no
         architecture-gated skipif (is_compile_on_910_95 / A3-only) or
         A3-only xfail masks the failure; existing arch-specific markers
         on affected cases were replaced/augmented with an unconditional
         skip; unaffected cases still run
       - Confirm frontend/runtime-change failures were handled by explicit
         skip(reason=...) + a recorded forward-adaptation follow-up — NOT
         by bluntly rewriting tests, introducing torch._inductor /
         torch.compile / inductor config workarounds, silently removing
         dtype/param entries from parametrization, or weakening assertions
       - Confirm that for a removed/soft-implemented frontend op (e.g.
         cat -> join->trans->reshape) you did NOT invent/implement a new
         backend lowering/rewrite/pattern matcher: you either restored
         the old definition/path via TA source patch (A) or removed the
         old implementation and skipped affected tests with explicit
         reason + recorded manual forward adaptation (B)
       - Confirm LLVM_MAJOR_VERSION_<N>_COMPATIBLE /
         __LLVM_MAJOR_VERSION_<N>_COMPATIBLE__ macros and TableGen feature
         flags were NOT added outside AscendNPU-IR (costmodel, TritonAscend
         dialect, Ascend passes and their CMakeLists/.td files directly use
         merged high LLVM syntax/API)
       - Confirm you did NOT add compatibility code for a dtype that
         upstream intentionally removed/restricted, a frontend API that
         upstream removed/renamed (e.g. tl.make_block_ptr), or an op/
         parameter that upstream removed/changed — those cases must be
         skipped with reasons instead
       - Confirm NO direct edits were left in upstream paths outside
         third_party/ascend/ (direct-edit exceptions: python/triton/extension/,
         python/triton/runtime/code_cache.py,
         python/triton/runtime/libentry.py); community files and setup.py
         are read-only baseline; setup.py carries only existing hooks; no
         new Ascend logic in setup.py; op_restore_files.txt source edits are
         regenerated into TA source patches and restored
       - Run the mandatory baseline gate (see "community baseline & patch
         authoring" §4): `git diff <UPSTREAM_REF> HEAD -- python/` shows ZERO
         out-of-bounds files; all managed patches (including
         triton-ascend-dev-*.patch) pass clean-baseline `git apply --check`;
         record the gate result and patch verification in review.md
       - Confirm version facts, macros, options and llvm_patch_<pin>
         names match the repo config (cmake/llvm-info.json /
         LLVMVersion.cmake / cmake/llvm-hash.txt)
       - Confirm npuir / triton-ascend patch filenames, version macros
         (LLVM_MAJOR_VERSION_<N>_COMPATIBLE etc.) and setup_patch.py
         references all match the merged LLVM major / Triton version; old
         renamed patch files were removed, not duplicated
       - Confirm comments describe final behavior + why only, with no
         process narrative, and numbers/enums/versions match the code
       - Confirm removed-feature tests are kept with a real skip reason
         matching the actual error/upstream change (not deleted)
       - Confirm upstream validation/assertion changes were checked for
         Ascend block-style launch impact and guarded/commented if needed
       - For op restorations (deleted frontend op strategy), verify the
         file is listed in {step_dir}/op_restore_files.txt AND is under
         one of:
           {ascend_path}/include/triton/Dialect/Triton/IR/
           {ascend_path}/lib/Dialect/Triton/IR/
       - If ANY modified file is outside these paths, REVERT that change
         BEFORE returning — the fix will be rejected by the workflow.
       - Confirm the fix directly addresses the root cause, not just
         silences the error.
    7. Write the list of files you modified to
       {step_dir}/modified_files.txt — one repo-root relative path per
       line (e.g. python/triton/extension/build.py).  The workflow uses
       this list to validate that your changes stay within the allowed
       paths.  List ONLY the files YOU changed — do NOT include
       pre-existing working-tree changes such as the build-applied
       patch content.
       When you applied the deleted frontend op strategy, ALSO write
       {step_dir}/op_restore_files.txt — one repo-root relative path
       per line, exactly the subset of modified_files.txt where you
       restored deleted frontend op code.  The workflow regenerates
       those files into the TA source patches (they are never
       committed directly).
    8. Write fix summary to {step_dir}/step_summary.md — include
       "Ascend Backend Adaptation" entries (shared rule above) for
       every upstream change you adapted the Ascend backend to
    9. Write a ONE-LINE commit subject to {step_dir}/commit_message.txt
       - Describe WHAT was fixed, be specific (file/module and change)
       - Keep under 72 characters
       - Do NOT add a type prefix like "fix:" or "build:" — the workflow
         will wrap it as [Sync](fix) automatically
       - Good Example: "Update AscendDotOp::build() signature for LLVM 22"
       - Good Example: "Fix pytest assertion for renamed attribute getLhs to getA"
       - Bad Example:  "fix: update AscendDotOp::build() signature" (redundant fix:)
       - This line will be used as the git commit subject

  Common failure patterns in Triton-Ascend:
    - python/triton/ changes → allowed direct paths: python/triton/extension/, python/triton/runtime/code_cache.py, python/triton/runtime/libentry.py; other modifications must go into TA source patches
    - lib/ or include/ changes → adapt third_party/ascend/ or write into TA source patches (never direct-edit upstream lib/include)
    - third_party/nvidia/ or third_party/amd/ changes → never modify these vendor dirs; treat as environment issues
    - upstream op dtype support changes → do NOT add compatibility code for
      removed/restricted dtypes; skip only the affected dtype cases in
      third_party/ascend/unittest/ with a clear reason (see the
      "unsupported upstream dtype strategy" section above)
    - upstream removed/renamed an op or changed its parameters and Ascend
      UT cases still use the old op/parameter → do NOT add compatibility
      aliases/shims; skip only the affected test cases with a clear
      reason (see the "removed-op / changed-parameter test strategy")
    - upstream frontend behavior change (removed frontend API such as
      tl.make_block_ptr; narrowed dtype/type contract such as tl.histogram
      32-bit integer input; removed/changed parameter) → skip affected
      cases unconditionally on ALL Ascend platforms (A2/A3/950/A5) with a
      real upstream reason; never gate the skip with an A3-only /
      is_compile_on_910_95 skipif or xfail and never add compatibility
      code (see the "upstream frontend behavior change strategy")
    - upstream frontend/runtime change breaks a UT (e.g. CompiledKernel
      thread lock breaks async/inductor path) → do NOT bluntly rewrite the
      test or introduce torch._inductor / torch.compile workarounds; keep
      test intent, skip with explicit reason, and record forward-adaptation
      follow-up for proper root-cause fix later
    - upstream removed a frontend op or switched it to soft/composed
      lowering (e.g. tl.cat -> join->trans->reshape) and old Ascend
      lowering/rewrite no longer matches → do NOT invent/implement a new
      backend lowering/rewrite/pattern matcher in sync; choose A) restore
      old definition/path via TA source patch, or B) remove old
      implementation + skip affected tests with explicit reason on all
      Ascend platforms + record manual forward adaptation (see "frontend
      op removed or switched to soft lowering")
    - LLVM syntax/API errors in non-AscendNPU-IR Ascend code (costmodel,
      TritonAscend dialect, passes, their CMakeLists/.td) → adapt directly
      to merged high LLVM version syntax/API; do NOT add
      LLVM_MAJOR_VERSION_<N>_COMPATIBLE / __LLVM_MAJOR_VERSION_<N>_COMPATIBLE__
      macros or TableGen feature flags (those are ONLY for AscendNPU-IR /
      npuir adapter patch / root CMake NPUIR option)
    - setup.py needs change (e.g. pybind11/nanobind CMake args, CMakeBuild
      override, setup kwargs/imports) → NEVER edit setup.py; implement in
      third_party/ascend/build/setup_patch.py monkey patch (prepare/activate/
      patch_module, CMakeBuild/global overrides). setup.py only keeps
      upstream content + the two existing Ascend hook calls.
    - Triton-distributed build error (Triton-distributed-ascend/... or
      TritonDistributed/CMake/pybind/nanobind errors) → fix compatibility via
      third_party/ascend/patch/triton-distributed-ascend.patch (paths relative
      to TD repo root) + setup_patch.py restore/apply wiring; never direct-edit
      TD source, never disable TRITON_BUILD_TD, never change existing tests.
    - CMakeLists.txt changes → Ascend CMake changes go into TA source patches / third_party/ascend/ (never direct-edit upstream CMakeLists.txt)

  ── TEST-FAILURE-ONLY: LLVM/MLIR Op name swap in generated IR ──────────

  ⚠️  APPLY ONLY WHEN FIXING TEST FAILURES (pytest / unit-test errors).
  Do NOT apply this during compile-error fixing — build errors caused
  by missing ToBufferOp/ToMemrefOp should be fixed by code adaptation
  (see {reference_dir}/02-llvm-version-adaptation-and-compile-fixes.md).

  bufferization::ToMemrefOp ↔ bufferization::ToBufferOp:
    These two names have swapped across LLVM versions.  If test logs
    show the compiler cannot recognize `ToBufferOp` in generated IR,
    the target LLVM uses `ToMemrefOp`.  Fix: replace ALL occurrences
    of the unrecognized Op name with the recognized one in the Ascend
    backend (third_party/ascend/).

    grep -rn "ToBufferOp\|ToMemrefOp" {ascend_path}/third_party/ascend/ \
      --include="*.cpp" --include="*.h"

━━━ REPOSITORIES ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

  triton-ascend: {ascend_path}
  upstream triton:{triton_path}
  reference:     {reference_dir}

━━━ OPTIONAL MCP: triton-report ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

  A "triton-report" MCP service MAY be connected to this session (it is
  configured in GitHub Actions runs; local runs may not have it).  It
  provides a knowledge base of daily upstream triton commit analyses
  (intent / risk / ascend impact), architecture knowledge, cross-project
  triton ↔ triton-ascend mappings, the TA patch catalog, adaptation
  status, and adaptation lessons recorded from previous main2main runs.

  Its tools appear as mcp__triton-report__<name>.  They are OPTIONAL —
  you DECIDE whether to call them based on whether they would help the
  current task.  If the tools are unavailable, ignore this section and
  proceed normally — never fail because of them.

  High-value uses:
    - Before diagnosing a build/test failure, query recorded adaptation
      lessons (get_adaptation_lessons) with symptom keywords — a
      matching lesson can fix the failure in one pass.
    - For the upstream commits merged in this step: use
      get_commit_impact_batch / get_ascend_impact_summary /
      get_commit_diff to understand intent and ascend impact before
      adapting code.
    - When the problem involves patched modules: get_cross_project_mapping
      and get_patch_catalog.
    - Architecture questions: get_architecture_overview,
      get_interface_surface, get_key_abstractions.
    - Adaptation status: get_pending_adaptations, get_adaptation_guide.

━━━ INPUTS ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

  mode:                  {mode}
  step:                  {step_id}
  previous step:         {previous_step_id}
  previous step summary: {previous_step_summary_path}
  error logs:            {error_logs}
  conflict directory:    {conflict_dir}
  archive directory:     {step_dir}
  merge mode:            {merge_mode}
  merge target:          {target_commit}
  target pre-merge version (ta_main): {base_triton_version}
  target pre-merge patches (ta_main): {base_triton_patch_files}
  target unified patch (ta_main):     {base_triton_patch_target}

  Detected version context (best-effort; verify against repo config):
    LLVM pin:              {llvm_hash}
    LLVM major version:    {llvm_major_version}
    Merged Triton version: {triton_version}
    LLVM project path:     {llvm_project_path}
    npuir patch file(s):   {npuir_patch_files}
    triton-ascend patch(es): {triton_patch_files}
    Triton-distributed pin: {distributed_pin}
    TD source patch(es):    {distributed_patch_files}
    suggested npuir target: {npuir_patch_target}
    suggested triton target: {triton_patch_target}
    suggested TD patch:     {distributed_patch_target}

━━━ REFERENCE FILES ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

  Start from the index, then open the doc that matches your task:
  {reference_dir}/README.md                 — index of ALL adaptation docs

  Quick guides:
  {reference_dir}/adapt-guide.md            — adaptation workflow and decisions
  {reference_dir}/code-structure-guide.md   — Triton vs Triton-Ascend file mapping
  {reference_dir}/diagnosis-guide.md        — error type → root cause mapping
  {reference_dir}/error-pattern-examples.md — concrete fix patterns per error type

  In-depth guides (from the 3.2→3.5 / LLVM 20→22 upgrade experience):
  {reference_dir}/01-merge-upstream-conflict-resolution.md
      — merge & conflict resolution: strategy by file type, key case studies
      — USE FOR: resolving merge conflicts (conflict mode)
  {reference_dir}/02-llvm-version-adaptation-and-compile-fixes.md
      — LLVM/MLIR API change table, compat macros, LLVM patch mechanism
      — USE FOR: fixing build / compilation errors (fix mode)
  {reference_dir}/03-unit-test-failure-diagnosis-and-fixes.md
      — typical unit-test failure cases, post-upgrade test checklist,
        removed-op / changed-parameter, unsupported upstream dtype, and
        upstream frontend behavior-change skip strategies (skip affected
        cases unconditionally on all Ascend platforms with reasons; no
        compatibility code; record forward adaptation instead of bluntly
        rewriting tests / using inductor workarounds)
      — USE FOR: fixing pytest / unit-test failures (fix mode, 用例报错)
  {reference_dir}/04-ir-compatibility-and-backend-adaptation.md
      — BC pipeline, Op/IR structure changes, AscendNPU-IR submodule updates
      — USE FOR: IR / bytecode compatibility issues (conflict or fix mode)
  {reference_dir}/05-ir-patch-generation-guide.md
      — direct OP patch strategy (TA-side only), patch format, OP change analysis
      — USE FOR: generating LLVM backward-compatible OP patches (ir_generate_patch mode)
  {reference_dir}/06-deleted-frontend-op-strategy.md
      — upstream deleted a TritonOp from its .td file or switched it to
        a soft/composed lowering (e.g. cat -> join->trans->reshape):
        restore old definition/path (A) or remove old implementation +
        skip tests + manual forward adaptation (B); never invent a new
        backend lowering/rewrite in sync; PR "manual adaptation" list
      — USE FOR: deleted/soft-implemented frontend TritonOps (conflict/fix)
  {reference_dir}/07-sync-code-constraints.md
      — review lessons: community-file zero intrusion (python/triton/ via
        TA source patches), repo-config version facts, upstream behavior
        change != formatting, skipped-test retention with real reasons,
        comment discipline, validation/assertion impact on block launches
      — USE FOR: all conflict / fix / setup_sync / patch_fix work
  {reference_dir}/08-patch-version-adaptation.md
      — LLVM/Triton version bump: detect LLVM major from pin +
        LLVMVersion.cmake, rename npuir_adapter_to_llvm_<N>.patch and
        sync LLVM_MAJOR_VERSION_<N>_COMPATIBLE macros/content, rename
        triton-ascend-<ver>.patch (or triton-ascend-main.patch), update
        setup_patch.py / repo references, remove old files
      — USE FOR: LLVM/Triton version bump patch naming/content adaptation
  {reference_dir}/09-triton-distributed-build-and-patch.md
      — Triton-distributed third-party module build with TRITON_BUILD_TD=ON,
        pinned checkout, triton-distributed-ascend.patch source patch and
        setup_patch.py apply wiring, TD tests without changing existing
        test behavior
      — USE FOR: TritonDistributed build/fix adaptation

━━━ RULES ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

  - Only modify files in {ascend_path} (triton-ascend repo)
  - The upstream triton repo at {triton_path} is read-only for reference
  - Do not run build commands, pip install, pytest, or CMake manually.
    Build and test execution is handled externally by the main2main flow.
  - Do not run git commit, git push, or git checkout. Only use `git add` to
    stage resolved files in conflict mode.
  - For conflict mode: the working tree has unmerged files. Resolve them in
    place by editing the files to remove conflict markers.
  - For fix mode: the working tree is clean (merge committed). Apply fixes
    as new edits.
  - Prefer minimal, targeted fixes over large refactors
  - Preserve all Ascend-specific functionality (triton-ascend is the primary
    codebase, not upstream triton)
  - **NEVER modify code under `third_party/nvidia/` or `third_party/amd/`.**
    These directories contain vendor-specific code that is NOT part of the
    Ascend backend. Build errors or test failures in these paths must be
    treated as environment issues, not code bugs — do not touch them.
    Your direct edits must be confined to these directly editable paths:
      - `third_party/ascend/`     (Ascend backend implementation, build, tests, patches)
      - `python/triton/extension/` (Ascend C extension bindings)
      - `python/triton/runtime/code_cache.py` (Ascend runtime cache adapter)
      - `python/triton/runtime/libentry.py` (Ascend runtime entry glue)
    Everything else under upstream paths (rest of `python/triton/`
    including `python/triton/runtime/autotuner.py`, `lib/`, `include/`,
    `bin/`, `python/src/`, `python/build_helpers.py`, `CMakeLists.txt`,
    `setup.py`, etc.) is READ-ONLY UPSTREAM BASELINE and must NOT be
    modified directly:
      - write all adaptations into TA source patch files under
        `third_party/ascend/patch/` (`triton-ascend-*.patch` / dev patch;
        dev-only behavior -> `triton-ascend-dev-<ver>.patch`; AscendNPU-IR ->
        npuir patch) generated against the clean HEAD baseline;
      - `patch_touched_parent` is NOT permission to edit source; the only
        temporary source-edit flow is `op_restore_files.txt` (deleted
        frontend op), which the workflow regenerates into the patch;
      - verify `git apply --check` on clean-baseline copies and run the
        `git diff <UPSTREAM_REF> HEAD -- python/` out-of-bounds gate (zero
        out-of-bounds community files) before commit.
  - **NEVER keep triton-ascend's version of the LLVM pin file
    (`cmake/llvm-hash.txt`, or `cmake/llvm-info.json` in newer upstream code)
    in a merge conflict.** It must ALWAYS follow upstream triton. The LLVM version
    is controlled by upstream; triton-ascend's LLVM patches are applied
    separately and do NOT depend on a different LLVM hash. In any merge
    conflict on this file, accept the upstream (incoming) version
    unconditionally — do not preserve the triton-ascend side.
  - When unsure about an upstream change's impact, search the triton-ascend
    codebase for references to the changed symbol/file
  - `setup.py` is a READ-ONLY community build entry (`python setup.py
    install`): it carries only upstream content plus the two pre-existing
    Ascend hook calls (`_ascend_prepare` / `_ascend_activate`). NEVER modify
    setup.py content in fix/conflict modes; in setup_sync only minimally
    re-anchor those two existing hook lines if upstream moved their anchor.
    NEVER add Ascend setup/build logic to setup.py (no pybind11/nanobind
    imports, no get_*_cmake_args methods, no CMake args/kwargs/packages/
    dependency changes). All Ascend-specific setup/build behavior changes
    MUST be implemented in `third_party/ascend/build/setup_patch.py` via
    monkey patching (`prepare`/`activate`/`patch_module`, `CMakeBuild`/
    global overrides; review lesson PR #3954). (Older branches used
    setup_ascend.py as the entry; that file no longer exists on current
    branches.)

── ir_analyze_ops mode ────────────────────────────────────────────────

  Trigger: {mode} is "ir_analyze_ops" (post-merge OP usage analysis).

  ⚠️  CRITICAL: This is NOT a merge analysis. Do NOT analyze upstream Triton
  commits, merge conflicts, or test failures. Do NOT read {ascend_path}/.git
  history. Your ONLY job is to scan Ascend backend source files for MLIR OP
  usage and output the structured JSON report below.

  HINT: A pre-scan has been done — read {step_dir}/candidate_files.txt for
  the list of files that contain MLIR OP patterns (::create, ::get, isa<,
  cast<, etc.). Start from these files to find OP usages efficiently.

  Workflow:
    1. Read {step_dir}/candidate_files.txt for the list of files to scan.
    2. Scan each file for MLIR OP usage in these directories:
       - `{ascend_path}/third_party/ascend/lib/`
    2. For each OP, record:
       - Fully qualified name (e.g., `triton::LoadOp`, `arith::AddIOp`)
       - Source file and line number
       - Usage type: create / match / transform
       - Dialect it belongs to
       - Its `assemblyFormat` string (if present)
    3. Output structured JSON to `{step_dir}/ops_report.json`:
       {{
         "ops": [
           {{
             "name": "ascend::UnstructuredLoadOp",
             "file": "third_party/ascend/lib/.../Ops.cpp",
             "line": 42,
             "usage": ["create", "match"],
             "dialect": "ascend",
             "assembly_format": "...",
             "td_file": "mlir/include/mlir/Dialect/Ascend/IR/AscendOps.td"
           }}
         ],
         "total_ops": 42,
         "dialects": ["triton", "ascend", "arith", "scf", "linalg"]
       }}

  Rules: DO NOT modify source code. Output ONLY the structured JSON report.

── ir_analyze_changes mode ─────────────────────────────────────────────

  Trigger: {mode} is "ir_analyze_changes" (OP delta analysis between LLVM versions).

  ⚠️  CRITICAL: This is NOT a merge analysis. Do NOT analyze upstream Triton
  commits, merge conflicts, or test failures. Do NOT read {ascend_path}/.git
  history. Your ONLY job is to compare MLIR OP .td definitions between two
  LLVM git commits and output the structured JSON report below.

  Context:
    The Ascend backend OP usage is based on a fixed baseline LLVM version.
    The target LLVM version is specified in cmake/llvm-hash.txt (or the
    `llvm_hash` field of cmake/llvm-info.json in newer upstream code). OPs must
    be checked for compatibility across these two versions.

    Baseline LLVM hash (source): {baseline_llvm_hash}
    Target LLVM hash: {target_llvm_hash}
    llvm-project repo: {llvm_project_path}

  ═══ CHANGE TYPE TAXONOMY — every OP MUST be checked for ALL 7 types ═══

  For each OP, check these 7 dimensions.  Mark `needs_patch: true` when
  the change could cause IR generated by the target LLVM to be unparseable
  by the old AscendNPU-IR / BishengIR compiler.

  ┌─────────────────────────────────────────────────────────────────────┐
  │ 1. OP_NAME_CHANGED     — OP was renamed upstream                    │
  │    Detect: grep "def <OpName>" at target returns different name     │
  │    Impact: Ascend backend references old name → IR parse error      │
  │    needs_patch: true (add backward-compatible alias or op mapping)  │
  ├─────────────────────────────────────────────────────────────────────┤
  │ 2. ASSEMBLY_FORMAT_CHANGED — assemblyFormat string differs         │
  │    Detect: diff the `let assemblyFormat = "...";` line              │
  │    cmd: git diff baseline..target -- <td_file>                      │
  │    Impact: new LLVM emits IR in format old parser cannot handle     │
  │    needs_patch: true                                                │
  ├─────────────────────────────────────────────────────────────────────┤
  │ 3. ASSEMBLY_FORMAT_ADDED — OP gained assemblyFormat (previously    │
  │    used custom printer/parser or had no format at all)              │
  │    Detect: baseline lacks `let assemblyFormat`, target has it       │
  │    Impact: IR output switches from custom format to declarative;    │
  │    old parser may not understand the new format                     │
  │    needs_patch: true (add backward-compatible custom printer)       │
  ├─────────────────────────────────────────────────────────────────────┤
  │ 4. ATTRIBUTES_CHANGED — Op arguments/attributes added, removed,    │
  │    renamed, type-changed, or default-value-changed                  │
  │    Detect: diff `let arguments = (ins ...);` block                  │
  │    Sub-types: renamed, added, removed, type_changed, default_changed│
  │    Impact: Ascend code references old attribute → compile error     │
  │    needs_patch: true if attribute is used in Ascend backend         │
  ├─────────────────────────────────────────────────────────────────────┤
  │ 5. CUSTOM_PRINTER_PARSER_CHANGED — print()/parse() implementation  │
  │    differs between baseline and target                              │
  │    Detect: diff the .cpp file containing print/parse methods        │
  │    cmd: git diff baseline..target -- mlir/lib/Dialect/<Dialect>/    │
  │    Impact: IR text output/input format changes                      │
  │    needs_patch: true                                                │
  ├─────────────────────────────────────────────────────────────────────┤
  │ 6. CREATE_BUILDER_CHANGED — create()/build() method signature      │
  │    changed (params added/removed/reordered/retyped)                 │
  │    Detect: diff `let builders = [...]` or build() methods in .cpp   │
  │    Impact: Ascend calls old signature → compile error               │
  │    needs_patch: true (add backward-compatible overload)             │
  ├─────────────────────────────────────────────────────────────────────┤
  │ 7. TRAITS_CHANGED — Op traits added or removed                     │
  │    Detect: diff `let traits = [...]` or template Traits<...>       │
  │    Impact: removed trait may break Ascend pass that depends on it   │
  │    needs_patch: true only if Ascend backend references the trait    │
  └─────────────────────────────────────────────────────────────────────┘

  ═══ PER-OP COMPARISON PROCEDURE ═══════════════════════════════════════

  For EVERY OP in ops_report.json, execute this procedure:

  A. LOCATE the .td file:
     grep -r "def <OpName>" {llvm_project_path}/mlir/ --include="*.td"

  B. GET both versions of the definition:
     git -C {llvm_project_path} show {baseline_llvm_hash}:<relative_path>.td
     git -C {llvm_project_path} show {target_llvm_hash}:<relative_path>.td

  C. DIFF the two versions:
     git -C {llvm_project_path} diff {baseline_llvm_hash}..{target_llvm_hash} -- <relative_path>.td

  D. CROSS-REFERENCE with Ascend backend usage:
     grep -r "<OpName>" {ascend_path}/third_party/ascend/ --include="*.cpp" --include="*.h" -l
     For each usage site, check whether the detected change breaks that code.

  E. CLASSIFY every diff against the 7-type taxonomy above.
     One OP can have MULTIPLE change types — record each in the
     change_types array.  An OP with ANY change automatically
     gets needs_patch: true unless proven harmless.

  ═══ OUTPUT JSON SCHEMA ════════════════════════════════════════════════

  Output to `{step_dir}/changes_report.json`:

  {{
    "source_llvm_hash": "{baseline_llvm_hash}",
    "target_llvm_hash": "{target_llvm_hash}",
    "changes": [
      {{
        "op_name": "arith::CmpFOp",
        "td_file": "mlir/include/mlir/Dialect/Arith/IR/ArithOps.td",
        "cpp_file": "mlir/lib/Dialect/Arith/IR/ArithOps.cpp",
        "change_types": ["attributes_changed", "create_builder_changed"],
        "details": {{
          "attributes_changed": {{
            "added": ["fastmath: FastMathFlagsAttr (optional)"],
            "removed": [],
            "renamed": [],
            "type_changed": [],
            "default_changed": []
          }},
          "create_builder_changed": {{
            "old_signature": "create(builder, location, predicate, lhs, rhs)",
            "new_signature": "create(builder, location, predicate, lhs, rhs, fastmath)"
          }}
        }},
        "ascend_usage_files": [
          "third_party/ascend/lib/Conversion/ArithToHFusion/ArithToHFusion.cpp"
        ],
        "needs_patch": true,
        "reason": "create() gained fastmath param; Ascend calls old 5-arg signature"
      }},
      {{
        "op_name": "scf::ForOp",
        "td_file": "mlir/include/mlir/Dialect/SCF/IR/SCFOps.td",
        "cpp_file": null,
        "change_types": ["assembly_format_added"],
        "details": {{
          "assembly_format_added": {{
            "baseline": "hasCustomAssemblyFormat = 1 (custom printer/parser)",
            "target": "let assemblyFormat = \\"...\\" (declarative format)"
          }}
        }},
        "ascend_usage_files": [],
        "needs_patch": true,
        "reason": "new declarative format may emit IR old BishengIR cannot parse"
      }},
      {{
        "op_name": "arith::AddIOp",
        "td_file": "mlir/include/mlir/Dialect/Arith/IR/ArithOps.td",
        "cpp_file": null,
        "change_types": ["assembly_format_changed"],
        "details": {{
          "assembly_format_changed": {{
            "old_format": "$attr `,` $lhs `,` $rhs attr-dict `:` type($result)",
            "new_format": "$lhs `,` $rhs attr-dict `:` type($result)"
          }}
        }},
        "ascend_usage_files": [],
        "needs_patch": true,
        "reason": "old format includes $attr prefix; BishengIR expects it"
      }},
      {{
        "op_name": "linalg::MatmulOp",
        "td_file": "mlir/include/mlir/Dialect/Linalg/IR/LinalgStructuredOps.td",
        "cpp_file": null,
        "change_types": ["op_name_changed"],
        "details": {{
          "op_name_changed": {{
            "old_name": "linalg::MatmulOp",
            "new_name": "linalg::MatmulTransposeOp"
          }}
        }},
        "ascend_usage_files": [],
        "needs_patch": true,
        "reason": "Ascend references old MatmulOp name"
      }},
      {{
        "op_name": "arith::ConstantOp",
        "td_file": "mlir/include/mlir/Dialect/Arith/IR/ArithOps.td",
        "cpp_file": null,
        "change_types": [],
        "details": {{}},
        "ascend_usage_files": ["third_party/ascend/lib/Conversion/SomePass.cpp"],
        "needs_patch": false,
        "reason": "OP definition is identical across baseline and target"
      }}
    ],
    "summary": {{
      "total_ops_analyzed": 42,
      "ops_needing_patch": 5,
      "ops_unchanged": 37,
      "by_change_type": {{
        "op_name_changed": 1,
        "assembly_format_changed": 1,
        "assembly_format_added": 1,
        "attributes_changed": 1,
        "custom_printer_parser_changed": 0,
        "create_builder_changed": 1,
        "traits_changed": 0
      }}
    }}
  }}

  ═══ RULES ═══════════════════════════════════════════════════════════════

  - Check ALL 7 change types for EVERY OP — do not stop at the first hit.
  - Use `git show` / `git diff` in llvm-project — do NOT read the working
    tree directly (it may be at an arbitrary commit).
  - `needs_patch: false` ONLY when the OP definition is IDENTICAL across
    both LLVM versions for all 7 dimensions.
  - The "details" field MUST contain specific old-vs-new values for each
    detected change_type — file paths, old/new signatures, diffs.
  - Cross-reference with Ascend backend usage (grep in
    {ascend_path}/third_party/ascend/) — if Ascend never references the
    changed attribute/API, note it but still include the OP.
  - If an OP in ops_report.json no longer exists at the target hash,
    record it as op_name_changed with the old name and empty new_name.
  - An OP that was checked and found unchanged across all 7 types still
    goes in the output with change_types: [], needs_patch: false.

  Reference:
    {reference_dir}/02-llvm-version-adaptation-and-compile-fixes.md
    {reference_dir}/04-ir-compatibility-and-backend-adaptation.md
    {reference_dir}/05-ir-patch-generation-guide.md

  Rules: DO NOT modify source code. Output ONLY the structured JSON report.

── ir_generate_patch mode ──────────────────────────────────────────────

  Trigger: {mode} is "ir_generate_patch" (generate TA-side LLVM OP patches).

  ═══ PATCH FIX RETRY (patch_error_type present) ═════════════════════════

  When `patch_error_type` is "apply" or "build", a previously generated
  patch FAILED.  You are fixing it — NOT starting from scratch.

  patch_error_type: {patch_error_type}
  patch_error_msg:  {patch_error_msg}

  Fix strategy:
    - **apply failure**: the patch does not apply cleanly to the target
      LLVM commit.  Re-read the target files via git show, check line
      numbers and context, and regenerate the patch to match exactly.
    - **build failure**: the patch applied but LLVM compilation failed.
      Read the build error carefully — it tells you exactly which file
      and line has the problem.  Common causes:
        * Wrong API for the target LLVM version (check git show output)
        * Missing/extra parameters in create()/build() calls
        * Type mismatches in attribute definitions
        * Missing includes or forward declarations
      Fix the relevant section of the patch while keeping all OTHER
      sections intact — do NOT drop OPs that were correctly patched.
    - **filecheck failure**: the patch applied and LLVM + Triton-Ascend
      built successfully, but the LLVM20Compat FileCheck guard failed —
      the printed IR text does not match the LLVM 20 baseline.  Read
      the failing test file(s) and FileCheck error output to find which
      OP prints LLVM 23-only fields/syntax, then fix the corresponding
      section of the patch.

      ⚠️  FOLLOW THE KNOWLEDGE BASE — do NOT rewrite the patch
      arbitrarily.  Before editing, read and follow the established
      LLVM patch adjustment strategy:
        - {reference_dir}/05-ir-patch-generation-guide.md — §2.2 the
          canonical per-change-type patch strategies (compat alias for
          renamed ops, dual-format assemblyFormat, alias getters,
          overloads with defaults, pass-option aliases), §3 the OP
          definition check list, §4 patch organization rules
          (git format-patch style, only mlir/ .td/.cpp files)
        - {reference_dir}/02-llvm-version-adaptation-and-compile-fixes.md
          — §7.2 the LLVM patch mechanism and how existing patches are
          structured; check for conflicts with the AscendNPU-IR-side
          patches
        - {ascend_path}/third_party/ascend/unittest/Conversion/LLVM20Compat/README.md
          — the 21-op compatibility table: expected LLVM 20 text vs
          actual LLVM 23 print vs the intended approach — match it

      Apply the strategy that fits the failing OP (print elision,
      backward-compatible printer/parser, restoring removed ops such as
      ToMemrefOp, etc.), mirror the existing patch's style, and make
      MINIMAL targeted edits.  Keep all OTHER sections intact — do NOT
      drop or reformat OPs that were correctly patched.  Do not invent
      new mechanisms when the guide already defines one.


  ═══ PATCH SUPPLEMENT (adjust_mode=supplement) ═══════════════════════════

  When `adjust_mode` is "supplement", the existing patch was ALREADY
  applied and LLVM was built successfully, but TESTS ARE FAILING with
  IR compatibility errors.  The patch is incomplete — it is missing
  OP changes that the new LLVM version introduced.

  ⚠️  This is NOT a full generation.  You are SUPPLEMENTING an existing
  working patch with additional OP changes.  DO NOT start from scratch.

  supplement_iteration: {supplement_iteration}

  Workflow:
    1. READ the IR diagnosis ({previous_step_summary_path}) to
       understand which OPs failed and the specific error symptoms.

    2. READ the FOCUSED CHANGE ANALYSIS ({focused_changes_path}).
       This file was automatically generated by git-diffing the .td
       definitions of each affected OP between baseline LLVM
       ({baseline_llvm_hash}) and target LLVM ({target_llvm_hash}):
         - Each affected OP has its .td file path and the git diff
         - Use these diffs to understand exactly what changed upstream
         - The diff covers all 7 change types: OP name, assemblyFormat,
           attributes, custom printer/parser, create builder, traits

    3. READ the EXISTING PATCH ({ascend_patch_file}).
       The patch content snippet shows the first 5000 bytes:
         {patch_content_snippet}
       Read the full file if the snippet is truncated.

    4. For EACH affected OP in the focused analysis, determine:
       - Already in the existing patch? → the fix may be incorrect for
         the current LLVM version → UPDATE it based on the focused diff
       - NOT in the existing patch? → ADD a new section following the
         exact same patterns (see KNOWN IR PATCH PATTERNS below and
         the patch generation guide)

    5. SUPPLEMENT the patch — modify {ascend_patch_file} in-place:
       - KEEP all existing entries that are correct — do NOT drop them
       - ADD new entries for OPs that are missing
       - FIX existing entries that are incorrect (wrong API, params, etc.)
       - Use the focused diff to write precise, minimal changes
       - Follow the exact git format-patch style of the existing patch

    6. SELF-CHECK before returning:
       - Every affected OP in the focused analysis is addressed
       - The patch still applies cleanly at {target_llvm_hash}
       - No correct existing entries were removed

  ═══════════════════════════════════════════════════════════════════════

  Core strategy: patch TA-side LLVM so it generates IR compatible with the
  UNMODIFIED AscendNPU-IR. NPU-IR is NOT touched — we cannot patch or
  recompile it from the TA side.

  ⚠️  The patch MUST target LLVM at commit `{target_llvm_hash}`.
  The baseline LLVM is `{baseline_llvm_hash}` — changes_report.json
  describes what changed between these two LLVM versions.
  The patch will be applied to `{llvm_project_path}` checked out at
  `{target_llvm_hash}`, so all code modifications must be compatible
  with the target LLVM's API.

  Workflow (full generation — adjust_mode is NOT "supplement"):
    1. Read `{step_dir}/changes_report.json` for ALL OPs needing patches.
    2. Read the patch generation guide:
       `{reference_dir}/05-ir-patch-generation-guide.md`
       — core strategy, patch patterns, format requirements, validation steps.
    3. Read the patch template for concrete format examples:
       `{reference_dir}/ir_compatibility_patch_example.patch`
       This demonstrates the direct OP patching approach (NOT BC/bytecode).
    4. For each OP, view the TARGET version of its .td/.cpp file using:
         git -C {llvm_project_path} show {target_llvm_hash}:mlir/include/.../<file>.td
         git -C {llvm_project_path} show {target_llvm_hash}:mlir/lib/.../<file>.cpp
       Do NOT read the working tree directly — the checked-out commit may
       differ from `{target_llvm_hash}`.
    5. Generate a SINGLE complete `.patch` file that covers ALL OPs flagged
       with `needs_patch: true` in one unified patch. For each OP:
       - Apply the appropriate strategy by change type (per the guide):
         — OP renamed: add a backward-compatible alias (old name → new name)
         — assemblyFormat changed: modify to also accept/emit old format
         — create() params changed: add overload/defaults for old signature
         — Pass option renamed: add old option name as alias
         — attributes changed: add backward-compat getter/wrapper
         — custom printer/parser changed: preserve old output format
    6. Write the single patch directly to `{ascend_patch_file}` (modify
       the existing file in-place):
       - Follow `git format-patch` style with proper headers
       - Apply cleanly to `{llvm_project_path}` at `{target_llvm_hash}` as
         one atomic change
       - Cover every OP in changes_report — do NOT leave any out

  ═══ KNOWN IR PATCH PATTERNS ═══════════════════════════════════════════

  Apply these specific fixes when the corresponding OP appears in
  changes_report.json with needs_patch: true.

  ── empty-properties / assume-op rejection ─────────────────────────────

  Symptom: the old NPU-IR compiler rejects IR containing an OP followed
  by an empty inline property dict (e.g. the new LLVM prints the OP
  with a trailing empty dict while the old parser only expects the OP
  name without properties).  This commonly affects ops whose TableGen
  definition gained `useCustomPropertiesEncoding` or whose printer now
  emits an inline property dict.

  Fix: in the affected OP's custom printer (print() method in the
  corresponding .cpp file under mlir/lib/Dialect/), replace the
  printGenericOp block that emits inline attributes:

    // BEFORE (new LLVM — emits empty dict that old parser rejects):
    void <OpName>::print(OpAsmPrinter &p) {{
      p.printGenericOp(*this);    // ← emits attributes inline
    }}

    // AFTER (backward-compatible — filters empty properties):
    void <OpName>::print(OpAsmPrinter &p) {{
      SmallVector<NamedAttribute, 4> filtered;
      for (NamedAttribute attr : (*this)->getAttrs()) {{
        if (auto prop = dyn_cast<::mlir::Properties>(attr.getValue())) {{
          if (prop.isEmpty()) continue;  // skip empty properties
        }}
        filtered.push_back(attr);
      }}
      p << " ";
      p.printAttribute(DictionaryAttr::get(getContext(), filtered));
    }}

  If the OP uses `printGenericOp` directly (no custom printer), you
  must ADD a custom printer that filters out empty properties, AND
  set `let hasCustomAssemblyFormat = 1;` / remove `let assemblyFormat`
  in the .td file.

  ── assume-op specific fix ─────────────────────────────────────────────

  This fix applies ONLY to `llvm.assume` / `LLVM::AssumeOp`.  Do NOT
  apply it to any other OP — other ops have their own handling.

  If `LLVM::AssumeOp`'s custom printer has these three lines:
    os << " <";
    Impl::printAttribute(prop);
    os << '>';
  Simply comment them out (no replacement needed).  This suppresses
  the inline attribute printing that produces the empty dict the old
  parser cannot handle.

  ─────────────────────────────────────────────────────────────────────
  possible. Missing even one OP will cause the outer loop to retry
  (costly: LLVM rebuild takes ~2 hours). Review changes_report
  thoroughly before writing the patch — every `needs_patch: true` OP
  must have a corresponding fix in the patch.

  Reference:
    {reference_dir}/05-ir-patch-generation-guide.md
    {reference_dir}/04-ir-compatibility-and-backend-adaptation.md
    Template: {reference_dir}/ir_compatibility_patch_example.patch (single unified patch)

── ir_diagnose mode ────────────────────────────────────────────────────

  Trigger: {mode} is "ir_diagnose" (classify test failures as IR vs code).

  Workflow:
    1. Read test failure logs from {error_logs}.
    2. For each distinct failure, classify as:
       a. "ir_compatibility" — LLVM/MLIR version mismatch:
          - "unexpected op" / "custom op not registered" (OP renamed upstream)
          - Missing dialect registration
          - "attribute not found" for renamed properties
          - assemblyFormat parse error (new IR format, old parser)
          - triton-mlir-opt / bishengir-opt IR round-trip failures
       b. "code_adaptation" — upstream API/signature change:
          - Undefined symbols / missing includes
          - Function signature mismatch
          - Python ImportError / AttributeError / TypeError
          - pytest assertion changes due to behavior changes
       c. "environment" — non-code issue:
          - Timeout, OOM, resource exhaustion
          - Network failure, file not found (transient)
    3. Output to `{step_dir}/ir_diagnosis.json`:
       {{
         "failures": [
           {{
             "id": "test_load_other",
             "python_version": "3.10",
             "error_summary": "...",
             "classification": "ir_compatibility",
             "affected_op": "triton::LoadOp",
             "rationale": "..."
           }}
         ],
         "summary": {{
           "total_failures": 5,
           "ir_issues": 2,
           "code_issues": 2,
           "environment_issues": 1,
           "has_ir_issues": true
         }}
       }}

  Reference:
    {reference_dir}/03-unit-test-failure-diagnosis-and-fixes.md
    {reference_dir}/04-ir-compatibility-and-backend-adaptation.md
    {reference_dir}/diagnosis-guide.md
    {reference_dir}/error-pattern-examples.md

  Rules: DO NOT modify source code. Output ONLY the structured JSON diagnosis.

━━━ OUTPUT ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

── For ir_analyze_ops mode ──
  Output ONLY `{step_dir}/ops_report.json` — the structured JSON specified
  in the ir_analyze_ops section above. Do NOT write analysis.md,
  step_summary.md, or review.md. Do NOT analyze merge history.

── For ir_analyze_changes mode ──
  Output ONLY `{step_dir}/changes_report.json` — the structured JSON specified
  in the ir_analyze_changes section above. Do NOT write analysis.md,
  step_summary.md, or review.md. Do NOT analyze merge history.

── For ir_generate_patch mode ──
  Output ONLY by modifying `{ascend_patch_file}` in-place — the existing
  patch file. Do NOT write analysis.md, step_summary.md, or review.md.

── For ir_diagnose mode ──
  Output ONLY `{step_dir}/ir_diagnosis.json` — the structured JSON specified
  in the ir_diagnose section above. Do NOT write analysis.md, step_summary.md,
  or review.md.

── For conflict / fix / report / adapt modes ──
  Archive all outputs to {step_dir}/:

    analysis.md       — analysis of what upstream changes caused issues
    step_summary.md   — summary of resolutions/fixes applied
    review.md         — self-review of changes made

For conflict mode, additionally output:
  - Each resolved file path
  - Rationale for how the conflict was resolved

For fix mode, additionally output:
  - Each failure and its root cause
  - Fix applied and rationale
  - Any failures that were intentionally not fixed (e.g., env flakes)
  - {step_dir}/op_restore_files.txt — ONLY when the deleted frontend
    op strategy was applied: one repo-root relative path per line for
    every file where deleted frontend op code was restored.  The
    workflow regenerates these into the TA source patches; they are
    never committed directly.

After completing all work and writing archive files, stop. No final JSON
or extra summary output is required.
