# 同步代码约束与检视经验（Sync Code Constraints）

> 跨模式（conflict / fix / setup_sync / patch_fix / adapt）必读的精简约束清单。
> 各条目的详细做法已归并到对应专题文档，本文只保留必须避免的共性问题。

---

## 1. 上游路径零侵入（社区文件只读基线）

除 `third_party/ascend/` 外，上游目录/路径都是**只读基线**，不允许直接修改；**仅允许直接编辑**：

- `third_party/ascend/`（Ascend 后端、构建、测试、patch）
- `python/triton/extension/`
- `python/triton/runtime/code_cache.py`
- `python/triton/runtime/libentry.py`

`setup.py` **不是**直接编辑目标：它是社区构建入口，只保留上游内容 +
两个既有 Ascend hook 调用（`_ascend_prepare` / `_ascend_activate`）。所有 Ascend
setup/构建行为改动（如 pybind11/nanobind CMake args、`CMakeBuild` 覆盖、setup
kwargs/packages/dependencies 等）必须通过
`third_party/ascend/build/setup_patch.py` 的 **monkey patch** 实现
（`prepare`/`activate`/`patch_module`、覆写 `CMakeBuild`/setup globals）。fix /
conflict 阶段禁止修改 setup.py 内容；setup_sync 中仅当上游移动了 hook 锚点时才允许
最小重锚这两行调用，不得向 setup.py 添加任何 Ascend 逻辑（review lesson，PR #3954：
在 setup.py 加 pybind11 CMake plumbing 被要求迁移到 Ascend patch / setup_patch）。

`third_party/ascend/Triton-distributed-ascend/` 同样是**只读 pin checkout**
（`TRITON_BUILD_TD=ON` 时由 `setup_patch.py::_ensure_distributed_submodule()`
clone/fetch/checkout 到 pin commit，不属于父仓库跟踪内容）：禁止直接编辑 TD 源码；
所有 TD 改动必须写入 `third_party/ascend/patch/triton-distributed-ascend.patch`
（路径相对 TD repo root），并由 `setup_patch.py` 在 checkout pin 后恢复文件并
`git apply`；若应用逻辑缺失需在 `third_party/ascend/build/setup_patch.py` 补齐。
不要关闭 `TRITON_BUILD_TD`，不要通过改测试用例/skip 掩盖 TD 构建问题。详见
[09-triton-distributed-build-and-patch.md](./09-triton-distributed-build-and-patch.md)。

**社区文件绝不能在 worktree 中直接编辑或提交**：包括 `python/triton/` 除上述三个
Ascend-owned 例外外的全部文件（典型如 `python/triton/runtime/autotuner.py`），以及
`lib/`、`include/`、`bin/`、`python/src/`、`python/build_helpers.py`、`CMakeLists.txt`
等其他上游路径。即使文件出现在 `patch_touched_parent` 中也不行——该列表只表示
“受 patch 管理”，不是直接编辑许可。

所有社区文件适配只能写入 `third_party/ascend/patch/*.patch`：

- dev-only 适配（如 `autotuner.py` 中 `PTXASError` → `MLIRCompilationError`）写入
  `triton-ascend-dev-<ver>.patch`（或 `triton-ascend-dev-main.patch`）；
- 一般源码适配写入主 patch `triton-ascend-<ver>.patch` / `triton-ascend-main.patch`；
- AscendNPU-IR 适配写入 `npuir_adapter_to_llvm_<N>.patch`。

**原因**：`setup_patch.py` 构建时先用 `checkout_file` 从 HEAD/index 恢复目标文件，再
`git apply` patch。HEAD 中社区文件一旦被改脏（相对上游基线有直接 diff），
`checkout_file` 会把脏内容恢复出来，`git apply` 必然失败。冲突时社区文件一律**逐字
接受上游/incoming 版本**（如 `git show MERGE_HEAD:<path> > <path>`），不要把 Ascend
改动保留或合并进社区文件。唯一允许的临时源码编辑流程是删除前端 op 策略的
`op_restore_files.txt`（工作流回流 patch 并还原源码）。

### 1.1 Patch 编辑与验证（含 dev patch）

详细命令见 [08-patch-version-adaptation.md](./08-patch-version-adaptation.md) §4，要点：

- **基线来源**：先确认 `git diff <UPSTREAM_REF> HEAD -- <path>` 为空（`<UPSTREAM_REF>`：
  冲突未提交时是 `MERGE_HEAD`，merge 提交后是 `HEAD^2`，即本步合并进来的上游基线）。
  patch 必须基于干净 HEAD 基线生成/编辑；不要从 build 应用过 patch 的 dirty worktree
  取基线（build 后工作区里看到的社区文件改动是 patch 内容，不是基线）。
- **只改对应 patch section**：从 `git show HEAD:<path>` 取基线文件到临时目录，修改
  临时文件后用 `diff -u --label a/<path> --label b/<path>` 生成该文件 section，替换
  所属 patch 中该文件的 section；保持其他 section 与 hunk 头/上下文/计数准确。
  conflict/fix 模式允许在 TA source patch 中新增/调整语义 hunk；`patch_fix` 模式仍只
  调整 hunk 位置。
- **干净基线验证**：用 `git show HEAD:<path>` 构造临时干净基线副本，执行
  `git apply --check <abs-patch>` 验证所有受管源码 patch。不要在已应用 patch 的
  worktree 上直接 `git apply --check`。
- **每次同步/步骤提交前强制门禁**：
  ```bash
  git diff <UPSTREAM_REF> HEAD -- python/
  git status --porcelain -- python/
  ```
  `python/` 下越界文件（除 `python/triton/extension/`、
  `python/triton/runtime/code_cache.py`、`python/triton/runtime/libentry.py` 外的
  社区文件改动）数量必须为 **0**。发现越界文件时：把该文件恢复为上游基线，将所需
  适配迁移进正确的 patch（按新基线重新生成），重新跑 `git apply --check` 门禁，
  把源码恢复与 patch 修改都列入 `modified_files` / `commit_files`；越界未清零或任一
  受管 patch 未通过干净基线 `git apply --check` 时不得提交。
- **ta_main 模式 patch 前向移植**：合并 TA main 时，保持目标分支合并前的统一 patch
  布局（如升级后统一 `triton-ascend-3.9.0.patch`），把 incoming TA main 的旧版本
  patch（如 `triton-ascend-3.6.0.patch`）新增/修改的 section/hunk 移植进目标统一
  patch，并清理旧版本 patch 与 `setup_patch.py` 引用；不能只解 patch 冲突后保留或
  落到 3.6.0 patch。详见 [08-patch-version-adaptation.md](./08-patch-version-adaptation.md) §6。

## 2. 版本以仓库配置为准

LLVM 大版本、上游基线、宏/option、`llvm_patch_<pin>` 与 patch 文件名均以仓库配置为准
（`cmake/llvm-info.json` / `LLVMVersion.cmake` / 兼容旧格式的 `cmake/llvm-hash.txt`），
不沿用旧文档或旧 patch 名的假设。版本变更时的 patch 命名与宏同步见
[08-patch-version-adaptation.md](./08-patch-version-adaptation.md)。

### 2.1 LLVM 兼容宏作用域（仅 AscendNPU-IR，review lesson）

`LLVM_MAJOR_VERSION_<N>_COMPATIBLE` / `__LLVM_MAJOR_VERSION_<N>_COMPATIBLE__` 及
CMake/TableGen option 只用于 **AscendNPU-IR（bishengir）** 跨 LLVM 版本兼容
（`third_party/ascend/AscendNPU-IR/`、`npuir_adapter_to_llvm_<N>.patch`、顶层
`CMakeLists.txt` NPUIR option、`setup_patch.py` 传入的
`-DLLVM_MAJOR_VERSION_<N>_COMPATIBLE=ON`）。

- `third_party/ascend/` 下**其他所有目录**——Ascend Pass、TritonAscend 方言、
  `costmodel/AscendModel`、`TritonToLinalg`/`TritonToStructured`/
  `TritonToUnstructure` 等——直接适配合并后的高 LLVM 版本语法/API；
- **禁止**在非 NPUIR 的 `.td`/`.cpp`/`.h`/`CMakeLists.txt` 中新增
  `#ifdef __LLVM_MAJOR_VERSION_<N>_COMPATIBLE__`、
  `if(LLVM_MAJOR_VERSION_<N>_COMPATIBLE)` 或
  `list(APPEND tblgen_feat_list -D__LLVM_MAJOR_VERSION_<N>_COMPATIBLE__)`；
- 示例：PR #3954 中 costmodel/TritonAscend 方言用 `__LLVM_MAJOR_VERSION_24_COMPATIBLE__`
  守卫适配 LLVM 24 TableGen 语法被检视要求移除——应直接写高版本语法（如直接设置
  `useStrictPropertiesInAssemblyFormat` 或修正 `assemblyFormat`），不要包兼容宏。

## 3. 上游行为变化 ≠ 格式改动

- 不要因为 commit message、diff 或 review 评论称“纯格式/重构”，就判定无需修复；
  上游可能引入新校验、新语义或 nanobind 约束，导致原有代码报错。
- 必须做最小复现/调用路径验证后再决定是否修复（完整 build/test 由外部流程执行，
  AI 只做最小定向验证或静态推演）；确认是真实破坏时做最小修复并记录验证结论。

## 4. 上游移除特性 / 前端行为变更：全平台无条件 skip + 真实 reason

上游移除特性/接口、或前端行为/契约发生变化（移除前端 API 如 `tl.make_block_ptr`、
收紧 dtype/类型契约如 `tl.histogram` 只接受 32 位整数、移除/变更参数或调用契约）导致
Ascend UT 失败时：

- **保留测试用例**，用 `pytest.mark.skip(...)` 标记（只 skip 受影响的用例/参数），
  不要删除，也不要写兼容性代码（alias/重载/垫片/dtype fallback/放宽前端检查）。
- **全平台无条件 skip**：前端行为变更与 NPU 架构无关，受影响用例在 A2/A3/950/A5
  上都无法通过，必须统一跳过。**禁止**只在 A3/非 950 上 `skipif`
  （如 `skipif(not is_compile_on_910_95(...))`）或用 A3-only `xfail`；若已有这类
  架构限定 marker 掩盖了失败，必须移除/替换为无条件 `pytest.mark.skip`，并保留真正
  硬件能力限定的条件仅用于未受影响用例。`xfail` 不能替代 `skip`（非 strict xfail
  可能在不同架构上表现不一致）。
- **不要生硬改用例 / 用无关 workaround 让用例变绿**：上游前端/运行时行为变更
  导致 UT 失败时，禁止把 Triton 用例改写成依赖 `torch._inductor` / `torch.compile`
  / inductor config 等无关路径，禁止静默删除/裁剪失败的 dtype/参数（如直接删掉
  bf16/int64）或注释断言/测试体，禁止削弱测试意图。应保留测试意图和主体，写明
  原因对受影响用例/参数显式 skip（参数化用 `pytest.param(..., marks=skip)` 而不是
  删除），并记录“后续正向适配”（proper root-cause fix / migration follow-up）。
  典型案例见 PR #3954：`CompiledKernel._init_lock` RLock 不可 pickle 导致
  inductor 异步编译路径失败，不能改测试加 `torch._inductor.config.patch(compile_threads=1)`
  规避——回退用例改动、写明原因 skip、记遗留项后续正向适配；`test_cumprod` 直接
  从 dtype 列表排除 bf16 / `test_histogram` 删除 int64 参数也被要求说明原因或记
  遗留项，应改为显式 skip 并记录正向适配方向。
- reason 必须与真实报错文案/上游变更一致（写清移除的 API/dtype/参数、上游
  commit/SHA、影响所有 Ascend 平台、待人工适配/后续正向适配），避免空泛的
  "not supported"；记录到 `Known Issues / Skipped Tests`。
- 具体格式与案例见
  [03-unit-test-failure-diagnosis-and-fixes.md](./03-unit-test-failure-diagnosis-and-fixes.md)
  §3.9 / §3.10 / §3.11、§5.2 及删 op 策略
  [06-deleted-frontend-op-strategy.md](./06-deleted-frontend-op-strategy.md)。

### 4.1 前端 op 删除/切换软实现：禁止 AI 自行实现新 lowering

上游删除前端 op 或把它改为软实现/组合 lowering（如 `tl.cat` 删除 `TT_CatOp` 后
改为 `tt.join -> tt.trans -> tt.reshape`）导致 Ascend 旧实现不再匹配时，AI **不得**
在同步循环里自行设计/实现新的 lowering、rewrite、pattern matcher、analysis 或
conversion pass（如 `matchCatPointerParts`、`parseJoin/parseTrans` 等）。只能二选一
（优先 A；A 需大规模重构或与上游新架构冲突时选 B）：

- **A**：小范围回退/恢复旧定义与旧路径（`op_restore_files.txt` + TA source patch，
  必要时在所属 TA patch 恢复旧前端 lowering 路径），兼容老功能；
- **B**：直接移除/停用 Ascend 过期实现，受影响功能/测试写明原因全平台无条件 skip，
  并在 `Manual adaptation required` / `Known Issues / Skipped Tests` 记录等待后续
  人工正向支持（forward adaptation）。

详见 [06-deleted-frontend-op-strategy.md](./06-deleted-frontend-op-strategy.md) §2.6。
新 lowering/转换属于 feature-level 正向适配，必须由人工/单独需求完成；最小机械
编译修复与死引用清理允许。

## 5. 注释只写最终行为 + 原因

- 删除过程性/背景叙事；注释中的数字、枚举、版本号、宏名、patch 名必须与代码一致。
- 不保留已过时的常量或版本描述。

## 6. 上游校验/断言变更分析 Ascend 后果

线程数校验、`dyn_cast` 断言、launch 参数约束、nanobind 类型检查等变化，需评估对 Ascend
**block 式 launch** 路径的影响；必要时在 driver/backend 侧兜底（不随意放宽上游校验），
并在注释中说明触发条件与后果。范围不明时先搜索 driver/backend/runtime 全部调用点。

## 7. PR 描述格式（report mode）

GitHub 会把硬换行渲染成可见断行：一句话、一条 bullet/列表项、表格 row/cell 写成
**连续的一行**，不要手动折行；行内代码不要拆行；只在段落/章节/列表块之间空行。

### 7.1 Open Items（遗留事项）表（可选，有则放 PR 描述最开头）

若本次同步存在遗留事项（manual adaptation、临时兼容层/patch、删除前端 op 保留、
前端行为变更不支持项、需要后续正向适配的 grouped skipped tests、TD patch 后续项等），
report mode 必须在 PR 描述**最开头**（`## Summary` 之前）用英文输出表格：

```markdown
## Open Items

| # | Item | Follow-up |
|---|------|-----------|
| 1 | `create_store` / `StoreOp` compatibility layer | Upstream changed the `StoreOp` definition; keep old-definition compatibility parameters for now and remove them after forward support is implemented. |
| 2 | `create_load` / `LoadOp` compatibility layer | Same root cause as `create_store`; remove after forward support for `LoadOp` is implemented. |
```

- 表头英文：`# | Item | Follow-up`（或等义英文列如 `Open Item`/`Next Step`，保持表格格式）。
- 每行一个事项，编号从 1 开始；同一根因/后续处理的跳过用例可合并为一行，详细 node id
  放在 `## Known Issues / Skipped Tests`。
- 表格只是顶部摘要，下方仍保留详细的 `## Manual Adaptation Required` 和
  `## Known Issues / Skipped Tests`。
- **非强制**：没有遗留事项时完全省略 `## Open Items` 小节，不写空表或 `None`。

---

## 8. 自检

- [ ] 除 `third_party/ascend/`、`python/triton/extension/`、`python/triton/runtime/code_cache.py`、`python/triton/runtime/libentry.py` 外，无上游源码直接修改；社区文件（尤其 `python/triton/runtime/autotuner.py`）保持上游基线逐字一致；
- [ ] fix/conflict 中未修改 `setup.py`；setup.py 仅保留上游内容 + 两个既有 Ascend hook 调用，所有 Ascend setup/构建行为均通过 `third_party/ascend/build/setup_patch.py` monkey patch 实现（未在 setup.py 加 pybind11/nanobind/CMake args/方法等逻辑）；setup_sync 仅可能重锚 hook 行；
- [ ] 未直接编辑 `third_party/ascend/Triton-distributed-ascend/` 源码；TD 适配写在 `third_party/ascend/patch/triton-distributed-ascend.patch`（路径相对 TD 根目录）且 setup_patch.py 在 checkout pin 后恢复并应用该 patch；patch 在 clean pin 基线上 `git apply --check` 通过；未关闭 `TRITON_BUILD_TD`、未改动既有测试行为；
- [ ] 每次同步提交前 `git diff <UPSTREAM_REF> HEAD -- python/` 越界社区文件为 0；所有受管 patch（含 `triton-ascend-dev-*.patch`）已按新基线重新生成/校验并在干净基线副本上通过 `git apply --check`；
- [ ] 版本号/宏/选项/patch 文件名与仓库配置一致，patch 变更符合 08 文档；
- [ ] LLVM 兼容宏（`LLVM_MAJOR_VERSION_<N>_COMPATIBLE` / `__LLVM_MAJOR_VERSION_<N>_COMPATIBLE__` / TableGen feature flags）仅用于 AscendNPU-IR 构建链路，未在 costmodel/TritonAscend 方言/Ascend Pass 等非 NPUIR 目录新增或传播；
- [ ] 未将上游行为变化误判为“纯格式”，必要修复已验证；
- [ ] 被移除特性影响的用例保留且 `skip(reason=...)` 真实准确；前端行为变更（移除 API / dtype 契约 / 参数变更）的 skip 在所有 Ascend 平台（A2/A3/950/A5）无条件生效，未用 A3-only / `is_compile_on_910_95` 的 skipif/xfail 掩盖；
- [ ] 上游前端/运行时行为变更导致的用例失败是写明原因 skip + 记录后续正向适配，而不是生硬改用例（如引入 inductor workaround、静默删除 dtype/参数、注释断言）；
- [ ] 对前端删除 op / 切换软实现（如 cat -> join/trans/reshape），没有自行实现新的 lowering/rewrite/pattern matcher；只按 A 回退旧定义/旧路径兼容，或 B 下线旧实现 + 全平台 skip + 记录人工正向支持；
- [ ] 注释只写最终行为与原因，数字/枚举/版本与代码一致；
- [ ] 上游校验/断言变化已评估 block launch 影响并按需兜底；
- [ ] PR 描述句子/列表项/表格行未手动换行。
- [ ] 若存在遗留事项，PR 描述最开头有英文 `## Open Items` 表格（`# | Item | Follow-up`）；若不存在则省略该小节。
