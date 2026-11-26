#!/usr/bin/env bash
# Train both models, unattended, in order (§15 phase 0).
#
#   docker compose -p speakql-backend --profile train up -d trainer
#   docker compose -p speakql-backend --profile train logs -f trainer
#
# In a container rather than a terminal because this takes hours on CPU and
# nothing about it should depend on a terminal staying open.
#
# Restarts: if the container stops on an error, Docker starts it again
# (restart: on-failure) and this script carries on where it was. A finished
# stage leaves a marker in ml/results and is skipped; stage 2 saves its whole
# state every few minutes and --resume continues from exactly there. After a
# laptop restart, Docker Desktop has to be started and the trainer brought up
# with the command above; it then resumes the same way.
#
# A stage that fails MAX_ATTEMPTS times in a row writes <stage>.FAILED and the
# script stops cleanly, so Docker does not retry a broken run all night.

set -uo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$here/.."

results="ml/results"
mkdir -p "$results"
MAX_ATTEMPTS="${MAX_ATTEMPTS:-5}"

say() { printf '\033[36m==>\033[0m %s %s\n' "$(date -u +%H:%M:%S)" "$1"; }

for failed in "$results"/*.FAILED; do
  [[ -e "$failed" ]] || continue
  say "$(basename "$failed" .FAILED) failed $MAX_ATTEMPTS times; see $results/$(basename "$failed" .FAILED).log. Not retrying."
  exit 0
done

stage() {
  local name="$1"; shift
  if [[ -f "$results/$name.done" ]]; then
    say "$name already finished, skipping"
    return 0
  fi
  local attempts_file="$results/$name.attempts"
  local attempt=$(( $(cat "$attempts_file" 2>/dev/null || echo 0) + 1 ))
  echo "$attempt" > "$attempts_file"
  say "$name starting (attempt $attempt of $MAX_ATTEMPTS)"
  if "$@" >>"$results/$name.log" 2>&1; then
    date -u +%FT%TZ > "$results/$name.done"
    rm -f "$attempts_file"
    say "$name finished"
  else
    say "$name FAILED -- see $results/$name.log"
    tail -5 "$results/$name.log" || true
    if (( attempt >= MAX_ATTEMPTS )); then
      date -u +%FT%TZ > "$results/$name.FAILED"
      say "$name has failed $attempt times; stopping without a restart"
      exit 0
    fi
    return 1
  fi
}

# Stage 1 (Spider) does not depend on the warehouse: its checkpoint is reused,
# and trained only if it is missing (step 2, item 3).
if [[ -f ml/checkpoints/generator-stage1/config.json ]]; then
  say "stage1: checkpoint exists, reused"
else
  stage stage1 python -u -m ml.generator_train --stage 1 --epochs "${STAGE1_EPOCHS:-1}" --resume || exit 1
fi

# The retriever first: it takes about twenty minutes and is the first sign of
# whether the new pairs taught it orders from purchase_orders.
stage retriever python -u -m ml.retriever_train --epochs "${RETRIEVER_EPOCHS:-1}" || exit 1
stage stage2 python -u -m ml.generator_train --stage 2 --epochs "${STAGE2_EPOCHS:-6}" \
  --with-spider --resume || exit 1

say "all stages done"
date -u +%FT%TZ > "$results/training.done"
