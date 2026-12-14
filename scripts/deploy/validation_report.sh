#!/bin/bash
# Read-only Gate A/B figures for the given bid numbers, from the live database on the instance.
# Prints the summary JSON, then one JSON line per tender. Changes nothing.
#
#   ENV_NAME=prod scripts/deploy/validation_report.sh bids.txt > gate-b.json
# shellcheck source=common.sh
source "$(dirname "$0")/common.sh"

file="${1:-}"
if [ -z "$file" ] || [ ! -r "$file" ]; then
  echo "Usage: validation_report.sh <file with one GeM bid number per line>" >&2
  exit 2
fi
# macOS ships Bash 3.2, which predates mapfile.
bids=()
while IFS= read -r bid || [ -n "$bid" ]; do
  bids+=("$bid")
done < <(tr -d '\r' <"$file" | grep -v '^[[:space:]]*$' | tr -d ' \t')
if [ "${#bids[@]}" -eq 0 ]; then
  echo "No bid numbers in $file." >&2
  exit 2
fi
for bid in "${bids[@]}"; do
  # Bid numbers are inserted into the remote shell command, so only this exact shape is allowed.
  if [[ ! "$bid" =~ ^GEM/[0-9]{4}/[A-Z]{1,3}/[0-9]{1,12}$ ]]; then
    echo "Not a GeM bid number: $bid" >&2
    exit 2
  fi
done

require_account
instance="$(stack_output "$APP_STACK" InstanceId)"
report() {
  local part="$1"
  shift
  run_on_instance "$instance" "printf '%s\\\\n' $* | docker exec -i onbusiness-gem python -m app.ops.validation --bids /dev/stdin --part $part"
}

report summary "${bids[@]}"
for ((i = 0; i < ${#bids[@]}; i += 20)); do
  report tenders "${bids[@]:i:20}"
done
