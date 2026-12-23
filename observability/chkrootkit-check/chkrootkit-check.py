#!/usr/bin/env python3
"""Turn the daily chkrootkit result into node_exporter textfile metrics.

Runs as root right after each scan (ExecStartPost of chkrootkit.service).
Compares log.today with the reviewed log.expected and drops only differences it
can verify as harmless:
  * the BPFDoor warning, when the process is the host's own, unmodified chronyd
  * files that belong to an installed package and match its checksums
  * interfaces reported as not promiscuous, whatever their name or order
  * "infected ports" that only match part of an IPv6 address
A program the baseline already lists as INFECTED (a reviewed false alarm) is
checked against its package every day, so a real change to it still shows up.
Everything else is exported as a finding, "urgent" or "review".
"""
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from functools import lru_cache

LOG_DIR = "/var/log/chkrootkit"
PROM_FILE = "/var/lib/node_exporter/textfile/chkrootkit.prom"
CHRONYD = "/usr/sbin/chronyd"
MAX_FINDINGS = 20

PROC_STACK = re.compile(r"^/proc/(\d+)/stack:")
CHECK_NAME = re.compile(r"^Checking `([^']+)'\.\.\.")
INFECTED_PROGRAM = re.compile(r"^Checking `([^']+)'\.\.\.\s+INFECTED$")
INFECTED_PORTS = re.compile(r"infected ports:([ \d]+)")
XOR_DDOS = "Possible Linux.Xor.DDoS installed"
# Newer chkrootkit versions add the owner after a path.
OWNER_NOTE = re.compile(r" \[(From Debian package: .*|Not from a Debian package)\]$")
# chkrootkit-daily's FILTER writes this for the usual network managers.
KNOWN_SNIFFER = "<interface>: PACKET SNIFFER("
NOT_PROMISC = re.compile(r"^\S+: not promisc and no packet sniffer sockets$")
URGENT = re.compile(
    r"\bINFECTED\b|\bPROMISC\b|\bTrojan\b|\bMalicious\b|\bMalware\b"
    r"|^/etc/cron\.hourly/(udev|gcc)\.sh\b"  # left by Xor.DDoS
    r"|rootkit installed|LKM installed|process hidden for|Possible .* installed",
)


def run(*cmd):
    return subprocess.run(
        cmd, capture_output=True, text=True, errors="backslashreplace", timeout=60,
        env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"},
    )


@lru_cache(maxsize=None)
def dpkg_verify_clean(package):
    result = run("dpkg", "-V", package)
    return result.returncode == 0 and not result.stdout.strip()


def is_host_chronyd(pid):
    """True only if pid runs the host's own chronyd file, unmodified."""
    try:
        # Compares the file itself: a container's or a deleted chronyd differs.
        same = os.path.samefile(f"/proc/{pid}/exe", CHRONYD)
    except OSError:
        return False
    return same and dpkg_verify_clean("chrony")


def process_name(pid):
    try:
        return os.readlink(f"/proc/{pid}/exe")
    except OSError:
        return "a process that has since exited"


def owning_packages(path):
    # Packages may record /lib/... for what is /usr/lib/... on disk.
    names = [path]
    if path.startswith("/usr/"):
        names.append(path[len("/usr"):])
    for name in names:
        # Escaped, since dpkg -S treats its argument as a glob.
        pattern = re.sub(r"([\\*?\[\]])", r"\\\1", name)
        result = run("dpkg", "-S", pattern)
        for line in result.stdout.splitlines():
            owners, _, found = line.rpartition(": ")
            if found == name and not owners.startswith("diversion "):
                return [p.strip() for p in owners.split(",")]
    return []


def is_unmodified_package_path(path):
    """True if a package owns path, verifies clean, and nothing was added to it."""
    packages = owning_packages(path)
    if not packages or not all(dpkg_verify_clean(p) for p in packages):
        return False
    if os.path.isdir(path) and not os.path.islink(path):
        known = set()
        for package in packages:
            for name in run("dpkg", "-L", package).stdout.splitlines():
                known.add(os.path.join(os.path.realpath(os.path.dirname(name)),
                                       os.path.basename(name)))
        for root, dirs, files in os.walk(os.path.realpath(path)):
            if any(os.path.join(root, n) not in known for n in dirs + files):
                return False
    return True


def is_unmodified_program(name):
    path = shutil.which(name, path="/usr/sbin:/usr/bin:/sbin:/bin")
    return bool(path) and is_unmodified_package_path(os.path.realpath(path))


def port_status(port, sockets=None):
    """Why chkrootkit's port pattern matched: "open", "address" or "unknown"."""
    if sockets is None:
        sockets = run("ss", "-Htuan").stdout.splitlines()
    in_address = re.compile(rf":{port}[a-f%\]]")
    status = "unknown"
    for line in sockets:
        fields = line.split()
        if len(fields) < 6 or not (fields[0] == "udp" or fields[1] == "LISTEN"):
            continue
        local, peer = fields[4], fields[5]
        if port in (local.rpartition(":")[2], peer.rpartition(":")[2]):
            return "open"
        if in_address.search(local) or in_address.search(peer):
            status = "address"
    return status


def missing_checks(expected, today):
    """Checks the baseline has and today lacks: the scan did not finish."""
    def names(lines):
        return {m.group(1) for m in map(CHECK_NAME.match, lines) if m}
    return sorted(names(expected) - names(today))


def classify(expected, today, chronyd_ok=is_host_chronyd,
             package_ok=is_unmodified_package_path, name_of=process_name,
             program_ok=is_unmodified_program, port_of=port_status):
    """Return a list of (severity, text) for everything not verified harmless."""
    findings = []
    known = set(expected)
    # Looked up every day, not only when changed: the same line can later stand
    # for another process, a replaced program or a port that is really open.
    for line in today:
        match = INFECTED_PROGRAM.match(line)
        if match and line in known and not program_ok(match.group(1)):
            findings.append(("urgent", f"{match.group(1)} is reported INFECTED and "
                             "no longer matches its package"))
        match = INFECTED_PORTS.search(line)
        for port in match.group(1).split() if match else ():
            status = port_of(port)
            if status == "open":
                findings.append(("urgent", f"Possible bindshell: port {port} is open"))
            elif status == "unknown":
                findings.append(("review", f"Possible bindshell: port {port} was "
                                 "reported during the scan, but is not open now"))
        match = PROC_STACK.match(line)
        if match and not chronyd_ok(match.group(1)):
            findings.append(("urgent", "Possible BPFDoor malware: process "
                             f"{match.group(1)} ({name_of(match.group(1))})"))

    # A multiset difference, so a changed order is not a difference.
    for line in (Counter(today) - Counter(expected)):
        text = line.strip()
        if not text or PROC_STACK.match(text) or NOT_PROMISC.match(text):
            continue
        if INFECTED_PORTS.search(text) or text.startswith("Checking `bindshell'"):
            continue
        if text.startswith(KNOWN_SNIFFER) and line in known:
            continue  # one more or one less interface of the same kind
        # Any executable file in /tmp triggers that test. The files it found are
        # findings of their own, and its real traces in cron.hourly are urgent.
        if URGENT.search(text) and XOR_DDOS not in text:
            findings.append(("urgent", text))
        elif not (text.startswith("/") and package_ok(OWNER_NOTE.sub("", text))):
            findings.append(("review", text))
    return findings


def label(text):
    # <, > and & are Slack markup; a file name must not be able to use it.
    text = re.sub(r"[<>&`]", "_", re.sub(r"\s+", " ", text))
    text = "".join(c if c.isprintable() else "?" for c in text)[:200]
    return text.replace("\\", "\\\\").replace('"', '\\"')


def render(findings, success, scanned_at):
    out = ["# HELP chkrootkit_finding Scan difference that was not verified as harmless.",
           "# TYPE chkrootkit_finding gauge"]
    findings = sorted(set((s, label(t)) for s, t in findings), key=lambda f: f[0] != "urgent")
    for severity, text in findings[:MAX_FINDINGS]:
        out.append(f'chkrootkit_finding{{severity="{severity}",finding="{text}"}} 1')
    out += ["# HELP chkrootkit_findings Number of findings by severity.",
            "# TYPE chkrootkit_findings gauge"]
    for severity in ("urgent", "review"):
        count = sum(s == severity for s, _ in findings)
        out.append(f'chkrootkit_findings{{severity="{severity}"}} {count}')
    out += ["# HELP chkrootkit_check_success 1 if the last scan finished and was compared.",
            "# TYPE chkrootkit_check_success gauge",
            f"chkrootkit_check_success {int(success)}",
            "# HELP chkrootkit_last_scan_timestamp_seconds When the last scan wrote its log.",
            "# TYPE chkrootkit_last_scan_timestamp_seconds gauge",
            f"chkrootkit_last_scan_timestamp_seconds {int(scanned_at)}"]
    return "\n".join(out) + "\n"


def read_lines(name):
    with open(os.path.join(LOG_DIR, name), encoding="utf-8", errors="backslashreplace") as f:
        return f.read().splitlines()


def main():
    findings, success, scanned_at = [], False, 0
    try:
        scanned_at = os.path.getmtime(os.path.join(LOG_DIR, "log.today"))
        expected, today = read_lines("log.expected"), read_lines("log.today")
        missing = missing_checks(expected, today)
        findings = classify(expected, today)
        success = bool(expected) and not missing
        if missing:
            print("scan is incomplete, missing:", ", ".join(missing), file=sys.stderr)
    except Exception as error:  # reported through chkrootkit_check_success
        print(f"check failed: {error!r}", file=sys.stderr)

    tmp = PROM_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(render(findings, success, scanned_at))
    os.chmod(tmp, 0o644)
    os.replace(tmp, PROM_FILE)
    for severity, text in findings:
        print(f"{severity}: {text}")
    print(f"{len(findings)} finding(s), success={int(success)}")


if __name__ == "__main__":
    main()
