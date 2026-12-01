"""后台任务。

jobs.py    任务函数定义与注册表 JOBS
queue.py   ArqTaskQueue（Redis）/ LocalTaskQueue（进程内降级）
worker.py  ARQ worker 入口：arq src.infra.tasks.worker.WorkerSettings
"""
