# 算子族增量库：逐元素 / 广播 / 量化族（`elementwise-quant`）

> **适用算子**：`PReluGradUpdate`、`QuantUpdateScatter`、激活/逐元素融合、带广播权重或量化/反量化散射类算子。
> **持续训练**：本族每完成一轮新题实测，用 `scripts/kb/kb_manager.py add-entry --target family:elementwise-quant` 增量追加。

---

### [PAT-EW-001] 广播权重物化与小 `inner` 周期权重快路径 (`[L1]` | 来源: 07-PReluGradUpdate)
- **模式**：
  - **大 shape / 中大 `inner`**：切分尽量保证单个 tile 内权重恒定（走标量 `Muls` 或一次 `DataCopyPad` 物化向量做 `Mul`），避免为每个元素重复拼装权重（规避 `Duplicate` 32B 对齐错位）；1D 连续大搬运实测提速 **3.5×**。
  - **小 `inner`（如 `inner = 1..8`）**：在 UB 预先物化一条长度对齐的“周期权重向量”（重复 `[w0..w_{C-1}]`），主循环连续大块搬运输入并直接向量 `Mul`，实测 `inner=1` 提速 **27×**（线上 `time` 压到历次最优）。
- **硬边界**：每段连续 run 的字节数必须满足 32B 对齐（否则触发 `vector core exception 507035`），不满足自动退回每 tile 单 run；权重下标切勿漏 `% C`。

### [PAT-EW-002] 外层列 Tile、内层 Scatter 行复用 Scale / ZeroPoint (`[L1]` | 来源: 08-QuantUpdateScatter v2)
- **模式**：对带行级散射的量化算子，将循环翻转成「外层按列 tile、内层遍历 scatter 行」——每个列 tile 只需搬运并 `Cast` 一次 `scale`/`zero_point`（`R` 行搬运次数从 `2R` 降至 `2`）；非 scatter 的连续行合并为纯 DMA `CopyRowsRange()`；入口预判 `HasScatteredRow()`，无 scatter 行的核直接跳过量化趟。
- **小列收缩**：`cols < 1024` 时 `vecTileElems = ceil(cols/32)*32`，小用例向量处理长度直接减半。

### [PAT-EW-003] 量化舍入顺序与 `Compares` / `bf16` 精度防雷 (`[L2]` | 来源: 07-PReluGradUpdate, 08-QuantUpdateScatter)
- **量化舍入顺序**：对齐内置实现，**先 `x / scale + zero_point`（FP32 域）再 `Cast(..., CAST_RINT)`**，绝不可先 `rint(x/scale)` 再加整型 `zero_point`（`.5` 半值处差 1）；
- **`Compares` 256B 对齐**：`nCmp` 与 Host `ubFactor` 必须向上对齐 128 元素（见 `HW-009`），否则 Release 静默产出垃圾掩码；
- **`bf16` 标量零与标量转换**：严禁核内直接做 `bf16` 标量 cast（见 `HW-010`）；
- **逻辑值对比 `±0` 说明**：`Select(..., 0.0f, ...)` 产出 `+0.0`，内置 TBE `0 * x` 可能产出 `-0.0`；平台按逻辑值比较等价，不需为了位对齐白增一次 `Mul`。

### [PAT-EW-004] 小耗时逐元素算子的固定开销与框架地板剥离 (`[L2]` | 来源: 07-PReluGradUpdate §3.5)
- **必做减法**：第一时间去掉 `op_def` 冗余 `.AutoContiguous()`（实测 `sync` 降 ~5 µs，见 `OVR-004`），并将 UB 利用率扩满到 ~80%–85%（保留 `Select` 184 KB 红线）。
- **框架地板测绘**：用分段计时 `[gws= launch= sync=]` 对比内置 `aclnnMul`/`aclnnAdd`（同量级约 `24–45 µs`）。若纯 kernel 已达 `0.45–0.89×` 原 TBE 且小 shape 仅 ~4 µs，则进一步压降应优先排查**非对齐 `inner` / 周期权重 / 隐藏大 shape 盲区**，而非硬抠已贴地板的小用例。
