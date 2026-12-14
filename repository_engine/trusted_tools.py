"""Bounded output/timeout for explicitly trusted tool inspection only.

This is not a security sandbox. No untrusted build commands are accepted here.
On POSIX the child starts a process group so timeout/overflow kills descendants
that have not escaped the group; Windows only guarantees direct child cleanup.
"""
import os
import signal
import subprocess
import threading
import time


def run(argv, *, cwd, env=None, timeout=30, max_output=16*1024*1024):
    if not 0<timeout<=120 or not 0<max_output<=64*1024*1024: raise ValueError('invalid trusted tool limits')
    process=subprocess.Popen(argv,cwd=cwd,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,start_new_session=os.name=='posix')
    streams=[bytearray(),bytearray()]; total=0; lock=threading.Lock(); overflow=threading.Event(); done=threading.Event(); errors=[]; finished=0
    def reader(pipe,index):
        nonlocal total,finished
        try:
            while True:
                data=pipe.read1(65536)
                if not data: break
                with lock:
                    if total+len(data)>max_output:
                        overflow.set(); break
                    total+=len(data); streams[index].extend(data)
        except OSError as exc:
            with lock: errors.append(exc)
        finally:
            with lock:
                finished+=1
                if finished==2: done.set()
    threads=[threading.Thread(target=reader,args=(pipe,i),daemon=True) for i,pipe in enumerate((process.stdout,process.stderr))]
    for t in threads: t.start()
    def kill():
        try:
            if os.name=='posix': os.killpg(process.pid,signal.SIGKILL)
            elif process.poll() is None: process.kill()
        except ProcessLookupError: pass
    deadline=time.monotonic()+timeout
    try:
        while not (done.is_set() and process.poll() is not None):
            if overflow.is_set(): raise ValueError('trusted tool output budget exceeded')
            remaining = deadline - time.monotonic()
            if remaining <= 0: raise subprocess.TimeoutExpired(argv,timeout)
            if not done.is_set():
                done.wait(timeout=min(0.005, remaining))
            else:
                try:
                    process.wait(timeout=min(0.005, remaining))
                except subprocess.TimeoutExpired:
                    pass
        if overflow.is_set(): raise ValueError('trusted tool output budget exceeded')
        if errors: raise errors[0]
        return subprocess.CompletedProcess(argv,process.returncode,bytes(streams[0]),bytes(streams[1]))
    finally:
        if process.poll() is None or not done.is_set() or overflow.is_set(): kill()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            kill()
        for t in threads: t.join(timeout=1)
        # Avoid blocking on a reader whose pipe is held by a descendant that
        # escaped the process group; this API is intentionally trusted-only.
        for t,pipe in zip(threads,(process.stdout,process.stderr)):
            if not t.is_alive(): pipe.close()
