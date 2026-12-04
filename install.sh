#!/usr/bin/env bash
# Install wealthsimple-cli into a venv, link the command into ~/.local/bin,
# and copy the agent skill to Claude, Codex and generic agent skill folders.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
python3 -m venv "$here/.venv"
"$here/.venv/bin/pip" install -q --upgrade pip
"$here/.venv/bin/pip" install -q -e "$here[dev]"
mkdir -p "$HOME/.local/bin"
ln -sf "$here/.venv/bin/wealthsimple-cli" "$HOME/.local/bin/wealthsimple-cli"
for d in "$HOME/.claude/skills" "$HOME/.codex/skills" "$HOME/.agents/skills"; do
  mkdir -p "$d/wealthsimple-cli"
  cp "$here/skills/wealthsimple-cli/SKILL.md" "$d/wealthsimple-cli/SKILL.md"
done
echo "Installed: $(command -v wealthsimple-cli || echo "$HOME/.local/bin/wealthsimple-cli")"
