import collections
import datetime
import math
import time


def di_to_word(vars):
    """Place a selected DI in a Modbus word using one-based SCADA bit numbers."""
    level = vars.level
    if isinstance(level, (list, tuple)):
        level = level[0] if level else None
    vars.result = int(bool(vars.dost and level == 1)) << (vars.bit - 1)


def bits_to_word(vars):
    """
    bits to 2 byte
    vars:
        b1..b32:bool
    """
    result = 0
    for i, bit in enumerate(
        [
            vars.b1,
            vars.b2,
            vars.b3,
            vars.b4,
            vars.b5,
            vars.b6,
            vars.b7,
            vars.b8,
            vars.b9,
            vars.b10,
            vars.b11,
            vars.b12,
            vars.b13,
            vars.b14,
            vars.b15,
            vars.b16,
            vars.b17 if hasattr(vars, "b17") else 0,
            vars.b18 if hasattr(vars, "b18") else 0,
            vars.b19 if hasattr(vars, "b19") else 0,
            vars.b20 if hasattr(vars, "b20") else 0,
            vars.b21 if hasattr(vars, "b21") else 0,
            vars.b22 if hasattr(vars, "b22") else 0,
            vars.b23 if hasattr(vars, "b23") else 0,
            vars.b24 if hasattr(vars, "b24") else 0,
            vars.b25 if hasattr(vars, "b25") else 0,
            vars.b26 if hasattr(vars, "b26") else 0,
            vars.b27 if hasattr(vars, "b27") else 0,
            vars.b28 if hasattr(vars, "b28") else 0,
            vars.b29 if hasattr(vars, "b29") else 0,
            vars.b30 if hasattr(vars, "b30") else 0,
            vars.b31 if hasattr(vars, "b31") else 0,
            vars.b32 if hasattr(vars, "b32") else 0,
        ]
    ):
        result += bit * 2**i
    vars.result = result


def bits_to_list(vars):
    """
    bits to 2 byte
    vars:
        b1..b32:bool
    """
    vars.result = [
        vars.b1,
        vars.b2,
        vars.b3,
        vars.b4,
        vars.b5,
        vars.b6,
        vars.b7,
        vars.b8,
        vars.b9,
        vars.b10,
        vars.b11,
        vars.b12,
        vars.b13,
        vars.b14,
        vars.b15,
        vars.b16,
    ]


def middle(vars):
    """
    бегущее среднее из MAX_VALUES значений
    STORED
        deque
    """
    if vars.resultIn == None:
        vars.resultIn = 0
    if not vars.deque:
        vars.deque = collections.deque(
            [vars.resultIn for r in range(vars.MAX_VALUES)], vars.MAX_VALUES
        )

    vars.deque.append(vars.resultIn)
    vars.resultOut = sum(vars.deque) / vars.MAX_VALUES


def mult(vars):
    """
    multiplicator
    arg.output = arg.input * arg.k
    """
    if vars.input is not None:
        if isinstance(vars.input, list):
            input = vars.input[0]
        else:
            input = vars.input
        vars.output = input * vars.k


def calc_di_frq(vars):
    """Count rising edges over window_sec and report pulses per minute.

    args: result_in=self.result_in, dost=self.dost, result=self.result,
          work=False, window_sec=60, prev_level=None, pulse_times=None.
    """
    window = vars.window_sec
    if window <= 0:
        raise ValueError("calc_frq: window_sec must be positive")

    level = vars.result_in
    if isinstance(level, (list, tuple)):
        level = level[0] if len(level) == 1 else None
    if not vars.dost or level not in (0, 1):
        vars.prev_level = None
        vars.pulse_times = None
        vars.result = 0.0
        vars.work = False
        return

    now = time.monotonic()
    pulses = vars.pulse_times
    if pulses is None:
        pulses = vars.pulse_times = collections.deque()
    while pulses and pulses[0] <= now - window:
        pulses.popleft()
    if vars.prev_level == 0 and level == 1:
        pulses.append(now)
    vars.prev_level = level
    vars.result = len(pulses) * 60.0 / window
    vars.work = vars.result > 0


def calc_ai_frq(vars):
    """Estimate feeds per minute from conveyor starts above the speed threshold."""
    ai = vars.result_in
    if isinstance(ai, (list, tuple)):
        ai = ai[0] if ai else None
    if not vars.dost or not isinstance(ai, (int, float)) or not math.isfinite(ai):
        vars.pulse_times = None
        vars.move = False
        vars.max_ai_temp = vars.max_ai = None
        vars.result = 0.0
        vars.work = False
        return

    now = time.monotonic()
    pulses = vars.pulse_times
    if pulses is None:
        pulses = vars.pulse_times = collections.deque(maxlen=20)
    while pulses and now - pulses[0] > vars.window_sec:
        pulses.popleft()

    if ai > vars.threshold:
        if not vars.move:
            pulses.append(now)
            vars.max_ai_temp = ai
        else:
            vars.max_ai_temp = max(vars.max_ai_temp, ai)
        vars.move = True
    elif vars.move:
        vars.max_ai = vars.max_ai_temp
        vars.move = False

    count = len(pulses)
    if not count:
        freq = 0.0
    elif count == 1:
        freq = 60.0 / max(60.0, now - pulses[0])
    else:
        span = pulses[-1] - pulses[0]
        period = span / (count - 1)
        # Once the next pulse is overdue, include the waiting time.
        if period > 0 and now - pulses[-1] <= period:
            freq = 60.0 / period
        else:
            elapsed = now - pulses[0]
            freq = count * 60.0 / elapsed if elapsed > 0 else 0.0
    vars.result = freq
    vars.work = freq > 0


def current_second(vars):
    """
    return current second
    """
    vars.result = datetime.datetime.now().second
