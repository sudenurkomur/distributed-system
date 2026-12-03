#!/bin/sh
# Fetch only the four documented research-mirror files and check their Git LFS digests.
set -eu
mirror=USTC-AI4EEE/RUL-Mamba
revision=54d21ba8fc22dadbee9e709e6065f36214f02918
output=${1:-data/raw/nasa}
mkdir -p "$output"

for battery in B0005 B0006 B0007 B0018; do
  entry="Data/NASA_Data/$battery.mat"
  pointer=$(curl -fsSL --retry 2 "https://raw.githubusercontent.com/$mirror/$revision/$entry")
  expected=$(printf '%s\n' "$pointer" | sed -n 's/^oid sha256://p')
  test "${#expected}" -eq 64
  target="$output/$battery.mat"
  if [ -f "$target" ]; then
    actual=$(shasum -a 256 "$target" | awk '{print $1}')
    if [ "$actual" != "$expected" ]; then
      printf 'Existing file does not match mirror digest: %s\n' "$target" >&2
      exit 1
    fi
  else
    temporary=$(mktemp "$output/.buffer-$battery.XXXXXX")
    trap 'rm -f "$temporary"' EXIT
    curl -fsSL --retry 2 "https://media.githubusercontent.com/media/$mirror/$revision/$entry" -o "$temporary"
    actual=$(shasum -a 256 "$temporary" | awk '{print $1}')
    test "$actual" = "$expected"
    mv "$temporary" "$target"
    trap - EXIT
  fi
  printf 'Verified %s\n' "$target"
done
