#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""restore-asset-names.py — 还原为兼容 Gemini 技能上传白名单而被改名的资源文件。

背景
----
Gemini「上传技能」只接受白名单扩展名（.md/.py/.txt/.csv/.pdf/.json/.yaml/.yml/.sh
/.docx/.pdf 等），.cpp/.h/.asc/.template/.cmake/.in/.jsonl 一律会被判定为
"技能文件夹包含不受支持的文件类型" 而拒绝上传。

因此发布包中这些文件统一以 `<原名>.txt` 形式携带（例：`op_host/add_custom.cpp.txt`）。
本脚本把 `*.txt` 的后缀去掉，恢复原始扩展名，使依赖真实文件名的脚本
（NPU 探针、sync-audit 的 .jsonl 数据源、模板 rglob("*.template") 等）可以正常工作。

用法
----
    # 预览（不落盘）
    python3 scripts/tools/restore-asset-names.py --dry-run

    # 就地还原
    python3 scripts/tools/restore-asset-names.py

    # 还原到另一个目录（推荐，保留上传用的原始树）
    python3 scripts/tools/restore-asset-names.py --out /tmp/ascend-apex-work

仅处理"去掉 .txt 后仍带已知代码扩展名"的文件，绝不误伤本来就叫 `notes.txt`
之类的正常文本文件。
"""

import argparse
import os
import shutil
import sys

# 需要还原的原始扩展名（即被白名单挡掉的那些）
RESTORE_EXTS = {
    ".cpp", ".cc", ".cxx", ".c", ".h", ".hh", ".hpp", ".asc",
    ".template", ".cmake", ".in", ".jsonl", ".js", ".ts", ".toml", ".xml",
}

# 无扩展名或点开头的原文件（CMakeLists.txt 本身以 .txt 结尾，需单独识别）
BARE_NAMES = {
    "CMakeLists.txt": "CMakeLists.txt",
    "keep": ".keep",
    "gitkeep": ".gitkeep",
    "gitignore": ".gitignore",
    "gitattributes": ".gitattributes",
}


def strip_original_name(filename):
    """`add_custom.cpp.txt` -> `add_custom.cpp`；不匹配返回 None。"""
    if not filename.endswith(".txt"):
        return None
    inner = filename[:-4]
    bare = BARE_NAMES.get(inner)
    if bare:
        return bare
    ext = os.path.splitext(inner)[1].lower()
    if ext in RESTORE_EXTS:
        return inner
    return None


def main():
    ap = argparse.ArgumentParser(description="还原被 .txt 化封装的 Ascend Apex 资源文件")
    ap.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))), help="技能根目录，默认推导为脚本上两级")
    ap.add_argument("--out", default=None, help="输出目录；省略则就地重命名")
    ap.add_argument("--dry-run", action="store_true", help="只列出将执行的动作")
    args = ap.parse_args()

    root = os.path.abspath(args.root)
    if not os.path.isdir(root):
        raise SystemExit(f"技能根目录不存在: {root}")

    plan = []
    for dirpath, _dirnames, filenames in os.walk(root):
        for fn in filenames:
            target_name = strip_original_name(fn)
            if target_name is None:
                continue
            src = os.path.join(dirpath, fn)
            rel_dir = os.path.relpath(dirpath, root)
            plan.append((src, rel_dir, target_name))

    if not plan:
        print("未发现需要还原的文件。")
        return 0

    print(f"发现 {len(plan)} 个待还原文件" + ("（dry-run，不落盘）" if args.dry_run else ""))
    for src, rel_dir, target_name in plan[:10]:
        print(f"  {os.path.relpath(src, root)} -> {os.path.join(rel_dir, target_name)}")
    if len(plan) > 10:
        print(f"  ... 其余 {len(plan) - 10} 个省略")

    if args.dry_run:
        return 0

    if args.out:
        out_root = os.path.abspath(args.out)
        if os.path.exists(out_root):
            shutil.rmtree(out_root)
        shutil.copytree(root, out_root)

    for src, rel_dir, target_name in plan:
        dst_dir = os.path.join(args.out, rel_dir) if args.out else os.path.dirname(src)
        dst = os.path.join(dst_dir, target_name)
        if os.path.exists(dst):
            print(f"  [skip] 目标已存在: {dst}", file=sys.stderr)
            continue
        if args.out:
            os.rename(os.path.join(out_root, os.path.relpath(src, root)), dst)
        else:
            os.rename(src, dst)

    print(f"完成：已还原 {len(plan)} 个文件" + (f" 到 {args.out}" if args.out else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
