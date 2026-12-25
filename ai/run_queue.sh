#!/bin/bash
# Run the pieces that are ready, one after the other, without a person watching.
# A piece is ready when the file ai/<piece>/READY exists. A piece that fails stops the queue,
# because later pieces build on earlier ones.
#
# Usage: ai/run_queue.sh "<piece>|<commit title>|<first round>|<skip>" ...
cd "$(dirname "$0")/.." || exit 9
for ENTRY in "$@"; do
  IFS='|' read -r PIECE TITLE FIRST_ROUND SKIP <<< "$ENTRY"
  WAITED=0
  while [ ! -f "ai/$PIECE/READY" ] && [ "$WAITED" -lt 5400 ]; do
    sleep 10
    WAITED=$((WAITED + 10))
  done
  [ -f "ai/$PIECE/READY" ] || { echo "$(date '+%H:%M:%S') $PIECE was never marked ready"; exit 2; }
  ai/run_piece.sh "$PIECE" "$TITLE" "${FIRST_ROUND:-1}" "${SKIP:-}" || { echo "$(date '+%H:%M:%S') $PIECE stopped the queue"; exit 1; }
done
echo "$(date '+%H:%M:%S') queue finished"
