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


def settled(frames, label, age_us):
    """Three adjacent, agreeing stereo observations with slow shape growth.
    A small cropped fist entering at the edge is especially ambiguous.
    """
    if age_us < 60000 or len(frames) < 3 or frames[-1][0] - frames[0][0] > 41000:
        return False
    if any(v != label or q < 0.56 for _, v, q, _, _ in frames):
        return False
    _, _, q0, a0, w0 = frames[0]
    _, _, q1, a1, w1 = frames[1]
    _, _, q2, a2, w2 = frames[2]
    rock = label == ROCK
    if min(w2) < (60 if rock else 66) or sum(w2) < (132 if rock else 174):
        return False
    if q2 < (0.75 if rock else 0.62) or (q0 + q1 + q2) < (2.25 if rock else 1.90):
        return False
    # Compare the endpoints and also bound the middle value. A short
    # occlusion cannot be hidden by similar first/last foreground counts.
    if not (0.78 * a0 <= a2 <= (1.15 if rock else 1.25) * a0):
        return False
    if max(a0, a1, a2) > 1.30 * min(a0, a1, a2):
        return False
    return max(sum(w0), sum(w1), sum(w2)) <= (1.13 if rock else 1.18) * min(
        sum(w0), sum(w1), sum(w2)
    )


def entering(frames, label, age_us):
    """Only use a shorter observation when both views support the shape.
    Keep an unknown in history to distinguish it from a contradictory vote.
    """
    if age_us < 45000 or len(frames) < 3:
        return False
    (t0, v0, q0, a0, w0), (_, v1, q1, a1, w1), (t2, v2, q2, a2, w2) = list(frames)[-3:]
    if t2 - t0 > 41000 or v2 != label or v1 != label:
        return False
    # A confident V on two successive stereo pairs after a weaker V.
    # Mature area and a second finger in both views exclude narrow crops.
    if (
        label == SCISSORS
        and v0 == SCISSORS
        and q0 >= 0.46
        and min(q1, q2) >= 0.65
        and min(w1 + w2) >= 76
        and min(a1, a2) >= 1400
        and 0.92 * a1 <= a2 <= 1.08 * a1
        and 0.9 * sum(w1) <= sum(w2) <= 1.24 * sum(w1)
    ):
        return True
    if age_us < 60000:
        return False
    if label == PAPER:
        # Common transition: a wide but ambiguous contour, then two
        # unambiguous palms. Reject a V or a fist in the preceding frame.
        if v0 == PAPER and min(q0, q1, q2) >= 0.65 and min(sum(w1), sum(w2)) >= 280:
            return min(w1 + w2) >= 110 and 0.92 * a1 <= a2 <= 1.16 * a1
        return (
            v0 in (PAPER, -1)
            and min(q1, q2) >= 0.69
            and (
                q1 + q2 >= 1.70
                or (v0 == -1 and q1 + q2 >= 1.4 and 0.93 * a1 <= a2 <= 1.07 * a1)
            )
            and min(w0) >= 76
            and min(w1 + w2) >= 96
            and min(sum(w1), sum(w2)) >= 234
            and 0.84 * a1 <= a2 <= 1.16 * a1
            and 0.90 * sum(w1) <= sum(w2) <= 1.13 * sum(w1)
        )
    if v0 != label:
        return False
    if label == SCISSORS:
        # A V may still be translating in from the left. Both prongs must
        # separate from paper as the visible width grows.
        return (
            q0 >= 0.48
            and q1 >= 0.55
            and (q2 >= 0.65 or (q2 >= 0.61 and 0.97 * a1 <= a2 <= 1.06 * a1))
            and q2 >= q1 - 0.025
            and min(w2) >= 52
            and sum(w2) >= 148
            and min(w0) >= 38
            and 0.94 * a1 <= a2 <= 1.20 * a1
            and 0.92 * a0 <= a2 <= 1.30 * a0
            and 0.96 * sum(w1) <= sum(w2) <= 1.16 * sum(w1)
        )
    if label == ROCK:
        if (
            min(q0, q1, q2) >= 0.75
            and min(w2) >= 76
            and max(w2) <= 104
            and min(w1) >= 50
            and a2 >= 2350
        ):
            return 0.90 * a1 <= a2 <= 1.30 * a1 and max(w2) <= 1.25 * min(w2)
        if min(q0, q1, q2) >= 0.62 and q2 >= 0.80 and min(w2) >= 78 and a2 >= 2400:
            return (
                0.90 * a1 <= a2 <= 1.15 * a1
                and 0.9 * a0 <= a2 <= 1.30 * a0
                and max(map(sum, (w0, w1, w2))) <= 1.20 * min(map(sum, (w0, w1, w2)))
            )
        # At the left edge a second view of the fist can be truncated.
        # Require four strong agreeing pairs and a substantial silhouette.
        if (
            len(frames) < 4
            or t2 - frames[0][0] > 55000
            or a2 < 1950
            or min(w2) < 40
            or sum(w2) < 124
        ):
            return False
        return (
            all(v == ROCK and q >= 0.75 and min(w) >= 32 for _, v, q, a, w in frames)
            and max(a for _, v, q, a, w in frames)
            <= 1.31 * min(a for _, v, q, a, w in frames)
            and 0.91 * a1 <= a2 <= 1.11 * a1
            and max(sum(w) for _, v, q, a, w in frames)
            <= 1.22 * min(sum(w) for _, v, q, a, w in frames)
        )
    return False


class Duel:
    GO = 3000000
    GRACE = 32000  # At most two source frames straddling the cue.

    # All times are measured in camera microseconds. The original fist
    # mode remains available for evaluating the original calibration.
    def __init__(self, entry=True, fast=True):
        self.fast = entry and fast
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
        self.first_seen_us = None
        self.quick = deque(maxlen=4)
        self.fast_lock = False
        self.clear = self.early = 0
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
            # Human motion can lead the cue by a fraction of a frame.
            # A qualifying empty interval must immediately precede it.
            # Keep the true pre-cue timestamp. No votes before GO.
            if not present:
                self.early = 0
                self.arrival = None
                self.clear += 1
                self.ready = self.clear >= 6
            elif (
                self.fast
                and self.ready
                and self.early < 2
                and t >= self.GO - self.GRACE
            ):
                if not self.early:
                    self.arrival = self.t0 + t
                self.early += 1
                self.clear = 0
            else:
                self.clear = self.early = 0
                self.arrival = None
                self.ready = False
        elif self.GO - 600000 <= t:
            self.baseline.append((t, label if confidence >= 0.54 else -1))
            self.ready = (
                sum(1 for ts, v in self.baseline if v == ROCK and ts >= t - 170000) >= 4
            )

    def try_lock(self, seq, us, t, label, confidence, present, eligible, area, boxes):
        if self.entry:
            # Two occupied frames mark arrival, even if the silhouette
            # is not yet classifiable. A lone hot frame is not a throw.
            if not present:
                self.quick.clear()
                self.arrival = self.entry_us = None
                self.window.clear()
                return
            if self.entry_us is None:
                if self.arrival is None:
                    self.arrival = us
                    return
                self.entry_us = self.arrival
                if self.first_seen_us is None:
                    self.first_seen_us = self.arrival
        vote = label if eligible and confidence >= 0.54 else -1
        if vote in COUNTER and any(
            v in COUNTER and v != vote for _, v, _ in self.window
        ):
            self.window.clear()
        self.window.append((t, vote, area))
        quick = False
        if self.fast and eligible and boxes and len(boxes) == 2 and all(boxes):
            self.quick.append((us, label, confidence, area, (boxes[0][2], boxes[1][2])))
            if vote in COUNTER:
                age = us - self.entry_us
                recent = list(self.quick)[-3:]
                quick = settled(recent, vote, age) or entering(self.quick, vote, age)
                if self.entry_us != self.first_seen_us and age < 60000:
                    quick = False  # Re-establish stability after lost contact.
                if quick and vote == PAPER:
                    # A close V crossing the far border can briefly look
                    # as wide as a hand. Wait if the two-eye span recedes.
                    quick = sum(recent[-1][4]) >= 0.96 * sum(recent[0][4])
        else:
            self.quick.clear()
        needed = 5 if self.entry else 4
        if not quick and (
            vote not in COUNTER
            or sum(1 for ts, v, _ in self.window if ts >= t - 105000 and v == vote)
            < needed
        ):
            return
        if self.entry:
            # The leading edge of a palm or a V may look like a small fist.
            # Do not lock while the visible area is rapidly growing.
            if not quick and us - self.entry_us < (140000 if label == ROCK else 75000):
                return
            first = self.window[0][2] + self.window[1][2]
            last = self.window[-2][2] + self.window[-1][2]
            if not quick and not 0.71 * first <= last <= 1.23 * first:
                return
            # The scoring interval never overlaps the observations used to lock.
            self.final = t + 135000
            self.end = t + 485000
        elif t < self.GO + (850000 if label == ROCK else 90000):
            return
        self.fast_lock = quick
        self.choice = COUNTER[label]
        self.lock_label = label
        self.lock_seq = seq
        self.lock_us = us

    def update(
        self,
        seq,
        us,
        label,
        confidence,
        present=None,
        eligible=True,
        area=1,
        boxes=None,
    ):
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
                self.quick.clear()
                self.window.clear()
                self.arrival = None
                if self.choice is None:
                    self.entry_us = None
                if self.prev[1] < self.t0 + self.GO and self.entry:
                    self.ready = False
                if us - self.t0 < self.GO:
                    self.baseline.clear()
                    self.clear = self.early = 0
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
            self.try_lock(seq, us, t, label, confidence, present, eligible, area, boxes)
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
            "entry_ms": elapsed(self.first_seen_us),
            "fast_lock": self.fast_lock,
            "reaction_ms": round((self.lock_us - self.first_seen_us) / 1000, 1)
            if self.first_seen_us is not None and self.lock_us is not None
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
