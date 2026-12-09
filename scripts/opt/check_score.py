#!/usr/bin/env python3
"""CANNJudge 实时查榜、隐藏分（est_hid）反算与 Top-50 差距轨定位工具。

内置于 ascend-apex v2.1（收归自 cannjudge-xray-bisect），兼作：
1. 日常提测后的零缓存直连验分（--expect-sub 防看板旧快照误读）；
2. Pass 后的 Top-50 / Top-10 断层墙扫描与差距轨（LEAPFROG / TARGET / POLISH）判定；
3. Pass-Only 延迟二分探针（workflows/05-xray-bisect.md）的实时反算与恢复验收。
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _import_cannjudge_cli() -> Any:
    here = Path(__file__).resolve()
    candidates = [
        here.parents[1] / "submit",  # ascend-apex/scripts/submit/
        here.parents[2] / "cannjudge-submit" / "scripts",
        here.parents[3] / "tools" / "cannjudge",
    ]
    # Also scan cwd upwards for .skills/cannjudge-submit/scripts
    cur = Path.cwd().resolve()
    for parent in [cur] + list(cur.parents)[:4]:
        candidates.append(parent / ".skills" / "cannjudge-submit" / "scripts")
        candidates.append(parent / "ICT-CANN-OPS" / ".skills" / "cannjudge-submit" / "scripts")
    for c in candidates:
        if (c / "cannjudge_cli.py").is_file():
            sys.path.insert(0, str(c))
            import cannjudge_cli  # type: ignore

            return cannjudge_cli
    raise FileNotFoundError(
        "找不到 cannjudge_cli.py，请确认 ascend-apex/scripts/submit/ 或仓库 .skills/cannjudge-submit/scripts/ 存在"
    )


def _resolve_problem_id(problem_id: Optional[str], project_dir: Optional[str]) -> str:
    if problem_id:
        return problem_id.strip()
    if project_dir:
        p = Path(project_dir)
        for name in (".cannjudge-project.json", "problem.json"):
            for base in (p, p.parent, p / "code"):
                f = base / name
                if f.is_file():
                    data = json.loads(f.read_text(encoding="utf-8"))
                    pid = data.get("problem_id") or data.get("_id") or data.get("objectId")
                    if pid:
                        return str(pid).strip()
    raise ValueError(
        "请通过 --problem-id 指定题号，或通过 --project-dir 指向含 .cannjudge-project.json / problem.json 的目录"
    )


def _compute_row_metrics(
    row: Dict[str, Any],
    tbest: List[float],
    total_cases: int,
    hit_threshold_us: float,
) -> Dict[str, Any]:
    vis_n = len(tbest)
    hid_n = max(total_cases - vis_n, 1)
    score = float(row.get("score") or 0.0)
    res = row.get("result") or []
    vis_t: List[Optional[float]] = []
    vis_s: List[float] = []
    for idx in range(vis_n):
        item = res[idx] if idx < len(res) and isinstance(res[idx], dict) else {}
        t = item.get("time")
        t_val = float(t) if t is not None else None
        vis_t.append(t_val)
        b_val = tbest[idx]
        if b_val and t_val and t_val > 0:
            vis_s.append(min(100.0, 100.0 * b_val / t_val))
        else:
            vis_s.append(0.0)
    vis_avg = sum(vis_s) / vis_n if vis_n > 0 else 0.0
    if total_cases > vis_n:
        est_hid = (score * total_cases - vis_avg * vis_n) / hid_n
    else:
        est_hid = score
    vis_hit = [bool(t is not None and t > hit_threshold_us) for t in vis_t]
    return {
        "rank": row.get("rank"),
        "user_id": row.get("user_id"),
        "nickname": row.get("nickname") or row.get("team_name") or "",
        "submission_id": row.get("submission_id"),
        "score": score,
        "vis_avg": vis_avg,
        "est_hid": est_hid,
        "vis_t": vis_t,
        "vis_hit": vis_hit,
        "vis_n": vis_n,
        "total_cases": total_cases,
    }


def _fetch_ranking(
    cli: Any,
    pid: str,
    target_uid: str,
    max_pages: int,
    top_n: int,
) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]], List[float], int]:
    found: Optional[Dict[str, Any]] = None
    top_rows: List[Dict[str, Any]] = []
    tbest: List[float] = []
    total_cases = 50

    try:
        pr = cli.session.get(f"https://cannjudge.cn/api/problems/{pid}", timeout=15)
        if pr.ok:
            pd = pr.json()
            pobj = pd.get("data", pd)
            tcs = pobj.get("testcases")
            if isinstance(tcs, list) and len(tcs) > 0:
                total_cases = len(tcs)
    except Exception:
        pass

    for page in range(1, max_pages + 1):
        r = cli.session.get(
            f"https://cannjudge.cn/api/problems/{pid}/ranking?page={page}&size=100",
            timeout=15,
        )
        r.raise_for_status()
        d = r.json()
        if not tbest:
            tcs_meta = d.get("testcases") or []
            tbest = [float(t["tbest"]) for t in tcs_meta if isinstance(t, dict) and t.get("tbest")]
        rows = d.get("rows") or []
        if not rows:
            break
        if len(top_rows) < top_n:
            top_rows.extend(rows[: max(0, top_n - len(top_rows))])
        for row in rows:
            if row.get("user_id") == target_uid:
                found = row
                break
        if found is not None and len(top_rows) >= top_n:
            break

    return found, top_rows, tbest, total_cases


def _classify_gap_tier(me: Dict[str, Any], top_metrics: List[Dict[str, Any]]) -> Dict[str, Any]:
    rank = int(me.get("rank") or 9999)
    ref50 = top_metrics[min(49, len(top_metrics) - 1)] if top_metrics else None
    ref10 = top_metrics[min(9, len(top_metrics) - 1)] if top_metrics else None
    est_gap_ratio = None
    if ref50 and me["est_hid"] > 0.5 and ref50["est_hid"] > 0:
        est_gap_ratio = round(ref50["est_hid"] / me["est_hid"], 2)
    if rank > 100 or (est_gap_ratio is not None and est_gap_ratio > 1.8):
        track = "LEAPFROG"
    elif rank > 50 or (est_gap_ratio is not None and est_gap_ratio > 1.25):
        track = "TARGET"
    else:
        track = "POLISH"
    return {
        "track": track,
        "est_gap_ratio_vs_top50": est_gap_ratio,
        "top50_score": round(ref50["score"], 2) if ref50 else None,
        "top50_est_hid": round(ref50["est_hid"], 2) if ref50 else None,
        "top10_score": round(ref10["score"], 2) if ref10 else None,
        "top10_est_hid": round(ref10["est_hid"], 2) if ref10 else None,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="CANNJudge 实时查榜、est_hid 反算与差距轨判定")
    parser.add_argument("--problem-id", help="24 位 problemId（可省略，配合 --project-dir 自动解析）")
    parser.add_argument("--project-dir", help="算子工程目录（自动读取 .cannjudge-project.json / problem.json）")
    parser.add_argument("--expect-sub", help="期望看到的 submissionId（未刷到则自动重试，防旧快照误读）")
    parser.add_argument("--retry-sec", type=int, default=45, help="等待 --expect-sub 刷新的最大秒数（默认 45）")
    parser.add_argument("--baseline-hid", type=float, help="可选：基线 est_hid，用于打印差值")
    parser.add_argument("--hit-threshold-us", type=float, default=200.0, help="vis_hit 判定阈值（微秒，默认 200）")
    parser.add_argument("--max-pages", type=int, default=12, help="最大翻页数，每页 100 条（默认 12）")
    parser.add_argument("--top", type=int, default=0, help="可选：同时打印排行榜前 N 名 vis/est_hid 对照（建议 50 做差距体检）")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出结果")
    parser.add_argument("--settle", action="store_true", help="一键线上直连结算：自动调用 diff_judge_score.py 算分、判 3-Strike、回写 KB 并输出蒸馏提示")
    parser.add_argument("--active-dir", default="", help="配合 --settle：本轮主攻方向 ID（回写 directions.json 防线3）")
    parser.add_argument("--local-warm-gain", type=float, default=None, help="配合 --settle：本地目标桶 warm 加速比（如 1.20，用于低权重剪枝检测）")
    parser.add_argument("--note", default="", help="配合 --settle：本轮提交备注")
    parser.add_argument("--markdown", action="store_true", help="配合 --settle：打印统一 Markdown 结单对比卡")
    parser.add_argument("--no-update-kb", action="store_true", help="配合 --settle：仅打印结算判定，不写回 KNOWLEDGE-BASE.md")
    parser.add_argument("--allow-dirty-probe", action="store_true", help="配合 --settle：跳过 code/op_kernel 探针残留检查（仅调试用）")
    args = parser.parse_args()

    cannjudge_cli = _import_cannjudge_cli()
    cli = cannjudge_cli.CANNJudgeClient()
    cli.load_session()
    pid = _resolve_problem_id(args.problem_id, args.project_dir)
    uid = cli.user_id

    deadline = time.time() + max(0, args.retry_sec)
    found = None
    top_rows: List[Dict[str, Any]] = []
    tbest: List[float] = []
    total_cases = 50
    fetch_top = max(args.top, 50)

    while True:
        found, top_rows, tbest, total_cases = _fetch_ranking(
            cli, pid, uid, args.max_pages, fetch_top
        )
        if not args.expect_sub:
            break
        if found is not None and str(found.get("submission_id")) == args.expect_sub:
            break
        if time.time() >= deadline:
            cur = found.get("submission_id") if found else None
            print(
                f"[WARN] 超时未刷到 expect_sub={args.expect_sub}，当前线上 submission_id={cur}",
                file=sys.stderr,
            )
            return 2
        time.sleep(3)

    if found is None:
        print(f"未在排行榜前 {args.max_pages} 页找到当前账号（user_id={uid}）", file=sys.stderr)
        return 1

    me = _compute_row_metrics(found, tbest, total_cases, args.hit_threshold_us)
    if args.baseline_hid is not None:
        me["delta_hid_vs_baseline"] = me["est_hid"] - args.baseline_hid

    all_top_metrics = [
        _compute_row_metrics(r, tbest, total_cases, args.hit_threshold_us)
        for r in top_rows
    ]
    gap_info = _classify_gap_tier(me, all_top_metrics)
    top_metrics = all_top_metrics[: args.top]

    if args.json:
        print(
            json.dumps(
                {"problem_id": pid, "tbest": tbest, "me": me, "gap": gap_info, "top": top_metrics},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    delta_str = ""
    if args.baseline_hid is not None:
        delta_str = f" (delta_hid={me['est_hid'] - args.baseline_hid:+.2f}%)"
    print(
        f"sub={me['submission_id']} rank=#{me['rank']} TOTAL={me['score']:.2f} "
        f"| vis({me['vis_n']})={me['vis_avg']:.2f}% | est_hid({me['total_cases'] - me['vis_n']})={me['est_hid']:.2f}%{delta_str}"
    )
    print(
        f"  gap_track={gap_info['track']} | ratio_vs_top50={gap_info['est_gap_ratio_vs_top50']}x "
        f"| #50={gap_info['top50_score']} (hid={gap_info['top50_est_hid']}%) "
        f"| #10={gap_info['top10_score']} (hid={gap_info['top10_est_hid']}%)"
    )
    print(f"  tbest = {[round(x, 3) for x in tbest]}")
    print(f"  vis_t = {[round(x, 2) if x is not None else None for x in me['vis_t']]}")
    print(f"  vis_hit(>{args.hit_threshold_us:g}us) = {me['vis_hit']}")

    if top_metrics:
        print(f"\n--- Top {len(top_metrics)} Leaderboard (vis vs est_hid) ---")
        for m in top_metrics:
            vt = [round(x, 2) if x is not None else None for x in m["vis_t"]]
            mark = " <-- YOU" if m["user_id"] == uid else ""
            print(
                f"  #{str(m['rank']):>3s} TOT={m['score']:6.2f} vis={m['vis_avg']:6.2f}% "
                f"hid={m['est_hid']:6.2f}% vt={vt}{mark}"
            )

    if args.settle:
        op_dir = Path(args.project_dir).resolve() if args.project_dir else Path.cwd().resolve()
        if not args.allow_dirty_probe:
            kdir = op_dir / "code" / "op_kernel"
            if kdir.is_dir():
                dirty_hits = []
                for kf in sorted(kdir.rglob("*")):
                    if kf.is_file() and kf.suffix.lower() in {".h", ".hpp", ".cpp", ".cc"}:
                        txt = kf.read_text(encoding="utf-8", errors="ignore")
                        if re.search(r"\b(xray_spin|XRAY_PROBE|__xray_)\b", txt):
                            dirty_hits.append(kf.name)
                if dirty_hits:
                    print(
                        f"\n❌ [XRAY-CLEAN FAIL] 检测到 code/op_kernel 残留探针代码 ({', '.join(dirty_hits)})，"
                        "已拒绝按正式轮次结算！请先还原纯净代码并覆盖 latest。",
                        file=sys.stderr,
                    )
                    return 4

        diff_script = Path(__file__).resolve().parent / "diff_judge_score.py"
        vis_vals = [x for x in me["vis_t"] if x is not None and x > 0]
        if len(vis_vals) != len(tbest) or not vis_vals:
            print("\n⚠️  [--settle] 公开用例耗时缺失，无法自动调用 diff_judge_score.py。", file=sys.stderr)
            return 1

        cmd = [
            sys.executable,
            str(diff_script),
            "--op-dir",
            str(op_dir),
            "--submission-id",
            str(me["submission_id"] or ""),
            "--total-score",
            f"{me['score']:.4f}",
            "--rank",
            str(int(me["rank"] or 0)),
            "--vis-times",
            ",".join(f"{x:.4f}" for x in vis_vals),
            "--best-times",
            ",".join(f"{x:.4f}" for x in tbest),
            "--total-cases",
            str(total_cases),
        ]
        if args.baseline_hid is not None:
            cmd += ["--prev-hid45", f"{args.baseline_hid:.4f}"]
        if args.active_dir:
            cmd += ["--active-dir", args.active_dir]
        if args.local_warm_gain is not None:
            cmd += ["--local-target-gain", f"{args.local_warm_gain:.4f}"]
        if args.note:
            cmd += ["--note", args.note]
        if args.markdown:
            cmd.append("--markdown")
        if not args.no_update_kb:
            cmd.append("--update-kb")

        print("\n--- Auto-Settle (diff_judge_score.py) ---", flush=True)
        proc = subprocess.run(cmd)
        skill_root = Path(__file__).resolve().parents[2]
        print("\n--- P2 知识蒸馏快捷提示 ---")
        print("若本轮发现新硬件规律/平台坑位/负优化，可直接执行以下模板沉淀进 Layer 1（免遗漏）：")
        print(
            f'  python3 "{skill_root / "scripts/kb/kb_manager.py"}" add-entry '
            f'--target hardware-laws --title "<简明标题>" --level L1 '
            f'--source "{op_dir.name} ({me["submission_id"]})" '
            f'--conclusion "<结论与生效动作>" --evidence "<实测数据>" --boundary "<适用边界>"'
        )
        return proc.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
