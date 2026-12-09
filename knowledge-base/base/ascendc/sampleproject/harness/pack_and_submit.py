#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Harness 工具 3: 白名单纯净打包与一键远端提交工具
1. 提交前自动执行纯净度扫描
2. 仅将官方评测必需的标准文件打包（严格过滤本地 harness、测试数据和临时文件）
3. 支持一键通过 HTTP 接口提交到远程 Ascend 真实服务器运行评测
"""

import os
import sys
import time
import zipfile
import argparse
import urllib.request
import json

# 白名单目录与文件扩展名
ALLOWED_DIRS = {"op_host", "op_kernel"}
ALLOWED_FILES = {"CMakeLists.txt", "README.md"}
ALLOWED_EXTS = {".cpp", ".h", ".c", ".txt", ".md"}

def create_clean_package(project_root, output_zip_path):
    print(f"[Pack] 正在创建纯净提交流水线包: {output_zip_path}")
    file_count = 0

    with zipfile.ZipFile(output_zip_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
        for root, dirs, files in os.walk(project_root):
            rel_root = os.path.relpath(root, project_root)
            if rel_root == ".":
                # 根目录文件
                for f in files:
                    if f in ALLOWED_FILES:
                        full_p = os.path.join(root, f)
                        zipf.write(full_p, f)
                        print(f"  + [Root] {f}")
                        file_count += 1
            else:
                top_dir = rel_root.split(os.sep)[0]
                if top_dir in ALLOWED_DIRS:
                    for f in files:
                        if any(f.endswith(ext) for ext in ALLOWED_EXTS):
                            full_p = os.path.join(root, f)
                            arc_name = os.path.join(rel_root, f).replace("\\", "/")
                            zipf.write(full_p, arc_name)
                            print(f"  + [{top_dir}] {arc_name}")
                            file_count += 1

    print(f"[Pack] 打包完成，共收录 {file_count} 个核心代码文件，已完全剥离所有本地调试文件！")
    return file_count

def submit_to_remote(zip_path, server_url):
    print(f"\n[Remote] 正在上传代码包至评测服务器: {server_url} ...")
    upload_url = f"{server_url.rstrip('/')}/upload"

    boundary = "----WebKitFormBoundary7MA4YWxkTrZu0gW"
    filename = os.path.basename(zip_path)

    with open(zip_path, 'rb') as f:
        file_bytes = f.read()

    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: application/zip\r\n\r\n"
    ).encode('utf-8') + file_bytes + f"\r\n--{boundary}--\r\n".encode('utf-8')

    req = urllib.request.Request(
        upload_url,
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}
    )

    try:
        with urllib.request.urlopen(req) as resp:
            res_data = json.loads(resp.read().decode('utf-8'))
            task_id = res_data.get("task_id")
            print(f"[Remote] 上传成功！获取到任务 ID: {task_id}")
    except Exception as e:
        print(f"[Remote Error] 上传失败: {e}")
        return False

    status_url = f"{server_url.rstrip('/')}/status/{task_id}"
    print("[Remote] 正在等待远程真机编译与测试结果...")

    for _ in range(60):
        time.sleep(2)
        try:
            with urllib.request.urlopen(status_url) as resp:
                status_data = json.loads(resp.read().decode('utf-8'))
                state = status_data.get("status")
                if state in ["COMPLETED", "FAILED", "SUCCESS"]:
                    print("\n" + "=" * 60)
                    print(f"[Remote Result] 任务状态: {state}")
                    log_content = status_data.get("log", "")
                    print("=" * 25 + " 远程执行日志 " + "=" * 25)
                    print(log_content)
                    print("=" * 60)
                    return state in ["COMPLETED", "SUCCESS"]
        except Exception as e:
            print(f"[Remote Warning] 查询状态异常: {e}")

    print("[Remote Error] 任务执行超时！")
    return False

def main():
    parser = argparse.ArgumentParser(description="算子工程白名单打包与提交工具")
    parser.add_argument("--server", type=str, default="http://127.0.0.1:8081", help="远端评测服务器地址")
    parser.add_argument("--skip-check", action="store_true", help="跳过纯净度检查")
    parser.add_argument("--pack-only", action="store_true", help="仅生成 zip，不上传")
    args = parser.parse_args()

    script_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.abspath(os.path.join(script_dir, ".."))

    # 1. 纯净度检查
    if not args.skip_check:
        clean_script = os.path.join(script_dir, "check_cleanliness.py")
        ret = os.system(f'python "{clean_script}"')
        if ret != 0:
            print("[Abort] 纯净度检查未通过，已中止打包流程！")
            return 1

    # 2. 白名单打包
    output_zip = os.path.join(project_root, "submission.zip")
    create_clean_package(project_root, output_zip)

    # 3. 提交远程
    if not args.pack_only:
        submit_to_remote(output_zip, args.server)

    return 0

if __name__ == "__main__":
    sys.exit(main())
