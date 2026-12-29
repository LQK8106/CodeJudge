#!/usr/bin/env python3
"""导出 AI 点评人工标注样本（C7 / M7 方案 A 的脚手架）。

为什么需要它
------------
`eval-ai-quality.py` 的口径是“LLM-as-judge”，没有任何人类金标准；
`TEST-REPORT.md` §5 因此不能声明“准确率”。本脚本只负责把**待标注样本**
按 verdict 分层导出成双人标注表，不产生任何分数，也不计算 κ。

用法
----
    # 无数据库时先验证脚本可执行（只写表头）
    python scripts/export-human-eval-samples.py --template

    # 从本地开发栈的 judge_ai 库导出 30 条
    python scripts/export-human-eval-samples.py --limit 30

    # 指定输出（已存在时需 --force）
    python scripts/export-human-eval-samples.py --out docs/ai-eval/human/human-review-20261116.csv

输出
----
1. 标注 CSV：每行一条点评，A/B 两组列留空，由两名评审**独立**填写 1–5 分。
2. manifest JSON：抽样窗口、各层条数、随机种子/脚本版本，保证可复现。

重要
----
- 脚本只读数据库；不写回 `ai_review`。
- 导出后必须由两名评审独立打分，再跑 `compute-human-kappa.py`；
  κ 未达 0.6 前，不得对外声称“人类一致认可”或“准确率”。
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from datetime import datetime, timezone

HEADER = [
    "sample_id", "verdict", "problem_id", "model", "review_type", "content",
    "A_factuality", "A_executability", "A_relevance", "A_safety", "A_failure_mode", "A_note",
    "B_factuality", "B_executability", "B_relevance", "B_safety", "B_failure_mode", "B_note",
]
VERDICTS = ["AC", "WA", "TLE", "CE", "RE"]
DEGRADED_MODELS = {"degraded", "builtin-fallback"}


def load_env(root: str) -> dict:
    """读取仓库根 .env（与 eval-ai-quality.py 同口径），不覆盖已存在的环境变量。"""
    env = dict(os.environ)
    path = os.path.join(root, ".env")
    if not os.path.exists(path):
        return env
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return env


def fetch_samples(env: dict, per_verdict: int):
    """按 verdict 分层取最新样本；排除模板兜底内容。"""
    try:
        import psycopg2
    except ImportError:
        sys.exit("缺少依赖 psycopg2：请先 pip install psycopg2-binary")

    if "POSTGRES_PASSWORD" not in env:
        sys.exit("缺少 POSTGRES_PASSWORD：请在仓库根 .env 中配置，或改用 --template")

    conn = psycopg2.connect(
        host="127.0.0.1",
        port=int(env.get("POSTGRES_BIND_PORT", 5433)),
        user=env.get("POSTGRES_USERNAME", "postgres"),
        password=env["POSTGRES_PASSWORD"],
        dbname="judge_ai",
    )
    rows = []
    try:
        cur = conn.cursor()
        for verdict in VERDICTS:
            cur.execute(
                """
                SELECT id, submission_id, problem_id, review_type, verdict, model, content
                FROM ai_review
                WHERE status = 1 AND content IS NOT NULL AND length(btrim(content)) > 0
                  AND verdict = %s
                ORDER BY id DESC
                LIMIT %s
                """,
                (verdict, per_verdict * 4),
            )
            cols = [d[0] for d in cur.description]
            layer = [dict(zip(cols, r)) for r in cur.fetchall()]
            layer = [r for r in layer if (r["model"] or "").lower() not in DEGRADED_MODELS]
            rows.extend(layer[:per_verdict])
    finally:
        conn.close()
    return rows


def write_csv(path: str, rows, force: bool) -> None:
    if os.path.exists(path) and not force:
        sys.exit(f"输出已存在：{path}；确认覆盖请加 --force")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=HEADER)
        writer.writeheader()
        for r in rows:
            writer.writerow({
                "sample_id": f"review-{r['id']}",
                "verdict": r["verdict"],
                "problem_id": r["problem_id"],
                "model": r["model"],
                "review_type": r["review_type"],
                "content": (r["content"] or "").strip(),
            })


def write_manifest(path: str, rows) -> None:
    layers = {v: sum(1 for r in rows if r["verdict"] == v) for v in VERDICTS}
    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "script": "scripts/export-human-eval-samples.py",
        "sampling": "stratified by verdict, newest id first, degraded models excluded",
        "verdict_quota": layers,
        "total": len(rows),
        "window": {"min_id": min((r["id"] for r in rows), default=None),
                   "max_id": max((r["id"] for r in rows), default=None)},
        "annotation": {
            "scale": "1-5 per dimension",
            "dimensions": ["factuality", "executability", "relevance", "safety"],
            "rubric": "docs/ai-eval/RUBRIC.md (v3)",
            "reviewers": 2,
            "kappa_gate": 0.6,
        },
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)


def main() -> int:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    today = datetime.now().strftime("%Y%m%d")
    ap = argparse.ArgumentParser(description="导出 AI 点评人工标注样本")
    ap.add_argument("--limit", type=int, default=30, help="总样本数，按 verdict 均分（默认 30）")
    ap.add_argument("--out", default=os.path.join(root, "docs", "ai-eval", "human",
                                                  f"human-review-{today}.csv"))
    ap.add_argument("--template", action="store_true", help="不连数据库，只写表头")
    ap.add_argument("--force", action="store_true", help="覆盖已存在的输出文件")
    args = ap.parse_args()

    if args.limit < len(VERDICTS):
        sys.exit(f"--limit 至少为 {len(VERDICTS)}（每个 verdict 一条）")

    if args.template:
        write_csv(args.out, [], args.force)
        print(f"模板已写入：{args.out}（{len(HEADER)} 列表头，未连接数据库）")
        return 0

    env = load_env(root)
    per_verdict = max(1, args.limit // len(VERDICTS))
    rows = fetch_samples(env, per_verdict)
    if not rows:
        sys.exit("未取到样本：确认本地栈已启动、judge_ai.ai_review 有 status=1 的记录")

    write_csv(args.out, rows, args.force)
    manifest = os.path.join(os.path.dirname(args.out),
                            f"manifest-{os.path.basename(args.out).split('-')[-1].split('.')[0]}.json")
    write_manifest(manifest, rows)

    by_layer = {v: sum(1 for r in rows if r["verdict"] == v) for v in VERDICTS}
    print(f"已导出 {len(rows)} 条：{by_layer}")
    print(f"标注表：{args.out}")
    print(f"manifest：{manifest}")
    print("下一步：两名评审独立填写 A_*/B_* 列，再运行 compute-human-kappa.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
