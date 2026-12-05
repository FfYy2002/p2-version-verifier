"""P2 第 5 节定义的 4 类对照基线实现。"""
from __future__ import annotations

import copy
from typing import Any, Dict, List

from verifier.linker import build_candidate_chains, evaluate_three_valued
from verifier.models import (
    ALL_ACTIONS,
    CONTRADICTED,
    DEFAULT_ACTION_COSTS,
    SUPPORTED,
    UNKNOWN,
    VerificationResult,
)
from verifier.prober import apply_action_result


def run_slsa_intoto_baseline(case: Dict[str, Any]) -> VerificationResult:
    """基线 1（强基线）：SLSA/in-toto 完整证明验证——要求来源证明完整且运行实例有不可变摘要。"""
    ev = case["evidence"]
    slsa = ev.get("slsa_provenance")
    test_commit = ev["test_commit"]
    instances = ev.get("runtime_instances", [])
    rollout = ev["rollout_target"]

    # 缺少来源证明或运行实例未提供不可变 digest 时无法独立完成证明验证
    if not slsa or not slsa.get("input_commit") or not slsa.get("output_digest"):
        verdict = UNKNOWN
    elif any(not (inst.get("observed_digest") or "").startswith("sha256:") for inst in instances):
        verdict = UNKNOWN
    else:
        proven_commit = slsa["input_commit"]
        proven_digest = slsa["output_digest"]
        matched = sum(
            1
            for inst in instances
            if inst["observed_digest"] == proven_digest and proven_commit == test_commit
        )
        mode = rollout.get("mode", "all")
        if mode == "single":
            ok = matched >= 1
        elif mode == "ratio":
            ok = (matched / max(1, len(instances))) >= float(rollout.get("min_ratio", 0.5))
        else:
            ok = matched == len(instances)
        verdict = SUPPORTED if ok else CONTRADICTED

    return VerificationResult(
        case_id=case["case_id"],
        method="SLSA/in-toto",
        initial_verdict=verdict,
        final_verdict=verdict,
        ground_truth=case["oracle"]["ground_truth"],
        extra_queries=0,
        total_cost=0.0,
    )


def run_direct_match_baseline(case: Dict[str, Any]) -> VerificationResult:
    """基线 2（弱基线）：Git SHA / digest 或表面标签直接匹配（易因可变标签漏报、缺证明误报）。"""
    ev = case["evidence"]
    deploy = ev.get("deploy_record")
    instances = ev.get("runtime_instances", [])
    test_commit = ev["test_commit"]
    slsa = ev.get("slsa_provenance")

    # 朴素启发式：若部署与实例都写着 latest 且看似成功，直接放行；若缺证明直接比 SHA 与 digest 不等则报错
    if deploy and deploy.get("ref") == "latest" and deploy.get("status") in ("applied", "in_progress", None):
        if all(inst.get("observed_ref") == "latest" and not inst.get("observed_digest") for inst in instances):
            verdict = SUPPORTED
        elif all(inst.get("observed_commit") == test_commit for inst in instances if inst.get("observed_commit")):
            verdict = SUPPORTED
        else:
            verdict = CONTRADICTED
    elif not slsa:
        # 缺证明时强行拿 test_commit 字符串和 digest 比对，必然不等 -> 误报冲突
        verdict = CONTRADICTED
    else:
        verdict = SUPPORTED if slsa.get("input_commit") == test_commit else CONTRADICTED

    return VerificationResult(
        case_id=case["case_id"],
        method="DirectMatch",
        initial_verdict=verdict,
        final_verdict=verdict,
        ground_truth=case["oracle"]["ground_truth"],
        extra_queries=0,
        total_cost=0.0,
    )


def run_fixed_order_baseline(
    case: Dict[str, Any], action_costs: Dict[str, float] | None = None
) -> VerificationResult:
    """基线 3：固定顺序查询（按 Git -> OCI -> Deploy -> Probe 固定顺序依次查询，定案即停）。"""
    costs = action_costs or DEFAULT_ACTION_COSTS
    evidence = copy.deepcopy(case["evidence"])
    env_truth = case["env_truth"]
    permissions = case.get("permissions", {a: True for a in ALL_ACTIONS})

    candidates = build_candidate_chains(evidence)
    initial_verdict = evaluate_three_valued(
        candidates, evidence["test_commit"], evidence["rollout_target"]
    )
    init_count = len(candidates)

    executed: List[str] = []
    total_cost = 0.0
    verdict = initial_verdict

    for action in ALL_ACTIONS:
        if verdict != UNKNOWN:
            break
        if not permissions.get(action, True):
            continue
        executed.append(action)
        total_cost += float(costs.get(action, 1.0))
        evidence = apply_action_result(evidence, action, env_truth)
        candidates = build_candidate_chains(evidence)
        verdict = evaluate_three_valued(
            candidates, evidence["test_commit"], evidence["rollout_target"]
        )

    return VerificationResult(
        case_id=case["case_id"],
        method="FixedOrderQuery",
        initial_verdict=initial_verdict,
        final_verdict=verdict,
        ground_truth=case["oracle"]["ground_truth"],
        actions_executed=executed,
        extra_queries=len(executed),
        total_cost=round(total_cost, 3),
        candidate_count_initial=init_count,
        candidate_count_final=len(candidates),
    )


def run_full_query_baseline(
    case: Dict[str, Any], action_costs: Dict[str, float] | None = None
) -> VerificationResult:
    """基线 4：全量查询（遇 UNKNOWN 时一次性调用全部可用只读接口，作为准确度与开销上限）。"""
    costs = action_costs or DEFAULT_ACTION_COSTS
    evidence = copy.deepcopy(case["evidence"])
    env_truth = case["env_truth"]
    permissions = case.get("permissions", {a: True for a in ALL_ACTIONS})

    candidates = build_candidate_chains(evidence)
    initial_verdict = evaluate_three_valued(
        candidates, evidence["test_commit"], evidence["rollout_target"]
    )
    init_count = len(candidates)

    executed: List[str] = []
    total_cost = 0.0
    verdict = initial_verdict

    if verdict == UNKNOWN:
        for action in ALL_ACTIONS:
            if not permissions.get(action, True):
                continue
            executed.append(action)
            total_cost += float(costs.get(action, 1.0))
            evidence = apply_action_result(evidence, action, env_truth)
        candidates = build_candidate_chains(evidence)
        verdict = evaluate_three_valued(
            candidates, evidence["test_commit"], evidence["rollout_target"]
        )

    return VerificationResult(
        case_id=case["case_id"],
        method="FullQuery",
        initial_verdict=initial_verdict,
        final_verdict=verdict,
        ground_truth=case["oracle"]["ground_truth"],
        actions_executed=executed,
        extra_queries=len(executed),
        total_cost=round(total_cost, 3),
        candidate_count_initial=init_count,
        candidate_count_final=len(candidates),
    )
