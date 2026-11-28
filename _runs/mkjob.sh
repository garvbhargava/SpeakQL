#!/bin/bash
# mkjob.sh <name> <body-file> : writes queue/<ts>-<name>.ps1 atomically
name="$1"; body="$2"; runs="$HOME/mnt/Projects/SpeakQL/Project-Notes/_runs"
ts=$(date +%Y%m%d%H%M%S)
tmp="$runs/queue/.$ts-$name.tmp"
sed "s/^\$name    = '.*'/\$name    = '$name'/" "$runs/job-header.ps1" > "$tmp"
cat "$body" >> "$tmp"
grep -nP '[^\x00-\x7F]' "$tmp" && { echo "non-ascii in job"; exit 1; }
mv "$tmp" "$runs/queue/$ts-$name.ps1" && echo "queued $ts-$name.ps1"
