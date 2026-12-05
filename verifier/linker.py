"""4.1 部分证据下的对象关联与三值逻辑判定引擎。"""
from __future__ import annotations

import itertools
from typing import Any, Dict, List, Tuple

from verifier.models import CONTRADICTED, SUPPORTED, UNKNOWN


def _is_immutable_digest(ref: str | None) -> bool:
    return bool(ref and isinstance(ref, str) and ref.startswith("sha256:"))


def build_candidate_chains(evidence: Dict[str, Any]) -> List[Dict[str, Any]]:
    """根据当前部分证据、时间戳与不可变/可变引用规则，生成所有相容候选交付链集合 H。"""
    known_commits: List[str] = evidence["known_commits"]
    known_digests: List[str] = evidence["known_digests"]
    commit_ts: Dict[str, int] = evidence.get("commit_timestamps", {})
    digest_ts: Dict[str, int] = evidence.get("digest_timestamps", {})
    build_ts: int = evidence.get("build_timestamp", 100)

    # 1. 外部硬证据：SLSA 来源证明与 OCI 元数据（若已获取）
    slsa = evidence.get("slsa_provenance")
    oci_meta = evidence.get("oci_registry_info")  # dict: {"latest_digest": ..., "digest_to_commit": {...}}
    remote_git = evidence.get("remote_git_info")  # dict: {"remote_commits": [...]}
    deploy = evidence.get("deploy_record")
    instances = evidence.get("runtime_instances", [])

    # 确定合法的 digest -> commit 映射候选
    digest_commit_options: Dict[str, List[str]] = {}
    for d in known_digests:
        d_time = digest_ts.get(d, build_ts)
        # 只能由不晚于镜像构建时间的 commit 产出
        valid_commits = [c for c in known_commits if commit_ts.get(c, 0) <= d_time]
        if not valid_commits:
            valid_commits = list(known_commits)

        # 若 SLSA 证明指明了该镜像的精确来源
        if slsa and slsa.get("output_digest") == d and slsa.get("input_commit"):
            valid_commits = [slsa["input_commit"]]

        # 若 OCI 仓库元数据已查询到该镜像对应的源码 commit
        if oci_meta and d in oci_meta.get("digest_to_commit", {}):
            c_oci = oci_meta["digest_to_commit"][d]
            valid_commits = [c_oci] if c_oci in valid_commits else [c_oci]

        # 若远程 Git 已确认某些 commit 从未推送到远程，CI 构建不可能用到未推送的 commit
        if remote_git is not None:
            pushed = set(remote_git.get("remote_commits", []))
            filtered = [c for c in valid_commits if c in pushed]
            if filtered:
                valid_commits = filtered

        digest_commit_options[d] = valid_commits

    # 2. 确定每个运行实例可能的实际加载镜像 digest（及其对应的源码 commit）
    instance_options: List[List[Tuple[str, str]]] = []
    for inst in instances:
        obs_digest = inst.get("observed_digest")
        obs_commit = inst.get("observed_commit")

        if _is_immutable_digest(obs_digest):
            # 运行探针已给出不可变镜像 digest
            d_cands = [obs_digest]
        elif (
            deploy
            and deploy.get("status") == "applied"
            and _is_immutable_digest(deploy.get("resolved_digest"))
            and not deploy.get("async_lag_possible", False)
            and not deploy.get("partial_rollout_possible", False)
        ):
            # 明确已完成全量部署且指向不可变摘要
            d_cands = [deploy["resolved_digest"]]
        elif (
            deploy
            and deploy.get("status") == "not_applied"
            and _is_immutable_digest(evidence.get("previous_digest"))
        ):
            # 明确未部署新镜像，线上仍停留在旧版本
            d_cands = [evidence["previous_digest"]]
        else:
            # 遇到 latest 可变标签、缺少部署日志、异步滞后或部分更新，保留所有已知镜像为候选
            d_cands = list(known_digests)

        pairs: List[Tuple[str, str]] = []
        for d in d_cands:
            if obs_commit:
                pairs.append((d, obs_commit))
            else:
                for c in digest_commit_options.get(d, known_commits):
                    pairs.append((d, c))
        instance_options.append(pairs)

    # 3. 组合生成候选交付链集合 H
    candidates: List[Dict[str, Any]] = []
    for combo in itertools.product(*instance_options):
        # 同一份不可变镜像 digest 在同一条候选链里必须对应同一个源码 commit
        digest_map: Dict[str, str] = {}
        consistent = True
        for d, c in combo:
            if d in digest_map and digest_map[d] != c:
                consistent = False
                break
            digest_map[d] = c
        if not consistent:
            continue

        candidates.append(
            {
                "instances": [
                    {"id": instances[i]["id"], "digest": combo[i][0], "commit": combo[i][1]}
                    for i in range(len(instances))
                ]
            }
        )
    return candidates


def satisfies_rollout_target(
    candidate: Dict[str, Any], test_commit: str, rollout_target: Dict[str, Any]
) -> bool:
    """检查单条候选交付链是否满足待核查等式（兼容单实例/指定比例/全实例灰度目标）。"""
    insts = candidate["instances"]
    if not insts:
        return False
    matched = sum(1 for item in insts if item["commit"] == test_commit)
    mode = rollout_target.get("mode", "all")
    if mode == "single":
        return matched >= 1
    if mode == "ratio":
        min_ratio = float(rollout_target.get("min_ratio", 0.5))
        return (matched / len(insts)) >= min_ratio
    # 默认 all：所有实例都必须运行已测试版本
    return matched == len(insts)


def evaluate_three_valued(
    candidates: List[Dict[str, Any]], test_commit: str, rollout_target: Dict[str, Any]
) -> str:
    """全称一致性三值判定：全满足->SUPPORTED，全否定->CONTRADICTED，并存->UNKNOWN。"""
    if not candidates:
        return UNKNOWN
    results = [satisfies_rollout_target(h, test_commit, rollout_target) for h in candidates]
    if all(results):
        return SUPPORTED
    if not any(results):
        return CONTRADICTED
    return UNKNOWN
