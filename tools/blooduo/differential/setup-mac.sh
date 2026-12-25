#!/bin/bash
# Prepare the private recording machine. Offline test machines skip this script.
set -euo pipefail
cd "$(dirname "$0")/../../.."
[[ "$(uname -sm)" == "Darwin arm64" ]] || { echo "Requires an Apple Silicon Mac" >&2; exit 1; }
export BLOODUO_DATA_DIR="${BLOODUO_DATA_DIR:-$HOME/Downloads/Ultima Online Classic}"
[[ -f "$BLOODUO_DATA_DIR/tiledata.mul" ]] || { echo "Set BLOODUO_DATA_DIR first" >&2; exit 1; }
git submodule update --init --recursive
brew install argon2 icu4c
umask 077
mkdir -p .local-differential
sdk="$PWD/.local-differential/dotnet"
installer="$PWD/.local-differential/dotnet-install.sh"
if [[ ! -d "$HOME/.dotnet/sdk/10.0.405" || ! -d "$sdk/sdk/11.0.101" ]]; then
    curl --fail --silent --show-error --location https://dot.net/v1/dotnet-install.sh -o "$installer"
fi
if [[ ! -d "$HOME/.dotnet/sdk/10.0.405" ]]; then
    bash "$installer" --version 10.0.405 --install-dir "$HOME/.dotnet"
fi
if [[ ! -d "$sdk/sdk/11.0.101" ]]; then
    bash "$installer" --version 11.0.101 --install-dir "$sdk"
fi
export DOTNET_ROOT="$HOME/.dotnet"
export PATH="$DOTNET_ROOT:$HOME/.blood/bin:$PATH"
python3 -c 'import PIL' || { echo "Install tools/blooduo/requirements.txt in your Python environment" >&2; exit 1; }
python3 tools/blooduo/differential/lab.py setup
