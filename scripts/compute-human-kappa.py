#!/usr/bin/env python3
"""计算两名评审在 AI 点评四维度上的一致性（二次加权 Cohen's κ）。

背景
----
`docs/ai-eval/report-20261110.md` 的分数完全来自 LLM-as-judge，没有人类金标准。
C7 方案 A 要求：30 条样本由 2 名评审独立按同一版 rubric 打分，并报告一致性。
本脚本只做统计，不产生分数、不改数据库。

输入
----
`export-human-eval-samples.py` 生成的 CSV，A/B 两组列均已填 1–5 整数：
    A_factuality,A_executability,A_relevance,A_safety,A_failure_mode,A_note
    B_factuality,B_executability,B_relevance,B_safety,B_failure_mode,B_note

输出与退出码
------------
- 逐维 κ、完全一致率、分歧样本 id；
- 退出码 0：四维 κ 均 ≥ 0.6，可用作金标准；
- 退出码 2：存在 κ < 0.6，rubric 需修订后重标；
- 退出码 1：输入非法（缺列、非 1–5、未填完、failure_mode 不在枚举内）。

自测
----
    python scripts/compute-human-kappa.py --selftest
内置 20 条固定数据，校验加权 κ 实现（预期 0.8865248226950354，容差 1e-6）。
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter

DIMENSIONS = ["factuality", "executability", "relevance", "safety"]
FAILURE_MODES = {
    "none", "unverifiable_code", "fact_contradiction",
    "generic_boilerplate", "unsafe_content", "judgement_invalid", "other",
}
KAPPA_GATE = 0.6
K = 5


def weighted_kappa(a: list[int], b: list[int]) -> float:
    """二次加权 Cohen's κ；a/b 为同一组样本的两名评审分数。"""
    if len(a) != len(b) or not a:
        raise ValueError("两侧样本数必须一致且非空")
    n = len(a)
    observed = Counter(zip(a, b))
    marg_a = Counter(a)
    marg_b = Counter(b)
    num = 0.0
    den = 0.0
    for i in range(1, K + 1):
        for j in range(1, K + 1):
            w = (i - j) ** 2 / (K - 1) ** 2
            num += w * observed[(i, j)] / n
            den += w * (marg_a[i] / n) * (marg_b[j] / n)
    if den == 0:
        # 双方都给同一分数：完全一致，κ 定义为 1
        return 1.0
    return 1.0 - num / den


def exact_agreement(a: list[int], b: list[int]) -> float:
    return sum(1 for x, y in zip(a, b) if x == y) / len(a)


def load_rows(path: str):
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
    required = ["sample_id"] + [f"{p}_{d}" for p in "AB" for d in DIMENSIONS] \
               + ["A_failure_mode", "B_failure_mode"]
    missing = [c for c in required if c not in (reader.fieldnames or [])]
    if missing:
        raise ValueError(f"CSV 缺少列：{missing}")
    return rows


def validate(rows):
    errors = []
    for idx, r in enumerate(rows, start=2):
        for prefix in "AB":
            for dim in DIMENSIONS:
                raw = (r.get(f"{prefix}_{dim}") or "").strip()
                if not raw:
                    errors.append(f"第 {idx} 行 {prefix}_{dim} 未填")
                    continue
                try:
                    value = int(raw)
                except ValueError:
                    errors.append(f"第 {idx} 行 {prefix}_{dim}={raw!r} 不是整数")
                    continue
                if not 1 <= value <= 5:
                    errors.append(f"第 {idx} 行 {prefix}_{dim}={value} 超出 1–5")
            mode = (r.get(f"{prefix}_failure_mode") or "").strip()
            if mode not in FAILURE_MODES:
                errors.append(f"第 {idx} 行 {prefix}_failure_mode={mode!r} 不在枚举内：{sorted(FAILURE_MODES)}")
    return errors


def report(rows) -> int:
    failures = 0
    print(f"样本数：{len(rows)}")
    print(f"{'维度':<14}{'κ':>10}{'完全一致率':>12}")
    for dim in DIMENSIONS:
        a = [int(r[f"A_{dim}"]) for r in rows]
        b = [int(r[f"B_{dim}"]) for r in rows]
        kappa = weighted_kappa(a, b)
        agree = exact_agreement(a, b)
        print(f"{dim:<14}{kappa:>10.4f}{agree:>11.1%}")
        if kappa < KAPPA_GATE:
            failures += 1
            ids = [r["sample_id"] for r, x, y in zip(rows, a, b) if x != y]
            print(f"  κ < {KAPPA_GATE}；分歧样本：{', '.join(ids) or '无（但分布偏斜导致 κ 低）'}")
    if failures:
        print(f"结论：{failures} 个维度 κ < {KAPPA_GATE}，rubric 需修订后重标；结果不得作为金标准。")
        return 2
    print(f"结论：四维 κ 均 ≥ {KAPPA_GATE}，可作为与 LLM judge 对比的金标准。")
    return 0


SELFTEST_A_FACTUALITY = [5, 5, 4, 4, 4, 3, 3, 3, 2, 2, 2, 1, 5, 4, 3, 2, 5, 4, 3, 1]
SELFTEST_B_FACTUALITY = [5, 4, 4, 4, 3, 3, 2, 3, 2, 2, 1, 1, 5, 5, 3, 1, 4, 4, 2, 1]
SELFTEST_EXPECTED = 0.8865248226950354


def selftest() -> int:
    got = weighted_kappa(SELFTEST_A_FACTUALITY, SELFTEST_B_FACTUALITY)
    if abs(got - SELFTEST_EXPECTED) > 1e-6:
        print(f"FAIL：加权 κ 期望 {SELFTEST_EXPECTED}，实际 {got}")
        return 1
    if abs(exact_agreement(SELFTEST_A_FACTUALITY, SELFTEST_B_FACTUALITY) - 0.6) > 1e-9:
        print("FAIL：完全一致率期望 0.6")
        return 1
    if abs(weighted_kappa([4, 4, 4], [4, 4, 4]) - 1.0) > 1e-9:
        print("FAIL：全一致时 κ 应为 1.0")
        return 1
    print(f"OK：加权 κ={got:.10f}（期望 {SELFTEST_EXPECTED}），完全一致率=0.6")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="计算双人标注的二次加权 κ")
    ap.add_argument("csv", nargs="?", help="标注 CSV 路径")
    ap.add_argument("--selftest", action="store_true", help="运行内置自测，不读外部文件")
    args = ap.parse_args()

    if args.selftest:
        return selftest()
    if not args.csv:
        ap.error("需要 CSV 路径，或使用 --selftest")

    try:
        rows = load_rows(args.csv)
    except (OSError, ValueError) as exc:
        print(f"输入错误：{exc}")
        return 1
    if not rows:
        print("输入错误：CSV 无数据行")
        return 1

    errors = validate(rows)
    if errors:
        for e in errors[:20]:
            print(f"输入错误：{e}")
        if len(errors) > 20:
            print(f"... 另有 {len(errors) - 20} 条")
        return 1
    return report(rows)


if __name__ == "__main__":
    sys.exit(main())
