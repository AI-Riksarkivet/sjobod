#!/usr/bin/env bash
# Sets Sjöbod up on a new computer: the tools, the repository and a running estate. It skips what is already there, so it can
# be stopped and run again. SJOBOD_REPOSITORY (<owner>/<name>) and REPO_DIR answer its two questions beforehand.
set -euo pipefail

left=()
stages=0
stage() { stages=$((stages + 1)); printf '\n== %s. %s\n' "$stages" "$1"; }
say() { printf '   %s\n' "$1"; }
# leave TEXT: say TEXT, and list it at the end as left to do by hand.
leave() { left+=("$1"); say "!! $1"; }
pause() { read -rp "   ${1:-Press Enter to go on} " _ || true; }
confirm() { local answer=""; read -rp "   $1 [y/N] " answer || true; [[ "$answer" =~ ^[Yy] ]]; }
# ask NAME QUESTION: an answer becomes NAME's value, and an empty one keeps the value it has.
ask() { local answer=""; read -rp "   $2 " answer || true; [[ -z "$answer" ]] || printf -v "$1" '%s' "$answer"; }
have() { command -v "$1" >/dev/null 2>&1; }
# This runs before the repository is cloned, so it carries its own pins. bun's version is the packageManager of
# frontend/package.json, and its digests come from that release's SHASUMS256.txt. uv's digest is that of
# https://astral.sh/uv/<version>/install.sh.
BUN_VERSION="1.4.4"
UV_VERSION="0.13.10"
PREK_VERSION="0.5.3"
UV_INSTALLER_SHA256="51781aafe6950cc659f79873e1bdca55fbb9da6e0ef650bf98093a0f0aaaf453"

stage "What must be here already"
say "The estate runs on k3s, which is installed with sudo. Docker runs the Dagger engine and nothing else."
for tool in git curl unzip sudo make docker; do
  if have "$tool"; then say "$tool: found"; else leave "install $tool"; fi
done
have docker || say "Docker Engine: https://docs.docker.com/engine/install/ (then join the docker group, log out and in)"
pause

stage "Command-line tools"
say "uv (Python), bun (the console), prek (git hooks), gh and Claude Code."
export PATH="$HOME/.local/bin:$HOME/.bun/bin:$PATH"
# bun_archive: bun's archive name and digest for this machine, or nothing on an architecture no digest is pinned for.
bun_archive() {
  case "$(uname -m)" in
    x86_64) echo "bun-linux-x64 bf8ccbfb2b0b80159e0f9a6d15c55317add8077534dbc6130a3edb52fccb395c" ;;
    aarch64) echo "bun-linux-aarch64 baa6bb36f51d6e58561e02bbea825038a9df454f673d6d776e8bbf86f8c7850e" ;;
  esac
}
# fetch_pinned URL SHA256 FILE: save URL as FILE if its digest is SHA256; otherwise remove FILE, say so and fail.
fetch_pinned() {
  if curl -fsSL -o "$3" "$1" && echo "$2  $3" | sha256sum --check --strict --status -; then return 0; fi
  rm -f "$3"
  say "!! $1 does not match its pinned digest"
  return 1
}
if ! have uv; then
  say "installing uv $UV_VERSION"
  # The installer checks the archive it fetches against that release's published checksum.
  installer="$(mktemp)"
  if fetch_pinned "https://astral.sh/uv/$UV_VERSION/install.sh" "$UV_INSTALLER_SHA256" "$installer"; then sh "$installer"; fi
  rm -f "$installer"
fi
if ! have bun; then
  say "installing bun $BUN_VERSION into ~/.bun/bin"
  read -r asset sum <<<"$(bun_archive)"
  archive="$(mktemp)"
  if [[ -n "${sum:-}" ]] && fetch_pinned "https://github.com/oven-sh/bun/releases/download/bun-v$BUN_VERSION/$asset.zip" "$sum" "$archive"; then
    mkdir -p "$HOME/.bun/bin" && unzip -oqj "$archive" "$asset/bun" -d "$HOME/.bun/bin" && chmod 0755 "$HOME/.bun/bin/bun"
  fi
  rm -f "$archive"
fi
if have uv && ! have prek; then say "installing prek $PREK_VERSION"; uv tool install "prek==$PREK_VERSION"; fi
have gh || pause "Install gh from https://github.com/cli/cli#installation, then press Enter"
have claude || pause "Install Claude Code from https://docs.claude.com/en/docs/claude-code/setup, then press Enter"
for tool in uv bun prek gh claude; do
  if have "$tool"; then say "$tool: $(command -v "$tool")"; else leave "install $tool"; fi
done
say "Put ~/.local/bin and ~/.bun/bin on the PATH of your shell if they are not on it."

stage "Sign in to GitHub"
if gh auth status >/dev/null 2>&1; then say "gh is signed in"; else
  say "gh signs in through the browser. Choose HTTPS, and let git use your GitHub credentials."
  gh auth login
fi

stage "Clone the repository"
REPO_DIR="${REPO_DIR:-$HOME/Desktop/sjobod}"
ask REPO_DIR "Where should Sjöbod live? [$REPO_DIR]"
if [[ -d "$REPO_DIR/.git" ]]; then say "already cloned at $REPO_DIR"; else
  [[ -n "${SJOBOD_REPOSITORY:-}" ]] || ask SJOBOD_REPOSITORY "Which GitHub repository holds Sjöbod (<owner>/<name>)?"
  [[ -n "${SJOBOD_REPOSITORY:-}" ]] || { say "!! no repository named: set SJOBOD_REPOSITORY and run this again"; exit 1; }
  gh repo clone "$SJOBOD_REPOSITORY" "$REPO_DIR"
fi
cd "$REPO_DIR"

stage "The packages, the git hooks and Claude Code's plugins"
make install

stage "k3s, the image registry and the Dagger engine"
say "This installs k3s and helm (sudo) and the pinned tools in .localbin, starts the image registry on :5000 and points k3s at"
say "it, which restarts k3s, and starts the Dagger engine that may push to that registry."
if confirm "Install them now?"; then
  # First, because it installs helm, which make bootstrap needs on PATH.
  make k3s-install
  make bootstrap
  make dev-registry
  make dagger-engine
else
  leave "make k3s-install && make bootstrap && make dev-registry && make dagger-engine"
fi

stage "Sjöbod itself"
say "Dagger builds every image git pins, each from the commit its tag names. Then the fixtures, Sjöbod, its operator and the"
say "projects git declares are installed, and the tests run."
if confirm "Build and install now? (a long run, once)"; then
  export KUBECONFIG="$HOME/.kube/k3s.yaml"
  make k3s-build
  make k3s-up
  make k3s-operator k3s-tenants
  make test
  bash scripts/e2e_live.sh -m cas
else
  leave "make k3s-build && make k3s-up && make k3s-operator k3s-tenants"
fi

printf '\n== Done\n'
for thing in "${left[@]}"; do say "left to do: $thing"; done
