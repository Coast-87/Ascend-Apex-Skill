---
op_name: "{{OP_NAME}}"
problem_id: "{{PROBLEM_ID}}"
archetype: "{{ARCHETYPE}}"
archetype_name: "{{ARCHETYPE_NAME}}"
phase: "up"
status: "ACTIVE"
cann_version: "9.1.0"
score: 0.0
best_score: 0.0
rank: 0
best_submission_id: ""
plateau_streak: 0
plateau_thresholds:
  lt50: 3.0
  mid50_65: 1.5
  gt65: 0.8
synced_kb_version: "{{KB_VERSION}}"
last_updated: "{{DATE}}"
adaptive_modules:
{{ADAPTIVE_MODULES_YAML}}
---

# {{OP_NAME}} 自适应知识库（单一事实源入口）

> **使用规范**：本文件只保留**当前生效基线与下轮聚焦**；历史实测账本见 [kb/04-iteration-log.md](./kb/04-iteration-log.md)，已证伪方案见 [kb/03-negative-ledger.md](./kb/03-negative-ledger.md)。
> **状态机联动**：当 `plateau_streak >= 3` 时强制停止常规微调，切入 `ascend-apex` 【瓶颈链路】（`workflows/04-bottleneck-breaker.md`）。

## 1. 当前状态速览

| 项 | 当前生效值 |
|---|---|
| 算子族 | `{{ARCHETYPE}}`（{{ARCHETYPE_NAME}}） |
| 当前阶段 / 状态 | `up` / `ACTIVE` |
| 线上最新得分 / 历史最高 | `0.0` / `0.0`（排名 `#—`） |
| 连续无大幅提升计数 (`plateau_streak`) | **`0 / 3`** |
| 最新稳定备份 | *(待首次提测后填写 `code.bak-<id>`)* |
| 同步的 Layer 1 全局 KB 版本 | `v{{KB_VERSION}}` |

## 2. 知识库分册导航

- **评测口径与硬件硬上界**：[kb/01-forensics.md](./kb/01-forensics.md)
- **当前生效架构与阈值（单一事实源）**：[kb/02-current-arch.md](./kb/02-current-arch.md)
- **本题负优化证伪台账**：[kb/03-negative-ledger.md](./kb/03-negative-ledger.md)
- **历次提测与 `msprof` A/B 账本**：[kb/04-iteration-log.md](./kb/04-iteration-log.md)
{{ADAPTIVE_LINKS}}

## 3. 本轮 / 下轮主攻方向

1. 完成 `ref-tbe` 语义与硬件上界盘点，补齐 [kb/01-forensics.md](./kb/01-forensics.md)；
2. 跑通 0→1 泛化自验与原生 TBE 交叉对拍，拿到首个平台 Pass 基线。
