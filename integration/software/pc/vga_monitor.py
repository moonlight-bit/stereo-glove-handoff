"""Measure one vga60.joints.v1 UDP stream on the receiving computer.

Use a new monitor window when the source restarts. Standard deviation describes
static jitter only if the hand is held still. PL and PC clocks are independent.
"""
import argparse
import json
import math
from pathlib import Path
import socket
import sys
import time


FINGERS = {'index': ('index',), 'middle': ('middle',), 'dual': ('index', 'middle')}


class _Sequence:
    """Unsigned 32-bit sequence. Late arrivals repair up to 1024 recent holes."""

    def __init__(self):
        self.last = None
        self.missing = self.duplicates = self.late = 0
        self.bits = self.span = 0

    def advance(self, number):
        step = 1 if self.last is None else (number-self.last) & 0xffffffff
        if 0 < step < 0x80000000:
            self.last = number
            self.missing += step-1
            self.span = min(self.span+step, 1024)
            self.bits = ((self.bits << min(step, 1024)) | 1) & ((1 << 1024)-1)
            return True
        age = (self.last-number) & 0xffffffff
        if age < self.span and self.bits & (1 << age):
            self.duplicates += 1
        else:
            self.late += 1
            if age < self.span:
                self.missing -= 1
                self.bits |= 1 << age
        return False


class _Metric:
    def __init__(self, start):
        self.last = start
        self.gap = self.mean = self.m2 = 0.
        self.count = 0
        self.initial = False

    def record(self, now, initial, value=0.):
        self.gap = max(self.gap, now-self.last)
        self.last = now
        self.count += 1
        self.initial |= initial
        delta = value-self.mean
        self.mean += delta/self.count
        self.m2 += delta*(value-self.mean)

    def hz(self, elapsed):
        return (self.count-int(self.initial))/elapsed if elapsed > 0 else 0.

    def gap_ms(self, end):
        return max(self.gap, end-self.last)*1000.

    def summary(self, elapsed, end):
        return dict(valid=self.count, valid_hz=self.hz(elapsed), max_gap_ms=self.gap_ms(end),
                    mean_deg=self.mean if self.count else None,
                    std_deg=math.sqrt(max(0., self.m2)/self.count) if self.count > 1 else None)


def _decode(packet):
    if isinstance(packet, (bytes, str)):
        packet = json.loads(packet)
    if not isinstance(packet, dict) or packet.get('kind') != 'vga60.joints.v1':
        raise ValueError('wrong protocol')
    for key, limit in (('seq', 2**32), ('source_frame_id', 2**32),
                       ('capture_boundary_timestamp_us', 2**64)):
        if type(packet[key]) is not int or not 0 <= packet[key] < limit:
            raise ValueError('invalid counter')
    names = FINGERS[packet['mode']]
    if not isinstance(packet['degrees'], dict):
        raise ValueError('invalid degrees')
    for name, x in packet['degrees'].items():
        if name not in names or type(x) not in (int, float) or not 0 <= x <= 180:
            raise ValueError('invalid angle or finger')
    return packet


class JointStats:
    """add(packet, now) accepts bytes or a dict with monotonic receipt seconds.

    Rate intervals are open at the first packet and closed at report time.
    Counts include the first packet. Gaps include initial and trailing silence.
    """

    def __init__(self, mode=None):
        if mode is not None and mode not in FINGERS:
            raise ValueError('unknown mode')
        self.mode = mode
        self.start = self.last = None
        self.invalid = self.packets = 0
        self.seq, self.source = _Sequence(), _Sequence()

    def add(self, packet, now):
        if not math.isfinite(now) or (self.last is not None and now < self.last):
            raise ValueError('Expected monotonic arrival time')
        try:
            doc = _decode(packet)
            if self.mode is not None and doc['mode'] != self.mode:
                raise ValueError('unexpected mode')
        except (KeyError, ValueError, TypeError, RecursionError):
            self.invalid += 1
            return None
        initial = self.start is None
        if initial:
            self.start, self.mode = now, doc['mode']
            self.fingers = {name: _Metric(now) for name in FINGERS[self.mode]}
            self.complete, self.fresh = _Metric(now), _Metric(now)
        self.packets += 1
        self.last = now
        new_seq = self.seq.advance(doc['seq'])
        new_frame = self.source.advance(doc['source_frame_id'])
        if new_seq and new_frame:
            self.fresh.record(now, initial)
            angles = doc['degrees']
            for name, value in angles.items():
                self.fingers[name].record(now, initial, value)
            if len(angles) == len(self.fingers):
                self.complete.record(now, initial)
        return doc

    def report(self, end=None):
        if self.start is None:
            raise ValueError('No valid packet')
        end = self.last if end is None else end
        if not math.isfinite(end) or end < self.last:
            raise ValueError('End precedes last receipt')
        elapsed = end-self.start
        return dict(mode=self.mode, elapsed_s=elapsed, packets=self.packets,
                    invalid=self.invalid, arrival_hz=(self.packets-1)/elapsed if elapsed else 0.,
                    seq_missing=self.seq.missing, seq_duplicates=self.seq.duplicates,
                    seq_late=self.seq.late, source_missing=self.source.missing,
                    source_duplicates=self.source.duplicates, source_late=self.source.late,
                    fresh=self.fresh.count, fresh_hz=self.fresh.hz(elapsed),
                    complete=self.complete.count, complete_hz=self.complete.hz(elapsed),
                    complete_max_gap_ms=self.complete.gap_ms(end),
                    per_finger={name: metric.summary(elapsed, end)
                                for name, metric in self.fingers.items()})


def receive(sock, seconds=10., wait=20., mode=None, sender=None, output=None):
    """Listen on a bound socket. output is an optional UTF-8 writable text stream."""
    if not (math.isfinite(seconds) and seconds >= 0 and math.isfinite(wait) and wait > 0):
        raise ValueError('Invalid duration')
    stats = JointStats(mode)
    deadline = time.perf_counter()+wait
    old_timeout = sock.gettimeout()
    try:
        while True:
            left = deadline-time.perf_counter()
            if left <= 0:
                break
            sock.settimeout(min(.5, left))
            try:
                data, addr = sock.recvfrom(65535)
            except socket.timeout:
                continue
            now = time.perf_counter()
            if now > deadline:
                break
            if sender is not None and addr[0] != sender:
                continue
            doc = stats.add(data, now)
            if doc is None:
                continue
            if stats.packets == 1:
                sender = addr[0]
                deadline = now+seconds if seconds else float('inf')
            if output is not None:
                row = dict(doc, pc_elapsed_s=now-stats.start, sender_ip=sender)
                output.write(json.dumps(row, separators=(',', ':'))+'\n')
    except KeyboardInterrupt:
        deadline = time.perf_counter()
    finally:
        sock.settimeout(old_timeout)
    if not stats.packets:
        raise TimeoutError('No matching UDP packets, invalid={}'.format(stats.invalid))
    return dict(stats.report(deadline), sender_ip=sender)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--bind', default='0.0.0.0')
    p.add_argument('--port', type=int, default=47001)
    p.add_argument('--sender', help='Accept only this source IPv4 address')
    p.add_argument('--mode', choices=sorted(FINGERS))
    p.add_argument('--seconds', type=float, default=10., help='Time after first packet, 0 until Ctrl+C')
    p.add_argument('--wait', type=float, default=20., help='Maximum seconds before first packet')
    p.add_argument('--jsonl', type=Path, help='New JSONL file, one line per accepted packet')
    args = p.parse_args()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind((args.bind, args.port))
            output = args.jsonl.open('x', encoding='utf-8') if args.jsonl else None
            try:
                print('Listening', sock.getsockname(), file=sys.stderr, flush=True)
                result = receive(sock, args.seconds, args.wait, args.mode, args.sender, output)
            finally:
                if output is not None:
                    output.close()
    except (ValueError, OverflowError, OSError) as exc:
        p.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
