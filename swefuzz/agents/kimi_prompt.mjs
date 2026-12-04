// The prompt of a Kimi Code round (swefuzz/agents/chat.py): `kimi -p` takes the prompt only as an argument,
// and a round's task is never an argv over 100 KB. So the driver runs kimi with -p @swefuzz-task@ and this
// file preloaded (NODE_OPTIONS=--import=<this file>): before kimi reads its options, the argument @swefuzz-task@ is
// replaced by the text of the file SWEFUZZ_KIMI_TASK names, in this process's argv only (the kernel's argv, which
// /proc shows, keeps the placeholder). Both variables are then deleted from the environment, so kimi's own children
// (its commands) neither get the preload nor see the task file's name.
import { readFileSync } from "node:fs";

const PLACEHOLDER = "@swefuzz-task@";
const file = process.env.SWEFUZZ_KIMI_TASK;
if (file) {
  const i = process.argv.indexOf(PLACEHOLDER);
  if (i > 1) process.argv[i] = readFileSync(file, "utf8");
}
delete process.env.SWEFUZZ_KIMI_TASK;
delete process.env.NODE_OPTIONS;
