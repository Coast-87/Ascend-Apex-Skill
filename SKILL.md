---
name: ascend-apex
description: >-
  End-to-end Ascend C / CANN 9.1.0 (Ascend 910B dav_c220) operator development,
  O(1) direction-state query with 4-line real-time course correction, O(log N)
  bisection (input/threshold/patch/code-size), forensic msprof optimization,
  3-strike bottleneck breaking, CANNJudge submission, and Ascend-Apex-Hub /
  self-evolving knowledge-base engine.
---

# Ascend Apex v2.2 — 昇腾算子全周期冲榜与差距驱动跃迁引擎

面向 **CANN 9.1.0 / Ascend 910B（`dav_c220`）** 算子开发与 CANNJudge 冲榜，将 **O(1) 方向查询 + 差距驱动三轨加速（跃迁/定权/打磨）+ 四道实时方向纠正 + O(log N) 二分 + X-Ray 隐藏集定量定位与预期提分门禁 + `Ascend-Apex-Hub` 团队协同** 融合为高信噪比闭环。

> **严格渐进披露原则**：禁止开局全量通读 `knowledge-base/`！日常开工只跑 **1 条 `query-dir` 命令**（或读紧凑索引 [QUICKREF.md](./knowledge-base/evolved/QUICKREF.md)），仅在命中具体 ID / 报错时按需深查原文或 Layer 0 底座。

---

## 零、O(1) 入口协议（1 条命令定方向、防踩坑、查纠偏）

进入任意算子目录 `<op-dir>` 时：

1. **首次建库**（若 `<op-dir>/KNOWLEDGE-BASE.md` 或 `kb/directions.json` 不存在）：
   ```bash
   python3 <skill_root>/scripts/kb/kb_manager.py init-op --op-dir <op-dir>
   ```
2. **一键方向状态查询 + 规则切片**（替代手工读 6 份长文；接入 `Ascend-Apex-Hub` 时加 `--use-hub` 自动走 10 维 + 参数区间 `kb_search` 与防线 4 撤销校验，未建 `directions.json` 也可直接命中 Hub）：
   ```bash
   python3 <skill_root>/scripts/kb/kb_manager.py query-dir --op-dir <op-dir> [--use-hub] [--params W_out=256,T=32]
   ```
   - 遇报错码或 `msprof` 症状直接 1 步反查（加 `--use-hub` 同步检索团队云端规则）：`kb_manager.py query-dir --error 507035 [--use-hub]` / `--symptom link_order_l1i`；
   - 同步云端最新签名 `QUICKREF.md` 快照并校验 Token 状态：`kb_manager.py sync-hub [--op-dir <op-dir>]`（Token 登录 Hub `/login` → `/manage#members` 自助签发 `apx_...`，导出 `APEX_HUB_URL` 与 `APEX_HUB_TOKEN`）；
   - 动工前做**防线 1 事前靶向拦偏**（大差距时加 `--gap-ratio` 自动禁微调）：`kb_manager.py query-dir --op-dir <op-dir> --check-dir <dir_id> --gap-ratio <ratio> --dur-us <dur> --floor-us <floor> --planned-action "<动作>"`；
   - 实时无缓存查榜 & Top-50 差距体检：`python3 <skill_root>/scripts/opt/check_score.py --project-dir <op-dir> --top 50`。
3. **按唯一状态 + 差距轨路由**（不再坐等 3 轮才换架构！）：
   - `status == SATURATED` → 汇报已命中物理/框架地板，确认切题或重开；
   - 未首过 Pass（`phase == up`）→ [workflows/01-stage-up-bootstrap.md](./workflows/01-stage-up-bootstrap.md)（首版直接套 910B Day-0 骨架，Pass 后必做 Top-50 Gap 体检）；
   - **跃迁轨（排名 `#100+` 或 `gap_ratio > 1.8×`）** → **严禁微调！** 直接在 [workflows/02-stage-mid-optimize.md](./workflows/02-stage-mid-optimize.md) 走「L0/L1 正交打包架构跃迁 + 强制理论硬账本 `≥1.8×`」，本地总提速 `≥1.5×` 才提测；
   - **定权轨（`#50 ~ #100` 或 `1.25× ~ 1.8×`）** → 先用本地全场景悬崖扫描 + 可选 [workflows/05-xray-bisect.md](./workflows/05-xray-bisect.md) 定量测桶权重，只打最高分主桶；
   - **打磨轨（`Top 50` 内或 `< 1.25×`）** → 开启 L2/L3 精细打磨与二分标定；此阶段若 `plateau_streak >= 3` → 强制转 [workflows/04-bottleneck-breaker.md](./workflows/04-bottleneck-breaker.md)（B1–B5）；
   - 准备提测 / 线上出分复盘 → [workflows/03-stage-down-submit-evolve.md](./workflows/03-stage-down-submit-evolve.md)。

---

## 一、四阶段状态机与四道实时「方向纠正」防线

- **宏观兜底熔断（兼容 Hub 契约）**：连续 **3 次有效提测**未达分档门槛（`<50: +3.0`、`50~65: +1.5`、`>65: +0.8`，含 `vis_sum >= 8%` + `geomean >= 1.08×` 抗漂移复核）→ 触发 `BOTTLENECK_TRIGGERED`（退出码 `3`），强制执行 B1–B5。
- **四道实时方向纠正（不等第 3 轮才回头）**：
  1. **防线 1（事前拦偏）**：`query-dir --check-dir` 拦截超 `ref-tbe` 上界、贴地板（`< 1.15×`）、瓶颈错配（如 `SCALAR` 却去降 `Exp`）与已剪枝方向；
  2. **防线 2（本地事中纠偏）**：`fast_ab.py` 自动捕获撞 16 KB L1I 暗墙、Bank 冲突 `> 0.05`、分布撕裂（最差档 `< 0.95×`）、同一子方向连续 2 次收益 `< 3%`（`LOCAL_DIMINISHING`），当场切二分工具或换轨；
  3. **防线 3（线上单轮快反）**：`diff_judge_score.py`（及 `skill_bridge settle-round` 旁路）在**第 1 轮出分即判**——公隐反号（`Δvis>+1.0` & `Δhid<-0.5`）锁定盲区；本地 `≥1.10×` 但 `Δhid<+0.3` 直接标 `PRUNED_LOW_WEIGHT` 转舵；跌破 `best_score` 提醒回滚；
  4. **防线 4（Hub 撤销联动）**：`query-dir --use-hub` 检测到 Hub `invalidations` epoch 推进时，自动冻结受影响方向为 `NEEDS_REVIEW`。

---

## 二、快慢双轨与核心不可违背红线

- **日常本地快车道**：`query-dir` → 编码 / `bisect_tool.py` → `fast_ab.py`（自动跑综合静态门禁 + `msprof` 自动分批 A/B + X-Ray 预期提分校验 + 回写 `kb/directions.json`），免去每步重复画进度条。
- **关键节点完整协议**：首次建库、提测审批（必出审批卡 + `--confirm-submit --note` + 备份 + `dry-run` + 用户明确同意；X-Ray 已有桶权时必过预期提分硬门禁）、线上结单（首选 `check_score.py --settle` 一键直连结算 + 蒸馏提示）与瓶颈破局立项，均严格执行 [workflows/00-output-protocol.md](./workflows/00-output-protocol.md) 与 `render-banner`。
- **十大跨题红线摘要**（完整 69 条规则一页速查见 [QUICKREF.md](./knowledge-base/evolved/QUICKREF.md)）：
  1. `submit` 前必获用户同意、校验无 X-Ray 探针残留并备份 `code/`；2. 平台单位为 `µs`，提测以 `warm` 净提速为主判据（`first3` 冷启动线上仅折算 `~0.2×`，`JF-006`）；3. 含 `SyncAll`/FFTS+ 必用 `MIX_AIV_1_0` + `SetSyncBaseAddr(0)`，纯 AIV 无同步核默认 `AIV_ONLY` 并经单变量 A/B 裁决（`OVR-001`）；4. 全热函数 `< 16,384 B` 且冷委托放末尾（`HW-002/019`）；5. `Select(VSEL_TENSOR_SCALAR_MODE)` 锁 UB `< 184 KB`（`HW-003`）；6. 栈禁 `> 512 B` 局部数组并强检 `aclrtSynchronizeStream`（`HW-004`）；7. AIV 仅用 `EVENT_ID0/1` 且 Ping-Pong 子函数透传 `slot`（`HW-005/021`）；8. Host 禁 `thread_local` 及无 `ValueDepend(OPTIONAL)` + `nullptr` 回退的裸 `GetInputTensor`（`OVR-005/006`）；9. 压测覆盖 5 类反盲区 + 输出预毒化 + `ASCEND_CUSTOM_OPP_PATH` 实路径校验；10. 关键轮次强制四问蒸馏回流 Layer 1 / Hub。

---

## 三、按需路由速查表

| 需求 / 阶段 | 精准文档或脚本（相对本技能根目录） |
|---|---|
| **一页全量速查（全部 69 条 L1/L2）** | [knowledge-base/evolved/QUICKREF.md](./knowledge-base/evolved/QUICKREF.md) |
| **O(1) 方向查询 / 事前拦偏 / Hub 快照同步** | `scripts/kb/kb_manager.py query-dir` / `update-dir` / `sync-hub` / `doctor` |
| **O(log N) 四合一二分（输入/阈值/改动/L1I）** | `scripts/opt/bisect_tool.py --mode input\|threshold\|patch\|code-size` |
| **跨机快编 + `msprof` 自动分批 A/B + X-Ray 提分门禁** | `scripts/opt/fast_ab.py --base-csv ... --cand-csv ... [--xray-bucket-weight ...]` / `--sync-build` / `--batch-msprof` |
| **0 秒综合静态门禁 + 16 KB L1I 扫描** | `scripts/opt/check_l1i_budget.py --src-dir <code> [--build-dir <build>]` |
| **四阶段完整手册 & 输出协议** | [00-output-protocol.md](./workflows/00-output-protocol.md) · [01-up](./workflows/01-stage-up-bootstrap.md) · [02-mid](./workflows/02-stage-mid-optimize.md) · [03-down](./workflows/03-stage-down-submit-evolve.md) · [04-bottleneck](./workflows/04-bottleneck-breaker.md) |
| **提测 / 无缓存查榜 / 一键线上结算** | `scripts/submit/submit_cannjudge.py` · `scripts/opt/check_score.py [--settle]` · `scripts/opt/diff_judge_score.py` · `scripts/dev/op_helper.py` |
| **黑盒隐藏集 X-Ray 延迟二分定权（特种工具）** | [workflows/05-xray-bisect.md](./workflows/05-xray-bisect.md) · `knowledge-base/base/cannjudge/xray-{math-and-pitfalls,probe-templates}.md` |
| **详细证据库（按 ID 深查）** | `knowledge-base/evolved/{overrides,hardware-laws,judge-forensics,negative-blacklist}.md` · `families/*.md` · `cases/*.md` |
| **910B Layer 0 底座（仅异常/API 查）** | `knowledge-base/base/ascendc/`（`ascendc-api-signatures.md`、`ascendc-custom-op-rules.md`、`ascendc-crash-debug/`、`ascendc-sync-audit/`、`ascendc-tiling-design/`、`ops-design-paradigms/`）· `knowledge-base/base/cannjudge/` |
