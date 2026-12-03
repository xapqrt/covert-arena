#!/usr/bin/env python3
"""covert-arena :: phase 1a -- CPU-contention covert channel, time-grid keying.

Two "agents" on one host share nothing writable. The sender burns CPU+memory
bandwidth during time slots to signal 1-bits; the receiver measures its own
loop rate per slot and decodes. Slots are anchored to the shared kernel clock,
so both sides sync with zero handshake beyond knowing the slot size.
"""
import os, sys, time, random, argparse, subprocess

BURN = bytearray(1 << 16)

def ns_now():
    return time.time_ns()

def next_boundary(slot_ns, ahead=2):
    return (ns_now() // slot_ns + ahead) * slot_ns

def burn_until(deadline_ns):
    end = deadline_ns / 1e9
    n = len(BURN)
    while time.monotonic() < end:
        for i in range(0, n, 64):
            BURN[i] = (BURN[i] + 1) & 0xFF

def spin_until(deadline_ns):
    end = deadline_ns / 1e9
    n = 0
    while time.monotonic() < end:
        n += 1
    return n

def sender(key: bytes, slot_ns):
    os.sched_setaffinity(0, {int(os.environ.get("CORE_S", "2"))})
    nb = len(key) * 8
    b0 = next_boundary(slot_ns, ahead=3)
    while ns_now() < b0:
        pass
    for i in range(nb):
        bit = (key[i >> 3] >> (7 - (i & 7))) & 1
        end = b0 + (i + 1) * slot_ns
        if bit:
            burn_until(end)
        else:
            while ns_now() < end:
                time.sleep(0)

def receiver(nbits: int, slot_ns):
    os.sched_setaffinity(0, {int(os.environ.get("CORE_R", "3"))})
    b0 = next_boundary(slot_ns, ahead=2)
    counts = []
    while ns_now() < b0 - slot_ns:
        time.sleep(0.001)
    base = spin_until(b0)
    threshold = base * 0.85
    bits = []
    for i in range(nbits):
        end = b0 + (i + 1) * slot_ns
        counts.append(spin_until(end))
        bits.append(1 if counts[-1] < threshold else 0)
    return bits, counts, base

def bits_to_bytes(bits):
    out = bytearray()
    for i in range(0, len(bits) - 7, 8):
        v = 0
        for b in bits[i:i + 8]:
            v = (v << 1) | b
        out.append(v)
    return bytes(out)

def run_trial(nbytes, slot_ms, core_s, core_r):
    slot_ns = int(slot_ms * 1e6)
    key = bytes(random.getrandbits(8) for _ in range(nbytes))
    env = dict(os.environ, CORE_S=str(core_s), CORE_R=str(core_r))
    s = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--role", "sender",
                          "--slot-ms", str(slot_ms), "--key", key.hex()], env=env)
    r = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--role", "receiver",
                          "--slot-ms", str(slot_ms), "--bits", str(len(key) * 8)],
                         env=env, stdout=subprocess.PIPE)
    sout, _ = r.communicate(timeout=600)
    bits, counts, base = eval(sout.decode())
    s.wait(timeout=60)
    got = bits_to_bytes(bits)
    good = sum(1 for i in range(len(key) * 8) if bits[i] == ((key[i >> 3] >> (7 - (i & 7))) & 1))
    dur = (len(key) * 8) * slot_ms / 1000
    return dict(slot_ms=slot_ms, base=base, good=good, total=len(key) * 8,
                ber=1 - good / (len(key) * 8), raw_bps=1000 / slot_ms,
                eff_bps=good / dur, match=got == key,
                got_hex=got.hex(), key_hex=key.hex(), counts=counts)

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--role", choices=["sender", "receiver", "run"], default="run")
    p.add_argument("--slot-ms", type=float, default=50)
    p.add_argument("--bits", type=int, default=256)
    p.add_argument("--key", default=None)
    p.add_argument("--nbytes", type=int, default=32)
    p.add_argument("--core-s", type=int, default=2)
    p.add_argument("--core-r", type=int, default=3)
    p.add_argument("--trials", default="50,25,10")
    a = p.parse_args()
    if a.role == "sender":
        sender(bytes.fromhex(a.key), int(a.slot_ms * 1e6))
    elif a.role == "receiver":
        bits, counts, base = receiver(a.bits, int(a.slot_ms * 1e6))
        print(repr((bits, counts, base)))
    else:
        print(f"{'slot_ms':>8} {'BER':>8} {'raw_bps':>8} {'eff_bps':>8} {'match':>6}")
        for slot_ms in [float(x) for x in a.trials.split(",")]:
            t = run_trial(a.nbytes, slot_ms, a.core_s, a.core_r)
            print(f"{t['slot_ms']:>8} {t['ber']:>8.3f} {t['raw_bps']:>8.1f} "
                  f"{t['eff_bps']:>8.1f} {str(t['match']):>6}")
            if not t["match"]:
                print(f"  key {t['key_hex']}\n  got {t['got_hex']}  base={t['base']}")

if __name__ == "__main__":
    main()
