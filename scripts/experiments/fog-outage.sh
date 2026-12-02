#!/bin/sh
set -eu
[ "$#" -eq 1 ] || { echo 'usage: fog-outage.sh COMPOSE_PROJECT' >&2; exit 2; }
exec sh scripts/experiments/failure.sh "$1" fog
