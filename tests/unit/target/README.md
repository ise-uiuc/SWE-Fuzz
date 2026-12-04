# Target fixtures

`fixtures/load_target.json`: for each of the 12 module confs, the values a run reads from it (`TARGET_*`
and the `oracle_*` values), with machine paths written as `$SWEFUZZ_REPO` and `$SWEFUZZ_INCLUDE`. `test_target.py`
checks that `Target.load` of every `targets/<module>.conf` gives the same values.
