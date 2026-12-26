"""Capture-clock rules. Choices lock permanently before the scoring interval."""

from collections import deque

# 0 rock, 1 scissors, 2 paper. A counter wins against its successor mod 3.
ROCK, SCISSORS, PAPER = range(3)
COUNTER = (PAPER, ROCK, SCISSORS)


def outcome(machine, human):
    if human not in COUNTER or machine not in COUNTER:
        return "void"
    if machine == human:
        return "draw"
    return "machine" if COUNTER[human] == machine else "human"


class Duel:
    # Relative to first accepted source frame. Show the command at 3 s.
    GO = 3000000
    DEADLINE = GO + 1070000
    FINAL = GO + 1120000
    END = GO + 1510000

    def __init__(self):
        self.t0 = None
        self.round = 0
        self.scores = {"human": 0, "draw": 0, "machine": 0, "void": 0}
        self.ready = None
        self.prev = None
        self.last = None
        self.gaps = 0
        self.last_result = None

    def start(self):
        if self.t0 is not None or self.prev is None:
            return False
        self.round += 1
        self.t0 = self.prev[1]
        self.choice = self.lock_label = self.lock_us = self.lock_seq = None
        self.window = deque(maxlen=6)
        self.votes = []
        self.gaps_before = self.gaps
        self.ready = False
        self.baseline = deque(maxlen=10)
        self.last_result = None
        return True

    def update(self, seq, us, label, confidence):
        if self.prev is not None:
            jump = (seq - self.prev[0]) & 0xFFFFFFFF
            if us <= self.prev[1] or not 0 < jump < 2**31:
                raise ValueError("non-monotonic camera token")
            self.gaps += jump - 1
            if self.t0 is not None and (jump != 1 or us - self.prev[1] > 36000):
                self.window.clear()
                if us - self.t0 < self.GO:
                    self.baseline.clear()
        self.prev = (seq, us)
        self.last = label
        if self.t0 is None:
            return "result" if self.last_result else "idle"
        t = us - self.t0
        if self.GO - 600000 <= t < self.GO:
            self.baseline.append((t, label if confidence >= 0.54 else -1))
            self.ready = (
                sum(
                    1 for stamp, v in self.baseline if v == ROCK and stamp >= t - 170000
                )
                >= 4
            )
        if (
            t >= self.GO
            and self.choice is None
            and (not self.baseline or self.baseline[-1][0] < self.GO - 120000)
        ):
            self.ready = False
        if t < self.GO:
            return "count"
        if self.ready and self.choice is None and t <= self.DEADLINE:
            vote = label if confidence >= 0.54 else -1
            if vote in COUNTER and any(
                v in COUNTER and v != vote for _, v in self.window
            ):
                self.window.clear()
            self.window.append((t, vote))
            # Four consistent decisions from up to six consecutive camera
            # samples. Unknowns may be present, conflicting labels reset it.
            stable = (
                vote in COUNTER
                and sum(1 for ts, v in self.window if ts >= t - 95000 and v == vote)
                >= 4
            )
            # Wait longer before deciding that the opening fist really is rock.
            if (
                stable
                and label in COUNTER
                and t >= self.GO + (850000 if label == ROCK else 90000)
            ):
                self.choice = COUNTER[label]
                self.lock_label = label
                self.lock_seq = seq
                self.lock_us = us
        if self.FINAL <= t < self.END:
            self.votes.append(label if confidence >= 0.50 else -1)
        if t < self.END:
            return "reveal" if self.choice is not None else "throw"
        valid = max(COUNTER, key=self.votes.count)
        recognized = sum(v in COUNTER for v in self.votes)
        if recognized < 12 or self.votes.count(valid) < 0.75 * recognized:
            valid = None
        winner = outcome(self.choice, valid)
        self.scores[winner] += 1
        reason = (
            ""
            if winner != "void"
            else (
                "ready"
                if not self.ready
                else "late"
                if self.choice is None
                else "unclear"
            )
        )
        self.last_result = {
            "round": self.round,
            "winner": winner,
            "human": valid,
            "machine": self.choice,
            "predicted": self.lock_label,
            "reason": reason,
            "lock_seq": self.lock_seq,
            "lock_ms": None
            if self.lock_us is None
            else round((self.lock_us - self.t0 - self.GO) * 0.001, 1),
            "gaps": self.gaps - self.gaps_before,
            "votes": len(self.votes),
            "recognized": recognized,
            "score": self.scores.copy(),
        }
        self.t0 = None
        return "result"
