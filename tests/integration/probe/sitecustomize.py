"""Measurement only, for a draft PR. It does not change a limit or a rule.

Python loads this file at start, from ``PYTHONPATH``. It writes to ``/ckprobe-out``, not
to the container log, so the log gate reads the same records as before.

- ``GC``: each garbage collection of 50 ms or more, and each full one.
- ``STEP``: each step of the event loop of 100 ms or more, and each step of the Home
  Keeper sync of 20 ms or more, with the time in collections and the CPU time.
- ``STACK``: with ``CKPROBE_SAMPLE=1``, where such a step was, each 5 ms.
- ``ALLOC``: at each full collection, which code ran at the small collections since the
  last one. A small collection comes after 2000 new objects, so this shows who makes
  them. ``MIDDLE`` gives the same count at each middle collection.
"""

import asyncio.base_events as base_events
import asyncio.events as events
import atexit
import collections
import contextlib
import gc
import os
import sys
import threading
import time

_OUT = open(f"/ckprobe-out/probe-{os.getpid()}.txt", "a", buffering=1)  # noqa: SIM115
_MAIN = threading.main_thread().ident
_gcs = collections.deque(maxlen=400)  # (start, end, generation, thread)
_alloc = collections.Counter()
_gc_start = 0.0
_gc_count = (0, 0, 0)
_step = {"handle": None, "start": 0.0}
_samples = []


def _write(text):
    with contextlib.suppress(ValueError):
        _OUT.write(text + "\n")


def _keeper_frames(frame, limit=7):
    out = []
    while frame is not None and len(out) < limit:
        code = frame.f_code
        if "custom_components" in code.co_filename:
            path = "/".join(code.co_filename.split("/")[-2:])
            out.append(f"{path}:{code.co_name}:{frame.f_lineno}")
        frame = frame.f_back
    return out


def _label():
    """The code that the event loop runs now, by the name of its coroutine."""
    if threading.get_ident() != _MAIN:
        return f"thread {threading.current_thread().name.rstrip('0123456789_-')}"
    handle = _step["handle"]
    if handle is None:
        return "main, no step"
    callback = getattr(handle, "_callback", None)
    task = getattr(callback, "__self__", None)
    coro = getattr(task, "get_coro", lambda: None)()
    name = getattr(coro, "__qualname__", None)
    return name or getattr(callback, "__qualname__", type(callback).__name__)


def _on_gc(phase, info):
    global _gc_start, _gc_count
    generation = info["generation"]
    if phase == "start":
        _gc_count = gc.get_count()
        _alloc[_label()] += 1
        _gc_start = time.perf_counter()
        return
    end = time.perf_counter()
    took = end - _gc_start
    thread = threading.current_thread().name
    if took >= 0.001:
        _gcs.append((_gc_start, end, generation, thread))
    if took >= 0.05 or generation == 2:
        _write(
            f"GC gen={generation} ms={took * 1000:.0f} start={_gc_start:.3f} "
            f"end={end:.3f} epoch={time.time():.3f} thread={thread} "
            f"count={_gc_count} collected={info['collected']} "
            f"in={_label()} "
            f"frames={_keeper_frames(sys._getframe())}"
        )
    if generation == 1:
        _write(
            f"MIDDLE epoch={time.time():.3f} ms={took * 1000:.0f} small collections "
            f"since the last full one: {sum(_alloc.values())} in={_label()}"
        )
    if generation == 2:
        total = sum(_alloc.values())
        top = ", ".join(f"{n} {c}" for n, c in _alloc.most_common(12))
        _write(f"ALLOC small collections since the last full one: {total}: {top}")
        _alloc.clear()


_run_handle = events.Handle._run


def _run(self):
    _step["handle"] = self
    _samples.clear()
    cpu, process = time.thread_time(), time.process_time()
    start = _step["start"] = time.perf_counter()
    try:
        return _run_handle(self)
    finally:
        end = time.perf_counter()
        took = end - start
        if took >= 0.02:
            _report(self, start, end, cpu, process)
        _step["handle"] = None


def _report(handle, start, end, cpu, process):
    text = base_events._format_handle(handle)
    if end - start < 0.1 and "async_pass" not in text:
        return
    cpu, process = time.thread_time() - cpu, time.process_time() - process
    inside = [g for g in _gcs if g[1] > start and g[0] < end]
    pause = sum(min(g[1], end) - max(g[0], start) for g in inside)
    parts = [f"gen{g[2]}:{(g[1] - g[0]) * 1000:.0f}ms:{g[3]}" for g in inside]
    _write(
        f"STEP ms={(end - start) * 1000:.0f} gc_ms={pause * 1000:.0f} "
        f"rest_ms={(end - start - pause) * 1000:.0f} main_cpu_ms={cpu * 1000:.0f} "
        f"process_cpu_ms={process * 1000:.0f} start={start:.3f} end={end:.3f} "
        f"epoch={time.time():.3f} gc={parts} {text[:230]}"
    )
    for stack, count in collections.Counter(_samples).most_common(6):
        _write(f"STACK {count} x {stack}")


events.Handle._run = _run
gc.callbacks.append(_on_gc)


def _sample():
    while True:
        time.sleep(0.005)
        if _step["handle"] is None or time.perf_counter() - _step["start"] < 0.015:
            continue
        frame = sys._current_frames().get(_MAIN)
        if frame is None:
            continue
        leaf = f"{frame.f_code.co_filename.split('/')[-1]}:{frame.f_code.co_name}"
        _samples.append(f"{leaf} in {' < '.join(_keeper_frames(frame, 5))}")


if os.environ.get("CKPROBE_SAMPLE") == "1":
    threading.Thread(target=_sample, daemon=True, name="ckprobe").start()

_write(f"START python={sys.version.split()[0]} threshold={gc.get_threshold()}")


def _still_small():
    """Write the count again each 5 s, so the last one shows how near a full one is."""
    while True:
        time.sleep(5)
        _write(
            f"NEAR epoch={time.time():.3f} small collections since the last full one: "
            f"{sum(_alloc.values())}"
        )


threading.Thread(target=_still_small, daemon=True, name="ckprobe-near").start()
atexit.register(lambda: _write(f"END stats={gc.get_stats()}"))
