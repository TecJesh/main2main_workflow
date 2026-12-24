# Triton-Distributed 构建、测试与源码 Patch 指南

> 适用模式：conflict / fix / setup_sync / adapt。
> 触发：工作流开启 `TRITON_BUILD_TD=ON` 构建后，`Triton-Distributed-ascend` 的编译、
> CMake、Python 绑定或测试失败，或需要适配上游 Triton / LLVM 变化。

---

## 1. 模块位置与构建机制

`Triton-Distributed-ascend` 是作为第三方模块引入的独立 git 仓库：

- 检出路径：`third_party/ascend/Triton-distributed-ascend/`
- 上游仓库：`https://gitcode.com/Ascend/Triton-distributed-ascend.git`
- pin commit：由 `third_party/ascend/build/setup_patch.py` 中
  `_ensure_distributed_submodule()` 的 `commit_id` 决定（prompt 会注入当前检测到的
  pin；每次仍以仓库实际文件为准，不要凭旧文档猜测）。
- 工作流 `pipeline/build.py` 构建时设置 `TRITON_BUILD_TD=ON`（不要关闭它）。
  `TRITON_BUILD_TD=ON` 时：
  1. `setup.py` 顶部 `_ascend_prepare()` → `setup_patch.prepare()` →
     `_ensure_distributed_submodule()` 会在缺失时 clone 该模块、`git fetch` 并
     `git checkout <commit_id>` 到 pin commit，并校验 `rev-parse HEAD`。
  2. `third_party/ascend/CMakeLists.txt` 在 `if(TRITON_BUILD_TD)` 下加入
     TD 的 `include/TritonDistributed`、`lib`、`csrc`，并在
     `TRITON_BUILD_PYTHON_MODULE` 时构建 `TritonDistributed` 插件
     （`python/src/triton_distributed.cc`、`ascend_passes.cc`、`ir.cc`）。
  3. `setup_patch.py` 的 `get_package_dirs` / `get_packages` / `add_links` /
     `_build_setup_kwargs` 会打包 `triton_dist` Python 包。
  4. `third_party/ascend/backend/compiler.py` 在 `from triton._C.libtriton import
     distributed` 成功时加载 distributed dialect，并在 TTIR→Linalg 阶段调用
     `add_convert_triton_distributed_to_hivm(pm)`。

`setup.py` 本身是只读社区构建入口，仍然只保留上游内容 + 两个既有 Ascend hook
调用；**不要修改 setup.py**。所有 TD 构建开关、补丁应用、包打包等行为改动都写在
`third_party/ascend/build/setup_patch.py`（monkey-patch hook 层）。

构建失败时 AI 会在 `build.log` 中看到 TD 路径（如
`third_party/ascend/Triton-distributed-ascend/...`）或 `TritonDistributed` target 的
错误。

---

## 2. 源码 Patch 承载规则（强制）

**禁止直接编辑 `third_party/ascend/Triton-distributed-ascend/` 下的源码并把它当作
最终修复。** 原因：

- 该目录是独立嵌套 git 仓库/pin checkout，不属于父仓库跟踪内容；
- 每次构建 `setup_patch.py` 会 fetch/checkout pin；临时源码修改可能在下次构建被重置，
  或让后续 `git checkout`/`git apply` 失败；
- 直接改动无法通过父仓库提交保留（父仓库只提交 patch 文件与 `setup_patch.py`）。

所有对 TD 模块的修复必须以**源码 patch 文件**承载：

- 主 patch 文件：`third_party/ascend/patch/triton-distributed-ascend.patch`
  （若仓库中已有检测到的其他 `triton-distributed*.patch` /
  `triton_distributed*.patch`，沿用已有文件，不要新建重复文件）。
- patch 中的路径是**相对 TD 仓库根目录**的路径（例如
  `lib/Conversion/.../foo.cpp`、`include/TritonDistributed/...`、
  `CMakeLists.txt`、`python/src/ir.cc`），**不要**带
  `third_party/ascend/Triton-distributed-ascend/` 前缀。
- patch 必须针对 pin commit 的干净基线生成并可通过 `git apply --check`。
- `third_party/ascend/build/setup_patch.py` 必须在 `_ensure_distributed_submodule()`
  完成 clone/fetch/checkout pin 之后恢复并应用该 patch；若当前分支还没有这段逻辑，
  在 `setup_patch.py` 中补一个与 `_apply_npuir_patch()` 类似的最小 helper（见 §3）。
  不要再用/扩写 `_TD_SOURCE_REWRITES`、`_patch_distributed_sources()` 这类内联字符串
  rewrite 表；源码 patch 文件才是唯一事实来源。

### 2.1 修改 patch 文件的方法（不直接改 TD 源码）

1. 确认 TD 当前 HEAD 是 pin commit，且以 HEAD 为干净基线：
   ```bash
   TD=third_party/ascend/Triton-distributed-ascend
   git -C "$TD" rev-parse HEAD       # 应等于 setup_patch.py 的 commit_id
   git -C "$TD" show HEAD:<path>      # 读取干净基线文件
   ```
   注意：构建后 TD 工作区可能带有 setup_patch 上一次应用的 patch 内容；不要从 dirty
   worktree 取基线，也不要把构建残留当作源码修改。
2. 在临时目录编辑目标文件并生成该文件 section（路径相对 TD 根）：
   ```bash
   tmp=$(mktemp -d)
   mkdir -p "$tmp/a/$(dirname <path>)" "$tmp/b/$(dirname <path>)"
   git -C "$TD" show HEAD:<path> > "$tmp/a/<path>"
   cp "$tmp/a/<path>" "$tmp/b/<path>"
   # 编辑 "$tmp/b/<path>" 加入适配
   diff -u --label a/<path> --label b/<path> "$tmp/a/<path>" "$tmp/b/<path>"
   ```
3. 将该 section 写入/替换 `third_party/ascend/patch/triton-distributed-ascend.patch`
   中对应文件的 section；保留其他文件 section 不变，精确维护 hunk 头、上下文行与
   行数。新增文件使用 `--- /dev/null` / `+++ b/<path>` 形式。
4. 在干净基线副本上验证 `git apply --check`（不要只对 dirty TD worktree 检查）：
   ```bash
   base=$(mktemp -d)
   for p in <patch 中触碰的全部相对 TD 路径>; do
     mkdir -p "$base/$(dirname "$p")"
     git -C "$TD" show HEAD:"$p" > "$base/$p" 2>/dev/null || true
   done
   (cd "$base" && git apply --check /abs/path/to/third_party/ascend/patch/triton-distributed-ascend.patch)
   rm -rf "$base"
   ```
5. 在 `modified_files.txt` / `commit_files.txt` 中列出：
   - `third_party/ascend/patch/triton-distributed-ascend.patch`
   - 如修改了应用逻辑：`third_party/ascend/build/setup_patch.py`
   **不要列出** `third_party/ascend/Triton-distributed-ascend/...` 下的文件；工作流
   fix 校验会拒绝直接编辑 TD 源码路径，且 TD 目录内容不属于父仓库提交。

---

## 3. setup_patch.py 应用 patch 的要求

在 `third_party/ascend/build/setup_patch.py` 的
`_ensure_distributed_submodule()` 中（checkout pin 并校验 HEAD 后）实现：

1. 如果 `third_party/ascend/patch/triton-distributed-ascend.patch` 不存在，直接跳过
   （向后兼容旧分支/无 TD patch 场景）。
2. 应用前恢复 TD 中该 patch 触碰的 tracked 文件到 pinned HEAD（用
   `checkout_file(files, cwd=td_dir)` 或等价 `git -C td checkout HEAD -- ...`），并
   清理上次 patch 新建的 untracked 文件，确保重复构建幂等。
3. 在 TD 仓库目录内执行 `git apply <绝对/正确相对路径 patch>`；应用失败应抛错
   （让 build.log 给出明确错误，而不是静默忽略）。
4. 下次构建 fetch/checkout 前也要先恢复这些文件，避免 dirty TD worktree 阻止
   `git checkout <pin>`。

参考骨架（按仓库实际 py 风格调整；不要改 setup.py）：

```python
def _apply_distributed_patch():
    patch_path = (_REPO_ROOT / "third_party" / "ascend" / "patch"
                  / "triton-distributed-ascend.patch")
    td_dir = _REPO_ROOT / "third_party" / "ascend" / "Triton-distributed-ascend"
    if not patch_path.is_file() or not td_dir.is_dir():
        return
    files = _get_patch_files(patch_path)
    if not files:
        return
    tracked = subprocess.run(
        ["git", "ls-files", "--", *files],
        cwd=td_dir, stdout=subprocess.PIPE, text=True,
    ).stdout.splitlines()
    if tracked:
        checkout_file(tracked, cwd=td_dir)
    for f in files:
        if f not in tracked and (td_dir / f).exists():
            (td_dir / f).unlink()
    subprocess.check_call(["git", "apply", str(patch_path)], cwd=td_dir)
```

并在 `_ensure_distributed_submodule()` 末尾调用 `_apply_distributed_patch()`；若 pin
切换时前一次 patch 留下 dirty 文件，在 `git checkout commit_id` 前先恢复。

---

## 4. 常见 TD 构建失败与修复方向

上游同步导致 TD 编译失败的典型原因（都可放进
`triton-distributed-ascend.patch`）：

- 头文件重命名/移动（历史例子：`"triton/Tools/Sys/GetEnv.hpp"` →
  `"triton/Tools/Sys/GetEnv.h"`）；
- LLVM/MLIR API 变化：新增 `useStrictPropertiesInAssemblyFormat = 0`、新增/调整
  `mlir/Dialect/...` include、TableGen 语法/选项变化（如 mlir-doc target 需要
  `-dialect=distributed` / `-dialect=simt`）；
- CMake 目标/依赖/include 路径变化（如 `add_triton_plugin`、`Target Link`、
  pybind11/nanobind 绑定接口变化）；
- 上游 Python/IR 接口变化导致 TD Python 插件或 `triton_dist` 侧调用失败。

修复原则：

- 只做兼容性适配，不要顺手重构 TD 业务逻辑或改变其测试期望；
- 不要在 TD 中回退上游 Triton/LLVM 变更；
- 现有 TD 适配如果以 `_TD_SOURCE_REWRITES` 等内联 rewrite 存在，优先迁移到
  `triton-distributed-ascend.patch`（符合源码 patch 承载要求）。

---

## 5. 测试要求（不改变原有测试用例行为）

- **不得因为开启 `TRITON_BUILD_TD=ON` 而修改、删除、弱化、新增跳过现有测试用例**：
  默认 `pytest_ut` 等既有测试目录的行为必须保持不变；不要给既有测试加
  skip/xfail 来掩盖 TD 构建或插件加载问题，也不要改写测试断言。
- 若 TD 插件启用后既有测试出现真实回归（例如 `compiler.py` 引入 distributed pass /
  dialect 导致编译结果变化），应修复 Ascend 后端/compiler.py 逻辑或 TD patch 的真实
  根因；只有确认属于上游前端行为变更时，才按 03 文档的 skip 规则处理。
- TD 自带 Ascend 测试位于
  `third_party/ascend/Triton-distributed-ascend/python/triton_dist/test/ascend/`
  （pytest markers `ci` / `dist`；`dist` 类用例经 `conftest.py` 启动多进程 HCCL
  测试，通常需要 2 个 NPU 设备与 CANN/shmem 环境）。需要运行时通过现有测试配置
  机制追加，例如：
  ```bash
  export TA_TEST_COMMANDS='[
    "pytest -q third_party/ascend/Triton-distributed-ascend/python/triton_dist/test/ascend -m ci"
  ]'
  ```
  也可用 `TA_TEST_DIR` / `TA_EXTRA_TEST_DIRS` 指定具体文件；`-m dist` 用例按设备/
  环境条件运行。
- 若修复涉及 TD 自带测试文件本身，同样通过 `triton-distributed-ascend.patch`
  承载，不要直接改 TD worktree；不要改默认测试行为来掩盖问题。

---

## 6. 自检清单

- [ ] 未关闭 `TRITON_BUILD_TD`，未修改 `setup.py`；构建/TD 行为改动在
      `third_party/ascend/build/setup_patch.py`。
- [ ] 没有直接编辑/提交 `third_party/ascend/Triton-distributed-ascend/` 源码；所有
      TD 源码改动在 `third_party/ascend/patch/triton-distributed-ascend.patch`
      （路径相对 TD 根目录）。
- [ ] `setup_patch.py` 在 checkout pin 后恢复并应用该 patch（幂等，重复构建不失败）。
- [ ] patch 已在 clean pin 基线副本上通过 `git apply --check`。
- [ ] `modified_files.txt` / `commit_files.txt` 包含 patch 文件（及 setup_patch.py），
      不含 TD 源码文件。
- [ ] 未改动既有测试用例行为/skip；TD 测试（若运行）失败按真实原因修复。
- [ ] `step_summary.md` 的 `Ascend Backend Adaptation` 记录了 TD 适配点与 patch
      文件。

相关文档：
- [07-sync-code-constraints.md](./07-sync-code-constraints.md)
- [08-patch-version-adaptation.md](./08-patch-version-adaptation.md)
- [adapt-guide.md](./adapt-guide.md)
