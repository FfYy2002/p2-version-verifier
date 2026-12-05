#!/usr/bin/env bash
# 本地 Docker 靶场一键模拟脚本（需本机安装 Git 与 Docker）
set -euo pipefail
cd "$(dirname "$0")"

echo "[1/3] 构建旧版本镜像 v1 (Commit B) 与新版本镜像 v2 (Commit A)..."
docker build --build-arg APP_VERSION=v1.0 --build-arg GIT_COMMIT=commit_B --build-arg IMAGE_DIGEST=sha256:digest_Y -t my-shop:v1 .
docker build --build-arg APP_VERSION=v2.0 --build-arg GIT_COMMIT=commit_A --build-arg IMAGE_DIGEST=sha256:digest_X -t my-shop:v2 .

echo "[2/3] 模拟场景：部分实例更新（instance-1 跑 v2，instance-2 仍跑 v1）..."
INSTANCE1_TAG=v2 INSTANCE2_TAG=v1 docker compose up -d

echo "[3/3] 调用只读版本探针验证："
sleep 2
curl -s http://localhost:8001/version && echo ""
curl -s http://localhost:8002/version && echo ""
echo "如需复位环境，请运行: docker compose down"
