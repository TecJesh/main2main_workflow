# 上游删除/切换软实现前端 TritonOp 的处置策略

> 适用模式:conflict / fix。触发场景:
> 1. 上游合并代码删除了前端 `.td` 文件中定义的 TritonOp(如
>    `include/triton/Dialect/Triton/IR/TritonOps.td`),而 Ascend 后端
>    (`third_party/ascend/`)仍在使用该 op；
> 2. 上游删除某个前端 op 或把它改为**软实现/组合 lowering**（如 `tl.cat` 在
>    `8e1e807dc5` (#11293) 删除 `TT_CatOp` 后改为 `tt.join -> tt.trans ->
>    tt.reshape`），导致 Ascend 旧的后端实现/优化路径不再匹配。
>
> 第 2 类场景还必须遵守 §2.6：**禁止 AI 自行实现一套新的 lowering/rewrite 方案**；
> 只能二选一：A 先回退/保留旧定义与旧路径兼容老功能，或 B 直接去掉原有实现、标记
> 暂不支持并记录人工正向支持。

---

## 1. 背景与目标

上游经常重构前端 op 定义:删除某个 TritonOp、把它合并进另一个 op、或改由其他
机制表达。此时 Ascend 后端的对应代码(Pass 中的 op 匹配、conversion 逻辑、后端
代码生成)仍然引用旧 op,直接跟随上游删除会导致编译失败。

**目标**:让合并后的代码**编译、测试通过**,同时把"op 被删了"这个事实显式暴露
给人工,而不是悄悄跟随上游删掉后端能力。这类 op 变更属于需要后续人工适配的
工作,必须在 PR 描述中体现。

**核心策略**:

1. **保留后端代码** — 不删除 Ascend 后端对该 op 的处理逻辑
2. **op 以前端源码 patch 方式存活** — 把合并前 `.td` 中的 op 定义恢复到工作区,
   由 workflow 机械回流进 `third_party/ascend/patch/triton-ascend-*.patch`(构建时
   setup.py 自动 apply,后端因此能编译通过)
3. **skip 对应测试用例并写明原因**
4. **PR 描述体现 op 变更点**,标注需人工适配

---

## 2. 处置步骤

### 2.1 保留后端代码

- 对于仅 `.td` op 定义被删、可通过恢复旧定义继续工作的场景，`third_party/ascend/`
  中对该 op 的处理代码**一律保留**。
- 仅当**其他**上游 API 变更(与 op 删除无关)导致这些代码编译不过时,做最小适配。
- 不要因为"op 没了"就悄悄删除后端逻辑。**例外**：若上游把该 op 切换为软实现/
  组合 lowering，且无法小范围回退旧定义/旧路径兼容（§2.6 选项 A 不可行），则按
  §2.6 选项 B 明确下线旧实现、标记暂不支持并记录人工正向支持——绝不能自行实现
  一套新 lowering 方案替代。

### 2.2 恢复合并前的 op 定义(改源码,不动 patch 文件)

在 fix mode 中,本 step 的 merge commit 就是当前 HEAD,其**第一父提交就是合并前
的状态**,可直接取出被删的 op:

```bash
# 查看合并前的文件内容(合并前 = 该 step merge commit 的第一父提交)
git -C <triton-ascend> show HEAD^1:include/triton/Dialect/Triton/IR/TritonOps.td

# 反查本次删除内容(HEAD 与 HEAD^1 的差异即"删了什么")
git -C <triton-ascend> diff HEAD HEAD^1 -- include/triton/Dialect/Triton/IR/TritonOps.td
```

若 op 在本 step 之前就已不在(HEAD^1 里也没有),用 `git log` 找到最后一个还有该
op 定义的提交,再从那个提交取。

把 op 定义(以及编译所需的 C++ 侧代码,如 `lib/Dialect/Triton/IR/Ops.cpp` 中的
builder/verifier/print/parse)恢复到合并后的文件里,其余合并进来的上游改动保持
不动。

**注意**:
- 只允许改 op 定义文件:`include/triton/Dialect/Triton/IR/` 与
  `lib/Dialect/Triton/IR/` 下的文件;这些属于上游路径,仅作为临时源码编辑,
  workflow 会机械回流进 TA source patch 并把源码还原到 HEAD——最终不能留下直接源码 diff
- **不要直接改 `.patch` 文件** — 由 workflow 机械回流(见 §3),AI 手写 unified
  diff hunk 极易出错且无法自检

### 2.3 报告恢复文件(op_restore_files.txt)

把本次恢复的文件逐个写入 `op_restore_files.txt`(每行一个 repo-root 相对路径):

```
include/triton/Dialect/Triton/IR/TritonOps.td
lib/Dialect/Triton/IR/Ops.cpp
```

workflow 读取该清单后:
1. `git diff HEAD -- <file>` 机械回流进 `triton-ascend-*.patch`(diff 天然包含旧
   patch 内容 + 本次恢复,直接替换 section)
2. 还原被触碰的源码到 HEAD
3. `git apply --check` 验证更新后的 patch
4. 编译/测试通过后按 commit_plan 白名单提交 patch 文件

### 2.4 skip 对应测试用例

测试用例**不要删除**,用 `pytest.mark.skip` 标记并写明原因(仅限
`third_party/ascend/unittest/` 下的测试):

```python
@pytest.mark.skip(
    reason="upstream removed <OpName>; Ascend backend keeps it "
           "via TA source patch — manual adaptation required"
)
def test_affected_case():
    ...
```

reason 必须包含:被删的 op 名 + "后端经 TA source patch 保留" + "待人工适配",
并尽量引用真实报错文案/上游变更 commit;用例保留待后续复用,不要删除。skip 必须
**全平台无条件生效**（A2/A3/950/A5 都跳过），不要用 A3-only / `is_compile_on_910_95`
的 skipif 或 xfail 按架构条件跳过。

### 2.5 写入 step_summary.md

在 step_summary.md 中增加 `Manual adaptation required` 小节,逐条记录:

- 被删 op 名称
- 删除它的上游提交 SHA
- 恢复的文件路径(与 op_restore_files.txt 一致)
- skip 的测试用例

对于 §2.6 的软实现/组合 lowering 场景，还要写明选择了 A 还是 B、恢复或移除了
哪些文件、受影响的用例及后续人工正向适配（forward adaptation）方向。

report mode 会收集这些条目进入 PR 描述的 "Manual Adaptation Required" 一节。

### 2.6 前端切换软实现/组合 lowering 时的处置（review lesson，PR #3954 cat）

**背景案例（PR #3954 `tl.cat`）**：上游 `8e1e807dc5` (#11293) 删除了 `TT_CatOp`，
前端 `tl.cat` 改为软实现 `tt.join -> tt.trans -> tt.reshape`。Ascend 原先针对
`CatOp` 的指针 load/store rewrite 不再匹配，`parseExtract` 报
`unsupported scalar pointer producer 'tensor.extract'`，编译/测试失败。工作流里的
AI 没有按"先回退定义兼容或去掉旧实现暂不支持"处理，而是自行实现了一整套新方案：
在 `OffsetAnalysis` 新增 `parseJoin`/`parseTrans`，在 `MemOpConverter` 新增
`matchCatPointerParts` / `rewriteCatPointerLoad/Store` / `rebuildCatAlignedValue`
去匹配 `join -> trans -> reshape` 链。检视意见质疑"cat 要不要先回退社区改动，后续
落正式需求？"——这类**功能级正向适配不属于同步修复**，不能由 AI 在同步循环里自行
设计实现。

**硬性规则：禁止 AI 自行实现新 lowering/rewrite 方案**

以下都属于禁止的"自创方案"（以 cat 为例）：
- 为新软实现序列新增 pattern matcher / conversion / analysis / pass / codegen，
  如 `matchCatPointerParts()`、`parseJoin()`/`parseTrans()`、`join -> trans ->
  reshape` 指针改写，或把旧 `CatOp` rewrite 改写到新链上；
- 新增兼容 shim/alias 去模拟旧 op 或拼凑半成品新 lowering；
- 改写/删除测试来让"缺少的能力"看起来支持。

**只能二选一（优先 A；A 不满足小范围机械兼容时选 B）：**

**A. 回退/恢复旧定义与旧路径，兼容老功能（小范围、机械可行时优先；即检视所说“先回退社区改动”）**
1. 恢复被删的 op 定义（`.td` + 编译所需 C++ 侧，如 `Ops.cpp`）— 走本文 §2.2/§2.3
   的 `op_restore_files.txt` + TA source patch 机制；
2. 若前端已经改为新软实现、不再产生旧 op，可在所属 TA source patch（干净 HEAD
   基线生成，`git apply --check` 通过）中恢复旧的前端发射/lowering 路径，使
   Ascend 现有后端路径继续匹配旧 IR、原有测试继续工作；**禁止直接修改社区源文件**，
   必须遵守 07/08 的社区基线只读与 patch 规则；
3. 若恢复旧行为需要大规模前端/后端重构或与上游新架构冲突，说明 A 不可行，转 B。

**B. 彻底去掉原有实现，暂不支持，等后续人工正向支持**
1. 移除/停用 Ascend 中依赖旧 op/旧 lowering 的过期实现、rewrite、优化、pattern
   matching（以及最小必要的编译引用清理），让代码能够干净编译；
2. 不要用半成品新实现替代；
3. 对受影响的测试/功能写明原因并 skip（全平台 A2/A3/950/A5 无条件，保留测试主体，
   参数化用 `pytest.param(..., marks=pytest.mark.skip(...))`，不静默删除参数/用例），
   reason 写明上游 op/lowering 变更（commit/PR）、Ascend 旧实现已移除/暂不支持、
   等待后续人工正向适配，例如：
   ```python
   @pytest.mark.skip(
       reason="upstream removed TT_CatOp and switched tl.cat to soft lowering "
              "join->trans->reshape (8e1e807dc5, #11293); old Ascend CatOp "
              "implementation removed — cat support unsupported pending manual "
              "forward adaptation"
   )
   ```
4. 在 `step_summary.md` 的 `Manual adaptation required` + `Known Issues /
   Skipped Tests` 记录：op、上游 commit/lowering 变更、移除的文件、跳过的用例、
   后续正向适配方向。

**允许的**：剩余 Ascend 代码因其他上游 API 签名变化所需的最小机械编译修复、清理
因下线旧实现产生的死引用。**禁止**：实现新算法/lowering/rewrite、加兼容垫片、
静默删除测试。

---

## 3. 底层机制:fix-then-regenerate(父仓库源码 patch)

triton-ascend 的构建脚本(setup.py)每次编译前对 patch 触碰的源码文件执行
`git checkout --` 再 `git apply`,因此**留在源码里的恢复会在下次编译时被静默冲掉**。
必须走"改源码 → 工作流回流 patch → 还原源码"的机制:

```
1. ai_fix:AI 在源码里恢复 op 定义(仅限 .td / Ops.cpp 路径)
   → 写入 op_restore_files.txt
2. regenerate_source_patch(机械、确定性):
   git diff HEAD -- <file> → 合并进 triton-ascend-*.patch
   (优先选择已包含该文件 section 的 patch;否则选主 patch)
3. restore_workspace:显式 git checkout HEAD -- 还原被触碰源码
4. 验证:git apply --check;失败则输出 git 原始报错、还原 patch 文件、丢弃本次修复
5. 下次编译:setup.py 自动 checkout + apply 更新后的 patch,op 恢复、后端编译通过
6. 编译/测试全部通过后:commit_plan → 白名单提交(含 triton-ascend-*.patch 文件;
   workflow 会把 AI 白名单遗漏的 dirty patch 文件兜底补进提交)
```

与 npuir patch 回流机制完全同构(见 `docs/auto-patch-commit-design.md` §5.1),
区别仅在于目标文件在父仓库、目标 patch 是 `triton-ascend-*.patch`。

---

## 4. 边界与注意事项

| # | 场景 | 处置 |
|---|------|------|
| 1 | op 被重命名(未删除,只是换了名字) | 不适用本策略 — 后端适配新名字,见 04-ir-compatibility;Ascend UT 仍调用旧名字的用例按 03 号文档案例 3.10 skip 并说明原因 |
| 2 | 上游删除的是 Ascend 特有 API | 见 04-ir-compatibility-and-backend-adaptation.md §7;测试用例按 03 案例 3.10 先 skip |
| 3 | 测试因 op 删除 / 参数变更失败 | 按 §2.4 skip,不删测试;只 skip 受影响用例,不要写兼容代码;参考 03 号文档案例 3.10 与 §5.2 的 skip 格式规范 |
| 4 | 冲突直接由 op 删除引起 | conflict mode 里保留后端侧、接受上游对前端文件的删除,**不在冲突解决阶段恢复 op**;等 fix 循环按本策略处理 |
| 5 | 恢复后 build 仍报 op 相关错误 | 检查是否还缺 C++ 侧代码(Ops.cpp 的 builder/verifier)、是否还有其他上游文件引用了被删定义;恢复范围可扩展到 `include/triton/Dialect/Triton/IR/` 与 `lib/Dialect/Triton/IR/` 内的其他文件 |
| 6 | 后续人工适配 | 移除 patch 中的恢复 section、适配后端代码到上游新实现、取消测试 skip —— 由人工完成,PR 描述中已列出全部点位 |
| 7 | 前端 op 切换软实现/组合 lowering（如 `tl.cat` -> `join/trans/reshape`） | 按 §2.6 二选一：A 小范围回退旧定义/旧路径兼容老功能；否则 B 移除旧实现 + 全平台 skip 受影响用例 + 记录人工正向支持。**禁止 AI 自行实现新 lowering/rewrite 方案** |
| 8 | AI 想"顺手实现"新 lowering/转换/pass 以支持上游新软实现 | **禁止** — 属于 feature-level 正向适配，应由人工/单独需求设计实现；同步循环只允许 A 回退兼容或 B 下线旧实现+暂不支持+记录 |

---

## 5. 相关文档

- `01-merge-upstream-conflict-resolution.md` — 合并与冲突解决总策略
- `03-unit-test-failure-diagnosis-and-fixes.md` — 测试失败定位与 skip 格式规范
- `04-ir-compatibility-and-backend-adaptation.md` — op 重命名/IR 结构变更的处理（§3.4 软实现/删除 op 策略）
- `docs/auto-patch-commit-design.md` — patch 回流机制(fix-then-regenerate)的设计依据
