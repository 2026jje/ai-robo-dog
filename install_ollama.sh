#!/usr/bin/env bash
# Installs Ollama, downloads a model, and allows terminal.html to talk to it.
#
# Usage (macOS or Linux):
#     bash install_ollama.sh            # installs + pulls llama3.2
#     bash install_ollama.sh qwen3      # installs + pulls a different model
#
# Windows (PowerShell), run these instead:
#     winget install Ollama.Ollama
#     setx OLLAMA_ORIGINS "*"
#     # quit Ollama from the system tray, reopen it, then:
#     ollama pull llama3.2
set -euo pipefail

MODEL="${1:-llama3.2}"
say() { printf '\033[1;32m[robo-dog]\033[0m %s\n' "$*"; }

# 1. Install -----------------------------------------------------------------
if command -v ollama >/dev/null 2>&1; then
  say "Ollama already installed: $(ollama --version 2>/dev/null || echo unknown)"
else
  case "$(uname -s)" in
    Linux)
      say "Installing Ollama for Linux..."
      curl -fsSL https://ollama.com/install.sh | sh
      ;;
    Darwin)
      if command -v brew >/dev/null 2>&1; then
        say "Installing Ollama with Homebrew..."
        brew install ollama
      else
        say "Homebrew not found. Download the Mac app from https://ollama.com/download,"
        say "open it once, then run this script again."
        exit 1
      fi
      ;;
    *)
      say "Unsupported OS. On Windows, see the commands at the top of this file."
      exit 1
      ;;
  esac
fi

# 2. Allow browser pages (terminal.html) to call Ollama, then (re)start it ---
if [ "$(uname -s)" = "Linux" ] && command -v systemctl >/dev/null 2>&1 \
   && systemctl list-unit-files ollama.service >/dev/null 2>&1; then
  say "Setting OLLAMA_ORIGINS=* on the ollama service (needs sudo)..."
  sudo mkdir -p /etc/systemd/system/ollama.service.d
  printf '[Service]\nEnvironment="OLLAMA_ORIGINS=*"\n' \
    | sudo tee /etc/systemd/system/ollama.service.d/robodog.conf >/dev/null
  sudo systemctl daemon-reload
  sudo systemctl restart ollama
else
  if [ "$(uname -s)" = "Darwin" ]; then
    launchctl setenv OLLAMA_ORIGINS "*"   # also applies to the Ollama Mac app
  fi
  if ! curl -fs http://localhost:11434/api/tags >/dev/null 2>&1; then
    say "Starting Ollama in the background (log: ~/.ollama-serve.log)..."
    OLLAMA_ORIGINS="*" nohup ollama serve >"$HOME/.ollama-serve.log" 2>&1 &
  else
    say "Ollama is already running. If terminal.html can't reach it, quit Ollama and run this again."
  fi
fi

# Wait for the server to come up
for _ in $(seq 1 30); do
  curl -fs http://localhost:11434/api/tags >/dev/null 2>&1 && break
  sleep 1
done
curl -fs http://localhost:11434/api/tags >/dev/null 2>&1 \
  || { say "Ollama did not start. Try running: OLLAMA_ORIGINS=\"*\" ollama serve"; exit 1; }

# 3. Download a model ---------------------------------------------------------
say "Downloading model: $MODEL (this can take a few minutes)..."
ollama pull "$MODEL"

say "Done! Open terminal.html and type:  /ollama $MODEL"
