# 算子族增量库：归约 / 归一化 / 损失族（`reduction-norm`）

> **适用算子**：`LayerNormV3`、`SyncBatchNormGatherStats`、`MultilabelMarginLoss`、`RMSNorm`、`Softmax`、`ReduceSum/Mean` 等沿规约轴聚合的算子。
> **当前状态**：`Seed v1.0`（待在 `04-LayerNormV3`、`05-MultilabelMarginLoss`、`10-SyncBatchNormGatherStats` 上开展系统训练后持续增厚本分册！）。
> **持续训练**：跑完每一轮归约类实测后，运行 `scripts/kb/kb_manager.py add-entry --target family:reduction-norm` 写入实测新模式。

---

### [PAT-RED-001] 归约轴长度分层路由：UB 常驻单趟 vs 分块跨步 vs 跨核规约 (`[L1 起始范式]` | 来源: Layer 0 蒸馏 + 910B 硬件约束)
- **路由框架**：
  1. **小规约轴（整行/整组常驻 UB）**：优先单次搬入 UB，在片上完成全套归约与归一（配合多行打包提升 Vector 有效 repeat 利用率，避免单 repeat `PipeBarrier` 空泡）；
  2. **中大规约轴（单行超 UB）**：采用 Two-Pass 或 Welford 在线稳定算法，在 FP32 累加器中维护 `(mean, m2)` / `(max, sum_exp)`，配合 `TQue(depth=2)` 或 Ping-Pong 隐藏 HBM 延迟；
  3. **极小外维 × 超大规约轴（如 `N=1, D=大`）**：沿规约轴切核 + workspace 跨核归约（**铁律**：`SyncAll()` 后严禁用 `wsGm.GetValue()` 标量直读，必须 MTE2 `DataCopyPad` 搬回 UB，见 `HW-006`）。

### [PAT-RED-002] 910B 归约指令硬件硬约束清单 (`[L2 跨题铁律]` | 来源: `HW-003`, `HW-009`, `OVR-002`)
- **255-Repeat 上限**：`ReduceMax` / `ReduceMin` / `ReduceSum` 单次调用不超过 `255 repeats`（`16,320` floats）；并发两路归约的临时缓冲至少间隔 `256` floats（防止写踩踏）；
- **优先低阶 `WholeReduce*`**：在 Zero-`TPipe` 或低延迟微内核中，高层 `ReduceMax/Min/Sum` 内部隐含多级 sync 且依赖 `GetTPipePtr()`（会触发 `507035`），应改用 2 条低阶 `WholeReduceMax/Min/Sum`；
- **`PIPE_V` 链式屏障**：`WholeReduce*` 写归约结果后紧跟 `Add/Muls/Brcb` 消费该标量槽位，**必须**插入 `PipeBarrier<PIPE_V>()`；
- **数值精度红线**：FP16/BF16 输入的方差/均值/损失累加一律升 FP32 算，末尾按 `ref-tbe` 要求舍入回写；严格对拍空规约维、全相等（方差=0 + `eps`）、极值溢出、NaN/Inf 传播。

### [PAT-RED-003] 待训练优先课题（在 04 / 05 / 10 题实战中补齐实证数据）
- [ ] `04-LayerNormV3`：不同 `R`（归一化轴长）下 `Welford` vs `Two-Pass` vs `Ex2 - E^2` 在 910B CANN 9.1.0 上的精度与 `msprof` 交界点；
- [ ] `05-MultilabelMarginLoss`：小 shape 固定开销拆解（当前仓库快照仅 27.49 分，高杠杆冲榜目标）与变长 target 扫描去标量循环模式；
- [ ] `10-SyncBatchNormGatherStats`：多核统计量聚合的 `SyncAll` vs 原子加/单核收尾交界点。
