#!/bin/sh
set -eu
cd "$(dirname "$0")"
command -v python3.12 >/dev/null 2>&1 || {
    printf '%s\n' 'Python 3.12 is required. No packages are needed for the synthetic lab.'
    exit 1
}
exec python3.12 -m host.esptelepathy_host lab "$@"
