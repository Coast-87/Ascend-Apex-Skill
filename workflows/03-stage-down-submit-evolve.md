# 阶段【下】：受控提测、线上差分复盘与「知识再训练入库」

> **职责**：管好最后一次提测计分（`latest`）的高风险出口，从每一次线上评测中榨干隐藏集信息，并强制完成 **「训练 → 蒸馏 → 写回知识库」** 闭环，让整个知识库越练越强。

---

## Step 1：提测前铁律与准备（绝不越权）

> 输出审批请求时，严格使用 [00-output-protocol.md](./00-output-protocol.md) 中的 **「标准组件 3：提测审批申请卡」**；出分复盘后严格使用 **「标准组件 4：轮次结单与知识库演化卡」**（可由 `diff_judge_score.py --markdown` 辅助生成）。

### ⛔ 铁律 0：未经用户明确同意，严禁调用 `submit`！
- CANNJudge 采用 `ranking_submission_mode = "latest"`——**只有最后一次提交算分**，一次草率提交会覆盖更优历史成绩。
- 提测前必须先完成：
  1. **备份当前已验证代码**：复制当前线上稳定版 `code/` 为 `code.bak-<last_id>`；
  2. **检查无调试残留**：核查 `op_host/`、`op_kernel/` 无强制 `tilingKey`、无探针宏；
  3. **执行 `dry-run` 预检**（不触达平台，校验只读模板逐字节一致与 editable 清单）：
     ```bash
     python3 <skill_root>/scripts/submit/submit_cannjudge.py dry-run --project-dir <op-dir>
     ```
  4. **向用户汇报并请求明确批准**，写清：改了什么 / 本地 `msprof` A/B 与精度门禁结果 / L1I 体检结果 / 预期提分收益。
- **得到用户明确同意后**，才执行带硬门禁的提交：
  ```bash
  python3 <skill_root>/scripts/submit/submit_cannjudge.py submit \
    --project-dir <op-dir> --confirm-submit --note "<改动要点与本地A/B收益>"
  ```
- 登录问题（无 tty 改用 `--password-stdin`、RSA 登录、载荷格式细节）按需查 `knowledge-base/base/cannjudge/`（`linux-login.md` / `rsa-login.md` / `kernel-project.md`）。

---

## Step 2：一键线上直连结算、防线 3 快反纠偏与 `plateau_streak` 判定
提交完成后，**首选一条命令完成查榜 + 算分 + 纠偏 + 落盘 + 蒸馏提示**（替代手工抄写 10 个参数给 `diff_judge_score.py`；若接入 `Ascend-Apex-Hub` 可同步经 `skill_bridge settle-round`）：
```bash
python3 <skill_root>/scripts/opt/check_score.py \
  --project-dir <op-dir> \
  --expect-sub <submissionId> \
  --settle \
  [--active-dir <dir_id> --local-warm-gain <rw> --note "<改动要点>"] \
  --markdown
```
（如需离线从本地 JSON 结算，仍可直接调用 `scripts/opt/diff_judge_score.py --op-dir <op-dir> --result-json ... --update-kb`。）
脚本自动完成：
1. 直连原站拉取最新 `score`、`rank`、`tbest` 与 `vis_t`，并自动校验 `code/` 无 X-Ray 探针残留；
2. 计算公开 5 例 `vis_sum`、`vis_avg` 与反推隐藏 45 例 `hid45_avg`；
3. **防线 3 单轮快反方向纠正**（旁路写回 `kb/directions.json`，不改变原 `KNOWLEDGE-BASE.md` 格式）：
   - **公隐反号**（`Δvis > +1.0` 且 `Δhid45 < -0.5`）→ 写入 `VIS_HID_DIVERGE`，立刻锁定本地回退档位为隐藏重仓区；
   - **高增无感**（`local_warm_gain >= 1.10×` 但 `Δhid45 < +0.3`）→ 1 轮直接标为 `PRUNED_LOW_WEIGHT` 转舵，不浪费后续轮次；
   - **跌破最优** → 写入 `SCORE_REGRESSION` 提示评估从 `code.bak-<best>` 回滚保护 `latest` 榜单；
4. 按分档门槛判定本轮是否属于「大幅提升」与 3-Strike 兜底熔断：
   - **达标**：重置 `plateau_streak = 0`，将本次设为新基线；
   - **未达标**（含倒退、微涨、拉锯）：`plateau_streak += 1`；
   - **一旦 `plateau_streak >= 3`**：输出 `🚨 BOTTLENECK_TRIGGERED`（退出码 `3`）并将 `phase` 切换为 `bottleneck`，**下一轮强制执行 [04-bottleneck-breaker.md](./04-bottleneck-breaker.md)！**
5. **P2 蒸馏低摩擦提示**：若本轮出现新负优化、线上大幅偏离本地预期或触发 3-Strike，自动打印可直接执行的 `kb_manager.py add-entry` 入库命令骨架，降低回流 Layer 1 的遗漏率。

---

## Step 3：强制「知识再训练入库」四问蒸馏协议（每轮必做！）

> **知识库不是死文档**：每一轮实测、提测或踩坑结束后，必须过一遍下方 **4 问蒸馏清单**，把新学到的东西沉淀进知识库！

| # | 蒸馏问题 | 命中后的写回目标与命令 |
|---:|---|---|
| **Q1** | 本轮是否发现了**新的 910B (`dav_c220`) / CANN 9.1.0 硬件、编译器行为或平台坑位**？或推翻了 Layer 0 / Layer 1 的某条旧结论？ | • 写入 Layer 1 `hardware-laws.md` / `overrides.md` / `judge-forensics.md`；<br/>• 首次实证标 `[L1 单题实测]`；若在其他题复现，执行 `kb_manager.py promote` 晋升为 `[L2 跨题铁律]`；<br/>• 若推翻旧结论，**原地覆写旧条目**并在 `CHANGELOG.md` 留痕，禁止留存矛盾陈述！ |
| **Q2** | 本轮是否验证出**新的算子族优化模式 / 阈值法则**？或遇到了现有 4 族覆盖不到的**全新计算范式**？ | • 追加到 `knowledge-base/evolved/families/<archetype>.md`；<br/>• 若是全新算子范式，运行 `kb_manager.py add-family --name <slug> ...` **自适应扩展新分册**并自动注册进 `INDEX.json`！ |
| **Q3** | 本轮是否有**实测退化、崩溃或精度的负优化反例**？ | • 单题专属的记入 `<op-dir>/kb/03-negative-ledger.md`；<br/>• 具跨题警示价值的强制写入 Layer 1 `negative-blacklist.md`（写清退化幅度、硬件根因、适用边界）。 |
| **Q4** | 本题的**现行架构、最优阈值、符号体积、分数、权重判断**是否发生变化？ | • **覆盖更新** `<op-dir>/KNOWLEDGE-BASE.md` 与 `kb/02-current-arch.md`（保持单一事实源）；<br/>• **追加记录** `<op-dir>/kb/04-iteration-log.md`；<br/>• 若更新了 Layer 1，确保 `CHANGELOG.md` 递增修订记录并运行 `kb_manager.py doctor` 校验完整性。 |

**常用入库命令**：
```bash
# 向 Layer 1 增量追加一条新知识并自动登记 CHANGELOG
python3 <skill_root>/scripts/kb/kb_manager.py add-entry \
  --target hardware-laws \
  --title "<简明标题>" \
  --level L1 \
  --source "<题号与轮次>" \
  --conclusion "<生效结论与动作>" \
  --evidence "<msprof/平台实测数据>" \
  --boundary "<适用边界/避坑>"

# 在第 2 道题复现后，将某条目从 [L1] 晋升为 [L2 跨题铁律]
python3 <skill_root>/scripts/kb/kb_manager.py promote --id HW-001 --source "<新复现题号>"

# 团队协作：导出本机新训练的 Layer 1 增量包 / 合并队友训练的新知识
python3 <skill_root>/scripts/kb/kb_manager.py export-evolved --output ./evolved-patch.json
python3 <skill_root>/scripts/kb/kb_manager.py merge-evolved --input ./teammate-patch.json
```
