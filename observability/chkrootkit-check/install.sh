#!/usr/bin/env bash
# Installs the chkrootkit result check (run on 230). Needs the chkrootkit
# package with DIFF_MODE="true" and a reviewed /var/log/chkrootkit/log.expected,
# and node_exporter's textfile directory (see ../node-exporter/).
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

sudo install -d -m 0755 /var/lib/node_exporter/textfile /etc/systemd/system/chkrootkit.service.d
sudo install -m 0755 "${DIR}/chkrootkit-check.py" /usr/local/bin/chkrootkit-check
sudo install -m 0644 "${DIR}/chkrootkit-check.conf" /etc/systemd/system/chkrootkit.service.d/chkrootkit-check.conf
sudo systemctl daemon-reload
# Checks the latest scan now; the next scan runs it by itself.
sudo /usr/local/bin/chkrootkit-check
