#!/bin/sh
set -eu
dir="$(mktemp -d)"
echo "Video and trace directory $dir" >&2
for seed in $(seq 0 29); do
  python fixtures/quote/render.py "$dir/$seed.mp4" --seed "$seed"
  helljumper bench replay --video "$dir/$seed.mp4" --backend mock --fast > "$dir/$seed.events.jsonl"
done
python benchmarks/score.py "$dir"
