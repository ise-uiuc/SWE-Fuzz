# Reference implementation of the targeted bundling rule (next_unit), used as the oracle of
# tests/unit/targeted/test_partition.py. Inputs: ITEMS, RESULTS, TAKEN, BUNDLE_MIN, MAX_MEMBERS, PROXIMITY,
# SKIP, ONLY (environment); writes the unit to argv[1], appends incidental records to RESULTS.
import json, os, sys
from pathlib import Path
MIN, MAX_MEMBERS = int(os.environ["BUNDLE_MIN"]), int(os.environ.get("MAX_MEMBERS") or 12)
PROX = os.environ.get("PROXIMITY") == "1"
sp = Path(os.environ.get("SKIP") or "/nonexistent")
skip = set(sp.read_text().split()) if sp.is_file() else set()     # not run in this pass (F-51)
items = json.loads(Path(os.environ["ITEMS"]).read_text(encoding="utf-8"))["items"]
only = os.environ.get("ONLY", "").split()
if only:                                          # these items only, in this order
    order = {k: i for i, k in enumerate(only)}
    items = sorted((it for it in items if it["id"] in order), key=lambda it: order[it["id"]])
done = set()
rp = Path(os.environ["RESULTS"])
if rp.exists():
    for line in rp.read_text(encoding="utf-8").splitlines():
        if line.strip():
            done.add(json.loads(line)["id"])
taken = set()
tp = Path(os.environ["TAKEN"])
if tp.exists():
    taken = {(f, int(l), int(i)) for f, l, i in json.loads(tp.read_text(encoding="utf-8"))}
pending, incidental = [], []
for it in items:
    if it["id"] in done or it["id"] in skip:
        continue
    already = [b for b in it["branches"] if (it["file"], int(b[0]), int(b[1])) in taken]
    left = [b for b in it["branches"] if (it["file"], int(b[0]), int(b[1])) not in taken]
    if not left:                              # an earlier unit's tests took all of it
        incidental.append({"id": it["id"], "file": it["file"], "function": it["function"], "targets": len(already),
                           "hit": already, "miss": [], "outcome": "hit-incidental", "reasons": [], "tests_file": None,
                           "bundle": None, "model": None, "turns": 0, "cost_from_usage": 0.0})
        continue
    it = dict(it); it["branches"] = left; it["already_taken"] = already
    pending.append(it)
if incidental:
    with open(os.environ["RESULTS"], "a", encoding="utf-8") as f:
        for r in incidental:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
if not pending:
    sys.exit(0)
unit = [pending[0]]
if len(pending[0]["branches"]) < MIN:
    rest = pending[1:]
    if PROX:                                     # the same file's small items, nearest lines first after this one
        rest = sorted((it for it in rest if it["file"] == pending[0]["file"] and len(it["branches"]) < MIN),
                      key=lambda it: abs((it.get("start") or 0) - (pending[0].get("start") or 0)))
    for it in rest:
        if it["file"] != pending[0]["file"] or len(unit) >= MAX_MEMBERS:
            continue
        unit.append(it)
        if sum(len(x["branches"]) for x in unit) >= MIN:
            break
u = dict(unit[0])
u["members"] = [{"id": it["id"], "function": it["function"], "start": it["start"], "end": it["end"],
                 "branches": it["branches"], "already_taken": it.get("already_taken", [])} for it in unit]
u["branches"] = [b for it in unit for b in it["branches"]]
u["line_text"] = {k: v for it in unit for k, v in (it.get("line_text") or {}).items()}
if any("line_executed" in it for it in unit):      # an item without it: the prompt omits the note
    u["line_executed"] = {k: v for it in unit for k, v in (it.get("line_executed") or {}).items()}
if len(unit) > 1:
    u["id"] = f"{unit[0]['id']}_and{len(unit) - 1}"
json.dump(u, open(sys.argv[1], "w"), ensure_ascii=False)
print(f"{u['id']}\t{len(unit)}\t{len(u['branches'])}\t{len(pending)}")
