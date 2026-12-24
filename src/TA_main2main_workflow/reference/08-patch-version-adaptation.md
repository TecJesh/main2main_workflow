# Patch 版本适配指南（LLVM / Triton 版本变更）

> 适用模式：conflict / fix / setup_sync / adapt。
> 触发：上游合并改变了 LLVM pin 或 Triton 版本，导致 `third_party/ascend/patch/`
> 下的 patch 文件名、版本宏、注释或 `setup_patch.py` 引用仍携带旧版本号。

工作流会在每次 AI 调用前把当前 worktree 的最新版本上下文注入 prompt（best-effort）：
LLVM pin、检测到的 LLVM 大版本、合并后的 Triton 版本、当前 npuir / triton-ascend
patch 文件名及建议目标名。**编辑前仍应以仓库文件为准重新核对**。

> **LLVM 兼容宏作用域（review lesson）**：`LLVM_MAJOR_VERSION_<N>_COMPATIBLE` /
> `__LLVM_MAJOR_VERSION_<N>_COMPATIBLE__` 及对应 CMake/TableGen option 仅用于
> AscendNPU-IR（bishengir）构建链路：`third_party/ascend/AscendNPU-IR/`、
> `npuir_adapter_to_llvm_<N>.patch`、顶层 `CMakeLists.txt` 的 NPUIR option、
> `setup_patch.py` 的 `-DLLVM_MAJOR_VERSION_<N>_COMPATIBLE=ON`。
> `third_party/ascend/` 下其他目录（所有 Ascend Pass、TritonAscend 方言、
> costmodel/AscendModel 等）直接适配合并后的高 LLVM 版本语法/API，**不要**新增或
> 传播 `LLVM_MAJOR_VERSION_*_COMPATIBLE` / `__LLVM_MAJOR_VERSION_*_COMPATIBLE__`
> 宏及 `tblgen_feat_list` 定义（详见 02 §7.1 / 04 §6.2）。

---

## 1. 先确定真实版本（不要沿用旧假设）

### 1.1 LLVM 大版本

1. 读取当前 LLVM pin：
   - 新格式：`cmake/llvm-info.json` 中的 `llvm_hash`；
   - 旧格式：`cmake/llvm-hash.txt`。
2. 用该 pin 解析 LLVM 大版本：
   ```bash
   # LLVM 源码在 $LLVM_PROJECT_PATH（如 ~/llvm-project）
   git -C "$LLVM_PROJECT_PATH" show <pin>:cmake/Modules/LLVMVersion.cmake
   # 关注 set(LLVM_VERSION_MAJOR <N>)
   ```
   或仓库中若存在 `LLVMVersion.cmake` / `cmake/llvm-info.json` 的版本字段，以仓库
   配置为准。
3. 不要凭旧文档、旧 patch 文件名或旧升级经验猜测版本号；历史版本（如 LLVM 20/21/22）
   只是案例，宏/CMake option/条件判断必须与真实版本配置一致。
4. `llvm_patch_<pin>` 文件名中的 `<pin>` 必须与真实 LLVM pin 一致，不要硬编码旧 hash。

### 1.2 Triton 版本

从合并后的 triton-ascend 工作树读取真实版本：

```bash
grep -n "__version__" python/triton/__init__.py
grep -n "TRITON_VERSION" setup.py
```

优先使用 `python/triton/__init__.py` 的 `__version__`（如 `3.9.0`）或
`setup.py` 的 `TRITON_VERSION`；不要被可能过时的 `version.txt` 覆盖。

---

## 2. `npuir_adapter_to_llvm_<N>.patch` 适配

例如当前文件是 `npuir_adapter_to_llvm_23.patch`，合并后的 LLVM pin 实际大版本为
24，则应：

1. **重命名文件**：`third_party/ascend/patch/npuir_adapter_to_llvm_23.patch`
   → `third_party/ascend/patch/npuir_adapter_to_llvm_24.patch`
   （真实重命名：删除旧文件 + 新路径，不要保留两份重复 patch）。
2. **同步 patch 内容中的版本相关标识**：
   - `LLVM_MAJOR_VERSION_<old>_COMPATIBLE` / `LLVM_MAJOR_VERSION_<old>_COMPATIBLE=ON`
   - `__LLVM_MAJOR_VERSION_<old>_COMPATIBLE__`
   - `if(LLVM_MAJOR_VERSION_<old>_COMPATIBLE)`、CMake option/define、ifdef 分支
   - 相关注释、docstring 中的版本号
   - 当前版本（原 `23`）的兼容块应适配为新版本（`24`）；参考
     [AscendNPU-IR_LLVM_VERSION_COMPAT.md](./AscendNPU-IR_LLVM_VERSION_COMPAT.md)
     的兼容链约定（例如新版本通常需要同时启用 21/22 等旧兼容宏），并为新 LLVM
     大版本补齐/调整必要的 API 适配分支。
   - **保留历史旧大版本（< old）的兼容块**，不要盲目全局替换所有数字。
3. **更新仓内引用**：
   - `third_party/ascend/build/setup_patch.py`：`_apply_npuir_patch()` 的 patch 路径、
     docstring、`-DLLVM_MAJOR_VERSION_<new>_COMPATIBLE=ON` 等；
   - 用 `git grep "npuir_adapter_to_llvm_23\|LLVM_MAJOR_VERSION_23"` 查找其它残留
     引用并更新（注释、文档、脚本、测试）。
4. 确认最终只有适配后的 patch 生效，旧文件名/旧宏无残留。

---

## 3. `triton-ascend-<ver>.patch` 名字适配

`triton-ascend-<ver>.patch` 的版本号应与合并进来的 Triton 版本匹配；不确定或
不需要绑定具体版本时可使用 `triton-ascend-main.patch`。

例如合并后 Triton 版本为 `3.9.0`：

- 旧 `triton-ascend-3.8.0.patch` → `triton-ascend-3.9.0.patch`（当需要版本化命名时）；
- 或者统一改为 `triton-ascend-main.patch`；
- 若存在 dev patch，按同样规则处理：`triton-ascend-dev-3.8.0.patch` →
  `triton-ascend-dev-3.9.0.patch` 或 `triton-ascend-dev-main.patch`，保持与主
  patch 命名规则一致。

操作要点：

1. 真实重命名文件（删除旧文件 + 新路径，不留两份）。
2. 更新所有引用：
   - `third_party/ascend/build/setup_patch.py`：
     `get_triton_ascend_patch_file()`、`_apply_triton_ascend_patch()`、dev patch 路径；
   - `git grep "triton-ascend-3.8.0"`（或旧文件名）查找测试、脚本、文档、注释并同步更新。
3. 同步 patch 内容中的版本相关标识（例如 patch 内含的
   `LLVM_MAJOR_VERSION_<old>_COMPATIBLE` / `__LLVM_MAJOR_VERSION_<old>_COMPATIBLE__`
   CMake option、guards 及版本注释）：按第 1 节检测到的 LLVM 大版本同步（参考第 2 节
   规则），保留历史旧大版本兼容块。
4. **保持 patch 的 hunk 语义不变**：仅做文件名/版本标识与相关引用适配，不要顺手
   改业务逻辑或 hunk 位置（行号漂移由 `patch_fix` 流程处理）。若上游行为/API 变更确实
   需要新增或调整适配语义（例如 `autotuner.py` 的错误类型变化），在 conflict/fix 模式
   按第 4 节把适配写入对应 patch（dev-only 行为写入 dev patch），不要直接改社区源码。

---

## 4. 社区基线只读与 patch 编辑/验证（含 dev patch）

> 本节适用于 conflict / fix / setup_sync / patch_fix / adapt 所有模式，是提交前的
> 强制门禁；详细约束见 [07-sync-code-constraints.md](./07-sync-code-constraints.md) §1。

### 4.1 社区文件是只读基线

- `python/triton/` 下除 Ascend-owned 的 `python/triton/extension/`、
  `python/triton/runtime/code_cache.py`、`python/triton/runtime/libentry.py` 外，
  其余全部是社区上游基线文件；`lib/`、`include/`、`bin/`、`python/src/`、
  `python/build_helpers.py`、`CMakeLists.txt` 等上游路径同理。
- **典型文件 `python/triton/runtime/autotuner.py` 必须与上游基线逐字一致**：绝不能在
  worktree 中直接编辑它或把它直接提交；即使它在 `patch_touched_parent` 中也不行。
  它的 dev 适配（如移除 `PTXASError`、改用 `MLIRCompilationError`）只存在于
  `third_party/ascend/patch/triton-ascend-dev-<ver>.patch`（如
  `triton-ascend-dev-3.9.0.patch`）；一般适配写主 patch
  `triton-ascend-<ver>.patch` / `triton-ascend-main.patch`。
- 原因：`setup_patch.py` 构建时先 `checkout_file`（从 HEAD/index 恢复目标文件）再
  `git apply`。HEAD 里社区文件一旦被改脏，`checkout_file` 恢复出脏内容，`git apply`
  必然失败。因此不得留下任何社区文件直接源码 diff；冲突时社区文件逐字接受上游/
  incoming 版本（如 `git show MERGE_HEAD:<path> > <path>`）。
- build 后工作区里可能看到社区文件带着 patch 应用的 hunk —— 这是构建时 patch 内容，
  不是基线，也不是修改源码的许可。基线以已提交树为准（先确认
  `git diff <UPSTREAM_REF> HEAD -- <path>` 为空，再用 `git show HEAD:<path>`）。

### 4.2 以新基线编辑 patch（不碰源码）

1. 确认 HEAD 基线干净：
   ```bash
   git -C <ascend_path> diff <UPSTREAM_REF> HEAD -- <path>
   ```
   `<UPSTREAM_REF>`：冲突未提交时用 `MERGE_HEAD`；merge 提交后可用 `HEAD^2`（本步
   合并进来的上游/TA-main 基线）；也可用本步实际的 incoming commit。输出必须为空；
   若 HEAD 已有越界改动，先把社区文件恢复为上游基线并提交恢复，再迁移适配到 patch。
2. 在临时目录构造修改后的文件并生成该文件 section：
   ```bash
   tmp=$(mktemp -d)
   mkdir -p "$tmp/a/$(dirname <path>)" "$tmp/b/$(dirname <path>)"
   git -C <ascend_path> show HEAD:<path> > "$tmp/a/<path>"
   cp "$tmp/a/<path>" "$tmp/b/<path>"
   # 编辑 "$tmp/b/<path>"，加入所需适配
   diff -u --label a/<path> --label b/<path> \
       "$tmp/a/<path>" "$tmp/b/<path>"
   ```
3. 仅替换目标 patch 中该文件的 section，保持其他文件 section 不变，精确维护 hunk 头
   （`@@ -old,count +new,count @@`）、上下文行与行数；不要从 dirty worktree 生成
   patch。`triton-ascend-dev-<ver>.patch` 中 `autotuner.py` 等 hunk 必须针对新基线
   重新生成，而不是改 `autotuner.py` 源文件。

### 4.3 干净基线 `git apply --check` 验证

不要直接在 build 后（已应用 patch）的 worktree 上运行 `git apply --check`，否则会拿到
误导性失败。用 `git show HEAD:<path>` 构造临时干净基线副本（不要用 build 后工作区）：

```bash
base=$(mktemp -d)
for p in <patch 中触碰的全部路径>; do
  mkdir -p "$base/$(dirname "$p")"
  git -C <ascend_path> show HEAD:"$p" > "$base/$p" 2>/dev/null || true
done
(cd "$base" && git apply --check /abs/path/to/<patch>.patch)
rm -rf "$base"
```

- 对全部受管源码 patch（`triton-ascend-*.patch`、dev patch、
  `npuir_adapter_to_llvm_<N>.patch`）逐一验证；全部通过后才允许提交。
- `<path>` 可从 patch 的 diff 头提取；HEAD 中不存在的新文件保持缺失即可（新文件 hunk
  由 `git apply` 创建）。
- 若 patch 含 rename/delete 等复杂头，确保临时副本包含其源文件。

### 4.4 每次同步/步骤提交前的越界清零门禁

```bash
git -C <ascend_path> diff <UPSTREAM_REF> HEAD -- python/
git -C <ascend_path> status --porcelain -- python/
```

- 冲突未提交时改为对 `MERGE_HEAD`（或已解析的基线树）比较，确认社区文件无越界差异。
- `python/` 下允许的 Ascend-owned 例外仅：`python/triton/extension/`、
  `python/triton/runtime/code_cache.py`、`python/triton/runtime/libentry.py`；
  `setup.py` 按自身规则处理（只读社区构建入口：仅保留上游内容 + 两个既有 Ascend
  hook 调用，fix/conflict 禁止修改，不得添加 Ascend 逻辑；setup/build 行为改动走
  `third_party/ascend/build/setup_patch.py` monkey patch；setup_sync 仅可最小重锚
  hook 行）。其余任何路径（尤其 `python/triton/runtime/autotuner.py`、
  `python/build_helpers.py`、`python/triton/experimental/gsan/src/GSan.h` 等社区
  文件）都是越界文件，必须清零。
- 对每个越界社区文件：恢复为上游基线 → 将所需适配迁移进正确 patch（按新基线重新
  生成 hunk）→ 重跑 4.2/4.3 的 `git apply --check` 验证 → 把源码恢复与 patch 修改都
  写入 `modified_files.txt` / `commit_files.txt`。
- 越界文件未清零或任一受管 patch 在干净基线上 `git apply --check` 失败时**禁止提交**；
  在 `review.md` / `step_summary.md` 记录门禁与验证结果。

---

## 5. 提交与自检

- 在 `modified_files.txt` / `commit_files.txt` 中同时列出旧路径（删除）和新路径
  （新增）；工作流会自动 stage `third_party/ascend/patch/` 下受管的源码 patch
  文件（含重命名/新增/删除）。
- 提交前自检：
  - `git status` 显示旧文件删除、新文件存在（或 rename）；
  - `git grep <旧文件名>` 无残留引用；
  - `git grep "LLVM_MAJOR_VERSION_<old>"` 无应更新而未更新的当前版本宏/引用；
  - 非 AscendNPU-IR 目录（costmodel、TritonAscend 方言、Ascend Pass 及其
    CMakeLists/`.td`）没有新增 `LLVM_MAJOR_VERSION_<N>_COMPATIBLE` /
    `__LLVM_MAJOR_VERSION_<N>_COMPATIBLE__` 宏或 TableGen feature flags；
  - `setup_patch.py` 中的 patch 路径与 `-DLLVM_MAJOR_VERSION_<N>_COMPATIBLE=ON`
    与当前 LLVM 大版本一致；
  - `triton-ascend-<ver>.patch` / `triton-ascend-main.patch` 命名与当前 Triton
    版本策略一致；
  - 全部受管源码 patch（含 dev patch / npuir patch）已按新基线重新生成，并在干净
    HEAD 基线副本上通过 `git apply --check`（行号漂移由 patch_fix 处理后再提交）；
  - 越界门禁通过：`git diff <UPSTREAM_REF> HEAD -- python/` 中除
    `python/triton/extension/`、`python/triton/runtime/code_cache.py`、
    `python/triton/runtime/libentry.py` 外没有社区文件差异（尤其 `autotuner.py`
    必须与上游基线逐字一致）；
- 在 `step_summary.md` 的 `Ascend Backend Adaptation` 中记录版本适配点（旧名→新名、
  宏/option 版本更新、setup_patch.py 调整等），report 模式会带入 PR 描述。

---

## 6. ta_main 模式：合并 TA main 时把 patch 内容前向移植到目标分支统一 patch

> 适用模式：conflict / fix / setup_sync / adapt（`TA_MERGE_MODE=ta_main`）。
> 典型场景：目标工作分支已经升级到 Triton 3.9 / LLVM 24，并使用统一
> `triton-ascend-3.9.0.patch`；而 incoming 的 TA `main` 分支仍基于 3.6，
> 带有 `triton-ascend-3.6.0.patch` 的独立演进改动。合并 TA main 时，不能只解
> patch 文本冲突后保留/落到 `3.6.0.patch`，必须把 incoming patch 的有效内容
> 移植进目标分支的统一 patch（例如 `triton-ascend-3.9.0.patch`）。

### 6.1 先确认目标分支合并前的真实基线（命名/布局的唯一依据）

目标分支 **合并前** 的升级状态是 patch 命名和布局的权威来源，而不是合并后
worktree 里被 incoming 覆盖的版本号或旧 patch 名：

- 未提交的冲突 merge 中：目标分支 = `HEAD`，incoming TA main = `MERGE_HEAD`；
- merge 提交之后：目标分支 = `HEAD^1`，incoming TA main = `HEAD^2`；
- 读取目标分支的版本与 patch 列表：
  ```bash
  git -C <ascend_path> show <target>:python/triton/__init__.py | grep __version__
  git -C <ascend_path> ls-tree --name-only <target>:third_party/ascend/patch 2>/dev/null \
    || git -C <ascend_path> ls-tree --name-only <target> third_party/ascend/patch/
  git -C <ascend_path> show <target>:third_party/ascend/build/setup_patch.py \
    | grep -n "triton-ascend-\|npuir_adapter"
  ```
- 示例：目标分支统一使用 `triton-ascend-3.9.0.patch`（`setup_patch.py` 只应用它 /
  其配套 patch），则本次合并后仍保持这个统一 3.9.0 patch，不能改回 3.6.0，也不能
  把旧 `triton-ascend-3.6.0.patch` 留在生效位置。
- 工作流在 ta_main 模式下会把合并前目标分支版本/patch 列表注入 prompt：
  `base_triton_version` / `base_triton_patch_files` / `base_triton_patch_target`；
  仍应以仓库 `git show` 结果为准核对。

### 6.2 提取 incoming TA main 的 patch 增量（不是整份覆盖）

1. 列出 incoming 的 patch 文件：
   ```bash
   git -C <ascend_path> ls-tree --name-only <incoming> third_party/ascend/patch/
   ```
2. 与 merge-base 版本对比，找出 TA main 独立演进新增/修改的 hunk：
   ```bash
   base=$(git -C <ascend_path> merge-base <target> <incoming>)
   git -C <ascend_path> diff "$base" <incoming> -- third_party/ascend/patch/
   ```
   incoming patch（如 `triton-ascend-3.6.0.patch`）通常是 TA main 的累积 patch；
   不能整份覆盖到目标 `triton-ascend-3.9.0.patch`（会冲掉 3.9 专属 hunk 与版本
   适配）。按文件 section / hunk 粒度识别本次需要前向移植的语义变更（新功能、
   bugfix、适配）。
3. 如果 incoming patch 相对 merge-base 没有新增/修改（或全部已被目标 patch 覆盖），
   则不要重复写入；保留目标 unified patch 原样，并在 summary 说明已核对。

### 6.3 合并进目标 unified patch（按合并后新基线重新生成）

1. 社区文件是只读基线（见 §4）；对每个受影响的文件，从合并后 `HEAD` 取出干净基线：
   ```bash
   git -C <ascend_path> show HEAD:<path> > /tmp/base/<path>
   ```
2. 把 incoming patch 中该文件的目标变更移植到临时副本，按目标分支当前
   feature/API（3.9）与合并后代码调整上下文/语言差异，再用
   `diff -u --label a/<path> --label b/<path>` 生成新的 file section。
3. 在目标 unified patch（如 `triton-ascend-3.9.0.patch`）中：
   - 已有同文件 section：合并/更新该 section，保留目标分支 3.9 原有 hunk 与
     LLVM 版本适配，同时纳入 incoming 的新语义变更；
   - 新文件 section：追加；
   - 保持其他 section 不变，hunk 头/上下文/行数精确；
   - 目标分支若仍按布局保留独立 dev patch（如 `triton-ascend-dev-3.9.0.patch`），
     仅把 dev-only 变更放入 dev patch；目标分支若已统一为单个 3.9.0 patch（例如
     当前升级分支），则所有源码适配都放入该统一 patch，不新建旧版本 patch。

### 6.4 清理旧 patch 与 setup_patch 引用

- 若目标分支已统一为单个版本化 patch，删除 incoming 带进来的旧版本 patch
  （如 `triton-ascend-3.6.0.patch`；若该文件在目标分支历史上仍被保留且不参与构建，
  至少保证它不再被 `setup_patch.py` 引用，且不会覆盖统一 patch 的内容——按目标
  分支既有布局处理，优先清理冲突残留的旧版本副本）；
- 若 merge 让 `third_party/ascend/build/setup_patch.py` 或版本相关 wiring 回退到
  incoming 3.6 版本，恢复/适配目标分支升级后的 wiring，使其只引用/应用目标统一
  patch（如 `triton-ascend-3.9.0.patch`、目标 npuir/LLVM 版本对应的 patch）；
- `git grep "triton-ascend-3.6.0.patch"`（或实际旧名）确认 build 路径无残留引用；
- 不得把 incoming 3.6 patch 作为构建生效 patch 留在仓库中。

### 6.5 验证与记录

```bash
# 干净基线验证目标统一 patch（临时目录从 HEAD 构造，见 §4.3）
# 越界门禁
git -C <ascend_path> diff <incoming> HEAD -- python/
```

- 所有目标统一 patch（及目标仍使用的 dev/npuir patch）必须在干净 `HEAD` 副本上
  通过 `git apply --check`；
- 在 `step_summary.md` 的 `Ascend Backend Adaptation` 中记录：
  `incoming patch (3.6.0) <section/hunk> -> 目标统一 patch (3.9.0)`，以及清理的
  旧文件和 `setup_patch.py` wiring 调整；
- 如果某个 incoming hunk 因与 3.9 架构冲突无法直接移植，不要静默丢弃：在
  `Manual Adaptation Required` / PR `Open Items` 中记录待人工处理项。
