# Patch 版本适配指南（LLVM / Triton 版本变更）

> 适用模式：conflict / fix / setup_sync / adapt。
> 触发：上游合并改变了 LLVM pin 或 Triton 版本，导致 `third_party/ascend/patch/`
> 下的 patch 文件名、版本宏、注释或 `setup_patch.py` 引用仍携带旧版本号。

工作流会在每次 AI 调用前把当前 worktree 的最新版本上下文注入 prompt（best-effort）：
LLVM pin、检测到的 LLVM 大版本、合并后的 Triton 版本、当前 npuir / triton-ascend
patch 文件名及建议目标名。**编辑前仍应以仓库文件为准重新核对**。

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
   改业务逻辑或 hunk 位置（行号漂移由 `patch_fix` 流程处理）。

---

## 4. 提交与自检

- 在 `modified_files.txt` / `commit_files.txt` 中同时列出旧路径（删除）和新路径
  （新增）；工作流会自动 stage `third_party/ascend/patch/` 下受管的源码 patch
  文件（含重命名/新增/删除）。
- 提交前自检：
  - `git status` 显示旧文件删除、新文件存在（或 rename）；
  - `git grep <旧文件名>` 无残留引用；
  - `git grep "LLVM_MAJOR_VERSION_<old>"` 无应更新而未更新的当前版本宏/引用；
  - `setup_patch.py` 中的 patch 路径与 `-DLLVM_MAJOR_VERSION_<N>_COMPATIBLE=ON`
    与当前 LLVM 大版本一致；
  - `triton-ascend-<ver>.patch` / `triton-ascend-main.patch` 命名与当前 Triton
    版本策略一致；
  - patch 内容仍能通过 `git apply --check`（若行号漂移由后续 patch_fix 处理）。
- 在 `step_summary.md` 的 `Ascend Backend Adaptation` 中记录版本适配点（旧名→新名、
  宏/option 版本更新、setup_patch.py 调整等），report 模式会带入 PR 描述。
