#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""回执的跨进程互斥锁（2026-10-30 抽出，供 mark_handled 与 send_checked 共用）。

为什么必须共用一把锁：回执有两个写入者。只给发送端加锁，另一侧仍可在校验与写入之间插进来，
出现「投递记录被重建清空后再发一次」「发送期间被写成 blocked 却照样发出去」——
Codex 第二轮探针 24、27 实测复现。

锁文件：<案卷>/_处理回执.json.lock；陈旧判定 5 分钟（进程崩溃后的保守恢复代价）。
注意：进程崩溃遗留的锁会挡住下一次发送最长 5 分钟，这是有意的取舍——误删活锁比多等 5 分钟更糟。
"""
import os
import time
from pathlib import Path

STALE_SECONDS = 300


class ReceiptLock:
    def __init__(self, folder, timeout=15):
        self.path = Path(folder) / "_处理回执.json.lock"
        self.timeout = timeout
        self.fh = None

    def __enter__(self):
        t0 = time.time()
        while True:
            try:
                self.fh = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(self.fh, str(os.getpid()).encode())
                return self
            except FileExistsError:
                try:
                    if time.time() - self.path.stat().st_mtime > STALE_SECONDS:
                        self.path.unlink(missing_ok=True)
                        continue
                except OSError:
                    pass
                if time.time() - t0 > self.timeout:
                    raise RuntimeError("案卷被另一进程锁定（%s），%d 秒内未释放"
                                       % (self.path, self.timeout))
                time.sleep(0.2)

    def __exit__(self, *exc):
        if self.fh is not None:
            try:
                os.close(self.fh)
            except OSError:
                pass
            self.path.unlink(missing_ok=True)
        return False
