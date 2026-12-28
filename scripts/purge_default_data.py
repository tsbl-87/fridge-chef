"""运维脚本：一次性清空全部业务数据（破坏性操作）。

清空账号、记录、自定义菜谱、内置菜谱、食物营养库行、对话等全部业务数据；
保留数据库结构与 Alembic 版本。执行后写入 maintenance_marker，重启不会重复清空。
"""

from __future__ import annotations

import argparse
import sys

from app.database import engine
from app.services.data_reset import purge_all_data_once


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="确认执行破坏性清理；不带此参数不执行",
    )
    args = parser.parse_args()
    if not args.confirm:
        print("缺少 --confirm；未执行任何删除。", file=sys.stderr)
        return 2
    purged = purge_all_data_once(engine)
    print("已清空全部业务数据。" if purged else "已执行过一次性清理，本次未重复删除。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
