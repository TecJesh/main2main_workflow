# Triton-Ascend 单元测试用例报错定位与修复指导

## 概述

本文档记录了 Triton-Ascend 从 3.2.x 升级到 3.5.x 过程中，运行单元测试时遇到的各类用例报错的定位方法和修复策略。升级后，2090 个功能回归测试中 1983 个通过，107 个跳过。

---

## 1. 测试架构概览

### 1.1 测试目录结构

```
third_party/ascend/unittest/
├── pytest_ut/          # Python 功能回归测试（主要测试目录）
├── device_ut/          # 需要真机设备的测试
├── autotune_ut/        # 自动调优测试
└── Conversion/General/ # MLIR lit 测试（FileCheck 格式）
    ├── TritonToLinalg/
    ├── TritonToUnstructure/
    └── TritonAscendAllPass/
```

### 1.2 升级后测试结果

来自合并提交 `6744f5ff3c` 的测试报告：
```
All 2090 existing functional regression tests:
  1983 passed
  107 skipped
  197 warnings
  in 496.80s
```

---

## 2. 测试失败分类与诊断方法

### 2.1 失败类型分类

| 失败类型 | 典型错误信息 | 出现频率 | 诊断难度 |
|---------|-------------|---------|---------|
| **API 签名不匹配** | `TypeError: unexpected keyword argument` | ⭐⭐⭐⭐ | 低 |
| **Op 语义变更** | 输出值不正确/NaN | ⭐⭐⭐ | 中 |
| **LLVM/MLIR API 变更** | 编译错误，测试跳过 | ⭐⭐⭐ | 中 |
| **Pass 选项变更** | FileCheck 匹配失败 | ⭐⭐ | 低 |
| **IR 格式变更** | `hacc.target` 属性变化 | ⭐⭐ | 低 |
| **设备兼容性** | NPU 特定功能不支持 | ⭐⭐ | 中 |
| **测试用例膨胀** | CI 超时 | ⭐ | 低 |
| **重复测试代码** | 测试运行两次 | ⭐ | 低 |
| **负 memref offset / test_neg_index** | `expected offsets to be non-negative` | ⭐⭐ | 中 |
| **上游 Op 数据类型支持变更** | 某 dtype 不再被支持 / verifier 报错 | ⭐⭐ | 低 |
| **上游前端/运行时行为变更（API 移除 / dtype 契约 / 参数契约 / 运行时语义 / op 切换软实现）** | `AttributeError`/`TypeError`/`ValueError`/`CompilationError`/`TypeError: cannot pickle ...`（如 `tl.make_block_ptr` 被移除、`tl.histogram` 收紧为 32 位输入、`tl.cat` 改为 `join->trans->reshape` 软实现、`CompiledKernel._init_lock` RLock 不可 pickle 破坏 inductor 异步编译） | ⭐⭐⭐ | 低 |

### 2.2 标准诊断流程

```bash
# Step 1: 运行单个失败的测试
pytest third_party/ascend/unittest/pytest_ut/test_xxx.py::test_yyy -v

# Step 2: 根据错误类型定位
# TypeError / AttributeError → API 变更
# AssertionError (值不匹配) → Op 语义变更
# 编译错误 → LLVM/MLIR 变更
# FileCheck 失败 → Pass 选项或 Op 名称变更

# Step 3: 对比上游变更
git log --oneline <upstream-3.2>..<upstream-3.5> -- <相关文件>

# Step 4: 搜索已有修复
git log --oneline 577a2d2b..783789c --grep="fix.*test\|test.*fix" -- <测试文件>
```

---

## 3. 典型失败案例详解

> 说明：3.1–3.8 记录的是历史人工升级案例，仍适用于真实后端/API 适配参考；
> 在自动同步 workflow 中，若失败来自 Ascend UT 仍使用上游已移除的 op/参数/dtype，
> 优先按 3.9/3.10 精确 skip 并写明原因，不要写兼容性代码。历史案例中若需修改上游
> 路径（除 `third_party/ascend/`、`python/triton/extension/`、
> `python/triton/runtime/code_cache.py`、`python/triton/runtime/libentry.py`
> 外），改动必须写入 TA source patch，不能留下直接源码修改：`setup.py` 也是只读
> 社区构建入口（只保留上游内容 + 两个既有 Ascend hook 调用，不得添加 Ascend 逻辑；
> setup/build 行为改动通过 `third_party/ascend/build/setup_patch.py` monkey patch
> 实现）；社区文件（尤其 `python/triton/runtime/autotuner.py`）是只读基线，
> dev-only 适配写入 `triton-ascend-dev-<ver>.patch`；patch 基于新基线生成并在干净
> 基线副本上通过 `git apply --check`，提交前 `git diff <UPSTREAM_REF> HEAD -- python/`
> 越界清零（详见 07 §1 / 08 §4）。

### 3.1 案例 1: `tl.load` 缺少 `other` 参数导致掩码区域值不正确

**错误表现:**
```
AssertionError: Tensor values not close
# masked load 返回的元素值不正确（垃圾值/NaN）
```

**根因分析:**
上游 3.5.x 移除了 Ascend 自定义的 `care_padding` 参数（提交 `0de0db7b1d`），该参数原本会自动为 `tl.load` 的掩码区域填充 `0.0`。移除后，使用 `mask=` 但不指定 `other=` 的 `tl.load` 调用会导致被掩码区域的元素值未定义。

**定位步骤:**
1. 查看失败的测试用例，找到使用 `tl.load(mask=...)` 的位置
2. 确认该调用没有指定 `other` 参数
3. 搜索相关 API 变更：`git log --grep="care_padding\|other"`

**修复方案:**
在所有带 `mask` 的 `tl.load` 调用中显式添加 `other=0.0`：

```python
# 修复前
tmp = tl.load(cache_ptr1 + offset, mask=(index < limit))

# 修复后
tmp = tl.load(cache_ptr1 + offset, mask=(index < limit), other=0.0)
```

**相关提交:**
- `a0097de5d6` — `[Test](fix) Add explicit other=0.0 to masked load`

---

### 3.2 案例 2: Pass 选项 `force-simt-template` 废弃导致 MLIR 测试失败

**错误表现:**
```
error: 'force-simt-template' is not a valid option for pass 'triton-to-linalg'
# MLIR lit 测试中的 RUN 行解析失败
```

**根因分析:**
上游 3.5.x 将多个 Pass 的 `force-simt-template` (bool) 选项改为 `compile-mode` (string) 选项。旧测试文件的 RUN 行仍使用旧选项名。

**修复方案:**

**Step 1:** 添加向后兼容的 Pass 选项定义
```cpp
// Passes.td 中添加 deprecated alias
Option<"forceSimtTemplate", "force-simt-template",
    "bool", /*default*/"false",
    "Deprecated alias for compile-mode=simt_template">,
```

**Step 2:** 添加兼容解析函数
```cpp
// Utils.h
inline CompileMode resolveCompileMode(llvm::StringRef mode,
                                      bool forceSimtTemplate) {
  return forceSimtTemplate ? CompileMode::SimtTemplate : parseCompileMode(mode);
}
```

**Step 3:** 更新 MLIR 测试文件的 RUN 行
```
# 修复前:
// RUN: triton-opt '--triton-to-unstructure=force-simt-template=True' ...

# 修复后:
// RUN: triton-opt '--triton-to-unstructure=compile-mode=simt_template' ...
```

**Step 4:** 更新 CHECK 行以匹配新的 Op 名称
```
# 修复前:
// CHECK: ascend.indirect_load

# 修复后:
// CHECK: ascend.unstructured_load
```

**相关提交:**
- `ac95260552` — `fix: add compatible option for passes and update mlir test cases`

---

### 3.3 案例 3: 自定义算子回退到社区版本导致测试失败

**错误表现:**
```
TypeError: cdiv() got an unexpected keyword argument
# 或
AssertionError: cdiv output mismatch (divergent implementations)
```

**根因分析:**
Ascend 3.2.x 对某些 Triton 标准算子有自定义实现（如 `cdiv`, `reduce`, `fast_math`），但上游 3.5.x 对这些算子的接口和实现进行了重构。Ascend 的自定义实现与新接口不兼容。

**诊断方法:**
```bash
# 搜索所有 Ascend 自定义的算子回退
git log --oneline --grep="revert\|Revert\|rollback\|Rollback"
git log --oneline --grep="align with upstream\|align.*upstream"
```

**修复策略:**

| 算子 | 修复方式 | 相关提交 |
|-----|---------|---------|
| `cdiv` | 删除 Ascend 自定义实现，恢复上游版本 | `3883ffaef2` |
| `reduce` | 回退 `builtins.tuple` → `tuple` | `a391e744cd` |
| `fast_math` | 默认值回退到 `False` | `b39d167dad` |
| `gluon.cdiv` | 恢复 Gluon 的 `cdiv` 导入路径 | `3a821cf4f5` |

---

### 3.4 案例 4: NPUIR 更新导致部分测试不支持

**错误表现:**
```
# 各种运行时错误：编译失败、输出不匹配、断言失败
```

**根因分析:**
AscendNPU-IR 子模块更新到新版本（如 `0501294d` → `8c903bbf`），底层编译器（bishengir-compile）的输出格式或支持的 IR 模式发生变化，导致部分测试场景暂时不支持。

**修复方案:**
暂时跳过受影响的测试，并标记 TODO：

```python
@pytest.mark.skip(
    reason="not supported after the NPUIR is updated in April, and will be fixed later"
)
def test_affected_case():
    ...
```

**受影响的测试类别:**
- `test_compile_hint.py` — 编译提示功能
- `test_discrete_mask_loadstore.py` — 离散掩码加载/存储
- `test_dot.py` — 点积运算（特定数据类型组合）
- `test_parallel.py` — 并行执行

**后续跟进:**
1. 在 NPUIR 适配完成后取消 skip
2. 如果需要，调整测试参数使其兼容新的 NPUIR

**相关提交:**
- `b77d79bd97` — `ci(update):Skip some test cases not supported after the NPUIR is updated`

---

### 3.5 案例 5: TestCase 参数膨胀导致 CI 超时

**错误表现:**
```
CI job timeout (exceeded 30 minutes)
# 或显式的 out-of-memory 错误
```

**根因分析:**
某些测试的参数空间太大（多个 dtype × 多个 shape × 多个配置），导致编译或运行时间过长。

**修复方案:**
大幅度精简参数组合：

```python
# 修复前: 7 种 dtype × 5 种 shape × 4 种 block_size
dtypes = ['float32', 'float16', 'bfloat16', 'int32', 'int64', 'int16', 'int8']
shapes = [(2, 4), (4, 8), (8, 16), (16, 32), (32, 64)]

# 修复后: 2 种 dtype × 2 种 shape
dtypes = ['float32', 'int32']
shapes = [(4, 8), (16, 32)]
```

**精简原则:**
1. 保留最有代表性的 dtype（float32, int32）
2. 保留边界 shape（最小和最大）
3. 如果某个 shape 组合在 CI 中已验证过，可以删除

**相关提交:**
- `96a96db4c8` — `[UT](test) reduce test cases for tensor_descriptor`
- `1d21085a19` — `[UT](fix) remove large case in test_load/load_store`

---

### 3.6 案例 6: 测试辅助函数缺失

**错误表现:**
```
ImportError: cannot import name 'generate_numpy' from 'test_common'
ModuleNotFoundError: No module named 'test_common'
```

**根因分析:**
测试基础设施在升级过程中重组，某些目录缺少 `test_common.py` 辅助文件。

**修复方案:**
为缺失目录创建 `test_common.py`：
```python
# third_party/ascend/unittest/device_ut/test_common.py
import torch
import numpy as np

def generate_numpy(shape, dtype):
    """Generate test data for a given shape and dtype."""
    if 'float' in str(dtype):
        return np.random.randn(*shape).astype(str(dtype))
    elif 'int' in str(dtype):
        return np.random.randint(-10, 10, shape).astype(str(dtype))
    ...
```

**相关提交:**
- `b89098c461` — `[UT](fix) add test_common for device_ut`

---

### 3.7 案例 7: 重复测试代码

**错误表现:**
```
# 同一个测试逻辑在两个文件中运行
# tests/test_01_vector_add.py 和 tutorials/01-vector-add.py
```

**根因分析:**
Tutorial 文件中内嵌了测试代码，同时又存在独立的 `pytest_ut/test_0*_*.py` 测试文件，导致测试重复运行和维护负担。

**修复方案:**
将测试逻辑统一到 tutorial 文件中，删除独立的测试文件：

```python
# tutorials/01-vector-add.py
if __name__ == "__main__":
    def test_vector_add():
        # ...测试逻辑...
        torch.testing.assert_close(output, expected)

    test_vector_add()
```

**相关提交:**
- `a6ee6dbd09` — `[Tutorials](fix) Remove duplicate test code from UT`（删除 1889 行重复代码）

---

### 3.8 案例 8: 负 base offset 连续 load（`test_neg_index`）在 LLVM 3.7+ 失败

**错误表现:**
```text
error: expected offsets to be non-negative, but got -6
Pipeline failed while executing
  [`TritonToLinalg` on 'builtin.module', `Canonicalizer` on 'builtin.module']
```
或 `pytest_ut/test_neg_index.py` 编译/数值失败。

典型 kernel：
```python
tmp = tl.load(in_ptr + ((-NEG_INDEX) + offset), mask=(offset >= NEG_INDEX), other=0.0)
# NEG=6, BLOCK=12 → 有效 lane 读 in[0..5] 写到 out[6..11]
```

**根因分析（勿判成 “verifier 变严”）:**

1. 旧 `NegOffsetElim` 把负 Attribute 改成 `%c-6 : index`（仍是负常量）。
2. LLVM 3.7+ 新增 `ReinterpretCastOpConstantFolder`（[#163505](https://github.com/llvm/llvm-project/pull/163505)），在 `TritonToLinalg` 内嵌 Canonicalizer 里把 `%c-6` 折回 `staticOffsets=[-6]`。
3. `ViewLikeInterface` 一直拒绝负 **static** offset（3.6/3.7 规则相同）。3.6 能过是因为没有 ConstantFolder。

**正确修复（pointer rebase）:**

文件：`third_party/ascend/lib/TritonToLinalg/BlockPtrAnalysis.cpp`
函数：`BlockDataParser::rewriteAddPtr`（IntToPtr→`pointer_cast` 之后、`createCastOp` 之前）

```text
linear = Σ getConstantIntValue(offsets[i])   # 有动态维则跳过
if linear 存在 && linear < 0:
    指针前进 linear 个元素（一次，不是按维循环）
    所有 offsets = 0
    再 createCastOp → reinterpret_cast offset:[0]
```

地址前进：

| 分支 | 条件 | 做法 |
|---|---|---|
| A | source 已是 `hivm.pointer_cast` | `addrs[0] + linear * elemBytes`（i64） |
| B | 普通 memref（函数参） | `extract_aligned_pointer_as_index` → 字节加减 → `index_cast` → i64 |

然后：`hivm.hir.pointer_cast(%addr) : memref<?xT>`（动态 `?` 基址；定长 tile 由后续 `reinterpret_cast sizes` 给出）。

等价：`base + (i + S)`（`S<0`）≡ `(base advanced by S elems) + i`。
有加有减但 **总和 ≥ 0**：**不要改**。

**禁止的错误修复:**

```cpp
// ❌ maxsi 夹紧 —— 能过 verifier，但语义错（NEG=6 时 out[6]=in[6] 而非 in[0]）
retOffset = maxsi(constant(-6), constant(0));  // → 0

// ❌ 仅 Attribute → %c-N（NegOffsetElim）—— 3.7 ConstantFolder 再折回负 static

// ❌ 负 reinterpret_cast / subview offset —— 同样撞 verifier
```

| | maxsi 夹 0 | rebase |
|---|---|---|
| verifier | 过 | 过 |
| `out[6]`（NEG=6） | `in[6]`（错） | `in[0]`（对） |

**回归测试:**

- `pytest_ut/test_neg_index.py::test_neg_index_load`
- `test_mixed_static_index_load`：`(8,2)` 和负 / `(4,10)` 和不负
- lit：`Conversion/General/TritonToLinalg/test_load_with_neg_index.mlir`（函数参 / int_to_ptr / zero-offset）

数值参考：`out[index:] = in[:n - index]`。

---

### 3.9 案例 9: 上游 Op 数据类型支持变更（精确 skip 受影响的 dtype 用例）

**错误表现:**

上游合并后，Ascend 测试用例在某个 dtype 上编译失败、verifier 报错或类型检查失败，例如：

```text
error: unsupported dtype for <op>: <dtype>
TypeError / MLIR type error while building <op> for dtype=<dtype>
```

同一测试文件的其他 dtype 参数可能全部正常。

**根因分析:**

社区上游调整了某个 Op 支持的数据类型集合：原本支持的 dtype 被移除或收紧
（verifier / type inference / builder / Op 定义不再接受该 dtype），而
`third_party/ascend/unittest/` 里的测试仍使用这些 dtype，于是用例失败。
这属于上游有意的能力边界变化，不是 Ascend 后端实现 bug。

**正确处理策略: 只 skip 受影响的 dtype 用例并说明原因，不要写兼容性代码**

> 架构范围：dtype/type 契约收紧是**前端行为变更**，与 NPU 架构无关；受影响 dtype
> 在 A2/A3/950/A5 上都不受支持，必须**全平台无条件 skip**（不能只在 A3/非 950 上
> skipif/xfail；已有 `is_compile_on_910_95` 条件 marker 需移除/替换为无条件 skip）。
> 详见案例 3.11。

- **禁止**在 Ascend 后端或上游源码中写兼容性代码去“恢复/模拟/绕过”已移除的
  dtype（例如偷偷把不支持的 dtype cast 成其他类型、放宽上游类型检查、
  加回旧 dtype 分支、修改测试 helper 伪造支持等）。
- **不要删除测试用例，也不要因为单个 dtype 跳过整条测试函数**；其他仍受支持的
  dtype 必须继续执行。
- 在参数化中只给受影响的 dtype 参数加 skip（`pytest.param(..., marks=...)`
  是推荐写法）：

```python
@pytest.mark.parametrize("dtype", [
    "float16",
    "float32",
    pytest.param(
        "int64",
        marks=pytest.mark.skip(
            reason="upstream removed int64 support for <op> (<upstream "
                   "commit SHA/subject>) — Ascend UT dtype case skipped, "
                   "manual adaptation required"
        ),
    ),
])
def test_my_op(dtype):
    ...
```

- 如果测试体内部循环/遍历 dtype 列表，只跳过不支持的 dtype 并说明原因，
  或拆成参数化；不要跳过整个测试函数：

```python
for dtype in dtypes:
    if dtype in UNSUPPORTED_DTYPES:
        pytest.skip(
            reason="upstream removed <dtype> support for <op> "
                   "(<upstream commit>) — skipped pending adaptation"
        )
    ...
```

- skip reason 必须写明：op/API 名、不支持的 dtype、上游变更（commit SHA 或
  subject，已知时）、以及“上游移除/收紧了该 dtype 支持，待人工适配”。
- skip 标记只能加在 `third_party/ascend/unittest/` 下的测试文件中；保留原有
  装饰器以及受支持 dtype 的测试体和断言不变。
- 在 `{step_dir}/step_summary.md`（工作流中为当前步骤目录）的
  `Known Issues / Skipped Tests` 标题下记录每个被跳过的 dtype 用例：
  node id、文件路径、dtype、op、skip reason；report 模式会汇总进 PR 描述。
  若同一步还有 Ascend 后端适配，照常写入 `Ascend Backend Adaptation`。

**与真实 Ascend bug 的区分:**

如果上游仍然支持该 dtype，只是 Ascend 侧实现/编译有 bug，则按正常流程修复
Ascend 后端，不要 skip。只有确认上游有意移除/收紧该 dtype 支持时才使用本策略。

---

### 3.10 案例 10: 上游删除 Op / 参数变更导致测试报错（先 skip 受影响用例，不写兼容代码）

**错误表现:**

上游合并后，Ascend 测试用例仍调用已被删除/重命名/合并的 op，或仍使用已移除/
改名的参数/签名，导致测试报错，例如：

```text
TypeError: <api>() got an unexpected keyword argument '<removed_param>'
AttributeError: module 'triton.language' has no attribute '<removed_op>'
error: unknown op '<removed_op>' / invalid argument '<old_param>'
```

同一测试文件中未使用旧 op/旧参数的用例可能全部正常。

**根因分析:**

社区上游重构了 op 或 API：删除/重命名/合并了某个 op，或修改了 op/API 的参数
（移除/重命名关键词参数、修改签名/属性）。Ascend 测试用例（pytest UT / lit
测试）仍按旧接口调用，因而失败。这类失败是上游接口变化导致测试用例过期，不应
通过写兼容性代码让旧调用继续“看起来能用”。

> 注：本文档 3.1/3.2/3.3 记录的是历史人工适配做法；在自动同步 workflow 中，只要
> 失败发生在 `third_party/ascend/unittest/` 且根因是上游删除 op / 参数变更，
> 应**先 skip 受影响的测试用例并写明原因**，不要添加兼容 alias/重载/默认值垫片。
> 真实后端/API 适配仍可参考上述历史案例。

**正确处理策略: 先 skip 受影响的测试用例，不要写兼容性代码**

> 架构范围：上游删除/重命名 op 或修改参数是**前端行为变更**，与 NPU 架构无关；
> 受影响用例在 A2/A3/950/A5 上都会失败，必须**全平台无条件 skip**（不能只在 A3/
> 非 950 上 skipif/xfail；已有架构限定 marker 需移除/替换为无条件 skip）。详见
> 案例 3.11。

- **禁止**在 Ascend 后端、上游源码或测试 helper 中写兼容性代码来保留旧 op 名或
  旧参数：例如添加旧名称 alias Op、兼容重载/默认参数垫片、`try/except TypeError`
  忽略参数、放宽 parser/verifier 接受旧格式等。
- **不要删除测试用例**；只跳过受影响的用例/参数，其他正常用例保持执行：

```python
# 整个测试函数都使用被删除的 op 或旧参数：跳过该测试函数
@pytest.mark.skip(
    reason="upstream removed/renamed <op> or parameter <param> "
           "(<upstream commit/SHA>) — Ascend UT case skipped, "
           "manual adaptation required"
)
def test_old_api_case():
    ...
```

```python
# 只有部分参数化用例触发：只跳过受影响的参数
@pytest.mark.parametrize("mode", [
    "new_mode",
    pytest.param(
        "removed_mode",
        marks=pytest.mark.skip(
            reason="upstream removed parameter/value <param> for <op> "
                   "(<upstream commit/SHA>) — Ascend UT case skipped "
                   "pending manual adaptation"
        ),
    ),
])
def test_my_op(mode):
    ...
```

- 测试体内部循环/遍历 op 或参数列表时，用 `pytest.skip(...)` 只跳过受影响的
  条目，不跳过整条测试。
- skip reason 必须写明：被删除/改名的 op，或变更的参数名/旧调用方式、上游变更
  （commit SHA 或 subject，已知时）、以及“上游移除/变更该接口，待人工适配”。
- skip 标记只能加在 `third_party/ascend/unittest/` 下的测试文件；保留原有装饰器
  以及未受影响用例的测试体和断言。
- 在 `step_summary.md` 的 `Known Issues / Skipped Tests` 标题下记录每个被跳过
  用例：node id、文件路径、涉及的 op/参数、skip reason；report 模式会汇总进
  PR 描述。若同一步还有 Ascend 后端代码适配，照常写入
  `Ascend Backend Adaptation`。

**与其他策略的关系:**

- 若上游删除的是前端 `.td` 中的 TritonOp，且 **Ascend 后端仍在引用、构建失败**：
  仍按 [06-deleted-frontend-op-strategy.md](./06-deleted-frontend-op-strategy.md)
  保留后端 + 恢复 op 到 TA source patch；受影响的测试用例按本节格式 skip 并写明
  原因。
- 若上游 API/签名变更导致 **Ascend 后端编译错误**：后端调用处按正常策略适配
  （见 [04-ir-compatibility-and-backend-adaptation.md](./04-ir-compatibility-and-backend-adaptation.md)
  §7）；本节只覆盖仍使用旧 op/旧参数的 Ascend UT 用例。
- 本策略不适用于 `ir_generate_patch` / `ir_patch_fix` 模式（这些模式的目标是
  生成 LLVM 侧向后兼容 IR patch）。
- 若上游仍保留该 op/参数，只是 Ascend 侧实现有 bug，则正常修复，不要 skip。

---

### 3.11 案例 11: 上游前端/运行时行为变更（API 移除 / dtype 契约 / 运行时语义）→ 写明原因全平台无条件 skip，后续正向适配

**错误表现:**

上游合并后，Ascend UT 用例因前端 API 被移除、dtype/type 契约收紧、参数/调用契约
变化或运行时行为变化而失败，典型如：

```text
FAILED .../test_histogram.py::test_histogram_uint[uint64-1-2-2048] -
  triton.compiler.errors.CompilationError ... (tl.histogram 只接受 32 位整数)
FAILED .../test_load_strided.py::test_block_ptr_boundary_load[...] -
  triton.compiler.errors.CompilationError ... (tl.make_block_ptr 已被移除)
TypeError: cannot pickle '_thread.RLock' object
  (CompiledKernel._init_lock 不可 pickle，torch._inductor 异步编译池失败)
```

**根因分析:**

社区上游改变了**前端行为/契约**：

- 移除前端 Python API（如 `tl.make_block_ptr` 在 `9debefe441` 被移除，改用 tensor
  descriptor API）；
- 收紧 op 的 dtype/type 契约（如 `tl.histogram` 在 `d59ee53cf4` / #10891 后强制
  32 位整数输入，`uint64`/`int64` 不再支持；上游取消 bf16 类型提升导致 cumprod
  bf16 失败）；
- 移除/重命名参数或改变调用契约，使旧测试调用失效；
- 运行时/前端语义变化（如 `CompiledKernel._init_lock` 使用 `threading.RLock`
  （triton#13087）不可 pickle，导致 `torch._inductor` 异步编译池路径报
  `TypeError: cannot pickle '_thread.RLock' object`）。

这类失败与 Ascend NPU 型号无关：**前端在所有平台（A2、A3、910/950/A5）上都不再
接受或提供该旧 API/dtype/参数**，不是只在 A3 或某个平台上才失败。若旧 AI 只在
A3 上加 skip/xfail（例如 `skipif(not is_compile_on_910_95(...))` 或
`a3_known_boundary_load_issue = pytest.mark.xfail(not is_compile_on_910_95(...))`），
A3 上被跳过、950/A5 上仍会执行并报错。

**正确处理策略: 跟随上游，全平台无条件 skip 受影响的用例/参数，不写兼容代码**

- **禁止**在 Ascend 后端、patch、上游源码或测试 helper 中写兼容代码（alias、
  wrapper、重载、默认值垫片、放宽前端检查、dtype fallback 等）来保留已移除的
  API/dtype/参数。
- **只跳过受影响的用例/参数，并在所有 Ascend 平台无条件生效**：
  - 整个测试函数使用被移除 API/参数 → 给函数加
    `@pytest.mark.skip(reason="...")`；
  - 只有部分参数化用例触发（如 histogram 只移除 `uint64` 参数）→ 只给该
    `pytest.param` 加 `marks=pytest.mark.skip(...)`，保留仍受支持的
    `int32`/`uint32` 用例；
  - 测试体内部循环时只跳过受影响的条目，不要跳过整条测试。
- **禁止生硬改用例或用无关 workaround 让它变绿（review lesson，PR #3954）**：
  - **不要**把 Triton 用例改写成依赖 `torch._inductor` / `torch.compile` /
    inductor config 等无关路径（Triton pytest 用例不应依赖 inductor）。PR #3954 中
    `test_specialization_cache_npu.py` 因上游 `CompiledKernel._init_lock` 不可
    pickle 失败，AI 给测试加 `torch._inductor.config.patch(compile_threads=1)` 规避，
    被检视指出“为什么改用例、而且还用到 inductor”；正确处理是回退该测试改动、写明
    原因 skip（或记遗留项），后续再做正向适配（如上游 `869e2b288d` 的
    `__getstate__/__setstate__` 或 Ascend 侧正确修复）。
  - **不要**静默删除/裁剪参数化中的失败 dtype/参数：如 `test_cumprod.py` 直接把
    `bfloat16` 从 `support_dtypes` 列表排除、`test_histogram.py` 直接删除 `int64`
    参数，检视要求说明原因或记遗留项。应保留参数并用
    `pytest.param(..., marks=pytest.mark.skip(reason=...))` 显式全平台 skip，或至少
    在 `Known Issues / Skipped Tests` 记录根因与后续正向适配方向。
  - **不要**注释断言/测试体、删除测试函数或削弱测试意图来换取 pass。
  - 正确顺序：保留原测试意图和主体 → 受影响用例/参数显式、全平台无条件 skip 并写明
    真实原因（上游变更 + 根因 + “forward adaptation required”）→ 在
    `Known Issues / Skipped Tests` 记录后续正向适配项；若能在允许的 Ascend 后端/
    runtime 路径内做保持测试意图的正向修复，则正常实现；否则明确记遗留项，不能靠
    改写测试绕过去。
- **禁止架构限定的 skip/xfail 掩盖前端行为变更**：
  - 不要用 `skipif(...is_compile_on_910_95...)`、A3/非 950 条件或
    `xfail(not is_compile_on_910_95(...))` / `strict=False` 作为本类变更的修复；
  - `xfail` 不能替代 `skip`：非 strict xfail 可能在某个架构上 xpass、在另一个架构
    上失败；
  - 若测试原本已有架构限定的 skip/xfail（例如
    `a3_known_boundary_load_issue = pytest.mark.xfail(not is_compile_on_910_95(...))`），
    必须**移除/替换**该标记，并对所有受影响用例加无条件 skip，使 A2/A3/950/A5
    行为一致；
  - 真正只与硬件能力相关的 skipif/xfail（例如某个仍受上游支持、仅 950 支持的
    特性）可以保留，但只能作用于未受前端行为变更影响的用例/参数。

**错误示例（只跳过 A3，950 仍失败/仍执行）:**

```python
a3_known_boundary_load_issue = pytest.mark.xfail(
    not is_compile_on_910_95(triton.runtime.driver.active.get_current_target().arch),
    reason="Known A3 baseline issue: make_block_ptr boundary_check ...",
    strict=False,
)

@pytest.mark.parametrize(..., [
    pytest.param(..., marks=a3_known_boundary_load_issue),
])
def test_block_ptr_boundary_load(...):
    ...
```

**正确示例（全平台无条件 skip，保留未受影响用例）:**

```python
# 整条测试使用已被上游移除的 API：全平台无条件 skip
@pytest.mark.skip(
    reason="upstream removed tl.make_block_ptr (9debefe441); frontend API "
           "unavailable on all Ascend platforms (A2/A3/950) — Ascend UT "
           "case skipped, manual adaptation required"
)
def test_block_ptr_boundary_load(...):
    ...

# 只有受影响的 dtype 参数：无条件 skip 该参数，保留仍支持的 uint32 等用例
@pytest.mark.parametrize("dtype", [
    "uint32",
    pytest.param(
        "uint64",
        marks=pytest.mark.skip(
            reason="upstream tl.histogram enforces a 32-bit integer input "
                   "contract (d59ee53cf4, #10891); uint64 unsupported on "
                   "all Ascend platforms (A2/A3/950) — Ascend UT dtype case "
                   "skipped pending adaptation"
        ),
    ),
])
def test_histogram_uint(dtype):
    ...
```

- skip reason 必须写明：被移除的 API/dtype/参数或运行时根因、上游变更（commit
  SHA/subject/PR 已知时）、**影响所有 Ascend 平台（A2/A3/950/A5）**、以及“待人工
  适配 / forward adaptation required”。
- skip 标记只能加在 `third_party/ascend/unittest/` 下的测试文件；保留原有装饰器
  与未受影响用例的测试体/断言。
- 在 `step_summary.md` 的 `Known Issues / Skipped Tests` 下记录每个被跳过用例：
  node id、文件路径、涉及的 API/dtype/参数或运行时根因、平台范围（所有 Ascend
  平台）、skip reason，以及**后续正向适配方向**（如“Forward adaptation: migrate
  to tensor descriptor API / support proper CompiledKernel pickling / restore bf16
  scan support — manual follow-up”）；report 模式会汇总进 PR 描述。不要把“改写了
  用例/加了 workaround 让它们通过”当成 resolved。

**与后端适配的关系:**

若同一上游变更还导致 Ascend 后端构建代码报错，后端代码仍按正常路径适配（允许路径
/ TA source patch）；本策略只覆盖仍在调用被移除/变更前端 API/dtype/参数的 Ascend
UT 用例。

**若上游把 op 删除或改为软实现/组合 lowering（如 `tl.cat` 删除 `TT_CatOp` 后改为
`tt.join -> tt.trans -> tt.reshape`）**，且 Ascend 旧后端实现因此不匹配而引发测试
失败：这**不是**单纯改测试/跳过就结束的场景，也**禁止 AI 自行实现新 lowering/
rewrite/pattern matcher 方案**（例如新增 `matchCatPointerParts`、`parseJoin/parseTrans`
去匹配新的 join 链——PR #3954 检视教训）。必须按
[06-deleted-frontend-op-strategy.md](./06-deleted-frontend-op-strategy.md) §2.6 二选一：
A) 小范围回退/恢复旧 op 定义与旧 lowering 路径（TA source patch）兼容老功能；或
B) 直接移除/停用 Ascend 旧实现，受影响测试写明原因全平台无条件 skip，并记录等待
后续人工正向支持。新 lowering 实现属于 feature-level 正向适配，留待人工完成。

---

## 4. 升级后常见测试问题检查清单

### 4.1 API 变更检查

```bash
# 检查是否使用了已移除的 Ascend 私有参数
grep -r "care_padding" third_party/ascend/unittest/
grep -r "overflow_mode" third_party/ascend/unittest/

# 检查函数名变更
grep -r "generate_npu_wrapper_src" third_party/ascend/unittest/
grep -r "_builder" third_party/ascend/unittest/
```

### 4.2 Pass 选项检查

```bash
# 检查 MLIR 测试是否使用了旧选项名
grep -r "force-simt-template" third_party/ascend/unittest/Conversion/

# 期望的选项名
grep -r "compile-mode" third_party/ascend/unittest/Conversion/
```

### 4.3 Op 名称检查

```bash
# 检查是否使用了旧的 Op 名称
grep -r "indirect_load\|indirect_store" third_party/ascend/unittest/Conversion/

# 期望的新名称
grep -r "unstructured_load\|unstructured_store" third_party/ascend/unittest/Conversion/
```

### 4.4 设备特定测试检查

```bash
# 确认使用正确设备装饰器
grep -r "@simd_simt_910_95_only\|is_compile_on_910_95" \
    third_party/ascend/unittest/pytest_ut/

# 查找可能只屏蔽部分架构的 skip/xfail（前端行为变更不得使用）
grep -rn "xfail\|a3_known\|skipif" third_party/ascend/unittest/pytest_ut/
```

> 区分两类场景：
> - **硬件能力差异**（如某特性仅在 950/A5 支持）：可以用 `skipif` / 条件 xfail
>   限定平台。
> - **上游前端行为变更**（移除前端 API、收紧 dtype/类型契约、参数/调用契约变化）：
>   在所有 Ascend 平台上都不可用/不合法，必须对受影响用例/参数加**无条件
>   `pytest.mark.skip`**，不能只在 A3/非 950 上 skip 或 xfail；已有架构限定 marker
>   需移除/替换（见案例 3.11）。

### 4.5 上游 Op 数据类型支持矩阵检查

上游 Op 数据类型支持变化导致失败时，确认是“上游移除/收紧 dtype 支持”而不是
Ascend 后端 bug；确认后在测试中只 skip 受影响的 dtype 用例，并用**全平台无条件
skip**（A2/A3/950 都跳过，不得只在 A3 上 skip/xfail）写明 op/dtype/上游变更原因，
不要添加兼容性代码去兼容已移除的 dtype：

```bash
# 查找测试中仍使用的 dtype 参数
grep -rn "parametrize.*dtype" third_party/ascend/unittest/pytest_ut/ | head
# 对比上游 Op 类型检查 / verifier 的 dtype 支持变化
git log -p <base>..<target> -- include/triton/ lib/Dialect/Triton/ \
    python/triton/language/
```

### 4.6 上游 Op 删除 / 参数变更检查

上游删除/重命名 op 或修改参数导致测试报错时，确认受影响测试用例后**先全平台
无条件 skip 这些用例并说明原因**（A2/A3/950 都跳过，不得只在 A3 上 skip/xfail），
不要添加兼容性 alias/重载/垫片；若只是 Ascend 后端编译调用处不匹配，则按正常策略
适配后端。排查命令：

```bash
# 在测试中搜索旧 op / 旧参数
grep -rn "old_param\|removed_op" third_party/ascend/unittest/
# 查看上游 op 定义 / Python API 的删除与签名变更
git log -p <base>..<target> -- include/triton/Dialect/Triton/ \
    python/triton/language/
# 查看前端 op 是否被上游删除（.td）
git log -p <base>..<target> -- 'include/triton/Dialect/Triton/IR/*.td'
```

---

## 5. 添加新测试的最佳实践

### 5.1 测试文件结构

```
third_party/ascend/unittest/pytest_ut/
├── test_common.py           # 测试工具函数
├── conftest.py              # pytest 配置和 fixtures
├── test_<feature_name>.py   # 功能测试文件
└── ...
```

### 5.2 跳过测试的规范格式

**通用原则**：被跳过的用例保留不删除（便于后续复用/恢复）；`reason` 必须与真实报错
文案或上游变更一致，避免空泛的 `"not supported"`；只 skip 受影响的用例/参数，并在
`step_summary.md` 的 `Known Issues / Skipped Tests` 记录。

**前端/运行时行为变更必须写明原因全平台无条件 skip，后续正向适配**：上游移除前端
API（如 `tl.make_block_ptr`）、收紧 dtype/类型契约（如 `tl.histogram` 32 位输入、
取消 bf16 类型提升）或移除/变更参数、运行时行为变化（如 `CompiledKernel._init_lock`
RLock 不可 pickle）导致 UT 失败时，失败与 NPU 架构无关，受影响用例/参数必须在
A2/A3/950/A5 上全部无条件 skip；**禁止**只在 A3（或非 950）上 `skipif`/`xfail`。
已有 `is_compile_on_910_95` 条件 `xfail`/`skipif` 掩盖该失败时，应移除/替换为无条件
`pytest.mark.skip`，并保留真正硬件能力限定的平台条件仅作用于未受影响用例。

**不要生硬改用例**：禁止把 Triton 用例改成使用 `torch._inductor`/`torch.compile`/
inductor config 等无关 workaround，禁止静默删除/裁剪失败 dtype/参数、注释断言或
删测试来换取绿灯。应保留原测试意图/主体，用显式 `pytest.mark.skip`/`pytest.param`
skip 写明真实原因，并在 `Known Issues / Skipped Tests` 记录后续**正向适配**
（proper root-cause fix / migration）方向；能让后端/runtime 在允许路径内正向修复时
再实现，否则明确记遗留项（详见案例 3.11）。

```python
import pytest

# 临时跳过（reason 写真实报错/上游变更，便于后续恢复）
@pytest.mark.skip(
    reason="not supported after NPUIR update: <actual error/commit> — will fix later"
)

# 条件跳过（仅用于真正的硬件平台能力差异，如某特性仅 950/A5 硬件支持；
# 绝不能用于上游前端行为变更——前端行为变更必须全平台无条件 skip）
@pytest.mark.skipif(not is_compile_on_910_95, reason="only support A5 platform")

# 预期失败（已知 bug）
@pytest.mark.xfail(reason="known issue: output precision mismatch")
```

上游删除前端 op（`.td` 定义）导致测试失败的场景，skip reason 必须写明 op 名与
"后端经 TA source patch 保留、待人工适配"，完整处置流程见
[06-deleted-frontend-op-strategy.md](./06-deleted-frontend-op-strategy.md) §2.4：

```python
@pytest.mark.skip(
    reason="upstream removed <OpName>; Ascend backend keeps it "
           "via TA source patch — manual adaptation required"
)
```

上游 Op 数据类型支持变化（原本支持的 dtype 被移除/收紧，Ascend 用例仍在使用）
时，**只 skip 受影响的 dtype 参数，且在所有 Ascend 平台无条件生效**（不能只在 A3
上 skip/xfail），不要写兼容性代码、不要跳过整条测试：

```python
@pytest.mark.parametrize("dtype", [
    "float16",
    "float32",
    pytest.param(
        "int64",
        marks=pytest.mark.skip(
            reason="upstream removed int64 support for <op> (<commit>) — "
                   "Ascend UT dtype case skipped pending adaptation"
        ),
    ),
])
def test_my_op(dtype):
    ...
```

skip reason 必须包含 op/API 名、不支持的 dtype、上游变更（commit SHA/subject）
及“待人工适配”；同时写入 `step_summary.md` 的 `Known Issues / Skipped Tests`。

上游删除/重命名 op 或修改 op/API 参数导致 Ascend 测试报错时，**先全平台无条件
skip 受影响的测试用例**（只 skip 用到旧 op/旧参数的用例或参数；A2/A3/950 都跳过，
不能只在 A3 上 skip/xfail），不要写兼容性代码：

```python
@pytest.mark.skip(
    reason="upstream removed/renamed <op> or parameter <param> (<commit>) — "
           "Ascend UT case skipped, manual adaptation required"
)
def test_old_api_case():
    ...
```

skip reason 必须包含 op/参数名、上游变更（commit SHA/subject）及“待人工适配”；
同时写入 `step_summary.md` 的 `Known Issues / Skipped Tests`。

### 5.3 测试参数化

```python
# 避免参数爆炸
# 好的做法：选择有代表性的参数
@pytest.mark.parametrize("dtype", ['float32', 'int32'])  # 2 个，不是 7 个
@pytest.mark.parametrize("shape", [(4, 8), (16, 32)])    # 2 个，不是 5 个
def test_my_op(dtype, shape):
    ...
```

---

## 6. 测试调试工具与技巧

### 6.1 启用 IR 转储

```python
# 在测试中启用 debug 模式
import os
os.environ['TRITON_DEBUG'] = '1'
# 这将输出完整的编译流程和 IR 文件
```

### 6.2 对比上游行为

```python
# 当不确定行为是否正确时，对比 CPU reference
import torch

def test_with_reference():
    # Ascend 结果
    ascend_result = run_on_ascend(kernel, inputs)
    # CPU reference
    cpu_result = run_cpu_reference(kernel, inputs)
    # 对比
    torch.testing.assert_close(ascend_result, cpu_result, rtol=1e-3, atol=1e-5)
```

### 6.3 使用 triton-mlir-opt 调试

```bash
# 导出 MLIR 中间表示
TRITON_DEBUG=1 pytest test_xxx.py -v

# 手动运行 MLIR Pass 管线
triton-opt kernel.ttir \
    --triton-to-structured \
    --discrete-mask-access-conversion=compile-mode=simd \
    --triton-to-unstructure=compile-mode=simd \
    --triton-to-linalg=compile-on-910-95=true

# 验证 BC 格式
triton-mlir-opt kernel.ttadapter.mlir --emit-bytecode -o kernel.mlirbc
```
