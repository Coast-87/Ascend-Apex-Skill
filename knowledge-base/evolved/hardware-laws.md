# Ascend 910B (`dav_c220`) & CANN 9.1.0 硅片与编译器铁律

> **证据分级**：`[L1 单题实测]` = 单题真机/平台受控 A/B 实证；`[L2 跨题铁律]` = ≥2 道不同赛题复现或 CANN 9.1.0 源码+真机双重确认。
> **持续演化**：新定律经 `scripts/kb/kb_manager.py add-entry --target hardware-laws` 增量写入；跨第 2 题复现后用 `promote` 升为 `[L2]`。

---

### [HW-001] `bisheng` CCE 编译器 `noinline` `PIPE_V` 调度定律与内循环禁令 (`[L2 跨题铁律]` | 来源: 03-CTCLossV2 R4/R7 + 06-PadV3Grad R12)
- **现象与定律**：在 `MIX_AIV_1_0` 与默认 `AIV_ONLY` 下均成立——将大型热向量循环直接内联进 `__global__` 入口函数会导致 `bisheng` 保守调度（03 题每步约 **+39 个额外 `PIPE_V` 周期**，`vec` 虚胖 `+15%..+27%`；06 题 R12 实验 A 将 `RunPlanar2D`/`RunTallThin1D` 标 `noinline` 后 9/9 关键用例全线提速 **`1.01×–1.07×`**、零回退）。将整段热循环体提取为 `__aicore__ __attribute__((noinline))` 即可稳定收回该部分调度损失。
- **两条致命红线**：
  1. **严禁向 `noinline` 函数按值传递 `LocalTensor`**（触发栈溢出 `ACL 507035`），一律用无参成员函数、`LocalTensor&` 引用或纯 POD 标量参数；
  2. **严禁在热内循环（per-step / per-plane `for`）内部调用 `noinline` 函数**：会强制编译器每步保存/恢复整组标量寄存器并引发跨页 I-Cache 抖动（03 题 `+1.5..+11.5 µs`；06 题 R12 在平面循环内调 `noinline Edge8ColTranspose` 令 `s10` 慢 `+3.7 µs` / `0.87×`）；`noinline` 只用于包裹**整段热循环体**或**低频冷回退分支**，绝不放在高频内循环中。

### [HW-002] 910B 16 KB L1I 悬崖与 `msprof` 黄金特征 (`[L2 跨题铁律]` | 来源: 03-CTCLossV2 R4/R5/R6/R7/R8)
- **硬件红线**：任意高频热路径函数的机器码体积必须严守 **`< 16,384 B`（16 KB）**（使用 `scripts/opt/check_l1i_budget.py` 扫描所有 `.o`）。实测跨过 16 KB（如 `16,408 B -> 17,168 B` 或 `18.8 KB`）会瞬间触发 `+2..+8.7 µs` 墙钟断崖。
- **`msprof` 黄金特征**：当你加了少量代码后发现 **`aiv_vec_time` 与 `aiv_scalar_time` 纹丝不动甚至略降，唯独 `aiv_mte2_time` 突增（如 `0.65 -> 1.55 µs`）且 `aiv_icache_miss_rate` 暴涨 2×–3×、总耗时慢 `+2..+5 µs`**——第一反应立刻查 `readelf -sW` 热函数体积！
- **治理手段**：用 `if constexpr` 门控不同 `tilingKey` 调度 + 将冷回退/罕见路径抽离为 `noinline`，但保留热循环体内每组必调的小函数为 `inline`。

### [HW-003] `Select(..., VSEL_TENSOR_SCALAR_MODE)` 184 KB UB 保留区硬红线 (`[L2 跨题铁律]` | 来源: CANN 9.1.0 `kernel_utils_constants.h:111` + 03-CTCLossV2 R3/R4)
- **根因**：910B `TOTAL_UB_SIZE = 192 KB (196,608 B)`，但 `Select(..., VSEL_TENSOR_SCALAR_MODE)` 等 `__ASC_USE_RESERVED_UBUF__` API 会向 **`TMP_UB_OFFSET = 184 KB (188,416 B)`** 写入标量常量（如 `FP32_MAX_VAL = 0x7f7fffff`），即使使用 `TPipe` 也会静默覆写越过 `184 KB` 的用户缓冲区尾部！
- **精确边界**：
  - 凡调用 `Select(..., VSEL_TENSOR_SCALAR_MODE)` 等保留 UB API 的路径，UB 上限严格锁死为 **`safeUb = ubSize - 8192ULL`（`< 184 KB`）**；
  - 源码确认绝不调用该类 API 的路径，可安全使用完整 `ubSize`。

### [HW-004] 910B AI Core 私有 GM 标量栈 `~2–4 KB` 硬红线与静默吞错防线 (`[L2 跨题铁律]` | 来源: 03-CTCLossV2 R5)
- **根因**：910B 每核私有标量栈位于 GM 小缓冲区（约 **2–4 KB/核**）。在热函数栈上分配 `> 512 B` 局部数组（如 `2 KB` 掩码表），平常路径不报错，一旦触发深层多参数冷回退即顶穿栈底，硬件上报 **`errcode:(0, 0x8000, 0) The scalar instruction accesses an invalid GM address`（`retCode=0x31`）**。若主机测试程序未检查 `aclrtSynchronizeStream` 返回码，会被静默表现为全 `0.0` 输出！
- **铁律**：
  1. 热函数栈上严禁分配 `> 512 B` 局部数组；大表直接复用片上 UB（`PIPE_S` 写后 `PIPE_S` 读零同步、0 字节栈、比 GM 栈更快）；`bool[64]` 用单寄存器 `uint64_t` 位图替代；
  2. 所有自研 C++ 压测/对拍程序**必须强检查 `aclrtSynchronizeStream` 返回码**并启用输出缓冲预毒化。

### [HW-005] AIV 手动硬件事件仅 `EVENT_ID0` / `EVENT_ID1` 可靠 (`[L2 跨题铁律]` | 来源: 01-ConcatD §7.3, 03-CTCLossV2)
- **实测结论**：CANN 9.1.0 AIV 上使用 `EVENT_ID2` / `EVENT_ID3` 时，`SetFlag/WaitFlag<HardEvent::MTE3_MTE2>` **静默失效且不报错**，导致双缓冲或连续段搬运踩踏数据（单输入全对、多输入整体错位）。
- **铁律**：手动 `SetFlag`/`WaitFlag` 全线严格限定使用 **`EVENT_ID0` / `EVENT_ID1`**。

### [HW-006] 跨流水显式同步与 `SyncAll()` 后标量缓存一致性铁律 (`[L2 跨题铁律]` | 来源: 02-ConfusionTransposeD, 03-CTCLossV2)
- **规则 1**：`PipeBarrier<PIPE_ALL>` **对 MTE ↔ Scalar 之间不生效**！跨流水必须显式配对 `HardEvent`：`MTE2_S`、`V_S`、`S_V`、`V_MTE3`、`MTE3_V`、`S_MTE2`、`MTE3_MTE2`。
- **规则 2**：**`SyncAll()` 之后严禁用 `wsGm.GetValue(...)` 标量读跨核共享 workspace**（910B 标量 D-cache 不保证跨核一致，会读到脏值），必须走 **MTE2 `DataCopyPad`** 搬入 UB 再读。
- **规则 3**：多样本/多迭代循环复用 UB 输入槽（如 `labelsUb`）或异步 `MTE3` 写标量时，必须隔离独占槽位并在复用前补齐 `S_MTE2` / `MTE3_S`（严防首样本提前 `continue` 导致 `EVENT_ID0` 未置位而死锁 `507034`）。
- **规则 4**：同一 `PIPE_V` 内的依赖链（如 `WholeReduceMax/Min` 后紧跟 `Add` 消费其输出）必须插入显式 `PipeBarrier<PIPE_V>()`，不可省略。

### [HW-007] UB 16 Bank Group（`512 B` 周期）冲突与奇步长错位法 (`[L2 跨题铁律]` | 来源: 02-ConfusionTransposeD, 03-CTCLossV2 R2/R4/R5)
- **硬件结构**：910B UB 为 `16 Banks × 32 B = 512 B` 周期。当相邻工作区步长为 `256 B` / `512 B` / `1024 B` / `2048 B` 时，双操作数向量指令易命中同一 Bank Group。
- **解法**：使用与 16 互质的 Bank-Group 偏移——如 **`+32 B`（+8 floats，适合流式多缓冲）**、**`288 B`（72 floats）** 或对整块工作区偏移 **`+256 B`（+8 Bank Groups）**，实测可将 `aiv_vec_bankgroup_cflt_ratio` 压至 `<= 0.005`。
- **注意权衡**：在多样本紧凑路径中，若引入 `+32 B` 破坏对齐跨步且原 `bg_cf` 已 `< 0.02`，需用 `msprof` A/B 实测净收益决定是否保留（见 `NEG-010`）。

### [HW-008] `ICachePreLoad(2)` 的 `get_pc()` 放置定律 (`[L1 单题实测]` | 来源: 03-CTCLossV2 R4)
- **源码实证**：`dav_c220/kernel_operator_cache_impl.h` 中 `ICachePreLoad` 基于**当前函数 `get_pc()`**。放在 292 B `__global__` 壳体中完全无法预取 `noinline` 热体；移入单发短微内核内部后，冷启动 `first3` 稳定下降 **`-0.50..-0.85 µs`**。
- **适用边界**：仅用于**极短单发微内核**；在多组长循环核内放 `ICachePreLoad` 会倒增 `+0.7 µs` 额外开销。

### [HW-009] `Compares` 256B 对齐硬约束 & `ReduceMax/Min` 255-Repeat 上限 (`[L2 跨题铁律]` | 来源: 03-CTCLossV2, 07-PReluGradUpdate)
- **`Compares`/`Compare`**：`count * sizeof(T)` 必须是 **256 B 的整数倍**；Debug 有断言但 **Release 不检查，直接产出垃圾掩码**！修法：`nCmp` 与 Host `ubFactor` 向上对齐至 `128` 元素（fp32=512B, fp16/bf16=256B），后续 `Select`/`Mul`/`Cast` 仍用真实 `count`。
- **`ReduceMax`/`ReduceMin`**：单次调用不得超过 **255 repeats（`16,320` floats）**；并发双归约时工作缓冲区至少间隔 **`256` floats**，避免中间归约结果踩踏。

### [HW-010] `bisheng` `bf16` 标量转换不支持与绕过写法 (`[L1 单题实测]` | 来源: 07-PReluGradUpdate)
- **现象**：在核内对 `bfloat16_t` 做标量类型转换（包括 `DataCopyPadExtParams<bfloat16_t>` 默认成员初始化 `paddingValue = 0`）会触发编译器后端崩溃 **`fatal error: error in backend: not support bf16 type cast`**（向量 `Cast` 正常）。
- **绕过写法**：构造标量零用 `union { uint16_t u; bfloat16_t b; }`；标量 `bf16 -> fp32` 经原始位模式 `uint32_t(u16) << 16` 按 `float` 解释。

### [HW-011] 4B 对齐 `Gather` `srcBaseOffset` + 1D Slab DMA + 1-Shot 2D MTE3 掩码 (`[L1 单题实测]` | 来源: 03-CTCLossV2 R4/R5)
- **读侧**：910B `Gather(dst, src, offset, srcBaseOffset, ...)` 原生支持 **4B 对齐字节偏移**。小张量在非 8 对齐时可合并为 **1 次 1D 连续 `DataCopyPad`** 搬入 UB，用 `srcBaseOffset` 直接寻址（`m2` 由 `0.81 -> 0.18 µs`）。
- **写侧**：`dav_c220` MTE3 `DataCopyPad` 硬件原生支持 **4B 字节使能掩码**，可将逐行 `Gather` + 标量循环写出替换为 **单次 2D `DataCopyPad`**，大幅削减 `aiv_scalar_time`（`-10.8..-33.5 µs`）。

### [HW-012] `PIPE_S` UB 标量写惩罚 vs `PIPE_V` `Duplicate` (`[L1 单题实测]` | 来源: 03-CTCLossV2 R7)
- **实测结论**：`dav_c220` 上单次 UB 标量写停顿约 `~4.5 cycles`。对整段索引表用 `PIPE_S` 循环写反而比 `PIPE_V` `Duplicate` + 少量标量补丁慢 `+0.20..+0.42 µs`。
- **平衡点**：成片初始化走 `PIPE_V` `Duplicate`；但**严禁在长 `Duplicate(largeBuf)` 之后对小数组做 `Duplicate` + `WaitFlag<V_S>`**，否则 `PIPE_S` 会被长向量初始化卡死（`+0.40 µs`），小表直接与大 `Duplicate`/`MTE2` 并行标量初始化最快。

### [HW-013] 多 dtype 笛卡尔积用 `DataTypeForBinQuery` 收敛二进制 (`[L1 单题实测]` | 来源: 09-StridedSliceGrad)
- **现象**：当多个索引/数据输入各自独立支持多种 dtype（如 4 个索引 × 14 种数据 = 224 组合）时，逐列编译必然导致平台编译超时。
- **解法**：`op_def` 用 `.DataTypeList(...)` 声明完整合法组合，同时配合 `.DataTypeForBinQuery()` 将等价位宽映射到代表 dtype（收敛为 1–2 份二进制），Kernel 侧按字宽模板（如 `uint8_t`/`uint32_t`）+ `tiling` 标记位分发。

### [HW-014] HBM 扇区读放大交界点与 `inCacheRows` MTE2 饥饿平衡 (`[L1 单题实测]` | 来源: 03-CTCLossV2 R4/R5/R8)
- **稀疏 vs 稠密读交界**：在词表/列宽中等（如 `C = 256..2048, S = 32..48`）且访问索引随机分布时，逐列小包 `DataCopyPad` 触发数十次分散 128B–512B DRAM 扇区请求，实际流量反为整行聚合稠密读的 `3×`；真实随机索引下仅在 **`C >= 2048 && C > (S + 1) * 48`** 时稀疏读才净胜。
- **防 MTE2 饥饿**：UB 切分切忌让输出缓存 `stageRows` 吃干 95%+ UB 而把输入缓存 `inCacheRows` 压扁到 `<= 13` 行（会触发数十次同步停顿）；适当放宽 `minInRows`（如 `32/16/8`）换取 Ping-Pong 满速预取，实测可令 `aiv_mte2_time` 暴降 **4.2×**。

### [HW-015] `noinline` 冷兜底路径禁止 `CreateVecIndex` 与按值传递 `LocalTensor` (`[L1 单题实测]` | 来源: 06-PadV3Grad R8)
- **现象与根因**：在 Zero-`TPipe` 热微内核与 `noinline` `TPipe` 冷兜底共存的混合架构中，冷路径内调用依赖 `GetTPipePtr()` 的 `CreateVecIndex` 并按值传递 `LocalTensor`（如 `WidePeriodicIndex(LocalTensor<uint32_t> idx, ...)`），在宽周期场景实测直接触发 **`ACL error 507035`**（`t_5000_100_400_circular`）与确定性 52 元素静默漏算（`e15_1d_big_circ`）。
- **铁律**：全仓清除 `CreateVecIndex` 改用纯整数索引偏移填充 + `LocalTensor&` 引用传递，且 `noinline` 冷兜底直接透传 `const __gm__ TilingData*` 避免栈上额外复制 256B 结构体；清理后 327/327 预毒化用例全绿且 `WideRows` 体积由 `9,112 B` 降至 `6,304 B`。

### [HW-016] 910B 2D `DataCopyPad` MTE3 带 `srcStride > 0` 或窄行非对齐写出触发 `6.6×–7.6×` 慢速陷阱 (`[L1 单题实测]` | 来源: 06-PadV3Grad R10)
- **现象**：在 `float16` 原生计算路径中直接从带 UB 行间隔的 `buf<half>` 发 2D `DataCopyPad`（`srcStride = outSrcGapBlks > 0`）写出时，`p02_b2_ref4d_f16` 的 `aiv_mte3_time` 从 `0.13` 暴涨至 **`0.86 µs (6.6×)`**，`q00_f16_128_ref` 从 `0.65` 暴涨至 **`4.97 µs (7.6×)`**；同理窄行非 32B 对齐 `float32`（`r16_tall_thin`, `W_out=12`）2D 写出 `mte3` 高达 `25.49 µs`。
- **生效动作**：对带 UB gap 的 `float16/bfloat16` 或窄行非 32B 对齐 `float32`（`W_out <= 32`），先在 UB 内通过紧凑 `Cast` 或 `Gather` 打包为连续 1D 缓冲，再用 `blockCount = 1` 的 1D `DataCopyPad` 写出（冷打包索引构造函数标 `template<int=0> __attribute__((noinline))` 避免重复符号与 L1I 膨胀）。
- **验证成果**：`p02_b2_ref4d_f16` 回降至 `2.89 µs (1.22×)`、`r16_tall_thin` 从 `82.51` 降至 `51.71 µs (1.60×)`。

### [HW-017] 910B 窄行 2D MTE2 `dstStride` 悬崖（`6×–20×`）与 UB 1D 打包单块边界 (`[L1 单题实测]` | 来源: 06-PadV3Grad R11)
- **窄行 2D MTE2 悬崖**：对窄宽长高平面（如 `512×16`，单行 `32B` f16 / `64B` f32、`blockCount = 240`）发带 `dstStride > 0` 的 2D `DataCopyPad` MTE2 加载，实测 `f16` 仅跑出 `80 GB/s`（`mte2 = 24.83 µs`）、`f32` 仅 `310 GB/s`（`mte2 = 12.90 µs`）；改用 `blockCount = 1` 的 1D 连续 `DataCopyPad` 加载 + UB 内 1D `Gather` 打包折叠后，`mte2` 暴降至 **`1.67–1.95 µs`**（`6.6×–14.9×`），端到端提速 **`3.75×–6.76×`**。
- **UB 1D 打包单块边界**：用 `Copy`（对齐 `f32`）或 `Gather`（非对齐 `f32/f16`）在 UB 内打包转 1D MTE3 写出，**仅在单块整平面（`packH == storeH`）且 `W_out <= 256`（Copy）/ `<= 64`（Gather）时净胜**（`+7%~+19%`）；一旦分多块循环（如 `124×124` 拆 8 块 `packH=16`），块间 `V_MTE3 -> MTE3_V` 串行刷管线与额外 `Gather` 向量开销会反超 MTE3 省下的时间（`s10` 反慢 `0.79×`）。
- **步长倍增 WAR 坑**：用 `Add(stp[cnt], stp, stp)` 与原地 `Add(stp, stp, stp)` 做掩码索引倍增时，两指令之间**必加 `PipeBarrier<PIPE_V>()`**，否则首元素（`w=0`）出现 WAR 覆盖。

### [HW-018] 910B 非零 `srcStride` 2D MTE2 突发破碎、`vgather` 占位哨兵 Bank 冲突与 `TransDataTo5HD` 适用边界 (`[L1 单题实测]` | 来源: 06-PadV3Grad R12)
- **非零 `srcStride` 2D MTE2 突发破碎**：对 2D 裁切场景（如 `128×128 -> 96×96` f32，`srcStride = 128 B`），2D `DataCopyPad` 会把突发拆成逐行 `384 B` 小事务导致 `mte2 = 7.31 µs`（比同字节数 1D 读慢 `3.5×`）。当 `W_in/W_out/frontW` 均 32B 对齐且 `W_in <= 2 * W_out` 时，改为 **1D 整行突发读 + UB `Copy<uint32_t>` 裁切 + 1D 突发写**（跨 f32/f16/bf16 通用），实测 `mte2` 降至 `1.64 µs`（`4.3×`），端到端提速 **`1.80×–1.96×`**（`p12_const_big` `17.46 -> 9.72 µs`）。
- **窄行非对齐 2D MTE3 `21×` 悬崖与单 `Gather` 直采转置**：对窄宽非 32B 对齐写出（如 `W_out = 12`，`48B` f32 / `24B` f16，即使 `srcStride = 0`），2D `DataCopyPad` MTE3 仍暴涨至 **`27.48–36.00 µs`**（vs 1D MTE3 `1.09 µs` = `21×–30×`）；在 `TallThin1D` 上采用「正向 `TransDataTo5HD<float>` → 转置域 `Add` 折叠 → 单次 `Gather` 直接从 `transUb` 采为 1D 连续输出 → 1D MTE3」可同时省掉逆转置并彻底避开 2D MTE3 悬崖（`s06` `1.59×`、`vec 10.70 -> 5.20 µs`）。
- **`TransDataTo5HD<float>` 适用边界与 `vgather` 8-Bank 哨兵分散**：在宽平面边界折叠上，`TransDataTo5HD<float>` 固定构址与转置延迟高于单次 `Gather`（`reflect` 反慢 `0.72×–0.87×`），且内联进多分支引擎易冲破 16KB L1I（`21.4 KB`）；而在 `vgather` 索引表中将占位哨兵由全 `0` 改为 `(u & 7u) * 4u`（分散到已清零的 8 个哨兵元素）与在 `edge` 场景利用 `leftPad` 零填充直接原位 `WholeReduceSum` 可稳定低成本提速 `1.08×–1.34×`。

### [HW-019] 910B L1I 16 KB 组冲突与链接器首引用函数排布律 (`[L1 单题实测]` | 来源: 06-PadV3Grad R13)
- **现象与实测铁证**：当热引擎（如 `RunPlanar2D` `8.4 KB`）在其内循环中高频调用某 `noinline` 辅助函数（如 `LoadOuterPlaneSum` `1.1 KB`）时，若在热引擎**函数头部**新增对大型冷路径 `noinline` 函数（如 `RunPlanar2DSlow` `6.2 KB`）的早返回调用，链接器按首次引用顺序将冷函数插入两者之间，使 `LoadOuterPlaneSum` 与 `RunPlanar2D` 间距由 `< 14 KB` 被推至 **`19,880 B > 16,384 B`**（`0xaf14 - 0x616c`），两者的热代码段在 16 KB L1I 中同组映射冲突，导致完全未改动的外维路径 `r00/r01/r02/q07/r10` 稳定回退 **`-13%..-23%`**。
- **生效铁律**：热引擎内对冷 `noinline` 委托函数的引用必须统一置于**函数最末尾**（放在所有热循环调用之后，必要时用 `if (...) goto cold_tail;` 延迟跳转），确保热调用者与高频内循环被调者总跨度 `< 16 KB`；调整后 `LoadOuterPlaneSum` 回归紧邻，`EX-62` 几何均值当场由 `0.954×` 恢复至 **`1.053×`**（`q07 0.80×→1.11×`、`r00 0.76×→1.08×`、`r01 0.77×→1.06×`）。

### [HW-020] `dav_c220` 标量 64 位软件除法与大面积 `SetValue` 建表悬崖 (`[L1 单题实测]` | 来源: 06-PadV3Grad R13)
- **64 位软件除法陷阱**：在标量建表嵌套循环中调用含 `int64_t` `%`/`/` 的地址映射函数（每次 4 次 `__divdi3`/`__moddi3` ≈ 600 cycles），几百次调用即可吃掉 **`22–34 µs`**（占整核耗时 85%–95%）。对 UB 级有限维度（`<= 2048`）改为纯 `int32_t` `while` 加减折返 + 轴查表预计算（栈数组 `< 512 B`）可把计算开销压低 `~100×`。
- **`SetValue` 逐写悬崖与向量化替代**：标量逐元素 `LocalTensor::SetValue()` 每次经标量-UB 总线约耗 `9–15 ns`，`2,300` 次写表即耗 `~20 µs`；改为 `PIPE_V` `Duplicate(0)` 清底 + 仅对有效边界项写表 + `Adds` 行/平面倍增 + `And<uint16_t>` 零哨兵掩码（兼顾 IEEE-754 `NaN` 零污染），实测将高 batch 批处理与多折建表 `scl` 压减 `2×–4×`（`t01` `0.54×→1.30×`、`t00` `1.70×→2.64×`）。
- **C++ Lambda 与 `V_MTE2` 收尾铁律**：Ascend C `__aicore__` 函数内的 C++ lambda 默认具 `__host__` 属性不可调内置指令，必须改为 `__aicore__ inline` 辅助函数；跨步循环中 `PIPE_V` 读 `buf` 后、下一轮 `PIPE_MTE2` 覆写 `buf` 前必须显式 `V_MTE2` 同步（`MTE3_V` 仅阻断 `V` 不阻断 `MTE2`），且所有 `SetFlag<V_MTE2>(0/1)` 必须在 epilogue 全量配对 `WaitFlag`。

### [HW-021] Ping-Pong 双槽内嵌 Helper 禁硬编码 `EVENT_ID0` 与宽非对齐 `GatherPack` 吞吐拐点 (`[L1 单题实测]` | 来源: 06-PadV3Grad R14)
- **Ping-Pong `EVENT_ID` 串号竞争（隐蔽型数据竞态）**：当外层主循环用 `slot = iter & 1` 对 `V_MTE2(0/1)` / `MTE2_V(0/1)` 做 Ping-Pong 时，若循环内调用的辅助函数（如 `FoldTallThinUnalignedHalo`）对内部临时缓冲硬编码 `SetFlag/WaitFlag<V_MTE2>(0)`，在奇数迭代（`slot = 1`）时 `V_MTE2(0)` 正挂着前一迭代留给 `nextSlot = 0` 预取的未消费信号，导致辅助函数 `WaitFlag<V_MTE2>(0)` 错误吞掉外层信号并提前放行下一次 `MTE2` 覆写尚未 `Gather` 完的 UB（平时可能被标量建表掩盖，一旦建表提速立刻暴露为奇数平面随机错值）。**铁律**：Ping-Pong 循环内所有子同步必须透传当前空闲的 `slot` 作为 `event_t`，严禁硬编码 `0`。
- **宽非对齐 `GatherPack` 吞吐拐点与 `noinline` 双次内联防爆**：`dav_c220` 上 `Gather` 吞吐远低于 `Copy`，用 `Gather` 打包非对齐行转 1D MTE3 在窄/小面（`W_out <= 64`，如 `12×12`、`28×28`）净赚 `1.17×–1.53×`（`m3` 暴降 `3×`）；但在宽非对齐大面（`W_out = 124`, `15K` 元素）虽将 `m3` 由 `11.04` 压至 `1.96 µs`，`Gather` 自身令 `vec` 暴涨 `+5.55 µs` 且挤掉输入 Ping-Pong 反致净亏（`0.88×`）。同时，循环内被多处调用的中型辅助函数若标 `inline` 重复展开，会使主函数跨过 `13.9 KB` 引发 `aiv_icache_miss_rate = 0.011` 抵消标量收益，改为 `noinline` 即可归零 `icache_miss`。
