# 负优化知识库（分层作用域：全局硬禁区 vs 条件型警示）

> **核心原则**：并非所有负优化在换题后都成立！本库严格区分为两类（单题/单族专属反例则留在 `families/*.md` 与单题 `kb/03-negative-ledger.md`，不混入本文件）：
> 1. **`[HARD_BAN]` 全局硬禁区**：910B (`dav_c220`) / CANN 9.1.0 硬件、ABI 或平台机制导致的必然崩溃/劣化，**跨所有题目一律禁止**；
> 2. **`[CONDITIONAL_WARN]` 条件型警示**：依赖特定瓶颈类型（`SCALAR_BOUND` vs `VEC_BOUND` vs `MTE_BOUND`）、repeat 数或数据分布的实测反例——**换题后若命中「可能反转条件」，允许单变量 A/B 复验，并将新边界反哺写回知识库！**

---

## 一、`[HARD_BAN]` 全局硬禁区（跨所有 910B / CANN 9.1.0 题目不变）

### [NEG-001] 含跨核同步路径使用 `KERNEL_TYPE_AIV_ONLY` (`[HARD_BAN]` | `[L2]` | 来源: 03-CTCLossV2 R3/R4, 06-PadV3Grad R11)
- **实测后果**：含 `SyncAll`/FFTS+ 的路径使用 `AIV_ONLY` 必报 **`ACL 507035`**。
- **正确做法与边界**：含 `SyncAll`/FFTS+ 的算子强制 `KERNEL_TYPE_MIX_AIV_1_0` + `SetSyncBaseAddr(0)`；但纯 AIV 无跨核同步算子（如 `06-PadV3Grad` R11 实测 `MIX` 反退 `0.964×`）默认保留 `AIV_ONLY`，须经单变量 A/B 验证再切换。

### [NEG-002] 在 `Host Tiling` 使用 `thread_local` 缓存平台信息 (`[HARD_BAN]` | `[L2]` | 来源: 01-ConcatD, 07-PReluGradUpdate)
- **实测后果**：编译态/执行态上下文错位，CANNJudge 平台直接 **5/5 `Runtime Error`（`precision_ratio = 0`）**。
- **正确做法**：每次 `TilingFunc` 实时通过 `PlatformAscendC(context->GetPlatformInfo())` 查询。

### [NEG-003] 为压标量把近 16 KB 热函数撑破 L1I 边界 (`[HARD_BAN]` | `[L2]` | 来源: 03-CTCLossV2 R4/R6/R8)
- **实测后果**：热函数一旦越过 `16,384 B`（如内联额外 `DataCopyPad` 模板），`icache_miss_rate` 暴涨 **2.25×–3.2×**、`mte2` 突增，墙钟必倒退 **`+2.0..+8.7 µs`**。
- **正确做法**：通过 `check_l1i_budget.py` 强制所有热函数 `< 16 KB`，冷路径抽 `noinline`。

### [NEG-004] 热函数在标量栈分配 `> 512 B` 局部数组 (`[HARD_BAN]` | `[L2]` | 来源: 03-CTCLossV2 R5)
- **实测后果**：910B 私有 GM 栈仅 ~2–4 KB，遇深层回退直接顶穿报 **`retCode=0x31 / errcode:(0, 0x8000, 0)`**（若不检查 `aclrtSynchronizeStream` 会静默全 0）。
- **正确做法**：大表放片上 UB，`bool[64]` 用 `uint64_t` 位图。

### [NEG-005] 手动硬件事件使用 `EVENT_ID2` / `EVENT_ID3` 或在 `SyncAll()` 后标量直读共享 GM (`[HARD_BAN]` | `[L2]` | 来源: 01-ConcatD, 03-CTCLossV2)
- **实测后果**：`EVENT_ID2/3` 在 AIV `MTE3_MTE2` 上静默失效致数据错位；`SyncAll()` 后 `wsGm.GetValue()` 命中脏标量 D-cache。
- **正确做法**：手动同步仅用 `EVENT_ID0/1`；跨核数据一律经 MTE2 `DataCopyPad` 读回 UB。

### [NEG-006] 在高频内层循环内每步调用 `noinline` 函数 (`[HARD_BAN]` | `[L2]` | 来源: 03-CTCLossV2 R4/R7)
- **实测后果**：迫使 `bisheng` 每步保存/恢复整组标量寄存器或跨页取指，导致 `+1.5..+11.5 µs` 退化。
- **正确做法**：`noinline` 仅用于包裹**整段热循环体**（治 `PIPE_V` 调度，`HW-001`）或低频冷回退，不放高频内循环。

---

## 二、`[CONDITIONAL_WARN]` 条件型警示（换题前先核对「反转条件」！）

### [NEG-C01] 用 `MulAddDst` (`vmla`) 替代 `Add + Mul` (`[CONDITIONAL_WARN]` | `[L1]` | 来源: 03-CTCLossV2 R3)
- **实测失败前提**：多 repeat 吞吐受限的流式循环（`Lockstep`/`Streaming`），`MulAddDst` 流水延迟反慢 `+1.5..+2.1 µs`。
- **跨题可能反转条件**：**单 repeat（`<= 64` floats）屏障延迟受限**的极短微核（已在 `RunSmallFastCore` 实测反转净胜！），或高算术密度 FMA 融合算子（如多项式近似 / 归一化融合）。

### [NEG-C02] 内循环周期性 `SyncPipe<HardEvent::V_S>()` 标量检查 (`[CONDITIONAL_WARN]` | `[L2]` | 来源: 03-CTCLossV2 R1/R2)
- **实测失败前提**：高步数紧密向量循环中每 8–16 步插入 `V_S`（数百次排空 `PIPE_V`，反慢 `+100..+250 µs`）。
- **跨题可能反转条件**：仅在极低频外层分块边界（总次数 `<= 2–4` 次且能跳过 80%+ 无效大块计算，如 `HasScatteredRow()` 预判）时可能净胜。

### [NEG-C03] 固定硬编码偏移/缩放做投机计算 (`[CONDITIONAL_WARN]` | `[L1]` | 来源: 03-CTCLossV2 R5 -> R6)
- **实测失败前提**：输入数值分布跨用例变化极大（混杂 `Unif[0,1]` / `[-5,0]` / `log_softmax`），固定负 `scale` 在正输入 100% 溢出回退（`-41%`）。
- **跨题可能反转条件**：若某算子输入在**数学定义上天然严格有界**（如归一化概率 `[0, 1]`、已知量化区间 `[-128, 127]`），静态缩放可省去 `ReduceMax/Min`。

### [NEG-C04] 用 `fastdiv` 替代整数除法且同时扩大 Tiling 元数据 (`[CONDITIONAL_WARN]` | `[L1]` | 来源: 02-ConfusionTransposeD)
- **实测失败前提**：为保存魔数把 Tiling 元数据撑大 `+64 B`（`304 -> 368 B`），导致 34 项达标数从 `10/34` 跌至 `6/34`。
- **跨题可能反转条件**：若算子是**高频多维坐标除模瓶颈**（如复杂高维 Broadcast/Scatter）且能**不膨胀 Tiling 结构**（核内预计算少量倒数），允许单变量 A/B 验证。

### [NEG-C05] 读标量元数据前发满核并发 `MTE2` 预取 (`[CONDITIONAL_WARN]` | `[L1]` | 来源: 03-CTCLossV2 R3)
- **实测失败前提**：40 核并发大包 HBM 读阻塞后续无缓存标量 `GetValue()` 长度加载（`+4.04 µs`）。
- **跨题可能反转条件**：若元数据也改走同周期小包 `MTE2 DataCopyPad`（不再走 `GetValue()`），并发预取立刻反转成正收益（已在 R7 Cycle-0 4 路预取实证 `1.05×–1.16×`！）。

### [NEG-C06] 长 `Duplicate(largeBuf)` 后立即对小数组 `Duplicate` + `WaitFlag<V_S>` (`[CONDITIONAL_WARN]` | `[L1]` | 来源: 03-CTCLossV2 R3)
- **实测失败前提**：前序大缓冲区长 `Duplicate` 占满 `PIPE_V`，导致小数组 `WaitFlag<V_S>` 卡死标量流水（`+0.40 µs`）。
- **跨题可能反转条件**：若前后无大向量占队、且小数组长度较大（`> 32` 元素，规避 `~4.5 cycles`/写的标量写惩罚，`HW-012`），`Duplicate` 更优。

### [NEG-C07] 无条件把输出/输入缓冲区拆半做乒乓 (`[CONDITIONAL_WARN]` | `[L1]` | 来源: 03-CTCLossV2 R3)
- **实测失败前提**：总数据量本来 1 块就能装下或迭代次数太少（`stageRows < 32` 或 `ti <= stageRows`），拆半反而倍增归约/派发开销。
- **跨题可能反转条件**：流式多块大搬运（`MTE_BOUND` 且迭代块数 `>= 3`），双缓冲/Ping-Pong 几乎必然正收益（如 `LARGEC` `1.49×`）。

### [NEG-C08] 在中小词表/列宽下盲目走分散稀疏 `DataCopyPad` (`[CONDITIONAL_WARN]` | `[L1]` | 来源: 03-CTCLossV2 R3/R4/R5)
- **实测失败前提**：随机索引分布 + 较窄全行（如 `C = 256..1024, S = 32..48`），分散小包读放大 DRAM 扇区流量达 `3×`。
- **跨题可能反转条件**：行宽极大且聚集列极少（`C >= 2048 && C > (S + 1) * 48`），或索引高度局部/连续聚集时，稀疏读净胜（`1.84×–2.06×`）。

### [NEG-C09] 向量运算拆分降 `Exp` 次数（如偶/奇拆半、2-Exp 替代 3-Exp） (`[CONDITIONAL_WARN]` | `[L1]` | 来源: 03-CTCLossV2 R8)
- **实测失败前提**：算子本身已处 **`SCALAR_BOUND`**（拆半使 `PIPE_S` 指令数翻倍 `+23..+63 µs`）或 `dav_c220` `VEXP` 已达 ~1 repeat/cycle 且额外中间缓冲加剧标量寄存器溢出。
- **跨题可能反转条件**：纯 **`VEC_BOUND`、长向量（`rep >= 4`）、且不新增指令条数/不触发寄存器溢出** 的重超越函数算子（如 `Softmax` / 激活融合）。

### [NEG-C10] 未做多平面向量合并前，将少平面（`planes ∈ [2..12]`）收拢至单核串行循环 (`[CONDITIONAL_WARN]` | `[L1]` | 来源: 06-PadV3Grad R16 V317)
- **实测失败前提**：试图靠减核省多核启动开销，但在单核内仍按单平面串行循环执行 `DataCopyPad + Gather/Fold`，导致 `20` 例背靠背 `msprof` 全线暴退 **`warm = 0.7068× / first3 = 0.7530×`**（`p01 3.24→6.32 µs`、`p05 3.44→11.18 µs`、连单核 `p02` 也因循环膨胀退至 `4.90 µs`）。
- **跨题可能反转条件**：多张紧邻小平面**合并为单次 1D 突发载入 + 单轮统一向量折叠 + 单次 1D 写回**（真正消除每平面标量/DMA 循环开销），且总净向量耗时小于多核启动底噪差。
