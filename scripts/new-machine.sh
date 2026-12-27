#!/usr/bin/env bash
# Sets Sjöbod up on a new computer: the repository, its tools and a running estate. It skips what is already there, so it can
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

stage "What must be here already"
say "The estate runs on k3s, which is installed with sudo. Docker runs the Dagger engine and nothing else."
have docker || say "Docker Engine: https://docs.docker.com/engine/install/ (then join the docker group, log out and in)"
have gh || say "gh: https://github.com/cli/cli#installation"
# Claude Code's installer puts it there.
export PATH="$HOME/.local/bin:$PATH"
have claude || say "Claude Code: https://docs.claude.com/en/docs/claude-code/setup"
pause "Install what is missing, then press Enter"
for tool in git curl sudo make docker gh claude; do
  if have "$tool"; then say "$tool: found"; else leave "install $tool"; fi
done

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

stage "The tools, the packages, the git hooks and Claude Code's plugins"
say "make downloads the tools mise.toml pins, each checked against its digest in mise.lock."
make install
say "For the same tools in your own shell, add this line to ~/.bashrc:"
say "  eval \"\$('$REPO_DIR/bin/mise' activate bash)\""

stage "k3s, the image registry and the Dagger engine"
say "This installs k3s (sudo), starts the image registry on :5000 and points k3s at it, which restarts k3s, and starts the"
say "Dagger engine that may push to that registry."
if confirm "Install them now?"; then
  make k3s-install
  make dev-registry
  make dagger-engine
else
  leave "make k3s-install && make dev-registry && make dagger-engine"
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
