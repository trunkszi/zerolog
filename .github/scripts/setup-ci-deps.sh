#!/usr/bin/env bash
# Provision vcpkg and an isolated overlay directory for zerolog CI.
set -euo pipefail

vcpkg_root="${VCPKG_ROOT:-$HOME/.vcpkg}"
vcpkg_baseline="aa40adda5352e87655b8583cfb2451d5e9e276fd"
default_overlay_ref="b8cfd4b96924dab2cfd8844246d87daa967da383"

cache_root="${TRUNKSZI_CI_CACHE_DIR:-${XDG_CACHE_HOME:-$HOME/.cache}/trunkszi-ci}"
overlay_ref="${TRUNKSZI_VCPKG_OVERLAY_REF:-$default_overlay_ref}"
TRUNKSZI_VCPKG_OVERLAY_URL="https://github.com/trunkszi/vcpkg.git"
ccache_dir="${CCACHE_DIR:-$HOME/.cache/ccache}"
vcpkg_archives="${VCPKG_DEFAULT_BINARY_CACHE:-$HOME/.cache/vcpkg/archives}"
vcpkg_downloads="${VCPKG_DOWNLOADS:-$HOME/.vcpkg/downloads}"
toolchain_root="${TOOLCHAIN_ROOT:-$HOME/.local/toolchain}"

mkdir -p "$cache_root" "$ccache_dir" "$vcpkg_archives" "$toolchain_root"

if [[ ! -x "$vcpkg_root/vcpkg" ]]; then
  if [[ ! -d "$vcpkg_root" || -z "$(find "$vcpkg_root" -mindepth 1 -maxdepth 1 ! -name downloads 2>/dev/null)" ]]; then
    vcpkg_stage="$(mktemp -d "${TMPDIR:-/tmp}/vcpkg-clone.XXXXXX")"
    trap 'rm -rf -- "$vcpkg_stage"' EXIT
    git clone --filter=blob:none https://github.com/microsoft/vcpkg.git "$vcpkg_stage"
    git -C "$vcpkg_stage" fetch --depth 1 origin "$vcpkg_baseline"
    git -C "$vcpkg_stage" checkout --detach "$vcpkg_baseline"
    mkdir -p "$vcpkg_root"
    cp -a "$vcpkg_stage/." "$vcpkg_root/"
    rm -rf "$vcpkg_stage"
    "$vcpkg_root/bootstrap-vcpkg.sh" -disableMetrics
  elif [[ -d "$vcpkg_root/.git" || -f "$vcpkg_root/bootstrap-vcpkg.sh" ]]; then
    "$vcpkg_root/bootstrap-vcpkg.sh" -disableMetrics
  else
    printf 'Existing vcpkg directory has no executable: %s\n' "$vcpkg_root/vcpkg" >&2
    exit 1
  fi
fi
mkdir -p "$vcpkg_downloads"

resolve_overlay_ports() (
  if [[ ! "$overlay_ref" =~ ^[0-9a-f]{40}$ ]]; then
    echo "TRUNKSZI_VCPKG_OVERLAY_REF must be a full commit SHA" >&2
    return 1
  fi

  local snap="${cache_root}/vcpkg/${overlay_ref}"
  mkdir -p "$(dirname "$snap")" || return 1
  exec 9>"${cache_root}/vcpkg-overlay.lock" || return 1
  flock 9 || return 1

  local cached_status
  if [[ -d "$snap/.git" ]] &&
     [[ "$(git -C "$snap" rev-parse --verify HEAD 2>/dev/null)" == "$overlay_ref" ]] &&
     cached_status="$(git -C "$snap" status --porcelain --untracked-files=all)" &&
     [[ -z "$cached_status" ]]; then
    printf '%s\n' "$snap"
    return 0
  fi

  local staging fetch_url="$TRUNKSZI_VCPKG_OVERLAY_URL"
  staging="$(mktemp -d "$(dirname "$snap")/.snap-${overlay_ref:0:12}.XXXXXX")" || return 1
  trap 'rm -rf -- "$staging"' EXIT
  git -C "$staging" init --quiet || return 1
  local -a git_env=(GIT_TERMINAL_PROMPT=0 GIT_ASKPASS=true)
  if [[ -n "${VCPKG_DEPLOY_KEY:-}" ]]; then
    (umask 077; mkdir -p "$HOME/.ssh")
    local key_path="$HOME/.ssh/id_ci_vcpkg"
    (umask 077; printf '%s\n' "${VCPKG_DEPLOY_KEY%$'\n'}" > "$key_path")
    if [[ ! -s "$HOME/.ssh/known_hosts" ]] || ! grep -q "github.com" "$HOME/.ssh/known_hosts" 2>/dev/null; then
      ssh-keyscan -t ed25519,rsa github.com >> "$HOME/.ssh/known_hosts" 2>/dev/null || true
    fi
    chmod 600 "$HOME/.ssh/known_hosts" 2>/dev/null || true
    touch "$HOME/.ssh/config"
    chmod 600 "$HOME/.ssh/config"
    if ! grep -q "^Host github-ci-vcpkg$" "$HOME/.ssh/config" 2>/dev/null; then
      cat >> "$HOME/.ssh/config" <<EOF

Host github-ci-vcpkg
  HostName github.com
  User git
  IdentityFile ${key_path}
  IdentitiesOnly yes
  StrictHostKeyChecking accept-new
EOF
    fi
    git_env+=("GIT_SSH_COMMAND=ssh -F $HOME/.ssh/config -o UserKnownHostsFile=$HOME/.ssh/known_hosts -o BatchMode=yes -o ConnectTimeout=15")
    fetch_url="git@github-ci-vcpkg:trunkszi/vcpkg.git"
  else
    git_env+=(GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null)
  fi
  if ! env "${git_env[@]}" git -C "$staging" fetch --quiet --depth=1 "$fetch_url" "$overlay_ref" ||
     ! git -C "$staging" checkout --quiet --detach FETCH_HEAD ||
     [[ "$(git -C "$staging" rev-parse HEAD)" != "$overlay_ref" ]]; then
    echo "Unable to check out trunkszi/vcpkg at ${overlay_ref}" >&2
    return 1
  fi
  rm -rf -- "$snap" || return 1
  mv -T -- "$staging" "$snap" || return 1
  printf '%s\n' "$snap"
)

resolved_overlay="$(resolve_overlay_ports)"
echo "Resolved vcpkg overlay ports: ${resolved_overlay}"
if [[ -n "${GITHUB_ENV:-}" ]]; then
  {
    echo "TRUNKSZI_CI_CACHE_DIR=$cache_root"
    echo "CCACHE_DIR=$ccache_dir"
    echo "CCACHE_NOHASHDIR=${CCACHE_NOHASHDIR:-1}"
    echo "TOOLCHAIN_ROOT=$toolchain_root"
    echo "VCPKG_DEFAULT_BINARY_CACHE=$vcpkg_archives"
    echo "VCPKG_BINARY_SOURCES=${VCPKG_BINARY_SOURCES:-clear;files,${vcpkg_archives},readwrite}"
    echo "VCPKG_DOWNLOADS=$vcpkg_downloads"
    echo "VCPKG_OVERLAY_PORTS=$resolved_overlay"
  } >> "$GITHUB_ENV"
fi
if [[ -n "${VCPKG_OVERLAY_PORTS_FILE:-}" ]]; then
  printf '%s\n' "$resolved_overlay" > "$VCPKG_OVERLAY_PORTS_FILE"
fi
