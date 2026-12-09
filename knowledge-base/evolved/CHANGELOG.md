# Ascend Apex 知识库演化日志（`CHANGELOG.md`）

> 记录每一次通过实战训练向 Layer 1（`knowledge-base/evolved/`）新增、覆写、晋升（`[L1] -> [L2]`）或淘汰知识的变更账本。

## [v2.2.0] - 2026-12-09（06-PadV3Grad R16 X-Ray 实战复盘升级：预期提分硬门禁 + 条件化红线 + 一键结算）
- **P0 提测门禁与 `first3` 纠偏（`JF-006`）**：新增 `JF-006`（本地冷启动 `first3` 在 CANNJudge 折算率仅 `~0.2×`）；`fast_ab.py` 新增 `COLD_ONLY_GAIN_WARN` 与 X-Ray 预期提分拦截门禁（`--xray-bucket-weight` 自动读 `directions.json` `xray_map`，校验 $\Delta\widehat{\text{hid}} \approx S_B \cdot (r_w - 1)$ 达标才放行提测）。
- **P0 条件化覆写红线修正**：修订 `OVR-001`/`NEG-001`（纯 AIV 无同步核默认 `AIV_ONLY` 经 A/B 裁决，避免 `06-PadV3Grad` R11 `MIX` 反退 `0.964×`）与 `OVR-006`（`check_l1i_budget.py` 区分裸 `GetInputTensor` 硬拦截 vs `ValueDepend(OPTIONAL)+nullptr` 守卫双路径告警），新增 `XRAY-CLEAN` 探针残留静态拦截。
- **P1 X-Ray 协议强化与工具闭环**：`workflows/05-xray-bisect.md` 补齐「单路径切片红线」「线上/本地 `t_avg` 对齐门禁」「一次授权 N 针预算 + 洁净 `latest` 验收」；`check_score.py` 新增 `--settle` 一键直连查榜/算分/3-Strike 判定/回写 KB 与 P2 蒸馏模板输出；`fast_ab.py` 新增 `--batch-msprof`（`<=16` 用例自动分批防 `sample.json` 截断）。
- **P2 负优化蒸馏**：新增 `NEG-C10`（未做多平面向量合并前单核串行 `planes ∈ [2..12]` 反退 `0.7068×`，源自 `06-PadV3Grad` R16 `V317`）。

## [v2.0.0] - 2026-12-09（零损瘦身 + 方向状态查询 + 四道实时纠偏 + 四合一二分引擎）
- **Layer 0 精准去毒**：清理 379 个非 910B 架构（`arch35/dav3510/dav310`）、上游 `evals/` 测试夹具、845 KB `sync_cases.jsonl` 及与 CANNJudge 冲突的外围目录（减重 5.29 MB），全部 910B 有效底座与 `sampleproject` 100% 完好；Layer 1 全部 67 条实战知识零删减。
- **O(1) 方向状态查询与四道实时方向纠正**：新增 `knowledge-base/evolved/QUICKREF.md`（67/67 全覆盖紧凑索引）与旁路模板 `resources/op-kb-templates/directions.json`；`kb_manager.py` 新增 `query-dir` / `update-dir`（支持防线 1 事前拦偏、防线 4 Hub `invalidations` 联动与 `kb_search` 双模检索），`diff_judge_score.py` 新增旁路防线 3 单轮快反纠偏（100% 兼容 Hub `skill_bridge settle-round`）。
- **O(log N) 四合一二分与高频快编工具**：新增 `scripts/opt/bisect_tool.py`（`input` 最小复现 / `threshold` Bracket+局部二分并导出 Hub `scope.py` JSON / `patch` 改动二分 / `code-size` L1I 与 `HW-019` 排布诊断）、`scripts/opt/fast_ab.py`（跨机增量快编 + `msprof` 7 维 A/B + 防线 2 事中纠偏），并将 `check_l1i_budget.py` 升级为综合源码+L1I 静态门禁。
- **索引完善**：`INDEX.json` 补齐 `HW-015` ~ `HW-021` 的报错与症状直达路由，`kb_manager.py doctor` 新增 `QUICKREF` 100% 覆盖与锚点断链强校验。

## [v1.2.5] - 2026-12-08（06-PadV3Grad R14 #64/602 蒸馏入库）
- **新增硬件定律 `HW-021`**：Ping-Pong 双槽内嵌辅助函数严禁硬编码 `EVENT_ID0`（奇数迭代会与外层 pending `V_MTE2(0)` 串号引发 UB 覆写竞争，必须透传当前空闲 `slot`）；同时明确 `GatherPack` 宽非对齐大面吞吐拐点（`W_out <= 64` 净赚 `1.17×–1.53×`，`W_out = 124` 15K 元素 `vec +5.55 µs` 反致净亏）及 `noinline` 防双次内联触发 `0.011` I-Cache miss。

## [v1.2.4] - 2026-12-08（06-PadV3Grad R13 突破 52.46 / #66 蒸馏入库）
- **新增硬件定律 `HW-019`**：910B L1I 16 KB 组冲突与链接器首引用函数排布律（热引擎头部新增大型冷 `noinline` 调用会把热循环内 `noinline` 辅助函数推离 >16 KB 引发 `-13%..-23%` 组冲突；冷委托必须置于函数最末尾，实测 `EX-62` `0.954× -> 1.053×`）。
- **新增硬件定律 `HW-020`**：`dav_c220` 标量 64 位软件除法（`__divdi3`）与大面积 `SetValue`（`9–15 ns`/次）建表悬崖（改用零除法 `int32_t` 轴预计算 + `Duplicate(0)` + `Adds` 倍增 + `And<uint16_t>` IEEE-754 零哨兵掩码，及 Ascend C lambda `__host__` 限制与 `V_MTE2` 循环/epilogue 同步要点）。

## [v1.2.3] - 2026-12-08（06-PadV3Grad R12 蒸馏入库）
- **跨题晋升（`[L1] -> [L2]`）**：`HW-001`（`bisheng` `noinline` `PIPE_V` 调度定律 + 热内循环禁调 `noinline` 红线）在 `06-PadV3Grad` R12（`AIV_ONLY`）第二题双向独立复现，正式晋升为 `[L2 跨题铁律]`。
- **新增硬件定律**：`HW-018`（非零 `srcStride` 2D MTE2 突发破碎可用 1D 读 + `Copy<uint32_t>` 裁切提速 `1.80×–1.96×`；窄行非 32B 对齐 2D MTE3 即使 `srcStride=0` 仍触发 `21×–30×` 悬崖，改用正向 `TransDataTo5HD` + 单次 `Gather` 直采转 1D MTE3；`TransDataTo5HD` 适用边界与 `vgather` 8-Bank 哨兵分散）。

## [v1.2.2] - 2026-12-08（06-PadV3Grad R11 突破 50+ 蒸馏入库）
- **新增硬件定律**：`HW-017`（910B 窄行 2D MTE2 `dstStride` `6×–20×` 慢速悬崖、UB 1D 打包写单块整平面边界及多块 `MTE3_V` 刷管线反噬规律、步长倍增 WAR `PipeBarrier` 要求）。
- **新增算子族模式**：`families/memory-layout.md` 新增 `PAT-MEM-008`（`TilingData` Cache-Line-0 64B 热字段压缩 + Cycle-0 推测 1D 预取重叠元数据读 + `TallThin1D` 细长平面 1D 全链路流水 + `W_out==1` 向量规约；线上 `46.91 -> 50.87 / #69`，`vis_avg +10.98`、`hid45 +3.18`）。

## [v1.2.1] - 2026-12-08（06-PadV3Grad R10 蒸馏入库）
- **新增硬件定律**：`HW-016`（910B 上 2D `DataCopyPad` MTE3 带 `srcStride > 0` 或窄行非对齐写出触发 `6.6×–7.6×` 慢速陷阱，改用 UB 紧凑 `Cast`/`Gather` 1D 打包写可消除）。
- **新增算子族模式**：`families/memory-layout.md` 新增 `PAT-MEM-007`（Zero-`TPipe` 轻量微核 `planes <= 12` 每核 1 平面法则、少平面 `>= 128 KB` 路由 Strip 防 `N×` 重读、全非正 pad 跨模式等价 Constant 零填充）。

## [v1.2.0] - 2026-12-07（06-PadV3Grad R8 瓶颈破局蒸馏入库）
- **跨题晋升（`[L1] -> [L2]`）**：`OVR-002`（Zero-`TPipe` 静态 UB 视图）与 `OVR-003`（`__gm__` 直读 tiling）在 `06-PadV3Grad R8` 第二题复现并取得 `+10.26` 分大破局，正式晋升为 `[L2 跨题铁律]`。
- **新增硬件/编译器定律**：`HW-015`（Zero-`TPipe` + `noinline` 冷兜底共存架构严禁 `CreateVecIndex` 与按值传递 `LocalTensor`，防 `ACL 507035` 与宽周期静默漏算）。
- **新增算子族模式**：`families/memory-layout.md` 新增 `PAT-MEM-006`（可分离 2D 平面原地边界折叠 + MTE2 `leftPadding` 32B 中心对齐 + 三级流水 Ping-Pong，`p08` 提速 `9.48×` 达 `769 GB/s`）。

## [v1.1.0] - 2026-12-06（统一输出协议 + 三层负优化作用域）
- **统一输出与进度汇报协议**：新增 [workflows/00-output-protocol.md](../../workflows/00-output-protocol.md)，标准化跨 Harness 顶部 2 行状态进度条、增量进度播报、提测审批申请卡、轮次结单与知识入库卡及瓶颈破局立项卡。
- **脚本自动化渲染**：`kb_manager.py` 新增 `render-banner` 子命令、`diff_judge_score.py` 新增 `--markdown` 结单对比表输出。
- **三层负优化作用域**：将 `negative-blacklist.md` 拆分为 `[HARD_BAN]`（跨题不变硬禁区）与 `[CONDITIONAL_WARN]`（附失败前提与跨题反转条件），并将单族参数反例归位到对应算子族分册。

## [v1.0.0] - 2026-12-06（Seed v1.0 初始蒸馏入库）
- **底座继承（Layer 0）**：完整迁入原 `gyk-ascendc-direct-kernel-dev/references/`（Ascend C API/Tiling/Sync/Crash/范式/性能/脚手架）及 `cannjudge-submit/references/` 作为只读知识基座。
- **覆写规则入库（`overrides.md`）**：新增 `OVR-001` ~ `OVR-006`（`MIX_AIV_1_0` 覆写 `AIV_ONLY`、Zero-`TPipe` 静态视图、直读 `__gm__` tiling、去 `.AutoContiguous()`、禁 `thread_local` 缓存、禁 Host 读数据依赖输入）。
- **硅片与编译器铁律入库（`hardware-laws.md`）**：蒸馏自 01/02/03（R1–R8）/07/08/09，共入库 `HW-001` ~ `HW-014`（含 `bisheng` `noinline` `PIPE_V` 定律、16 KB L1I 悬崖特征、184 KB `Select` 红线、4 KB GM 栈红线、`EVENT_ID0/1`、`Compares` 256B 对齐、`bf16` 绕过、`DataTypeForBinQuery` 收敛等）。
- **评测法医与三层负优化库**：入库 `JF-001` ~ `JF-005`（`µs` 单位、`vis5/hid45` 反推、动态 `best_time`、`ref-tbe` 上界、平台坑位）及分层负优化库（6 条跨题不变 `[HARD_BAN]` + 9 条附反转条件的 `[CONDITIONAL_WARN]` + 族级专属反例）。
- **自适应算子族分册（`families/`）**：建立 4 个初始族（`memory-layout`、`elementwise-quant`、`reduction-norm`、`dp-recurrence-scan`）与机器可读索引 `INDEX.json`。
- **实战复盘案例（`cases/`）**：入库 `03-ctcloss-v2-r1-r8.md` 与 `cross-op-lessons-01-02-07-08-09.md`。
