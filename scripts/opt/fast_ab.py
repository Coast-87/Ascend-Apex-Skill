#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ascend Apex 高频内循环 A/B 与 msprof 解析 + 防线2事中方向纠偏引擎 (fast_ab.py).

核心功能:
  1. 解析两份 msprof op_summary CSV (或目录/JSON 基准), 自动丢弃首条 warmup, 计算 warm 均值与 first3 均值,
     提取 dur / vec / scl / mte2 / mte3 / bankgroup_cflt / icache_miss 7 维指标并输出背靠背 A/B 差分表。
  2. 自动触发「防线2·本地事中方向纠偏」:
     - 撞 L1I 暗墙: vec/scl 降但 mte2 突增 (>1.25x) 或 icache_miss 暴涨 (>2x)
     - Bank Group 冲突: bankgroup_cflt > 0.05
     - 分布撕裂: 主分布涨但任意档位回退 < 0.95x
     - 本地收益枯竭: 同一方向连续 2 次 A/B 几何平均 < 1.03x -> 标记 LOCAL_DIMINISHING
  3. 支持跨机 (SSH) 一键: 源码静态门禁 -> 增量同步 op_host/op_kernel -> 远端构建 (可选单 Key 宏) -> L1I 检查。

示例:
  # 模式 A: 直接对比两份 msprof CSV (或基准 JSON) 并自动做防线2纠偏
  python3 fast_ab.py --base-csv ./base_op_summary.csv --cand-csv ./cand_op_summary.csv \
    --op-dir ./03-CTCLossV2 --dir-id D-SCH-GENERAL

  # 模式 B: 本地静态门禁 + SSH 同步到远端 npu6 并快速构建 + L1I 体检
  python3 fast_ab.py --sync-build --code-dir ./03-CTCLossV2-opt/code \
    --ssh-host npu6 --ssh-config .ssh/config --remote-dir /workspace/ctc_opt/code
"""

import argparse
import csv
import datetime
import json
import math
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

if sys.platform == "win32":
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

SCRIPT_DIR = Path(__file__).resolve().parent


def _fval(row: dict, keys: tuple, default: float = 0.0) -> float:
    for k in keys:
        v = row.get(k)
        if v is not None and str(v).strip() not in ("", "N/A", "NA", "-"):
            try:
                return float(str(v).strip())
            except ValueError:
                continue
    return default


def load_msprof_metrics(path: Path, op_filter: str = "", drop_warmup: int = 1):
    """Load op_summary CSV or simplified JSON {case_name: {dur, vec, scl, mte2, mte3, bg_cflt, icache}}."""
    if path.suffix.lower() == ".json":
        raw = json.loads(path.read_text(encoding="utf-8"))
        out = {}
        for k, v in raw.items():
            out[k] = {
                "warm": float(v.get("warm", v.get("dur", 0.0))),
                "first3": float(v.get("first3", v.get("warm", v.get("dur", 0.0)))),
                "vec": float(v.get("vec", 0.0)),
                "scl": float(v.get("scl", 0.0)),
                "mte2": float(v.get("mte2", 0.0)),
                "mte3": float(v.get("mte3", 0.0)),
                "bg_cflt": float(v.get("bg_cflt", 0.0)),
                "icache": float(v.get("icache", 0.0)),
                "count": int(v.get("count", 1)),
            }
        return out

    csv_files = [path] if path.is_file() else sorted(path.rglob("op_summary*.csv"))
    if not csv_files:
        raise SystemExit(f"未找到 op_summary*.csv: {path}")

    grouped = defaultdict(list)
    for cf in csv_files:
        with cf.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                op_name = row.get("Op Name") or row.get("OP Type") or row.get("Op Type") or ""
                if op_filter and op_filter.lower() not in op_name.lower():
                    continue
                dur = _fval(row, ("Task Duration(us)", "Task Duration (us)", "dur_us"))
                if dur <= 0:
                    continue
                shape_key = (
                    row.get("Case")
                    or row.get("Input Shapes")
                    or f"{op_name or 'op'}"
                ).strip('"')
                grouped[shape_key].append({
                    "dur": dur,
                    "vec": _fval(row, ("aiv_vec_time(us)", "aiv_vec_time")),
                    "scl": _fval(row, ("aiv_scalar_time(us)", "aiv_scalar_time")),
                    "mte2": _fval(row, ("aiv_mte2_time(us)", "aiv_mte2_time")),
                    "mte3": _fval(row, ("aiv_mte3_time(us)", "aiv_mte3_time")),
                    "bg_cflt": _fval(row, ("aiv_vec_bankgroup_cflt_ratio",)),
                    "icache": _fval(row, ("aiv_icache_miss_rate",)),
                })

    summary = {}
    for k, rows in grouped.items():
        # first3 uses first 3 post-warmup runs (or first 3 available)
        eff = rows[drop_warmup:] if len(rows) > drop_warmup else rows
        f3 = eff[:3]
        n = len(eff)
        summary[k] = {
            "warm": sum(r["dur"] for r in eff) / n,
            "first3": sum(r["dur"] for r in f3) / len(f3),
            "vec": sum(r["vec"] for r in eff) / n,
            "scl": sum(r["scl"] for r in eff) / n,
            "mte2": sum(r["mte2"] for r in eff) / n,
            "mte3": sum(r["mte3"] for r in eff) / n,
            "bg_cflt": sum(r["bg_cflt"] for r in eff) / n,
            "icache": sum(r["icache"] for r in eff) / n,
            "count": n,
        }
    return summary


def _infer_xray_bucket_weight(op_dir: str) -> float:
    if not op_dir:
        return 0.0
    dpath = Path(op_dir).resolve() / "kb" / "directions.json"
    if not dpath.is_file():
        return 0.0
    try:
        dstore = json.loads(dpath.read_text(encoding="utf-8"))
    except Exception:
        return 0.0
    xmap = dstore.get("xray_map") or {}
    if not isinstance(xmap, dict):
        return 0.0
    for key in (
        "target_bucket_weight",
        "primary_bucket_weight",
        "schMode_9_10_tiny_general_plus_fallback",
        "schMode_9_10_all",
    ):
        val = xmap.get(key)
        if isinstance(val, (int, float)) and val > 0:
            return float(val)
    return 0.0


def compare_ab(
    base_map: dict,
    cand_map: dict,
    op_dir: str = "",
    dir_id: str = "",
    xray_bucket_weight: float = 0.0,
    tier_min_gain: float = 1.5,
    min_warm_gain: float = 0.0,
) -> int:
    common = sorted(set(base_map) & set(cand_map))
    if not common:
        raise SystemExit("基线与候选没有共同用例 key，请检查 CSV/JSON。")

    warm_ratios = []
    f3_ratios = []
    alerts = []
    worst_case = ("", 999.0)
    best_case = ("", 0.0)

    print(f"=== Ascend Apex 背靠背 A/B 对比 ({len(common)} 档) ===")
    print(f"{'用例':<28} {'Base(µs)':>9} {'Cand(µs)':>9} {'Warm×':>7} {'F3×':>7} {'Scl%':>6} {'MTE2':>7} {'BG':>6} {'ICache':>7}")
    print("-" * 102)
    for k in common:
        b, c = base_map[k], cand_map[k]
        rw = b["warm"] / c["warm"] if c["warm"] > 0 else 1.0
        rf = b["first3"] / c["first3"] if c["first3"] > 0 else 1.0
        warm_ratios.append(rw)
        f3_ratios.append(rf)
        if rw < worst_case[1]:
            worst_case = (k, rw)
        if rw > best_case[1]:
            best_case = (k, rw)
        scl_pct = (100.0 * c["scl"] / c["warm"]) if c["warm"] > 0 else 0.0
        print(
            f"{k[:28]:<28} {b['warm']:9.2f} {c['warm']:9.2f} {rw:7.3f} {rf:7.3f} "
            f"{scl_pct:5.1f}% {c['mte2']:7.2f} {c['bg_cflt']:6.3f} {c['icache']:7.4f}"
        )

        # Defense 2 real-time drift checks per case
        if b["mte2"] > 0.2 and c["mte2"] > b["mte2"] * 1.25 and c["vec"] <= b["vec"] * 1.03 and c["scl"] <= b["scl"] * 1.03:
            alerts.append(("L1I_CLIFF_SUSPECT", f"{k}: vec/scl 未增但 mte2 {b['mte2']:.2f}->{c['mte2']:.2f} µs，疑似撞 16 KB L1I 红线 (HW-002)！"))
        if b["icache"] > 0.001 and c["icache"] >= b["icache"] * 2.0 and c["icache"] >= 0.01:
            alerts.append(("ICACHE_SPIKE", f"{k}: icache_miss {b['icache']:.4f}->{c['icache']:.4f} 暴涨 >=2×，请查 HW-002/HW-019/HW-021！"))
        if c["bg_cflt"] > 0.05:
            alerts.append(("BANKGROUP_CONFLICT", f"{k}: bankgroup_cflt={c['bg_cflt']:.3f} > 0.05，按 HW-007 加奇步长错位 (+32B/288B)。"))

    geo_warm = math.exp(sum(math.log(max(x, 1e-6)) for x in warm_ratios) / len(warm_ratios))
    geo_f3 = math.exp(sum(math.log(max(x, 1e-6)) for x in f3_ratios) / len(f3_ratios))
    print("-" * 102)
    print(f"几何平均: warm = {geo_warm:.4f}× | first3 = {geo_f3:.4f}× | 最优: {best_case[0]} ({best_case[1]:.3f}×) | 最差: {worst_case[0]} ({worst_case[1]:.3f}×)")

    # JF-006: Guard against cold-start / I-Cache only illusion
    if geo_f3 >= 1.03 and geo_warm < 1.03:
        eff_cold = 1.0 + 0.2 * (geo_f3 - 1.0)
        alerts.append((
            "COLD_ONLY_GAIN_WARN",
            f"仅 first3 提速 ({geo_f3:.3f}×) 而 warm 仅 {geo_warm:.3f}×：按 JF-006 线上冷启动折算率约 0.2×（等效仅 {eff_cold:.3f}×），严禁单靠 first3 提测！",
        ))

    if min_warm_gain > 0 and geo_warm < min_warm_gain:
        alerts.append((
            "BELOW_WARM_TARGET",
            f"warm 几何平均 {geo_warm:.3f}× 低于目标阈值 {min_warm_gain:.2f}×，请留在本地继续叠加架构改造。",
        ))

    eff_bucket = xray_bucket_weight if xray_bucket_weight > 0 else _infer_xray_bucket_weight(op_dir)
    if eff_bucket > 0:
        pred_warm_hid = eff_bucket * (geo_warm - 1.0)
        pred_cold_bonus = eff_bucket * 0.2 * max(0.0, geo_f3 - geo_warm)
        pred_total_hid = pred_warm_hid + pred_cold_bonus
        print(
            f"X-Ray 预期线上提分 (S_B={eff_bucket:.2f}%): "
            f"Δhid_warm = {pred_warm_hid:+.2f}% | 含 0.2× 冷启动折算 = {pred_total_hid:+.2f}% | 分档门槛 = +{tier_min_gain:.2f}%"
        )
        if pred_total_hid < tier_min_gain:
            alerts.append((
                "BELOW_XRAY_SUBMIT_GATE",
                f"X-Ray 预期提分 {pred_total_hid:+.2f}% < 分档门槛 +{tier_min_gain:.2f}%（S_B={eff_bucket:.2f}%, warm={geo_warm:.3f}×），拦截提测！请先在本地做到更大 warm 提速再发。",
            ))

    if best_case[1] >= 1.05 and worst_case[1] < 0.95:
        alerts.append(("DIST_SPLIT", f"分布/档位撕裂：最优 {best_case[0]} ({best_case[1]:.3f}×) 但最差 {worst_case[0]} 跌至 {worst_case[1]:.3f}× (<0.95×)，请用 bisect_tool 缩界！"))

    # Optional sidecar update to kb/directions.json (Defense 2 local diminishing returns & drift flags)
    if op_dir and dir_id:
        dpath = Path(op_dir).resolve() / "kb" / "directions.json"
        if dpath.is_file():
            dstore = json.loads(dpath.read_text(encoding="utf-8"))
            for d in dstore.get("directions", []):
                if d.get("dir_id") == dir_id:
                    if geo_warm < 1.03:
                        d["local_no_gain_streak"] = int(d.get("local_no_gain_streak") or 0) + 1
                        if d["local_no_gain_streak"] >= 2:
                            alerts.append(("LOCAL_DIMINISHING", f"{dir_id} 连续 {d['local_no_gain_streak']} 次本地 A/B 收益 < 3% ({geo_warm:.3f}×)，不等提测立刻换子方向或转 B 类架构原型！"))
                    else:
                        d["local_no_gain_streak"] = 0
                    flags = d.setdefault("drift_flags", [])
                    for code, msg in alerts:
                        if code not in flags:
                            flags.append(code)
                        d.setdefault("correction_history", []).append({
                            "date": datetime.date.today().isoformat(),
                            "flag": code,
                            "note": msg,
                        })
                    d["last_updated"] = datetime.date.today().isoformat()
                    dpath.write_text(json.dumps(dstore, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                    break

    if alerts:
        print("\n🧭 [防线2·本地事中方向纠正触发]")
        seen_msg = set()
        for code, msg in alerts:
            if msg in seen_msg:
                continue
            seen_msg.add(msg)
            print(f"  - [{code}] {msg}")
        return 2
    print("\n✅ [A/B PASS] 未触发事中偏航告警。")
    return 0


def run_sync_build(args) -> int:
    code_dir = Path(args.code_dir).resolve()
    if not code_dir.is_dir():
        raise SystemExit(f"代码目录不存在: {code_dir}")

    # 1. Local 0-second static gate
    gate_cmd = [sys.executable, str(SCRIPT_DIR / "check_l1i_budget.py"), "--src-dir", str(code_dir)]
    print(f"[1/3] 本地 0 秒静态安全门禁: {code_dir}")
    rc = subprocess.run(gate_cmd).returncode
    if rc != 0 and not args.ignore_static_fail:
        print("❌ 静态门禁拦截，已中止远端编译（跳过请加 --ignore-static-fail）。")
        return rc

    # 2. Incremental sync op_host & op_kernel to remote if ssh_host specified
    if args.ssh_host:
        if not args.remote_dir:
            raise SystemExit("指定 --ssh-host 时必须提供 --remote-dir")
        ssh_opts = ["-o", "BatchMode=yes"]
        if args.ssh_config:
            ssh_opts = ["-F", args.ssh_config] + ssh_opts
        ssh_str = "ssh " + " ".join(ssh_opts)
        for sub in ("op_host", "op_kernel"):
            local_sub = code_dir / sub
            if local_sub.is_dir():
                cmd = ["rsync", "-az", "--checksum", "-e", ssh_str, f"{local_sub}/", f"{args.ssh_host}:{args.remote_dir}/{sub}/"]
                print(f"[2/3] 增量同步 {sub}/ -> {args.ssh_host}:{args.remote_dir}/{sub}/")
                subprocess.run(cmd, check=True)

        # 3. Remote build + L1I readelf check + optional bench
        extra_env = f"EXTRA_CXXFLAGS='-DFORCE_SINGLE_KEY={args.tiling_key}' " if args.tiling_key else ""
        remote_script = (
            f"set -e; source /usr/local/Ascend/cann-9.1.0/set_env.sh; "
            f"cd {args.remote_dir}; {extra_env}bash build.sh -j{args.jobs}; "
            f"find build -name '*.o' -exec readelf -sW {{}} + | awk '$4==\"FUNC\" && $3+0>=14336 {{print $3, $8}}' | sort -rn | head -n 15"
        )
        if args.bench_cmd:
            remote_script += f"; {args.bench_cmd}"
        print(f"[3/3] 远端构建与 L1I 体检 ({args.ssh_host})...")
        rproc = subprocess.run(["ssh", *ssh_opts, args.ssh_host, remote_script])
        return rproc.returncode

    # Local build on NPU machine
    build_cmd = f"set -e; source /usr/local/Ascend/cann-9.1.0/set_env.sh; cd {code_dir}; bash build.sh -j{args.jobs}"
    if args.bench_cmd:
        build_cmd += f"; {args.bench_cmd}"
    print("[2/3] 本地构建...")
    rproc = subprocess.run(["bash", "-lc", build_cmd])
    if rproc.returncode != 0:
        return rproc.returncode
    print("[3/3] L1I 体积体检...")
    return subprocess.run([sys.executable, str(SCRIPT_DIR / "check_l1i_budget.py"), "--build-dir", str(code_dir / "build")]).returncode


def run_batch_msprof(args) -> int:
    """Chunk >16 cases into <=max_cases_per_batch msprof invocations to prevent sample.json truncation."""
    if not args.runner_cmd or not args.cases or not args.out_dir:
        raise SystemExit("--batch-msprof 需要同时提供 --runner-cmd、--cases 与 --out-dir")
    chunk_sz = max(1, int(args.max_cases_per_batch))
    cases = list(args.cases)
    chunks = [cases[i : i + chunk_sz] for i in range(0, len(cases), chunk_sz)]
    print(f"[batch-msprof] 共 {len(cases)} 个用例，按 <= {chunk_sz} 分为 {len(chunks)} 批采集（防 sample.json 截断）")

    opp_export = f"export ASCEND_CUSTOM_OPP_PATH={args.opp_path} && export LD_LIBRARY_PATH={args.opp_path}/op_api/lib:$LD_LIBRARY_PATH && " if args.opp_path else ""
    ssh_prefix = []
    if args.ssh_host:
        ssh_opts = ["-o", "BatchMode=yes"]
        if args.ssh_config:
            ssh_opts = ["-F", args.ssh_config] + ssh_opts
        ssh_prefix = ["ssh", *ssh_opts, args.ssh_host]

    for idx, ch in enumerate(chunks):
        sub_out = f"{args.out_dir.rstrip('/')}/batch_{idx:02d}"
        app = f"{args.runner_cmd} " + " ".join(ch)
        shell_cmd = (
            f"set -e; rm -rf {sub_out} && mkdir -p {sub_out}; "
            f"source /usr/local/Ascend/cann-9.1.0/set_env.sh; {opp_export}"
            f"msprof --output={sub_out} --application=\"{app}\""
        )
        print(f"  -> Batch {idx + 1}/{len(chunks)} ({len(ch)} cases) -> {sub_out}")
        proc = subprocess.run([*ssh_prefix, shell_cmd] if ssh_prefix else ["bash", "-lc", shell_cmd])
        if proc.returncode != 0:
            return proc.returncode
    print(f"✅ [batch-msprof] {len(chunks)} 批采集完成，目录: {args.out_dir}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Ascend Apex 高频内循环 A/B、msprof 分批采集与 X-Ray 提分门禁")
    # Mode A: msprof / JSON A/B comparison
    ap.add_argument("--base-csv", default="", help="基线 msprof op_summary CSV / 目录 / JSON")
    ap.add_argument("--cand-csv", default="", help="候选 msprof op_summary CSV / 目录 / JSON")
    ap.add_argument("--op-filter", default="", help="可选：只统计 Op Name 包含该子串的算子")
    ap.add_argument("--drop-warmup", type=int, default=1, help="每档丢弃前 N 次 warmup（默认 1）")
    ap.add_argument("--op-dir", default="", help="可选：回写 kb/directions.json 的赛题目录（自动读取 xray_map）")
    ap.add_argument("--dir-id", default="", help="可选：当前方向 ID（触发防线2纠偏与连空计数）")
    ap.add_argument("--xray-bucket-weight", type=float, default=0.0, help="可选：主桶 X-Ray 隐藏权重 S_B (%)，用于预期提分硬门禁")
    ap.add_argument("--tier-min-gain", type=float, default=1.5, help="当前分档提测预期最低 Δhid 门槛（默认 1.5%%）")
    ap.add_argument("--min-warm-gain", type=float, default=0.0, help="可选：warm 几何平均最低提速比门槛（如 1.15）")
    # Mode B: sync + build + L1I + bench
    ap.add_argument("--sync-build", action="store_true", help="执行本地静态门禁 + 同步/编译 + L1I 体检")
    ap.add_argument("--code-dir", default="", help="算子 code/ 目录")
    ap.add_argument("--ssh-host", default="", help="远端 SSH 主机别名（如 npu6）")
    ap.add_argument("--ssh-config", default="", help="SSH 配置文件路径（如 .ssh/config）")
    ap.add_argument("--remote-dir", default="", help="远端 code/ 目录")
    ap.add_argument("--tiling-key", default="", help="可选：单 tilingKey 快速编译标识")
    ap.add_argument("--jobs", type=int, default=16, help="并行编译线程数（默认 16）")
    ap.add_argument("--bench-cmd", default="", help="可选：编译后紧接执行的 bench/msprof 命令")
    ap.add_argument("--ignore-static-fail", action="store_true", help="忽略静态门禁继续编译（仅调试用）")
    # Mode C: chunked msprof runner (<=16 cases per batch)
    ap.add_argument("--batch-msprof", action="store_true", help="按 <=16 用例自动分批采集 msprof（防 sample.json 截断）")
    ap.add_argument("--runner-cmd", default="", help="配合 --batch-msprof：可执行命令前缀（如 '/workspace/padwork/pad_multi_bench_v312c 0 10'）")
    ap.add_argument("--cases", nargs="*", default=[], help="配合 --batch-msprof：用例目录/参数列表")
    ap.add_argument("--out-dir", default="", help="配合 --batch-msprof：输出根目录")
    ap.add_argument("--opp-path", default="", help="配合 --batch-msprof：ASCEND_CUSTOM_OPP_PATH")
    ap.add_argument("--max-cases-per-batch", type=int, default=16, help="每批最大用例数（默认 16）")
    args = ap.parse_args()

    if args.batch_msprof:
        return run_batch_msprof(args)
    if args.sync_build:
        return run_sync_build(args)
    if args.base_csv and args.cand_csv:
        bmap = load_msprof_metrics(Path(args.base_csv), args.op_filter, args.drop_warmup)
        cmap = load_msprof_metrics(Path(args.cand_csv), args.op_filter, args.drop_warmup)
        return compare_ab(
            bmap,
            cmap,
            args.op_dir,
            args.dir_id,
            xray_bucket_weight=args.xray_bucket_weight,
            tier_min_gain=args.tier_min_gain,
            min_warm_gain=args.min_warm_gain,
        )
    raise SystemExit("请使用 --base-csv & --cand-csv 做 A/B 对比，--sync-build 做跨机快编，或 --batch-msprof 分批采集。")


if __name__ == "__main__":
    raise SystemExit(main())
