#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CANNJudge 提测工具（通用版，适用于 kernel-project 类模板工程）

平台模板只允许修改固定的一批文件（见下载包内的 `.cannjudge-project.json` 的
`files[].editable`）。本工具按模板的 editable 清单组装 `files: [{path, content}]`
载荷并在提交前做安全预检：

  1. 只读模板文件必须与平台模板逐字节一致（换行归一化后比较）；
  2. 可编辑文件必须存在且非空；
  3. 打印每个文件的相对路径 / 字节数 / sha256，便于核对；
  4. 提交号写回 `<project>/.judge/submissions.log`，完整结果写 `<project>/.judge/last_result.json`。

用法::

  # 1) 登录（终端隐藏输入密码；无 tty 的环境用 --password-stdin 从管道读）
  python3 submit_cannjudge.py login --account you@example.com

  # 2) 预检（不提交）
  python3 submit_cannjudge.py dry-run --project-dir <含 code/ 或 .cannjudge-project.json 的目录>

  # 3) 提交并等待结果（**必须先获得用户明确同意**，且要写清预期收益）
  python3 submit_cannjudge.py submit --project-dir <目录> \
      --confirm-submit --note "修复 xxx，预期精度/性能提升 yy%" --max-wait 1500

  #    没有 --confirm-submit 时脚本会直接拒绝提交（返回码 4），不会消耗平台次数。

  # 4) 事后查询（不消耗提交次数）
  python3 submit_cannjudge.py query <submission_id>

  # 5) 退出登录
  python3 submit_cannjudge.py logout

`--problem-id` 省略时按优先级取：命令行 > 环境变量 CANNJUDGE_PROBLEM_ID >
工程里 `.cannjudge-project.json` 的 `problem_id`。
"""

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SKILL_DIR))

from cannjudge_cli import CANNJudgeClient, CANNJudgeError  # noqa: E402

MANIFEST = '.cannjudge-project.json'
TERMINAL_STATUS = ('Pass', 'Accepted', 'Fail', 'Wrong Answer', 'Compile Error',
                   'Runtime Error', 'Error', 'Time Limit Exceeded',
                   'Memory Limit Exceeded', 'System Error')


# --------------------------------------------------------------------------- #
# 工程定位
# --------------------------------------------------------------------------- #
def find_root(project_dir: Path, required):
    """在 project_dir 及其常见子目录里找到同时包含全部 required 文件的根目录。"""
    base = project_dir.resolve()
    for cand in (base, base / 'code', base / 'project', base / 'project' / 'code'):
        if all((cand / p).is_file() for p in required):
            return cand
    raise SystemExit(f'未找到包含全部可编辑文件的工程根目录: {base}')


def discover_project_dir(explicit=None):
    """未指定 --project-dir 时，向上/向下找带 .cannjudge-project.json 的工程。"""
    if explicit:
        return Path(explicit)
    cwd = Path.cwd()
    candidates = [cwd, cwd / '.judge' / 'project', cwd / 'code',
                  cwd / '.judge' / 'project' / 'code']
    for c in candidates:
        if (c / MANIFEST).is_file() or (c / 'code' / MANIFEST).is_file():
            return c
    for parent in cwd.parents:
        if (parent / MANIFEST).is_file():
            return parent
    return cwd


def resolve_problem_id(arg, project_dir: Path):
    if arg:
        return arg
    env = os.environ.get('CANNJUDGE_PROBLEM_ID')
    if env:
        return env
    for cand in (project_dir, project_dir / 'code', project_dir / '.judge' / 'project'):
        mf = cand / MANIFEST
        if mf.is_file():
            try:
                data = json.loads(mf.read_text(encoding='utf-8-sig'))
            except (OSError, ValueError):
                continue
            if data.get('problem_id'):
                return data['problem_id']
    raise SystemExit('未找到 problemId：请用 --problem-id 指定，或设置 CANNJUDGE_PROBLEM_ID，'
                     '或让工程内存在含 problem_id 的 .cannjudge-project.json')


# --------------------------------------------------------------------------- #
# 载荷
# --------------------------------------------------------------------------- #
def norm(text: str) -> str:
    return text.replace('\r\n', '\n')


def read_text(path: Path) -> str:
    return path.read_text(encoding='utf-8-sig')


def build_payload(client: CANNJudgeClient, problem_id: str, project_dir: Path, verbose=True):
    tpl = client.get_template(problem_id)
    data = tpl.get('data', tpl)
    items = data.get('files')
    if not isinstance(items, list) or not items:
        raise SystemExit('平台模板未返回 files 清单，无法安全提交')
    editable = [it for it in items if it.get('editable') is not False]
    if not editable:
        raise SystemExit('模板没有可编辑文件，停止提交')
    req = [it['path'] for it in editable]
    root = find_root(project_dir, req)

    changed = []
    for it in items:
        if it.get('editable') is not False:
            continue
        p = it.get('path')
        f = root / p
        if f.is_file() and norm(read_text(f)) != norm(it.get('content', '')):
            changed.append(p)
    if changed:
        raise SystemExit('平台只读模板文件已被修改，停止提交: ' + ', '.join(changed))

    files = []
    if verbose:
        print(f'项目根目录: {root}')
        print(f'可编辑文件 {len(req)} 个:')
    for it in editable:
        p = it['path']
        f = root / p
        if not f.is_file():
            raise SystemExit(f'缺少可编辑文件: {p}')
        content = read_text(f)
        if not content.strip():
            raise SystemExit(f'可编辑文件为空: {p}')
        raw = f.read_bytes()
        files.append({'path': p, 'content': content})
        if verbose:
            print(f'  {p:<44} {len(raw):>7} B  sha256={hashlib.sha256(raw).hexdigest()[:16]}')
    return {'problemId': problem_id, 'userId': client.user_id, 'files': files}


# --------------------------------------------------------------------------- #
# 结果
# --------------------------------------------------------------------------- #
def summarize(data: dict) -> str:
    from collections import Counter
    lines = []
    for k in ('status', 'score', 'valid', 'precision_ratio', 'time', 'message',
              'compile_message', 'submissionId', '_id'):
        if k in data and data[k] not in (None, ''):
            lines.append(f'{k}: {data[k]}')
    tc = (data.get('result') or data.get('testcases') or data.get('testcase_results')
          or data.get('test_case_results') or [])
    if isinstance(tc, list) and tc:
        lines.append(f'testcase count: {len(tc)}')
        lines.append('status histogram: %s' % dict(Counter(t.get('testcase_status') for t in tc)))
        prs = [t.get('precision_ratio') for t in tc if t.get('precision_ratio') is not None]
        if prs:
            lines.append('precision_ratio min/max: %s / %s' % (min(prs), max(prs)))
        rows = [(t.get('time'), t.get('best_time')) for t in tc
                if t.get('testcase_status') in ('Pass', 'Accepted') and t.get('time')]
        if rows:
            ratios = [a / b for a, b in rows if b]
            lines.append('time/best_time: ' + ', '.join('%.2f' % r for r in ratios))
        times = [t.get('time') for t in tc if t.get('time') is not None]
        if times:
            lines.append('time min/max: %s / %s' % (min(times), max(times)))
        bad = [t for t in tc if str(t.get('testcase_status')).lower() not in
               ('pass', 'passed', 'hidden')]
        for t in bad[:10]:
            lines.append('  NOT-PASS %s status=%s msg=%s' % (
                t.get('testcase_id'), t.get('testcase_status'), str(t.get('message'))[:160]))
    return '\n'.join(lines)


def disk_root(project_dir: Path) -> Path:
    """结果/日志落在 project_dir 下的 .judge/。"""
    base = project_dir.resolve()
    for cand in (base, base.parent):
        if cand.name == '.judge':
            return cand
    return base / '.judge'


def platform_submission_count(client, problem_id):
    """平台侧本人在该题的提交次数（只读接口，失败返回 None）。"""
    try:
        r = client.session.get(
            f'{client.BASE_URL}/api/submissions/user/{client.user_id}/problem/{problem_id}',
            timeout=15)
        if r.ok:
            data = r.json()
            if isinstance(data, list):
                return len(data)
            if isinstance(data, dict):
                for key in ('data', 'list', 'submissions'):
                    v = data.get(key)
                    if isinstance(v, list):
                        return len(v)
    except Exception:  # noqa: BLE001 - 统计失败不影响判定
        pass
    return None


def do_login(client, args):
    client.logout()
    if args.password_stdin:
        password = sys.stdin.readline().rstrip('\n')
        client.login(args.account, password, login_type=args.login_type)
    else:
        client.login_interactive(args.account, captcha=args.captcha, login_type=args.login_type)
    client.save_session()
    print('登录成功，会话已保存')


def do_query(client, submission_id, max_wait=180, out_dir: Path = None):
    deadline = time.time() + max_wait
    while True:
        res = client.get_submission(submission_id)
        data = res.get('data', res)
        status = data.get('status') or data.get('state')
        print(f'[{time.strftime("%H:%M:%S")}] status={status}')
        if status in TERMINAL_STATUS:
            if out_dir is not None:
                out_dir.mkdir(parents=True, exist_ok=True)
                (out_dir / 'last_result.json').write_text(
                    json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
                print(f'---- 摘要（完整 JSON 见 {out_dir / "last_result.json"}）----')
            print(summarize(data))
            return status
        if time.time() > deadline:
            print('等待超时，稍后用 query 继续查询（不要重复提交）')
            return status
        time.sleep(8)


def main():
    ap = argparse.ArgumentParser(description='CANNJudge 提测工具（通用版）')
    sub = ap.add_subparsers(dest='cmd')

    p = sub.add_parser('login', help='登录（终端隐藏输入密码）')
    p.add_argument('--account', '--email', dest='account', required=True)
    p.add_argument('--login-type', choices=['email', 'phone'], default=None)
    p.add_argument('--captcha', action='store_true')
    p.add_argument('--password-stdin', action='store_true',
                   help='从 stdin 读密码（无 tty 环境用，如 echo "$PW" | ... login --password-stdin）')

    for name in ('submit', 'dry-run'):
        q = sub.add_parser(name, help='组装载荷' + ('并提交' if name == 'submit' else '（不发送）'))
        q.add_argument('--project-dir', default=None)
        q.add_argument('--problem-id', default=None)
        q.add_argument('--no-wait', action='store_true')
        q.add_argument('--max-wait', type=int, default=180)
        q.add_argument('--confirm-submit', action='store_true',
                       help='确认：已获得用户明确同意提测，且本次改动预期收益足够大（消耗一次迭代）')
        q.add_argument('--note', default='',
                       help='本次提测的理由/预期收益，写入 submissions.log')

    r = sub.add_parser('query')
    r.add_argument('submission_id')
    r.add_argument('--max-wait', type=int, default=180)
    r.add_argument('--project-dir', default=None)

    sub.add_parser('logout')

    args = ap.parse_args()
    if args.cmd is None:
        ap.print_help()
        return 1

    if args.cmd == 'logout':
        CANNJudgeClient().logout()
        print('已清除本地会话')
        return 0

    client = CANNJudgeClient()
    if args.cmd == 'login':
        do_login(client, args)
        return 0

    if not client.load_session():
        raise SystemExit('没有可用会话，请先登录（login 子命令）')

    project_dir = discover_project_dir(args.project_dir)
    if args.cmd == 'query':
        return 0 if do_query(client, args.submission_id, args.max_wait,
                             disk_root(project_dir)) in ('Pass', 'Accepted') else 2

    problem_id = resolve_problem_id(args.problem_id, project_dir)
    print(f'problemId = {problem_id}')
    payload = build_payload(client, problem_id, project_dir)
    if args.cmd == 'dry-run':
        print('\n[DRY-RUN] 未发送。载荷字段:', {k: (len(v) if isinstance(v, list) else v)
                                          for k, v in payload.items()})
        return 0

    # ---------- 提交门禁：迭代次数有限且按 latest 计分，必须人工确认 ----------
    log_path = disk_root(project_dir) / 'submissions.log'
    used = 0
    if log_path.is_file():
        used = sum(1 for line in log_path.read_text(encoding='utf-8').splitlines() if 'submissionId=' in line)
    platform_used = platform_submission_count(client, problem_id)
    if not args.confirm_submit:
        print('\n[拒绝提交] 提测必须获得用户明确同意。', file=sys.stderr)
        print('  平台按 latest 计分：只有最后一次提交算分，草率提交会覆盖更好的历史成绩。',
              file=sys.stderr)
        print('  （注：problem.iterations 字段语义未公开、前端未使用，不要当成"只能提交 5 次"的硬上限。）',
              file=sys.stderr)
        if platform_used is not None:
            print(f'  你在该题已提交 {platform_used} 次（平台只读接口统计；本地日志记录 {used} 次）。',
                  file=sys.stderr)
        else:
            print(f'  本工程已记录 {used} 次提交（本地日志 {log_path}；平台统计不可用）。', file=sys.stderr)
        print('  只有在「预期收益足够大」时才值得提测（例：首次正确性验收、修复 Fail、'
              '性能提升 >= 15%）。', file=sys.stderr)
        print('  确认后重跑并带上：--confirm-submit --note "<改动点与预期收益>"', file=sys.stderr)
        return 4
    if not args.note.strip():
        print('\n[拒绝提交] --confirm-submit 必须同时提供 --note "<改动点与预期收益>"，'
              '便于事后归因和复盘。', file=sys.stderr)
        return 4

    sid = client.submit_payload(payload)
    jd = disk_root(project_dir)
    jd.mkdir(parents=True, exist_ok=True)
    with (jd / 'submissions.log').open('a', encoding='utf-8') as f:
        f.write(f'{time.strftime("%Y-%m-%d %H:%M:%S")} problemId={problem_id} submissionId={sid} '
                f'note={args.note.strip()}\n')
    print(f'提交成功 submissionId={sid}（已记录到 {jd / "submissions.log"}）')
    if args.no_wait:
        return 0
    return 0 if do_query(client, sid, args.max_wait, jd) in ('Pass', 'Accepted') else 2


if __name__ == '__main__':
    try:
        sys.exit(main())
    except CANNJudgeError as e:
        print('CANNJudge 错误:', str(e)[:500], file=sys.stderr)
        sys.exit(3)
