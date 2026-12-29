# Triton-Ascend 上游代码合并与冲突解决指导

## 概述

本文档记录了 Triton-Ascend 从 3.2.x（基于上游 `152ef2d`, LLVM 20）升级到 3.5.x（基于上游 `cfc0a9d`, LLVM 22）过程中，合并上游 Triton 代码的冲突解决方法和最佳实践。

升级涉及 2579 个提交，核心合并提交为 `6744f5ff3c`（merge release/3.5.x-upgrade into main）。

---

## 1. 升级总体策略

### 1.1 分阶段升级路径

升级采用渐进式合并策略，分为三个主要阶段：

```
Phase 1: 3.2.x → 3.3.x（过渡阶段）
  - 分支: release/3.3.x-upgrade
  - 合并上游 3.3.x 变更
  - 修复编译错误，适配 LLVM API 变更

Phase 2: 3.3.x → 3.4.x（中间阶段）
  - 分支: release/3.4.x
  - 合并上游 3.4.x 变更
  - 移除 3.4 中废弃的函数

Phase 3: 3.4.x → 3.5.x（最终阶段）
  - 分支: release/3.5.x-upgrade
  - 合并上游 3.5.x (cfc0a9d)
  - 合并 Triton-Ascend 主分支 (62eb951f)
  - 最终合并回 main: 6744f5ff3c
```

### 1.2 分支管理规范

- **release/3.5.x-upgrade**: 主升级分支，承接上游变更 + Ascend 适配
- **release/3.5.x-upgrade-candy-dev**: 开发者 candy 的适配分支
- **release/3.5.x-upgrade-jeshd-dev-***: 开发者 jeshd 的专项修复分支
- **main-merge-3.2.2-upgrade**: 3.2.2 版本维护者的合并分支

每个开发者在自己的 dev 分支上完成特定领域的适配工作，然后通过 MR 合并到 upgrade 主分支。

---

## 2. 冲突解决核心方法论

### 2.1 基本原则

在合并上游 Triton 代码时，遵循以下优先级：

1. **保留上游 Triton 的核心架构变更** — 不可回退
2. **适配 Ascend 后端到新架构** — 修改 Ascend 代码以适配新 API
3. **保留 Ascend 特有功能** — NPU 相关的编译流程、算子等
4. **回退上游不兼容的变更** — 仅在 Ascend 后端无法适配时使用 `git revert`
5. **社区文件只读基线** — `python/triton/` 除 `extension/`、`runtime/code_cache.py`、
   `runtime/libentry.py` 外的社区文件（典型如 `runtime/autotuner.py`），以及 `lib/`、
   `include/`、`bin/`、`python/src/`、`python/build_helpers.py`、`CMakeLists.txt`
   等上游路径，冲突时**逐字接受上游/incoming 版本**，不得直接保留 Ascend 改动作源码
   diff（即使文件在 `patch_touched_parent` 中）。所有适配写入
   `third_party/ascend/patch/*.patch`：dev-only 行为（如 `autotuner.py`）写
   `triton-ascend-dev-<ver>.patch`，一般适配写主 patch；按新基线重新生成并在干净
   基线副本上通过 `git apply --check`。HEAD 中社区文件一旦改脏，`setup_patch.py`
   的 `checkout_file + git apply` 必然失败。

### 2.2 冲突分类与处理策略

| 冲突类型 | 处理策略 | 示例 |
|---------|---------|------|
| **Python 前端架构重构** | 保留上游新架构，适配 Ascend 后端钩子 | semantic.py 重构 |
| **C++ MLIR API 变更** | 全部采用新 API | `get<>()` → `cast<>()` |
| **编译流程变更** | 保留上游流程 + 插入 Ascend 特有步骤 | BC 字节码管线 |
| **算子定义变更** | 保留上游标准，适配 Ascend 转换器 | DotScale 属性重命名 |
| **构建系统** | 保留上游 CMake 结构 + Ascend 扩展 | LLVM 版本宏 |
| **测试用例** | 保留上游测试 + Ascend 特有测试 | pytest_ut 目录 |

---

## 3. 关键冲突案例详解

### 3.1 Python 前端架构重构（最大冲突）

#### 背景
上游 Triton 3.5.x 引入了 `TritonSemantic` 类，将 semantic.py 中所有函数重构为类方法，同时将 `_builder` 参数统一改为 `_semantic`。

#### 冲突范围
- `python/triton/language/semantic.py`：所有函数重构为 `TritonSemantic` 类方法
- `python/triton/language/core.py`：引入 `base_value`、`base_type`、`JITCallable` 等新类型
- `python/triton/compiler/code_generator.py`：IR 类型系统重构
- 所有 Ascend 扩展代码中引用 `_builder` 的地方

#### 解决方案

**Step 1**: 全局替换 `_builder` → `_semantic` 参数
```python
# 旧代码（3.2.x）
def program_id(axis: int, builder: ir.builder) -> tl.tensor:
    return tl.tensor(builder.create_get_program_id(axis), tl.int32)

# 新代码（3.5.x）
class TritonSemantic(Generic[TensorTy]):
    builder: ir.builder

    def __init__(self, builder):
        self.builder = builder

    def program_id(self, axis: int) -> TensorTy:
        return self.tensor(self.builder.create_get_program_id(axis), tl.int32)
```

**Step 2**: 适配 Ascend 扩展中的调用
```python
# Ascend 扩展代码需要同步更新参数名
# 涉及文件:
#   - python/triton/extension/buffer/language/core.py
#   - python/triton/language/extra/cann/extension/core.py
#   - third_party/ascend/backend/compiler.py
```

**Step 3**: 适配新的 IR 类型系统
```python
# 3.2.x: _value
isinstance(o, _value)

# 3.5.x: base_value
isinstance(o, base_value)

# 3.2.x: constexpr
isinstance(o, constexpr)

# 3.5.x: constexpr + dtype + JITCallable 都视为 constexpr
isinstance(o, (constexpr, language.core.dtype, JITCallable))
```

#### 关键提交
- `6744f5ff3c` — 主合并，引入 TritonSemantic
- `2c5aa74204` — 修复 custom op compile error: `_builder` → `_semantic`
- `2fa52eaa2e` — 修复 create_sync_block_set API
- `f735f8296c` — 修复 libdevice 中的 `_builder` → `_semantic`

### 3.2 字节码（Bytecode）编译管线引入

#### 背景
由于 TritonAscend（基于 LLVM 22）和 AscendNPU-IR 使用不同版本的 LLVM，直接传递 MLIR 文本会导致 IR 兼容性问题。解决方案是在编译流程中引入 BC（Bytecode）作为中间格式。

#### 新增工具
- `bin/triton-mlir-opt.cpp`：将 MLIR 文本转为 BC 格式
- `bin/bishengir-opt`（已存在）：将 BC 转回 MLIR 文本

#### 编译流程变更
```
旧流程（3.2.x）:
  Linalg IR → LLIR → Binary (bishengir-compile 直接处理)

新流程（3.5.x, use_bytecode=True）:
  Linalg IR → MLIR Bytecode (triton-mlir-opt) → LLIR (bishengir-opt) → Binary (bishengir-compile)
```

#### 关键代码
```python
# third_party/ascend/backend/compiler.py
class NPUOptions:
    use_bytecode: bool = True  # 新选项，默认启用 BC 模式

def linalg_to_bc_by_triton_mlir_opt(linalg, metadata, opt):
    """Linalg IR → MLIR Bytecode"""
    subprocess.check_call([
        triton_mlir_opt_path,
        ttadapter_path,
        "--emit-bytecode",
        "-o", bc_path,
    ])
    return bc_data

def bc_to_linalg_by_bishengir_opt(bc_data, metadata, opt):
    """MLIR Bytecode → MLIR Text (LLIR)"""
    subprocess.check_call([
        bishengir_opt_path,
        bc_path,
        "-o", mlir_path,
    ])
    return linalg_text
```

#### 关键提交
- `f2cf3f2c5b` — 引入 triton-mlir-opt 和 BC 编译流程
- `6223b79851` — LLVM patch 支持 BC 格式
- `69387fab37` — 重命名 llvm_patch 目录

### 3.3 算子属性重命名（DotScale）

上游 Triton 3.5.x 将 `DotScaledOp` 的属性名从 `lhs/lhsScale/rhsScale/rhs` 改为 `a/aScale/bScale/b`。

```cpp
// 冲突代码修复
// 旧版本 (3.2.x):
Value lhs = adaptor.getLhs();
Value lhsScale = adaptor.getLhsScale();
Value rhsScale = adaptor.getRhsScale();
Value rhs = adaptor.getRhs();

// 新版本 (3.5.x):
Value lhs = adaptor.getA();
Value lhsScale = adaptor.getAScale();
Value rhsScale = adaptor.getBScale();
Value rhs = adaptor.getB();
```

#### 关键提交
- `7222a734c6` — DotScale 属性名适配

---

## 4. 合并冲突解决操作指南

### 4.1 标准合并流程

```bash
# 1. 准备工作分支
git checkout -b merge-upstream-3.x.x

# 2. 合并上游 Triton 的特定版本
git merge <upstream-triton-commit> --no-commit

# 3. 查看冲突文件
git diff --name-only --diff-filter=U

# 4. 分类处理冲突
# - third_party/ascend/**     → 可直接编辑，适配 Ascend 后端
# - python/triton/extension/、python/triton/runtime/code_cache.py、
#   python/triton/runtime/libentry.py → 可直接编辑
# - setup.py → 只读社区构建入口：保留上游内容 + 两个既有 Ascend hook 调用；
#   不添加任何 Ascend build/CMake/pybind11 逻辑（行为改动走 setup_patch.py monkey patch）
# - 社区上游文件（python/triton 其余文件如 runtime/autotuner.py、lib/、include/、
#   python/src/、python/build_helpers.py、CMakeLists.txt 等）
#   → 逐字接受上游/incoming 版本；适配写入 third_party/ascend/patch/*.patch
#     （dev-only 行为写 triton-ascend-dev-<ver>.patch），基于新基线生成，
#     在干净基线副本上 git apply --check 通过；不留下任何直接源码 diff

# 5. 提交前基线门禁（冲突未提交用 MERGE_HEAD；提交后对比 HEAD^2/incoming）
git diff MERGE_HEAD -- python/        # 越界社区文件必须为 0 行
# 对全部受管 patch 在干净基线副本上逐一 git apply --check

# 6. 解决冲突后，验证编译
python setup.py build

# 7. 验证提交
git commit -m "merge: upstream Triton <version>"
```

### 4.2 常见冲突模式速查

| 文件/目录 | 冲突原因 | 处理方式 | 责任人 |
|----------|---------|---------|--------|
| `python/triton/language/semantic.py` | 上游 API 重构 | 接受上游；Ascend 适配写入 TA source patch，勿直接改源文件 | Frontend |
| `python/triton/language/core.py` | 类型系统变更 | 接受上游；Ascend 适配写入 TA source patch | Frontend |
| `python/triton/compiler/code_generator.py` | IR 生成逻辑变更 | 接受上游；Ascend 适配写入 TA source patch | Compiler |
| `python/triton/` 其余社区文件（典型：`python/triton/runtime/autotuner.py`） | 上游行为 / API 变更 | **只读基线**：逐字接受上游；dev-only 适配写入 `triton-ascend-dev-<ver>.patch`，一般适配写主 patch，勿直接改源码 | Frontend |
| `python/triton/extension/*`、`python/triton/runtime/code_cache.py`、`python/triton/runtime/libentry.py` | Ascend 扩展 / 运行时缓存 / 入口 | 可直接编辑（上游路径直接编辑例外） | Frontend |
| `third_party/ascend/lib/TritonToLinalg/*` | MLIR API 变更 | 适配新 API | Backend |
| `third_party/ascend/lib/TritonToUnstructure/*` | MLIR API 变更 | 适配新 API | Backend |
| `third_party/ascend/backend/compiler.py` | 编译流程变更 | 保留 Ascend 流程 + 上游改进 | Compiler |
| `third_party/ascend/triton_ascend.cc` | IR 构建器参数变更 | 添加新的 static 参数 | Backend |
| `lib/`、`include/triton/` | 上游 C++/头文件接口变更 | 接受上游；Ascend 适配写入 TA source patch / `third_party/ascend/`，勿直接改 | Backend |
| `CMakeLists.txt` | 构建选项变更 | 接受上游；Ascend 扩展宏改动写入 TA source patch | Build |
| `setup.py` | 依赖版本更新 / 构建入口 | **只读**：保留上游内容 + 两个既有 Ascend hook 调用；fix/conflict 不改内容，所有 Ascend setup/构建行为走 `third_party/ascend/build/setup_patch.py` monkey patch；setup_sync 仅可在上游移动锚点时最小重锚 hook 行 | Build |
| `setup_ascend.py` | 旧分支的 Ascend 构建入口（当前分支已删除） | 当前分支无此文件；仅旧分支由 workflow 同步上游 setup.py 变更，保留 Ascend 特有逻辑 | Build |
| `cmake/llvm-hash.txt` | LLVM 版本号变更（旧格式） | **直接采用上游版本**（该文件由上游维护） | Build |
| `cmake/llvm-info.json` | LLVM 版本号变更（新格式，取 `llvm_hash` 字段） | **直接采用上游版本**（该文件由上游维护） | Build |

> 上游路径约束：除 `third_party/ascend/` 外，仅 `python/triton/extension/`、
> `python/triton/runtime/code_cache.py`、`python/triton/runtime/libentry.py`
> 允许直接修改；`setup.py` 也是只读社区构建入口（仅保留上游内容 + 两个既有 Ascend
> hook 调用，不得添加 Ascend 逻辑，行为改动通过 `setup_patch.py` monkey patch 实现）；
> 其余上游路径都是**只读上游基线**（`python/triton/` 其余
> 社区文件如 `runtime/autotuner.py`、`lib/`、`include/`、`bin/`、`python/src/`、
> `python/build_helpers.py`、`CMakeLists.txt` 等），冲突时逐字接受上游，不得留下直接
> 源码 diff。所需 Ascend 适配必须写入 `third_party/ascend/patch/` 下的 TA source patch
> （dev-only 行为写 `triton-ascend-dev-<ver>.patch`，一般适配写 `triton-ascend-<ver>.patch`
> / `triton-ascend-main.patch`；构建时由 `setup_patch.py` 应用）或在
> `third_party/ascend/` 实现。patch 基于新基线生成并在干净基线副本上通过
> `git apply --check`；每次同步提交前执行
> `git diff <UPSTREAM_REF> HEAD -- python/` 越界清零门禁（详见
> [07-sync-code-constraints.md](./07-sync-code-constraints.md) 与
> [08-patch-version-adaptation.md](./08-patch-version-adaptation.md) §4）。

### 4.3 setup.py 与 Ascend 构建钩子（当前分支）

当前分支的 `setup.py` 只在两处调用 Ascend 钩子：顶部的 `_ascend_prepare()` 和
`setup(...)` 之前的 `_ascend_activate()`。Ascend 特有的构建逻辑全部在
`third_party/ascend/build/`（主要是 `setup_patch.py` 的 `prepare` / `activate` /
`patch_module` / `_build_setup_kwargs` / CMakeBuild 覆盖）。

**`setup.py` 是只读社区构建入口（review lesson，PR #3954）**：fix/conflict 阶段
禁止修改 setup.py 内容；不要把 pybind11/nanobind import、`get_*_cmake_args` 方法、
CMake args、setup kwargs/packages/dependencies 等 Ascend 逻辑写进 setup.py；这些
改动必须通过 `third_party/ascend/build/setup_patch.py` 的 monkey patch 实现
（`prepare`/`activate`/`patch_module`、覆写/替换 `CMakeBuild` 或 setup globals）。
`setup.py` 只保留上游内容 + 两个既有 hook 调用；setup_sync 仅当上游移动 hook 锚点时
才允许最小重锚这两行调用（不得改动其他内容）。

上游 `setup.py` 变更后，workflow 的 `setup_sync` 步骤会让 AI 对照上游 diff 检查
该钩子层依赖的 setup.py 符号（`BackendInstaller`、`backends`、`CMakeBuild`、
`download_and_copy_dependencies`、`get_base_dir`、`check_env_flag`、
`get_triton_cache_path`、`is_offline_build`、`get_cmake_dir`、
`get_packages`/`get_package_dirs`/`get_entry_points`、`setup()` 关键字参数、
`python/build_helpers.py` 的 `get_llvm_package_info`/`Package`/`BuildHelperArgs`
等），必要时调整 `setup_patch.py` 钩子层；`setup.py` 本身只保留两个钩子调用和上游
内容。

### 4.4 使用 `git blame` 定位问题

当编译报错时，快速定位是上游还是 Ascend 引入的变更：

```bash
# 找出报错行的最后修改者
git blame <file> -L <line>,<line>

# 对比两个版本的差异
git diff <upstream-3.2-ref> <upstream-3.5-ref> -- <file>

# 查看文件在两个分支上的历史
git log --oneline <upstream-3.2-ref>..<upstream-3.5-ref> -- <file>
```

### 4.5 `.github/workflows` 与 CI 文件冲突

`.github/` 下的文件（workflow YAML、issue/PR 模板、CODEOWNERS 等）不属于
`third_party/ascend/` 上游路径，也不是 Ascend 直接可编辑例外。冲突处理按
**该文件是否被 Ascend 侧实际使用**区分，而不是一律以上游为准：

- **上游自带、Ascend 未使用到的文件**：与上游保持一致——冲突时逐字接受
  upstream/incoming 版本（`git checkout --theirs -- <path>`）。此类冲突几乎
  总是 fork 历史中对该上游文件做了错误/多余修改（如删除某个上游 workflow、
  调整 runner 匹配、改 CI 缓存策略）导致的，冲突解决阶段借此修正回上游版本。
- **Ascend 特定使用到的修改**：保留 fork 侧版本（`git checkout --ours -- <path>`）。
  判断依据是 fork 仓库当前的 CI 引用链——Ascend 自建 workflow（如
  `ascend-ci.yml`）通过 `uses:` 或触发器实际引用的上游 workflow、Ascend
  runner 匹配、以及 fork 有意保留/改写的 CI 行为，属于 fork 侧资产，冲突时
  以 Ascend 版本为准。

- **delete/modify 冲突**：同样按上述归属判断。Ascend 未使用到的上游文件被
  fork 删除后上游又修改：取 upstream 版本恢复（`git checkout --theirs -- <path>`
  后 `git add <path>`）——保留文件本身不会启用任何 fork 侧没有的 job，其是否
  生效由 fork 的 CI 引用链决定。Ascend 使用到的文件若 fork 删除、上游修改：
  保留 fork 删除结果，不恢复上游。
- 判断「Ascend 是否使用到」以 fork 仓库当前实际引用链为准（grep
  `.github/workflows/` 下各 workflow 的 `uses:` 与其他引用，以及 runner 匹配、
  触发条件），不要凭文件是否存在于上游基线判断，也无需 `git log` 考古 fork
  删除/修改该文件的提交意图。
- 例外：`sync-upstream.yml` / `protected-files-check.yml` 等 fork 自建的 workflow
  不在上游基线中、通常不会产生冲突；若 fork 自建 workflow 与上游同名产生真实
  合并冲突，按上面的归属规则处理（fork 自建且 Ascend 使用到 → 取 ours），并
  仍需遵守上游路径零侵入约束（改动写 patch 或 `third_party/ascend/`，不直接改）。

---

## 5. 注意事项与最佳实践

### 5.1 DO

1. **分阶段合并** — 不要一次性跳过大版本，3.2→3.3→3.4→3.5 逐步来
2. **为每个适配领域创建独立分支** — 编译修复、测试修复、LLVM 适配各一个分支
3. **提交信息使用中文说明适配原因** — 如 "fix: LLVM升级后 xx.get<Value> 被 cast<Value>(xx) 替代"
4. **先保证编译通过，再跑测试** — 大规模合并后先 `python setup.py build`
5. **保留上游的测试，Ascend 测试放在 `third_party/ascend/unittest/`**

### 5.2 DON'T

1. **不要直接 git merge 上游 main** — 上游 main 可能包含不稳定的 API
2. **不要删除上游的测试用例** — 用 `pytest.mark.skip` 标记暂时不支持的（reason 写真实报错/上游变更，保留用例待复用）
3. **不要直接修改上游路径** — 除 `third_party/ascend/`、`python/triton/extension/`、`python/triton/runtime/code_cache.py`、`python/triton/runtime/libentry.py` 外，不得直接改上游源码；`setup.py` 同样是只读社区构建入口（只保留上游内容 + 两个既有 Ascend hook 调用，行为改动通过 `setup_patch.py` monkey patch）；社区文件（含 `python/triton/runtime/autotuner.py`）是只读基线，适配写入对应 patch（dev-only 行为写 `triton-ascend-dev-<ver>.patch`），按新基线生成并确保干净基线 `git apply --check` 与 `git diff <UPSTREAM_REF> HEAD -- python/` 越界清零后才提交
4. **不要随意回退上游变更** — 仅在 Ascend 后端无法适配时使用 revert
5. **不要跟随上游删除前端 op 定义** — 上游删除 `.td` 中定义的 TritonOp、而 Ascend 后端仍依赖时，按 [06-deleted-frontend-op-strategy.md](./06-deleted-frontend-op-strategy.md) 处置（保留后端 + op 恢复进 TA source patch + skip 测试 + PR 记录待人工适配）
6. **不要跳过中间版本** — 3.2→3.5 直接跳会导致大量冲突难以定位

### 5.3 冲突预防

1. **定期同步上游** — 每周或每两周合并一次上游小变更
2. **保持 Ascend 代码的模块化** — 尽量将 Ascend 特有逻辑封装在独立文件中
3. **关注上游 Changelog** — 特别关注标记为 `[BC-breaking]` 的变更
4. **建立自动化合并测试** — 使用 workflow 自动检测编译错误
