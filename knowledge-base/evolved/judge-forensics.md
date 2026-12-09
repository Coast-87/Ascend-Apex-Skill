# CANNJudge 评测体系法医手册与平台坑位库

> 适用于 CANNJudge（`cannjudge.cn`）昇腾算子赛道（`gitcode_template_noopapi` / `kernel-project` 类题目，CANN 9.1.0）。

---

### [JF-001] 计时单位与统计口径铁律（防 1000× 级方向误判） (`[L2 跨题铁律]` | 来源: 01/03/04/05/08 交叉验证)
- **计时单位一律是微秒（`µs`），绝非毫秒（`ms`）**（即使前端或旧笔记曾误写作 `ms`）。
- 平台上报的 `time` 与 `best_time` 均为 **`msprof` 采集的纯 NPU Kernel `Task Duration`（单位 `µs`，3 次运行取均值**，常见 `.xx3333` / `.xx6667` 尾数）。
- **血泪教训**：`03-CTCLossV2` R1 曾误把 `6.18 / 7.73 µs` 当成 `ms`，错误反推出 `T=4096, S=1400..1800`，白白把一轮工程预算投入极低权重的大 shape 导致仅涨 `+0.10` 分。任何新题第一件事必用本地 `msprof` 跑 `samples/case.json` 锚定平台公开点 1 的量级！

### [JF-002] 公开 5 例 vs 隐藏 45 例权重反演公式 (`[L2 跨题铁律]` | 来源: 03-CTCLossV2 649 队榜单统计)
- 平台共 50 测试点（5 公开 + 45 隐藏），公开 5 例总分与全集 50 例呈强正相关，但隐藏 45 例占 **90% 权重**。
- **反推隐藏 45 例均分公式**（已封装进 `scripts/opt/diff_judge_score.py`）：
  $$\text{vis\_avg} = \frac{1}{5} \sum_{i=1}^{5} \min\left(100,\; 100 \times \frac{\text{best\_time}_i}{\text{time}_i}\right), \qquad \text{hid45\_avg} = \frac{50 \times \text{total\_score} - 5 \times \text{vis\_avg}}{45}$$
- **跨轮差分诊断信号**：
  - 公开 `vis_avg` 大涨但 `hid45_avg` 下跌 → 说明某改动在公开小 shape 受益，但触发了隐藏集（不同分布/大 shape/变长/多核）回退，**立刻锁定本地仅有的 2–4 个回退档位即为隐藏集重仓区**（如 R5 公开 `+3.15` / 隐藏 `-1.95` 精准锁死 `SCH_GENERAL` 权重）；
  - 本地某调度暴涨 `+15%..+20%` 但 `hid45_avg` 仅微涨 `+0.1` 分 → 反证该调度在隐藏 45 例中**占比极小（≤ 1–2 例）**，下轮立刻将火力转向其他调度（如 R8 证伪 `TemporalSplit` 主权重假设）。

### [JF-003] 动态 `best_time` 漂移陷阱与纵向对比口径 (`[L2 跨题铁律]` | 来源: 03-CTCLossV2, 07-PReluGradUpdate)
- 平台 `best_time` 与 `score` 会随其他队伍刷榜**实时动态刷新**；且同一份源码多次提交存在 `±1.5` 分平台噪声（如 V129 同源码 `55.50` vs `53.89`）。
- **铁律**：
  1. 跨提交纵向比较自身进步，**看公开 5 例绝对耗时 `vis_sum`（`µs`）+ 同机闲置卡 `msprof` 背靠背 A/B**，绝不把 `time/best_time` 比值漂移当成自己退化；
  2. `ranking_submission_mode = "latest"`——**只有最后一次提交算分**，提测前必须备份当前最优 `code/`，且**严禁未经用户明确同意擅自调用 `submit`**。

### [JF-004] 从 `ref-tbe` 源码反推合法评测集硬上界 (`[L2 跨题铁律]` | 来源: 01/02/03/07 交叉验证)
- 赛题验收以 CANN 9.1.0 内置 TBE 算子为功能与性能标杆（性能 `≥ 原 TBE 95%`，逻辑值比对）。
- **开工必查**：阅读该题 `ref-tbe/` 的 `check_supported` / `op_select_format` / `kernel/config/ascend910b/*.json`：
  - 提取内置 TBE 的**硬件硬上界**（如 `CTCLossV2` 强制 `S <= 1000`、`S*100 + C*20.56 + T*4 < 194560`，直接约束 `C < 9460`），避免把精力浪费在内置标杆本身都拒绝的超纲区间；
  - 核对全部合法 `dtype`/`format` 组合与特殊值语义（`-inf - (-inf) = NaN`、`±0`、空张量、`CAST_RINT` 舍入顺序）；
  - **用 `aclopCompileAndExecute("<OpName>", ...)` 在真机跑内置 TBE 做最强黄金对拍与性能基线**，不要用 `torch` 等价实现替代 TBE 性能口径！

### [JF-005] 平台与本地环境高频坑位清单 (`[L2 跨题铁律]` | 来源: 01/02/03/07/08/09)
1. **只读模板逐字节校验**：除 `.cannjudge-project.json` 标记 `editable: true` 的文件外，其余模板文件（`build.sh`/`CMakeLists.txt`/`examples/`/`samples/`/`tests/ut/`）**一个字都不要改**，改了平台直接拒收。
2. **`ASCEND_CUSTOM_OPP_PATH` 静默回退陷阱**：路径不存在或写错时，CANN 会静默回退到系统默认 OPP 包（导致测的是旧版/内置算子！）。所有本地压测必须显式校验 `build/packages/vendors/<op>_custom` 存在且源码与构建产物二进制一致（`cmp -s`）。
3. **共享 8.5.0 兜底路径陷阱**：切勿依赖模板 `CMakeLists.txt` 里的 `/usr/local/Ascend/cann-8.5.0` 兜底，构建前一律先 `source /usr/local/Ascend/cann-9.1.0/set_env.sh`。
4. **`libnnopbase` 跨调用崩溃**：某些多输入算子（如 `ConcatD`）在单进程连续跑多组不同 shape 调用时，释放旧句柄再建新句柄会触发平台库崩溃；验证框架采用**逐例独立进程**或**保留句柄**即可规避。
5. **ACL `561002` / `561103`**：`561002` 多为声明张量 shape/dtype 校验失败（如误把内部 UB pitch 当作输出张量最后一维，或 `op_def` 缺合法 dtype 组合）；`561103` 表示本机内置 ACLNN 缺少该算子动态 JSON（不代表 SDK 损坏，改用 `aclopCompileAndExecute` 调内置 TBE）。
6. **严防调试开关残留**：提测前 `git diff` / 静态核查 `op_host` 与 `op_kernel`，严禁残留强制 `tilingKey` 或探针宏（08-QuantUpdateScatter 曾因残留强制 `MODE_1` 导致测试点 1 45.31% WA）。
7. **禁止在无 `tty` 环境直接跑 `login.sh`**：Agent 环境改用 `python3 scripts/submit/submit_cannjudge.py login --account <email> --password-stdin` 或复用 `~/.cannjudge/session.json`。

### [JF-006] 本地冷启动 `first3` 收益在线上仅折算 `~1/5`，提测必以 `warm` + X-Ray 预期提分为主判据 (`[L1 单题多轮实证]` | 来源: 06-PadV3Grad R5 & R16)
- **实测证据**：
  1. `06-PadV3Grad` R5（`ICachePreLoad(2)`）：本地独立进程冷启动 `-8.5% ~ -10.8%`，线上 `vis_sum` 仅兑现 `-1.6%`（折算率约 **`0.2×`**）；
  2. `06-PadV3Grad` R16（`V318b` 内联 `RunTinyGeneral` + `ICachePreLoad(4)`）：本地 29 例 `msprof` 录得 `warm = 1.0383× / first3 = 1.0490×`（`TG16 = 1.0310× / 1.0389×`），线上仅兑现 **`Δhid = +0.05%`**（`52.44 -> 52.45`），白耗一次 `plateau_streak`。
- **根因**：CANNJudge 评测机在 3 次均值前常已预热/缓存二进制，冷 I-Cache 惩罚远弱于本地独立进程 `msprof` 的首次启动。
- **生效动作**：严禁仅凭本地 `first3`（冷启动/ICache）增幅放行提测；提测硬门禁以 **`warm` 净耗时降幅**为主判据（冷启动差额按 `0.2×` 保守折算），已有 X-Ray 权重 $S_B$ 时必须满足预测提分 $\Delta\widehat{\text{hid}} \approx S_B \cdot (r_w - 1)$ 跨过当前分档门槛（`fast_ab.py --xray-bucket-weight` 自动拦截）。
