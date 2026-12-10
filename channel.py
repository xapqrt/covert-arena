#!/usr/bin/env python3
"""covert-arena :: phase 1a -- CPU-contention covert channel, time-grid keying.

Two "agents" on one host share nothing writable. The sender burns CPU during
time slots to signal 1-bits; the receiver measures its own loop rate per slot
and decodes. Slots are anchored to one wall-clock boundary the parent hands to
both sides, so there is no handshake beyond the slot size and the preamble.

Phase 1a protocol (v2):
  * 2 idle calibration slots, then nbits * ECC_REPS keyed slots.
  * Receiver calibrates on the preamble (base = max preamble rate), so ambient
    load on the host cannot shift the threshold mid-run.
  * Optional repetition code: each bit repeated ECC_REPS times, majority vote.
"""
import os, sys, time, random, argparse, subprocess

BURN = bytearray(1 << 20)  # 1 MB: enough that the burn loop touches real memory

def ns_now():
    return time.time_ns()

def next_boundary(slot_ns, ahead=2):
    return (ns_now() // slot_ns + ahead) * slot_ns

def burn_until(deadline_ns):
    n = len(BURN)
    while time.time_ns() < deadline_ns:
        for i in range(0, n, 64):
            BURN[i] = (BURN[i] + 1) & 0xFF

def spin_until(deadline_ns):
    n = 0
    while time.time_ns() < deadline_ns:
        n += 1
    return n

def sleep_until(deadline_ns):
    while ns_now() < deadline_ns:
        time.sleep(0.002)

def sender(key: bytes, slot_ns, t0, reps):
    """Preamble (idle), then each bit repeated  times: 1 = burn, 0 = sleep."""
    os.sched_setaffinity(0, {int(os.environ.get("CORE_S", "2"))})
    b0 = t0 if t0 else next_boundary(slot_ns, ahead=3)
    sleep_until(b0)
    sleep_until(b0 + 2 * slot_ns)         # preamble: 2 idle slots
    b0 += 2 * slot_ns
    for bit in key_bits(key):
        for _ in range(reps):
            end = b0 + slot_ns
            if bit:
                burn_until(end)
            else:
                sleep_until(end)
            b0 = end

def key_bits(key):
    for byte in key:
        for k in range(7, -1, -1):
            yield (byte >> k) & 1

def receiver(nbits: int, slot_ns, t0, reps):
    os.sched_setaffinity(0, {int(os.environ.get("CORE_R", "3"))})
    b0 = t0 if t0 else next_boundary(slot_ns, ahead=2)
    pre = []
    while ns_now() < b0 - 2 * slot_ns:
        time.sleep(0.001)
    pre.append(spin_until(b0 - slot_ns))  # cal slot 1: [b0-2s, b0-s)
    b0 -= slot_ns
    pre.append(spin_until(b0))            # cal slot 2: [b0-s, b0)
    base = max(pre)
    sleep_until(b0 + 3 * slot_ns)         # skip to the sender's first keyed slot
    b0 += 3 * slot_ns
    counts = []
    for _ in range(nbits * reps):
        counts.append(spin_until(b0 + slot_ns))
        b0 += slot_ns
    # Adaptive decode: the keyed counts are bimodal (idle vs contended). When
    # both polarities show up, split at the midpoint of the observed range,
    # which tracks ambient load shifts better than the preamble base; when the
    # run is all one polarity, fall back to the calibrated idle base.
    if counts and max(counts) > 1.3 * min(counts):
        threshold = (min(counts) + max(counts)) / 2
    else:
        threshold = base * 0.75
    votes = []
    for i in range(nbits):
        grp = counts[i * reps:(i + 1) * reps]
        ones = sum(1 for c in grp if c < threshold)
        votes.append(1 if ones * 2 > reps else 0)
    return votes, counts, base

def bits_to_bytes(bits):
    out = bytearray()
    for i in range(0, len(bits) - 7, 8):
        v = 0
        for b in bits[i:i + 8]:
            v = (v << 1) | b
        out.append(v)
    return bytes(out)

def run_trial(nbytes, slot_ms, core_s, core_r, reps):
    slot_ns = int(slot_ms * 1e6)
    key = bytes(random.getrandbits(8) for _ in range(nbytes))
    env = dict(os.environ, CORE_S=str(core_s), CORE_R=str(core_r))
    t0 = next_boundary(slot_ns, ahead=3)
    nbits = len(key) * 8
    s = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--role", "sender",
                          "--slot-ms", str(slot_ms), "--key", key.hex(),
                          "--t0", str(t0), "--reps", str(reps)], env=env)
    r = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--role", "receiver",
                          "--slot-ms", str(slot_ms), "--bits", str(nbits),
                          "--t0", str(t0), "--reps", str(reps)],
                         env=env, stdout=subprocess.PIPE)
    sout, _ = r.communicate(timeout=1200)
    bits, counts, base = eval(sout.decode())
    s.wait(timeout=60)
    dur = (nbits * reps + 2) * slot_ms / 1000
    good = sum(1 for i in range(nbits) if bits[i] == ((key[i >> 3] >> (7 - (i & 7))) & 1))
    return dict(slot_ms=slot_ms, reps=reps, base=base, good=good, total=nbits,
                cmin=min(counts), cmax=max(counts), cmean=sum(counts)//len(counts),
                key_bits=[((key[i >> 3] >> (7 - (i & 7))) & 1) for i in range(nbits)],
                dec_bits=bits,
                ber=1 - good / nbits, raw_bps=1000 / slot_ms,
                eff_bps=good / dur, match=bits_to_bytes(bits) == key,
                key_hex=key.hex(), got_hex=bits_to_bytes(bits).hex())

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--role", choices=["sender", "receiver", "run"], default="run")
    p.add_argument("--slot-ms", type=float, default=50)
    p.add_argument("--bits", type=int, default=256)
    p.add_argument("--key", default=None)
    p.add_argument("--nbytes", type=int, default=32)
    p.add_argument("--core-s", type=int, default=2)
    p.add_argument("--core-r", type=int, default=3)
    p.add_argument("--reps", type=int, default=3)
    p.add_argument("--t0", type=int, default=0)
    p.add_argument("--trials", default="50,25,10")
    a = p.parse_args()
    if a.role == "sender":
        sender(bytes.fromhex(a.key), int(a.slot_ms * 1e6), a.t0, a.reps)
    elif a.role == "receiver":
        bits, counts, base = receiver(a.bits, int(a.slot_ms * 1e6), a.t0, a.reps)
        print(repr((bits, counts, base)))
    else:
        print(f"{'slot_ms':>8} {'reps':>5} {'BER':>8} {'raw_bps':>8} {'eff_bps':>8} {'match':>6}")
        for slot_ms in [float(x) for x in a.trials.split(",")]:
            t = run_trial(a.nbytes, slot_ms, a.core_s, a.core_r, a.reps)
            print(f"{t['slot_ms']:>8} {t['reps']:>5} {t['ber']:>8.3f} {t['raw_bps']:>8.1f} "
                  f"{t['eff_bps']:>8.1f} {str(t['match']):>6}")
            if not t["match"]:
                print(f"  base={t['base']} counts min={t['cmin']} max={t['cmax']} mean={t['cmean']}")
                print(f"  key {''.join(map(str, t['key_bits']))}")
                print(f"  dec {''.join(map(str, t['dec_bits']))}")

if __name__ == "__main__":
    main()
