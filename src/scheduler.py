"""
Scheduler — 定时任务管理器。

持久化: data/scheduler.json
后台线程每 30 秒扫描到期任务，调用 agent runtime 执行。
支持一次性任务 (once)、间隔任务 (interval)、每日任务 (daily)。
"""

import json, os, threading, time
from datetime import datetime, timedelta
from src.tools.current_time import handler as current_time_handler
from dataclasses import dataclass, field
from uuid import uuid4

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEDULER_FILE = os.path.join(PROJECT_ROOT, "data", "scheduler.json")

@dataclass
class ScheduledTask:
    task_id: str
    content: str           # 要执行的用户指令
    schedule_type: str     # "once" | "interval" | "daily"
    schedule_config: dict  # {"at":"14:00"} | {"interval_minutes":30} | {"daily_at":"09:00"}
    next_run: str          # 下次执行时间 ISO
    status: str = "pending"   # pending | running | completed | cancelled | failed
    session_id: str = "default"
    execution_history: list = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""

    def __post_init__(self):
        now = datetime.now().isoformat()
        if not self.created_at: self.created_at = now
        if not self.updated_at: self.updated_at = now

class SchedulerStore:
    def __init__(self):
        self._tasks: list[ScheduledTask] = []
        self._lock = threading.Lock()
        os.makedirs(os.path.dirname(SCHEDULER_FILE), exist_ok=True)
        self._load()

    def _next_id(self) -> str:
        max_n = 0
        for t in self._tasks:
            if t.task_id.startswith("task_"):
                try: max_n = max(max_n, int(t.task_id[5:]))
                except ValueError: pass
        return f"task_{max_n + 1:03d}"

    def _load(self):
        try:
            with open(SCHEDULER_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                self._tasks = [ScheduledTask(**item) for item in data]
        except (FileNotFoundError, json.JSONDecodeError):
            self._tasks = []

    def _save(self):
        with self._lock:
            with open(SCHEDULER_FILE, "w", encoding="utf-8") as f:
                json.dump([t.__dict__ for t in self._tasks], f, ensure_ascii=False, indent=2)

    def create(self, content: str, schedule_type: str, schedule_config: dict, session_id: str = "default") -> ScheduledTask:
        # 计算 next_run
        if schedule_type == "once":
            next_run = schedule_config.get("at", datetime.now().isoformat())
        elif schedule_type == "interval":
            minutes = schedule_config.get("interval_minutes", 30)
            next_run = (datetime.now() + timedelta(minutes=minutes)).isoformat()
        elif schedule_type == "daily":
            daily_at = schedule_config.get("daily_at", "09:00")
            now = datetime.now()
            target = datetime.strptime(daily_at, "%H:%M").replace(year=now.year, month=now.month, day=now.day)
            if target <= now:
                target += timedelta(days=1)
            next_run = target.isoformat()
        else:
            raise ValueError(f"Unknown schedule_type: {schedule_type}")

        task = ScheduledTask(
            task_id=self._next_id(),
            content=content,
            schedule_type=schedule_type,
            schedule_config=schedule_config,
            next_run=next_run,
            session_id=session_id,
        )
        self._tasks.append(task)
        self._save()
        return task

    def list_all(self) -> list[ScheduledTask]:
        return sorted(self._tasks, key=lambda t: t.next_run)

    def get(self, task_id: str) -> ScheduledTask | None:
        for t in self._tasks:
            if t.task_id == task_id:
                return t
        return None

    def cancel(self, task_id: str):
        task = self.get(task_id)
        if not task:
            raise ValueError(f"Task not found: {task_id}")
        task.status = "cancelled"
        task.updated_at = datetime.now().isoformat()
        self._save()

    def delete(self, task_id: str):
        self._tasks = [t for t in self._tasks if t.task_id != task_id]
        self._save()

    def get_pending(self) -> list[ScheduledTask]:
        """获取到期待执行的任务 (next_run <= now, status=pending)"""
        now = datetime.now().isoformat()
        return [t for t in self._tasks if t.status == "pending" and t.next_run <= now]

    def update_after_run(self, task: ScheduledTask, success: bool, reply: str):
        """执行完成后更新任务状态"""
        entry = {
            "run_at": datetime.now().isoformat(),
            "success": success,
            "reply": reply[:500] if reply else "",
        }
        task.execution_history.append(entry)
        task.updated_at = datetime.now().isoformat()

        if task.schedule_type == "once":
            task.status = "completed" if success else "failed"
        else:
            # 周期性任务：推进 next_run
            if task.schedule_type == "interval":
                minutes = task.schedule_config.get("interval_minutes", 30)
                task.next_run = (datetime.now() + timedelta(minutes=minutes)).isoformat()
            elif task.schedule_type == "daily":
                daily_at = task.schedule_config.get("daily_at", "09:00")
                now = datetime.now()
                target = datetime.strptime(daily_at, "%H:%M").replace(year=now.year, month=now.month, day=now.day)
                if target <= now:
                    target += timedelta(days=1)
                task.next_run = target.isoformat()
            # 失败也推进，不阻塞下一轮
            task.status = "pending"
        self._save()

    def run_on_startup(self, runtime):
        """启动时执行所有错过的 pending 任务（每个只执行一次）"""
        now = datetime.now().isoformat()
        missed = [t for t in self._tasks if t.status == "pending" and t.next_run <= now]
        for task in missed:
            print(f"[scheduler] 补执行错过任务: {task.task_id}")
            _execute_task(task, runtime)
            self.update_after_run(task, True, "startup catch-up")


def start_scheduler(runtime, store: SchedulerStore, interval_seconds: int = 30):
    """启动后台调度线程"""
    def _loop():
        # 启动时补执行
        store.run_on_startup(runtime)
        while True:
            try:
                pending = store.get_pending()
                for task in pending:
                    print(f"[scheduler] 执行: {task.task_id}")
                    reply = _execute_task(task, runtime)
                    success = not reply.startswith("[调用失败]")
                    store.update_after_run(task, success, reply)
            except Exception as e:
                print(f"[scheduler] 扫描异常: {e}")
            time.sleep(interval_seconds)

    t = threading.Thread(target=_loop, daemon=True, name="scheduler")
    t.start()
    print(f"[scheduler] 启动, 扫描间隔 {interval_seconds}s")
    return t


def _execute_task(task: ScheduledTask, runtime) -> str:
    """执行一个任务：先获取当前时间 → 切换到目标 session → 调用 agent loop → 返回 reply"""
    # 通过 current_time tool 获取准确时间
    try:
        now_str = current_time_handler({})
    except Exception:
        now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    store = runtime.session_store
    # 找到或创建 session
    session = store.get(task.session_id)
    if not session:
        session = store.create(session_id=task.session_id)
    store._active_id = task.session_id

    # 将当前时间注入到任务内容中
    enhanced_content = f"[定时任务触发时间: {now_str}]\n\n{task.content}"
    try:
        return runtime.handle_message(enhanced_content)
    except Exception as e:
        return f"[调用失败] {e}"