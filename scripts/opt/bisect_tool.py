#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ascend Apex 四合一二分查找引擎 (bisect_tool.py).

支持 4 类高频 O(log N) 定位与标定，并在阈值标定模式内置非单调悬崖防线与 Hub scope 导出:
  1. --mode input     : 崩溃 / 精度 WA 输入维度折半缩减，秒级定位最小复现用例
  2. --mode threshold : Bracket 粗扫确认反转 (+ 可选 L1I 门禁) -> 局部二分锁死调度交界点，支持导出 Hub scope.py 兼容 JSON
  3. --mode patch     : 改动开关列表二分隔离首次引入失败/回退的唯一项
  4. --mode code-size : 16 KB L1I 体积剖分 + HW-019 链接器地址跨度检查

示例:
  # 1) 输入最小复现二分（命令返回非 0 视为仍复现失败）
  python3 bisect_tool.py --mode input --dims N=64,T=512,C=1024,S=64 --min-dims N=1,T=1,C=2,S=1 \
    --cmd "./bench --n {N} --t {T} --c {C} --s {S}"

  # 2) 调度交界阈值 Bracket 粗扫 + 局部二分（命令输出 "a_us b_us" 或 JSON {"a_us":..,"b_us":..}）
  python3 bisect_tool.py --mode threshold --param C --anchors 256,512,1024,2048,4096 --tol 64 \
    --cmd "./bench_ab --c {val}" --export-hub-scope ./scope_c.json

  # 3) 改动开关二分
  python3 bisect_tool.py --mode patch --items OPT_A,OPT_B,OPT_C,OPT_D,OPT_E \
    --cmd "./run_check.sh --enable {prefix}"

  # 4) L1I 体积与 HW-019 链接排布剖分
  python3 bisect_tool.py --mode code-size --from-text ./readelf_dump.txt
"""

import argparse
import json
import re
import subprocess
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

SYM_RE = re.compile(
    r"^\s*\d+:\s+([0-9a-fA-F]+)\s+(0x[0-9a-fA-F]+|\d+)\s+FUNC\s+\S+\s+\S+\s+\S+\s+(\S+)"
)


def parse_kv_ints(spec: str) -> dict:
    out = {}
    if not spec:
        return out
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        k, v = part.split("=", 1)
        out[k.strip()] = int(v.strip())
    return out


def run_shell(cmd: str, timeout: int = 120):
    proc = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def safe_subst(template: str, mapping: dict) -> str:
    out = template
    for k, v in mapping.items():
        out = out.replace("{" + str(k) + "}", str(v))
    return out


def run_mode_input(args) -> int:
    dims = parse_kv_ints(args.dims)
    mins = parse_kv_ints(args.min_dims)
    if not dims or not args.cmd:
        raise SystemExit("--mode input 需要 --dims 和 --cmd")

    cur = dict(dims)
    init_cmd = safe_subst(args.cmd, cur)
    rc, _, _ = run_shell(init_cmd, timeout=args.timeout)
    if rc == 0:
        print(f"[bisect:input] 初始用例未复现失败（退出码 0），中止二分: {cur}")
        return 1

    trials = 1
    print(f"[bisect:input] 初始失败已确认 (rc={rc}): {cur}")
    for key in list(cur.keys()):
        lo = mins.get(key, 1)
        hi = cur[key]
        if hi <= lo:
            continue
        # First check if min itself reproduces
        probe = dict(cur)
        probe[key] = lo
        rc_lo, _, _ = run_shell(safe_subst(args.cmd, probe), timeout=args.timeout)
        trials += 1
        if rc_lo != 0:
            cur[key] = lo
            continue
        # Binary search smallest failing value in (lo, hi]
        while hi - lo > 1:
            mid = (lo + hi) // 2
            probe = dict(cur)
            probe[key] = mid
            rc_mid, _, _ = run_shell(safe_subst(args.cmd, probe), timeout=args.timeout)
            trials += 1
            if rc_mid != 0:
                hi = mid
            else:
                lo = mid
        cur[key] = hi

    print(f"\n=== [bisect:input] 最小复现用例已锁定 (共 {trials} 次实验) ===")
    print(f"  初始维度: {dims}")
    print(f"  最小复现: {cur}")
    print(f"  复现命令: {safe_subst(args.cmd, cur)}")
    return 0


def parse_ab_output(stdout: str):
    """Parse 'a_us b_us' or JSON {'a_us': ..., 'b_us': ..., 'l1i_ok': true}."""
    txt = stdout.strip()
    if txt.startswith("{"):
        data = json.loads(txt)
        return float(data["a_us"]), float(data["b_us"]), bool(data.get("l1i_ok", True))
    nums = re.findall(r"[-+]?\d+(?:\.\d+)?", txt.splitlines()[-1] if txt else "")
    if len(nums) < 2:
        raise ValueError(f"无法从命令输出解析 A/B 耗时: {txt!r}")
    return float(nums[0]), float(nums[1]), True


def run_mode_threshold(args) -> int:
    if not args.param or not args.anchors or not args.cmd:
        raise SystemExit("--mode threshold 需要 --param、--anchors 和 --cmd")
    anchors = sorted(int(x.strip()) for x in args.anchors.split(",") if x.strip())
    if len(anchors) < 2:
        raise SystemExit("--anchors 至少需要 2 个锚点进行 Bracket 粗扫")

    cache = {}

    def eval_val(val: int):
        if val in cache:
            return cache[val]
        rc, out, err = run_shell(safe_subst(args.cmd, {"val": val}), timeout=args.timeout)
        if rc != 0:
            raise RuntimeError(f"val={val} 评测失败 (rc={rc}): {err or out}")
        a_us, b_us, l1i_ok = parse_ab_output(out)
        if args.l1i_cmd:
            lrc, _, _ = run_shell(safe_subst(args.l1i_cmd, {"val": val}), timeout=args.timeout)
            l1i_ok = l1i_ok and (lrc == 0)
        winner = "A" if a_us <= b_us else "B"
        rec = {"val": val, "a_us": a_us, "b_us": b_us, "winner": winner, "l1i_ok": l1i_ok}
        cache[val] = rec
        return rec

    print(f"=== [bisect:threshold] Step 1: Bracket 粗扫 ({args.param} in {anchors}) ===")
    bracket_rows = []
    for v in anchors:
        r = eval_val(v)
        bracket_rows.append(r)
        l1i_tag = "L1I:OK" if r["l1i_ok"] else "L1I:FAIL!"
        print(f"  {args.param}={v:6d} | A={r['a_us']:8.3f} µs | B={r['b_us']:8.3f} µs | 胜={r['winner']} | {l1i_tag}")

    if any(not r["l1i_ok"] for r in bracket_rows):
        print("❌ [悬崖拦截] 粗扫中检测到 L1I 门禁失败，禁止在跨 16 KB 悬崖的区间内做阈值二分！")
        return 2

    flips = []
    for i in range(len(bracket_rows) - 1):
        if bracket_rows[i]["winner"] != bracket_rows[i + 1]["winner"]:
            flips.append((bracket_rows[i], bracket_rows[i + 1]))

    if not flips:
        only_w = bracket_rows[0]["winner"]
        print(f"⚠️  [无反转] 全部锚点均为 {only_w} 胜，无需二分切换（直接全区间选 {only_w} 或扩大 --anchors）。")
        return 0
    if len(flips) > 1:
        print(f"⚠️  [非单调警告] 检测到 {len(flips)} 次胜负反转（非单调/多峰地形），拒绝盲目二分！请先查 HW-002/HW-014/奇偶核。")
        return 2

    left, right = flips[0]
    lo, hi = left["val"], right["val"]
    lo_winner, hi_winner = left["winner"], right["winner"]
    print(f"\n=== [bisect:threshold] Step 2: 唯一反转区间 [{lo}, {hi}] ({lo_winner} -> {hi_winner})，开始局部二分 ===")

    steps = 0
    while hi - lo > args.tol and steps < args.max_steps:
        mid = (lo + hi) // 2
        if mid == lo or mid == hi:
            break
        r = eval_val(mid)
        steps += 1
        print(f"  [step {steps}] {args.param}={mid:6d} | A={r['a_us']:8.3f} µs | B={r['b_us']:8.3f} µs | 胜={r['winner']} | L1I:{'OK' if r['l1i_ok'] else 'FAIL'}")
        if not r["l1i_ok"]:
            print("❌ [悬崖拦截] 二分中点触碰 L1I 门禁失败，中止并标记该边界不安全！")
            return 2
        if r["winner"] == lo_winner:
            lo = mid
        else:
            hi = mid

    result = {
        "param": args.param,
        "lo": lo,
        "hi": hi,
        "lo_winner": lo_winner,
        "hi_winner": hi_winner,
        "recommended_cutoff": hi,
        "total_evals": len(cache),
        "hub_scope_for_hi_winner": {
            "soc": "910b",
            "arch": "dav_c220",
            "cann": "9.1.0",
            "params": {args.param: {"min": hi, "min_inclusive": True}},
        },
        "hub_scope_for_lo_winner": {
            "soc": "910b",
            "arch": "dav_c220",
            "cann": "9.1.0",
            "params": {args.param: {"max": lo, "max_inclusive": True}},
        },
    }
    print(f"\n✅ [bisect:threshold] 交界点锁定: {args.param} <= {lo} 选 {lo_winner} | {args.param} >= {hi} 选 {hi_winner} (共 {len(cache)} 次评测)")

    if args.export_hub_scope:
        out_p = Path(args.export_hub_scope).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"📦 已导出 Hub scope.py 兼容边界 -> {out_p}")

    if args.op_dir and args.dir_id:
        dpath = Path(args.op_dir).resolve() / "kb" / "directions.json"
        if dpath.is_file():
            dstore = json.loads(dpath.read_text(encoding="utf-8"))
            for d in dstore.get("directions", []):
                if d.get("dir_id") == args.dir_id:
                    d.setdefault("tested_bounds", {})[args.param] = {
                        "lo": lo, "hi": hi, "lo_winner": lo_winner, "hi_winner": hi_winner
                    }
                    dpath.write_text(json.dumps(dstore, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                    print(f"📝 已同步回写 {dpath} [{args.dir_id}].tested_bounds.{args.param}")
                    break
    return 0


def run_mode_patch(args) -> int:
    items = [x.strip() for x in args.items.split(",") if x.strip()]
    if not items or not args.cmd:
        raise SystemExit("--mode patch 需要 --items 和 --cmd（含 {prefix} 占位）")

    # Verify full set fails and empty set passes
    rc_all, _, _ = run_shell(safe_subst(args.cmd, {"prefix": ",".join(items)}), timeout=args.timeout)
    if rc_all == 0:
        print("[bisect:patch] 全量改动均通过（rc=0），无回归可定位。")
        return 0
    rc_empty, _, _ = run_shell(safe_subst(args.cmd, {"prefix": ""}), timeout=args.timeout)
    if rc_empty != 0:
        print("[bisect:patch] 空基线已失败（rc!=0），请先修复基线再二分改动。")
        return 1

    lo, hi = 0, len(items)  # prefix[:lo] passes, prefix[:hi] fails
    trials = 2
    while hi - lo > 1:
        mid = (lo + hi) // 2
        pref = ",".join(items[:mid])
        rc, _, _ = run_shell(safe_subst(args.cmd, {"prefix": pref}), timeout=args.timeout)
        trials += 1
        print(f"  [trial {trials}] prefix[:{mid}] ({pref}) -> {'PASS' if rc == 0 else 'FAIL'}")
        if rc == 0:
            lo = mid
        else:
            hi = mid

    culprit = items[hi - 1]
    print(f"\n🎯 [bisect:patch] 定位到首个引入失败的改动项: #{hi} `{culprit}` (共 {trials} 次测试，总项数 {len(items)})")
    return 0


def run_mode_code_size(args) -> int:
    if not args.from_text:
        raise SystemExit("--mode code-size 请提供 --from-text <readelf_-sW_output.txt>")
    p = Path(args.from_text)
    syms = []
    for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = SYM_RE.match(line)
        if not m:
            continue
        addr = int(m.group(1), 16)
        raw_sz = m.group(2)
        size = int(raw_sz, 16) if raw_sz.startswith("0x") else int(raw_sz)
        if size > 0:
            syms.append((addr, size, m.group(3)))

    if not syms:
        print("[bisect:code-size] 未解析到 FUNC 符号。")
        return 1

    by_size = sorted(syms, key=lambda x: -x[1])
    print("=== [bisect:code-size] 16 KB L1I 热点体积 & HW-019 地址排布诊断 ===")
    over = [s for s in by_size if s[1] >= 16384]
    warn = [s for s in by_size if 12288 <= s[1] < 16384]
    print(f"总函数数: {len(syms)} | 超 16 KB 红线: {len(over)} | 12–16 KB 预警: {len(warn)}")
    for addr, sz, name in by_size[:10]:
        tag = "FAIL" if sz >= 16384 else ("WARN" if sz >= 12288 else "OK")
        print(f"  [{tag:<4}] {sz:7d} B @ 0x{addr:06x}  {name}")

    # Check HW-019 address span: 1-hop and 2-hop (cold function wedged between hot caller and hot helper)
    by_addr = sorted(syms, key=lambda x: x[0])
    print("\n--- HW-019 链接排布顺序（检测冷函数是否插在热函数与热辅助函数之间）---")
    hot_anchors = [s for s in by_addr if s[1] >= 1024]
    hw019_hits = 0
    for i in range(len(hot_anchors)):
        a1, s1, n1 = hot_anchors[i]
        for hop in (1, 2):
            if i + hop >= len(hot_anchors):
                continue
            a2, s2, n2 = hot_anchors[i + hop]
            span = (a2 + s2) - a1
            if span > 16384:
                hw019_hits += 1
                mid_note = f" (中间夹 {hot_anchors[i+1][2][:24]} {hot_anchors[i+1][1]}B)" if hop == 2 else ""
                print(f"  ⚠️ 跨 16 KB 组冲突风险! 0x{a1:06x}({n1[:24]},{s1}B) -> 0x{a2:06x}({n2[:24]},{s2}B){mid_note} | 跨度={span} B")
    if hw019_hits == 0:
        print("  ✅ 全部 >=1 KB 函数 1/2 跳地址跨度均 <= 16,384 B。")
    print("\n👉 二分剖分建议：若热函数 >= 14 KB，把内部冷分支按前/后半区二分抽成 noinline，并统一放在函数最末尾（goto cold_tail，遵守 HW-019）。")
    return 2 if over else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Ascend Apex 四合一二分查找引擎")
    ap.add_argument("--mode", required=True, choices=["input", "threshold", "patch", "code-size"], help="二分模式")
    ap.add_argument("--cmd", default="", help="执行命令模板")
    ap.add_argument("--timeout", type=int, default=120, help="单次命令超时秒数")
    # input mode
    ap.add_argument("--dims", default="", help="初始失败维度，如 N=64,T=512,C=1024")
    ap.add_argument("--min-dims", default="", help="各维下界，如 N=1,T=1,C=2")
    # threshold mode
    ap.add_argument("--param", default="", help="待标定参数名，如 C / K / W_out")
    ap.add_argument("--anchors", default="", help="Bracket 粗扫锚点，如 256,512,1024,2048,4096")
    ap.add_argument("--tol", type=int, default=32, help="局部二分停止容差（默认 32）")
    ap.add_argument("--max-steps", type=int, default=6, help="最大局部二分步数（默认 6）")
    ap.add_argument("--l1i-cmd", default="", help="可选：每个点同步执行的 L1I 门禁命令（含 {val}）")
    ap.add_argument("--export-hub-scope", default="", help="可选：导出 Hub scope.py 兼容 JSON 路径")
    ap.add_argument("--op-dir", default="", help="可选：同步回写 kb/directions.json 的赛题目录")
    ap.add_argument("--dir-id", default="", help="可选：回写的方向 ID")
    # patch mode
    ap.add_argument("--items", default="", help="改动开关列表（逗号分隔）")
    # code-size mode
    ap.add_argument("--from-text", default="", help="readelf -sW 文本路径")
    args = ap.parse_args()

    if args.mode == "input":
        return run_mode_input(args)
    if args.mode == "threshold":
        return run_mode_threshold(args)
    if args.mode == "patch":
        return run_mode_patch(args)
    return run_mode_code_size(args)


if __name__ == "__main__":
    raise SystemExit(main())
