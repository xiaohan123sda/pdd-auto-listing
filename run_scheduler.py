"""
独立调度进程 —— 从 Flask Web 进程中解耦出来

生产部署时，这个文件单独跑一个进程（或注册为 Windows 服务 / Docker sidecar / Cron）
Web 进程只负责 HTTP 接口，调度任务由这个进程完全独立执行，避免多实例重复调度。

用法:
  python run_scheduler.py                  # 前台运行（可直接 CTRL+C 停）
  python run_scheduler.py --once           # 只跑一次自动上架（配合系统 Cron）
  # 注册为 Windows 服务:
  #   nssm install pdd-scheduler "python.exe" "run_scheduler.py"
  #   nssm start pdd-scheduler
"""
import sys
from dotenv import load_dotenv
load_dotenv()

from utils.logger import log
from scheduler import (
    start_scheduler, run_scheduled_listing, run_auto_offshelf,
    run_sync_orders, run_token_check,
)


def run_once_all():
    log.info("[SCHEDULER] ===== 一次性运行所有任务 =====")
    run_token_check()
    run_scheduled_listing()
    run_auto_offshelf()
    run_sync_orders()
    log.info("[SCHEDULER] ===== 全部完成 =====")


if __name__ == "__main__":
    if "--once" in sys.argv:
        run_once_all()
    else:
        log.info("=" * 60)
        log.info("拼多多自动上架 —— 独立调度进程启动")
        log.info("按 Ctrl+C 优雅退出")
        log.info("=" * 60)
        start_scheduler()
        try:
            # 阻塞主线程（BackgroundScheduler 是 daemon 线程）
            import signal, threading
            stop_event = threading.Event()

            def handle_sig(signum, frame):
                log.info(f"收到信号 {signum}，准备退出...")
                stop_event.set()

            signal.signal(signal.SIGINT, handle_sig)
            signal.signal(signal.SIGTERM, handle_sig)
            stop_event.wait()
        except KeyboardInterrupt:
            pass
        finally:
            from scheduler import stop_scheduler
            stop_scheduler()
            log.info("[SCHEDULER] 已停止")
