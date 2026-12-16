# 同步代码约束与检视经验（Sync Code Constraints）

> 跨模式（conflict / fix / setup_sync / patch_fix / adapt）必读的精简约束清单。
> 各条目的详细做法已归并到对应专题文档，本文只保留必须避免的共性问题。

---

## 1. 上游路径零侵入（除允许路径）

除 `third_party/ascend/` 外，上游目录/路径都不允许直接修改；**仅允许直接编辑**：

- `third_party/ascend/`（Ascend 后端、构建、测试、patch）
- `python/triton/extension/`
- `python/triton/runtime/code_cache.py`
- `python/triton/runtime/libentry.py`
- `setup.py`（Ascend 构建入口，保留 Ascend hooks 与上游内容）

其他上游路径（`python/triton/` 其余文件、`lib/`、`include/`、`bin/`、`python/src/`、
`CMakeLists.txt` 等）改动必须写入 TA source patch（`triton-ascend-<ver>.patch` /
`triton-ascend-dev-<ver>.patch`，构建时由 `setup_patch.py` 应用）：

- 已在 `patch_touched_parent` / `op_restore_files.txt` 中的文件可照常编辑，工作流会把改动
  回流到 patch 并还原源码；不能留下直接源码 diff。
- 其他上游文件不要直接改：把改动写入 TA source patch 文件，或放到 `third_party/ascend/`
  实现。冲突时上游路径接受上游版本（详见
  [01-merge-upstream-conflict-resolution.md](./01-merge-upstream-conflict-resolution.md)）。

## 2. 版本以仓库配置为准

LLVM 大版本、上游基线、宏/option、`llvm_patch_<pin>` 与 patch 文件名均以仓库配置为准
（`cmake/llvm-info.json` / `LLVMVersion.cmake` / 兼容旧格式的 `cmake/llvm-hash.txt`），
不沿用旧文档或旧 patch 名的假设。版本变更时的 patch 命名与宏同步见
[08-patch-version-adaptation.md](./08-patch-version-adaptation.md)。

## 3. 上游行为变化 ≠ 格式改动

- 不要因为 commit message、diff 或 review 评论称“纯格式/重构”，就判定无需修复；
  上游可能引入新校验、新语义或 nanobind 约束，导致原有代码报错。
- 必须做最小复现/调用路径验证后再决定是否修复（完整 build/test 由外部流程执行，
  AI 只做最小定向验证或静态推演）；确认是真实破坏时做最小修复并记录验证结论。

## 4. 上游移除特性：skip 保留 + 真实 reason

上游移除特性/接口导致用例失败时，**保留测试用例**并用 `pytest.mark.skip` 标记，不要删除；
reason 必须与真实报错文案/上游变更一致，避免空泛的 "not supported"；只跳过受影响的
用例/参数，并记录到 `Known Issues / Skipped Tests`。具体格式见
[03-unit-test-failure-diagnosis-and-fixes.md](./03-unit-test-failure-diagnosis-and-fixes.md)
§5.2 及删 op 策略 [06-deleted-frontend-op-strategy.md](./06-deleted-frontend-op-strategy.md)。

## 5. 注释只写最终行为 + 原因

- 删除过程性/背景叙事；注释中的数字、枚举、版本号、宏名、patch 名必须与代码一致。
- 不保留已过时的常量或版本描述。

## 6. 上游校验/断言变更分析 Ascend 后果

线程数校验、`dyn_cast` 断言、launch 参数约束、nanobind 类型检查等变化，需评估对 Ascend
**block 式 launch** 路径的影响；必要时在 driver/backend 侧兜底（不随意放宽上游校验），
并在注释中说明触发条件与后果。范围不明时先搜索 driver/backend/runtime 全部调用点。

## 7. PR 描述格式（report mode）

GitHub 会把硬换行渲染成可见断行：一句话、一条 bullet/列表项写成**连续的一行**，不要
手动折行；行内代码不要拆行；只在段落/章节/列表块之间空行。

---

## 8. 自检

- [ ] 除 `third_party/ascend/`、`python/triton/extension/`、`python/triton/runtime/code_cache.py`、`python/triton/runtime/libentry.py`、`setup.py` 外，无上游源码直接修改（patch-managed 文件已回流 patch 并还原）；
- [ ] 版本号/宏/选项/patch 文件名与仓库配置一致，patch 变更符合 08 文档；
- [ ] 未将上游行为变化误判为“纯格式”，必要修复已验证；
- [ ] 被移除特性影响的用例保留且 `skip(reason=...)` 真实准确；
- [ ] 注释只写最终行为与原因，数字/枚举/版本与代码一致；
- [ ] 上游校验/断言变化已评估 block launch 影响并按需兜底；
- [ ] PR 描述句子/列表项未手动换行。
