"""测试进程的环境隔离：任何测试导入应用前都必须有测试专用安全配置。"""

import os

# 测试专用 JWT 秘钥，只在当前测试进程内使用；不进入生产配置。
os.environ.setdefault(
    "JWT_SECRET",
    "test-only-jwt-secret-not-for-production-0123456789abcdef",
)
# 默认关闭限流，避免大量注册/登录用例互相污染；限流单测会自行打开。
os.environ.setdefault("RATE_LIMIT_ENABLED", "0")
