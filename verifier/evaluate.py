"""运行 4 类基线与本方案对比实验，输出 6 项指标表、边界分析及可视化图表。"""
from __future__ import annotations

import csv
import json
import pathlib
from typing import Any, Dict, List

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from verifier.baselines import (
    run_direct_match_baseline,
    run_fixed_order_baseline,
    run_full_query_baseline,
    run_slsa_intoto_baseline,
)
from verifier.dataset_generator import generate_dataset
from verifier.models import DEFAULT_ACTION_COSTS, UNKNOWN, VerificationResult
from verifier.prober import run_selective_verifier


def compute_metrics(results: List[VerificationResult]) -> Dict[str, Any]:
    """计算 P2 第 5 节规定的 6 项核心评价指标。"""
    n = len(results)
    # 1. 三值判定准确性：判对真值，或在无法消歧时未错误断言（这里统计严格命中真值率）
    exact_correct = sum(1 for r in results if r.final_verdict == r.ground_truth)
    # 2. 错误断言率（最关键安全指标：断言了确定结论但与真值相反）
    false_assertions = sum(
        1 for r in results if r.final_verdict != UNKNOWN and r.final_verdict != r.ground_truth
    )
    # 3. 未知比例
    unknown_count = sum(1 for r in results if r.final_verdict == UNKNOWN)
    # 4. 消歧率（初始为 UNKNOWN 且经过核验后变成正确确定结论的比例）
    init_unknown = [r for r in results if r.initial_verdict == UNKNOWN]
    resolved_correct = sum(
        1 for r in init_unknown if r.final_verdict == r.ground_truth
    )
    disambig_rate = (resolved_correct / len(init_unknown)) if init_unknown else 0.0
    # 5. 平均额外查询次数
    avg_queries = sum(r.extra_queries for r in results) / n
    # 6. 平均总开销
    avg_cost = sum(r.total_cost for r in results) / n

    return {
        "method": results[0].method,
        "cases": n,
        "accuracy_pct": round(100.0 * exact_correct / n, 1),
        "false_assertion_pct": round(100.0 * false_assertions / n, 1),
        "unknown_pct": round(100.0 * unknown_count / n, 1),
        "disambiguation_pct": round(100.0 * disambig_rate, 1),
        "avg_extra_queries": round(avg_queries, 2),
        "avg_total_cost": round(avg_cost, 2),
    }


def plot_results(summary_rows: List[Dict[str, Any]], out_png: pathlib.Path) -> None:
    """绘制高质量对比柱状图（准确率/错误断言率 vs 查询开销）。"""
    plt.rcParams["font.sans-serif"] = ["Noto Sans CJK SC", "DejaVu Sans", "Arial"]
    plt.rcParams["axes.unicode_minus"] = False

    methods = [r["method"] for r in summary_rows]
    acc = [r["accuracy_pct"] for r in summary_rows]
    far = [r["false_assertion_pct"] for r in summary_rows]
    cost = [r["avg_total_cost"] for r in summary_rows]
    queries = [r["avg_extra_queries"] for r in summary_rows]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.5, 4.4), dpi=200)
    x = range(len(methods))
    w = 0.36

    # 左图：三值判定准确率 vs 错误断言率
    b1 = ax1.bar([i - w / 2 for i in x], acc, width=w, color="#2B5B84", label="Accuracy (%)")
    b2 = ax1.bar([i + w / 2 for i in x], far, width=w, color="#D9534F", label="False Assertion Rate (%)")
    ax1.set_title("Verdict Accuracy vs. False Assertion Rate", fontsize=12, pad=10)
    ax1.set_xticks(list(x))
    ax1.set_xticklabels(methods, rotation=18, ha="right", fontsize=9.5)
    ax1.set_ylim(0, 112)
    ax1.set_ylabel("Percentage (%)")
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)
    ax1.legend(frameon=False, loc="upper left", fontsize=9.5)
    for bar in b1:
        ax1.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 2, f"{bar.get_height():.1f}%", ha="center", fontsize=8.5)
    for bar in b2:
        ax1.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 2, f"{bar.get_height():.1f}%", ha="center", fontsize=8.5)

    # 右图：平均额外查询次数 vs 平均总开销
    b3 = ax2.bar([i - w / 2 for i in x], queries, width=w, color="#5C8AB5", label="Avg Extra Queries")
    b4 = ax2.bar([i + w / 2 for i in x], cost, width=w, color="#C68B2C", label="Avg Total Cost")
    ax2.set_title("Read-Only Verification Cost Comparison", fontsize=12, pad=10)
    ax2.set_xticks(list(x))
    ax2.set_xticklabels(methods, rotation=18, ha="right", fontsize=9.5)
    ax2.set_ylim(0, max(max(cost), max(queries), 1.0) * 1.25)
    ax2.set_ylabel("Count / Weighted Cost")
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)
    ax2.legend(frameon=False, loc="upper left", fontsize=9.5)
    for bar in b3:
        ax2.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.12, f"{bar.get_height():.2f}", ha="center", fontsize=8.5)
    for bar in b4:
        ax2.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.12, f"{bar.get_height():.2f}", ha="center", fontsize=8.5)

    plt.tight_layout()
    out_png.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(out_png, dpi=200, bbox_inches="tight")
    plt.close(fig)


def run_all_experiments(root: pathlib.Path, dataset_path: pathlib.Path | None = None) -> List[Dict[str, Any]]:
    if dataset_path and dataset_path.is_file():
        dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
        print(f"Loaded {len(dataset)} cases from {dataset_path}")
    else:
        dataset = generate_dataset(root / "data")
    results_dir = root / "results"
    results_dir.mkdir(parents=True, exist_ok=True)

    runners = [
        run_slsa_intoto_baseline,
        run_direct_match_baseline,
        lambda c: run_fixed_order_baseline(c, DEFAULT_ACTION_COSTS),
        lambda c: run_full_query_baseline(c, DEFAULT_ACTION_COSTS),
        lambda c: run_selective_verifier(c, DEFAULT_ACTION_COSTS),
    ]

    summary_rows: List[Dict[str, Any]] = []
    all_detailed: Dict[str, List[Dict[str, Any]]] = {}

    for runner in runners:
        res_list = [runner(case) for case in dataset]
        metrics = compute_metrics(res_list)
        summary_rows.append(metrics)
        all_detailed[metrics["method"]] = [r.__dict__ for r in res_list]

    # 额外边界分析：当环境中所有只读查询成本均极低（如 0.1）时，比较全量与选择性策略的绝对开销差
    low_costs = {k: 0.1 for k in DEFAULT_ACTION_COSTS}
    low_full = compute_metrics([run_full_query_baseline(c, low_costs) for c in dataset])
    low_ours = compute_metrics([run_selective_verifier(c, low_costs) for c in dataset])

    csv_path = results_dir / "metrics_summary.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(summary_rows[0].keys()))
        writer.writeheader()
        writer.writerows(summary_rows)

    (results_dir / "detailed_results.json").write_text(
        json.dumps(
            {
                "standard_cost_summary": summary_rows,
                "low_cost_boundary_analysis": {
                    "note": "若目标环境各只读查询成本均极低(0.1)，全量查询与选择性核验绝对开销差距极小，此时简单策略已足够。",
                    "full_query_low_cost": low_full,
                    "selective_low_cost": low_ours,
                },
                "detailed": all_detailed,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    plot_results(summary_rows, results_dir / "experiment_comparison.png")

    print("\n=== 实验对比结果汇总（56 组受控场景与缺失记录测试样本） ===")
    header = f"{'Method':<24} | {'Acc%':>6} | {'False%':>6} | {'Unk%':>6} | {'Disamb%':>7} | {'Queries':>7} | {'Cost':>6}"
    print(header)
    print("-" * len(header))
    for r in summary_rows:
        print(
            f"{r['method']:<24} | {r['accuracy_pct']:>6.1f} | {r['false_assertion_pct']:>6.1f} | "
            f"{r['unknown_pct']:>6.1f} | {r['disambiguation_pct']:>7.1f} | "
            f"{r['avg_extra_queries']:>7.2f} | {r['avg_total_cost']:>6.2f}"
        )
    print(
        f"\n[适用边界检验] 低成本环境(单次0.1): FullQuery平均开销={low_full['avg_total_cost']} vs "
        f"Ours={low_ours['avg_total_cost']}（差值极小时如实界定简单策略即可）"
    )
    return summary_rows


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="运行 P2 对比实验与 6 项指标评估")
    parser.add_argument("--dataset", default="", help="指定数据集 JSON（如 data/real_dataset.json）；留空则自动生成仿真集")
    args = parser.parse_args()
    root_dir = pathlib.Path(__file__).resolve().parent.parent
    ds_path = pathlib.Path(args.dataset) if args.dataset else None
    run_all_experiments(root_dir, ds_path)
