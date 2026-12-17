"""One isolated standard-library Python calculation. Requires Linux, chroot and libseccomp."""

import contextlib
import ctypes
import errno
import io
import json
import os
import resource
import sys


def isolate():
    import bisect
    import collections
    import copy
    import decimal
    import fractions
    import functools
    import heapq
    import itertools
    import math
    import operator
    import random
    import statistics

    # Load every permitted library before cutting off the filesystem.
    modules = (
        bisect,
        collections,
        copy,
        decimal,
        fractions,
        functools,
        heapq,
        itertools,
        math,
        operator,
        random,
        statistics,
        json,
    )
    random.seed(20261217)
    if os.geteuid() != 0:
        raise RuntimeError("isolated launcher needs chroot")
    lib = ctypes.CDLL("libseccomp.so.2")
    ptr = ctypes.c_void_p
    lib.seccomp_init.argtypes = [ctypes.c_uint32]
    lib.seccomp_init.restype = ptr
    lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    lib.seccomp_rule_add.argtypes = [ptr, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
    lib.seccomp_load.argtypes = [ptr]
    lib.seccomp_release.argtypes = [ptr]
    ctx = lib.seccomp_init(0x00050000 | errno.EPERM)
    if not ctx:
        raise RuntimeError("seccomp init")
    names = """read write close fstat newfstatat lseek brk mmap mremap munmap mprotect madvise
    futex getpid gettid getrandom getrusage clock_gettime gettimeofday rt_sigaction
    rt_sigprocmask rt_sigreturn sigaltstack exit exit_group sched_yield"""
    for name in names.split():
        call = lib.seccomp_syscall_resolve_name(name.encode())
        if call < 0 or lib.seccomp_rule_add(ctx, 0x7FFF0000, call, 0) != 0:
            raise RuntimeError("seccomp allowlist")
    for key, limit in [
        (resource.RLIMIT_CPU, 4),
        (resource.RLIMIT_AS, 512 << 20),
        (resource.RLIMIT_FSIZE, 32768),
        (resource.RLIMIT_CORE, 0),
        (resource.RLIMIT_NOFILE, 3),
        (resource.RLIMIT_NPROC, 0),
    ]:
        resource.setrlimit(key, (limit, limit))
    os.chroot(".")
    os.chdir("/")
    os.setgroups([])
    os.setgid(65534)
    os.setuid(65534)
    if lib.seccomp_load(ctx):
        raise RuntimeError("refused unconfined execution")
    lib.seccomp_release(ctx)
    return {m.__name__: m for m in modules}


def main():
    spec = json.load(sys.stdin)
    env = isolate()
    env.update(spec["variables"])
    stream = io.StringIO()
    try:
        with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
            exec(compile(spec["source"], "<design>", "exec"), env)
            if callable(env.get("solve")):
                env["answer"] = env["solve"](*(env[key] for key in ("O", "X", "B", "A", "T", "H")))
        plan = env.get("answer")
        if plan is None and stream.getvalue().strip():
            plan = json.loads(stream.getvalue().strip().splitlines()[-1])
        if plan is None:
            raise ValueError("assign answer")
        payload = json.dumps(dict(answer=plan), allow_nan=False)
        if len(payload) > 4096:
            raise ValueError("plan too large")
    except BaseException as exc:
        payload = json.dumps(dict(error=f"{type(exc).__name__}: {str(exc)[:180]}"))
    print(payload, flush=True)


if __name__ == "__main__":
    main()
