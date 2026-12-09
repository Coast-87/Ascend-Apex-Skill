#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ascend Apex 自进化知识库管理引擎 (kb_manager.py).

核心职责:
  1. init-op       : 扫描任意算子题目录，自动识别算子范式族并装配 Layer 2 自适应知识库
  2. add-entry     : 将新训练出的硬件定律/覆写/评测发现/负优化/算子族模式增量写回 Layer 1
  3. promote       : 将跨第 2 题复现的条目从 [L1 单题实测] 晋升为 [L2 跨题铁律]
  4. add-family    : 遇到全新计算范式时，自适应创建新的算子族分册与 Layer 2 模板并注册进 INDEX.json
  5. export-evolved / merge-evolved : 团队成员间共享并合并各自训练出的 Layer 1 增量知识
  6. status / doctor : 统计知识库演化状态与全量一致性体检
"""

import argparse
import datetime
import json
import os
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

SKILL_ROOT = Path(__file__).resolve().parents[2]
EVOLVED_DIR = SKILL_ROOT / "knowledge-base" / "evolved"
BASE_DIR = SKILL_ROOT / "knowledge-base" / "base"
TEMPLATE_DIR = SKILL_ROOT / "resources" / "op-kb-templates"
INDEX_PATH = EVOLVED_DIR / "INDEX.json"
CHANGELOG_PATH = EVOLVED_DIR / "CHANGELOG.md"

TARGET_META = {
    "overrides": ("overrides.md", "OVR"),
    "hardware-laws": ("hardware-laws.md", "HW"),
    "judge-forensics": ("judge-forensics.md", "JF"),
    "negative-blacklist": ("negative-blacklist.md", "NEG"),
}

ENTRY_HEADER_RE = re.compile(r"^### \[([A-Z0-9-]+)\]\s+(.+?)\s*\(([^)]*)\)\s*$", re.M)


def load_index() -> dict:
    return json.loads(INDEX_PATH.read_text(encoding="utf-8"))


def save_index(data: dict) -> None:
    INDEX_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def bump_patch(version: str) -> str:
    parts = [int(x) for x in version.split(".")]
    while len(parts) < 3:
        parts.append(0)
    parts[2] += 1
    return f"{parts[0]}.{parts[1]}.{parts[2]}"


def today_str() -> str:
    return datetime.date.today().isoformat()


def append_changelog(new_ver: str, summary: str) -> None:
    text = CHANGELOG_PATH.read_text(encoding="utf-8") if CHANGELOG_PATH.exists() else "# CHANGELOG\n"
    block = f"\n## [v{new_ver}] - {today_str()}\n- {summary}\n"
    CHANGELOG_PATH.write_text(text.rstrip() + "\n" + block, encoding="utf-8")


def parse_entries(md_text: str):
    """Parse ### [ID] Title (meta) sections from a markdown file."""
    matches = list(ENTRY_HEADER_RE.finditer(md_text))
    entries = []
    for idx, m in enumerate(matches):
        start = m.start()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(md_text)
        entries.append({
            "id": m.group(1),
            "title": m.group(2).strip(),
            "meta": m.group(3).strip(),
            "raw": md_text[start:end].strip(),
        })
    return entries


def next_entry_id(md_text: str, prefix: str) -> str:
    pat = re.compile(rf"\[{re.escape(prefix)}-(\d+)\]")
    nums = [int(m.group(1)) for m in pat.finditer(md_text)]
    nxt = (max(nums) + 1) if nums else 1
    return f"{prefix}-{nxt:03d}"


def resolve_target(target: str, index: dict):
    if target in TARGET_META:
        rel, prefix = TARGET_META[target]
        return EVOLVED_DIR / rel, prefix
    if target.startswith("family:"):
        slug = target.split(":", 1)[1].strip()
        fam = index.get("families", {}).get(slug)
        if not fam:
            raise SystemExit(f"未知算子族 '{slug}'。请先用 add-family 创建，或在 INDEX.json 中核对。")
        tag = re.sub(r"[^A-Za-z0-9]", "", slug.split("-")[0]).upper()[:4] or "FAM"
        return EVOLVED_DIR / fam["file"], f"PAT-{tag}"
    raise SystemExit(f"不支持的 --target '{target}'。可选: overrides, hardware-laws, judge-forensics, negative-blacklist, family:<slug>")


def detect_archetype(op_dir: Path, op_name: str, index: dict):
    corpus_parts = [op_name.lower(), op_dir.name.lower()]
    for fname in ("problem.md", "problem.json"):
        p = op_dir / fname
        if p.is_file():
            try:
                corpus_parts.append(p.read_text(encoding="utf-8", errors="ignore")[:8000].lower())
            except OSError:
                pass
    ref_tbe = op_dir / "ref-tbe"
    if ref_tbe.is_dir():
        for pyf in list(ref_tbe.rglob("*.py"))[:15]:
            corpus_parts.append(pyf.name.lower())
    corpus = "\n".join(corpus_parts)

    scores = []
    for slug, meta in index.get("families", {}).items():
        score = 0
        hits = []
        for kw in meta.get("keywords", []):
            k = kw.lower()
            if k in op_name.lower():
                score += 5
                hits.append(kw)
            elif k in corpus:
                score += 1
                hits.append(kw)
        scores.append((score, slug, hits))
    scores.sort(key=lambda x: (-x[0], x[1]))
    best_score, best_slug, best_hits = scores[0]
    if best_score == 0:
        return "elementwise-quant", []
    return best_slug, best_hits


def detect_problem_id(op_dir: Path) -> str:
    pj = op_dir / "problem.json"
    if pj.is_file():
        try:
            data = json.loads(pj.read_text(encoding="utf-8-sig"))
            for key in ("_id", "problem_id", "id"):
                if isinstance(data.get(key), str) and len(data[key]) >= 8:
                    return data[key]
        except Exception:
            pass
    mf = op_dir / ".cannjudge-project.json"
    if mf.is_file():
        try:
            data = json.loads(mf.read_text(encoding="utf-8-sig"))
            if data.get("problem_id"):
                return str(data["problem_id"])
        except Exception:
            pass
    return ""


def render_template(src: Path, replacements: dict) -> str:
    text = src.read_text(encoding="utf-8")
    for k, v in replacements.items():
        text = text.replace("{{" + k + "}}", v)
    return text


def cmd_init_op(args) -> int:
    index = load_index()
    op_dir = Path(args.op_dir).resolve()
    op_dir.mkdir(parents=True, exist_ok=True)
    kb_dir = op_dir / "kb"
    kb_dir.mkdir(parents=True, exist_ok=True)

    op_name = args.op_name or op_dir.name
    problem_id = args.problem_id or detect_problem_id(op_dir)

    if args.archetype and args.archetype != "auto":
        archetype = args.archetype
        if archetype not in index["families"]:
            raise SystemExit(f"未知算子族 '{archetype}'，可选: {', '.join(index['families'].keys())}")
        hits = ["manual"]
    else:
        archetype, hits = detect_archetype(op_dir, op_name, index)

    modules = [archetype]
    if args.extra_modules:
        for m in args.extra_modules.split(","):
            m = m.strip()
            if m and m in index["families"] and m not in modules:
                modules.append(m)

    fam_meta = index["families"][archetype]
    adaptive_yaml = "\n".join(f'  - "kb/ext-{m}.md"' for m in modules)
    adaptive_links = "\n".join(
        f"- **自适应扩展（{index['families'][m]['display_name']}）**：[kb/ext-{m}.md](./kb/ext-{m}.md)"
        for m in modules
    )

    replacements = {
        "OP_NAME": op_name,
        "PROBLEM_ID": problem_id,
        "ARCHETYPE": archetype,
        "ARCHETYPE_NAME": fam_meta["display_name"],
        "DATE": today_str(),
        "KB_VERSION": index["kb_version"],
        "ADAPTIVE_MODULES_YAML": adaptive_yaml,
        "ADAPTIVE_LINKS": adaptive_links,
    }

    plan = [
        (TEMPLATE_DIR / "KNOWLEDGE-BASE.md", op_dir / "KNOWLEDGE-BASE.md"),
        (TEMPLATE_DIR / "01-forensics.md", kb_dir / "01-forensics.md"),
        (TEMPLATE_DIR / "02-current-arch.md", kb_dir / "02-current-arch.md"),
        (TEMPLATE_DIR / "03-negative-ledger.md", kb_dir / "03-negative-ledger.md"),
        (TEMPLATE_DIR / "04-iteration-log.md", kb_dir / "04-iteration-log.md"),
    ]
    dir_tpl = TEMPLATE_DIR / "directions.json"
    if dir_tpl.is_file():
        plan.append((dir_tpl, kb_dir / "directions.json"))
    for m in modules:
        ext_tpl = TEMPLATE_DIR / index["families"][m]["ext_template"]
        if ext_tpl.is_file():
            plan.append((ext_tpl, kb_dir / f"ext-{m}.md"))

    created, skipped = [], []
    for src, dst in plan:
        if dst.exists() and not args.force:
            skipped.append(str(dst.relative_to(op_dir)))
            continue
        dst.write_text(render_template(src, replacements), encoding="utf-8")
        created.append(str(dst.relative_to(op_dir)))

    print(f"[init-op] 算子: {op_name} | 识别算子族: {archetype} ({fam_meta['display_name']}) | 命中词: {hits[:6]}")
    print(f"[init-op] problem_id: {problem_id or '(未检测到，可后续补填)'}")
    print(f"[init-op] 新建 ({len(created)}): {', '.join(created) if created else '无'}")
    if skipped:
        print(f"[init-op] 已存在跳过 ({len(skipped)}): {', '.join(skipped)} (如需覆盖请加 --force)")
    return 0


def cmd_add_entry(args) -> int:
    index = load_index()
    target_path, prefix = resolve_target(args.target, index)
    if not target_path.is_file():
        raise SystemExit(f"目标文件不存在: {target_path}")

    current = target_path.read_text(encoding="utf-8")
    entry_id = args.id or next_entry_id(current, prefix)
    if f"[{entry_id}]" in current:
        raise SystemExit(f"条目 ID '{entry_id}' 已存在于 {target_path.name}")

    level_label = "`[L2 跨题铁律]`" if args.level.upper() == "L2" else "`[L1 单题实测]`"
    scope_prefix = ""
    if args.target == "negative-blacklist":
        scope_tag = "`[HARD_BAN]`" if args.scope == "hard-ban" else "`[CONDITIONAL_WARN]`"
        scope_prefix = f"{scope_tag} | "
    lines = [
        f"\n### [{entry_id}] {args.title} ({scope_prefix}{level_label} | 来源: {args.source} | 日期: {today_str()})",
        f"- **结论 / 动作**：{args.conclusion}",
    ]
    if args.evidence:
        lines.append(f"- **实测依据**：{args.evidence}")
    if args.boundary:
        lines.append(f"- **适用边界 / 反转条件**：{args.boundary}")

    target_path.write_text(current.rstrip() + "\n" + "\n".join(lines) + "\n", encoding="utf-8")

    new_ver = bump_patch(index["kb_version"])
    index["kb_version"] = new_ver
    index["last_trained"] = today_str()
    if args.source and args.source not in index["trained_sources"]:
        index["trained_sources"].append(args.source)
    save_index(index)
    append_changelog(new_ver, f"[{args.target}] 新增 `[{entry_id}] {args.title}` ({args.level.upper()}，来源: {args.source})")

    print(f"[add-entry] 已写入 [{entry_id}] -> {target_path.relative_to(SKILL_ROOT)} | KB 升级至 v{new_ver}")
    return 0


def cmd_promote(args) -> int:
    index = load_index()
    candidates = [EVOLVED_DIR / rel for rel, _ in TARGET_META.values()]
    candidates += [EVOLVED_DIR / meta["file"] for meta in index.get("families", {}).values()]

    target_id = args.id.strip().upper()
    pat = re.compile(rf"^(### \[{re.escape(target_id)}\][^\n]*)$", re.M)

    for path in candidates:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        m = pat.search(text)
        if not m:
            continue
        old_header = m.group(1)
        new_header = old_header.replace("[L1 单题实测]", "[L2 跨题铁律]").replace("[L1]", "[L2]").replace("[L1 起始范式]", "[L2 跨题铁律]")
        if args.source and args.source not in new_header:
            if new_header.endswith(")"):
                new_header = new_header[:-1] + f", {args.source})"
        if new_header == old_header:
            print(f"[promote] [{target_id}] 已经是 L2 或无需更新: {old_header}")
            return 0
        updated = text[:m.start()] + new_header + text[m.end():]
        path.write_text(updated, encoding="utf-8")

        new_ver = bump_patch(index["kb_version"])
        index["kb_version"] = new_ver
        index["last_trained"] = today_str()
        if args.source and args.source not in index["trained_sources"]:
            index["trained_sources"].append(args.source)
        save_index(index)
        append_changelog(new_ver, f"晋升 `[{target_id}]` -> `[L2 跨题铁律]`（新增复现来源: {args.source}）")
        print(f"[promote] 已晋升 [{target_id}] -> L2 ({path.relative_to(SKILL_ROOT)}) | KB v{new_ver}")
        return 0

    raise SystemExit(f"未在 Layer 1 知识库中找到条目 ID: {target_id}")


def cmd_add_family(args) -> int:
    index = load_index()
    slug = re.sub(r"[^a-z0-9-]", "-", args.slug.strip().lower()).strip("-")
    if slug in index["families"]:
        raise SystemExit(f"算子族 '{slug}' 已存在")

    keywords = [k.strip().lower() for k in args.keywords.split(",") if k.strip()]
    fam_file = EVOLVED_DIR / "families" / f"{slug}.md"
    ext_tpl = TEMPLATE_DIR / f"ext-{slug}.md"

    fam_file.write_text(
        f"# 算子族增量库：{args.display_name}（`{slug}`）\n\n"
        f"> **适用关键词**：{', '.join(keywords)}\n"
        f"> **创建时间**：{today_str()}（自适应扩容）\n\n"
        f"*(本族由实战训练动态创建，通过 `kb_manager.py add-entry --target family:{slug}` 持续增厚。)*\n",
        encoding="utf-8",
    )
    ext_tpl.write_text(
        f"# {{{{OP_NAME}}}} 自适应扩展模块：{args.display_name}（`{slug}`）\n\n"
        f"## 1. 本族核心维度与切分策略\n- *(待填写)*\n\n"
        f"## 2. 精度边界与实测瓶颈锚点\n- *(待填写)*\n",
        encoding="utf-8",
    )

    index["families"][slug] = {
        "display_name": args.display_name,
        "file": f"families/{slug}.md",
        "ext_template": f"ext-{slug}.md",
        "keywords": keywords,
        "examples": [args.example] if args.example else [],
    }
    new_ver = bump_patch(index["kb_version"])
    index["kb_version"] = new_ver
    index["last_trained"] = today_str()
    save_index(index)
    append_changelog(new_ver, f"自适应新增算子族 `{slug}`（{args.display_name}），同步生成分册与 Layer 2 扩展模板")
    print(f"[add-family] 已创建算子族 '{slug}' 并注册进 INDEX.json | KB v{new_ver}")
    return 0


def collect_all_evolved(index: dict) -> dict:
    bundle = {}
    targets = {k: EVOLVED_DIR / rel for k, (rel, _) in TARGET_META.items()}
    for slug, meta in index.get("families", {}).items():
        targets[f"family:{slug}"] = EVOLVED_DIR / meta["file"]
    for key, path in targets.items():
        if path.is_file():
            bundle[key] = parse_entries(path.read_text(encoding="utf-8"))
    return bundle


def cmd_export_evolved(args) -> int:
    index = load_index()
    payload = {
        "schema_version": 1,
        "exported_at": today_str(),
        "kb_version": index["kb_version"],
        "trained_sources": index.get("trained_sources", []),
        "families": index.get("families", {}),
        "entries": collect_all_evolved(index),
    }
    out = Path(args.output).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    total = sum(len(v) for v in payload["entries"].values())
    print(f"[export-evolved] 已导出 {total} 条 Layer 1 知识（v{index['kb_version']}） -> {out}")
    return 0


def cmd_merge_evolved(args) -> int:
    index = load_index()
    patch = json.loads(Path(args.input).read_text(encoding="utf-8"))

    # First adopt any new adaptive families from teammate patch
    new_fams = 0
    for slug, meta in patch.get("families", {}).items():
        if slug not in index["families"]:
            fam_file = EVOLVED_DIR / meta["file"]
            fam_file.parent.mkdir(parents=True, exist_ok=True)
            if not fam_file.exists():
                fam_file.write_text(f"# 算子族增量库：{meta['display_name']}（`{slug}`）\n", encoding="utf-8")
            ext_tpl = TEMPLATE_DIR / meta["ext_template"]
            if not ext_tpl.exists():
                ext_tpl.write_text(f"# {{{{OP_NAME}}}} 自适应扩展模块：{meta['display_name']}（`{slug}`）\n", encoding="utf-8")
            index["families"][slug] = meta
            new_fams += 1

    added = 0
    for target_key, items in patch.get("entries", {}).items():
        try:
            target_path, _ = resolve_target(target_key, index)
        except SystemExit:
            continue
        text = target_path.read_text(encoding="utf-8") if target_path.exists() else ""
        existing_ids = {e["id"] for e in parse_entries(text)}
        existing_titles = {e["title"] for e in parse_entries(text)}
        appended_blocks = []
        for item in items:
            if item["id"] in existing_ids or item["title"] in existing_titles:
                continue
            appended_blocks.append(item["raw"])
            existing_ids.add(item["id"])
            added += 1
        if appended_blocks:
            target_path.write_text(
                text.rstrip() + "\n\n" + "\n\n".join(appended_blocks) + "\n",
                encoding="utf-8",
            )

    for src in patch.get("trained_sources", []):
        if src not in index["trained_sources"]:
            index["trained_sources"].append(src)

    if added > 0 or new_fams > 0:
        new_ver = bump_patch(index["kb_version"])
        index["kb_version"] = new_ver
        index["last_trained"] = today_str()
        save_index(index)
        append_changelog(new_ver, f"合并队友知识包 `{Path(args.input).name}`：新增 {added} 条知识、{new_fams} 个新算子族")
        print(f"[merge-evolved] 合并完成：+{added} 条知识, +{new_fams} 个算子族 | KB v{new_ver}")
    else:
        print("[merge-evolved] 无新增条目（全部已存在）")
    return 0


def cmd_status(_args) -> int:
    index = load_index()
    entries_map = collect_all_evolved(index)
    l1_cnt = l2_cnt = 0
    print(f"=== Ascend Apex 知识库状态 (v{index['kb_version']} | 更新: {index['last_trained']}) ===")
    print(f"已训练来源 ({len(index.get('trained_sources', []))}): {', '.join(index.get('trained_sources', []))}")
    for key, items in entries_map.items():
        c1 = sum(1 for e in items if "L1" in e["meta"] and "L2" not in e["meta"])
        c2 = sum(1 for e in items if "L2" in e["meta"])
        l1_cnt += c1
        l2_cnt += c2
        print(f"  - {key:<26} 共 {len(items):2d} 条 (L2跨题铁律={c2}, L1单题实测={c1})")
    base_files = sum(1 for p in BASE_DIR.rglob("*") if p.is_file())
    print(f"Layer 0 底座文件数: {base_files} | Layer 1 总条目: {l1_cnt + l2_cnt} (L2={l2_cnt}, L1={l1_cnt})")
    print(f"已注册算子族 ({len(index['families'])}): {', '.join(index['families'].keys())}")
    return 0


def read_op_kb_meta(op_dir: Path) -> dict:
    kb_path = op_dir / "KNOWLEDGE-BASE.md"
    meta = {
        "op_name": op_dir.name,
        "archetype": "unknown",
        "phase": "up",
        "status": "ACTIVE",
        "score": "0.00",
        "rank": "—",
        "plateau_streak": "0",
    }
    if not kb_path.is_file():
        return meta
    text = kb_path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return meta
    end = text.find("\n---", 3)
    if end == -1:
        return meta
    for line in text[3:end].splitlines():
        m = re.match(r"^([A-Za-z0-9_]+)\s*:\s*(.*)$", line)
        if m:
            k, v = m.group(1), m.group(2).strip().strip('"')
            if v:
                meta[k] = v
    return meta


def cmd_render_banner(args) -> int:
    phase_labels = {
        "up": "【上】0→1跑通",
        "mid": "【中】1→100调优",
        "down": "【下】提测复盘",
        "bottleneck": "【瓶颈】破局链路",
    }
    phase_totals = {"up": 5, "mid": 5, "down": 4, "bottleneck": 5}
    meta = read_op_kb_meta(Path(args.op_dir).resolve()) if args.op_dir else {}
    op_name = args.op_name or meta.get("op_name", "UnknownOp")
    archetype = meta.get("archetype", "unknown")
    phase_key = (args.phase or meta.get("phase", "up")).lower()
    phase_lbl = phase_labels.get(phase_key, phase_key)
    total = args.total if args.total > 0 else phase_totals.get(phase_key, 5)
    step = max(0, min(args.step, total))
    pct = int(round(100.0 * step / total)) if total > 0 else 0
    filled = int(round(5.0 * step / total)) if total > 0 else 0
    bar = "■" * filled + "□" * (5 - filled)
    score = meta.get("score", "0.00")
    rank = meta.get("rank", "—")
    rank_str = f"#{rank}" if str(rank) not in ("0", "—", "") else "#—"
    streak = meta.get("plateau_streak", "0")
    alarm = " 🚨" if str(streak).isdigit() and int(streak) >= 3 else ""

    line1 = f"[Ascend-Apex | {op_name} | 族: {archetype} | 阶段: {phase_lbl} ({step}/{total}) | 分数: {score} ({rank_str}) | 瓶颈: {streak}/3{alarm}]"
    line2 = f"进度: [{bar}] {pct}% — {args.summary}"
    print(line1)
    print(line2)
    return 0


def cmd_doctor(_args) -> int:
    index = load_index()
    errors = []
    # Check core files
    for key, rel in index.get("core_files", {}).items():
        if not (EVOLVED_DIR / rel).is_file():
            errors.append(f"缺少核心文件: {rel}")
    # Check families and templates
    for slug, meta in index.get("families", {}).items():
        if not (EVOLVED_DIR / meta["file"]).is_file():
            errors.append(f"缺少算子族分册: {meta['file']}")
        if not (TEMPLATE_DIR / meta["ext_template"]).is_file():
            errors.append(f"缺少 Layer 2 扩展模板: {meta['ext_template']}")
    # Check cases
    for rel in index.get("cases", []):
        if not (EVOLVED_DIR / rel).is_file():
            errors.append(f"缺少案例文件: {rel}")
    # Check base sampleproject
    if not (BASE_DIR / "ascendc" / "sampleproject").is_dir():
        errors.append("缺少 Layer 0 sampleproject 模板库")
    # Check duplicate IDs across evolved
    seen = {}
    for target_key, items in collect_all_evolved(index).items():
        for e in items:
            if e["id"] in seen:
                errors.append(f"重复条目 ID [{e['id']}]: {seen[e['id']]} 与 {target_key}")
            seen[e["id"]] = target_key
    # Check quickref coverage & error_code_routes integrity
    qr_path = EVOLVED_DIR / "QUICKREF.md"
    if qr_path.is_file():
        qr_text = qr_path.read_text(encoding="utf-8")
        missing_qr = [eid for eid in sorted(seen) if eid not in qr_text]
        if missing_qr:
            errors.append(f"QUICKREF.md 遗漏条目 ({len(missing_qr)}): {', '.join(missing_qr[:10])}")
    for route_key, targets in index.get("error_code_routes", {}).items():
        for t in targets:
            rel_path, _, anchor = t.partition("#")
            resolved = (EVOLVED_DIR / rel_path).resolve()
            if not resolved.is_file():
                errors.append(f"error_code_routes[{route_key}] 断链: {t}")
            elif anchor:
                txt = resolved.read_text(encoding="utf-8", errors="ignore")
                if f"[{anchor}]" not in txt:
                    errors.append(f"error_code_routes[{route_key}] 缺少锚点: {t}")
    if errors:
        print("[doctor] FAIL:")
        for err in errors:
            print("  -", err)
        return 1
    print(f"[doctor] PASS — INDEX.json、{len(seen)} 条 Layer 1 知识（QUICKREF 100% 覆盖）、{len(index['families'])} 个算子族模板与 Layer 0 底座全部完好。")
    return 0


WEIGHT_MULTIPLIER = {
    "HIGH": 3.0,
    "MED": 1.8,
    "UNKNOWN": 1.5,
    "LOW_PROVEN": 0.15,
}
INACTIVE_DIR_STATUSES = {"SATURATED", "PRUNED_LOW_WEIGHT", "DEAD_END"}


def _load_quickref_map() -> dict:
    qr_path = EVOLVED_DIR / "QUICKREF.md"
    mapping = {}
    if not qr_path.is_file():
        return mapping
    for line in qr_path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\|\s*`([A-Z0-9-]+)`\s*\|(.*)$", line.strip())
        if m:
            mapping[m.group(1)] = line.strip()
            continue
        for hit in re.findall(r"`([A-Z0-9-]+)`", line):
            if hit not in mapping and (hit.startswith("NEG-") or hit.startswith("PAT-")):
                mapping[hit] = line.strip()
    return mapping


HUB_CONTEXT_FIELDS = {
    "soc", "arch", "cann", "operator", "family",
    "dtype", "format", "layout", "total_bytes", "shape",
    "params", "error_codes", "purpose",
}


def _sanitize_hub_context(raw: dict, purpose: str = "optimize", error_codes=None) -> dict:
    ctx = {}
    for k, v in (raw or {}).items():
        if k not in HUB_CONTEXT_FIELDS or v is None or v == "":
            continue
        ctx[k] = v
    if error_codes:
        ctx["error_codes"] = [str(c) for c in error_codes if str(c).strip()][:16]
    if purpose in ("startup", "optimize", "bottleneck", "verification"):
        ctx["purpose"] = purpose
    return ctx


def _extract_hub_hit_summary(hit: dict) -> tuple:
    entry = hit.get("entry") if isinstance(hit.get("entry"), dict) else hit
    payload = entry.get("payload") if isinstance(entry.get("payload"), dict) else {}
    claim = payload.get("claim") if isinstance(payload.get("claim"), dict) else {}
    eid = payload.get("legacy_id") or entry.get("entry_id") or "?"
    grade = entry.get("grade", "?")
    enf = entry.get("enforcement", "?")
    sm = hit.get("scope_match", "?")
    stmt = claim.get("statement") or payload.get("title") or payload.get("boundary") or ""
    return grade, enf, sm, str(eid), str(stmt)


_HUB_LAST_ERROR = ""


def _parse_params_arg(raw: str) -> dict:
    if not raw or not raw.strip():
        return {}
    s = raw.strip()
    parsed = {}
    if s.startswith("{"):
        obj = json.loads(s)
        if not isinstance(obj, dict):
            raise SystemExit("--params JSON 必须是键值对对象，例如 '{\"W_out\": 256}'")
        for k, v in obj.items():
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise SystemExit(f"--params 值必须是数字（不允许 bool）: {k}={v!r}")
            parsed[str(k).strip()] = v
        return parsed
    for pair in s.split(","):
        pair = pair.strip()
        if not pair:
            continue
        if "=" not in pair:
            raise SystemExit(f"--params 格式应为 key=num（逗号分隔），收到: {pair}")
        k, v_str = pair.split("=", 1)
        k = k.strip()
        v_str = v_str.strip()
        if v_str.lower() in ("true", "false"):
            raise SystemExit(f"--params 值必须是数字（不允许 bool）: {k}={v_str}")
        try:
            num = int(v_str) if re.fullmatch(r"[+-]?\d+", v_str) else float(v_str)
        except ValueError:
            raise SystemExit(f"--params 值必须是数字: {k}={v_str}")
        parsed[k] = num
    return parsed


def _hub_request_raw(path: str, payload=None, timeout: float = 4.0):
    global _HUB_LAST_ERROR
    import urllib.error
    import urllib.request

    _HUB_LAST_ERROR = ""
    base = os.environ.get("APEX_HUB_URL", "").rstrip("/")
    token = os.environ.get("APEX_HUB_TOKEN", "").strip()
    if not base or not token:
        _HUB_LAST_ERROR = "未设置 APEX_HUB_URL 或 APEX_HUB_TOKEN（请登录 Hub /manage#members 生成个人 API Token）"
        return None, {}
    url = base + "/api/v1" + path
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"Authorization": f"Bearer {token}"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read(), dict(resp.headers)
    except urllib.error.HTTPError as err:
        if err.code in (401, 403):
            _HUB_LAST_ERROR = (
                f"Hub 鉴权失败 (HTTP {err.code})：API Token 可能已过期、被吊销或账号已停用，"
                f"请登录 {base}/manage#members 重新签发"
            )
        else:
            _HUB_LAST_ERROR = f"Hub 请求失败 (HTTP {err.code}): {path}"
        return None, {}
    except Exception as err:
        _HUB_LAST_ERROR = f"无法连接 Hub ({base}): {err}"
        return None, {}


def _hub_request(path: str, payload=None, timeout: float = 4.0):
    raw, _ = _hub_request_raw(path, payload=payload, timeout=timeout)
    if raw is None:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return None


def _directions_path(op_dir: Path) -> Path:
    return op_dir / "kb" / "directions.json"


def _load_directions(op_dir: Path) -> dict:
    p = _directions_path(op_dir)
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    meta = read_op_kb_meta(op_dir)
    return {
        "schema_version": 1,
        "op_name": meta.get("op_name", op_dir.name),
        "problem_id": meta.get("problem_id", ""),
        "archetype": meta.get("archetype", "unknown"),
        "hub_binding": {"pinned_release": None, "invalidation_epoch": 0, "last_sync": ""},
        "directions": [],
    }


def _save_directions(op_dir: Path, data: dict) -> None:
    p = _directions_path(op_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _score_direction(d: dict) -> float:
    w = WEIGHT_MULTIPLIER.get(str(d.get("weight_signal", "UNKNOWN")).upper(), 1.2)
    headroom = max(0.05, float(d.get("headroom_x") or 1.2) - 1.0)
    cost = max(0.25, float(d.get("compile_cost") or 1.0))
    penalty = 0.35 if d.get("drift_flags") else 1.0
    if d.get("status") == "NEEDS_REVIEW":
        penalty *= 0.2
    return round((w * headroom / cost) * penalty, 3)


def _match_routes(index: dict, query_terms: list[str]) -> list[str]:
    routes = index.get("error_code_routes", {})
    matched_targets = []
    seen = set()
    for term in query_terms:
        t = term.strip().lower()
        if not t:
            continue
        for k, vals in routes.items():
            if t == k.lower() or t in k.lower() or k.lower() in t:
                for v in vals:
                    if v not in seen:
                        seen.add(v)
                        matched_targets.append(v)
    return matched_targets


def cmd_query_dir(args) -> int:
    index = load_index()
    qr_map = _load_quickref_map()
    all_evolved = collect_all_evolved(index)
    id_to_entry = {e["id"]: e for items in all_evolved.values() for e in items}

    # Mode A: Direct error / symptom / ID lookup (zero op_dir required)
    query_terms = []
    if args.error:
        query_terms.extend([x.strip() for x in args.error.split(",") if x.strip()])
    if args.symptom:
        query_terms.extend([x.strip() for x in args.symptom.split(",") if x.strip()])
    explicit_ids = [x.strip().upper() for x in args.ids.split(",") if x.strip()] if args.ids else []
    cli_params = _parse_params_arg(getattr(args, "params", ""))

    if query_terms or explicit_ids:
        hit_ids = list(explicit_ids)
        extra_docs = []
        for target in _match_routes(index, query_terms):
            rel, _, anchor = target.partition("#")
            if anchor and anchor not in hit_ids:
                hit_ids.append(anchor)
            elif not anchor and target not in extra_docs:
                extra_docs.append(target)
        # Fallback keyword scan across QUICKREF & evolved titles
        for term in query_terms:
            tl = term.lower()
            for eid, e in id_to_entry.items():
                if eid in hit_ids:
                    continue
                if tl in e["title"].lower() or tl in e["raw"].lower():
                    hit_ids.append(eid)
        print(f"=== Ascend-Apex 精准规则召回 (查询: {', '.join(query_terms + explicit_ids)}) ===")
        if not hit_ids and not extra_docs:
            print("(本地无直接命中，请尝试更短关键词或查 QUICKREF.md)")
        else:
            for eid in hit_ids[: args.limit]:
                if eid in qr_map:
                    print(f"  {qr_map[eid]}")
                elif eid in id_to_entry:
                    print(f"  [{eid}] {id_to_entry[eid]['title']}")
                if args.full and eid in id_to_entry:
                    print("    " + id_to_entry[eid]["raw"].replace("\n", "\n    "))
            if extra_docs:
                print(f"  关联基座文档: {', '.join(extra_docs)}")
        if args.use_hub:
            hub_status = _hub_request("/status")
            if hub_status and int(hub_status.get("head_seq") or 0) > 0:
                err_codes = [x.strip() for x in (args.error or "").split(",") if x.strip()]
                base_ctx = {"soc": "910b", "arch": "dav_c220", "cann": "9.1.0"}
                if cli_params:
                    base_ctx["params"] = cli_params
                hub_ctx = _sanitize_hub_context(base_ctx, purpose="bottleneck", error_codes=err_codes)
                q_str = " ".join(query_terms) if not err_codes else (args.symptom or "")
                res = _hub_request("/search", {
                    "release": int(hub_status["head_seq"]),
                    "query": q_str.strip(),
                    "context": hub_ctx,
                    "limit": args.limit,
                    "cursor": 0,
                })
                items = (res or {}).get("items") or []
                if items:
                    print(f"\n📌 Hub 团队命中 ({len(items)} 条 · Release #{hub_status['head_seq']}):")
                    for h in items:
                        grade, enf, sm, eid, stmt = _extract_hub_hit_summary(h)
                        print(f"  - [{grade}/{enf}|scope={sm}] {eid}: {stmt[:110]}")
            elif _HUB_LAST_ERROR:
                print(f"\n⚠️ [Hub 降级] {_HUB_LAST_ERROR}")
        return 0

    if not args.op_dir:
        raise SystemExit("请提供 --op-dir 或 --error / --symptom / --ids")

    op_dir = Path(args.op_dir).resolve()
    meta = read_op_kb_meta(op_dir)
    dstore = _load_directions(op_dir)
    directions = dstore.get("directions", [])
    archetype = meta.get("archetype") or dstore.get("archetype", "unknown")

    # Defense 4: Optional Hub invalidation check & head_seq lookup (matches Hub /api/v1/status & /invalidations)
    hub_alerts = []
    hub_hits = []
    hub_head_seq = 0
    hub_error_msg = ""
    if args.use_hub:
        hub_status = _hub_request("/status")
        if hub_status:
            hub_head_seq = int(hub_status.get("head_seq") or 0)
            cur_epoch = int(hub_status.get("invalidation_epoch") or 0)
            bound = dstore.get("hub_binding") or {}
            prev_epoch = int(bound.get("invalidation_epoch") or 0)
            if cur_epoch > prev_epoch:
                inv = _hub_request(f"/invalidations?after_epoch={prev_epoch}") or {}
                inv_ids = {str(item.get("entry_id")) for item in inv.get("items", [])}
                for d in directions:
                    if d.get("status") in ("OPEN", "ACTIVE"):
                        deps = set(map(str, d.get("based_on_entries") or []))
                        if deps & inv_ids or not inv_ids:
                            d["status"] = "NEEDS_REVIEW"
                            flags = d.setdefault("drift_flags", [])
                            if "KB_INVALIDATED" not in flags:
                                flags.append("KB_INVALIDATED")
                            hub_alerts.append(f"方向 {d['dir_id']} 依赖知识受 Hub 撤销 epoch {prev_epoch}->{cur_epoch} 影响，已冻结为 NEEDS_REVIEW")
                bound["invalidation_epoch"] = cur_epoch
                bound["last_sync"] = today_str()
                dstore["hub_binding"] = bound
                _save_directions(op_dir, dstore)
        elif _HUB_LAST_ERROR:
            hub_error_msg = _HUB_LAST_ERROR

    # Defense 1: Pre-action plan check (--check-dir / --gap-ratio / --dur-us / --floor-us / --planned-action)
    precheck_warnings = []
    gap_ratio = getattr(args, "gap_ratio", None)
    if gap_ratio is None and dstore.get("gap_ratio") is not None:
        try:
            gap_ratio = float(dstore["gap_ratio"])
        except Exception:
            gap_ratio = None
    track_label = "LEAPFROG" if (gap_ratio is not None and gap_ratio > 1.8) else ("TARGET" if (gap_ratio is not None and gap_ratio > 1.25) else "POLISH")
    if args.dur_us is not None and args.floor_us is not None and args.floor_us > 0:
        ratio = args.dur_us / args.floor_us
        if ratio < 1.15:
            precheck_warnings.append(
                f"🛑 [防线1·贴地板拦停] 当前 dur={args.dur_us:.2f} µs 仅距物理地板 {args.floor_us:.2f} µs ({ratio:.2f}× < 1.15×)，建议标为 SATURATED 换方向！"
            )
    if args.planned_action and track_label == "LEAPFROG":
        act_l = args.planned_action.lower()
        micro_hints = ("微调", "调参", "chunk", "tile", "unroll", "bank", "prefetch", "preload", "noinline", "指令")
        arch_hints = ("重构", "架构", "多核", "切核", "模板", "特化", "ub缓存", "ub 缓存", "打包", "算法", "zero-tpipe", "leapfrog")
        if any(k in act_l for k in micro_hints) and not any(k in act_l for k in arch_hints):
            precheck_warnings.append(
                f"🛑 [防线1·跃迁轨禁微调] 当前 gap_ratio={gap_ratio:.2f}× (>1.8×, 处于 LEAPFROG 跃迁轨)，禁止在旧架构上做微调 '{args.planned_action}'！请走 L0/L1 架构打包跃迁（先算理论账本 ≥1.8×）。"
            )
    if args.planned_action and args.check_dir:
        target_d = next((d for d in directions if d.get("dir_id") == args.check_dir), None)
        if target_d:
            bn = str(target_d.get("bottleneck", "")).upper()
            act = args.planned_action.lower()
            if bn == "SCALAR" and any(k in act for k in ("exp", "2-exp", "odd/even", "拆半", "vmla", "muladd")):
                precheck_warnings.append(
                    f"🛑 [防线1·错靶拦停] {args.check_dir} 主瓶颈为 SCALAR，计划动作 '{args.planned_action}' 属于向量计算微调，命中 NEG-C09/NEG-C01 反例！请优先查 OVR-002/OVR-003/HW-020。"
                )
            if target_d.get("status") in INACTIVE_DIR_STATUSES:
                precheck_warnings.append(
                    f"🛑 [防线1·已剪枝拦停] {args.check_dir} 状态为 {target_d.get('status')}，严禁无新反转证据重复投入！"
                )

    active_dirs = [d for d in directions if d.get("status") not in INACTIVE_DIR_STATUSES]
    pruned_dirs = [d for d in directions if d.get("status") in INACTIVE_DIR_STATUSES]
    active_dirs.sort(key=_score_direction, reverse=True)

    streak = int(meta.get("plateau_streak") or 0) if str(meta.get("plateau_streak", "0")).isdigit() else 0
    phase = meta.get("phase", "up")
    gap_note = f" | 差距轨: {track_label} ({gap_ratio:.2f}×)" if gap_ratio is not None else ""
    print(f"=== [方向状态简报] {meta.get('op_name', op_dir.name)} | 族: {archetype} | 阶段: {phase} | 分数: {meta.get('score','0.00')} (best {meta.get('best_score','0.00')}) | 瓶颈: {streak}/3{gap_note} ===")
    if track_label == "LEAPFROG":
        print("🚀 [LEAPFROG 跃迁轨] 距目标 >1.8×：禁止局部微调！强制先算架构硬账本（理论 ≥1.8×）并本地打包重构（本地总提速 ≥1.5× 再提测）。")
    if streak >= 3 or phase == "bottleneck":
        print("🚨 [3-STRIKE 熔断生效] 禁止常规微调！强制转 workflows/04-bottleneck-breaker.md (B1–B5)。")
    for w in hub_alerts + precheck_warnings:
        print(f"  {w}")

    top_dir = active_dirs[0] if active_dirs else None
    if top_dir:
        sc = _score_direction(top_dir)
        print(f"\n▶ 推荐 Top-1 方向: [{top_dir['dir_id']}] {top_dir.get('title','')} (priority={sc} | layer={top_dir.get('layer','?')} | key={top_dir.get('tiling_key','?')})")
        print(f"  状态: {top_dir.get('status')} | 权重: {top_dir.get('weight_signal')} | 瓶颈: {top_dir.get('bottleneck')} | 距地板空间: {top_dir.get('headroom_x')}×")
        if top_dir.get("hypothesis"):
            print(f"  假设: {top_dir['hypothesis']}")
        if top_dir.get("expected_signal"):
            print(f"  预期信号: {top_dir['expected_signal']}")
        if top_dir.get("drift_flags"):
            print(f"  ⚠️ 偏航/纠偏告警: {', '.join(top_dir['drift_flags'])}")
        if top_dir.get("tested_bounds"):
            print(f"  已标定边界: {json.dumps(top_dir['tested_bounds'], ensure_ascii=False)}")
        if len(active_dirs) > 1:
            others = ", ".join(f"{d['dir_id']}({d.get('status')},p={_score_direction(d)})" for d in active_dirs[1:4])
            print(f"  备选方向: {others}")
    else:
        print("\n▶ 当前无活跃 OPEN/ACTIVE 方向（请用 update-dir 登记新方向，或评估是否全部 SATURATED 结题）。")

    if pruned_dirs:
        pruned_str = " | ".join(
            f"{d['dir_id']}:{d.get('status')}({','.join(d.get('drift_flags') or ['—'])})"
            for d in pruned_dirs[:6]
        )
        print(f"\n⛔ 已剪枝/禁碰方向 ({len(pruned_dirs)}): {pruned_str}")

    # Context-sliced rules (Hub POST /api/v1/search even before top_dir is created, plus --params interval support)
    used_release_seq = None
    if args.use_hub and not hub_error_msg:
        rel_seq = (dstore.get("hub_binding") or {}).get("pinned_release")
        if rel_seq is None and hub_head_seq > 0:
            rel_seq = hub_head_seq
        if rel_seq is None:
            latest = _hub_request("/releases/latest")
            if latest:
                rel_seq = latest.get("release_seq")
        if rel_seq is not None and int(rel_seq) > 0:
            used_release_seq = int(rel_seq)
            purpose = "bottleneck" if (streak >= 3 or phase == "bottleneck") else ("startup" if phase == "up" else "optimize")
            raw_scope = dict((top_dir.get("scope") if top_dir else None) or {})
            raw_scope.setdefault("soc", "910b")
            raw_scope.setdefault("arch", "dav_c220")
            raw_scope.setdefault("cann", "9.1.0")
            op_label = meta.get("op_name") or op_dir.name
            if op_label and "operator" not in raw_scope:
                raw_scope["operator"] = op_label
            if archetype and archetype != "unknown" and "family" not in raw_scope:
                raw_scope["family"] = archetype
            if cli_params:
                merged_params = dict(raw_scope.get("params") or {})
                merged_params.update(cli_params)
                raw_scope["params"] = merged_params
            hub_ctx = _sanitize_hub_context(raw_scope, purpose=purpose)
            explicit_q = str(getattr(args, "query", "") or "").strip()
            raw_bn = str((top_dir or {}).get("bottleneck") or "").strip()
            hub_query = explicit_q if explicit_q else ("" if raw_bn.upper() in ("", "UNKNOWN", "NONE") else raw_bn)
            res = _hub_request("/search", {
                "release": used_release_seq,
                "query": hub_query,
                "context": hub_ctx,
                "limit": args.limit,
                "cursor": 0,
            })
            if res and isinstance(res.get("items"), list):
                hub_hits = res["items"]
            elif _HUB_LAST_ERROR:
                hub_error_msg = _HUB_LAST_ERROR

    if hub_error_msg:
        print(f"\n⚠️ [Hub 降级] {hub_error_msg}")

    if hub_hits:
        params_note = f" | params={json.dumps(cli_params, ensure_ascii=False)}" if cli_params else ""
        print(f"\n📌 Hub 精准命中的规则 ({len(hub_hits)} 条 · Release #{used_release_seq}{params_note}):")
        for h in hub_hits:
            grade, enf, sm, eid, stmt = _extract_hub_hit_summary(h)
            print(f"  - [{grade}/{enf}|scope={sm}] {eid}: {stmt[:110]}")
    else:
        # Local smart slice: core OVR + bottleneck-matched rules + family patterns
        slice_ids = ["OVR-001", "OVR-002", "HW-002", "HW-004", "HW-005"]
        bn = str((top_dir or {}).get("bottleneck") or "").lower()
        bn_map = {
            "scalar": ["scalar_bound", "scalar_div_table"],
            "vec": ["vec_bloated", "bankgroup"],
            "mte2": ["mte2_amp", "narrow_2d_mte2"],
            "mte3": ["narrow_2d_mte3"],
            "l1i": ["l1i_cliff", "link_order_l1i"],
            "floor": ["frame_floor"],
        }
        for k, rkeys in bn_map.items():
            if k in bn:
                for target in _match_routes(index, rkeys):
                    _, _, anc = target.partition("#")
                    if anc and anc not in slice_ids:
                        slice_ids.append(anc)
        print(f"\n📌 本方向核心必守切片 ({len(slice_ids)} 条，完整原文查 QUICKREF.md):")
        for eid in slice_ids[:8]:
            if eid in qr_map:
                print(f"  {qr_map[eid]}")
        # Family one-liner from QUICKREF
        qr_path = EVOLVED_DIR / "QUICKREF.md"
        if qr_path.is_file():
            for line in qr_path.read_text(encoding="utf-8").splitlines():
                if f"`{archetype}`" in line:
                    print(f"  算子族模式: {line.strip()}")
                    break
    return 2 if precheck_warnings or hub_alerts else 0


def cmd_update_dir(args) -> int:
    op_dir = Path(args.op_dir).resolve()
    dstore = _load_directions(op_dir)
    directions = dstore.setdefault("directions", [])
    target = next((d for d in directions if d.get("dir_id") == args.dir_id), None)
    if target is None:
        meta = read_op_kb_meta(op_dir)
        archetype = meta.get("archetype") or dstore.get("archetype", "unknown")
        target = {
            "dir_id": args.dir_id,
            "title": args.title or args.dir_id,
            "layer": args.layer or "L1",
            "tiling_key": args.tiling_key or "ALL",
            "scope": {
                "soc": "910b",
                "arch": "dav_c220",
                "cann": "9.1.0",
                "operator": meta.get("op_name", op_dir.name),
                "family": archetype,
            },
            "status": args.status or "OPEN",
            "weight_signal": args.weight or "UNKNOWN",
            "bottleneck": args.bottleneck or "UNKNOWN",
            "headroom_x": args.headroom if args.headroom is not None else 1.5,
            "compile_cost": args.compile_cost if args.compile_cost is not None else 1.0,
            "hypothesis": args.hypothesis or "",
            "expected_signal": args.expected or "",
            "based_on_entries": [],
            "tested_bounds": {},
            "local_no_gain_streak": 0,
            "drift_flags": [],
            "correction_history": [],
            "last_updated": today_str(),
        }
        directions.append(target)
        action = "新增"
    else:
        action = "更新"
        if args.title:
            target["title"] = args.title
        if args.layer:
            target["layer"] = args.layer
        if args.tiling_key:
            target["tiling_key"] = args.tiling_key
        if args.status:
            target["status"] = args.status
        if args.weight:
            target["weight_signal"] = args.weight
        if args.bottleneck:
            target["bottleneck"] = args.bottleneck
        if args.headroom is not None:
            target["headroom_x"] = args.headroom
        if args.compile_cost is not None:
            target["compile_cost"] = args.compile_cost
        if args.hypothesis:
            target["hypothesis"] = args.hypothesis
        if args.expected:
            target["expected_signal"] = args.expected

    if args.based_on:
        deps = target.setdefault("based_on_entries", [])
        for item in args.based_on.split(","):
            item = item.strip()
            if item and item not in deps:
                deps.append(item)
    if args.clear_drift:
        target["drift_flags"] = []
    if args.drift_flag:
        flags = target.setdefault("drift_flags", [])
        for fl in args.drift_flag.split(","):
            fl = fl.strip()
            if fl and fl not in flags:
                flags.append(fl)
    if args.correction:
        target.setdefault("correction_history", []).append({
            "date": today_str(),
            "note": args.correction,
        })
    if args.bound_key and args.bound_json:
        target.setdefault("tested_bounds", {})[args.bound_key] = json.loads(args.bound_json)
    if getattr(args, "gap_ratio", None) is not None:
        dstore["gap_ratio"] = float(args.gap_ratio)
    target["last_updated"] = today_str()
    _save_directions(op_dir, dstore)
    print(f"[update-dir] 已{action}方向 [{args.dir_id}] -> status={target['status']} | weight={target['weight_signal']} | bottleneck={target['bottleneck']} | priority={_score_direction(target)}")
    return 0


def cmd_sync_hub(args) -> int:
    import hashlib

    status = _hub_request("/status")
    if not status:
        print(f"[sync-hub] 失败: {_HUB_LAST_ERROR or '无法获取 Hub 状态'}")
        return 1

    space_slug = status.get("space_slug") or status.get("space_id")
    team_slug = status.get("team_slug") or status.get("team_id")
    head_seq = int(status.get("head_seq") or 0)
    inv_epoch = int(status.get("invalidation_epoch") or 0)
    print(f"[sync-hub] 已连接 Hub · 空间: {space_slug} / 团队: {team_slug} | Release #{head_seq} | invalidation_epoch={inv_epoch}")

    if args.check_only:
        return 0
    if head_seq <= 0:
        print("[sync-hub] 当前空间尚无已发布 Release，无需同步快照。")
        return 0

    manifest = _hub_request(f"/releases/{head_seq}/manifest")
    if not manifest:
        print(f"[sync-hub] 拉取 Release #{head_seq} 清单失败: {_HUB_LAST_ERROR}")
        return 1

    raw_bytes, hdrs = _hub_request_raw(f"/releases/{head_seq}/files/quickref")
    if raw_bytes is None:
        print(f"[sync-hub] 拉取 QUICKREF.md 快照失败: {_HUB_LAST_ERROR}")
        return 1

    actual_sha = hashlib.sha256(raw_bytes).hexdigest()
    etag = (hdrs.get("ETag") or hdrs.get("etag") or "").strip('"')
    if etag and etag != actual_sha:
        print(f"[sync-hub] SHA-256 校验失败: expected={etag}, actual={actual_sha}")
        return 1

    if args.out:
        out_path = Path(args.out).resolve()
    elif args.overwrite_local:
        out_path = EVOLVED_DIR / "QUICKREF.md"
    elif args.op_dir:
        out_path = Path(args.op_dir).resolve() / "kb" / "HUB-QUICKREF.md"
    else:
        out_path = EVOLVED_DIR / "HUB-QUICKREF.md"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(raw_bytes)

    if args.op_dir:
        op_dir = Path(args.op_dir).resolve()
        dstore = _load_directions(op_dir)
        dstore["hub_binding"] = {
            "pinned_release": head_seq,
            "invalidation_epoch": inv_epoch,
            "last_sync": today_str(),
            "space_slug": space_slug,
            "quickref_sha256": actual_sha,
        }
        _save_directions(op_dir, dstore)

    sig_state = "Ed25519 已签名" if manifest.get("signature") else "未签名"
    entry_cnt = len(manifest.get("entries") or [])
    print(f"[sync-hub] 已同步 Release #{head_seq} ({entry_cnt} 条 · {sig_state} · sha256={actual_sha[:12]}...) -> {out_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Ascend Apex 自进化知识库管理引擎")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init-op", help="自动识别算子族并生成 Layer 2 单题自适应知识库")
    p_init.add_argument("--op-dir", required=True, help="赛题目录路径")
    p_init.add_argument("--op-name", default="", help="算子显示名称（默认取目录名）")
    p_init.add_argument("--problem-id", default="", help="CANNJudge problemId（默认自动探测）")
    p_init.add_argument("--archetype", default="auto", help="算子族（默认 auto 自动识别）")
    p_init.add_argument("--extra-modules", default="", help="附加扩展算子族（逗号分隔）")
    p_init.add_argument("--force", action="store_true", help="覆盖已存在文件")
    p_init.set_defaults(func=cmd_init_op)

    p_add = sub.add_parser("add-entry", help="向 Layer 1 增量写入新知识条目并更新 CHANGELOG")
    p_add.add_argument("--target", required=True, help="overrides | hardware-laws | judge-forensics | negative-blacklist | family:<slug>")
    p_add.add_argument("--title", required=True, help="条目标题")
    p_add.add_argument("--source", required=True, help="来源题号与轮次")
    p_add.add_argument("--conclusion", required=True, help="核心结论与生效动作")
    p_add.add_argument("--evidence", default="", help="msprof / 平台实测依据")
    p_add.add_argument("--boundary", default="", help="适用边界与避坑提醒")
    p_add.add_argument("--level", default="L1", choices=["L1", "L2"], help="证据等级")
    p_add.add_argument("--scope", default="conditional", choices=["hard-ban", "conditional"], help="写入 negative-blacklist 时标注硬禁区或条件警示")
    p_add.add_argument("--id", default="", help="可选手动指定 ID")
    p_add.set_defaults(func=cmd_add_entry)

    p_pro = sub.add_parser("promote", help="将条目从 [L1] 晋升为 [L2 跨题铁律]")
    p_pro.add_argument("--id", required=True, help="条目 ID（如 HW-001）")
    p_pro.add_argument("--source", required=True, help="新复现题号/来源")
    p_pro.set_defaults(func=cmd_promote)

    p_fam = sub.add_parser("add-family", help="自适应创建新的算子族分册与模板")
    p_fam.add_argument("--slug", required=True, help="英文短名，如 sparse-attention")
    p_fam.add_argument("--display-name", required=True, help="中文显示名")
    p_fam.add_argument("--keywords", required=True, help="逗号分隔的自动识别关键词")
    p_fam.add_argument("--example", default="", help="代表算子名")
    p_fam.set_defaults(func=cmd_add_family)

    p_exp = sub.add_parser("export-evolved", help="导出 Layer 1 知识增量包供队友合并")
    p_exp.add_argument("--output", required=True, help="输出 JSON 路径")
    p_exp.set_defaults(func=cmd_export_evolved)

    p_mrg = sub.add_parser("merge-evolved", help="合并队友导出的 Layer 1 知识增量包")
    p_mrg.add_argument("--input", required=True, help="输入 JSON 路径")
    p_mrg.set_defaults(func=cmd_merge_evolved)

    p_st = sub.add_parser("status", help="查看知识库统计状态")
    p_st.set_defaults(func=cmd_status)

    p_doc = sub.add_parser("doctor", help="校验知识库结构与索引完整性")
    p_doc.set_defaults(func=cmd_doctor)

    p_ban = sub.add_parser("render-banner", help="按统一输出协议渲染 2 行状态与进度条")
    p_ban.add_argument("--op-dir", default="", help="赛题目录（自动读取 KNOWLEDGE-BASE.md 状态头）")
    p_ban.add_argument("--op-name", default="", help="可选覆盖算子名")
    p_ban.add_argument("--phase", default="", help="可选覆盖阶段: up | mid | down | bottleneck")
    p_ban.add_argument("--step", type=int, default=1, help="当前步骤号")
    p_ban.add_argument("--total", type=int, default=0, help="总步数（0 则按阶段自动填 4/5）")
    p_ban.add_argument("--summary", required=True, help="已完成动作与下一步摘要")
    p_ban.set_defaults(func=cmd_render_banner)

    p_qd = sub.add_parser("query-dir", help="O(1) 方向状态查询、事前靶向拦偏与精准规则切片（支持 Hub 双模）")
    p_qd.add_argument("--op-dir", default="", help="赛题目录")
    p_qd.add_argument("--error", default="", help="按错误码反查（如 507035, 0x31, 561002）")
    p_qd.add_argument("--symptom", default="", help="按症状反查（如 l1i_cliff, link_order_l1i, narrow_2d_mte3, pingpong_race）")
    p_qd.add_argument("--ids", default="", help="按条目 ID 精确提取（逗号分隔，如 HW-019,HW-021）")
    p_qd.add_argument("--full", action="store_true", help="同时打印完整原文证据")
    p_qd.add_argument("--limit", type=int, default=8, help="最大返回规则条数")
    p_qd.add_argument("--use-hub", action="store_true", help="启用 Hub /invalidations 撤销防线与 /search 10 维检索")
    p_qd.add_argument("--params", default="", help="传给 Hub 的算子标量参数区间过滤（如 W_out=256,T=32 或 JSON 对象）")
    p_qd.add_argument("--query", default="", help="可选：覆盖传给 Hub /search 的检索关键词")
    p_qd.add_argument("--check-dir", default="", help="防线1：对指定方向做事前靶向拦偏校验")
    p_qd.add_argument("--gap-ratio", type=float, default=None, help="防线1：距 Top-50 或物理地板耗时倍率（>1.8 进入 LEAPFROG 跃迁轨禁微调）")
    p_qd.add_argument("--planned-action", default="", help="防线1：计划执行动作描述（用于检测与瓶颈/差距轨错配）")
    p_qd.add_argument("--dur-us", type=float, default=None, help="防线1：当前实测核时 (µs)")
    p_qd.add_argument("--floor-us", type=float, default=None, help="防线1：理论物理地板 (µs)")
    p_qd.set_defaults(func=cmd_query_dir)

    p_ud = sub.add_parser("update-dir", help="新增或更新单题 kb/directions.json 方向节点、偏航标记与二分边界")
    p_ud.add_argument("--op-dir", required=True, help="赛题目录")
    p_ud.add_argument("--dir-id", required=True, help="方向 ID（如 D-SCH-GENERAL）")
    p_ud.add_argument("--title", default="", help="方向标题")
    p_ud.add_argument("--layer", default="", help="优化层级: L0 | L1 | L2 | L3")
    p_ud.add_argument("--tiling-key", default="", help="关联 tilingKey")
    p_ud.add_argument("--status", default="", choices=["", "OPEN", "ACTIVE", "SATURATED", "PRUNED_LOW_WEIGHT", "BLOCKED", "DEAD_END", "NEEDS_REVIEW"], help="方向状态")
    p_ud.add_argument("--weight", default="", choices=["", "HIGH", "MED", "LOW_PROVEN", "UNKNOWN"], help="权重信号")
    p_ud.add_argument("--bottleneck", default="", help="主瓶颈类型: SCALAR | VEC | MTE2 | MTE3 | L1I | FLOOR | UNKNOWN")
    p_ud.add_argument("--headroom", type=float, default=None, help="距物理地板估算倍率（如 1.8）")
    p_ud.add_argument("--compile-cost", type=float, default=None, help="实验代价权重（默认 1.0）")
    p_ud.add_argument("--hypothesis", default="", help="当前优化假设")
    p_ud.add_argument("--expected", default="", help="预期验证信号")
    p_ud.add_argument("--based-on", default="", help="依赖的知识条目 ID（逗号分隔）")
    p_ud.add_argument("--drift-flag", default="", help="追加偏航/纠偏标记（逗号分隔）")
    p_ud.add_argument("--clear-drift", action="store_true", help="清除已有偏航标记")
    p_ud.add_argument("--correction", default="", help="追加一条方向纠正历史记录")
    p_ud.add_argument("--bound-key", default="", help="写入 tested_bounds 的参数键")
    p_ud.add_argument("--bound-json", default="", help="写入 tested_bounds 的 JSON 值")
    p_ud.add_argument("--gap-ratio", type=float, default=None, help="记录当前题距 Top-50 / 物理地板的耗时倍率")
    p_ud.set_defaults(func=cmd_update_dir)

    p_sh = sub.add_parser("sync-hub", help="校验 Hub Token 连接状态并拉取最新签名 Release 的 QUICKREF.md 快照")
    p_sh.add_argument("--op-dir", default="", help="可选：绑定并写入 <op-dir>/kb/HUB-QUICKREF.md 与 directions.json")
    p_sh.add_argument("--out", default="", help="可选：自定义输出文件路径")
    p_sh.add_argument("--overwrite-local", action="store_true", help="显式覆盖本地 knowledge-base/evolved/QUICKREF.md")
    p_sh.add_argument("--check-only", action="store_true", help="仅检测连接、空间与 Release 版本，不落盘文件")
    p_sh.set_defaults(func=cmd_sync_hub)
    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
