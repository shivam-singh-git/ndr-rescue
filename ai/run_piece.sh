#!/bin/bash
# Build one piece with Claude Code agents.
#
#   1. A worker (Sonnet) writes the code from ai/<piece>/SPEC.md.
#   2. The checks in ai/<piece>/check.py run.
#   3. A fresh, independent verifier (Opus) judges the result and writes ai/<piece>/VERDICT.md.
#   4. On FAIL the worker gets the verdict and fixes it. Five rounds at most.
#   5. The piece is committed only after VERDICT: PASS.
#
# The agents run with no network tools, no plugins and no settings of the machine.
# They may edit files in this folder and run python3. Nothing else.
#
# Usage: ai/run_piece.sh <piece> "<commit title>" [first_round] [skip]
#   first_round   round to start at (default 1)
#   skip          the worker of the first round already ran; start at the checks
set -u
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
cd "$(dirname "$0")/.." || exit 9
# Use the project virtual environment when it exists, so that python3 has the packages of requirements.txt.
[ -d .venv ] && export PATH="$PWD/.venv/bin:$PATH"

PIECE="$1"
TITLE="$2"
FIRST_ROUND="${3:-1}"
SKIP_WORKER="${4:-}"
DIR="ai/$PIECE"
LOG="$DIR/run.log"
SETTINGS='{"worktree":{"bgIsolation":"none"}}'
WORKER_TOOLS="Read,Write,Edit,Glob,Grep,Bash"
WORKER_ALLOWED="Read,Write,Edit,Glob,Grep,Bash(python3 *)"
VERIFIER_TOOLS="Read,Write,Glob,Grep,Bash"
VERIFIER_ALLOWED="Read,Write,Glob,Grep,Bash(python3 *)"
SPEC_HASHES="/tmp/ndr-$PIECE-spec.sha"
WORK_HASHES="/tmp/ndr-$PIECE-work.sha"

say() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*" | tee -a "$LOG"; }

state_of() {  # print the state of one background session, or nothing
  claude agents --json 2>/dev/null | python3 -c '
import glob, json, os, sys, time
try:
    sessions = json.load(sys.stdin)
except ValueError:
    sessions = []
found = [session for session in sessions if session.get("name") == sys.argv[1]]
if found:
    state = found[-1].get("state")
    # A session can end its turn and still be listed as working (seen with the p4 worker).
    # The transcript then ends with a turn_duration line and stays quiet. From there on
    # the checks decide whether the work is good, not the label.
    logs = glob.glob(os.path.expanduser("~/.claude/projects/*/%s.jsonl" % found[-1].get("sessionId")))
    if state == "working" and logs and time.time() - os.path.getmtime(logs[0]) > 60:
        with open(logs[0], "rb") as handle:
            handle.seek(max(0, os.path.getsize(logs[0]) - 20000))
            lines = handle.read().decode("utf-8", "replace").strip().splitlines()
        try:
            last = json.loads(lines[-1]) if lines else {}
        except ValueError:
            last = {}
        if last.get("type") == "system" and last.get("subtype") == "turn_duration":
            state = "done"
    print(state)
' "$1"
}

wait_for() {  # wait_for <session name> <max seconds>. 0 = done, 1 = timeout, 2 = blocked
  local waited=0 state=""
  while [ "$waited" -lt "$2" ]; do
    state="$(state_of "$1")"
    case "$state" in
      done) return 0 ;;
      blocked) return 2 ;;
    esac
    sleep 10
    waited=$((waited + 10))
  done
  return 1
}

start_agent() {  # start_agent <name> <model> <tools> <allowed tools> <prompt>
  claude --bg --name "$1" --model "$2" --safe-mode --restricted --strict-mcp-config \
    --permission-mode dontAsk --settings "$SETTINGS" --tools "$3" --allowedTools "$4" -- "$5" >> "$LOG" 2>&1
}

clean() { find . -name __pycache__ -prune -exec rm -rf {} + ; }

commit_piece() {
  clean
  git add -A
  local key
  key="$(cat "$HOME/.config/ndr-rescue/tms_api_key" 2>/dev/null)"
  if [ -n "$key" ] && git diff --cached | grep -q -F "$key"; then
    say "STOP: the TMS key is in the staged files. Nothing was committed."
    git reset -q
    return 1
  fi
  if git diff --cached | grep -q -E 'sk-ant-[A-Za-z0-9_-]{20,}|tms_[A-Za-z0-9]{30,}'; then
    say "STOP: something that looks like a secret key is staged. Nothing was committed."
    git reset -q
    return 1
  fi
  git commit -q -m "$TITLE" \
    -m "Built by a Claude Code worker from $DIR/SPEC.md. Checked by $DIR/check.py and by an independent verifier agent ($DIR/VERDICT.md)." \
    && say "committed: $(git log --oneline -1)"
}

[ -f "$DIR/SPEC.md" ] && [ -f "$DIR/check.py" ] || { echo "missing $DIR/SPEC.md or $DIR/check.py"; exit 9; }
shasum -a 256 "$DIR"/SPEC.md "$DIR"/*.py > "$SPEC_HASHES"
say "piece $PIECE starts at round $FIRST_ROUND"

for ROUND in 1 2 3 4 5 6 7 8; do
  [ "$ROUND" -lt "$FIRST_ROUND" ] && continue

  # ---- the worker
  if [ "$ROUND" -eq "$FIRST_ROUND" ] && [ "$SKIP_WORKER" = "skip" ]; then
    say "round $ROUND: the worker already ran"
  else
    if [ -f "$DIR/VERDICT.md" ]; then
      PROMPT="An independent verifier reviewed this piece and found problems. Read $DIR/SPEC.md, including any amendments at its end, and read $DIR/VERDICT.md. Fix every finding that is marked must fix or should fix. Follow every rule of the SPEC. Create and change files with the Write and Edit tools; the shell is allowed only for commands that start with python3. Do not edit or delete anything inside $DIR. When python3 $DIR/check.py prints CHECK: PASS, reply with a three-line summary and stop."
    else
      PROMPT="Read $DIR/SPEC.md in this folder and build what it asks. Follow every rule in it. Work only inside this folder. Create and change files with the Write and Edit tools; the shell is allowed only for commands that start with python3. When python3 $DIR/check.py prints CHECK: PASS, reply with a three-line summary and stop."
    fi
    say "round $ROUND: worker starts"
    start_agent "ndr-$PIECE-worker$ROUND" sonnet "$WORKER_TOOLS" "$WORKER_ALLOWED" "$PROMPT"
    wait_for "ndr-$PIECE-worker$ROUND" 2400
    RESULT=$?
    say "round $ROUND: worker ended (0 done, 1 timeout, 2 blocked): $RESULT"
    # 2 means the worker stopped with a question. The checks below decide whether its work is good.
    [ "$RESULT" -eq 1 ] && exit 2
  fi

  # ---- the checks
  if ! shasum -a 256 -c "$SPEC_HASHES" > /dev/null 2>&1; then
    say "STOP: the worker changed the SPEC or the checks"
    exit 3
  fi
  python3 "$DIR/check.py" > "$DIR/check-round$ROUND.txt" 2>&1
  CHECK=$?
  say "round $ROUND: checks exit $CHECK, $(grep -c '^ok ' "$DIR/check-round$ROUND.txt") ok, $(grep -c '^FAIL' "$DIR/check-round$ROUND.txt") failed"
  clean
  if [ "$CHECK" -ne 0 ]; then
    [ -f "$DIR/VERDICT.md" ] && mv "$DIR/VERDICT.md" "$DIR/VERDICT-round$((ROUND - 1)).md"
    printf 'VERDICT: FAIL\n\n1. **must fix** - the checks do not pass. Read %s and make every line ok.\n' "$DIR/check-round$ROUND.txt" > "$DIR/VERDICT.md"
    continue
  fi

  # ---- the independent verifier
  [ -f "$DIR/VERDICT.md" ] && mv "$DIR/VERDICT.md" "$DIR/VERDICT-round$((ROUND - 1)).md"
  find app tests scripts fixtures docs -type f ! -path '*/__pycache__/*' 2>/dev/null | sort | xargs shasum -a 256 > "$WORK_HASHES"
  PROMPT="You are an independent verifier. You did not write this code and you must not trust its author. Read $DIR/SPEC.md completely, including any amendments at its end. Then read the files that this piece delivers. Run python3 $DIR/check.py and python3 -m unittest discover -s tests -t . yourself. Judge every requirement of the SPEC, including the ones the checks cannot test. $DIR/VERIFY.md lists points that need judgement; judge each of them. If earlier verdicts exist as $DIR/VERDICT-round1.md or $DIR/VERDICT-round2.md, check for yourself that each of their must fix and should fix findings is really resolved. Also look for bugs that the SPEC did not think of. Do not edit any file. Create exactly one file, $DIR/VERDICT.md. Its first line is VERDICT: PASS or VERDICT: FAIL. Use FAIL only if at least one finding is marked must fix. Then list numbered findings, each with the file and line it refers to and a severity: must fix, should fix, or note. Then stop."
  say "round $ROUND: verifier starts"
  start_agent "ndr-$PIECE-verifier$ROUND" opus "$VERIFIER_TOOLS" "$VERIFIER_ALLOWED" "$PROMPT"
  wait_for "ndr-$PIECE-verifier$ROUND" 1800
  RESULT=$?
  say "round $ROUND: verifier ended (0 done, 1 timeout, 2 blocked): $RESULT"
  [ "$RESULT" -eq 0 ] || exit 2
  clean
  if ! shasum -a 256 -c "$WORK_HASHES" > /dev/null 2>&1; then
    say "STOP: the verifier changed files it must not touch"
    exit 4
  fi
  [ -f "$DIR/VERDICT.md" ] || { say "STOP: the verifier wrote no verdict"; exit 5; }
  say "round $ROUND: $(head -1 "$DIR/VERDICT.md")"
  if head -1 "$DIR/VERDICT.md" | grep -q "VERDICT: PASS"; then
    commit_piece
    exit $?
  fi
done

say "piece $PIECE did not pass in five rounds"
exit 1
