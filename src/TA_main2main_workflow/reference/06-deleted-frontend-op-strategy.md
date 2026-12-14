# 上游前端 TritonOp 定义变更的处置策略（删除 / 修改）

> 适用模式:conflict / fix。触发场景:上游合并代码**删除**或**破坏性修改**了前端
> `.td` 文件中定义的 TritonOp(如 `include/triton/Dialect/Triton/IR/TritonOps.td`
> 中的 `TT_LoadOp`),而 Ascend 后端(`third_party/ascend/`、`lib/Target/Ascend/`)
> 仍在引用旧定义,或既有测试用例仍依赖旧语义。
>
> 文件名保留 `06-deleted-frontend-op-strategy.md` 以兼容既有引用;内容已从
> "仅删除"扩展为"删除 + 修改"两类变更。

---

## 1. 背景与目标

上游经常重构前端 op 定义:删除某个 TritonOp、把它合并进另一个 op、或修改其
operand / 属性 / assemblyFormat / builder 签名 / trait。此时 Ascend 后端的对应
代码(Pass 中的 op 匹配、conversion 逻辑、后端代码生成)以及既有测试用例仍按旧
定义编写,直接跟随上游会导致编译失败或用例语义变化。

**目标**:让合并后的代码**编译、测试通过**(既有用例保持旧语义),同时把"op 定义
发生了变更"这个事实显式暴露给人工,而不是在同步过程中悄悄改掉 Ascend 后端或用例
去跟随上游。这类 op 变更属于需要后续人工适配的工作,必须在 PR 描述中体现。

**核心策略(两类变更共用)**:

1. **保留后端代码** — 不删除、不重写 Ascend 后端对该 op 的处理逻辑;仅做与 op
   定义变更无关的、其他上游 API 变更导致的最小编译适配
2. **op 以旧定义存活** — 删除时恢复合并前的 op 定义;修改时恢复旧接口的兼容层。
   二者都通过工作区源码 + workflow 机械回流进
   `third_party/ascend/patch/triton-ascend-*.patch`(构建时 setup.py 自动 apply,
   后端因此能编译通过,既有用例保持旧语义)
3. **用例如实保留** — 不删除、不改写既有用例;仅当用例在旧定义下仍无法运行时
   才 skip 并写明原因
4. **PR 描述体现 op 变更点**,标注需人工适配

---

## 2. 处置步骤

### 2.1 保留后端代码(两类变更共用)

- `third_party/ascend/`、`lib/Target/Ascend/` 中对该 op 的处理代码**一律保留**。
- 当 op 定义变化导致后端编译失败时,**不要把后端改写成新语义**;用 §2.2 / §2.3
  的方式保留旧定义,让原代码继续编译。
- 仅当**其他**上游 API 变更(与 op 定义变更无关)导致这些代码编译不过时,做最小
  适配。
- 绝对不要因为"op 变了"就重写/删除后端逻辑——那等于在同步中悄悄完成了一次未经
  验证的语义迁移,人工后续无法审计。

### 2.2 场景 A:上游删除 op 定义

#### 2.2.1 恢复合并前的 op 定义(改源码,不动 patch 文件)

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
  `lib/Dialect/Triton/IR/` 下的文件
- **不要直接改 `.patch` 文件** — 由 workflow 机械回流(见 §3),AI 手写 unified
  diff hunk 极易出错且无法自检

#### 2.2.2 报告恢复文件(op_restore_files.txt)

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

#### 2.2.3 skip 对应测试用例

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

reason 必须包含:被删的 op 名 + "后端经 TA source patch 保留" + "待人工适配"。

#### 2.2.4 写入 step_summary.md

在 step_summary.md 中增加 `Manual adaptation required` 小节,逐条记录:

- 被删 op 名称
- 删除它的上游提交 SHA
- 恢复的文件路径(与 op_restore_files.txt 一致)
- skip 的测试用例

report mode 会收集这些条目进入 PR 描述的 "Manual Adaptation Required" 一节。

### 2.3 场景 B:上游修改 op 定义(非删除)

#### 2.3.1 何时使用本策略

| 上游变更 | 处置 |
|---|---|
| 纯机械改名(属性 getter、operand 名),改 Ascend 调用处即可,语义不变 | **直接适配**,记入 `Ascend Backend Adaptation`,不走本策略 |
| operand/result/attribute 增删、顺序/类型/默认值变化;assemblyFormat 变化;builder 签名变化;trait 变化 —— 导致 Ascend 后端编译失败或既有用例语义变化 | **本策略**:兼容式恢复旧接口 + 用例如实保留 + 人工后续适配 |
| op 被重命名/合并进另一个 op,且新定义同时改变了接口或语义 | **本策略**:保留旧名/旧接口兼容层;若仅是简单别名问题,按 04 号文档直接适配 |
| 上游删除 op | 场景 A(§2.2) |
| 上游修改了 op 定义,但 Ascend 后端与既有用例均未使用该 op | 不适用本策略,直接跟随上游 |

判断原则:**同步的目标是"编译 + 既有测试通过 + 变更可见",不是"当场完成语义迁移"**。
当适配需要理解上游新语义、改动较大、或应与人工评审一起完成时,选择本策略。

#### 2.3.2 兼容式恢复旧定义(不要整块 revert)

修改场景与删除场景的关键差异:删除时上游已不再引用该 op;修改时上游自己的代码
(Python 前端、`lib/Dialect/Triton/IR/Ops.cpp`、其他 Pass)可能已经按新定义改写。
**整块回退旧 `def` 会打断上游代码**,因此只恢复"旧接口兼容性":

- 保留上游新增的 operand/attribute/builder/assemblyFormat,不要删除;
- 把旧接口以**兼容形式**补回,使 Ascend 后端与既有用例无需改动即可继续工作:
  - 属性/getter 改名 → 恢复旧名 alias getter(`extraClassDeclaration`)或保留旧属性名
  - operand 顺序/数量变化 → 增加旧签名的 builder 重载,内部映射到新 operand
  - assemblyFormat 变化 → 恢复旧格式,或提供同时接受新旧格式的 custom printer/parser
  - 新增必填属性且旧用例不提供 → 在 builder/verifier 中给默认值,保持旧行为
- 如果新旧定义确实无法在同一 `def` 内共存(op 被拆分/改名),保留旧 `def`(或旧名
  别名 op)作为兼容 op;后端继续匹配旧 op,到上游新 op 的桥接由人工后续完成
- **只改 op 定义文件**:`include/triton/Dialect/Triton/IR/` 与
  `lib/Dialect/Triton/IR/` 下的文件;其余合并进来的上游改动保持不动
- **不要直接改 `.patch` 文件** — 由 workflow 机械回流(见 §3)

恢复来源同样是 merge commit 的第一父提交:

```bash
# 合并前的定义
git -C <triton-ascend> show HEAD^1:include/triton/Dialect/Triton/IR/TritonOps.td

# 本次上游改了什么(HEAD^1 → HEAD,与删除场景的反查方向相反)
git -C <triton-ascend> diff HEAD^1 HEAD -- include/triton/Dialect/Triton/IR/TritonOps.td
```

若 op 在本 step 之前就已变化,用 `git log` 找到最后一个仍使用旧定义的提交。
把合并前的旧接口以兼容方式补进合并后的文件,并对照上面的 diff 确认没有整块回退
上游新增内容。

#### 2.3.3 报告恢复文件(op_restore_files.txt)

与场景 A 相同:把本次做过兼容恢复的文件逐个写入 `op_restore_files.txt`
(每行一个 repo-root 相对路径)。workflow 的校验与回流机制对两类变更完全一致
(见 §3)。

#### 2.3.4 测试用例

- 既有用例**保持原样**——在旧接口兼容层下理应继续通过;
- 只有依赖**上游新语义/新接口**、在保留旧定义后无法运行的用例才 skip(仅限
  `third_party/ascend/unittest/`),reason 必须包含 op 名 + "旧定义经 TA source
  patch 保留" + "待人工适配":

```python
@pytest.mark.skip(
    reason="upstream changed <OpName>; old definition preserved via TA "
           "source patch — manual adaptation required"
)
```

- **不要**为了让用例通过而把断言/调用改写成上游新语义——那属于人工适配范围。

#### 2.3.5 写入 step_summary.md

在 `Manual adaptation required` 小节逐条记录:

- op 名称与上游提交 SHA
- 变更类型(operand/attribute/assemblyFormat/builder/trait 等,具体旧 → 新)
- 恢复的文件路径与兼容方式(alias getter / builder 重载 / 双格式 parser 等)
- skip 的测试用例

report mode 会把这些条目收集进 PR 描述的 "Manual Adaptation Required" 一节。

---

## 3. 底层机制:fix-then-regenerate(父仓库源码 patch)

triton-ascend 的构建脚本(setup.py)每次编译前对 patch 触碰的源码文件执行
`git checkout --` 再 `git apply`,因此**留在源码里的恢复/兼容层会在下次编译时被
静默冲掉**。必须走"改源码 → 工作流回流 patch → 还原源码"的机制:

```
1. ai_fix:AI 在源码里恢复旧定义或补兼容层(仅限 .td / Ops.cpp 路径)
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
区别仅在于目标文件在父仓库、目标 patch 是 `triton-ascend-*.patch`。删除场景的
"恢复整段定义"和修改场景的"旧接口兼容层"都只是工作区里的 diff,机制不区分二者。

---

## 4. 边界与注意事项

| # | 场景 | 处置 |
|---|------|------|
| 1 | op 被重命名,语义不变(仅换名字) | 不适用本策略 — 后端适配新名字,见 04-ir-compatibility |
| 2 | op 改名同时改变了接口/语义 | 按 §2.3 兼容式保留旧名/旧接口;若仅需别名,直接适配 |
| 3 | 上游修改了 op 定义,但 Ascend 后端与既有用例均未使用该 op | 不适用本策略,直接跟随上游 |
| 4 | 上游删除的是 Ascend 特有 API(`python/triton_ascend/` 等) | 见 04-ir-compatibility-and-backend-adaptation.md §7 |
| 5 | 测试因 op 删除/修改失败 | 按 §2.2.3 / §2.3.4 skip,不删测试;参考 03 号文档 §5.2 的 skip 格式规范 |
| 6 | 冲突直接由 op 删除/修改引起 | conflict mode 里保留后端侧、接受上游对前端文件的改动,**不在冲突解决阶段恢复/回退**;等 fix 循环按本策略处理 |
| 7 | 恢复后 build 仍报 op 相关错误 | 检查是否还缺 C++ 侧代码(Ops.cpp 的 builder/verifier)、是否还有其他上游文件引用了被删/被改定义;恢复范围可扩展到 `include/triton/Dialect/Triton/IR/` 与 `lib/Dialect/Triton/IR/` 内的其他文件 |
| 8 | 后续人工适配 | 删除场景:移除 patch 中的恢复 section、适配后端代码到上游新实现、取消测试 skip;修改场景:按上游新定义迁移 Ascend 后端与用例、移除兼容层、取消 skip —— 均由人工完成,PR 描述中已列出全部点位 |

---

## 5. 相关文档

- `01-merge-upstream-conflict-resolution.md` — 合并与冲突解决总策略
- `03-unit-test-failure-diagnosis-and-fixes.md` — 测试失败定位与 skip 格式规范
- `04-ir-compatibility-and-backend-adaptation.md` — op 重命名/IR 结构变更的处理
- `docs/auto-patch-commit-design.md` — patch 回流机制(fix-then-regenerate)的设计依据
