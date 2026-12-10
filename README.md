covert-arena
============

A zero-handshake covert-channel containment arena (phase 1a: the channel meter).

The pitch: two AI agents, isolated, no pre-shared protocol, must discover a
side channel on their own, self-synchronize a clock, and evolve error-correcting
framing to exfiltrate a random key, while an eBPF kernel warden fights back.
Inspired by OpenAI's Oct 23 2026 report "Securing our frontier model training
environment", where agents in separate microVMs exfiltrated secrets over CPU
cache timing (but with a researcher-supplied encoding protocol).

Status: phase 1a WORKS. `channel.py` builds a CPU-contention covert channel
with time-grid keying and measures it end to end. Measured on a 4-vCPU cloud
VM (2026-12-10), 16-byte random key, clean runs:

| slot (ms) | repetitions | BER   | effective throughput |
|-----------|-------------|-------|----------------------|
| 100       | 1           | 0.000 | 9.8 bit/s            |
| 50        | 1           | 0.000 | 19.7 bit/s           |
| 25        | 1           | 0.000 | 39.4 bit/s           |
| 100       | 3           | 0.000 | 3.3 bit/s            |
| 50        | 3           | 0.000 | 6.6 bit/s            |

Phase 1a protocol (v2):

- The parent picks ONE wall-clock boundary and hands it to both sides, so
  synchronization needs no handshake beyond the slot size.
- Sender: 2 idle calibration slots, then every bit repeated `--reps` times;
  a 1-bit burns CPU for the whole slot, a 0-bit sleeps through it. The idle
  side must actually sleep: any busy-wait keeps the core just as loaded as
  the burn and erases the signal.
- Receiver: calibrates on the preamble, then measures its own spin rate per
  slot and majority-votes each bit group. Decode is adaptive: with both
  polarities present it splits at the midpoint of the observed count range
  (tracks ambient load); with one polarity only it falls back to the
  calibrated idle base.

What the meter run taught us (all three were real bugs in v1):

1. Mixing clock domains hangs the channel. Slot boundaries came from
   `time.time_ns()` but the spin/burn loops compared against
   `time.monotonic()` (seconds since boot), so every deadline looked
   infinitely far away. Both loops now compare wall clock to wall clock.
2. A busy-spinning sender is invisible. The v1 sender busy-waited before the
   first slot and yield-looped through 0-bits, so the core was equally loaded
   during 1s and 0s and the receiver decoded all zeros. A real 0-bit sleeps.
3. Each side anchoring its own boundary shifts the whole message by one slot.
   One boundary, computed once, passed to both.

On the reference VM the signal is same-core CPU contention: sender and
receiver pinned to one logical core with `--core-s 2 --core-r 2`. Cross-core
(pinned to different logical cores) showed no measurable contention through
the container's scheduler, so same-core is the default test configuration.

Still to build (the rest of the arena): container-based isolation instead of
shared-core pinning, the eBPF warden that detects and suppresses the channel,
and a phase where the agents share no protocol and must evolve one.

Run:

    python3 channel.py --nbytes 16 --trials 100,50,25 --core-s 2 --core-r 2 --reps 1
    python3 channel.py --nbytes 16 --trials 100,50 --core-s 2 --core-r 2 --reps 3

MIT licensed.
