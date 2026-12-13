#!/bin/zsh
set -eu
cd -- "$(dirname -- "$0")"
exec /usr/bin/make studio
