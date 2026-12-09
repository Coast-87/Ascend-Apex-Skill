#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CANNJudge 线上差分算分 + 隐藏集反演 + 3-Strike 瓶颈自动判定 (diff_judge_score.py).

依据:
  - [JF-002] hid45_avg = (50 * total_score - 5 * vis_avg) / 45
  - 3-Strike 规则: 连续 3 次有效提测未跨过当前分档大幅提升门槛 -> 自动触发 BOTTLENECK_TRIGGERED

用法:
  python3 diff_judge_score.py --op-dir ./03-CTCLossV2 --submission-id 1795022 \\
    --total-score 63.70 --rank 22 \\
    --vis-times 5.297,4.260,4.280,4.760,4.840 \\
    --best-times 4.057,3.730,3.700,4.033,3.953 --update-kb
"""

import argparse
import datetime
import json
import re
import sys
from pathlib import Path

if sys.platform == "win32":
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def parse_csv_floats(s: str):
    vals = [float(x.strip()) for x in s.split(",") if x.strip()]
    if not vals:
        raise ValueError("空的浮点列表")
    return vals


def extract_from_result_json(path: Path):
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    data = raw.get("data", raw)
    total = float(data.get("score") or data.get("total_score") or 0.0)
    sub_id = str(data.get("id") or data.get("_id") or data.get("submission_id") or "")
    vis_t, best_t = [], []
    for tc in data.get("testcases") or data.get("results") or []:
        t = tc.get("time")
        b = tc.get("best_time")
        if t is not None and b is not None and float(t) > 0 and float(b) > 0:
            vis_t.append(float(t))
            best_t.append(float(b))
    return sub_id, total, vis_t, best_t


def read_yaml_header(kb_path: Path):
    if not kb_path.is_file():
        return {}, ""
    text = kb_path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end == -1:
        return {}, text
    hdr_block = text[3:end].strip()
    body = text[end + 4 :]
    meta = {}
    in_thresh = False
    thresh = {}
    for line in hdr_block.splitlines():
        if re.match(r"^\s*plateau_thresholds\s*:", line):
            in_thresh = True
            continue
        if in_thresh and line.startswith("  "):
            m = re.match(r"^\s*([A-Za-z0-9_]+)\s*:\s*(.+)$", line)
            if m:
                thresh[m.group(1)] = float(m.group(2).strip().strip('"'))
            continue
        else:
            in_thresh = False
        m = re.match(r"^([A-Za-z0-9_]+)\s*:\s*(.*)$", line)
        if m:
            k, v = m.group(1), m.group(2).strip().strip('"')
            meta[k] = v
    if thresh:
        meta["plateau_thresholds"] = thresh
    return meta, text


def get_threshold(prev_score: float, meta: dict) -> float:
    th = meta.get("plateau_thresholds") or {}
    lt50 = float(th.get("lt50", 3.0))
    mid = float(th.get("mid50_65", 1.5))
    gt65 = float(th.get("gt65", 0.8))
    if prev_score < 50.0:
        return lt50
    if prev_score <= 65.0:
        return mid
    return gt65


def update_kb_files(
    op_dir: Path,
    sub_id: str,
    total: float,
    delta_total: float,
    rank: int,
    vis_sum: float,
    vis_avg: float,
    hid45_avg: float,
    delta_hid45,
    new_streak: int,
    new_phase: str,
    best_score: float,
    best_sub: str,
    note: str,
):
    kb_path = op_dir / "KNOWLEDGE-BASE.md"
    if kb_path.is_file():
        text = kb_path.read_text(encoding="utf-8")
        end = text.find("\n---", 3)
        if text.startswith("---") and end != -1:
            hdr = text[:end]
            rest = text[end:]
            repl = {
                "score": f"{total:.2f}",
                "best_score": f"{best_score:.2f}",
                "rank": str(rank),
                "best_submission_id": f'"{best_sub}"',
                "plateau_streak": str(new_streak),
                "phase": f'"{new_phase}"',
                "last_updated": f'"{datetime.date.today().isoformat()}"',
            }
            for k, v in repl.items():
                hdr, cnt = re.subn(rf"(?m)^{k}\s*:.*$", f"{k}: {v}", hdr)
                if cnt == 0:
                    hdr += f"\n{k}: {v}"
            kb_path.write_text(hdr + rest, encoding="utf-8")

    log_path = op_dir / "kb" / "04-iteration-log.md"
    if log_path.is_file():
        log_text = log_path.read_text(encoding="utf-8")
        d_tot = f"{delta_total:+.2f}"
        d_hid = f"{delta_hid45:+.2f}" if delta_hid45 is not None else "—"
        row = (
            f"| {datetime.date.today().isoformat()} | {datetime.date.today().isoformat()} "
            f"| `{sub_id}` | `{total:.2f}` (`{d_tot}`) | `#{rank}` "
            f"| `{vis_sum:.3f}` | `{vis_avg:.2f}` | `{hid45_avg:.2f}` (`{d_hid}`) "
            f"| `{new_streak}/3` | {note or '—'} |"
        )
        marker = "## 2."
        if marker in log_text:
            parts = log_text.split(marker, 1)
            log_text = parts[0].rstrip() + "\n" + row + "\n\n" + marker + parts[1]
        else:
            log_text = log_text.rstrip() + "\n" + row + "\n"
        log_path.write_text(log_text, encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description="CANNJudge 差分算分与 3-Strike 瓶颈自动判定")
    ap.add_argument("--op-dir", default="", help="赛题目录（含 KNOWLEDGE-BASE.md，可选）")
    ap.add_argument("--result-json", default="", help="直接读取 submit_cannjudge.py 保存的 last_result.json")
    ap.add_argument("--submission-id", default="", help="本次提交 ID")
    ap.add_argument("--total-score", type=float, default=None, help="平台 50 例总分")
    ap.add_argument("--rank", type=int, default=0, help="当前排名")
    ap.add_argument("--vis-times", default="", help="公开 5 例耗时 (µs)，逗号分隔")
    ap.add_argument("--best-times", default="", help="公开 5 例 best_time (µs)，逗号分隔")
    ap.add_argument("--prev-score", type=float, default=None, help="上轮总分（不填则从 KB YAML 读）")
    ap.add_argument("--prev-vis-sum", type=float, default=None, help="上轮 vis_sum (µs)")
    ap.add_argument("--prev-hid45", type=float, default=None, help="上轮 hid45_avg")
    ap.add_argument("--prev-streak", type=int, default=None, help="上轮 plateau_streak")
    ap.add_argument("--local-geomean", type=float, default=None, help="本地全矩阵背靠背几何平均加速比（如 1.12）")
    ap.add_argument("--total-cases", type=int, default=50, help="总用例数（默认 50）")
    ap.add_argument("--note", default="", help="本轮备注")
    ap.add_argument("--markdown", action="store_true", help="按统一输出协议额外打印 Markdown 结单对比表")
    ap.add_argument("--update-kb", action="store_true", help="自动回写 KNOWLEDGE-BASE.md 与 kb/04-iteration-log.md")
    ap.add_argument("--active-dir", default="", help="可选：本轮主攻的方向 ID（用于旁路联动 directions.json 防线3快反纠偏）")
    ap.add_argument("--prev-vis-avg", type=float, default=None, help="可选：上轮 vis_avg（用于公隐反号检测）")
    ap.add_argument("--local-target-gain", type=float, default=None, help="可选：本地目标调度加速比（如 1.20，用于低权重剪枝检测）")
    args = ap.parse_args()

    sub_id = args.submission_id
    total = args.total_score
    vis_times = parse_csv_floats(args.vis_times) if args.vis_times else []
    best_times = parse_csv_floats(args.best_times) if args.best_times else []

    if args.result_json:
        j_id, j_tot, j_vt, j_bt = extract_from_result_json(Path(args.result_json))
        sub_id = sub_id or j_id
        total = total if total is not None else j_tot
        vis_times = vis_times or j_vt
        best_times = best_times or j_bt

    if total is None or not vis_times or len(vis_times) != len(best_times):
        raise SystemExit("请提供有效的 --total-score、--vis-times 和等长的 --best-times（或 --result-json）。")

    n_vis = len(vis_times)
    n_hid = args.total_cases - n_vis
    vis_sum = sum(vis_times)
    per_case = [min(100.0, 100.0 * b / t) for t, b in zip(vis_times, best_times)]
    vis_avg = sum(per_case) / n_vis
    hid_avg = (args.total_cases * total - n_vis * vis_avg) / n_hid

    meta = {}
    op_dir = Path(args.op_dir).resolve() if args.op_dir else None
    if op_dir:
        meta, _ = read_yaml_header(op_dir / "KNOWLEDGE-BASE.md")

    prev_score = args.prev_score if args.prev_score is not None else float(meta.get("score") or 0.0)
    prev_best = float(meta.get("best_score") or prev_score)
    prev_best_sub = str(meta.get("best_submission_id") or "")
    prev_streak = args.prev_streak if args.prev_streak is not None else int(meta.get("plateau_streak") or 0)

    delta_total = total - prev_score
    delta_hid = (hid_avg - args.prev_hid45) if args.prev_hid45 is not None else None
    threshold = get_threshold(prev_score, meta)

    # Tiered plateau judgment with dynamic best_time drift guard
    drift_override = False
    if args.prev_vis_sum and args.local_geomean:
        vis_drop_ratio = (args.prev_vis_sum - vis_sum) / args.prev_vis_sum
        if vis_drop_ratio >= 0.08 and args.local_geomean >= 1.08:
            drift_override = True

    if prev_score == 0.0:
        verdict = "BASELINE_SET"
        new_streak = 0
        new_phase = "mid"
    elif delta_total >= threshold:
        verdict = "BREAKTHROUGH"
        new_streak = 0
        new_phase = "mid"
    elif drift_override:
        verdict = "DRIFT_REVIEW_NEEDED"
        new_streak = prev_streak
        new_phase = meta.get("phase") or "mid"
    else:
        new_streak = prev_streak + 1
        if new_streak >= 3:
            verdict = "BOTTLENECK_TRIGGERED"
            new_phase = "bottleneck"
        else:
            verdict = "NO_MAJOR_GAIN"
            new_phase = "mid"

    new_best = max(prev_best, total)
    new_best_sub = sub_id if total >= prev_best else prev_best_sub

    print(f"=== CANNJudge 线上差分与瓶颈判定报告 (提交: {sub_id or 'N/A'}) ===")
    print(f"总分: {total:.2f} (上轮 {prev_score:.2f}, Δ = {delta_total:+.2f} | 当前分档门槛: +{threshold:.2f})")
    print(f"公开 {n_vis} 例: vis_sum = {vis_sum:.3f} µs | vis_avg = {vis_avg:.2f} | 单项 = {[round(x, 2) for x in per_case]}")
    hid_line = f"反推隐藏 {n_hid} 例均分: hid{n_hid}_avg = {hid_avg:.2f}"
    if delta_hid is not None:
        hid_line += f" (Δ = {delta_hid:+.2f})"
    print(hid_line)
    print(f"瓶颈计数 plateau_streak: {prev_streak} -> {new_streak} / 3 | 判定: {verdict}")

    if verdict == "BOTTLENECK_TRIGGERED":
        print("\n🚨 [BOTTLENECK_TRIGGERED] 连续 3 次未达大幅提升门槛！严禁继续第 4 次常规微调。")
        print("👉 强制切入 workflows/04-bottleneck-breaker.md 执行 B1–B5 深度破局协议！")
    elif verdict == "DRIFT_REVIEW_NEEDED":
        print("\n⚠️  分数增幅未达门槛，但绝对 vis_sum 降幅 >= 8% 且本地 geomean >= 1.08×，疑似他人刷榜导致 best_time 漂移，请人工复核。")
    elif delta_total < 0:
        print("\n⚠️  本轮总分低于上轮！因平台 latest 计分，请立即评估是否经用户同意回滚至历史最优备份。")

    if args.markdown:
        op_label = meta.get("op_name") or (op_dir.name if op_dir else "Op")
        arch_label = meta.get("archetype") or "unknown"
        alarm = " 🚨" if new_streak >= 3 else ""
        prev_vsum = f"{args.prev_vis_sum:.3f} µs" if args.prev_vis_sum else "—"
        prev_hid_s = f"{args.prev_hid45:.2f}" if args.prev_hid45 is not None else "—"
        d_hid_s = f"{delta_hid:+.2f}" if delta_hid is not None else "—"
        next_step = "🚨 强制转入【瓶颈链路】B1–B5 深度破局" if new_streak >= 3 else "完成四问蒸馏入库后进入下轮【中】调优"
        print("\n--- UNIFIED MARKDOWN CARD ---")
        print(f"[Ascend-Apex | {op_label} | 族: {arch_label} | 阶段: 【下】提测复盘 (3/4) | 分数: {total:.2f} (#{args.rank or '—'}) | 瓶颈: {new_streak}/3{alarm}]")
        print(f"进度: [■■■■□] 75% — 已完成线上差分与瓶颈判定 ({verdict})；下一步：{next_step}\n")
        print(f"| 指标 | 上轮 | 本轮 (`{sub_id or 'N/A'}`) | 净变化 (`Δ`) | 判定 |")
        print("|---|---:|---:|---:|---|")
        print(f"| {args.total_cases} 例总分 / 排名 | `{prev_score:.2f}` | **`{total:.2f}`** (`#{args.rank or '—'}`) | **`{delta_total:+.2f}`** | `{verdict}` |")
        print(f"| 公开 {n_vis} 例 `vis_sum` / `vis_avg` | `{prev_vsum}` | `{vis_sum:.3f} µs` / `{vis_avg:.2f}` | — | — |")
        print(f"| 反推隐藏 {n_hid} 例 `hid{n_hid}_avg` | `{prev_hid_s}` | **`{hid_avg:.2f}`** | **`{d_hid_s}`** | — |")
        print(f"| 瓶颈计数 `plateau_streak` | `{prev_streak}/3` | **`{new_streak}/3`** | — | `{'满3熔断' if new_streak >= 3 else '常态继续'}` |")

    if args.update_kb:
        if not op_dir:
            raise SystemExit("--update-kb 需要同时指定 --op-dir")
        update_kb_files(
            op_dir=op_dir,
            sub_id=sub_id or "manual",
            total=total,
            delta_total=delta_total,
            rank=args.rank,
            vis_sum=vis_sum,
            vis_avg=vis_avg,
            hid45_avg=hid_avg,
            delta_hid45=delta_hid,
            new_streak=new_streak,
            new_phase=new_phase,
            best_score=new_best,
            best_sub=new_best_sub,
            note=args.note,
        )
        print(f"[update-kb] 已同步回写 {op_dir / 'KNOWLEDGE-BASE.md'} 与 kb/04-iteration-log.md")
        # Defense 3: Sidecar single-round course correction in kb/directions.json (never touches KB/log format)
        dir_file = op_dir / "kb" / "directions.json"
        if dir_file.is_file():
            try:
                dstore = json.loads(dir_file.read_text(encoding="utf-8"))
                dirs = dstore.get("directions", [])
                target_d = None
                if args.active_dir:
                    target_d = next((d for d in dirs if d.get("dir_id") == args.active_dir), None)
                if target_d is None:
                    target_d = next((d for d in dirs if d.get("status") == "ACTIVE"), None)
                actions = []
                d_vis = (vis_avg - args.prev_vis_avg) if args.prev_vis_avg is not None else None
                if d_vis is not None and delta_hid is not None and d_vis > 1.0 and delta_hid < -0.5:
                    actions.append(("VIS_HID_DIVERGE", f"公隐反号(Δvis={d_vis:+.2f}, Δhid={delta_hid:+.2f})：锁定本地回退档位为隐藏重仓区，暂停原路线先补盲区"))
                if args.local_target_gain is not None and args.local_target_gain >= 1.10 and delta_hid is not None and delta_hid < 0.3:
                    actions.append(("LOW_WEIGHT_PROVEN", f"高增无感(本地 {args.local_target_gain:.2f}× 但 Δhid={delta_hid:+.2f})：1 轮实锤低权重，自动标为 PRUNED_LOW_WEIGHT 立即转舵"))
                if total < prev_best:
                    actions.append(("SCORE_REGRESSION", f"总分 {total:.2f} 低于历史最优 {prev_best:.2f}({prev_best_sub})：评估回滚保护 latest 榜单"))
                if target_d is not None and actions:
                    flags = target_d.setdefault("drift_flags", [])
                    hist = target_d.setdefault("correction_history", [])
                    for flag, msg in actions:
                        if flag not in flags:
                            flags.append(flag)
                        hist.append({"date": datetime.date.today().isoformat(), "submission_id": sub_id or "manual", "flag": flag, "note": msg})
                        if flag == "LOW_WEIGHT_PROVEN":
                            target_d["weight_signal"] = "LOW_PROVEN"
                            target_d["status"] = "PRUNED_LOW_WEIGHT"
                    target_d["last_updated"] = datetime.date.today().isoformat()
                    dir_file.write_text(json.dumps(dstore, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                if actions:
                    print("\n🧭 [防线3·单轮方向纠正触发]")
                    for flag, msg in actions:
                        print(f"  - [{flag}] {msg}")
            except Exception as exc:
                print(f"[warn] 旁路更新 directions.json 失败（不影响主结算）: {exc}")

    return 3 if verdict == "BOTTLENECK_TRIGGERED" else 0


if __name__ == "__main__":
    raise SystemExit(main())
