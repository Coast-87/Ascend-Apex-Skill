#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Harness 工具 1: Golden 参考数据生成器
为 AddCustom (y = x1 + x2) 生成随机测试输入与标准答案并导出二进制。
纯 NumPy 实现, 无需 PyTorch; 逐元素加法天然可矢量化, 是昇腾矢量算子的入门范例。
"""

import os
import argparse
import numpy as np

DTYPE_MAP = {
    "float32": np.float32,
    "float16": np.float16,
    "bfloat16": np.float32,  # NumPy 无原生 bf16, 以 fp32 近似生成 golden(实测时按 bf16 容差比对)
}

def main():
    parser = argparse.ArgumentParser(description="生成 AddCustom 测试输入与 Golden 参考答案")
    parser.add_argument("--total", type=int, default=37,
                        help="元素总数 (默认 37, 故意非 32B 整除以验证尾块处理)")
    parser.add_argument("--dtype", type=str, default="float32",
                        choices=list(DTYPE_MAP.keys()), help="数据类型")
    parser.add_argument("--outdir", type=str, default="data", help="输出二进制目录")
    args = parser.parse_args()

    os.makedirs(args.outdir, exist_ok=True)
    np.random.seed(42)
    dt = DTYPE_MAP[args.dtype]

    x1 = np.random.randn(args.total).astype(dt)
    x2 = np.random.randn(args.total).astype(dt)
    golden = (x1.astype(np.float32) + x2.astype(np.float32)).astype(dt)

    x1_file = os.path.join(args.outdir, "input_x1.bin")
    x2_file = os.path.join(args.outdir, "input_x2.bin")
    out_file = os.path.join(args.outdir, "golden_output.bin")

    x1.tofile(x1_file)
    x2.tofile(x2_file)
    golden.tofile(out_file)

    print("[OK] 数据已生成:")
    print(f"  - 输入 x1 : {x1_file} (shape={x1.shape}, dtype={args.dtype}, size={os.path.getsize(x1_file)} bytes)")
    print(f"  - 输入 x2 : {x2_file} (shape={x2.shape}, dtype={args.dtype}, size={os.path.getsize(x2_file)} bytes)")
    print(f"  - 黄金输出: {out_file} (shape={golden.shape}, dtype={args.dtype}, size={os.path.getsize(out_file)} bytes)")

if __name__ == "__main__":
    main()
