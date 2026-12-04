# Requirements

To reprint the paper's tables from the shipped data: Python 3.10 or later and git; no Docker, build, network after
the clone, or account.

To run SWE-Fuzz:

- Linux x86-64 with cgroup v2 and Docker usable by your user; Python 3.12 on the host to run `swefuzz`; git; network
  during setup.
- Up to 16 cores per coverage round (on a host with fewer, pass `--cpus N` to `swefuzz rounds` and
  `swefuzz targeted`).
- 8 GB of memory per session and 24 GB per scoring container (a container killed at its cap is rerun once at twice
  the cap).
- 100 GB free under `work/` for the largest module (LLVM); the whole programs need more.
- An account for each agent you run ([README, Credentials](README.md#credentials)). Sessions reach only the model's
  API host.
