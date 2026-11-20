"""进程内异步后台任务（技术栈文档 §3 / §7：一期进程内，任务多后换 ARQ）。

对话流式返回完成后，把记忆抽取 / 滚动摘要等后处理提交到这里异步执行。
单 worker 顺序执行；队列满则丢弃并告警（记忆任务幂等，下轮对话会再次触发）。
"""

import asyncio
import contextlib
from collections.abc import Awaitable, Callable

import structlog

logger = structlog.get_logger(__name__)

TaskFn = Callable[[], Awaitable[None]]


class BackgroundRunner:
    """随应用 lifespan 启停；队列在 start() 时绑定当前事件循环。

    事件循环一旦更换（测试里每个 TestClient 一个循环），下一次 start()
    会自动重建队列，避免跨循环使用同一 asyncio.Queue。
    """

    def __init__(self, queue_size: int = 100) -> None:
        self._queue_size = queue_size
        self._queue: asyncio.Queue[TaskFn] | None = None
        self._worker: asyncio.Task[None] | None = None

    async def start(self) -> None:
        if self._worker is not None and not self._worker.done():
            return  # 已在当前事件循环运行
        self._queue = asyncio.Queue(maxsize=self._queue_size)
        self._worker = asyncio.create_task(self._run(), name="background-runner")

    async def stop(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._worker
            self._worker = None
        self._queue = None

    def submit(self, task: TaskFn, *, name: str = "task") -> bool:
        """非阻塞提交；返回 False 表示未启动或队列已满、任务被丢弃。"""
        if self._queue is None:
            logger.warning("background_runner_not_started", task=name)
            return False
        try:
            self._queue.put_nowait(task)
            return True
        except asyncio.QueueFull:
            logger.warning("background_queue_full_dropped", task=name)
            return False

    async def _run(self) -> None:
        assert self._queue is not None
        queue = self._queue
        while True:
            task = await queue.get()
            try:
                await task()
            except Exception:
                logger.exception("background_task_failed")
            finally:
                queue.task_done()


background_runner = BackgroundRunner()
