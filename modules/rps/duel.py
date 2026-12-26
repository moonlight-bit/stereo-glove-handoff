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
    GO = 3000000

    # All times are measured in camera microseconds. The original fist
    # mode remains available for evaluating the original calibration.
    def __init__(self, entry=True):
        self.entry = entry
        self.t0 = None
        self.round = 0
        self.scores = {"human": 0, "draw": 0, "machine": 0, "void": 0}
        self.ready = False
        self.prev = None
        self.gaps = 0
        self.last_result = None
        self.entry_us = None

    def start(self):
        if self.t0 is not None or self.prev is None:
            return False
        self.round += 1
        self.t0 = self.prev[1]
        self.choice = self.lock_label = self.lock_us = self.lock_seq = None
        self.entry_us = self.arrival = None
        self.clear = 0
        self.window = deque(maxlen=7 if self.entry else 6)
        self.votes = []
        self.gaps_before = self.gaps
        self.ready = False
        self.baseline = deque(maxlen=10)
        self.last_result = None
        self.deadline = self.GO + (2300000 if self.entry else 1070000)
        self.final = self.GO + (2450000 if self.entry else 1120000)
        self.end = self.GO + (2450000 if self.entry else 1510000)
        return True

    def prepare(self, t, label, confidence, present):
        if self.entry:
            self.clear = 0 if present else self.clear + 1
            self.ready = self.clear >= 6
        elif self.GO - 600000 <= t:
            self.baseline.append((t, label if confidence >= 0.54 else -1))
            self.ready = (
                sum(1 for ts, v in self.baseline if v == ROCK and ts >= t - 170000) >= 4
            )

    def try_lock(self, seq, us, t, label, confidence, present, eligible, area):
        if self.entry:
            # Two occupied frames mark arrival, even if the silhouette
            # is not yet classifiable. A lone hot frame is not a throw.
            if not present:
                self.arrival = self.entry_us = None
                self.window.clear()
                return
            if self.entry_us is None:
                if self.arrival is None:
                    self.arrival = us
                    return
                self.entry_us = self.arrival
        vote = label if eligible and confidence >= 0.54 else -1
        if vote in COUNTER and any(
            v in COUNTER and v != vote for _, v, _ in self.window
        ):
            self.window.clear()
        self.window.append((t, vote, area))
        needed = 5 if self.entry else 4
        if (
            vote not in COUNTER
            or sum(1 for ts, v, _ in self.window if ts >= t - 105000 and v == vote)
            < needed
        ):
            return
        if self.entry:
            # The leading edge of a palm or a V may look like a small fist.
            # Do not lock while the visible area is rapidly growing.
            if us - self.entry_us < (140000 if label == ROCK else 75000):
                return
            first = self.window[0][2] + self.window[1][2]
            last = self.window[-2][2] + self.window[-1][2]
            if not 0.71 * first <= last <= 1.23 * first:
                return
            # The scoring interval never overlaps the observations used to lock.
            self.final = t + 135000
            self.end = t + 485000
        elif t < self.GO + (850000 if label == ROCK else 90000):
            return
        self.choice = COUNTER[label]
        self.lock_label = label
        self.lock_seq = seq
        self.lock_us = us

    def update(self, seq, us, label, confidence, present=None, eligible=True, area=1):
        if present is None:
            present = label in COUNTER
        stale = False
        if self.prev is not None:
            jump = (seq - self.prev[0]) & 0xFFFFFFFF
            if us <= self.prev[1] or not 0 < jump < 2**31:
                raise ValueError("non-monotonic camera token")
            self.gaps += jump - 1
            if self.t0 is not None and (jump != 1 or us - self.prev[1] > 36000):
                stale = us - self.prev[1] > 120000 and self.prev[1] < self.t0 + self.GO
                self.window.clear()
                self.arrival = None
                if self.choice is None:
                    self.entry_us = None
                if self.prev[1] < self.t0 + self.GO and self.entry:
                    self.ready = False
                if us - self.t0 < self.GO:
                    self.baseline.clear()
                    self.clear = 0
        self.prev = (seq, us)
        if self.t0 is None:
            return "result" if self.last_result else "idle"
        t = us - self.t0
        if t < self.GO:
            self.prepare(t, label, confidence, present)
            return "count"
        if stale:
            self.ready = False
        if self.ready and self.choice is None and t <= self.deadline:
            self.try_lock(seq, us, t, label, confidence, present, eligible, area)
        if self.final <= t < self.end:
            self.votes.append(label if present and confidence >= 0.50 else -1)
        if not self.ready and self.entry:
            self.end = self.GO + 160000
        if t < self.end:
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
                else "empty"
                if self.entry and self.entry_us is None
                else "late"
                if self.choice is None
                else "unclear"
            )
        )

        def elapsed(stamp):
            return (
                None if stamp is None else round((stamp - self.t0 - self.GO) * 0.001, 1)
            )

        self.last_result = {
            "round": self.round,
            "winner": winner,
            "human": valid,
            "machine": self.choice,
            "predicted": self.lock_label,
            "reason": reason,
            "lock_seq": self.lock_seq,
            "lock_ms": elapsed(self.lock_us),
            "entry_ms": elapsed(self.entry_us),
            "reaction_ms": round((self.lock_us - self.entry_us) / 1000, 1)
            if self.entry_us is not None and self.lock_us is not None
            else None,
            "final_ms": (self.final - self.GO) // 1000
            if self.choice is not None
            else None,
            "gaps": self.gaps - self.gaps_before,
            "votes": len(self.votes),
            "recognized": recognized,
            "score": self.scores.copy(),
        }
        self.t0 = None
        return "result"
