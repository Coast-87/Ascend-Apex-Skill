#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
昇腾远端评测客户端 (Ascend Remote Test Client)
功能:
1. 自动识别单文件核函数工程或自定义算子工程 (op_host + op_kernel)
2. 一键打包并上传到 RemoteServer.py (http://127.0.0.1:8081/) 执行真机评测
3. 比赛纯净提交导出 (--export): 一键生成符合比赛官方要求的白名单 clean 代码包
"""

import os
import sys
import zipfile
import io
import urllib.request
import urllib.error
import json
import argparse

# 兼容 Windows 终端的 UTF-8 输出，防止 GBK 编码报错 (如 emoji 抛出 UnicodeEncodeError)
if sys.platform == "win32":
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

SERVER_IP = "127.0.0.1"
SERVER_PORT = 8081
SERVER_URL = f"http://{SERVER_IP}:{SERVER_PORT}/"

# 本地与测试忽略名单（不上传到服务端的临时文件）
IGNORE_PATTERNS = {
    'build-npu', 'build-cpu', 'build', '.git', '.idea', '.vscode',
    '__pycache__', '.pytest_cache', 'project.zip', 'submission.zip',
    'submission_clean.zip', 'remote_server.py', 'data'
}

# 比赛官方提交代码白名单（用于 --export 纯净包）
OFFICIAL_EXPORT_DIRS = {'op_host', 'op_kernel'}
OFFICIAL_EXPORT_FILES = {'CMakeLists.txt', 'README.md', 'kernel.asc'}
OFFICIAL_EXPORT_EXTS = {'.cpp', '.h', '.c', '.txt', '.md', '.asc'}

def should_ignore(path):
    parts = path.replace('\\', '/').split('/')
    for part in parts:
        if part in IGNORE_PATTERNS or part.endswith('.pyc'):
            return True
    return False

def is_custom_op_project(root_dir):
    """判断当前目录是否为包含 op_host 和 op_kernel 的自定义算子工程"""
    has_host = os.path.isdir(os.path.join(root_dir, 'op_host'))
    has_kernel = os.path.isdir(os.path.join(root_dir, 'op_kernel'))
    return has_host and has_kernel

def make_test_zip(root_dir):
    """
    制作发送给 RemoteServer.py 进行远端真机验证的 ZIP 包
    包含 op_host, op_kernel, run.sh, main_test.asc, CMakeLists.txt 等全套测试驱动
    """
    zip_buffer = io.BytesIO()
    file_count = 0

    with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
        for root, dirs, files in os.walk(root_dir):
            rel_root = os.path.relpath(root, root_dir)
            if rel_root != '.' and should_ignore(rel_root):
                continue
            for file in files:
                rel_path = os.path.normpath(os.path.join(rel_root, file))
                if should_ignore(rel_path):
                    continue
                abs_path = os.path.join(root, file)
                zip_file.write(abs_path, rel_path.replace('\\', '/'))
                file_count += 1

    return zip_buffer.getvalue(), file_count

def export_clean_submission(root_dir, output_zip_path):
    """
    导出仅包含官方评测所需文件的纯净比赛包 (剥离 run.sh, test_runner, harness 等)
    """
    print(f"[*] 正在生成比赛最终提交纯净包: {output_zip_path}")
    count = 0
    with zipfile.ZipFile(output_zip_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
        for root, dirs, files in os.walk(root_dir):
            rel_root = os.path.relpath(root, root_dir)
            if rel_root == '.':
                for f in files:
                    if f in OFFICIAL_EXPORT_FILES:
                        zipf.write(os.path.join(root, f), f)
                        print(f"  + [Root] {f}")
                        count += 1
            else:
                top_dir = rel_root.split(os.sep)[0]
                if top_dir in OFFICIAL_EXPORT_DIRS:
                    for f in files:
                        if any(f.endswith(ext) for ext in OFFICIAL_EXPORT_EXTS):
                            full_p = os.path.join(root, f)
                            arc_name = os.path.join(rel_root, f).replace('\\', '/')
                            zipf.write(full_p, arc_name)
                            print(f"  + [{top_dir}] {arc_name}")
                            count += 1

    print(f"[OK] 导出完成！共收录 {count} 个纯净文件。已剔除所有测试脚本与调试辅助工具。")

def upload_and_run(server_url, zip_data):
    """通过标准 HTTP multipart/form-data 上传至 RemoteServer.py 并返回执行结果"""
    boundary = '----WebKitFormBoundary7MA4YWxkTrZu0gW'
    content_type = f'multipart/form-data; boundary={boundary}'

    body = io.BytesIO()
    body.write(f'--{boundary}\r\n'.encode('utf-8'))
    body.write(b'Content-Disposition: form-data; name="file"; filename="project.zip"\r\n')
    body.write(b'Content-Type: application/zip\r\n\r\n')
    body.write(zip_data)
    body.write(f'\r\n--{boundary}--\r\n'.encode('utf-8'))

    payload = body.getvalue()
    req = urllib.request.Request(
        server_url,
        data=payload,
        headers={
            'Content-Type': content_type,
            'Content-Length': str(len(payload))
        },
        method='POST'
    )

    try:
        with urllib.request.urlopen(req, timeout=300) as response:
            resp_data = response.read().decode('utf-8')
            return json.loads(resp_data)
    except urllib.error.URLError as e:
        return {'passed': False, 'exit_code': -1, 'message': f'连接服务器失败: {e}', 'output': ''}
    except Exception as e:
        return {'passed': False, 'exit_code': -1, 'message': f'发生未知错误: {e}', 'output': ''}

def main():
    parser = argparse.ArgumentParser(description="昇腾远端评测客户端 (支持自定义算子工程)")
    parser.add_argument("--server", type=str, default=SERVER_URL, help="远端评测服务 URL")
    parser.add_argument("--dir", type=str, default=".", help="要打包验证的工程目录 (默认当前目录)")
    parser.add_argument("--export", action="store_true", help="仅导出比赛官方纯净提交包 (submission_clean.zip)")
    args = parser.parse_args()

    project_dir = os.path.abspath(args.dir)

    # 1. 如果指定 --export，只导出比赛提交包
    if args.export:
        out_zip = os.path.join(project_dir, "submission_clean.zip")
        export_clean_submission(project_dir, out_zip)
        return

    # 2. 识别工程类型
    is_custom = is_custom_op_project(project_dir)
    print("=" * 65)
    if is_custom:
        print("📁 识别到工程类型: 【 自定义算子工程 (op_host + op_kernel) 】")
        # 确保包含 run.sh
        if not os.path.exists(os.path.join(project_dir, "run.sh")):
            print("⚠️ 警告: 自定义算子工程缺少 run.sh 评测驱动，请确认已部署测试套件！")
    else:
        print("📁 识别到工程类型: 【 单核函数算子工程 (kernel.asc) 】")
    print("=" * 65)

    print(f"[*] 正在打包工程目录: {project_dir} ...")
    zip_data, count = make_test_zip(project_dir)
    print(f"[*] 打包完成，共 {count} 个文件，压缩包大小: {len(zip_data) / 1024:.2f} KB")
    print(f"[*] 正在发送至昇腾服务器: {args.server}")
    print("[*] 正在执行编译与评测，请稍候...")

    res = upload_and_run(args.server, zip_data)

    print("\n" + "=" * 65)
    if res.get('passed'):
        print("🎉 测试结果: 【 PASS - 全部通过 】")
    else:
        print(f"❌ 测试结果: 【 FAILED - 测试未通过 (退出码: {res.get('exit_code')}) 】")
    print(f"📌 说明: {res.get('message', '')}")
    print("=" * 65)
    print("【 远端执行详细日志 】:")
    print(res.get('output', '').strip() or "(无输出)")
    print("=" * 65 + "\n")

    if res.get('passed'):
        print("💡 提示: 验证已通过！如需生成提交给比赛系统的纯净无调试代码包，可运行:")
        print(f"   python RemoteRun.py --export\n")

if __name__ == '__main__':
    main()
