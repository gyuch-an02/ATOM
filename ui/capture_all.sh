#!/usr/bin/env bash
# Fresh langgraph dev server, seed the scenario in two parts, capture Agent Chat UI with real clicks.
# Needs the patched Agent Chat UI running on http://localhost:3000 with NEXT_PUBLIC_API_URL set to $API.
# PROACTIVE_MODEL=scripted gives the same pictures every time; set a real model to see its own words.
set -e
cd "$(dirname "$0")/.."
PORT=${PORT:-2024}
API=http://127.0.0.1:$PORT
rm -rf .langgraph_api outputs/live
PROACTIVE_USER=seo_jiwon PROACTIVE_MODEL=${PROACTIVE_MODEL:-scripted} langgraph dev --no-browser --port "$PORT" > /tmp/proactive_langgraph.log 2>&1 &
SERVER=$!
trap 'kill $SERVER' EXIT
sleep 20
python -m replay.seed_server --url "$API" --until e07 --leave-pending
python ui/capture_deep.py "$API" day1
python -m replay.seed_server --url "$API" --from e08 --until e11d
python -m replay.seed_server --url "$API" --from e12 --until e12 --leave-pending
python ui/capture_deep.py "$API" day2
