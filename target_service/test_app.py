"""示例服务最小单元测试。"""
from app import APP_VERSION


def test_version_format():
    assert APP_VERSION.startswith("v"), f"非法版本号: {APP_VERSION}"
