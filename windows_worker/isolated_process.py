"""Windows secondary logon with a job object covering all compiler descendants.

The broker's credentials file is readable only by the broker, SYSTEM and admins.
Generated code runs as KChatCompiler, which cannot read worker.token/config.
"""

import ctypes as C
from ctypes import wintypes as W
import json
from pathlib import Path
import subprocess
import sys
import time


class STARTUPINFO(C.Structure):
    _fields_ = [
        ('cb', W.DWORD),
        ('reserved', W.LPWSTR),
        ('desktop', W.LPWSTR),
        ('title', W.LPWSTR),
        ('x', W.DWORD),
        ('y', W.DWORD),
        ('cx', W.DWORD),
        ('cy', W.DWORD),
        ('charsx', W.DWORD),
        ('charsy', W.DWORD),
        ('fill', W.DWORD),
        ('flags', W.DWORD),
        ('show', W.WORD),
        ('cbreserved', W.WORD),
        ('reserved2', C.c_void_p),
        ('stdin', W.HANDLE),
        ('stdout', W.HANDLE),
        ('stderr', W.HANDLE),
    ]


class PROCESSINFO(C.Structure):
    _fields_ = [('process', W.HANDLE), ('thread', W.HANDLE), ('pid', W.DWORD), ('tid', W.DWORD)]


class BASICLIMIT(C.Structure):
    _fields_ = [
        ('process_time', C.c_longlong),
        ('job_time', C.c_longlong),
        ('flags', W.DWORD),
        ('min_ws', C.c_size_t),
        ('max_ws', C.c_size_t),
        ('active', W.DWORD),
        ('affinity', C.c_size_t),
        ('priority', W.DWORD),
        ('scheduling', W.DWORD),
    ]


class EXTENDEDLIMIT(C.Structure):
    _fields_ = [
        ('basic', BASICLIMIT),
        ('io', C.c_ulonglong * 6),
        ('process_memory', C.c_size_t),
        ('job_memory', C.c_size_t),
        ('peak_process', C.c_size_t),
        ('peak_job', C.c_size_t),
    ]


class Process:
    def __init__(self, command, cwd, env, log, control):
        self.api = C.WinDLL('kernel32', use_last_error=True)
        auth = C.WinDLL('advapi32', use_last_error=True)
        self.api.CreateJobObjectW.argtypes = [C.c_void_p, W.LPCWSTR]
        self.api.CreateJobObjectW.restype = W.HANDLE
        for name, args in {
            'SetInformationJobObject': [W.HANDLE, C.c_int, C.c_void_p, W.DWORD],
            'AssignProcessToJobObject': [W.HANDLE, W.HANDLE],
            'TerminateJobObject': [W.HANDLE, W.UINT],
            'TerminateProcess': [W.HANDLE, W.UINT],
            'ResumeThread': [W.HANDLE],
            'CloseHandle': [W.HANDLE],
            'GetExitCodeProcess': [W.HANDLE, C.POINTER(W.DWORD)],
            'WaitForSingleObject': [W.HANDLE, W.DWORD],
        }.items():
            getattr(self.api, name).argtypes = args
        auth.CreateProcessWithLogonW.argtypes = [
            W.LPCWSTR,
            W.LPCWSTR,
            W.LPCWSTR,
            W.DWORD,
            W.LPCWSTR,
            W.LPWSTR,
            W.DWORD,
            C.c_void_p,
            W.LPCWSTR,
            C.POINTER(STARTUPINFO),
            C.POINTER(PROCESSINFO),
        ]
        account = json.loads(Path(__file__).with_name('compiler-account.json').read_text(encoding='utf-8-sig'))
        control = Path(control)
        control.write_text(json.dumps({'command': command, 'cwd': str(cwd), 'log': str(log)}), encoding='utf-8')
        cmd = C.create_unicode_buffer(
            subprocess.list2cmdline(
                [sys.executable, '-I', str(Path(__file__).with_name('compile_runner.py')), str(control)]
            )
        )
        block = C.create_unicode_buffer(
            '\0'.join(k + '=' + v for k, v in sorted(env.items(), key=lambda x: x[0].upper())) + '\0\0'
        )
        si = STARTUPINFO()
        si.cb = C.sizeof(si)
        si.flags = 1
        si.show = 0
        from build_desktop import create

        si.desktop, self.desktop, self.user_api = create()
        pi = PROCESSINFO()
        self.returncode = None
        self.handle = None
        self.job = None
        # LOGON_WITH_PROFILE, CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT | CREATE_NO_WINDOW.
        if not auth.CreateProcessWithLogonW(
            account['username'],
            '.',
            account['password'],
            1,
            sys.executable,
            cmd,
            0x08000404,
            block,
            str(cwd),
            C.byref(si),
            C.byref(pi),
        ):
            self.user_api.CloseDesktop(self.desktop)
            self.desktop = None
            raise C.WinError(C.get_last_error())
        self.pid = pi.pid
        self.handle = pi.process
        try:
            self.job = self.api.CreateJobObjectW(None, None)
            limit = EXTENDEDLIMIT()
            limit.basic.flags = 0x2000  # KILL_ON_JOB_CLOSE; no breakaway.
            if (
                not self.job
                or not self.api.SetInformationJobObject(self.job, 9, C.byref(limit), C.sizeof(limit))
                or not self.api.AssignProcessToJobObject(self.job, self.handle)
            ):
                raise C.WinError(C.get_last_error())
            if self.api.ResumeThread(pi.thread) == -1:
                raise C.WinError(C.get_last_error())
        except BaseException:
            self.api.TerminateProcess(self.handle, 1)
            self.close()
            raise
        finally:
            self.api.CloseHandle(pi.thread)

    def poll(self):
        code = W.DWORD()
        if self.handle and self.api.WaitForSingleObject(self.handle, 0) == 0:
            if not self.api.GetExitCodeProcess(self.handle, C.byref(code)):
                raise C.WinError(C.get_last_error())
            self.returncode = code.value
            # A completed build command must not leave background descendants.
            self.close()
        return self.returncode

    def kill(self):
        if self.job:
            self.api.TerminateJobObject(self.job, 1)

    def wait(self, timeout=20):
        deadline = time.monotonic() + timeout
        while self.poll() is None:
            if time.monotonic() > deadline:
                raise TimeoutError('Le processus compilateur ne s’arrête pas.')
            time.sleep(0.1)
        return self.returncode

    def close(self):
        for name in ('job', 'handle'):
            handle = getattr(self, name, None)
            if handle:
                self.api.CloseHandle(handle)
                setattr(self, name, None)
        if self.desktop:
            self.user_api.CloseDesktop(self.desktop)
            self.desktop = None
