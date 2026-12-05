"""交付对象、证据束与只读核验动作的数据模型定义。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

SUPPORTED = "SUPPORTED"
CONTRADICTED = "CONTRADICTED"
UNKNOWN = "UNKNOWN"

ALL_ACTIONS = (
    "git_ls_remote",
    "oci_registry_digest",
    "deploy_revision_query",
    "runtime_version_probe",
)

DEFAULT_ACTION_COSTS: Dict[str, float] = {
    "runtime_version_probe": 1.0,
    "deploy_revision_query": 1.5,
    "oci_registry_digest": 2.0,
    "git_ls_remote": 2.0,
}


@dataclass
class VerificationResult:
    """单次核验的输出结果与开销记录。"""
    case_id: str
    method: str
    initial_verdict: str
    final_verdict: str
    ground_truth: str
    actions_executed: List[str] = field(default_factory=list)
    extra_queries: int = 0
    total_cost: float = 0.0
    candidate_count_initial: int = 0
    candidate_count_final: int = 0
    explanation: str = ""
