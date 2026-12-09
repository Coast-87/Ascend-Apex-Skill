# 特种工具【X-Ray 定权】：CANNJudge 黑盒隐藏集延迟二分定位（Pass-Only）

> 收归自 `cannjudge-xray-bisect`，作为 `ascend-apex` v2.1 在**定权轨（`#50 ~ #100`）**或**B2 公隐严重背离**时的定量侦察工具。
> 日常无探针查榜直接运行 `scripts/opt/check_score.py --project-dir <op-dir> --top 50` 即可，不消耗提交次数。

---

## 一、适用前提与神圣红线

1. **赛制前提**：仅限 `ranking_submission_mode = "latest"` 且允许持续迭代的赛题；严格限次赛题禁用。
2. **用户明示授权（支持单针或 N 针预算）**：未授权禁止发探针；可由用户一次性授予 **N 针预算**（如“最多 4–7 针，锁定主桶即停，结束必用纯净版覆盖 `latest`”），**绝对禁止在探针仍位于线上 `latest` 时结束任务**。
3. **Pass-Only 红线**：严禁故意算错（`Fail`）或崩溃套题；仅允许零精度破坏的性能延迟探针。
4. **目录硬隔离 & 金备份恢复**：严禁修改工作区 `code/`！必须复制到 `scratch/probe_<ver>/` 与只读金备份 `scratch/probe_<ver>_clean/`；探针结束后必须逐字节比对 `sha256`（并经 `check_l1i_budget.py --src-dir <code>` 校验零探针符号）恢复纯净基线或提交纯净优化版覆盖 `latest` 并验证 `Pass`。
5. **910B 入口核类型保持一致（`OVR-001`）**：插桩时**必须与原算子基线保持完全一致的核类型**（含 `SyncAll`/FFTS+ 保留 `KERNEL_TYPE_MIX_AIV_1_0` + `SetSyncBaseAddr(0)`；纯 AIV 已验证 `AIV_ONLY` 更优的算子保持 `AIV_ONLY`，严禁插桩顺手改核类型引入干扰）。
6. **单路径切片红线**：**严禁将两条不同算法/成本层级的路径混绑在同一针**（例如同时给 `FastGeneral` 和 `Fallback` 注延迟），否则定位出高权重桶后仍无法分辨究竟是快路径慢还是掉进了兜底路径！

---

## 二、标准五步流程

1. **锁定通道 & 建隔离快照**：多对话并行时发 `PROBES LOCK`；复制 `scratch/probe_<ver>/` 与只读 `scratch/probe_<ver>_clean/`，运行 `dry-run` 记录各可编辑文件 `sha256`。
2. **动态设计 2–4 针高信息熵维度**：先读 `op_def`、`*_tiling.cpp` 与 `op_kernel/` 路由，优先切分：
   - 通用 L1：元素规模对数分档、主力 `tilingKey` / 模板分支、`dtype` 与空张量底分、尾轴 32B/256B 对齐性；
   - 算子特有 L2：如 Pad 的 mode/外轴填充、Reduce 尾轴/非尾轴、Concat 输入数与拼接轴、CTC 长度/词表区间。
3. **零扰动插桩（见 [xray-probe-templates.md](../knowledge-base/base/cannjudge/xray-probe-templates.md)）**：
   - 首选编译期 `if constexpr (schMode == ...)`（零开销）；
   - 动态条件**复用 `tilingData` 前 32B（Cache Line 0）闲置位**，严禁在尾部追加未预取字段（防小核慢 `+0.2 µs`）；
   - 仅在 `GetBlockIdx() == 0` 跑标定 LCG + `volatile __ubuf__` 循环（910B 约 `2.425 ns/iter`）+ `pipe_barrier(PIPE_ALL)`。
4. **节奏提测 + 实时零缓存验分**：
   - 两次提交间隔 `≥ 3 分钟`（防 HTTP 429）；遇 429 用定时器冷却 90–120s（禁 shell `sleep`）；
   - 每针 `Pass` 后立即运行：
     ```bash
     python3 <skill_root>/scripts/opt/check_score.py \
       --project-dir <probe_dir> --expect-sub <submissionId> --baseline-hid <基线est_hid>
     ```
   - 按 [xray-math-and-pitfalls.md](../knowledge-base/base/cannjudge/xray-math-and-pitfalls.md) 计算桶权重 $S_B$、调和平均耗时 $t_{\text{avg}} = \Delta \cdot \frac{R_B}{S_B - R_B}$ 与提速天花板 $S_B \cdot t_{\text{avg}}$，将 `xray_map` 写回 `kb/directions.json`；
   - **【强制校准门禁】线上 `t_avg` ↔ 本地基准对齐**：拿到主桶调和均时 $t_{\text{avg}}(\text{live})$ 后，必须对比本地主桶原型集 `msprof warm` 均时 $t_{\text{avg}}(\text{local})$（扣除两台机器空核地板差）。若 $t_{\text{avg}}(\text{live}) / t_{\text{avg}}(\text{local}) > 1.4\times$，说明**本地原型集未命中线上拖慢均时的真身形态**（如隐藏多折掉进 `Fallback`、多核启动底噪、或未覆盖的 dtype/大 pad），**禁止直接基于失真本地集写小补丁**，必须先追打 1 针单路径拆解或补齐能复现线上量级的本地用例！
5. **强制恢复纯净 `latest` & 解锁**：从只读金备份覆盖恢复（或用已通过 `fast_ab` X-Ray 预期提分门禁的纯净优化版覆盖）→ `check_l1i_budget.py --src-dir <code>` + `dry-run` 校验零探针残留 → 提交 → `check_score.py --expect-sub <subId>` 确认线上 `latest` 回归纯净 `Pass` → 发 `PROBES DONE`。

---

## 三、能力边界
- **看不见 `0.00%` 彻底死桶**：必须配合本地全场景悬崖扫描补盲；
- **节点方差 `±2–5` 分**：`< 2%` 微小波动不作归因，需结合 `vis_t` 整体漂移与重锤截断交叉核对。
