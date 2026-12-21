"""启动脚本用：只清掉单实例锁（不清其它数据）。

用法：python scripts/_clear_lock_only.py D:\\AI-Credits-Hub\\data\\hub.db
"""
import sqlite3
import sys


def main() -> int:
    if len(sys.argv) < 2:
        return 1
    db = sys.argv[1]
    try:
        con = sqlite3.connect(db)
        con.execute("DELETE FROM settings WHERE key='instance_lock'")
        con.commit()
        con.close()
    except Exception:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
