#!/usr/bin/env bash
# Provision vcpkg and an isolated overlay directory for zerolog CI.
# NEVER mutates or deletes $HOME/.local/vcpkg.
set -euo pipefail

ports_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../ci-ports" && pwd)"
vcpkg_root="${VCPKG_ROOT:-$HOME/.vcpkg}"
vcpkg_baseline="aa40adda5352e87655b8583cfb2451d5e9e276fd"
default_overlay_ref="88af27a10f434f1092aefa0e19afc4816611962c"

cache_root="${CLT_CI_CACHE_DIR:-$HOME/.cache/clt-ci}"
mirror_dir="${CLT_VCPKG_OVERLAY_DIR:-$HOME/.local/vcpkg}"
overlay_ref="${CLT_VCPKG_OVERLAY_REF:-$default_overlay_ref}"
overlay_url="${CLT_VCPKG_OVERLAY_URL:-https://github.com/Central-Limit-Trading/vcpkg.git}"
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

hash_directory() {
  local dir="$1"
  (
    cd "$dir"
    find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | awk '{print $1}'
  )
}

resolve_overlay_ports() {
  (
    exec 9>"${cache_root}/vcpkg-overlay.lock"
    flock 9

    if [[ -n "$overlay_ref" ]]; then
      local snap="${cache_root}/vcpkg/${overlay_ref}"
      if [[ -d "$snap/.git" ]] && [[ "$(git -C "$snap" rev-parse --verify HEAD 2>/dev/null || true)" == "$overlay_ref" ]]; then
        printf '%s\n' "$snap"
        exit 0
      fi
      if [[ -e "$mirror_dir/.git" ]]; then
        if ! git -C "$mirror_dir" cat-file -e "${overlay_ref}^{commit}" 2>/dev/null; then
          if [[ -n "${CI_PAT:-}" ]]; then
            git -C "$mirror_dir" \
              -c "http.https://github.com/.extraheader=AUTHORIZATION: basic $(printf 'x-access-token:%s' "$CI_PAT" | base64 -w0)" \
              fetch --quiet origin '+refs/heads/*:refs/remotes/origin/*' 2>/dev/null || true
          else
            GIT_TERMINAL_PROMPT=0 git -C "$mirror_dir" fetch --quiet origin '+refs/heads/*:refs/remotes/origin/*' 2>/dev/null || true
          fi
        fi
      elif [[ ! -e "$mirror_dir" && ! -L "$mirror_dir" && -n "${CI_PAT:-}" ]]; then
        mkdir -p "$(dirname "$mirror_dir")"
        local tmp_mirror
        tmp_mirror="$(mktemp -d "$(dirname "$mirror_dir")/.vcpkg-mirror.XXXXXX")"
        if git -c "http.https://github.com/.extraheader=AUTHORIZATION: basic $(printf 'x-access-token:%s' "$CI_PAT" | base64 -w0)" \
            clone --quiet "$overlay_url" "$tmp_mirror" 2>/dev/null; then
          mv -T --no-clobber "$tmp_mirror" "$mirror_dir" 2>/dev/null || rm -rf "$tmp_mirror"
        else
          rm -rf "$tmp_mirror"
        fi
      fi
      if [[ -e "$mirror_dir/.git" ]] && git -C "$mirror_dir" cat-file -e "${overlay_ref}^{commit}" 2>/dev/null; then
        mkdir -p "$(dirname "$snap")"
        local tmp_snap
        tmp_snap="$(mktemp -d "$(dirname "$snap")/.snap-${overlay_ref:0:12}.XXXXXX")"
        git clone --quiet --no-checkout "$mirror_dir" "$tmp_snap"
        git -C "$tmp_snap" checkout --quiet --detach "$overlay_ref"
        rm -rf "$snap"
        mv "$tmp_snap" "$snap"
        printf '%s\n' "$snap"
        exit 0
      fi
    fi

    local ports_hash dest tmp_dest
    ports_hash="$(hash_directory "$ports_root")"
    dest="${cache_root}/ci-ports/zerolog-${ports_hash:0:16}"
    if [[ ! -f "${dest}/.complete" ]]; then
      mkdir -p "$(dirname "$dest")"
      tmp_dest="$(mktemp -d "$(dirname "$dest")/.zerolog-ports.XXXXXX")"
      cp -a -- "${ports_root}/." "$tmp_dest/"
      chmod -R u+w "$tmp_dest"
      touch "${tmp_dest}/.complete"
      rm -rf "$dest"
      mv "$tmp_dest" "$dest"
    fi
    printf '%s\n' "$dest"
  )
}

resolved_overlay="$(resolve_overlay_ports)"
echo "Resolved vcpkg overlay ports: ${resolved_overlay}"
if [[ -n "${GITHUB_ENV:-}" ]]; then
  {
    echo "CLT_CI_CACHE_DIR=$cache_root"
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
