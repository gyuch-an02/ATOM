#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
python3 -c 'import sys; assert sys.version_info >= (3,11), "Use Python 3.11+"'
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest -v
.venv/bin/python -c 'import deepagents,langchain_openai,langchain_anthropic,langchain_google_genai,websocket,requests'
mkdir -p "$HOME/.config/cogshield" "$HOME/.config/systemd/user"
if [[ ! -f "$HOME/.config/cogshield/bot.env" ]]; then
  printf '%s\n' 'COG_MODEL=' 'OPENAI_API_KEY=' 'SLACK_BOT_TOKEN=' 'SLACK_APP_TOKEN=' > "$HOME/.config/cogshield/bot.env"
fi
file="$HOME/.config/systemd/user/cogshield.service"
if [[ -e "$file" ]]; then
  echo "Existing service kept: $file"
  exit 0
fi
cat > "$file" <<UNIT
[Unit]
Description=CogShield Slack personal agent
After=network-online.target
[Service]
Type=simple
WorkingDirectory=$PWD
EnvironmentFile=%h/.config/cogshield/bot.env
ExecStart=$PWD/.venv/bin/python -u -m cogshield.transport --deep
Restart=on-failure
RestartSec=30
UMask=0077
NoNewPrivileges=yes
[Install]
WantedBy=default.target
UNIT
echo "Prepared only. Configure bot.env before starting."
