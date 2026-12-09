# 算子族增量库：串行递推 / 动态规划 / 前缀扫描族（`dp-recurrence-scan`）

> **适用算子**：`CTCLossV2`、Viterbi/CRF/HMM 前向后向、`LogCumsumExp`、`Cumsum/Cumprod`、线性/非线性递推（SSM/RNN）等存在时间步串行依赖的算子。
> **核心实证来源**：`03-CTCLossV2` 8 轮受控实测（`30.79 -> 63.70 / #22`，公开 5 例 `83.40` 反超 `#10`，`43.69M` floats 逐位对拍零偏差）。

---

### [PAT-DP-001] 多维 `(N, T, C, S)` 空间分治：按 `tilingKey` 隔离独立微内核 (`[L1]` | 来源: 03-CTCLossV2 R2–R8)
- **核心思路**：串行 DP 算子绝不能用单一巨石类覆盖全 shape 空间（会击穿 16 KB L1I 且小 shape 标量占 68%）。按特征空间拆分为独立 `tilingKey` 调度（全部热函数 `< 16 KB`，统一 `KERNEL_TYPE_MIX_AIV_1_0` + 直读 `__gm__` tiling）：
  1. **空/退化微核**（`S=0` / `T=0`）：Zero-`TPipe`，`< 1.2 KB`，Cycle-0 并行读长度 + 极速直写；
  2. **极小单/小批微核**（如 `N <= cores, T <= 64, U <= 64`）：Zero-`TPipe` + `noinline` 热体 + `ICachePreLoad(2)` + 1D Slab DMA + 64-lane 融合双 `Gather`（`sp <= 32`）+ 全 `PIPE_V` 无 `V_S` 停顿投机线性域；
  3. **大 Batch 锁步打包核**（`N > cores, U <= 128`）：同核并发 `M` 个样本做 64-lane 跨样本向量化（`lp = 32/64/128`），彻底摊薄 `PipeBarrier` 延迟与标量派发；
  4. **通用流式核（小词表 vs 大词表两份编译期特化）**：`if constexpr` 隔离稀疏/大词表路径守住 `< 16 KB` L1I，大词表启用异步 Ping-Pong `inCache` 双缓冲，小词表外提 `EnsureInputCache` 消除内循环寄存器溢出；
  5. **小 `N` 大状态跨核切分核（`TemporalSplit`）**：沿状态维 `U` 切核 + 左侧因果 Halo + 满核帕累托最优 `(minOwn, K)` + `SyncAll()` 后置写回重叠；
  6. **小 `N` 超长 `T` 小状态前缀扫描核（`TimeScan`）**：对数/线性半环结合律矩阵并行前缀扫描，仅需 2 次 `SyncAll()`，长序列实测提速 **`1.81×–4.99×`**。

### [PAT-DP-002] 数学可达性定理消除右界追踪与 Phase A 掩码 (`[L1]` | 来源: 03-CTCLossV2 R2/R3)
- **定理**：在线性域中，只要 `t=0` 仅保留起点状态非零、其余初始化为 `0.0f`、越界转移索引指向恒零哨兵位，则任意时刻 `t` 的不可达右界状态严格保持 `0.0f`——**无需任何 `end(t)` 追踪与右界掩码**！
- **收益**：在左界开始收紧前的整个 Phase A（`start == 0`）完全零掩码，Phase B 仅需单侧左界掩码。

### [PAT-DP-003] 全 `PIPE_V` 精确中点零 `V_S` 停顿投机线性域（`specVecMid`） (`[L1]` | 来源: 03-CTCLossV2 R4–R8)
- **问题**：Log 域每步耗时是线性域的 `2.5×–3×`，但静态固定负 `scale` 会在正区间输入（`Uniform[0,1]`）上 100% 溢出回退（`-41%`），而标量 `V_S` 动态读 `min/max` 又会停顿整条流水线。
- **解法**：
  1. 对预聚集 `emMat` 发射 `WholeReduceMax(sMax)` / `WholeReduceMin(sMin)` + 异步 `SetFlag<V_S>(EVENT_ID1)`；
  2. **不等标量**，直接在 `PIPE_V` 上执行 `PipeBarrier<PIPE_V>()` → `Add` → `Adds(1.1f)` → `Muls(0.5f)` → `Brcb` → `Sub`（计算精确中点缩放 `(hi + lo + 1.1f) * 0.5f`），流水完成 `Exp` + FMA DP + `Ln` + 单次向量 `Mul` 补偿；
  3. 仅在 `MTE3` 写 GM 前零周期 `WaitFlag<V_S>(EVENT_ID1)` 核查上下界；若极端输入触发溢出，此时尚未写 GM，**零副作用安全回退精确 Log 半环**。
- **关键守则**：`+1.1f` 偏置不可删（删则 `log_softmax` 下溢 `0.59×`）；`WholeReduce` 与 `Add` 间必须有 `PipeBarrier<PIPE_V>()`；极短序列（`ti <= 10, C <= 256` 或 `ti <= 16, C <= 12`）可直走 `specZero (scale=0)`，禁止放宽至 `ti <= 12, C <= 64`（`NEG` 实证 `0.70×`）。

### [PAT-DP-004] 64-Lane 跨样本/跨转移融合打包与奇偶核准入门槛 (`[L1]` | 来源: 03-CTCLossV2 R5/R7/R8)
- **单样本双转移融合**：当 `sp <= 32` 时把 `shiftIdx[0..31]` 与 `skipIdx[32..63]` 拼入同一 64-lane 索引表，单条 `Gather` 同时取 `s-1` 和 `s-2`（提速 `1.03×–1.12×`）。
- **大 Batch 异构掩码**：用单条 `Select<float, uint8_t, false>(..., VSEL_TENSOR_SCALAR_MODE, 64, M, ...)` 替代 `for (m=0..M-1)` 标量循环清零；但对 `lp == 32` 或 `lp == 64 && M <= 2` 走直接掩码 `Mul` 更省 L1I（见 `NEG-011/014`）。
- **奇偶核准入门槛**：若采用双样本打包进 64-lane（`lp = 32`），必须限制 **`N >= 6 * cores || N % (2 * cores) == 0`**，避免单核分到奇数样本被迫退回单样本路径造成 `0.71×` 断崖。
- **变长锁步防回退陷阱**：Lockstep 遇到同组变长回退单样本时，切勿复用被 Lockstep 缩小的 `outCacheRows=2 / stageRows=1` 配置（会导致 5×–10× 退化）。

### [PAT-DP-005] 跨核状态切分（`TemporalSplit`）：因果单侧 Halo + 帕累托最优 `(minOwn, K)` + 后置写回 (`[L1]` | 来源: 03-CTCLossV2 R5/R7/R8)
- **消除无效右 Halo**：前向递推只依赖左侧状态（`s, s-1, s-2`），右界直接锁死 `calcHi = baseHi`（不加 `+8`）、左界精确 `calcLo = baseLo - 2*K`（不做冗余 16 对齐），单步向量耗时直降 `-9%..-15%`；
- **帕累托最优切块**：`C <= 2048` 时 `minOwn = 48, K = 48`（满核且不爆 `SyncAll` 次数；`U >= 1536 && C < 512` 保持 `minOwn = 64` 防 40 核扇入延迟），`pCores >= 3` 才准入（`P=2` 必败给 `SCH_GENERAL`）；
- **流水重叠**：`alphaGm` 2D 写出移到 `SyncAll()` 之后与下一 tile 的 `MTE2` 搬运重叠，叠加 Ping-Pong `inCache` 双缓冲（`vis_1_ls` 降 `-58.7 µs` / `1.20×`）。
- **语义防错**：纯加法最短路径捷径必须在 `!IsFiniteFloat(acc)` 时退回精确 Log 半环，保留原生 `-inf - (-inf) = NaN` 语义。

### [PAT-DP-NEG] DP/递推族专属条件反例（仅限本族对应边界，不外推其他算子族） (`[L1]` | 来源: 03-CTCLossV2 R3/R5/R7/R8)
- **过度缩小 `TemporalSplit` 块高（`K = 32` vs `K = 48`）**：虽降 `vec -14..-22 µs`，但 `SyncAll()` 次数暴涨 50%，同步墙钟反噬 `+8..+16 µs`；需按实测求 Halo vs `SyncAll` 帕累托最优；
- **Wavefront 阶梯波前 / Dynamic-Band / Tile 级线性试探**：在 `T ≈ U` 时空泡吃掉并行收益；中后段动态跨度超 100 导致 Tile 试探频频回退（`+113 µs`）；
- **大 Batch 打包过宽（`lp = 256, M = 2`）或放宽数值安全界（`lcChunkBudget = 232.0f`）**：`M = 2` 标量摊薄不抵 37% 填充浪费（`100.86 -> 132.41 µs`）；大 `N=2048` 放宽预算使尾部随机游走下溢触发冷 Log（`+40 µs`），铁线锁死 `152.0f`；
- **极短投机 `specZero` 放宽至 `ti <= 12, C <= 64` 或删除 `specVecMid` `+1.1f` 偏置**：在 `log_softmax(randn)` 上下溢回退至 `0.59×–0.70×`；
- **`TimeScan` 下探至 `U = 49, T < 512`**：Pass 2 `U×U` 矩阵乘法开销大败给线性 `SCH_GENERAL`（`0.58–0.76×`）。
