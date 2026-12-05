# 面向自主软件交付的跨阶段版本错位判定与只读核验（原型与实验工程）

本工程为硕士毕设（P2 课题）的完整可运行原型、6 类受控场景数据集生成器、4 类基线对比实验及本地 Docker / GitHub Actions 靶场配置。

## 目录结构

- `target_service/`：可复位示例服务（含 `/version` 只读探针、`Dockerfile`、`docker-compose.yml` 与一键模拟脚本 `simulate_scenarios.sh`）
- `.github/workflows/ci_attest.yml`：接入 GitHub Artifact Attestations（SLSA Provenance / in-toto）的 CI 流水线配置
- `verifier/`：
  - `models.py`：交付对象与只读核验结果模型
  - `linker.py`：4.1 部分证据下的对象关联与三值逻辑判定引擎（支持 `SUPPORTED` / `CONTRADICTED` / `UNKNOWN` 及单实例/比例/全实例灰度目标）
  - `prober.py`：4.2 面向明确歧义的少量只读核验决策器（权限过滤 + `argmax Gain(a)/Cost(a)` + 早停）
  - `baselines.py`：4 类对比基线（SLSA/in-toto、直接匹配、固定顺序查询、全量查询）
  - `dataset_generator.py`：6 类交付情形母本构造 + 8 种受控日志删除/权限受限组合（共 56 组带独立 Oracle 样本）
  - `evaluate.py`：一键运行全量实验、输出 6 项评价指标表、边界分析与对比图表
- `data/dataset.json`：自动生成的完整测试数据集
- `results/`：实验结果汇总 `metrics_summary.csv`、详细日志 `detailed_results.json` 与论文对比图 `experiment_comparison.png`
- `tests/test_verifier.py`：核心逻辑单元测试

## 一键运行原型与复现实验

```bash
# 1. 运行单元测试
python3 -m unittest discover -s tests -v

# 2. 重新生成 56 组数据集并跑完 4 类基线对比实验
PYTHONPATH=. python3 verifier/evaluate.py
```

## 在本机运行真实 Docker 靶场（可选）

确保本机已安装 Docker Desktop，然后执行：

```bash
bash target_service/simulate_scenarios.sh
```
