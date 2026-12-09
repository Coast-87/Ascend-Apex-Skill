# 算子族增量库：访存 / 重排 / 切片族（`memory-layout`）

> **适用算子**：`ConcatD`、`ConfusionTransposeD`、`PadV3Grad`、`StridedSliceGrad`、`Transpose`、`Split`、`Tile` 等地址映射/搬运主导算子。
> **持续训练**：本族每完成一轮新题实测，用 `scripts/kb/kb_manager.py add-entry --target family:memory-layout` 增量追加。

---

### [PAT-MEM-001] 连续后缀合并 + 多行 `DataCopyPad` 聚合搬运 (`[L2]` | 来源: 01-ConcatD, 02-ConfusionTransposeD, 09-StridedSliceGrad)
- **模式**：在逻辑维度阶段先把所有单位轴（dim=1）与相邻连续轴（`stride` 连续）合并为物理维度，将高维问题压扁成低维连续段；用 2D/多行 `DataCopyPad`（GM stride 按字节、UB stride 按 32B）合并碎小 DMA。
- **硬边界**：
  - 8 GiB 级大张量需显式校验 `uint32_t` 字节 stride 上限，超界自动回退 64-bit 单行通用路径；
  - 全局元素总数与 GM 地址接口始终保留 64 位，仅在 `totalElems <= UINT32_MAX` 时窄化局部坐标临时变量；
  - 切分核数时为大块 DMA 设置每核最低字节预算（如 `>= 16 KiB`）并裁剪尾部空任务核，避免 40 核启动空开销淹没小张量。

### [PAT-MEM-002] 末两轴交换 64×64 矩阵 Tile + 32B 行间隔 UB + 6 次倍增索引表 (`[L1]` | 来源: 02-ConfusionTransposeD)
- **模式**：对于 `transpose` 末两轴交换，使用 `64×64` UB tile + 每行 `+32 B` 间隔错开 UB Bank Group 冲突；索引表由第一行经 **6 次倍增 `Adds`** 生成（替代 63 次逐行 `Adds`）；`64-bit` 元素成对按 `uint32` `Gather` 保持原始位；`1-byte` 原始存储以 `0..255` 精确 `half` 中间值做向量 `Gather`（不转换用户浮点位）。
- **验证成果**：`1024×1024` int8/f16/f32/i64 转置从 `3249 µs` 骤降至 **`11.05–13.92 µs`**（int8 `12.58 µs` 反超原 TBE `15.58 µs`）。

### [PAT-MEM-003] 数据依赖切片/索引计划下沉 Kernel UB 构造 (`[L2]` | 来源: 09-StridedSliceGrad)
- **模式**：面对 `begin/end/strides/shape` 等运行时取值张量，Host 侧完全不调用 `GetInputTensor()` / `InputsDataDependency()`，只传 `rank/dims/masks/indexIs64`；Kernel 侧在入口用 3 次小 DMA 把索引拉入 32B 对齐 UB 槽，通过 `BuildPlan()` 原地展开切片计划，再走 `RunCursor + StreamRuns/PackTiles` 批量搬运。
- **配合策略**：用 `DataTypeForBinQuery` 把 224 种 dtype 组合收敛为 1 份二进制，Kernel 按字宽模板（`uint8_t` / `uint32_t`）+ `unit` 缩放统一处理，彻底杜绝平台 `561002` / `SIGSEGV` 与编译超时。

### [PAT-MEM-004] 物理 HBM 带宽地板判据（何时触发 D 类止损） (`[L2]` | 来源: 01-ConcatD §7.3)
- **测绘方法**：先测空核启动底噪（910B 约 `1.08–2.9 µs` 小核、`~5.6 µs` 满核），再用 `(总读写字节) / (msprof_dur - 空核底噪)` 核算有效带宽。
- **止损线**：当大 shape 实测有效 HBM 带宽已达 **`750–976 GB/s`**（贴近 910B HBM 物理峰值）且小 shape 核内净耗时 `< 1.5 µs` 时，视为命中 **D 类物理地板**，停止在 Kernel 内盲目微调（更不可加 `fastdiv` 膨胀元数据，见 `NEG-009`）。

### [PAT-MEM-005] 特殊格式（`FRACTAL_NZ`）与防假 PASS 自验红线 (`[L1]` | 来源: 01-ConcatD, 02-ConfusionTransposeD)
- 非法 `FRACTAL_NZ` 组合必须明确拒绝，绝不静默回退 ND；
- 输出缓冲在跑测前先用非零毒值（如 `0xA5`）预填充，再执行算子并修改输入复跑验证，彻底杜绝“未写输出恰好撞 0”的假 PASS；
- 校验多输入场景是否误用 `EVENT_ID2/3`（见 `HW-005`）。

### [PAT-MEM-006] 可分离 2D 平面原地边界折叠 + MTE2 `leftPadding` 32B 中心对齐 + 三级流水 Ping-Pong (`[L1]` | 来源: 06-PadV3Grad R8)
- **模式**：面向 `PadV3Grad` 类可分离多维折叠算子，用 2D `DataCopyPad` 配合 `leftPadding = (8 - (frontW & 7)) & 7` 将输出中心列天然对齐到 32B，省去整行中心 `Gather` 与 `outUb` 拷贝；每行前置 `16` 元素哨兵槽（64B f32 / 32B f16）既统一跨类型 32B 对齐又自然错开 512B Bank Conflict；先原地 H 折叠（多核行段切分时按 `[hBeg, hEnd)` 过滤跳过无关行），再仅对左右边界小跨度（`spanL/spanR <= 64`）做 `Gather` + 单条 `Add(mask, repeatTimes=curH, BinaryRepeatParams)` 原地累加进 `buf`，配合 `buf0/buf1` 三级流水（`MTE2(i+1) || VEC(i) || MTE3(i-1)`）与 1 次 2D MTE3 整块写出。
- **验证成果**：`06-PadV3Grad` 18 档 PROBE 几何平均 **`2.30×`**（`p08` `8×16×128×128` `161.48 -> 17.04 µs` / **`9.48×` / `769 GB/s`**，`p17` `6.85×`，`p12` `5.87×`，`p00` `1.77×`）；线上 50 例总分 **`34.69 -> 44.95`（`+10.26` 分，排名 `#197 -> #102`）**，`hid45` `32.14 -> 42.26`（`+10.12` 分）。
- **硬边界**：启用 `leftPadding` 后必须按 `usedInBlks = ((wIn + leftPad)*4 + 31)/32` 计算 `dstStride` 并保证 `rowPitch <= 2032`（满足 `uint8_t dstRepStride <= 254`）；`noWPad` 直接从 `buf` 写出时复写 `buf` 前必等 `MTE3_MTE2` 防竞争踩踏。

### [PAT-MEM-007] Zero-`TPipe` 轻量微核多平面核数法则、少平面 Strip 切分与全负 Pad 跨模式归约 (`[L1]` | 来源: 06-PadV3Grad R10)
- **模式**：
  1. **核数甜蜜点**：在 Zero-`TPipe` 轻量微核下，小/中多平面（`planes <= 12`）按 **`cores = min(available, planes)`**（每核严格 1 张平面，消除串行拖尾），严禁强压成 1 核打包；`planes > 12` 改按 `ceil(no/1024)` 控核避免跨过 32 核调度台阶；
  2. **消除少平面多核 `N×` 重读**：当 `planes < targetCores` 且总输入 `>= 128 KB` 时，将沿 H 维多核切分的平面路由至 `Planar2DStrip`（每核只读自己负责行带 + 命中 halo 行）；
  3. **全负 Pad 跨模式等价**：当所有维 `front <= 0 && back <= 0`（Host 侧静态检查 `inShape[d] <= outShape[d]`、Kernel 侧验 `allNonPos`），5 种 mode 均数学等价于 `Constant` 零填充 + 2D 重叠覆写。
- **验证成果**：`p01` `1.53×`、`p16` `1.36×`、`p04` `1.53×`、`r08` `1.30×`、`r15_neg_pad_ref` `3.04×`；48 档背靠背几何平均 `1.317×`，线上 `45.21 -> 46.91 (#91)`。

### [PAT-MEM-008] TilingData CL0 64B 热字段压缩 + Cycle-0 推测 1D 预取 + 细长平面 1D 打包折叠 (`[L1]` | 来源: 06-PadV3Grad R11)
- **模式**：
  1. **Cache Line 0 热字段压缩**：将热内核入口必读字段（`rank/mode/contiguous/hIn/wIn/hOut/wOut/planes/inPlane/outPlane/totalNum`）严格压入 `TilingData` 前 **64 B（单缓存行）**，冷数组（`inputShape[8]/outputShape[8]/inputStride[8]`）后置，消除小 shape 入口 3–4 次串行 GM 标量 cache miss；
  2. **Cycle-0 推测性 1D 预取重叠**：在读取运行时数据依赖张量（如 `paddings`）之前，基于 CL0 已知 `inPlaneElems` 立即发射 `blockCount=1` 的 1D `DataCopyPad` 预取整张输入平面，使 HBM 读延迟与标量元数据加载及小表构造 100% 重叠（注意任何校验失败早退分支必先 `WaitFlag<MTE2_V>` 回收未消费事件！）；
  3. **细长平面 1D 全链路流水（`TallThin1D`）**：对窄宽长高平面（`W_in <= 64, W_in%8==0, W_out <= 32, H_in >= 64`）全链路去 2D `dstStride`/`srcStride`，用 1D MTE2 + 1D `Gather` 打包折叠（左右不重叠时合并单次 `Gather`，单条 `Add` 满 64 通道向量利用率）+ 跨 strip/plane 三级 Ping-Pong + 1D MTE3；
  4. **单元素末轴规约（`W_out == 1`）**：用分段 `Add` + `WholeReduceSum` 一步产出连续 1D 输出并按 `max(no, ni/2)` 扩容核数，消除掉入标量兜底的 40×+ 悬崖。
- **验证成果**：`06-PadV3Grad R11` 62 档 `msprof` 几何平均 **`1.1632×`**（`probe4` 14 档 **`1.7536×`**）：`s11_wout1` **`46.65×`**、`s07_f16` **`6.76×`**、`s06_edge` **`3.90×`**、`r16` **`3.75×`**、`s00` **`1.58× (2.19 µs)`**；线上 50 例总分 **`46.91 -> 50.87`（`+3.96` 分，排名 `#91 -> #69`）**，`vis_avg` **`68.47 -> 79.45`（`+10.98`）**，`hid45` **`44.51 -> 47.69`（`+3.18`）**。
