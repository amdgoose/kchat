"""One private, serialized inference worker, with Popen-compatible job handles."""
import atexit
import json
import os
from pathlib import Path
import signal
import subprocess
import threading
import time
import uuid


class EngineJob:
    def __init__(self, worker, request_id, cancel_path):
        self.worker = worker
        self.pid = worker.pid
        self.request_id = request_id
        self.cancel_path=Path(cancel_path)
        self.done = threading.Event()
        self.returncode = None
        self.result = None
        self.started = time.monotonic()

    def cancel(self):
        self.cancel_path.touch(mode=0o600)

    def poll(self):
        if self.done.is_set():
            return self.returncode
        if self.worker.poll() is not None:
            self.returncode = self.worker.returncode or 1
            self.done.set()
        elif time.monotonic() - self.started > 1800:
            os.killpg(self.pid, signal.SIGKILL)
        return self.returncode

    def wait(self, timeout=None):
        if not self.done.wait(timeout):
            raise subprocess.TimeoutExpired('LTX inference', timeout)
        return self.returncode


class PersistentEngine:
    def __init__(self, root):
        self.root = Path(root)
        self.worker = None
        self.job = None
        self.lock = threading.Lock()
        atexit.register(self.close)

    def start(self, cmd, log, env):
        with self.lock:
            if self.job is not None and self.job.poll() is None:
                raise RuntimeError('LTX worker is busy')
            if self.job is not None and self.job.returncode != 0 and not (self.job.result or {}).get('worker_reusable'):
                self.close_worker()
            if self.worker is None or self.worker.poll() is not None:
                if self.worker is not None:
                    self.worker.wait()
                    self.worker.stdin.close()
                    self.worker.stdout.close()
                with (self.root/'persistent-worker.log').open('a') as boot_log:
                    self.worker = subprocess.Popen(
                        [cmd[0], '-u', str(self.root/'persistent_worker.py')],
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=boot_log,
                        text=True, bufsize=1, cwd=self.root, env=env, start_new_session=True)
            request_id=uuid.uuid4().hex
            cancel_root=self.root/'runtime-cancel';cancel_root.mkdir(mode=0o700,exist_ok=True)
            job = self.job = EngineJob(self.worker,request_id,cancel_root/request_id)
            try:
                self.worker.stdin.write(json.dumps({'id':job.request_id, 'argv':cmd[3:], 'log':str(log),'cancel_path':str(job.cancel_path)})+'\n')
                self.worker.stdin.flush()
            except (BrokenPipeError, OSError):
                self.close_worker()
                raise RuntimeError('LTX worker stopped before accepting the request') from None
            threading.Thread(target=self._receive, args=(job,), daemon=True).start()
            return job

    def _receive(self, job):
        try:
            line = job.worker.stdout.readline()
            result = json.loads(line)
            if result['id'] != job.request_id:
                raise RuntimeError('LTX response does not match request')
            job.result = result
            job.returncode = int(result['code'])
        except Exception:
            job.returncode = 1
        finally:
            job.cancel_path.unlink(missing_ok=True)
            if job.returncode != 0 and not (job.result or {}).get('worker_reusable') and job.worker.poll() is None:
                try:
                    os.killpg(job.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
            job.done.set()

    def close_worker(self):
        worker = self.worker
        if worker is not None:
            if worker.poll() is None:
                try:
                    os.killpg(worker.pid, signal.SIGTERM)
                    worker.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(worker.pid, signal.SIGKILL)
                    worker.wait()
                except ProcessLookupError:
                    worker.wait()
            for pipe in (worker.stdin, worker.stdout):
                if pipe is not None:
                    pipe.close()
        self.worker = None

    def close(self):
        with self.lock:
            self.close_worker()
