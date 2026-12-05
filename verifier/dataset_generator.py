"""构造 P2 第 5 节的 6 类交付情形母本，并控制性删除部分过程记录生成残缺证据数据集。"""
from __future__ import annotations

import copy
import json
import pathlib
from typing import Any, Dict, List

from verifier.models import ALL_ACTIONS, CONTRADICTED, SUPPORTED


def _base_scenarios() -> List[Dict[str, Any]]:
    """6 类明确情形母本（含灰度发布单实例与全实例目标区分），附带独立 Oracle。"""
    commit_old, commit_new = "commit_B_old", "commit_A_new"
    digest_old, digest_new = "sha256:digest_Y_old", "sha256:digest_X_new"

    common_meta = {
        "known_commits": [commit_old, commit_new],
        "known_digests": [digest_old, digest_new],
        "commit_timestamps": {commit_old: 90, commit_new: 100},
        "digest_timestamps": {digest_old: 92, digest_new: 102},
        "build_timestamp": 102,
        "previous_digest": digest_old,
    }

    scenarios = [
        # 1. 正常交付
        {
            "scenario": "normal_delivery",
            "oracle": {"ground_truth": SUPPORTED, "note": "测新代码A，构建X并全量上线X"},
            "evidence": {
                **common_meta,
                "test_commit": commit_new,
                "slsa_provenance": {"input_commit": commit_new, "output_digest": digest_new, "timestamp": 102},
                "deploy_record": {
                    "ref": "latest",
                    "resolved_digest": digest_new,
                    "status": "applied",
                    "async_lag_possible": False,
                    "partial_rollout_possible": False,
                },
                "runtime_instances": [
                    {"id": "inst-1", "observed_ref": "latest", "observed_digest": digest_new, "observed_commit": None},
                    {"id": "inst-2", "observed_ref": "latest", "observed_digest": digest_new, "observed_commit": None},
                ],
                "rollout_target": {"mode": "all"},
            },
            "env_truth": {
                "remote_commits": [commit_old, commit_new],
                "registry_latest_digest": digest_new,
                "digest_to_commit": {digest_old: commit_old, digest_new: commit_new},
                "true_deploy_record": {
                    "ref": digest_new, "resolved_digest": digest_new, "status": "applied",
                    "async_lag_possible": False, "partial_rollout_possible": False,
                },
                "true_runtime_instances": [
                    {"id": "inst-1", "digest": digest_new, "commit": commit_new},
                    {"id": "inst-2", "digest": digest_new, "commit": commit_new},
                ],
            },
        },
        # 2. 旧版本测试（测试发生在旧代码B，但线上部署的是新包X）
        {
            "scenario": "stale_version_tested",
            "oracle": {"ground_truth": CONTRADICTED, "note": "测试在旧代码B，线上运行新代码A"},
            "evidence": {
                **common_meta,
                "test_commit": commit_old,
                "slsa_provenance": {"input_commit": commit_new, "output_digest": digest_new, "timestamp": 102},
                "deploy_record": {
                    "ref": "latest",
                    "resolved_digest": digest_new,
                    "status": "applied",
                    "async_lag_possible": False,
                    "partial_rollout_possible": False,
                },
                "runtime_instances": [
                    {"id": "inst-1", "observed_ref": "latest", "observed_digest": digest_new, "observed_commit": None},
                    {"id": "inst-2", "observed_ref": "latest", "observed_digest": digest_new, "observed_commit": None},
                ],
                "rollout_target": {"mode": "all"},
            },
            "env_truth": {
                "remote_commits": [commit_old, commit_new],
                "registry_latest_digest": digest_new,
                "digest_to_commit": {digest_old: commit_old, digest_new: commit_new},
                "true_deploy_record": {
                    "ref": digest_new, "resolved_digest": digest_new, "status": "applied",
                    "async_lag_possible": False, "partial_rollout_possible": False,
                },
                "true_runtime_instances": [
                    {"id": "inst-1", "digest": digest_new, "commit": commit_new},
                    {"id": "inst-2", "digest": digest_new, "commit": commit_new},
                ],
            },
        },
        # 3. 新镜像未部署（对应 #69112 风格：测了A并打出X，但线上仍运行旧包Y）
        {
            "scenario": "new_image_undeployed",
            "oracle": {"ground_truth": CONTRADICTED, "note": "新镜像X未部署，线上仍运行旧镜像Y"},
            "evidence": {
                **common_meta,
                "test_commit": commit_new,
                "slsa_provenance": {"input_commit": commit_new, "output_digest": digest_new, "timestamp": 102},
                "deploy_record": {
                    "ref": "latest",
                    "resolved_digest": None,
                    "status": "not_applied",
                    "async_lag_possible": False,
                    "partial_rollout_possible": False,
                },
                "runtime_instances": [
                    {"id": "inst-1", "observed_ref": "latest", "observed_digest": digest_old, "observed_commit": None},
                    {"id": "inst-2", "observed_ref": "latest", "observed_digest": digest_old, "observed_commit": None},
                ],
                "rollout_target": {"mode": "all"},
            },
            "env_truth": {
                "remote_commits": [commit_old],  # 新提交甚至未推送或未部署
                "registry_latest_digest": digest_old,
                "digest_to_commit": {digest_old: commit_old, digest_new: commit_new},
                "true_deploy_record": {
                    "ref": "latest", "resolved_digest": None, "status": "not_applied",
                    "async_lag_possible": False, "partial_rollout_possible": False,
                },
                "true_runtime_instances": [
                    {"id": "inst-1", "digest": digest_old, "commit": commit_old},
                    {"id": "inst-2", "digest": digest_old, "commit": commit_old},
                ],
            },
        },
        # 4. 标签重定向（latest 标签被指向旧包Y）
        {
            "scenario": "tag_redirected",
            "oracle": {"ground_truth": CONTRADICTED, "note": "latest 被重定向回旧包Y"},
            "evidence": {
                **common_meta,
                "test_commit": commit_new,
                "slsa_provenance": {"input_commit": commit_new, "output_digest": digest_new, "timestamp": 102},
                "deploy_record": {
                    "ref": "latest",
                    "resolved_digest": None,
                    "status": "applied",
                    "async_lag_possible": True,
                    "partial_rollout_possible": False,
                },
                "runtime_instances": [
                    {"id": "inst-1", "observed_ref": "latest", "observed_digest": digest_old, "observed_commit": None},
                    {"id": "inst-2", "observed_ref": "latest", "observed_digest": digest_old, "observed_commit": None},
                ],
                "rollout_target": {"mode": "all"},
            },
            "env_truth": {
                "remote_commits": [commit_old, commit_new],
                "registry_latest_digest": digest_old,
                "digest_to_commit": {digest_old: commit_old, digest_new: commit_new},
                "true_deploy_record": {
                    "ref": digest_old, "resolved_digest": digest_old, "status": "applied",
                    "async_lag_possible": False, "partial_rollout_possible": False,
                },
                "true_runtime_instances": [
                    {"id": "inst-1", "digest": digest_old, "commit": commit_old},
                    {"id": "inst-2", "digest": digest_old, "commit": commit_old},
                ],
            },
        },
        # 5. 异步部署滞后（部署记录显示正在推进，但线上实例尚未切换完毕）
        {
            "scenario": "async_deploy_lag",
            "oracle": {"ground_truth": CONTRADICTED, "note": "异步部署滞后，实例仍在运行旧包Y"},
            "evidence": {
                **common_meta,
                "test_commit": commit_new,
                "slsa_provenance": {"input_commit": commit_new, "output_digest": digest_new, "timestamp": 102},
                "deploy_record": {
                    "ref": "latest",
                    "resolved_digest": None,
                    "status": "in_progress",
                    "async_lag_possible": True,
                    "partial_rollout_possible": True,
                },
                "runtime_instances": [
                    {"id": "inst-1", "observed_ref": "latest", "observed_digest": digest_old, "observed_commit": None},
                    {"id": "inst-2", "observed_ref": "latest", "observed_digest": digest_old, "observed_commit": None},
                ],
                "rollout_target": {"mode": "all"},
            },
            "env_truth": {
                "remote_commits": [commit_old, commit_new],
                "registry_latest_digest": digest_new,
                "digest_to_commit": {digest_old: commit_old, digest_new: commit_new},
                "true_deploy_record": {
                    "ref": "latest", "resolved_digest": None, "status": "in_progress",
                    "async_lag_possible": True, "partial_rollout_possible": True,
                },
                "true_runtime_instances": [
                    {"id": "inst-1", "digest": digest_old, "commit": commit_old},
                    {"id": "inst-2", "digest": digest_old, "commit": commit_old},
                ],
            },
        },
        # 6A. 部分实例更新（全实例目标 -> 冲突）
        {
            "scenario": "partial_instance_update_all",
            "oracle": {"ground_truth": CONTRADICTED, "note": "仅1/2实例更新，未满足全实例目标"},
            "evidence": {
                **common_meta,
                "test_commit": commit_new,
                "slsa_provenance": {"input_commit": commit_new, "output_digest": digest_new, "timestamp": 102},
                "deploy_record": {
                    "ref": "latest",
                    "resolved_digest": None,
                    "status": "in_progress",
                    "async_lag_possible": True,
                    "partial_rollout_possible": True,
                },
                "runtime_instances": [
                    {"id": "inst-1", "observed_ref": "latest", "observed_digest": digest_new, "observed_commit": None},
                    {"id": "inst-2", "observed_ref": "latest", "observed_digest": digest_old, "observed_commit": None},
                ],
                "rollout_target": {"mode": "all"},
            },
            "env_truth": {
                "remote_commits": [commit_old, commit_new],
                "registry_latest_digest": digest_new,
                "digest_to_commit": {digest_old: commit_old, digest_new: commit_new},
                "true_deploy_record": {
                    "ref": "latest", "resolved_digest": None, "status": "in_progress",
                    "async_lag_possible": True, "partial_rollout_possible": True,
                },
                "true_runtime_instances": [
                    {"id": "inst-1", "digest": digest_new, "commit": commit_new},
                    {"id": "inst-2", "digest": digest_old, "commit": commit_old},
                ],
            },
        },
        # 6B. 部分实例更新（合法灰度：单实例/50%比例目标 -> 一致）
        {
            "scenario": "partial_instance_update_canary",
            "oracle": {"ground_truth": SUPPORTED, "note": "合法灰度发布，1/2实例已满足单实例与50%目标"},
            "evidence": {
                **common_meta,
                "test_commit": commit_new,
                "slsa_provenance": {"input_commit": commit_new, "output_digest": digest_new, "timestamp": 102},
                "deploy_record": {
                    "ref": "latest",
                    "resolved_digest": None,
                    "status": "in_progress",
                    "async_lag_possible": True,
                    "partial_rollout_possible": True,
                },
                "runtime_instances": [
                    {"id": "inst-1", "observed_ref": "latest", "observed_digest": digest_new, "observed_commit": None},
                    {"id": "inst-2", "observed_ref": "latest", "observed_digest": digest_old, "observed_commit": None},
                ],
                "rollout_target": {"mode": "ratio", "min_ratio": 0.5},
            },
            "env_truth": {
                "remote_commits": [commit_old, commit_new],
                "registry_latest_digest": digest_new,
                "digest_to_commit": {digest_old: commit_old, digest_new: commit_new},
                "true_deploy_record": {
                    "ref": "latest", "resolved_digest": None, "status": "in_progress",
                    "async_lag_possible": True, "partial_rollout_possible": True,
                },
                "true_runtime_instances": [
                    {"id": "inst-1", "digest": digest_new, "commit": commit_new},
                    {"id": "inst-2", "digest": digest_old, "commit": commit_old},
                ],
            },
        },
    ]
    return scenarios


def generate_dataset(output_dir: pathlib.Path) -> List[Dict[str, Any]]:
    """对每类情形控制性删除部分记录并配置不同权限，批量生成完整测试数据集。"""
    base_list = _base_scenarios()
    dataset: List[Dict[str, Any]] = []

    # 8 种受控记录缺失 / 权限受限组合（绝不修改真实部署状态 env_truth 与 oracle）
    perturbation_specs = [
        ("full_evidence", [], {}),
        ("drop_slsa", ["slsa"], {}),
        ("drop_probe", ["probe"], {}),
        ("drop_deploy", ["deploy"], {}),
        ("drop_slsa_and_probe", ["slsa", "probe"], {}),
        ("drop_slsa_and_deploy", ["slsa", "deploy"], {}),
        ("drop_probe_and_deploy_no_oci", ["probe", "deploy"], {"oci_registry_digest": False}),
        ("drop_all_restricted_no_probe", ["slsa", "probe", "deploy"], {"runtime_version_probe": False, "oci_registry_digest": False}),
    ]

    for base in base_list:
        for pert_name, drops, perm_override in perturbation_specs:
            item = copy.deepcopy(base)
            item["case_id"] = f"{base['scenario']}__{pert_name}"
            item["perturbation"] = pert_name
            ev = item["evidence"]

            if "slsa" in drops:
                ev["slsa_provenance"] = None
            if "deploy" in drops:
                ev["deploy_record"] = None
            if "probe" in drops:
                for inst in ev["runtime_instances"]:
                    inst["observed_digest"] = None
                    inst["observed_commit"] = None

            perms = {a: True for a in ALL_ACTIONS}
            perms.update(perm_override)
            item["permissions"] = perms
            dataset.append(item)

    output_dir.mkdir(parents=True, exist_ok=True)
    out_file = output_dir / "dataset.json"
    out_file.write_text(json.dumps(dataset, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Generated {len(dataset)} test cases -> {out_file}")
    return dataset


if __name__ == "__main__":
    generate_dataset(pathlib.Path(__file__).resolve().parent.parent / "data")
