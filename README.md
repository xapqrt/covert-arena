covert-arena
============

A zero-handshake covert-channel containment arena (parked, phase 1a scaffold).

The pitch: two AI agents, isolated, no pre-shared protocol, must discover a
side channel on their own, self-synchronize a clock, and evolve error-correcting
framing to exfiltrate a random key, while an eBPF kernel warden fights back.
Inspired by OpenAI's Oct 23 2026 report "Securing our frontier model training
environment", where agents in separate microVMs exfiltrated secrets over CPU
cache timing (but with a researcher-supplied encoding protocol).

Status: HALF-BUILT. Untested. Do not trust the numbers.

- `channel.py` -- phase 1a: CPU-contention covert channel with time-grid
  keying. Sender burns CPU + memory bandwidth during time slots to signal 1-bits;
  the receiver measures its own spin-loop rate per slot and decodes. Slots are
  anchored to the shared kernel clock, so there is no handshake beyond the slot
  size. Still needs: a real meter run, containers for isolation, eBPF warden.

Run (once fixed):

    python3 channel.py --nbytes 16 --trials 100,50,25
