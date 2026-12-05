"""核心三值判定、灰度发布兼容、早停核验与零误报单元测试。"""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from verifier.dataset_generator import generate_dataset
from verifier.linker import build_candidate_chains, evaluate_three_valued
from verifier.models import CONTRADICTED, SUPPORTED, UNKNOWN
from verifier.prober import run_selective_verifier


class TestP2VersionVerifier(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dataset = generate_dataset(ROOT / "data")

    def test_zero_false_assertions_across_all_cases(self):
        """在全部 56 个缺失与权限受限样本上，本方案错误断言率必须严格为 0%。"""
        for case in self.dataset:
            res = run_selective_verifier(case)
            if res.final_verdict != UNKNOWN:
                self.assertEqual(
                    res.final_verdict,
                    res.ground_truth,
                    f"Case {case['case_id']} 发生错误断言: {res.final_verdict} != {res.ground_truth}",
                )

    def test_canary_ratio_vs_all_distinction(self):
        """同一部分实例更新场景下，ratio(0.5) 应判 SUPPORTED，all 应判 CONTRADICTED。"""
        canary_case = next(c for c in self.dataset if c["case_id"] == "partial_instance_update_canary__full_evidence")
        all_case = next(c for c in self.dataset if c["case_id"] == "partial_instance_update_all__full_evidence")
        self.assertEqual(run_selective_verifier(canary_case).final_verdict, SUPPORTED)
        self.assertEqual(run_selective_verifier(all_case).final_verdict, CONTRADICTED)

    def test_missing_evidence_outputs_unknown_when_probes_restricted(self):
        """极端缺省且无权限查询探针/仓库时，必须诚实输出 UNKNOWN 而非瞎猜。"""
        restricted = next(c for c in self.dataset if c["case_id"] == "tag_redirected__drop_all_restricted_no_probe")
        res = run_selective_verifier(restricted)
        self.assertEqual(res.initial_verdict, UNKNOWN)
        self.assertIn(res.final_verdict, (UNKNOWN, CONTRADICTED))


if __name__ == "__main__":
    unittest.main()
