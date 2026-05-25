from app.core.config import get_settings


class MissingCeleryTask:
    def __init__(self, fn):
        """保存被装饰的任务函数，用于 Celery 未安装时仍能直接调用测试。"""
        self.fn = fn
        self.__name__ = fn.__name__

    def __call__(self, *args, **kwargs):
        """直接调用原始任务函数，模拟 Celery task 对象的同步执行行为。"""
        return self.fn(*args, **kwargs)

    def delay(self, *args, **kwargs):
        """在缺少 Celery 时阻止异步投递，并提示安装项目依赖。"""
        raise RuntimeError("Celery 未安装，请先安装项目依赖")


class MissingCelery:
    def task(self, *args, **kwargs):
        """提供 Celery task 装饰器替身，让测试环境可以导入任务模块。"""
        def decorator(fn):
            """把普通函数包装成缺失 Celery 时可同步调用的任务对象。"""
            return MissingCeleryTask(fn)

        return decorator


try:
    from celery import Celery
except ModuleNotFoundError:
    celery_app = MissingCelery()
else:
    settings = get_settings()
    celery_app = Celery(
        "docforge",
        broker=settings.redis_url,
        backend=settings.celery_result_backend,
        include=["app.workers.tasks"],
    )
    celery_app.conf.update(task_serializer="json", accept_content=["json"], result_serializer="json")
    celery_app.conf.update(
        enable_utc=False,
        timezone="Asia/Shanghai",
        worker_prefetch_multiplier=1,
        task_track_started=True,
        worker_send_task_events=True,
        task_send_sent_event=True,
    )


app = celery_app
