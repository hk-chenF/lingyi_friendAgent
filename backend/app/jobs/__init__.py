"""异步后处理任务（§4.2）：记忆抽取 / 滚动摘要等，不阻塞流式响应。"""

from app.jobs.runner import BackgroundRunner, background_runner

__all__ = ["BackgroundRunner", "background_runner"]
