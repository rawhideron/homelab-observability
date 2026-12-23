#!/usr/bin/env bash
# Installs the daily chkrootkit scan and its result check (run on 230 and 178).
# Needs node_exporter's textfile directory (see ../node-exporter/).
#
# On a new machine, review the first scan before accepting it as the baseline:
#   sudo systemctl start chkrootkit && sudo less /var/log/chkrootkit/log.today
#   sudo cp -a /var/log/chkrootkit/log.today /var/log/chkrootkit/log.expected
#   sudo chkrootkit-check
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONF=/etc/chkrootkit/chkrootkit.conf

if ! dpkg -s chkrootkit >/dev/null 2>&1; then
  sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends chkrootkit
fi
# Compare with the baseline, and don't mail: the unit fails without a mailer.
sudo sed -i -E 's/^MAILTO=.*/MAILTO=""/; s/^DIFF_MODE=.*/DIFF_MODE="true"/' "${CONF}"

sudo install -d -m 0755 /var/lib/node_exporter/textfile /etc/systemd/system/chkrootkit.service.d
sudo install -m 0755 "${DIR}/chkrootkit-check.py" /usr/local/bin/chkrootkit-check
sudo install -m 0644 "${DIR}/chkrootkit-check.conf" /etc/systemd/system/chkrootkit.service.d/chkrootkit-check.conf
sudo systemctl daemon-reload
sudo systemctl enable --now chkrootkit.timer

if sudo test -f /var/log/chkrootkit/log.expected; then
  # Checks the latest scan now; the next scan runs it by itself.
  sudo /usr/local/bin/chkrootkit-check
else
  echo "No baseline yet: see the steps at the top of this script."
fi
