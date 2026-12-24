# Triton-Ascend 3.2 → 3.5 升级适配指导文档

## 文档索引

本目录包含 Triton-Ascend 从 3.2.x（LLVM 20）升级到 3.5.x（LLVM 22）过程中人工适配工作的完整分析和指导文档。

**分析范围:** 提交 `577a2d2b` 到 `783789c`（2579 commits）

**核心合并提交:** `6744f5ff3c` — merge release/3.5.x-upgrade into main

---

## 文档列表

### [01-merge-upstream-conflict-resolution.md](./01-merge-upstream-conflict-resolution.md)
**上游代码合并与冲突解决指导**
- 升级总体策略（三阶段：3.2→3.3→3.4→3.5）
- 分支管理规范和团队协作模式
- 按文件类型的冲突解决策略速查表
- 关键冲突案例详解（Python 前端重构、BC 管线、DotScale 属性重命名）
- 标准合并操作流程
- 最佳实践与注意事项

### [02-llvm-version-adaptation-and-compile-fixes.md](./02-llvm-version-adaptation-and-compile-fixes.md)
**LLVM 版本升级适配与编译报错修复指导**
- LLVM/MLIR API 变更对照表（15+ 项 API 变更）
- OpFoldResult 类型转换迁移（`get<>()` → `cast<>()`）
- MemRefType API 迁移（`getStridesAndOffset`）
- bufferization Op 重命名（`ToMemrefOp` → `ToBufferOp`）
- ExtractSlice/InsertSlice 参数变更
- LLVM 兼容性宏体系（仅 AscendNPU-IR 使用；costmodel/方言/Pass 直接适配高版本 LLVM 语法）
- LLVM Patch 机制（fad3272/f6ded0b）
- 编译错误诊断流程和速查表
- 关键修复提交索引

### [03-unit-test-failure-diagnosis-and-fixes.md](./03-unit-test-failure-diagnosis-and-fixes.md)
**单元测试用例报错定位与修复指导**
- 测试架构概览（pytest_ut/device_ut/Conversion/）
- 典型测试失败案例详解（含历史案例与新 skip 策略）
- API 签名不匹配：`tl.load` 缺少 `other` 参数
- Pass 选项废弃：`force-simt-template` → `compile-mode`
- 自定义算子回退到社区版本
- NPUIR 更新导致测试跳过
- 测试参数膨胀导致 CI 超时
- 负 base offset / `test_neg_index`：pointer rebase（禁止 maxsi）
- 上游 Op 数据类型支持变更：只 skip 受影响的 dtype 用例并说明原因，不写兼容性代码
- 上游删除 Op / 参数变更：先 skip 受影响的测试用例并说明原因，不写兼容性代码
- 上游前端/运行时行为变更（移除前端 API 如 `tl.make_block_ptr`、收紧 dtype/参数契约如 `tl.histogram` 32 位输入、运行时锁导致 inductor 路径失败）：受影响用例/参数在 A2/A3/950/A5 上全平台无条件 skip，写明原因并记录后续正向适配；不要生硬改用例（如 inductor workaround、静默删除参数/断言）
- 上游删除 op / 把前端 op 改为软实现（如 `tl.cat` -> `join/trans/reshape`）：禁止 AI 自行实现新 lowering/rewrite/pattern matcher；只能回退旧定义/旧路径兼容或移除旧实现+skip+记录人工正向支持（见 06 §2.6）
- 升级后测试检查清单
- 测试调试工具与技巧

### [04-ir-compatibility-and-backend-adaptation.md](./04-ir-compatibility-and-backend-adaptation.md)
**IR 兼容性问题修复指导**
- 跨版本 IR 兼容性根本原因分析
- Bytecode (BC) 编译管线设计与实现
- triton-mlir-opt 工具介绍
- Op 名称/IR 结构变更（indirect→unstructured 等）
- AscendNPU-IR 子模块更新流程
- LLVM Patch 机制的 IR 兼容性保障
- Ascend 特有 API 的移除与适配
- [BC-breaking] 上游变更速查
- IR 兼容性问题诊断流程

### [06-deleted-frontend-op-strategy.md](./06-deleted-frontend-op-strategy.md)
**上游删除/切换软实现前端 TritonOp 的处置策略**
- 仅删除 `.td` op 定义：保留 Ascend 后端对应代码，合并前的 op 定义恢复进 `triton-ascend-*.patch`（fix-then-regenerate 机制）
- 前端 op 删除或切换为软实现/组合 lowering（如 `tl.cat` -> `join->trans->reshape`）：**禁止 AI 自行实现新 lowering/rewrite/pattern matcher**；只能 A 小范围回退旧定义/旧路径兼容老功能，或 B 移除旧实现 + 全平台无条件 skip 受影响用例 + 记录人工正向支持（§2.6）
- 对应测试用例 skip 并写明原因（规范格式）
- op 变更点写入 PR 描述 "Manual Adaptation Required"，标注需人工适配
- 边界场景速查表（op 重命名、Ascend 特有 API 删除、软实现自创方案等）

### [07-sync-code-constraints.md](./07-sync-code-constraints.md)
**同步代码约束与检视经验精简清单（所有 conflict / fix / setup_sync / patch_fix / adapt 模式必读）**
- 上游路径零侵入（仅 `third_party/ascend/`、`python/triton/extension/`、`python/triton/runtime/code_cache.py`、`python/triton/runtime/libentry.py` 可直接改；社区文件如 `runtime/autotuner.py` 是只读基线，适配写入对应 patch（dev 行为写 `triton-ascend-dev-<ver>.patch`）；`setup.py` 是只读社区构建入口，只保留上游内容 + 两个既有 hook，所有 Ascend setup/构建行为改动走 `third_party/ascend/build/setup_patch.py` monkey patch，fix/conflict 禁止改 setup.py；`third_party/ascend/Triton-distributed-ascend/` 是 pinned 第三方 checkout，改动只能写入 `triton-distributed-ascend.patch` 并由 setup_patch.py 应用）、每次同步后 `git diff <UPSTREAM_REF> HEAD -- python/` 越界清零 + 干净基线 `git apply --check` 全通过才提交、版本事实以仓库配置为准、LLVM 兼容宏仅 AscendNPU-IR 使用、上游行为变化 ≠ 格式改动
- 移除特性 / 前端/运行时行为变更：skip 保留 + 真实 reason + 全平台（A2/A3/950/A5）无条件 skip（不能只在 A3 上 skipif/xfail）+ 后续正向适配记录（不生硬改用例/不加 inductor workaround/不静默删参数）；前端 op 删除/软实现不得自行实现新 lowering/rewrite（只能回退旧定义兼容或下线旧实现+skip+记录人工支持）；注释规范、上游校验/断言变更对 block launch 的影响
- PR 描述格式：句子/列表项/表格行不硬换行；有遗留事项时在最开头写英文 `## Open Items` 表（`# | Item | Follow-up`），无则省略；详细做法归并到 01/03/06/08/09 等专题文档

### [08-patch-version-adaptation.md](./08-patch-version-adaptation.md)
**LLVM / Triton 版本升级时的 patch 命名与内容适配**
- 从 LLVM pin + `LLVMVersion.cmake` 检测真实 LLVM 大版本；从 `python/triton/__init__.py` / `setup.py` 检测 Triton 版本
- `npuir_adapter_to_llvm_<N>.patch` 按 LLVM 大版本重命名，并同步 patch 内 `LLVM_MAJOR_VERSION_<N>_COMPATIBLE` / `__LLVM_MAJOR_VERSION_<N>_COMPATIBLE__` 宏、CMake option、注释与 `setup_patch.py` 引用
- `triton-ascend-<ver>.patch` 按合并后的 Triton 版本调整命名，或默认改为 `triton-ascend-main.patch`（dev patch 同步规则）
- 保留历史旧大版本兼容块，避免盲目全局替换；删除旧文件不保留重复副本
- 维护 `setup_patch.py` 路径 / CMake 参数与仓内全部旧文件名引用，自检 `git grep` 与 `git status`
- §4 社区基线只读与 patch 编辑/验证：不直接改社区源码（如 `autotuner.py`），以新基线生成 patch 并用干净基线 `git apply --check` 验证；提交前 `git diff <UPSTREAM_REF> HEAD -- python/` 越界清零
- §6 ta_main 模式合并 TA main 时：目标分支合并前升级后的统一 patch 布局（如 `triton-ascend-3.9.0.patch`）为权威，按文件/hunk 把 incoming TA main 的旧版本 patch（如 `3.6.0.patch`）新增/修改内容前向移植进统一 patch，清理旧版本 patch 与 `setup_patch.py` 引用，不能只解冲突后保留 3.6.0 patch
- LLVM 兼容宏仅用于 AscendNPU-IR / npuir adapter patch / 顶层 CMake NPUIR option；非 NPUIR 的 Ascend Pass/方言/costmodel 直接适配高版本 LLVM 语法

### [09-triton-distributed-build-and-patch.md](./09-triton-distributed-build-and-patch.md)
**Triton-Distributed 构建、测试与源码 Patch 指南**
- `TRITON_BUILD_TD=ON` 构建机制：`setup_patch.py::_ensure_distributed_submodule()` clone/fetch/checkout pinned TD commit，CMake 构建 `TritonDistributed` 插件与 TD targets，打包 `triton_dist`
- TD 源码改动必须以 `third_party/ascend/patch/triton-distributed-ascend.patch`（路径相对 TD repo root）承载，并在 `setup_patch.py` checkout pin 后恢复文件 + `git apply`；禁止直接编辑 TD pin checkout、禁止关闭 TD 构建、禁止改 setup.py
- 保持既有测试用例行为不变；TD Ascend 测试位于 TD `python/triton_dist/test/ascend`，可通过 TA_TEST_* 配置追加运行
- clean pinned baseline `git apply --check` 验证与自检清单

---

## 核心发现摘要

### 升级规模
- 2579 个提交
- 202 个文件涉及 Ascend 后端变更（+30,056 行, -2,197 行）
- LLVM 版本：20 → 22

### 三大核心兼容性变更（来自合并提交描述）
1. **Bytecode (BC) 编译管线** — 解决 TritonAscend 与 AscendNPU-IR 之间的跨 LLVM 版本 IR 兼容性问题
2. **Python 前端架构重构** — 适配上游 TritonSemantic 类，全局 `_builder` → `_semantic`
3. **LLVM/MLIR API 适配** — ToMemrefOp→ToBufferOp, getStridesAndOffset, OpFoldResult casting

### 关键开发团队
- candyhong — 升级总协调，LLVM 适配，BC 管线
- jeshd — 编译修复，`_builder`→`_semantic` 迁移
- wangzhanpeng5 — NPUIR 更新，测试修复
- zhang-chunli01 — ExtractSlice/InsertSlice 适配
- zhudada0120 — TritonParse 适配，TritonToLinalg 冲突解决
- lowdy1 — 后端 Pass 适配，Utils 迁移

### 测试结果
- 总计 2090 个功能回归测试
- 1983 通过 (94.9%)
- 107 跳过 (5.1%)

---

## 参考

- 上游 Triton: https://github.com/triton-lang/triton
- Triton-Ascend: https://gitcode.com/Ascend/triton-ascend
- 字节码兼容性问题: https://gitcode.com/Ascend/triton-ascend/issues/403
- LLVM Patch: `third_party/ascend/patch/llvm_patch_f6ded0b.patch`
