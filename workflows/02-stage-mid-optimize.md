# 阶段【中】：1 → 100 法医式性能优化闭环

> **准入条件**：本题已在 CANNJudge 取得基线 `Pass`，且 `plateau_streak < 3`（若 `>= 3` 必须立即转 [04-bottleneck-breaker.md](./04-bottleneck-breaker.md)）。
> **核心理念**：绝不盲调参数！遵循 **「先量级校准 → 再硬件定性 → 查黑名单防回踩 → L0–L3 分层打击 → 反盲区受控 A/B → 硬门禁验收」**。

---

## Step 1：O(1) 开工查询与防线 1 事前拦偏（30 秒避坑）
1. **1 条命令取代读 6 份长文**：执行 `kb_manager.py query-dir --op-dir <op-dir> [--use-hub]`，直接拿到 Top-1 主攻方向、已剪枝禁区（`SATURATED`/`PRUNED_LOW_WEIGHT`/`DEAD_END`）以及命中的精准规则切片（或扫一页 [QUICKREF.md](../knowledge-base/evolved/QUICKREF.md)）；
2. **防线 1 事前靶向拦偏**：动工前先用 `query-dir --check-dir <dir_id> --dur-us <dur> --floor-us <floor> --planned-action "<动作>"` 确认目标未贴地板（`>= 1.15×`）、未超 `ref-tbe` 上界且与 `msprof` 主瓶颈一致；
3. 命中 **`[HARD_BAN]`** 直接否决；命中 **`[CONDITIONAL_WARN]`** 仅在满足反转条件时允许单变量 A/B 复验。

## Step 2：`msprof` 硬件瓶颈定性（拒绝 `wall_us` 幻觉）
1. **测绘底噪**：先建立空核启动地板（910B 约 `1.08–2.9 µs` 小核、`~5.6 µs` 满核）及理论 HBM 带宽上限（`~800–976 GB/s`），避免在已贴地板的场景空耗。
2. **标准采集口径**：
   - 必须在**闲置 NPU** 上运行背靠背 A/B，且**每次 `msprof` 必须以 dummy warmup shape 开头**；单次 `msprof` 用例数超过 16 时必须按 `<= 16` 分批采集（防 `sample.json` 截断）；
   - 同时记录 **`warm`（稳态均值，作为主判据）** 与 **`first3`（冷启动前 3 次均值，仅作辅助诊断）**；注意本地独立进程 `first3` 对冷 I-Cache 收益存在约 `5×` 虚高（线上折算率 `~0.2×`，见 `JF-006`），**严禁单靠 `first3` 达标放行提测**；
   - 必采指标：`Task Duration (dur)`、`aiv_vec_time`、`aiv_scalar_time`、`aiv_mte2_time`、`aiv_mte3_time`、`aiv_vec_bankgroup_cflt_ratio`、`aiv_icache_miss_rate`。
3. **症状 → 根因黄金映射表**：

| `msprof` 实测症状 | 直接定性 | 第一优先排查与打击手段 |
|---|---|---|
| `scl / dur > 50%` | **`SCALAR_BOUND`** | 拆巨石类为独立 `tilingKey` 微核（`OVR-002`）、直读 `__gm__` tiling（`OVR-003`）、去标量循环改向量批量掩码/1-Shot 2D 写出、减少跨流水同步 |
| `vec` 相对理论虚胖 `+15%..+27%` | **编译器 `PIPE_V` 保守调度** | 检查热向量循环是否直接内联在 `__global__` 中，按 `HW-001` 提取为 `noinline`（不传 `LocalTensor` 值参、不放内循环） |
| `vec/scl` 不动，唯独 `mte2` 突增 + `icache_miss_rate` 2–3× + 墙钟慢 `2–5 µs` | **16 KB L1I 悬崖** | 立即跑 `scripts/opt/check_l1i_budget.py` 查所有 `.o` 热函数是否超 `16,384 B`（`HW-002`），抽离冷路径为 `noinline` |
| `aiv_vec_bankgroup_cflt_ratio > 0.05` | **UB 16 Bank Group 冲突** | 调整相邻工作区步长为奇 Bank-Group 偏移（`+32 B` / `288 B` / `+256 B`，`HW-007`） |
| `mte2` 占比高 + 大量碎小包读 | **HBM 扇区读放大 / MTE2 饥饿** | 检查稀疏/稠密交界点与 `minInRows` 是否被 `stageRows` 挤扁（`HW-014`）；启用 1D Slab + Ping-Pong 双缓冲 |
| `dur` 仅 `3–5 µs` 且 `wall` 稳定 `~25 µs` | **框架/启动地板** | 先去 `.AutoContiguous()`（`OVR-004`）+ `ICachePreLoad(2)`（`HW-008`）+ 核数裁剪；若已贴近空核/原生 `aclnn`，切去优化隐藏中大 shape |

## Step 3：按「差距轨」分流打击（彻底告别 #300 → #50 慢爬）

在动工前先核对 `check_score.py --top 50` 或本地 vs 地板的 **`gap_ratio`**，严守三轨纪律：

### 轨 A：跃迁轨（Leapfrog — 排名 `#100+` 或 `gap_ratio > 1.8×`）
- **铁律：严禁微调！** 调小参数、抠零散指令、调微弱编译选项一律否决，**直接做 L0/L1 架构重构**；
- **强制理论硬账本门禁**：动笔前必须列出当前版 vs 目标版在主力 shape 上的 `GM 读写字节`、`跨流水 Sync 次数`、`Scalar 迭代步数` 理论降幅，**理论降幅 `< 1.8×` 的伪重构直接枪毙**；
- **本地正交打包跃迁**：把 3–4 个互不冲突的架构改造（如多核切分 + `if constexpr` shape 模板分流 + UB 驻留/双缓冲 + Cache Line 0 热字段 + 消标量同步）打包为一个大版本一次验证，要求本地主场景总提速 **`≥ 1.5×`** 才提测；若打包后退化或 WA，直接用 `bisect_tool.py --mode patch` 在本地 O(log N) 剥离坏项，绝不把试错搬到线上。

### 轨 B：定权轨（Target — 排名 `#50 ~ #100` 或 `1.25× ~ 1.8×`）
- **先定权、对齐真身，再出手**：先对照 `vis_avg` 与 `est_hid` 判断失分在公开还是隐藏；必要时按 [05-xray-bisect.md](./05-xray-bisect.md) 经用户授权打 2–4 针量化主力桶权重 $S_B$ 与调和耗时 $t_{\text{avg}}$，并核对本地基准与线上 $t_{\text{avg}}$ 量级一致后写回 `kb/directions.json`；
- 只集中优化占分前 1–2 的主力桶（要求主桶 **`warm` 提速 `≥ 1.15×–1.20×`**、预期线上提分 $\Delta\widehat{\text{hid}} \approx S_B \cdot (r_w - 1)$ 跨过当前分档门槛，且不拉慢非目标路径）。

### 轨 C：打磨轨（Polish — 进 `Top 50` 或 `gap_ratio < 1.25×`）
- 开放 L2/L3 精细打磨（`bisect_tool` 阈值二分、流水重叠、指令/L1I 压缩、Bank 冲突消除），坚持单变量受控 A/B；此时才启用 3-Strike 熔断防死磕。

**L0–L3 分层武器库索引**：
- **L0 入口与调度隔离**：按 shape 特征拆分多 `tilingKey` 编译期特化；热函数全守 `< 16 KB`；直读 `__gm__` tiling（热字段全放 Cache Line 0 前 32B，禁尾加未预取字段）；去 `.AutoContiguous()`；含 `SyncAll`/FFTS+ 用 `MIX_AIV_1_0` + `SetSyncBaseAddr(0)`，纯 AIV 无同步核默认 `AIV_ONLY` 并经单变量 A/B 裁决（`OVR-001`）；小核标量瓶颈可探测 `ValueDepend(OPTIONAL)` + `nullptr` 安全回退（`OVR-006`）。
- **L1 算法与数学降维**：加载对应算子族 `families/<archetype>.md`（如连续轴合并 / 周期权重 / 64-lane 打包 / 可达性消掩码 / 无 `V_S` 停顿 `PIPE_V` 投机线性域 / 因果单侧 Halo）。
- **L2 流水与访存拓扑**：Cycle-0 多路并发 `MTE2`（禁止在标量长度读前发全核 HBM 预取，`NEG-006`）；1D 连续 Slab + 4B `vgather`；异步 Ping-Pong 双缓冲 + `minInRows` 防饥饿；`SyncAll()` 后置写回重叠；1-Shot 2D `DataCopyPad`。
- **L3 编译器与微架构微调**：`noinline` 治 `PIPE_V`、`ICachePreLoad(2)` 放进单发短微核内部、`Select` 批量掩码、奇 Bank-Group 偏移、把栈上 `> 512 B` 数组移入片上 UB。

## Step 4：反盲区基准矩阵（严防“本地大涨、线上翻车”）
本地基准矩阵必须同时包含以下 5 类场景（缺一不可）：
1. **公开小 shape 锚点**（精确复刻 `samples/case.json` 及同类极小边界）；
2. **真实多数值分布**：同时测 `Uniform[0,1]`、`Uniform[-5,0]`、`randn`、`log_softmax(randn)`、宽动态跨度与极值尖峰（严禁只用单一分布，防 `NEG-004`）；
3. **真实随机索引 / 变长 / 混合退化批次**：严禁只用顺序递增索引/标签（防掩盖 MTE2 扇区放大，`NEG-013`）；
4. **奇偶核余数与多核边界**：覆盖 `N = 1`、`N < cores`、`N = cores`、`N = 3*cores + 余数`（防双样本打包奇数核断崖，`NEG-014`）；
5. **大词表 / 长轴 / 超大张量压力点**：覆盖 `ref-tbe` 硬件上界内的全谱系，不留调度切换缝隙。

## Step 5：高频快编、二分标定与 5 道硬门禁（全绿才可进阶段【下】）
- **高频内循环（快车道）**：日常迭代统一走 `scripts/opt/fast_ab.py`（自动串联 0 秒静态门禁 → 同步/单 Key 编译 → `msprof` `warm/first3` 7 维 A/B 表 → **防线 2 事中方向纠偏**并更新 `kb/directions.json`）。
- **O(log N) 二分加速**：
  - 崩溃 / 精度 WA：`bisect_tool.py --mode input` 秒缩最小复现、`--mode patch` 锁定罪魁改动；
  - 调度交界阈值（如 `C`/`K`/`W_out`）：`bisect_tool.py --mode threshold` 先 Bracket 粗扫确认反转（防跨 16 KB 悬崖）再局部二分，并直接回写 `tested_bounds` / 导出 Hub `scope` JSON；
  - 热函数近/超 16 KB 或未改路径倒退：`bisect_tool.py --mode code-size` 检查 `HW-002` 与 `HW-019` 链接排布。
- **放行提测的 5 道硬门禁**：
1. **构建与路径防回退**：`build.sh -j16 -e` 返回 `PASSED`，且显式确认 `ASCEND_CUSTOM_OPP_PATH` 指向刚编出的 vendor 包并 `cmp -s` 校验头文件一致；
2. **全量精度与同步强检**：平台样例 + 边界/对抗压测 + 与原生 `ref-tbe`（或上一已过线黄金版）数百万级元素逐位二进制对拍 `bad = 0`；C++ 对拍强制校验 `aclrtSynchronizeStream` 返回码 + 输出预毒化；
3. **综合静态 + L1I 门禁**：运行 `python3 <skill_root>/scripts/opt/check_l1i_budget.py --src-dir <code> --build-dir <build>`，全部热点函数 `< 16,384 B` 且源码 0 项硬违规（`HW-003/004/005/015`、`OVR-005/006`、`JF-005`）；
4. **背靠背 `warm` 主判据与 X-Ray 预期提分门禁**：闲置 NPU 上 `fast_ab.py` **`warm` 几何平均**显著提速且无关键档位实质回退（`< 0.97×` 必须归因消除）；严禁仅靠 `first3`（冷启动/ICache）收益达标放行提测（`JF-006`）。若 `kb/directions.json` 已有主桶 X-Ray 权重 $S_B$，强制校验预测提分 $\Delta\widehat{\text{hid}} = S_B \cdot (r_w - 1)$ 达到当前分档门槛（如 `50~65` 分档未达 `+1.5%` 或主桶 `warm < 1.15×` 时直接留在本地继续叠加架构改造，禁止把微弱补丁发到线上空耗 `plateau_streak`）；
5. **负优化实时记录**：本轮任何被证伪回滚的实验，立即记入本题 `kb/03-negative-ledger.md` 与 `kb/directions.json`（具跨题价值的同步写回 Layer 1 / Hub）。
