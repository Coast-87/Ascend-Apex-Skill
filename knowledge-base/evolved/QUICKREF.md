# Ascend Apex 执行速查卡（`QUICKREF.md` · 910B `dav_c220` / CANN 9.1.0）

> **用途**：日常开发与 `query-dir` 精准切片的单一速查索引（100% 覆盖 Layer 1 全部 69 条实证条目，零删减）。完整证据与边界按 ID 查阅对应原文。

---

## 一、覆写铁律（`overrides.md` · 优先级高于 Layer 0）

| ID | 级别 | 触发条件 / 生效动作（一句话可执行规则） |
|---|---|---|
| `OVR-001` | L2 | 含 `SyncAll`/FFTS+ 强制 `MIX_AIV_1_0` + `SetSyncBaseAddr(0)`（免 `507035`）；纯 AIV 无同步核默认 `AIV_ONLY`，经单变量 A/B 裁决（06 题 `MIX` 反退 `0.964×`） |
| `OVR-002` | L2 | 低延迟/`SCALAR_BOUND` 拆独立 `tilingKey` Zero-`TPipe` 静态 UB 视图（禁裸 `__ubuf__`、禁 `CreateVecIndex`/高层 `Reduce`/TSCM `DataCopy`） |
| `OVR-003` | L2 | 延迟敏感路径 `reinterpret_cast<const __gm__ TilingData*>(tiling)` 直读，省 `~0.5–1.35 µs`（保留 `REGISTER_TILING_DEFAULT`） |
| `OVR-004` | L2 | 确认连续输入时去掉 `op_def` 冗余 `.AutoContiguous()`（省 `~5 µs` / -20% 端到端） |
| `OVR-005` | L2 | 严禁 Host `TilingFunc` 用 `thread_local` 缓存平台信息（平台 5/5 RE）；每次实时 `PlatformAscendC` 查询 |
| `OVR-006` | L2 | 禁无保护 Host `InputsDataDependency`/`GetInputTensor()` 读值（防 `561002`/`SIGSEGV`）；仅允许 `ValueDepend(OPTIONAL)` + `nullptr` 判空并保完整核内回退 |

---

## 二、910B (`dav_c220`) 硬件与编译器铁律（`hardware-laws.md`）

| ID | 级别 | 症状 / 触发条件 | 强制动作 / 数值红线 |
|---|---|---|---|
| `HW-001` | L2 | `vec` 虚胖 `+15%..+27%` | 整段热循环体抽 `noinline`；**严禁按值传 `LocalTensor`**，**严禁高频内循环调 `noinline`** |
| `HW-002` | L2 | `vec/scl` 不动但 `mte2` 突增、`icache_miss` 2–3× | 所有热函数严守 **`< 16,384 B`**（`check_l1i_budget.py`），冷分支抽 `noinline` |
| `HW-003` | L2 | 含 `Select(VSEL_TENSOR_SCALAR_MODE)` 尾部覆写/`0x7f7fffff` | UB 上限锁死 **`ubSize - 8192`（`< 184 KB`）** |
| `HW-004` | L2 | `retCode=0x31` / `(0, 0x8000, 0)` / 静默全 0 | 910B 栈仅 2–4 KB；热函数栈禁 `> 512 B` 局部数组（大表放 UB，`bool[64]` 用 `uint64_t`）；必检 `aclrtSynchronizeStream` |
| `HW-005` | L2 | 多输入/双缓冲静默数据错位 | AIV 手动 `SetFlag/WaitFlag` **仅用 `EVENT_ID0` / `EVENT_ID1`**（`ID2/3` 静默失效） |
| `HW-006` | L2 | `507034` / 300s 死锁 / `SyncAll` 读脏值 | `PipeBarrier<PIPE_ALL>` 不管 MTE↔Scalar；`SyncAll` 后必走 MTE2 读共享 GM；`WholeReduce` 后必接 `PipeBarrier<PIPE_V>` |
| `HW-007` | L2 | `bankgroup_cflt > 0.05` | UB 512 B 周期（16×32B）；相邻工作区错开奇步长 `+32 B` / `288 B` / `+256 B` |
| `HW-008` | L1 | 极短单发微核冷启动 `first3` 偏高 | `ICachePreLoad(2)` 放进短微核热体内部（依 `get_pc()`）；长循环核禁用 |
| `HW-009` | L2 | Release 掩码出垃圾 / 多归约踩踏 | `Compares` `count*sizeof(T)` 必为 **256B 倍数**；`ReduceMax/Min` `<= 255` repeats 且 scratch 隔 `>= 256` floats |
| `HW-010` | L1 | `not support bf16 type cast` 后端崩 | 核内禁 `bf16` 标量 cast（含 `DataCopyPadExtParams` 默认 0）；用 `union{uint16_t; bfloat16_t}` / `u16 << 16` |
| `HW-011` | L1 | 小张量碎读 / 逐行标量写出慢 | 读侧 1D Slab `DataCopyPad` + 4B `Gather(srcBaseOffset)`；写侧改 1-Shot 2D `DataCopyPad` |
| `HW-012` | L1 | 标量建小表慢（`~4.5 cycles`/写） | 成片初始化走 `Duplicate`；但禁在长 `Duplicate(large)` 后对小表 `Duplicate + WaitFlag<V_S>` |
| `HW-013` | L1 | 多 dtype 笛卡尔积编译超时 | `op_def` 用 `.DataTypeForBinQuery()` 按位宽收敛为 1–2 份二进制，Kernel 按字宽模板分发 |
| `HW-014` | L1 | 随机索引 `mte2` 读放大 / 饥饿 | 稀疏读仅 `C >= 2048 && C > (S+1)*48` 净胜；放宽 `minInRows` 防 `stageRows` 挤扁输入 Ping-Pong |
| `HW-015` | L1 | Zero-`TPipe` 混合 `noinline` 冷兜底报 `507035`/漏算 | 全仓清除 `CreateVecIndex`、禁值传 `LocalTensor`，冷兜底透传 `const __gm__ TilingData*` |
| `HW-016` | L1 | 2D MTE3 `srcStride > 0` 或窄非对齐慢 `6.6×–7.6×` | f16/bf16 带 gap 或 `W_out <= 32` 非对齐 f32：先 UB 紧凑 `Cast`/`Gather` 打成 1D 再 1D `DataCopyPad` 写出 |
| `HW-017` | L1 | 窄行 2D MTE2 `dstStride` 慢 `6×–20×` / 倍增首元素错 | 改 1D 连续 MTE2 + UB `Gather` 折叠；UB 1D 打包仅单块整平面且 `W_out <= 256(Copy)/64(Gather)` 净胜；倍增 `Add` 间必加 `PipeBarrier<PIPE_V>` |
| `HW-018` | L1 | 2D 裁切 `srcStride>0` 突发破碎 / 窄非对齐 MTE3 `21×` | 对齐裁切改 1D 读 + `Copy<uint32_t>` 裁切；窄非对齐用 `TransDataTo5HD` + 单 `Gather` 转 1D MTE3；`vgather` 占位哨兵 `(u&7)*4` 避 Bank 冲突 |
| `HW-019` | L1 | 未改动的旧热路径莫名倒退 `-13%..-23%` | **L1I 组冲突 & 链接器排布律**：热引擎内冷 `noinline` 委托必须放**函数最末尾**（`goto cold_tail`），确保热调用者与内循环被调者间距 `< 16 KB` |
| `HW-020` | L1 | 标量建表占 85%+ 耗时 / lambda 编不过 / 跨步覆写 | 禁循环内 `int64_t` `%`/`/`（`__divdi3` 600 cycles），改 `int32_t` 预计算；大面积 `SetValue` 改 `Duplicate`+`Adds`+`And<uint16_t>`；禁 `__host__` lambda；`V_MTE2` 必配对 epilogue |
| `HW-021` | L1 | Ping-Pong 奇数迭代随机错值 / 宽非对齐 `GatherPack` 反慢 | Ping-Pong 内部 Helper **禁硬编码 `EVENT_ID0`**，必须透传空闲 `slot`；`GatherPack` 拐点 `W_out <= 64`（宽面反慢 `0.88×`）；多处调用中型 Helper 标 `noinline` 防双次内联 `icache_miss` |

---

## 三、评测法医与平台坑位（`judge-forensics.md`）

| ID | 核心结论（L2 跨题铁律） |
|---|---|
| `JF-001` | 平台 `time`/`best_time` 单位是 **微秒（`µs`）**、`msprof` 3 次均值，绝非 `ms`；开工先跑 `samples/case.json` 锚定量级 |
| `JF-002` | `hid45_avg = (50*total - 5*vis_avg)/45`；公涨隐跌 = 分布盲区重仓回退；本地暴涨隐微涨 = 低权重调度（立刻剪枝） |
| `JF-003` | `best_time` 动态漂移且有 `±1.5` 分噪声；纵向看 `vis_sum(µs)` 与闲置卡背靠背 `msprof`；`latest` 计分提测前必备份 + 用户同意 |
| `JF-004` | 先读 `ref-tbe/` 提取硬件硬上界与特殊值语义；用真机 `aclopCompileAndExecute` 跑原 TBE 做黄金对拍与性能口径 |
| `JF-005` | 只读模板一字不改；显式验 `ASCEND_CUSTOM_OPP_PATH` 防静默回退；`source cann-9.1.0/set_env.sh`；禁调试宏残留；无 tty 禁跑 `login.sh` |
| `JF-006` | 本地独立进程 `first3` 冷启动/ICache 收益在线上仅折算 `~0.2×`；提测必以 `warm` + X-Ray 预期提分 $S_B\cdot(r_w-1)$ 为主判据 |

---

## 四、负优化黑名单速查（`negative-blacklist.md`）

- **`[HARD_BAN]` 全局硬禁区（跨所有 910B 题一律禁止）**：
  - `NEG-001` 跨核同步用 `AIV_ONLY` · `NEG-002` Host `Tiling` 用 `thread_local` · `NEG-003` 热函数破 `16,384 B` L1I
  - `NEG-004` 热函数栈 `> 512 B` 局部数组 · `NEG-005` 手动事件用 `EVENT_ID2/3` 或 `SyncAll` 后标量读 GM · `NEG-006` 高频内循环每步调 `noinline`
- **`[CONDITIONAL_WARN]` 条件警示（括号内为跨题可能反转条件）**：
  - `NEG-C01` `MulAddDst` 替 `Add+Mul`（单 repeat `<= 64` 屏障受限微核可反转）
  - `NEG-C02` 内循环周期 `V_S`（仅外层 `<= 2–4` 次且能跳过 80%+ 大块计算）
  - `NEG-C03` 固定硬编码投机缩放（仅数学定义严格有界输入）
  - `NEG-C04` `fastdiv` 膨胀 Tiling 元数据（不扩 Tiling 结构的高频除模可复验）
  - `NEG-C05` 标量读前发满核大包 `MTE2`（元数据同走 `MTE2` 并发预取即正收益）
  - `NEG-C06` 长 `Duplicate` 后小表 `Duplicate+V_S`（无前序长向量且 `> 32` 元素）
  - `NEG-C07` 单块可装下仍拆半乒乓（`MTE_BOUND` 且迭代块 `>= 3` 必正收益）
  - `NEG-C08` 中小列宽随机索引盲走稀疏读（`C >= 2048 && C > (S+1)*48` 或高局部性）
  - `NEG-C09` 拆半向量降 `Exp` 次数（纯 `VEC_BOUND`、`rep >= 4` 且不溢寄存器）
  - `NEG-C10` 少平面（`planes ∈ [2..12]`）单核串行循环（合并为单次 1D 突发 + 单轮向量批算才可反转）

---

## 五、算子族高杠杆模式索引（`families/*.md`）

- **`dp-recurrence-scan`**：`PAT-DP-001` 多维 `tilingKey` 分治 · `PAT-DP-002` 可达性消右界/Phase A 掩码 · `PAT-DP-003` 全 `PIPE_V` 无 `V_S` `specVecMid`（保留 `+1.1f`） · `PAT-DP-004` 64-Lane 融合打包 + 奇偶核门槛 · `PAT-DP-005` `TemporalSplit` 因果单侧 Halo + 后置写回 · `PAT-DP-NEG` 本族反例
- **`memory-layout`**：`PAT-MEM-001` 连续轴合并 + 2D DMA · `PAT-MEM-002` 64×64 Tile + 32B 间隔 + 6 次倍增索引 · `PAT-MEM-003` 数据依赖计划下沉 UB + `DataTypeForBinQuery` · `PAT-MEM-004` `750–976 GB/s` 物理地板止损线 · `PAT-MEM-005` `FRACTAL_NZ` 与预毒化对拍 · `PAT-MEM-006` 2D 原地折叠 + `leftPadding` 32B 对齐 + 三级流水 · `PAT-MEM-007` 多平面核数法则/少平面 Strip/全负 Pad 等价 · `PAT-MEM-008` CL0 64B 热字段压缩 + Cycle-0 1D 预取 + `TallThin1D` + `W_out==1` 规约
- **`elementwise-quant`**：`PAT-EW-001` 广播/周期权重快路径 · `PAT-EW-002` 外列 Tile 内 Scatter 复用 scale/zp · `PAT-EW-003` `zero_point` 在 `CAST_RINT` 前 + `Compares`/`bf16` 防雷 · `PAT-EW-004` 去 `.AutoContiguous()` 剥离框架地板
- **`reduction-norm`**：`PAT-RED-001` 归约轴分层路由（UB 常驻 / 分块跨步 / 跨核） · `PAT-RED-002` 910B 归约硬约束（184 KB / 255 repeats / 256B 对齐）
