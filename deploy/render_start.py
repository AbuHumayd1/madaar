"""One Render instance: HTTP, Redis transport/cache and one Celery child.

PostgreSQL is authoritative. Redis is loopback-only and intentionally ephemeral.
"""
import os
import signal
import subprocess
import sys
import time

from redis import Redis
from redis.exceptions import RedisError

CHILDREN = []
STOP = False


def shutdown(_signum, _frame):
    global STOP
    STOP = True


def launch(command, **kwargs):
    if STOP:
        raise InterruptedError
    child = subprocess.Popen(command, start_new_session=True, **kwargs)
    CHILDREN.append(child)
    return child


def terminate(child):
    if child.poll() is None:
        try:
            os.killpg(child.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass


def django(*args):
    process = launch([sys.executable, "manage.py", *args])
    while process.poll() is None and not STOP:
        time.sleep(0.2)
    if STOP:
        raise InterruptedError
    if process.returncode:
        raise RuntimeError("management command failed")
    CHILDREN.remove(process)


def recover():
    """Send missed dispatches after startup and every minute while awake."""
    from django.core.management import call_command
    from django.db import close_old_connections
    import django as django_module

    django_module.setup()
    while not STOP:
        try:
            close_old_connections()
            call_command("redispatch_grading_jobs", batch_size=50, verbosity=0)
        except Exception:
            # Runtime exceptions can embed provider connection metadata.
            print("madaar_recovery_poll_failed", file=sys.stderr, flush=True)
        finally:
            close_old_connections()
        deadline = time.monotonic() + 60
        while not STOP and time.monotonic() < deadline:
            time.sleep(0.5)


def run():
    redis_env = {k: v for k, v in os.environ.items() if k in {"PATH", "LANG", "LC_ALL", "LD_LIBRARY_PATH"}}
    launch(["redis-server", "--bind", "127.0.0.1", "--protected-mode", "yes",
            "--port", "6379", "--save", "", "--appendonly", "no",
            "--maxmemory", "48mb", "--maxmemory-policy", "noeviction"], env=redis_env)
    redis = Redis(host="127.0.0.1", socket_connect_timeout=0.2, socket_timeout=0.2)
    for _ in range(50):
        if STOP:
            raise InterruptedError
        try:
            if redis.ping():
                break
        except RedisError:
            time.sleep(0.2)
    else:
        raise RuntimeError("local Redis failed readiness")
    django("migrate", "--noinput")
    django("collectstatic", "--noinput")
    if os.getenv("MADAAR_BOOTSTRAP_ADMIN_VERIFIER") or os.getenv("MADAAR_BOOTSTRAP_ADMIN_EMAIL"):
        django("bootstrap_render_admin")
    env = {k: v for k, v in os.environ.items() if not k.startswith("MADAAR_BOOTSTRAP_ADMIN_")}
    launch([sys.executable, "-m", "celery", "-A", "config", "worker", "--queues", "madaar_grading",
            "--concurrency", "1", "--prefetch-multiplier", "1", "--loglevel", "WARNING",
            "--max-tasks-per-child", "100", "--without-gossip", "--without-mingle", "--without-heartbeat"], env=env)
    launch([sys.executable, "-m", "deploy.render_start", "recover"], env=env)
    launch([sys.executable, "-m", "gunicorn", "config.wsgi:application", "--bind",
            "0.0.0.0:" + os.environ.get("PORT", "10000"), "--workers", "1", "--threads", "4",
            "--timeout", "90", "--graceful-timeout", "18"], env=env)
    while not STOP:
        if any(child.poll() is not None for child in CHILDREN):
            raise RuntimeError("a required Madaar process stopped")
        time.sleep(0.3)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    if sys.argv[1:] == ["recover"]:
        recover()
    else:
        code = 0
        try:
            run()
        except InterruptedError:
            pass
        except Exception:
            print("madaar_startup_or_dependency_failed", file=sys.stderr, flush=True)
            code = 1
        finally:
            # Keep Redis available while Celery returns unfinished messages.
            for process in reversed(CHILDREN[1:]):
                terminate(process)
            deadline = time.monotonic() + 20
            for process in reversed(CHILDREN[1:]):
                try:
                    process.wait(timeout=max(0.01, deadline - time.monotonic()))
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
            for process in CHILDREN[:1]:
                terminate(process)
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
        sys.exit(code)
