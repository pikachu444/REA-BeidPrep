"""Windows process ownership reused from the user's Workbench a049bb64455ca598da29106acdba090c2c854c55."""
import time

def _resume_owned_windows_process(process):
    # Popen closes the initial thread handle. Resume only after assigning the
    # suspended process to the Job Object, so it cannot spawn an unowned child.
    import ctypes as c
    from ctypes import wintypes as w

    resume = c.WinDLL("ntdll").NtResumeProcess
    resume.argtypes, resume.restype = [w.HANDLE], c.c_long
    status = resume(w.HANDLE(int(process._handle)))
    if status < 0:
        raise OSError(f"Could not resume converter (NTSTATUS {status & 0xffffffff:#010x})")


class _WindowsRunGroup:
    """Kernel Job ownership, with solver release gated until assignment succeeds."""
    def __init__(self, process):
        import ctypes as c
        from ctypes import wintypes as w
        # Structure layouts follow the Windows SDK JOBOBJECT_* definitions.
        class Limits(c.Structure):
            _fields_ = [("process_time", c.c_longlong), ("job_time", c.c_longlong), ("flags", w.DWORD),
                        ("minimum", c.c_size_t), ("maximum", c.c_size_t), ("active", w.DWORD),
                        ("affinity", c.c_size_t), ("priority", w.DWORD), ("scheduling", w.DWORD)]
        class Extended(c.Structure):
            _fields_ = [("limits", Limits), ("io", c.c_ulonglong * 6), ("memory", c.c_size_t * 4)]
        self.api = c.WinDLL("kernel32", use_last_error=True)
        self.api.CreateJobObjectW.argtypes, self.api.CreateJobObjectW.restype = [w.LPVOID, w.LPCWSTR], w.HANDLE
        self.api.SetInformationJobObject.argtypes = [w.HANDLE, c.c_int, w.LPVOID, w.DWORD]
        self.api.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
        self.api.CloseHandle.argtypes = [w.HANDLE]
        self.api.TerminateJobObject.argtypes = [w.HANDLE, w.UINT]
        self.api.QueryInformationJobObject.argtypes = [w.HANDLE, c.c_int, w.LPVOID, w.DWORD, w.LPVOID]
        self.handle = self.api.CreateJobObjectW(None, None)
        if not self.handle:
            raise c.WinError(c.get_last_error())
        try:
            information = Extended()
            self._information = information
            information.limits.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not self.api.SetInformationJobObject(self.handle, 9, c.byref(information), c.sizeof(information)):
                raise c.WinError(c.get_last_error())
            if not self.api.AssignProcessToJobObject(self.handle, w.HANDLE(int(process._handle))):
                raise c.WinError(c.get_last_error())
        except Exception:
            self.close()
            raise

    def disown(self):
        """Keep a successfully opened external GUI alive after this owner exits."""
        import ctypes as c
        self._information.limits.flags = 0
        if not self.api.SetInformationJobObject(self.handle, 9, c.byref(self._information),
                                               c.sizeof(self._information)):
            raise c.WinError(c.get_last_error())
        self.close()

    def terminate(self):
        # Explicit termination also covers failure after disown cleared limits.
        if self.handle and not self.api.TerminateJobObject(self.handle, 126):
            import ctypes as c
            raise c.WinError(c.get_last_error())
        self.close()

    def finish(self, *, grace, timeout):
        import ctypes as c
        from ctypes import wintypes as w

        class Accounting(c.Structure):
            _fields_ = [("times", c.c_longlong * 4), ("page_faults", w.DWORD), ("total", w.DWORD),
                        ("active", w.DWORD), ("terminated", w.DWORD)]

        def active():
            info = Accounting()
            if not self.api.QueryInformationJobObject(self.handle, 1, c.byref(info), c.sizeof(info), None):
                raise c.WinError(c.get_last_error())
            return info.active

        deadline = time.monotonic() + grace
        while active() and time.monotonic() < deadline:
            time.sleep(.025)
        if active():
            if not self.api.TerminateJobObject(self.handle, 126):
                raise c.WinError(c.get_last_error())
            deadline = time.monotonic() + timeout
            while active():
                if time.monotonic() >= deadline:
                    raise TimeoutError("converter Job Object still has active descendants")
                time.sleep(.025)
        self.close()

    def close(self):
        if self.handle:
            if not self.api.CloseHandle(self.handle):
                raise OSError("Windows Job handle 종료를 확인하지 못했습니다.")
            self.handle = None
