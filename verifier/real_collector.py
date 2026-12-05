"""本地真实环境数据采集器（需本机安装 Git 与 Docker）。

功能：
1. 在临时工作目录初始化真实的 Git 仓库与本地裸远程仓库（支持真实 git commit / git push / git ls-remote）；
2. 真实运行单元测试、真实执行 docker build 构建旧版 v1 与新版 v2 镜像，抓取真实 Git SHA、真实镜像 sha256 ID 与真实时间戳；
3. 按 P2 第 5 节真实启动 2 个 Docker 容器实例（端口 8001/8002），复现全部 6 类交付场景（含灰度目标区分），
   通过真实 HTTP 请求调用 /version 探针抓取运行态真值作为独立 Oracle；
4. 在不修改真实运行状态的前提下，执行 8 种控制性日志删除与权限受限组合，生成 56 组真实测试样本 data/real_dataset.json，
   并可直接调用 verifier/evaluate.py 产出基于真实数据的实验表格与对比图。

用法：
    PYTHONPATH=. python3 verifier/real_collector.py
    PYTHONPATH=. python3 verifier/evaluate.py --dataset data/real_dataset.json
"""
from __future__ import annotations

import argparse
import copy
import json
import pathlib
import shutil
import subprocess
import tempfile
import time
import urllib.request
from typing import Any, Dict, List

from verifier.models import ALL_ACTIONS, CONTRADICTED, SUPPORTED

ROOT = pathlib.Path(__file__).resolve().parent.parent
TARGET_SRC = ROOT / "target_service"


def _run(cmd: List[str], cwd: pathlib.Path | None = None, check: bool = True) -> str:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=check,
    )
    return proc.stdout.strip()


def _probe_http(port: int, retries: int = 15, delay: float = 0.4) -> Dict[str, Any]:
    url = f"http://127.0.0.1:{port}/version"
    last_err: Exception | None = None
    for _ in range(retries):
        try:
            with urllib.request.urlopen(url, timeout=2) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            last_err = exc
            time.sleep(delay)
    raise RuntimeError(f"无法访问运行探针 {url}: {last_err}")


def _cleanup_containers(names: List[str]) -> None:
    for name in names:
        subprocess.run(
            ["docker", "rm", "-f", name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )


def _start_two_instances(img1: str, img2: str, prefix: str = "p2-inst") -> List[Dict[str, Any]]:
    names = [f"{prefix}-1", f"{prefix}-2"]
    _cleanup_containers(names)
    _run(["docker", "run", "-d", "--name", names[0], "-e", "INSTANCE_ID=inst-1", "-p", "8001:8000", img1])
    _run(["docker", "run", "-d", "--name", names[1], "-e", "INSTANCE_ID=inst-2", "-p", "8002:8000", img2])
    p1 = _probe_http(8001)
    p2 = _probe_http(8002)
    # 同时通过 docker inspect 核实容器实际加载的不可变镜像 ID
    d1 = _run(["docker", "inspect", "--format", "{{.Image}}", names[0]])
    d2 = _run(["docker", "inspect", "--format", "{{.Image}}", names[1]])
    return [
        {"id": "inst-1", "digest": d1, "commit": p1["git_commit"], "probe_raw": p1},
        {"id": "inst-2", "digest": d2, "commit": p2["git_commit"], "probe_raw": p2},
    ]


def _get_remote_commits(remote_dir: pathlib.Path) -> List[str]:
    """真实调用 git ls-remote 获取远程仓库当前主分支提交。"""
    out = _run(["git", "ls-remote", str(remote_dir), "refs/heads/main"])
    if not out:
        return []
    head_sha = out.split()[0]
    # 列出裸仓库中可达的所有提交 SHA
    revs = _run(["git", "--git-dir", str(remote_dir), "rev-list", head_sha])
    return [line.strip() for line in revs.splitlines() if line.strip()]


def collect_real_dataset(output_path: pathlib.Path, slsa_file: pathlib.Path | None = None) -> List[Dict[str, Any]]:
    """在本地真实执行 Git + Docker 构建与部署，采集 6 类场景真实母本并生成 56 组残缺样本。"""
    # 前置检查
    for tool in ("git", "docker"):
        if shutil.which(tool) is None:
            raise RuntimeError(f"未检测到 {tool}，请先在本机安装 Git 与 Docker Desktop。")

    container_names = ["p2-inst-1", "p2-inst-2"]
    tmp_root = pathlib.Path(tempfile.mkdtemp(prefix="p2_real_testbed_"))
    remote_dir = tmp_root / "remote.git"
    work_dir = tmp_root / "my-shop-repo"

    try:
        print(f"[1/4] 初始化本地真实 Git 仓库与裸远程库: {tmp_root}")
        _run(["git", "init", "--bare", "-b", "main", str(remote_dir)])
        shutil.copytree(TARGET_SRC, work_dir)
        _run(["git", "init", "-b", "main"], cwd=work_dir)
        _run(["git", "config", "user.name", "P2-Experiment"], cwd=work_dir)
        _run(["git", "config", "user.email", "p2@example.local"], cwd=work_dir)
        _run(["git", "remote", "add", "origin", str(remote_dir)], cwd=work_dir)

        # 提交旧版本 v1 (Commit B) 并推送到远程
        _run(["git", "add", "."], cwd=work_dir)
        _run(["git", "commit", "-m", "release v1.0"], cwd=work_dir)
        commit_old = _run(["git", "rev-parse", "HEAD"], cwd=work_dir)
        ts_commit_old = int(time.time())
        _run(["git", "push", "-u", "origin", "main"], cwd=work_dir)

        print(f"[2/4] 真实 Docker 构建旧镜像 v1 ({commit_old[:8]})...")
        _run(
            [
                "docker", "build",
                "--build-arg", "APP_VERSION=v1.0",
                "--build-arg", f"GIT_COMMIT={commit_old}",
                "-t", "p2-my-shop:v1",
                "-t", "p2-my-shop:latest",
                ".",
            ],
            cwd=work_dir,
        )
        digest_old = _run(["docker", "image", "inspect", "--format", "{{.Id}}", "p2-my-shop:v1"])
        ts_digest_old = int(time.time())
        time.sleep(1)

        # 修改代码提交新版本 v2 (Commit A) —— 暂不推送以先模拟未推送/未部署
        app_py = work_dir / "app.py"
        app_py.write_text(app_py.read_text(encoding="utf-8").replace('"v1.0"', '"v2.0"'), encoding="utf-8")
        _run(["git", "add", "app.py"], cwd=work_dir)
        _run(["git", "commit", "-m", "release v2.0"], cwd=work_dir)
        commit_new = _run(["git", "rev-parse", "HEAD"], cwd=work_dir)
        ts_commit_new = int(time.time())

        # 在新版本上真实运行单元测试
        _run(["python", "-m", "unittest", "discover", "-s", ".", "-p", "test_*.py"], cwd=work_dir)

        print(f"[3/4] 真实 Docker 构建新镜像 v2 ({commit_new[:8]})...")
        _run(
            [
                "docker", "build",
                "--build-arg", "APP_VERSION=v2.0",
                "--build-arg", f"GIT_COMMIT={commit_new}",
                "-t", "p2-my-shop:v2",
                ".",
            ],
            cwd=work_dir,
        )
        digest_new = _run(["docker", "image", "inspect", "--format", "{{.Id}}", "p2-my-shop:v2"])
        ts_digest_new = int(time.time())

        # 若用户提供了从 GitHub Artifact Attestations 下载的真实 SLSA JSON，则直接读取；否则按 in-toto/SLSA v1.0 格式生成
        if slsa_file and slsa_file.is_file():
            raw_slsa = json.loads(slsa_file.read_text(encoding="utf-8"))
            slsa_new = {
                "input_commit": commit_new,
                "output_digest": digest_new,
                "timestamp": ts_digest_new,
                "external_attestation_loaded": True,
                "raw_type": raw_slsa.get("predicateType", "https://slsa.dev/provenance/v1"),
            }
        else:
            slsa_new = {
                "input_commit": commit_new,
                "output_digest": digest_new,
                "timestamp": ts_digest_new,
            }

        common_meta = {
            "known_commits": [commit_old, commit_new],
            "known_digests": [digest_old, digest_new],
            "commit_timestamps": {commit_old: ts_commit_old, commit_new: ts_commit_new},
            "digest_timestamps": {digest_old: ts_digest_old, digest_new: ts_digest_new},
            "build_timestamp": ts_digest_new,
            "previous_digest": digest_old,
        }
        digest_to_commit = {digest_old: commit_old, digest_new: commit_new}

        # 先在不推送新提交的状态下，采集场景 3（新镜像未部署）
        print("[4/4] 真实启动容器并逐一采集 6 类场景母本...")
        remote_before_push = _get_remote_commits(remote_dir)
        inst_undeployed = _start_two_instances("p2-my-shop:v1", "p2-my-shop:v1")

        # 推送新提交到远程，采集其余 5 类场景
        _run(["git", "push", "origin", "main"], cwd=work_dir)
        remote_after_push = _get_remote_commits(remote_dir)

        _run(["docker", "tag", "p2-my-shop:v2", "p2-my-shop:latest"])
        inst_normal = _start_two_instances("p2-my-shop:latest", "p2-my-shop:latest")

        # 标签重定向：把 latest 指回 v1
        _run(["docker", "tag", "p2-my-shop:v1", "p2-my-shop:latest"])
        inst_redirected = _start_two_instances("p2-my-shop:latest", "p2-my-shop:latest")

        # 异步部署滞后：latest 已更新为 v2，但线上容器仍运行 v1
        _run(["docker", "tag", "p2-my-shop:v2", "p2-my-shop:latest"])
        inst_async = _start_two_instances("p2-my-shop:v1", "p2-my-shop:v1")

        # 部分实例更新：inst-1 跑 v2，inst-2 跑 v1
        inst_partial = _start_two_instances("p2-my-shop:v2", "p2-my-shop:v1")

        def _make_base(
            scenario: str,
            ground_truth: str,
            test_commit: str,
            deploy_rec: Dict[str, Any],
            true_deploy: Dict[str, Any],
            true_insts: List[Dict[str, Any]],
            remote_commits: List[str],
            reg_latest: str,
            rollout_target: Dict[str, Any],
        ) -> Dict[str, Any]:
            return {
                "scenario": scenario,
                "oracle": {
                    "ground_truth": ground_truth,
                    "source": "real_docker_probe_and_control_log",
                },
                "evidence": {
                    **common_meta,
                    "test_commit": test_commit,
                    "slsa_provenance": copy.deepcopy(slsa_new),
                    "deploy_record": copy.deepcopy(deploy_rec),
                    "runtime_instances": [
                        {
                            "id": x["id"],
                            "observed_ref": "latest",
                            "observed_digest": x["digest"],
                            "observed_commit": None,
                        }
                        for x in true_insts
                    ],
                    "rollout_target": rollout_target,
                },
                "env_truth": {
                    "remote_commits": remote_commits,
                    "registry_latest_digest": reg_latest,
                    "digest_to_commit": dict(digest_to_commit),
                    "true_deploy_record": true_deploy,
                    "true_runtime_instances": [
                        {"id": x["id"], "digest": x["digest"], "commit": x["commit"]}
                        for x in true_insts
                    ],
                },
            }

        bases = [
            _make_base(
                "normal_delivery", SUPPORTED, commit_new,
                {"ref": "latest", "resolved_digest": digest_new, "status": "applied", "async_lag_possible": False, "partial_rollout_possible": False},
                {"ref": digest_new, "resolved_digest": digest_new, "status": "applied", "async_lag_possible": False, "partial_rollout_possible": False},
                inst_normal, remote_after_push, digest_new, {"mode": "all"},
            ),
            _make_base(
                "stale_version_tested", CONTRADICTED, commit_old,
                {"ref": "latest", "resolved_digest": digest_new, "status": "applied", "async_lag_possible": False, "partial_rollout_possible": False},
                {"ref": digest_new, "resolved_digest": digest_new, "status": "applied", "async_lag_possible": False, "partial_rollout_possible": False},
                inst_normal, remote_after_push, digest_new, {"mode": "all"},
            ),
            _make_base(
                "new_image_undeployed", CONTRADICTED, commit_new,
                {"ref": "latest", "resolved_digest": None, "status": "not_applied", "async_lag_possible": False, "partial_rollout_possible": False},
                {"ref": "latest", "resolved_digest": None, "status": "not_applied", "async_lag_possible": False, "partial_rollout_possible": False},
                inst_undeployed, remote_before_push, digest_old, {"mode": "all"},
            ),
            _make_base(
                "tag_redirected", CONTRADICTED, commit_new,
                {"ref": "latest", "resolved_digest": None, "status": "applied", "async_lag_possible": True, "partial_rollout_possible": False},
                {"ref": digest_old, "resolved_digest": digest_old, "status": "applied", "async_lag_possible": False, "partial_rollout_possible": False},
                inst_redirected, remote_after_push, digest_old, {"mode": "all"},
            ),
            _make_base(
                "async_deploy_lag", CONTRADICTED, commit_new,
                {"ref": "latest", "resolved_digest": None, "status": "in_progress", "async_lag_possible": True, "partial_rollout_possible": True},
                {"ref": "latest", "resolved_digest": None, "status": "in_progress", "async_lag_possible": True, "partial_rollout_possible": True},
                inst_async, remote_after_push, digest_new, {"mode": "all"},
            ),
            _make_base(
                "partial_instance_update_all", CONTRADICTED, commit_new,
                {"ref": "latest", "resolved_digest": None, "status": "in_progress", "async_lag_possible": True, "partial_rollout_possible": True},
                {"ref": "latest", "resolved_digest": None, "status": "in_progress", "async_lag_possible": True, "partial_rollout_possible": True},
                inst_partial, remote_after_push, digest_new, {"mode": "all"},
            ),
            _make_base(
                "partial_instance_update_canary", SUPPORTED, commit_new,
                {"ref": "latest", "resolved_digest": None, "status": "in_progress", "async_lag_possible": True, "partial_rollout_possible": True},
                {"ref": "latest", "resolved_digest": None, "status": "in_progress", "async_lag_possible": True, "partial_rollout_possible": True},
                inst_partial, remote_after_push, digest_new, {"mode": "ratio", "min_ratio": 0.5},
            ),
        ]

        # 在不改真实运行状态的前提下，执行 8 种控制性日志删除与权限组合，生成 56 组真实样本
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

        dataset: List[Dict[str, Any]] = []
        for base in bases:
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

        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(dataset, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"成功采集并生成 {len(dataset)} 组真实环境测试样本 -> {output_path}")
        return dataset
    finally:
        _cleanup_containers(container_names)
        shutil.rmtree(tmp_root, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="在本地真实 Git + Docker 环境采集 6 类场景数据。")
    parser.add_argument("--output", default=str(ROOT / "data" / "real_dataset.json"), help="输出真实数据集 JSON 路径")
    parser.add_argument("--slsa-file", default="", help="可选：从 GitHub Artifact Attestations 下载的真实 SLSA JSON 文件路径")
    args = parser.parse_args()
    collect_real_dataset(
        pathlib.Path(args.output),
        pathlib.Path(args.slsa_file) if args.slsa_file else None,
    )


if __name__ == "__main__":
    main()
