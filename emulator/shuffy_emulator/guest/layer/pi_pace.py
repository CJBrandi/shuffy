"""Makes a Python program as slow as on the Pi, and tells the emulator how much memory it uses.

A thread looks how much the program has computed, and holds Python's lock for as long as the Pi would have
needed on top. That is waiting, not work, and a program that sleeps is not slowed down.
Every program is slowed by itself: the Pi has four cores.

`python pi_pace.py` prints how fast a computer is, in the unit of PI. Run on a real shuffy, it gives the number to put there.
"""

import ctypes
import os
import sys
import threading
import time

# Rounds of work() a second on one core of a Pi Zero 2 W. ESTIMATED: no Pi was measured. An Apple M4 does 38 times as much.
# Published figures leave a wide range: about 9 times by 7-zip (838 points; an M1 Pro has 5010), about 57 times by
# pystone (14000 a second on a Pi 3 B+ with 1.4 GHz and an older Python). Shuffy is Python, so this is nearer to pystone.
PI = 40_000
BUSY_S, IDLE_S = 0.001, 0.03       # how often to look
SWITCH_S = 0.001                    # how long a thread waits for Python's lock before it asks for it
MEMORY_S = 0.25


class _Thing:
    def __init__(self, n):
        self.n, self.next = n, None

    def add(self, k):
        self.n += k
        return self.n


def work(rounds: int):
    """What programs like Shuffy do: calls, attributes, lists, dicts and text."""
    seen, first = {}, _Thing(0)
    for i in range(rounds):
        thing = _Thing(i)
        first.next = thing
        for k in range(5):
            if first.next.add(k) % 3 == 0:
                seen[k] = seen.get(k, 0) + 1
        words = f"{i} playing {thing.n}".split(" ")
        if words[1] == "playing":
            seen[words[0][-1]] = [ord(c) for c in words[2]]
    return seen


def _meters():
    """used(): what this program has computed so far. own(): the same of the thread that asks. memory(): its bytes. hold(seconds): sleep, and no other
    thread may run. rest(seconds): sleep."""
    if sys.platform == "darwin":
        # Instructions, not time: a Mac moves a quiet program to a core that takes four times as long.
        libc, info, pid = ctypes.PyDLL(None), (ctypes.c_uint64 * 64)(), os.getpid()

        def rusage(field):
            if libc.proc_pid_rusage(pid, 4, info):      # rusage_info_v4: 16 bytes of uuid, then these
                return 0
            return info[field]

        class Event(ctypes.Structure):
            _fields_ = [("ident", ctypes.c_size_t), ("filter", ctypes.c_int16), ("flags", ctypes.c_uint16),
                        ("fflags", ctypes.c_uint32), ("data", ctypes.c_ssize_t), ("udata", ctypes.c_void_p)]

        def exact(libc):
            """A Mac that saves power lets every other sleep of a program in the background take up to 0.1 s longer."""
            queue, came = libc.kqueue(), Event()

            def sleep(seconds):
                timer = Event(1, -7, 0x11, 0x22, int(seconds * 1e6), None)      # EVFILT_TIMER, ADD | ONESHOT, USECONDS | CRITICAL
                if libc.kevent(queue, ctypes.byref(timer), 1, ctypes.byref(came), 1, None) < 0:
                    libc.usleep(int(min(seconds, 0.9) * 1e6))
            return sleep
        # A Mac in a virtual machine, such as GitHub's, may not count instructions. Then it is time after all.
        counts = rusage(31) > 0 and "SHUFFY_EMU_NO_COUNTER" not in os.environ
        used, own = (lambda: rusage(31)) if counts else time.process_time_ns, time.thread_time_ns
        if counts:
            mine = (ctypes.c_uint64 * 2)()          # instructions, cycles

            def own():
                try:
                    return 0 if libc.thread_selfcounts(1, mine, 16) else mine[0]
                except AttributeError:      # not a promised part of macOS. Without it, looking counts as work: little, here
                    return 0
        return used, own, lambda: rusage(9), exact(libc), exact(ctypes.CDLL(None))      # PyDLL keeps Python's lock, CDLL does not
    if sys.platform == "win32":
        # Windows counts processor time in steps of 16 ms, but cycles exactly.
        kernel, cycles = ctypes.PyDLL("kernel32"), ctypes.c_uint64()
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        me = ctypes.c_void_p(kernel.GetCurrentProcess())
        sizes = (ctypes.c_size_t * 10)()            # PROCESS_MEMORY_COUNTERS_EX: two 32-bit numbers, then 9 sizes

        def used():
            kernel.QueryProcessCycleTime(me, ctypes.byref(cycles))
            return cycles.value

        thread, mine = ctypes.c_void_p(-2), ctypes.c_uint64()       # GetCurrentThread()

        def own():
            kernel.QueryThreadCycleTime(thread, ctypes.byref(mine))
            return mine.value

        def memory():
            size = ctypes.sizeof(sizes)
            ctypes.c_uint32.from_buffer(sizes).value = size
            return sizes[9] if kernel.K32GetProcessMemoryInfo(me, sizes, size) else 0      # PrivateUsage
        return used, own, memory, lambda s: kernel.Sleep(int(s * 1000)), time.sleep

    page = os.sysconf("SC_PAGE_SIZE")

    def memory():
        with open("/proc/self/statm") as f:
            _, resident, shared, *_ = map(int, f.read().split())
        return (resident - shared) * page
    libc = ctypes.PyDLL(None)
    return time.process_time_ns, time.thread_time_ns, memory, lambda s: libc.usleep(int(min(s, 0.9) * 1e6)), time.sleep


def exact() -> bool:
    """Does this computer count what a program computes, whatever else it does? If not, a program can become much slower than on a Pi."""
    return sys.platform != "darwin" or _meters()[0] is not time.process_time_ns


def measure(seconds: float = 0.1) -> float:
    """How much a Pi computes in a second, in this computer's unit. The best of several tries: other programs are in the way.
    0 if this computer does not tell."""
    used, *_ = _meters()
    if sys.platform == "linux":
        # Here the unit is time, and a processor that mostly rests is slower than a busy one. A program that is held back
        # mostly rests, so the tries do as well, and the usual one counts.
        tries = []
        for _ in range(11):
            time.sleep(0.02)
            start = used()
            work(1000)
            tries.append(used() - start)
        return sorted(tries)[5] * PI / 1000
    best, until = 0.0, time.perf_counter() + seconds
    work(1000)
    while time.perf_counter() < until or (not best and time.perf_counter() < until + 2):
        start = used()
        work(4000)              # some milliseconds: a clock that lags a little must not make the best try too good
        spent = used() - start
        best = min(best or spent, spent) or best
    return best * PI / 4000


class Pace:
    def __init__(self, second: float, note: str = ""):
        """second: from measure(). note: the file that says how much memory this program uses."""
        self._second, self._note = second, note
        self._meter, self._mine, self._memory, self._hold, self._rest = _meters()
        if sys.platform == "win32":
            ctypes.WinDLL("winmm").timeBeginPeriod(1)       # or a sleep takes 16 ms
        self._used = 0.0                    # what was computed before this counts as well: starting Python
        self._cpu = 0.0
        self._debt = 0.0                    # seconds still to wait
        self._own = 0                       # what the thread that looks has used: no work of the program
        self._lock = threading.RLock()      # or two threads wait for the same. R: a signal may come in between

    def settle(self) -> float:
        """Wait for what was computed since the last time. Also before something leaves the program, or it would be early."""
        with self._lock:
            used, cpu = self._meter() - self._own, time.process_time()
            fresh, spent = used - self._used, cpu - self._cpu
            self._used, self._cpu = max(used, self._used), cpu
            pi_s = fresh / self._second
            self._debt += max(0.0, pi_s - spent)
            if self._debt > 0.001:
                # Threads that wait for the lock wake up to ask for it again and again. On Linux that counts as work of the
                # program, which would have to wait for it once more: up to 20 times as long as a Pi. So they ask once.
                sys.setswitchinterval(1)
                try:
                    while self._debt > 0.001:
                        start = time.perf_counter()
                        self._hold(self._debt)
                        # a busy computer wakes us late: that must not make the next piece of work free
                        self._debt = max(self._debt - (time.perf_counter() - start), -0.002)
                finally:
                    sys.setswitchinterval(SWITCH_S)
            return pi_s

    def run(self):
        pause, noted, told = BUSY_S, 0.0, -1
        while True:
            self._own = self._mine()
            pause = BUSY_S if self.settle() > 0.002 else min(IDLE_S, pause * 2)
            if self._note and time.monotonic() - noted > MEMORY_S:
                noted, now = time.monotonic(), self._memory()
                if abs(now - told) > 1 << 19:
                    told = now
                    try:
                        with open(self._note, "w") as f:
                            f.write(str(now))
                    except OSError:
                        pass
            self._rest(pause)


def slow_down(second: float, note: str = "") -> Pace:
    pace = Pace(second, note)
    sys.setswitchinterval(SWITCH_S)
    threading.Thread(target=pace.run, name="pi-pace", daemon=True).start()
    return pace


if __name__ == "__main__":
    speeds = []
    for _ in range(20):
        begin = time.perf_counter()
        work(20_000)
        speeds.append(20_000 / (time.perf_counter() - begin))
    print(f"{max(speeds):.0f} rounds a second; a Pi Zero 2 W is taken to do {PI}")
