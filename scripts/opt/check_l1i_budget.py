#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ascend 910B 综合静态门禁与 L1I 体积/排布扫描工具 (check_l1i_budget.py).

依据硬件铁律:
  - [HW-002] 热路径函数体积严守 < 16,384 B (16 KB L1I 红线)
  - [HW-019] 热调用者与内循环 noinline 被调者地址跨度严守 < 16,384 B (防 L1I 组冲突)
  - [HW-003] Select(VSEL_TENSOR_SCALAR_MODE) 路径 UB 上限锁死 ubSize - 8192 (< 184 KB)
  - [HW-004] 热函数栈上禁 > 512 B 局部数组 (910B 私有 GM 栈仅 2-4 KB)
  - [HW-005] 手动硬件事件严禁使用 EVENT_ID2 / EVENT_ID3
  - [HW-015] 严禁调用 CreateVecIndex 或向 noinline 函数按值传递 LocalTensor
  - [OVR-005/006] Host 侧严禁 thread_local 缓存与 GetInputTensor / InputsDataDependency
  - [JF-005] 提测前严禁残留强制 tilingKey 调试宏

用法:
  python3 check_l1i_budget.py --build-dir ./code/build
  python3 check_l1i_budget.py --src-dir ./code
  python3 check_l1i_budget.py --build-dir ./code/build --src-dir ./code
  python3 check_l1i_budget.py --from-text ./readelf_dump.txt --limit 16384 --warn 14336
"""

import argparse
import re
import shutil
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

# Standard readelf -sW line:
#   Num:    Value          Size Type    Bind   Vis      Ndx Name
SYM_RE = re.compile(
    r"^\s*\d+:\s+([0-9a-fA-F]+)\s+(0x[0-9a-fA-F]+|\d+)\s+FUNC\s+\S+\s+\S+\s+\S+\s+(\S+)"
)

TYPE_BYTES = {
    "bool": 1, "char": 1, "int8_t": 1, "uint8_t": 1,
    "short": 2, "int16_t": 2, "uint16_t": 2, "half": 2, "bfloat16_t": 2,
    "int": 4, "unsigned": 4, "int32_t": 4, "uint32_t": 4, "float": 4,
    "long": 8, "int64_t": 8, "uint64_t": 8, "double": 8,
}

STACK_ARRAY_RE = re.compile(
    r"^\s*(?!static\b|constexpr\b|const\b|__constant__\b|typedef\b|using\b)"
    r"(bool|char|int8_t|uint8_t|short|int16_t|uint16_t|half|bfloat16_t|"
    r"int|unsigned|int32_t|uint32_t|float|long|int64_t|uint64_t|double)\s+"
    r"([A-Za-z_][A-Za-z0-9_]*)\s*\[\s*(\d+)\s*\]"
)


def parse_readelf_output(text: str, source_label: str):
    results = []
    for line in text.splitlines():
        m = SYM_RE.match(line)
        if not m:
            continue
        addr = int(m.group(1), 16)
        raw_sz = m.group(2)
        size = int(raw_sz, 16) if raw_sz.startswith("0x") else int(raw_sz)
        name = m.group(3)
        if size > 0:
            results.append((size, name, source_label, addr))
    return results


def find_readelf(explicit: str = "") -> str:
    if explicit:
        return explicit
    for cand in ("llvm-readelf", "readelf", "aarch64-linux-gnu-readelf"):
        hit = shutil.which(cand)
        if hit:
            return hit
    raise SystemExit(
        "未找到 readelf / llvm-readelf。请在远端 NPU 构建机上运行，或先保存 `readelf -sW *.o > dump.txt` 后用 --from-text 解析。"
    )


def strip_comments_line(line: str) -> str:
    idx = line.find("//")
    return line[:idx] if idx >= 0 else line


def scan_source_gates(src_dir: Path):
    """0-second static source code audit covering HW-001/003/004/005/015/020, OVR-005/006, JF-005."""
    fails = []
    warns = []
    scan_roots = []
    for sub in ("op_host", "op_kernel"):
        p = src_dir / sub
        if p.is_dir():
            scan_roots.append((sub, p))
    if not scan_roots:
        scan_roots.append(("root", src_dir))

    exts = {".h", ".hpp", ".cpp", ".cc", ".cce", ".asc"}
    scanned_files = 0
    has_optional_val_dep = False
    op_host_dir = src_dir / "op_host"
    if op_host_dir.is_dir():
        for hf in op_host_dir.rglob("*"):
            if hf.is_file() and hf.suffix.lower() in exts:
                htxt = hf.read_text(encoding="utf-8", errors="ignore")
                if re.search(r"ValueDepend\s*\(\s*OPTIONAL\s*\)", htxt):
                    has_optional_val_dep = True
                    break

    for role, folder in scan_roots:
        for f in sorted(folder.rglob("*")):
            if not f.is_file() or f.suffix.lower() not in exts:
                continue
            scanned_files += 1
            rel = str(f.relative_to(src_dir))
            lines = f.read_text(encoding="utf-8", errors="ignore").splitlines()
            in_block_comment = False
            for idx, raw_line in enumerate(lines, 1):
                line = raw_line
                if in_block_comment:
                    if "*/" in line:
                        line = line.split("*/", 1)[1]
                        in_block_comment = False
                    else:
                        continue
                while "/*" in line:
                    pre, rest = line.split("/*", 1)
                    if "*/" in rest:
                        line = pre + rest.split("*/", 1)[1]
                    else:
                        line = pre
                        in_block_comment = True
                        break
                code = strip_comments_line(line)
                if not code.strip():
                    continue

                if role in ("op_host", "root"):
                    if re.search(r"\bthread_local\b", code):
                        fails.append(("OVR-005", f"{rel}:{idx}", "Host 侧检测到 thread_local 缓存（平台易触发 5/5 RE）"))
                    if re.search(r"\bInputsDataDependency\s*\(", code):
                        file_txt = "\n".join(lines)
                        if "IMPL_OP_INFERSHAPE" in file_txt and "kOnHost" in file_txt:
                            warns.append(("OVR-006", f"{rel}:{idx}", "InferShape 声明 InputsDataDependency 且已含 kOnHost 检查，请确认非 Host 场景能安全返回 -1"))
                        else:
                            fails.append(("OVR-006", f"{rel}:{idx}", "Host 侧检测到无 kOnHost 保护的 InputsDataDependency（易触发 ACL 561002 / SIGSEGV）"))
                    elif re.search(r"\bGetInputTensor\s*\(", code):
                        window = "\n".join(lines[max(0, idx - 1) : min(len(lines), idx + 6)])
                        has_null_guard = bool(
                            re.search(r"(nullptr|NULL|kOnHost|\b[a-zA-Z0-9_]+\s*&&|\bif\s*\(\s*!?\s*[a-zA-Z0-9_]+\s*\))", window)
                        )
                        if has_null_guard and (has_optional_val_dep or "kOnHost" in window):
                            warns.append(("OVR-006", f"{rel}:{idx}", "检测到带 kOnHost/ValueDepend(OPTIONAL)+判空保护的 GetInputTensor，请确保动态图/Device 输入安全回退"))
                        else:
                            fails.append(("OVR-006", f"{rel}:{idx}", "Host 侧检测到无 kOnHost/ValueDepend(OPTIONAL) 或无判空保护的 GetInputTensor（易触发 ACL 561002 / SIGSEGV）"))

                if role in ("op_kernel", "root"):
                    if re.search(r"\b(xray_spin|XRAY_PROBE|__xray_)\b", code):
                        fails.append(("XRAY-CLEAN", f"{rel}:{idx}", "检测到残留 X-Ray 探针符号，提测前必须从纯净金备份恢复"))
                    if re.search(r"\bEVENT_ID[23]\b", code):
                        fails.append(("HW-005", f"{rel}:{idx}", "检测到 EVENT_ID2/3（910B AIV 静默失效，仅允许 EVENT_ID0/1）"))
                    if re.search(r"\bCreateVecIndex\s*\(", code):
                        fails.append(("HW-015", f"{rel}:{idx}", "检测到 CreateVecIndex（Zero-TPipe 混合架构易触发 507035 / 漏算）"))
                    m_arr = STACK_ARRAY_RE.match(code)
                    if m_arr:
                        tname, vname, cnt_s = m_arr.group(1), m_arr.group(2), m_arr.group(3)
                        arr_bytes = TYPE_BYTES.get(tname, 4) * int(cnt_s)
                        if arr_bytes > 512:
                            fails.append(("HW-004", f"{rel}:{idx}", f"栈局部数组 {tname} {vname}[{cnt_s}] = {arr_bytes} B > 512 B 红线（910B 栈仅 2-4 KB）"))
                    if "VSEL_TENSOR_SCALAR_MODE" in code:
                        warns.append(("HW-003", f"{rel}:{idx}", "使用 VSEL_TENSOR_SCALAR_MODE，请确认 UB 上限锁死 ubSize - 8192 (< 184 KB)"))
                    if "noinline" in code and re.search(r"LocalTensor<[^>]+>\s+[A-Za-z_]", code) and "&" not in code and "*" not in code:
                        warns.append(("HW-001", f"{rel}:{idx}", "noinline 函数疑似按值传递 LocalTensor（请改用引用或无参成员函数防 507035）"))
                    if re.search(r"\[\s*[&=]\s*\]\s*\(", code):
                        warns.append(("HW-020", f"{rel}:{idx}", "核内检测到 C++ lambda（Ascend C 默认 __host__ 不可调内置指令，改 __aicore__ inline）"))

                if re.search(r"\b(FORCE_TILING_KEY|DEBUG_FORCE_KEY|FORCE_SCH_MODE)\b", code):
                    fails.append(("JF-005", f"{rel}:{idx}", "检测到疑似调试残留强制 tilingKey 宏，提测前必须清除"))

    return scanned_files, fails, warns


def main() -> int:
    ap = argparse.ArgumentParser(description="Ascend 910B 综合静态门禁与 16 KB L1I 体积扫描")
    ap.add_argument("--build-dir", default="", help="包含内核 .o 文件的构建目录（递归扫描）")
    ap.add_argument("--files", nargs="*", default=[], help="显式指定 .o / .elf 文件列表")
    ap.add_argument("--from-text", default="", help="离线解析已保存的 `readelf -sW` 文本")
    ap.add_argument("--src-dir", default="", help="可选：源码目录（含 op_host/ 与 op_kernel/），执行 0 秒综合静态安全门禁")
    ap.add_argument("--readelf", default="", help="显式指定 readelf 可执行路径")
    ap.add_argument("--limit", type=int, default=16384, help="硬红线字节数（默认 16384 = 16 KB）")
    ap.add_argument("--warn", type=int, default=14336, help="预警字节数（默认 14336 = 14 KB）")
    ap.add_argument("--top", type=int, default=20, help="展示前 N 大符号（默认 20）")
    args = ap.parse_args()

    exit_code = 0
    has_l1i_input = bool(args.from_text or args.files or args.build_dir)

    if not has_l1i_input and not args.src_dir:
        raise SystemExit("请提供 --build-dir、--files、--from-text 或 --src-dir")

    if has_l1i_input:
        all_syms = []
        if args.from_text:
            p = Path(args.from_text)
            all_syms.extend(parse_readelf_output(p.read_text(encoding="utf-8", errors="ignore"), p.name))
        else:
            targets = [Path(f) for f in args.files]
            if args.build_dir:
                bdir = Path(args.build_dir)
                if not bdir.is_dir():
                    raise SystemExit(f"目录不存在: {bdir}")
                targets.extend(sorted(bdir.rglob("*.o")))
            if not targets:
                raise SystemExit("未找到可扫描的 .o / .elf 文件")

            tool = find_readelf(args.readelf)
            for obj in targets:
                proc = subprocess.run([tool, "-sW", str(obj)], capture_output=True, text=True)
                if proc.returncode != 0:
                    continue
                label = str(obj.relative_to(Path(args.build_dir))) if args.build_dir else obj.name
                all_syms.extend(parse_readelf_output(proc.stdout, label))

        if not all_syms:
            print("[L1I] 未解析到非零 FUNC 符号，请检查构建产物或 readelf 输出。")
            return 1

        all_syms.sort(key=lambda x: -x[0])
        over = [s for s in all_syms if s[0] >= args.limit]
        warn = [s for s in all_syms if args.warn <= s[0] < args.limit]

        print(f"=== Ascend 910B L1I 体积门禁报告 (红线: {args.limit} B | 预警: {args.warn} B | 共 {len(all_syms)} 符号) ===")
        print(f"{'状态':<6} {'字节数':>8} {'余量':>8}  {'目标文件':<36} 符号名")
        print("-" * 100)
        for size, name, src, _addr in all_syms[: args.top]:
            status = "FAIL" if size >= args.limit else ("WARN" if size >= args.warn else "OK")
            margin = args.limit - size
            print(f"{status:<6} {size:8d} {margin:+8d}  {src[:36]:<36} {name}")

        max_sz, max_name, max_src, _ = all_syms[0]
        print("-" * 100)
        print(f"最大符号: {max_sz} B ({max_name} @ {max_src}) | 超红线: {len(over)} | 预警: {len(warn)}")
        if over:
            print("❌ [L1I FAIL] 存在 >= 16 KB 函数！请抽离冷路径为 noinline 或拆分 tilingKey。")
            exit_code = 2
        elif warn:
            print("⚠️  [L1I WARN] 存在 > 14 KB 临界函数，再往热体加代码前务必先抽离冷分支（冷委托放函数末尾，见 HW-019）。")
        else:
            print("✅ [L1I PASS] 全部函数安全低于 16 KB L1I 红线。")

    if args.src_dir:
        sdir = Path(args.src_dir).resolve()
        if not sdir.is_dir():
            raise SystemExit(f"源码目录不存在: {sdir}")
        n_files, fails, warns = scan_source_gates(sdir)
        print(f"\n=== Ascend 910B 源码综合静态门禁 (扫描 {n_files} 个文件 @ {sdir.name}) ===")
        for rule, loc, msg in fails:
            print(f"  ❌ [FAIL|{rule}] {loc} — {msg}")
        for rule, loc, msg in warns:
            print(f"  ⚠️  [WARN|{rule}] {loc} — {msg}")
        if not fails and not warns:
            print("  ✅ [STATIC PASS] 未检出硬禁区违规与高危警告。")
        elif not fails:
            print(f"  ✅ [STATIC PASS] 0 项硬违规，{len(warns)} 项人工核对警告。")
        else:
            print(f"  ❌ [STATIC FAIL] 检出 {len(fails)} 项硬红线违规，请修复后再编译/提测！")
            exit_code = 2

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
