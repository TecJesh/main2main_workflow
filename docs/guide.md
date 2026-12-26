# TA Main2Main Auto-Sync -- 工作流完整指南

## 概述

TA_main2main_workflow 是一个自动化流水线，用于将上游 Triton 的更新同步到
triton-ascend（Triton 的 Ascend NPU 适配版）。通过 **git merge + AI 辅助**，
自动完成从检测更新、合并代码、解决冲突、编译构建、运行测试到提交 PR 的全流程。

### 架构

工作流采用模块化管道架构：

```
ta-kickoff (main.py)
  └── TA_Main2MainFlow (flow.py) — 143 workflow编排器
        ├── utils/     — TAConfig, WorkflowContext, TALogger, run_git, timed
        ├── pipeline/  — 13 个独立管道模块
        ├── agent/     — AI 适配器 + prompt 模板
        └── reference/ — AI 参考知识库
```

每个管道模块遵循统一签名：`def step(ctx: WorkflowContext, config: TAConfig) -> WorkflowContext`

### 渐进式步骤合并

当上游有多 commit 时，自动按代码变更量切分为多个步骤，每步分别合并、验证、修复：

1. 逐 commit 统计源码行变更
2. 按行数预算（`TA_LINE_BUDGET`，默认 1000 行）分组
3. LLVM hash 变更的 commit 独占一步
4. 超大 commit 独占一步

| 环境变量 | 说明 | 默认值 |
|---------|------|--------|
| `TA_LINE_BUDGET` | 每步骤最大源码变更行数 | `1000` |

---

## 工作流总览

```
Phase 0: Prepare     克隆/配置 repo，设置 remotes，fetch
Phase 1: Detect      检测待合并的上游 commits，计算 merge-base
Phase 2: Plan        按行数预算切分为步骤 (steps.json)
Phase 3: Per-Step    对每个步骤执行 merge→resolve→build→[ir_patch]→test→commit
Phase 4: Finalize    生成 cumulative patch + summary
Phase Push:          (可选) push + gh pr create
```

详见 [workflow.md](workflow.md) 中的 Mermaid 流程图。

---

## 环境变量

所有配置通过 `TAConfig.from_env()` 集中读取。CLI 参数可覆盖。

| 变量 | 说明 | 默认值 |
|------|------|--------|
| `TRITON_ASCEND_PATH` | triton-ascend 仓库路径 | (workspace clone) |
| `TRITON_PATH` | 上游 triton 仓库路径 | -- |
| `TRITON_TARGET_COMMIT` | 目标 upstream commit | upstream HEAD |
| `AI_BACKEND` | AI 后端: opencode / claude / auto | auto |
| `TA_MAX_RETRIES` | AI 修复最大重试次数 | 10 |
| `IR_MAX_ITERATIONS` | IR 补丁最大迭代次数 | 3 |
| `SKIP_AI_ANALYSIS` | 跳过 AI 调用 | false |
| `SKIP_BUILD` | 跳过编译 | false |
| `SKIP_E2E_TEST` | 跳过测试 | false |
| `SKIP_LLVM_REBUILD` | 跳过 LLVM 重编译 | false |
| `SKIP_IR_PATCH` | 跳过 IR 补丁阶段 | false |
| `SKIP_LLVM20COMPAT` | 跳过 LLVM20Compat FileCheck 守卫 | false |
| `TA_LLVM20COMPAT_MAX_RETRIES` | FileCheck 守卫失败时调 patch + 重建 LLVM/TA 的重试上限 | 3 |
| `TA_USE_PREBUILT_LLVM` | 复用预构建 LLVM 包（按 pin + 补丁内容自动匹配包名），跳过源码编译；无匹配包时自动回退源码编译。 | false |
| `TA_LLVM_PREBUILT_URL` | 预构建 LLVM 包桶基础 URL | 默认https://triton-ascend-artifacts.obs.myhuaweicloud.com/llvm-builds |
| `TRITON_LLVM_SYSTEM_SUFFIX` | 包名 target-os-arch 后缀，自动检测（与 setup_patch.py 同规则）；可整体覆盖 | 自动（如 ubuntu-arm64） |
| `TA_BUILD_COMMAND` | 自定义完整编译命令（`bash -c` 执行，支持行内 env 与 `${...}` 展开）；未设置时用默认 `python3 setup.py install` | 空（默认构建） |
| `PUSH_TO_GITHUB` | 成功后创建 PR | false |
| `GITHUB_REPO` | PR 目标仓库 owner/name | triton-lang/triton-ascend |
| `GH_TOKEN` | GitHub token (PR 创建) | -- |
| `LLVM_PROJECT_PATH` | llvm-project 仓库路径 | ~/llvm-project |
| `LLVM_INSTALL_PREFIX_SYNC` | LLVM 安装前缀 | ~/llvm-install-sync |
| `NUM_PROCS` | pytest 并行 worker 数 | 16 |
| `TA_BASE_BRANCH` | 工作分支基准 | upstream_sync |
| `TA_PR_BASE_BRANCH` | PR 目标分支 | upstream-sync |
| `TA_LINE_BUDGET` | 每步骤最大变更行数 | 1000 |
| `TA_RESUME` | 断点续跑：基于当前工作分支，通过检查点 + git/产物探测跳过已完成步骤与阶段，从断点继续执行（也可用 `--resume`） | false |

---

## 安装与运行

```bash
cd TA_main2main_workflow
pip install -e .

# 基本用法
ta-kickoff --triton-ascend-path ./triton-ascend

# 指定目标 commit
ta-kickoff --target-commit abc123def --max-retries 5 --num-procs 8

# Dry-run
SKIP_AI_ANALYSIS=true SKIP_BUILD=true SKIP_E2E_TEST=true ta-kickoff
```

---

## 各阶段详解

### Phase 0 -- Prepare (准备环境)

1. 确保 triton-ascend 仓库存在（clone 或使用本地路径）
2. 配置 origin 和 triton-upstream remotes
3. Fetch 两个 remote
4. 基于 base branch 创建 work branch
5. 解析 ascend HEAD 和 target commit

**负责模块**: `pipeline/prepare.py`

### Phase 1 -- Detect (检测更新)

1. 计算 merge-base
2. 列出待合并的 upstream commits
3. 统计改动文件数和行数
4. 输出 `workspace/detect.json`

**负责模块**: `pipeline/detect.py`

### Phase 2 -- Plan (规划步骤)

1. 逐 commit 统计源码行变更
2. 检测含 LLVM hash 变更的 commit（`cmake/llvm-hash.txt`）
3. 按行数预算分组，LLVM 变更和大 commit 独占步骤
4. 输出 `workspace/steps.json`

**负责模块**: `pipeline/plan.py`

### Phase 3 -- Per-Step Loop (步骤执行)

对每个步骤依次执行以下子阶段：

#### Step A: Merge (合并)

`git merge --no-ff` 合并步骤的 end_commit。检测冲突文件。

**负责模块**: `pipeline/merge.py`

#### Step B: Resolve (AI 解决冲突)

仅在 merge 有冲突时执行。AI 分析冲突并解决，最多 `max_retries` 次尝试。

**负责模块**: `pipeline/resolve.py`

#### Step C: Build + Fix (编译修复循环)

```
Round 0: build (首次尝试)
Round 1-N: AI fix → validate_fix → build
```

**修复校验 (validate_fix)**：所有 AI 改动必须在 `third_party/ascend/` 下。
校验失败则 git revert + 写入反馈文件 + 不消耗 attempt 次数。

**负责模块**: `pipeline/build.py`, `pipeline/fix.py`

**校验流程详见**: [fix-validation-flow.md](fix-validation-flow.md)

#### IR Patch Pipeline (LLVM hash 变更时)

当步骤的 reason 为 `llvm_version` 时，走完整的 IR 补丁管线：

**Phase 1 -- 编译适配**：
1. 编译 clean LLVM（无补丁）
2. 编译 TA + AI 修复编译错误
3. 只允许修改 `third_party/ascend/` 下的代码
4. AscendNPU-IR 错误自动检测，AI 参考专项文档

**Phase 2 -- IR 补丁 + 测试循环**：
1. OP 使用分析 → LLVM 变更分析 → AI 生成 IR 补丁
2. 应用补丁 + 编译 LLVM（apply/Build 失败时 AI 修复补丁，最多 10 次）
3. 编译 TA → pytest
4. 测试失败时 AI 分类：IR 问题则重新生成补丁（最多 3 次），代码问题则 AI 修复

**负责模块**: `pipeline/ir_patch.py`

> **预构建 LLVM 包复用（可选）**：仅用于**基线 LLVM（Phase 2.5）**编译；各步 IR 管线的
> LLVM 重建一律源码编译（需验证 AI 调整后的补丁）。设置 `TA_USE_PREBUILT_LLVM=true` 后，
> 编译前会先按 "pin 前 8 位 + `llvm_patch_*.patch` 内容 sha256 前 8 位 + 平台后缀"自动拼出
> OBS 包名，命中则下载解压到 `LLVM_INSTALL_PREFIX` 并写 `.llvm_hash` 标记，跳过
> cmake+ninja编译LLVM；未命中自动回退源码编译。

#### Step C.5: LLVM20Compat FileCheck 守卫 (每条路径、每个 step)

编译 TA 成功后、pytest 用例前运行。逐文件执行
`third_party/ascend/unittest/Conversion/LLVM20Compat/OpCompat/*.mlir` 的
RUN 行(`triton-opt %s | FileCheck %s`,env `FILECHECK_OPTS=--enable-var-scope`),
验证打了 `llvm_patch_*.patch` 的 LLVM 打印出的 IR 文本与 LLVM 20 基线一致。
不走 lit(需 `-DTRITON_BUILD_UT=ON`,workflow 构建关闭)。

失败时进入修复循环(最多 `TA_LLVM20COMPAT_MAX_RETRIES`,默认 3):

```
FileCheck 失败 → AI 按报错调整 llvm_patch_*.patch
                 (ir_patch_fix / patch_error_type=filecheck;
                 必须参照知识库: 05 号文档 §2.2 patch 策略 + §3 检查清单 + §4 组织规范,
                 02 号文档 §7.2 patch 机制, LLVM20Compat/README.md 的 21-op 对照表;
                 禁止胡乱改写,保持其余 section 不变)
→ 重新应用 patch → 编译 LLVM
  (apply/编译失败时 AI 按报错修复 patch 后重试,复用 Phase 1 机制;
   AI 未改动 patch 则直接终止,不白烧 LLVM 重建)
→ 编译 TA → 重跑 FileCheck
```

全部通过才进入 Step D;重试耗尽则 step 失败(硬门禁)。
`SKIP_LLVM20COMPAT=true` 跳过。产物:`llvm20compat.log` / `llvm20compat_result.json`。

**工作区保证**:每次 `build_triton` 前,workflow 先把源码 patch 触碰的文件显式
还原到 HEAD 并愈合 index(`checkout HEAD --` + `reset`,不依赖 index)——setup.py
自身的 `git checkout --` 是从 index 还原的,index 被污染会还原出旧 patch 内容
导致 "patch does not apply"。`ir_patch_fix` 模式的 AI 改动也有门禁:仅允许改
`llvm_patch_*.patch`,其余新改动 HEAD-based 回退并删除新产生的未跟踪文件。

**负责模块**: `pipeline/ir_patch.py` (`run_llvm20compat_guard` / `llvm20compat_and_fix`)

#### Step D: Test + Fix (测试修复循环)

```
Round 0: pytest (首次)
Round 1-N: [OOM? → 降并发重跑] → AI fix → validate_fix → rebuild → pytest
```

- **OOM 处理**：检测到 NPU OOM 时自动降并发（test_procs 减半）重跑，不调用 AI
- **修复校验**：同编译修复，改动的文件必须符合要求
- **测试修复允许范围**：优先 `third_party/ascend/`，根因在上游时允许最小化修改

**负责模块**: `pipeline/test.py`, `pipeline/fix.py`

#### Step E: Commit (提交)

提交当前步骤的进度，含 AscendNPU-IR submodule 变更。

**负责模块**: `pipeline/commit.py`

### Phase 4 -- Finalize (收尾)

1. 生成 `final_summary.md`（AI report mode 生成的 PR 描述，含
   "Ascend Backend Adaptation" 小节，见下方"后端适配点总结"；若存在遗留事项，
   在 PR 描述最开头输出英文 `## Open Items` 表，列 `# | Item | Follow-up`，
   无遗留事项则省略，详见 `reference/07-sync-code-constraints.md` §7.1）
2. 生成累积 patch (`final_target.patch`)
3. 生成 PR body (`pr_body.md`)

**负责模块**: `pipeline/finalize.py`

### Phase Push -- PR (可选)

当 `PUSH_TO_GITHUB=true` 时：
1. `git push -u origin <work_branch>`
2. `gh pr create` 创建 PR

**负责模块**: `pipeline/push_pr.py`

---

## 关键设计

### 不可变状态传递

`WorkflowContext` 是 dataclass，通过 `ctx.copy_with(field=value)` 返回新实例。
管道步骤从不原地修改 context，使得数据流完全显式且可测试。

### 配置集中管理

`TAConfig` dataclass 通过 `from_env()` 一次性读取所有环境变量。管道步骤接收
config 作为第二个参数，不再散落各处的 `os.getenv()` 调用。

### 预构建 LLVM 复用

LLVM 编译是同步流程中比较耗时的环节。llvm未发生变更的情况下，base llvm无需从头开始编译，在base llvm构建入口插入"预构建包优先"分支：

- **包名自动计算**：`llvm-<pin前8位>-<补丁内容sha256前8位>-<os>-<arch>.tar.gz`，与 CI（`ascend-llvm-build.yml`）的命名/哈希算法逐字节一致；
- **平台自动适应**：`uname -m` → `x64/arm64` 自动映射，OS 标识默认 `ubuntu` 可覆盖；
- **安全性**：双 hash 键控保证只在"LLVM 版本 + 补丁内容均未变"时命中；AI 调整过补丁（hash 变化）→ 404 → 自动回退编译，避免旧包误用；
- **兜底**：下载/解压/校验任何一步失败都回退原有源码编译，默认关闭，
  对未开启的运行无影响；解压后写 `.llvm_hash` 标记，与断点续跑探测可正常衔接。

### 日志系统

`TALogger` 提供统一的格式化输出：`header()`, `section()`, `status()`, `key_value()`,
`step()`, `ai_call()`, `ai_result()`, `table()`, `elapsed()`。

### Git 自动重试

`run_git()` 对网络操作（fetch, clone, push）自动重试 3 次，本地操作直接抛出异常。

### 修复评价三层防护

1. **AI 自检** (prompt.md)：提交前自查文件路径和修复根因
2. **代码硬校验** (validate_fix)：检查修改文件路径，不通过则 revert + 反馈；
   上游删除前端 op 的恢复文件经 `op_restore_files.txt` 报告，仅允许
   `include/triton/Dialect/Triton/IR/` 与 `lib/Dialect/Triton/IR/`（回流 TA
   source patch，不直接提交）
3. **实际验证**：编译/测试结果

详见 [fix-validation-flow.md](fix-validation-flow.md)

### triton-report MCP 知识库(可选)

GitHub Action(`sync-upstream.yml` step 6c,默认开启,可用 dispatch 参数
`enable_triton_report` 关闭)会 clone [triton-report](https://github.com/zhudada0120/triton-report)
并把它的 stdio MCP server 写入 `~/.claude.json`(与 Codegraph 等已有 server 合并)。
ta-kickoff 启动的 AI 会话自动获得 29 个知识库工具(`mcp__triton-report__*`):
上游每日 commit 影响分析、架构知识、跨项目映射、patch catalog、历史适配经验
(`get_adaptation_lessons`——修 E2E 失败前先查它)等。prompt 已告知 AI 这些工具
的存在与推荐用法,**由 AI 自行决定是否调用**,工具不可用时 AI 忽略即可。

本地用 opencode 后端时,按 triton-report README 在 `opencode.json` 里配置同样的
MCP server 即可获得相同能力。

---

## 常见场景

### 无冲突同步
merge → (无冲突) → build → test → pass → commit → DONE

### 有冲突需修复
merge → conflict → AI resolve → build fail → AI fix → build pass → test fail → AI fix → test pass → commit → DONE

### 上游删除前端 TritonOp（.td 定义）

上游合并代码删除了 `.td` 中定义的 TritonOp（如 `TritonOps.td`），而 Ascend 后端
仍在使用该 op 时，**不跟随删除**：

1. **保留后端代码** — `third_party/ascend/`、`lib/Target/Ascend/` 中对该 op 的
   处理逻辑不删
2. **恢复合并前的 op 定义** — AI 从 merge commit 的第一父提交
   （`git show HEAD^1:<path>`）取出被删 op，恢复到 `.td`/Ops.cpp 源码中，并把
   文件清单写入 `op_restore_files.txt`；workflow 机械回流进
   `third_party/ascend/patch/triton-ascend-*.patch`（fix-then-regenerate，与
   npuir 回流同构），还原源码、`git apply --check` 验证——构建时 setup.py 自动
   apply patch，后端因此编译通过
3. **skip 对应测试用例** — 加 `pytest.mark.skip`，reason 写明 op 名 +
   "后端经 TA source patch 保留、待人工适配"，不删除测试
4. **PR 描述体现 op 变更点** — report mode 收集 step_summary 中的
   "Manual adaptation required" 条目，进入 PR 描述，后续由人工适配（移除
   patch 恢复 section、适配后端、取消 skip）

完整策略见 `reference/06-deleted-frontend-op-strategy.md`。

### 后端适配点总结（Ascend Backend Adaptation）

上游每次同步都会迫使 Ascend 后端做随上游变化的适配（API/签名变更、op 改名、
删除前端 op、LLVM 版本升级、setup.py 同步、patch hunk 漂移等）。为让 PR
reviewer 一次看清本次同步的全部适配点：

1. **step 级记录** — conflict / fix / setup_sync / patch_fix 模式要求 AI 把每个
   适配点以 `## Ascend Backend Adaptation` 标题记入 `step_summary.md`
   （格式：`<上游变化（commit SHA 或文件/API）> → <Ascend 侧改动（文件+说明）>`），
   放在文件靠前位置
2. **report 汇总** — report mode 收集所有 step 的适配条目，按类型分组写入
   PR 描述的 "Ascend Backend Adaptation" 小节，并补充从 `[Sync](fix)` 提交与
   `third_party/ascend/`、`lib/Target/Ascend/`、`python/triton_ascend/`、
   `third_party/ascend/patch/*.patch` 扫描到的遗漏点；仅当本次同步无需任何
   Ascend 侧适配时才省略该小节
3. **确定性兜底** — `SKIP_AI_ANALYSIS=true` 时 finalize 的 fallback 从各
   step_summary.md 机械提取该小节条目，仍会出现在 PR 描述中

### LLVM 版本变更
merge → IR Patch Phase 1: build LLVM → fix compile errors → Phase 2: OP 分析 → 生成补丁 → 编译 LLVM → build TA → pytest → commit → DONE

### 修复耗尽
build → AI fix (R1 rejected) → AI fix (R2) → build fail → ... → max_retries exhausted → UpgradeFailed

work branch 保留，可手动排查。

---

## 输出文件

```
workspace/
├── detect.json
├── steps.json
├── build_result.json / build.log
├── test_result.json
├── test-logs/          (pytest JUnit XML + 日志)
├── llvm_build.log
├── fixes/              (每轮 AI 修复日志)
├── steps/step-N/       (每步产物)
├── ir-analysis/        (IR 分析报告)
├── final_summary.md
├── final_target.patch
├── pr_body.md
└── FAILURE.md          (仅失败时)
```

---

## 故障排查

### AI 后端不可用
安装 opencode CLI 或设置 `AI_BACKEND=claude`，或 `SKIP_AI_ANALYSIS=true` 手动处理。

### LLVM 编译失败
检查 `llvm_build.log`。确认 `LLVM_PROJECT_PATH` 和 `LLVM_INSTALL_PREFIX_SYNC` 正确。

### 测试持续 OOM
- 减少并行度: `NUM_PROCS=8 ta-kickoff`
- OOM 是瞬时资源问题，工作流会自动降并发重跑
- 参考 `reference/npu-oom-handling.md`

### PR 创建失败
- 确认 `gh auth status` 已登录
- 确认 `GITHUB_REPO` 格式正确
