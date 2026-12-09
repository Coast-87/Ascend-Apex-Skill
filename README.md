<div align="center">

# ⚡ Ascend Apex

### 昇腾 Ascend C 算子全周期冲榜 · 差距驱动跃迁与自进化知识引擎

<p>
  <img src="https://img.shields.io/badge/Version-v2.2.0-2563EB?style=for-the-badge" alt="Version v2.2.0" />
  <img src="https://img.shields.io/badge/Target-Ascend%20910B%20(dav__c220)-DC2626?style=for-the-badge" alt="Ascend 910B" />
  <img src="https://img.shields.io/badge/CANN-9.1.0-0D9488?style=for-the-badge" alt="CANN 9.1.0" />
  <img src="https://img.shields.io/badge/Empirical%20KB-69%20Rules-7C3AED?style=for-the-badge" alt="69 Rules" />
  <img src="https://img.shields.io/badge/Hub%20Companion-Ascend--Apex--Hub-111827?style=for-the-badge&logo=github" alt="Ascend-Apex-Hub" />
</p>

<p>
  <a href="#-架构全景">架构全景</a> •
  <a href="#-核心引擎六大支柱">六大支柱</a> •
  <a href="#-实战战绩与硅片实证">实战战绩</a> •
  <a href="#-快速安装与上手">快速上手</a> •
  <a href="#-工具链矩阵">工具链</a> •
  <a href="#-三层自进化知识库">知识库</a> •
  <a href="#-与-ascend-apex-hub-协同">Hub 协同</a>
</p>

</div>

---

> **Ascend Apex** 是一套专为 **Ascend 910B (`dav_c220`) + CANN 9.1.0** 打造的 Agent Skill 工程体系。它将 **O(1) 方向状态查询、差距驱动三轨加速、四道实时方向纠正、O(log N) 四合一二分、Pass-Only 隐藏集 X-Ray 定量定权** 与 **69 条真机实测硅片铁律** 融为一体，并原生联动团队知识中枢 [**Ascend-Apex-Hub**](https://github.com/Coast-87/Ascend-Apex-Hub)。

---

## 🎯 为什么需要 Ascend Apex？

普通 AI Coding Agent 写昇腾 Ascend C 算子时，往往会陷入四个经典死循环：

| 常见死循环 | 传统 Agent 做法 | ⚡ Ascend Apex v2.2 破局机制 |
|---|---|---|
| **300 名开局慢吞吞微调** | 首版 Pass 后原地抠常量、调分块，3 轮无果才换架构 | **差距驱动三轨加速**：`#100+` 或 `gap > 1.8×` 直接锁死微调，强制进 **跃迁轨**（理论账本 `≥ 1.8×` + 正交大包重写） |
| **盲打黑盒隐藏 45 例** | 盯着公开 5 例优化，公开涨到 90 分、总分纹丝不动 | **Pass-Only X-Ray 延迟二分**：零精度风险注入微秒级延迟，直接量出各桶隐藏权重 $S_B$ 与调和均耗 $t_{\text{avg}}$，配合 **预期提分硬门禁** |
| **反复踩爆 910B 隐性暗墙** | 遭遇 `ACL 507035`、16 KB L1I 悬崖、2D MTE3 `21×` 慢速陷阱靠盲猜 | **69 条实证硅片铁律 + 0 秒静态门禁**：`check_l1i_budget.py` 与 `query-dir --error` 1 秒定位根因，`HW-001` ~ `HW-021` 直击硬墙 |
| **冷启动假收益骗过提测** | 本地 `first3` 涨 `+8%` 就交，线上仅折算 `+0.05%` 浪费宝贵 `latest` 机会 | **`JF-006` 门禁 + 四道实时纠偏**：`fast_ab.py` 自动拦截 `COLD_ONLY_GAIN_WARN` 与 `BELOW_XRAY_SUBMIT_GATE`，以 `warm` 净提速为硬判据 |

---

## 🗺️ 架构全景

```mermaid
flowchart TD
    Entry["O(1) 入口: kb_manager.py query-dir --op-dir OP_DIR --use-hub"] --> Route{"差距驱动三轨路由"}

    Route -->|"未首过 Pass"| Up["01 · 上阶段: 910B Day-0 骨架构建与 0xA5 预毒化对拍"]
    Route -->|"排名 #100+ 或 gap > 1.8x"| Leap["02 · 跃迁轨: 禁微调 · 理论账本 >= 1.8x · L0/L1 正交重写"]
    Route -->|"排名 #50~#100 或 1.25x~1.8x"| Target["02/05 · 定权轨: 盲区悬崖扫描 + X-Ray 隐藏集定量定权"]
    Route -->|"Top 50 内 或 gap < 1.25x"| Polish["02 · 打磨轨: L2/L3 微架构调优 + O(log N) 四合一二分"]

    Up --> Gate
    Leap --> Gate
    Target --> Gate
    Polish -->|"连续 3 轮滞涨"| Breaker["04 · 3-Strike 瓶颈破局: B1~B5 四分类定性"]
    Breaker --> Gate

    Gate["五道本地硬门禁: check_l1i_budget · 0xA5 全量精度 · fast_ab --batch-msprof · X-Ray 提分门禁 · 洁净校验"] --> Submit["03 · 下阶段: 人工审批提测 & check_score --settle 一键结单"]

    Submit -->|"四问蒸馏协议"| KB["Layer 1 自进化知识库 (69 条实证规则 + QUICKREF)"]
    KB <-->|"签名快照 sync-hub · 10 维检索 · 撤销联动"| Hub["Ascend-Apex-Hub 团队知识中枢"]
    KB -.->|"防线 1~4 实时方向纠正"| Entry
```

---

## 🚀 核心引擎六大支柱

### 1. 差距驱动三轨加速（不再苦等 3 轮）
根据实时无缓存查榜结果 `check_score.py --top 50` 自动判轨，把算力精准投向最高杠杆阶段：
- **跃迁轨（`#100+` 或 `gap_ratio > 1.8×`）**：直接禁绝局部微调，强制列出至少 2 套非增量替代架构并手算理论硬账本（`GM Bytes` / `Sync` / `Scalar` 降幅 `≥ 1.8×`），本地 `geomean >= 1.5×` 才允许提测。
- **定权轨（`#50 ~ #100` 或 `1.25× ~ 1.8×`）**：用反盲区矩阵与可选 **X-Ray 延迟二分**锁定占比最高的隐藏主桶，避免在 `< 3%` 边角路径上空耗轮次。
- **打磨轨（`Top 50` 内或 `< 1.25×`）**：切入 L2/L3 流水重叠与参数阈值二分；若 `plateau_streak >= 3` 自动熔断进入 **B1–B5 瓶颈破局协议**（A 盲区 / B 架构代差 / C 微架构暗墙 / D 物理地板止损）。

### 2. 四道实时「方向纠正」防线
1. **防线 1 · 事前拦偏**：`kb_manager.py query-dir --check-dir` 在写代码前拦截超 `ref-tbe` 上界、贴地板（`< 1.15×`）、瓶颈错配与已剪枝方向。
2. **防线 2 · 事中纠偏**：`fast_ab.py` 自动捕获 16 KB L1I 暗墙、Bank 冲突 `> 0.05`、分布撕裂（最差档 `< 0.95×`）、冷启动虚高（`COLD_ONLY_GAIN_WARN`）及连续 2 次收益 `< 3%`（`LOCAL_DIMINISHING`）。
3. **防线 3 · 单轮快反**：`diff_judge_score.py` 在提测出分当轮即判——公隐反号锁定分布盲区；本地 `≥ 1.10×` 但 `Δhid < +0.3` 立即标记 `PRUNED_LOW_WEIGHT` 转舵。
4. **防线 4 · Hub 撤销联动**：`query-dir --use-hub` 检测到团队 Hub `invalidations` epoch 推进时，自动冻结受影响方向为 `NEEDS_REVIEW`。

### 3. 黑盒隐藏集 X-Ray 延迟二分定位（`workflows/05-xray-bisect.md`）
当出现严重「公开近满、隐藏滞涨」时，经用户明确授权后在隔离沙箱中注入 **Pass-Only 零精度风险** 的标量延迟探针：
- **单桶精确称重**：给目标分支注入 $\Delta \approx 1.5\text{–}2.5\,\text{ms}$，由 $\Delta\text{hid}$ 直接反推出该桶占隐藏 45 例的精确权重 $S_B$；
- **调和均耗与乘积不变量**：再补 1 针小延迟（如 `+15 µs`），解出目标桶线上调和平均耗时 $t_{\text{avg}}$ 与不变量 $S_B \cdot t_{\text{avg}}$，直接算出压低每 `1 µs` 对应的线上提分上限；
- **洁净强制验收**：`check_l1i_budget.py` 内置 `[FAIL|XRAY-CLEAN]` 拦截一切 `xray_spin` / `XRAY_PROBE` 残留，严防探针代码成为 `latest` 计分提交。

### 4. $O(\log N)$ 四合一二分与自动化验证链
- **`bisect_tool.py`**：统一封装 `input`（WA/Crash 最小复现缩减）、`threshold`（Bracket + 局部二分并导出 Hub `scope.py` JSON）、`patch`（大改动退化零手工定位）、`code-size`（`.o` 函数体积 16 KB 红线与 `HW-019` 链接器排布跨度审计）。
- **`fast_ab.py`**：支持 `--sync-build` 跨机增量同步构建、`--batch-msprof`（自动 `≤ 16` 用例分批防 `sample.json` 截断）、7 维 `msprof` 对比、以及自动读取 `directions.json` `xray_map` 执行预期提分门禁。
- **`check_score.py --settle`**：提测后一条命令完成无缓存查榜 → `XRAY-CLEAN` 复检 → `vis5/hid45` 差分与 3-Strike 判定 → 知识库蒸馏模板生成。

### 5. 严格渐进披露与统一输出协议
- **零上下文污染**：禁止开局通读整库，日常开工仅跑 1 条 `query-dir` 获取当前算子状态 + 命中规则切片，仅在报错或深挖时按 ID 展开原文。
- **跨 Harness 标准化交互**：`workflows/00-output-protocol.md` 规范了顶部状态栏、提测审批卡、线上结单复盘卡与 3-Strike 破局立项卡。

### 6. 全自动安全护栏
- 提测强门禁：`--confirm-submit --note` + 自动备份 `code/` + `dry-run` + 用户显式确认 + 提交冷却间隔检查；
- 精度防漏网：`0xA5` 输出预毒化 + 5 类反盲区压力分布 + `ASCEND_CUSTOM_OPP_PATH` 实路径校验，杜绝静默回退到内置算子。

---

## 🏆 实战战绩与硅片实证

Ascend Apex 的 69 条 Layer 1 知识全部诞生于 CANN 9.1.0 / 910B 真机冲榜实战，每一条均附实测数据与复现条件：

| 实证算子 | 算子族 | 实战演进与代表性成果 | 沉淀出的标志性硬核规律 |
|---|---|---|---|
| **`03-CTCLossV2`** | `dp-recurrence-scan` | **R1 → R8：`30.79 → 63.70`（`#22`）**，单题狂涨 `+32.91` 分 | `HW-001`（`bisheng` `noinline` `PIPE_V` 调度律）、`HW-002`（16 KB L1I 悬崖）、`HW-003`（`Select` 184 KB UB 红线）、`PAT-DP-001~005` |
| **`06-PadV3Grad`** | `memory-layout` | **R8 → R16：`34.69 → 52.46`（`#64`）** + **7 探针 Pass-Only X-Ray 全景解剖** | `HW-015` ~ `HW-021`（Zero-`TPipe` + `noinline` 边界、2D MTE2/MTE3 窄行 `21×` 悬崖、链接器首引用排布律、Ping-Pong 串号竞争）、`JF-006`、`NEG-C10` |
| **`01 / 02 / 07 / 08 / 09`** | `memory-layout` / `elementwise-quant` | 跨题双向复现验证，将高频规律晋升为 `[L2 跨题铁律]` | `OVR-001~006`、`HW-004`（4 KB 栈红线）、`HW-007`（UB 512B Bank 冲突）、`HW-009`（`Compares` 256B 对齐）、`HW-013`（`DataTypeForBinQuery` 收敛） |

<details>
<summary><b>📌 点击展开：十大跨题铁律与红线速览（完整 69 条见 <code>knowledge-base/evolved/QUICKREF.md</code>）</b></summary>

1. **提测安全门禁**：`submit` 前必获用户同意、通过 `XRAY-CLEAN` 零探针残留检验、完成 `dry-run` 并备份 `code/`。
2. **`warm` 主判据（`JF-001/006`）**：平台耗时单位为 **`µs`**；本地独立进程 `first3` 冷启动收益在线上仅折算 `~0.2×`，提测以 `warm` 净提速与 X-Ray 预期提分 $S_B \cdot (r_w - 1)$ 为准。
3. **核类型条件化（`OVR-001`）**：含 `SyncAll` / FFTS+ 强制 `MIX_AIV_1_0` + `SetSyncBaseAddr(0)`；纯 AIV 无同步核默认 `AIV_ONLY`，经单变量 A/B 裁决。
4. **16 KB L1I 与排布律（`HW-002/019`）**：全部热函数严守 `< 16,384 B`，冷 `noinline` 委托必须置于函数最末尾，避免撑开热调与被调间距触发组冲突。
5. **UB 184 KB 红线（`HW-003`）**：含 `Select(VSEL_TENSOR_SCALAR_MODE)` 时 UB 上限锁死 `ubSize - 8192`（`< 184 KB`）。
6. **4 KB 栈红线（`HW-004`）**：910B 栈仅 2–4 KB，热函数禁 `> 512 B` 局部数组，本地 runner 必须检查 `aclrtSynchronizeStream` 返回码。
7. **AIV 同步事件红线（`HW-005/021`）**：手动 `SetFlag/WaitFlag` 仅用 `EVENT_ID0/1`（`ID2/3` 静默失效）；Ping-Pong 内嵌辅助函数必须透传空闲 `slot`。
8. **Host Tiling 安全红线（`OVR-005/006`）**：禁 `thread_local` 缓存；禁无 `ValueDepend(OPTIONAL)` + `nullptr` 回退的裸 `GetInputTensor()`。
9. **反盲区压测红线**：矩阵必覆盖多分布 / 非对齐尾块 / 奇偶核余数 / 变长混合，全量输出 `0xA5` 预毒化，显式校验 `ASCEND_CUSTOM_OPP_PATH`。
10. **四问强制蒸馏**：关键破局或滞涨复盘后，必将新硬件定律、正/负经验与边界条件沉淀回 Layer 1 / Hub。

</details>

---

## ⚡ 快速安装与上手

本仓库根目录即为标准 Agent Skill 目录，支持 **Antigravity / Claude Code / Codex / OpenCode** 直接克隆生效，零额外配置：

### 1. 安装到你的 Agent Skill 目录

```bash
# Antigravity / Gemini
git clone https://github.com/Coast-87/Ascend-Apex-Skill.git ~/.gemini/config/skills/ascend-apex

# Claude Code
git clone https://github.com/Coast-87/Ascend-Apex-Skill.git ~/.claude/skills/ascend-apex

# Codex
git clone https://github.com/Coast-87/Ascend-Apex-Skill.git ~/.codex/skills/ascend-apex
```

### 2. 环境自检（1 秒验证 69/69 知识条目与索引完好）

```bash
python3 ~/.gemini/config/skills/ascend-apex/scripts/kb/kb_manager.py doctor
# 预期输出:
# [doctor] PASS — INDEX.json、69 条 Layer 1 知识（QUICKREF 100% 覆盖）、4 个算子族模板与 Layer 0 底座全部完好。
```

### 3. 日常冲榜 5 步快车道

```bash
SKILL=~/.gemini/config/skills/ascend-apex
OP_DIR=/path/to/your/operator

# ① 首次为新算子初始化 Layer 2 状态库
python3 $SKILL/scripts/kb/kb_manager.py init-op --op-dir $OP_DIR

# ② O(1) 一键查方向、防踩坑、读当前规则切片（接 Hub 时追加 --use-hub）
python3 $SKILL/scripts/kb/kb_manager.py query-dir --op-dir $OP_DIR

# ③ 实时无缓存查榜 & 自动判断处于「跃迁 / 定权 / 打磨」哪一轨
python3 $SKILL/scripts/opt/check_score.py --project-dir $OP_DIR --top 50

# ④ 0 秒静态红线 + 16 KB L1I 扫描 & 背靠背 msprof A/B（含 X-Ray 提分门禁）
python3 $SKILL/scripts/opt/check_l1i_budget.py --src-dir $OP_DIR/code --build-dir $OP_DIR/code/build
python3 $SKILL/scripts/opt/fast_ab.py --op-dir $OP_DIR --base-csv base.csv --cand-csv cand.csv

# ⑤ 提测后一键直连结算（查榜 + 洁净校验 + 隐藏集反演 + 3-Strike 判定 + 蒸馏模板）
python3 $SKILL/scripts/opt/check_score.py --project-dir $OP_DIR --expect-sub <submission_id> --settle --markdown
```

---

## 🧰 工具链矩阵

| 模块 | 脚本路径 | 核心能力 |
|---|---|---|
| **知识与方向引擎** | `scripts/kb/kb_manager.py` | `init-op` · `query-dir`（O(1) 状态/错误码/症状反查 + 事前拦偏）· `update-dir` · `sync-hub` · `add-entry` · `render-banner` · `doctor` |
| **O(log N) 四合一二分** | `scripts/opt/bisect_tool.py` | `--mode input`（最小 WA 复现）· `threshold`（阈值二分导出 Hub `scope`）· `patch`（退化改动定位）· `code-size`（L1I 与排布跨度体检） |
| **快编与 A/B 门禁** | `scripts/opt/fast_ab.py` | `--sync-build`（跨机增量编译）· `--batch-msprof`（`≤ 16` 自动分批）· 7 维 `msprof` 对比 · `COLD_ONLY_GAIN_WARN` & X-Ray 提分门禁 |
| **0 秒静态安全扫描** | `scripts/opt/check_l1i_budget.py` | 16 KB L1I 红线扫描 + `OVR-001/005/006` / `HW-003/004/005/006` / `XRAY-CLEAN` 静态源码检查 |
| **查榜与一键结单** | `scripts/opt/check_score.py` | 实时无缓存查榜（`--top 50` 断层体检）与 `--settle` 一键线上结算 |
| **隐藏集反演差分** | `scripts/opt/diff_judge_score.py` | `vis5` / `hid45` 双分反推、防线 3 单轮快反纠偏、`plateau_streak` 状态机更新与 `--markdown` 战报输出 |
| **安全提测客户端** | `scripts/submit/submit_cannjudge.py` | `dry-run` 预演、`submit --confirm-submit --note` 安全提测、`query` 结果轮询 |
| **开发脚手架** | `scripts/dev/op_helper.py` | 算子目录骨架检查、参考实现与测试辅助 |

---

## 🧠 三层自进化知识库

Ascend Apex 采用 **三层分级 + 实测覆写** 架构，保证新实战经验永久沉淀、旧错误永不重演：

| 层级 | 目录位置 | 规模 / 内容 | 优先级 |
|---|---|---|---|
| **Layer 0 · 只读硬件底座** | `knowledge-base/base/` | 经精准去毒的 Ascend 910B (`dav_c220`) Ascend C API 签名、Tiling 设计、同步审计、崩溃调试、X-Ray 数学与探针模板、工程样板 | 最低（遇冲突被 Layer 1 覆写） |
| **Layer 1 · 实证演化层** | `knowledge-base/evolved/` | **69 条真机实测规则**：`6` 条覆写铁律（`OVR`）+ `21` 条硬件/编译器铁律（`HW-001~021`）+ `6` 条评测法医定律（`JF`）+ `16` 条分层负优化黑名单（`6 HARD_BAN + 10 CONDITIONAL_WARN`）+ `20` 条 4 大算子族高杠杆模式（`PAT`）+ 1 页全量速查 `QUICKREF.md` | **最高（跨 2 题复现晋升 `[L2]`）** |
| **Layer 2 · 单题状态机** | `<op-dir>/KNOWLEDGE-BASE.md` & `kb/` | 由 `resources/op-kb-templates/` 自动生成：单题结构剖析、当前架构、负优化账本、历次提测日志、`directions.json`（含 `xray_map` 与 `hub_binding`） | 单题上下文状态源 |

<details>
<summary><b>📂 点击展开：完整仓库结构</b></summary>

```text
Ascend-Apex-Skill/
├── SKILL.md                             # Agent 入口规范、三轨路由与红线总览 (v2.2)
├── workflows/                           # 6 套标准化作战手册
│   ├── 00-output-protocol.md            #   跨 Harness 状态条、审批卡、结单卡与破局卡协议
│   ├── 01-stage-up-bootstrap.md         #   上阶段：Day-0 骨架、预毒化精度与 Top-50 体检
│   ├── 02-stage-mid-optimize.md         #   中阶段：跃迁/定权/打磨三轨优化与五道门禁
│   ├── 03-stage-down-submit-evolve.md   #   下阶段：安全提测、一键结算与四问蒸馏
│   ├── 04-bottleneck-breaker.md         #   瓶颈链路：3-Strike B1~B5 法医剖检与四分类破局
│   └── 05-xray-bisect.md                #   特种工具：黑盒隐藏集 Pass-Only X-Ray 延迟二分
├── scripts/                             # 13 个零外部重依赖自动化脚本
│   ├── kb/kb_manager.py                 #   O(1) 方向查询、规则切片、Hub 同步与自检
│   ├── opt/{bisect_tool,fast_ab,check_l1i_budget,check_score,diff_judge_score}.py
│   ├── submit/{submit_cannjudge,cannjudge_cli,project_files,session_store,...}.py
│   └── dev/op_helper.py
├── knowledge-base/
│   ├── base/                            # Layer 0：910B Ascend C 底座 + CANNJudge/X-Ray 手册
│   └── evolved/                         # Layer 1：69 条实证规则 + 4 算子族 + 实战案例 + INDEX.json
└── resources/
    └── op-kb-templates/                 # Layer 2：单题知识库与 4 族扩展模板
```

</details>

---

## 🔗 与 Ascend-Apex-Hub 协同

单兵作战用本仓库即可跑满全闭环；多人 / 多机 / 多 Agent 团队作战时，可无缝对接配套服务端 [**Coast-87/Ascend-Apex-Hub**](https://github.com/Coast-87/Ascend-Apex-Hub)：

- **签名快照同步**：从团队私有空间拉取经 Ed25519 签名验证的最新版本化 `QUICKREF.md` 快照；
- **10 维 + 参数区间检索**：`query-dir --use-hub --params W_out=256,T=32` 直连云端 `kb_search`，精准命中跨题同构规则；
- **防线 4 撤销联动**：当团队在 Hub 撤销过时规则（`invalidations` epoch 推进）时，本地受影响方向自动标黄待复核；
- **四问蒸馏回流**：单题突破后的经验与证据经 `skill_bridge` 幂等回流 Hub，由治理 Worker 审核发布惠及全队。

```bash
# 1. 登录 Hub Web 门户 (/login -> /manage#members) 签发个人 Agent Token (apx_...)
export APEX_HUB_URL="http://127.0.0.1:8000"
export APEX_HUB_TOKEN="apx_your_agent_token"

# 2. 同步云端最新签名快照并校验连接
python3 $SKILL/scripts/kb/kb_manager.py sync-hub --op-dir $OP_DIR

# 3. 开启云端增强查询与撤销联动
python3 $SKILL/scripts/kb/kb_manager.py query-dir --op-dir $OP_DIR --use-hub --params W_out=64
```

---

## 📜 版本演进

- **`v2.2.0`**（2026-12-09）：基于 `06-PadV3Grad` R16 7 探针 X-Ray 实战升级——新增 `JF-006` 冷启动折算警示、X-Ray 预期提分硬门禁、`check_score.py --settle` 一键结单、`fast_ab.py --batch-msprof`、条件化 `OVR-001/006`、`XRAY-CLEAN` 探针静态拦截与 `NEG-C10`。
- **`v2.0.0`**（2026-12-09）：Layer 0 精准去毒（减重 5.29 MB）、引入 `QUICKREF.md` O(1) 方向查询、差距驱动三轨路由、四道实时方向纠正与 `bisect_tool.py` 四合一二分引擎。
- **`v1.0.0 ~ v1.2.5`**（2026-12-06 ~ 12-08）：沉淀 01/02/03/06/07/08/09 七题真机冲榜经验，构建 67 条初始实证规则与四阶段状态机。

---

<div align="center">

**Built for Ascend 910B (`dav_c220`) · Paired with [`Ascend-Apex-Hub`](https://github.com/Coast-87/Ascend-Apex-Hub)**

</div>
