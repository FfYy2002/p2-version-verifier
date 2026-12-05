"""4.2 面向明确对象歧义的少量只读核验与代价-收益权衡决策器。"""
from __future__ import annotations

import copy
from typing import Any, Dict, List, Tuple

from verifier.linker import build_candidate_chains, evaluate_three_valued
from verifier.models import (
    ALL_ACTIONS,
    DEFAULT_ACTION_COSTS,
    UNKNOWN,
    VerificationResult,
)


def apply_action_result(
    evidence: Dict[str, Any], action: str, env_truth: Dict[str, Any]
) -> Dict[str, Any]:
    """执行单个只读核验动作，并将环境返回的客观结果回填到证据束中。"""
    updated = copy.deepcopy(evidence)
    if action == "git_ls_remote":
        updated["remote_git_info"] = {
            "remote_commits": list(env_truth["remote_commits"])
        }
    elif action == "oci_registry_digest":
        updated["oci_registry_info"] = {
            "latest_digest": env_truth["registry_latest_digest"],
            "digest_to_commit": dict(env_truth["digest_to_commit"]),
        }
    elif action == "deploy_revision_query":
        updated["deploy_record"] = copy.deepcopy(env_truth["true_deploy_record"])
    elif action == "runtime_version_probe":
        for i, inst in enumerate(updated["runtime_instances"]):
            true_inst = env_truth["true_runtime_instances"][i]
            inst["observed_digest"] = true_inst["digest"]
            inst["observed_commit"] = true_inst["commit"]
    return updated


def _simulate_outcomes(
    evidence: Dict[str, Any], candidates: List[Dict[str, Any]], action: str
) -> List[Dict[str, Any]]:
    """根据当前候选集 H 模拟执行动作 action 后可能出现的几种不同观测证据状态。"""
    simulated_states: List[Dict[str, Any]] = []
    test_commit = evidence["test_commit"]
    known_commits = evidence["known_commits"]
    known_digests = evidence["known_digests"]

    if action == "runtime_version_probe":
        # 探针会直接锁定每个实例的 (digest, commit)，按当前候选集里可能出现的实例组合抽样模拟
        seen = set()
        for h in candidates:
            sig = tuple((x["digest"], x["commit"]) for x in h["instances"])
            if sig in seen:
                continue
            seen.add(sig)
            st = copy.deepcopy(evidence)
            for i, x in enumerate(h["instances"]):
                st["runtime_instances"][i]["observed_digest"] = x["digest"]
                st["runtime_instances"][i]["observed_commit"] = x["commit"]
            simulated_states.append(st)

    elif action == "oci_registry_digest":
        # 模拟镜像仓库返回各 digest 对应的源码 commit
        possible_maps = set()
        for h in candidates:
            mapping = tuple(sorted({(x["digest"], x["commit"]) for x in h["instances"]}))
            possible_maps.add(mapping)
        for m in possible_maps:
            st = copy.deepcopy(evidence)
            st["oci_registry_info"] = {
                "latest_digest": known_digests[-1],
                "digest_to_commit": dict(m),
            }
            simulated_states.append(st)

    elif action == "deploy_revision_query":
        # 模拟部署查询返回：明确 applied 到某个不可变 digest，或 not_applied，或 in_progress
        for d in known_digests:
            st = copy.deepcopy(evidence)
            st["deploy_record"] = {
                "ref": d,
                "resolved_digest": d,
                "status": "applied",
                "async_lag_possible": False,
                "partial_rollout_possible": False,
            }
            simulated_states.append(st)
        st_not = copy.deepcopy(evidence)
        st_not["deploy_record"] = {
            "ref": "latest",
            "resolved_digest": None,
            "status": "not_applied",
            "async_lag_possible": False,
            "partial_rollout_possible": False,
        }
        simulated_states.append(st_not)

    elif action == "git_ls_remote":
        # 模拟远程 Git 有 test_commit，或者缺少 test_commit（未推送）
        st_yes = copy.deepcopy(evidence)
        st_yes["remote_git_info"] = {"remote_commits": list(known_commits)}
        st_no = copy.deepcopy(evidence)
        st_no["remote_git_info"] = {
            "remote_commits": [c for c in known_commits if c != test_commit]
        }
        simulated_states.extend([st_yes, st_no])

    return simulated_states


def select_best_action(
    evidence: Dict[str, Any],
    candidates: List[Dict[str, Any]],
    available_actions: List[str],
    action_costs: Dict[str, float],
) -> Tuple[str | None, float]:
    """核心决策公式：a* = argmax_{a in A_avail} Gain(a) / Cost(a)。"""
    test_commit = evidence["test_commit"]
    rollout_target = evidence["rollout_target"]
    n_init = max(1, len(candidates))

    best_action: str | None = None
    best_score = -1.0

    for action in available_actions:
        sim_states = _simulate_outcomes(evidence, candidates, action)
        if not sim_states:
            continue
        gains: List[float] = []
        for st in sim_states:
            h_sub = build_candidate_chains(st)
            v_sub = evaluate_three_valued(h_sub, test_commit, rollout_target)
            is_resolved = 1.0 if v_sub != UNKNOWN else 0.0
            shrink_ratio = max(0.0, 1.0 - (len(h_sub) / n_init))
            gains.append(is_resolved + 0.5 * shrink_ratio)

        expected_gain = sum(gains) / len(gains)
        cost = max(0.01, float(action_costs.get(action, 1.0)))
        score = expected_gain / cost
        if score > best_score:
            best_score = score
            best_action = action

    return best_action, best_score


def run_selective_verifier(
    case: Dict[str, Any], action_costs: Dict[str, float] | None = None
) -> VerificationResult:
    """运行两阶段闭环核验：先静态三值判定，若为 UNKNOWN 则按需择优执行只读核验并早停。"""
    costs = action_costs or DEFAULT_ACTION_COSTS
    evidence = copy.deepcopy(case["evidence"])
    env_truth = case["env_truth"]
    permissions = case.get("permissions", {a: True for a in ALL_ACTIONS})

    # 阶段一：静态对象关联与初始三值判定
    candidates = build_candidate_chains(evidence)
    initial_verdict = evaluate_three_valued(
        candidates, evidence["test_commit"], evidence["rollout_target"]
    )
    init_count = len(candidates)

    executed: List[str] = []
    total_cost = 0.0
    verdict = initial_verdict

    # 阶段二：仅在 UNKNOWN 且存在可用只读动作时按需核验、早停
    remaining = [a for a in ALL_ACTIONS if permissions.get(a, True)]
    while verdict == UNKNOWN and remaining:
        best_action, best_score = select_best_action(evidence, candidates, remaining, costs)
        if best_action is None or best_score <= 0.0:
            break
        remaining.remove(best_action)
        executed.append(best_action)
        total_cost += float(costs.get(best_action, 1.0))

        evidence = apply_action_result(evidence, best_action, env_truth)
        candidates = build_candidate_chains(evidence)
        verdict = evaluate_three_valued(
            candidates, evidence["test_commit"], evidence["rollout_target"]
        )

    return VerificationResult(
        case_id=case["case_id"],
        method="SelectiveReadOnly(Ours)",
        initial_verdict=initial_verdict,
        final_verdict=verdict,
        ground_truth=case["oracle"]["ground_truth"],
        actions_executed=executed,
        extra_queries=len(executed),
        total_cost=round(total_cost, 3),
        candidate_count_initial=init_count,
        candidate_count_final=len(candidates),
    )
