# -*- coding: utf-8 -*-
"""启动前清理单实例锁（仅在确认没有其他实例时运行）。"""
import os
import sqlite3

db = os.environ.get('HUB_DB_PATH', 'data/hub.db')
c = sqlite3.connect(db)
c.execute("DELETE FROM settings WHERE key='instance_lock'")
c.commit()
c.close()
print('instance lock cleared')
