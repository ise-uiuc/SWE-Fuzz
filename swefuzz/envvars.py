"""The harness's own SWEFUZZ_ environment variables, told apart from the host's settings that share the prefix.

The prefix names three kinds of variable. The host's settings (SWEFUZZ_TOOLCHAIN, SWEFUZZ_IMAGE, SWEFUZZ_REPO, the
gateway key SWEFUZZ_GATEWAY_KEY, ...) are read where they are set and never passed on. WIRING is how the harness wires
a session or a scoring run (harness_entry's run_cli, the budget hooks, the CLI-coverage preload, the measurement
lock): a tests container gets these from its caller's environment (sandbox.py). SESSION adds the job, worker, memory
and coverage settings: a session's CLI inherits these from its driver (agents/chat.py). Neither gets any other
SWEFUZZ_ variable.
"""
from __future__ import annotations

WIRING = frozenset({
    "SWEFUZZ_BINARY", "SWEFUZZ_CLI_ENV", "SWEFUZZ_ENTRY", "SWEFUZZ_LANG", "SWEFUZZ_IN_SANDBOX",   # harness_entry
    "SWEFUZZ_COLLECTED", "SWEFUZZ_ENTRY_LOG", "SWEFUZZ_GCOV_TREE", "SWEFUZZ_MEASURE_LOCKED",     # a measured run
    "SWEFUZZ_UPSTREAM_EXTRA_COV", "SWEFUZZ_COV_CACHE", "SWEFUZZ_EVENTS",
    "SWEFUZZ_CLI_BINS", "SWEFUZZ_CLI_GCOV", "SWEFUZZ_CLI_LOG", "SWEFUZZ_CLI_DESC",              # native/cli_gcov.c
    "SWEFUZZ_MAX_CALLS", "SWEFUZZ_CMD_TIMEOUT_S", "SWEFUZZ_CMD_TIMEOUTS", "SWEFUZZ_CALL_COUNT",  # agents/budget.py
    "SWEFUZZ_CALL_COUNT_DRIVER", "SWEFUZZ_CALL_IDS_DRIVER", "SWEFUZZ_CALLS_UNGATED", "SWEFUZZ_TURN_STATE",
    "SWEFUZZ_HOOK_LOG",
})

SESSION = WIRING | frozenset({
    "SWEFUZZ_GCOV", "SWEFUZZ_COV_BACKEND", "SWEFUZZ_GCNO_INDEX", "SWEFUZZ_MEASURE_INCREMENTAL",
    "SWEFUZZ_PYTEST_WORKERS", "SWEFUZZ_XDIST_DIST", "SWEFUZZ_TEST_CPUS", "SWEFUZZ_TEST_MEMORY",
    "SWEFUZZ_TEST_MEMORY_BASE", "SWEFUZZ_SANDBOX_MEMORY", "SWEFUZZ_UPSTREAM_TESTS", "SWEFUZZ_JOBS",
    "SWEFUZZ_LIT_JOBS", "SWEFUZZ_BUILD_VENV", "SWEFUZZ_KIMI_TASK",
})
