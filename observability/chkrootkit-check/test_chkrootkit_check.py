#!/usr/bin/env python3
"""Run with: python3 test_chkrootkit_check.py"""
import importlib.util
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("chk", os.path.join(HERE, "chkrootkit-check.py"))
chk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(chk)

BASE = """Checking `ls'...                                            not infected
Checking `ps'...                                            not infected
WARNING: The following suspicious files and directories were found:
/usr/lib/modules/7.2.15/vdso/.build-id
Searching for Linux BPF Door...                             WARNING
WARNING: Possible Linux BPFDoor Malware installed:
/proc/1336/stack:[<0>] unix_seqpacket_recvmsg+0x3d/0x60
Searching for for hidden processes with chkproc...          not found
WARNING: Output from ifpromisc:
lo: not promisc and no packet sniffer sockets
br-aaa: not promisc and no packet sniffer sockets
docker0: not promisc and no packet sniffer sockets
Checking `wted'...                                          not found""".splitlines()


def classify(today, chronyd=("1336", "1333"), packaged=(), base=BASE, programs=(), port="unknown"):
    return chk.classify(base, today, chronyd_ok=lambda p: p in chronyd,
                        package_ok=lambda p: p in packaged, name_of=lambda p: "/tmp/x",
                        program_ok=lambda p: p in programs, port_of=lambda p: port)


def swap(old, new):
    return [new if line.startswith(old) else line for line in BASE]


class Classify(unittest.TestCase):
    def severities(self, *args, **kwargs):
        return [s for s, _ in classify(*args, **kwargs)]

    def test_same_as_baseline(self):
        self.assertEqual(classify(BASE), [])

    def test_reboot_and_kernel_update_are_quiet(self):
        today = swap("/proc/1336", "/proc/1333/stack:[<0>] unix_seqpacket_recvmsg+0x3d/0x60")
        new = "/usr/lib/modules/7.3.9/vdso/.build-id"
        today.insert(4, new)
        a, b = today.index(next(x for x in today if x.startswith("br-aaa"))), -2
        today[a], today[b] = today[b], today[a]
        today.insert(a, "br-new: not promisc and no packet sniffer sockets")
        self.assertEqual(classify(today, packaged=(new,)), [])

    def test_bpfdoor_on_another_process(self):
        self.assertEqual(self.severities(swap("/proc/1336", "/proc/99/stack:[<0>] x")), ["urgent"])

    def test_baseline_pid_now_another_process(self):
        self.assertEqual(self.severities(BASE, chronyd=()), ["urgent"])

    def test_infected_binary(self):
        self.assertEqual(self.severities(swap("Checking `ls'", "Checking `ls'...   INFECTED")), ["urgent"])

    def test_promiscuous_interface(self):
        self.assertEqual(self.severities(swap("lo:", "eth0: PROMISC PACKET SNIFFER(/usr/bin/x[9])")), ["urgent"])

    def test_hidden_process(self):
        today = BASE + ["WARNING: chkproc: Possible LKM Trojan installed:",
                        "You have     2 process hidden for ps command"]
        self.assertEqual(self.severities(today), ["urgent", "urgent"])

    def test_unowned_file_and_other_sniffer_need_review(self):
        self.assertEqual(self.severities(BASE + ["/usr/lib/.hidden", "eth0: PACKET SNIFFER(/usr/bin/tcpdump[9])"]),
                         ["review", "review"])

    def test_known_false_infected_is_verified_daily(self):
        base = swap("Checking `ls'", "Checking `ls'...        INFECTED")
        self.assertEqual(self.severities(base, base=base, programs=("ls",)), [])
        self.assertEqual(self.severities(base, base=base), ["urgent"])
        # Newly INFECTED is urgent even if the package looks clean.
        self.assertEqual(self.severities(base, programs=("ls",)), ["urgent"])

    def test_infected_ports(self):
        today = BASE + ["Checking `bindshell'...     WARNING",
                        "WARNING: Potential bindshell installed: infected ports: 600"]
        self.assertEqual(self.severities(today, port="address"), [])
        self.assertEqual(self.severities(today, port="unknown"), ["review"])
        self.assertEqual(self.severities(today, base=today, port="open"), ["urgent"])

    def test_script_in_tmp_needs_review(self):
        today = BASE + ["WARNING: Possible Linux.Xor.DDoS installed:", "/tmp/install.sh"]
        self.assertEqual(self.severities(today), ["review", "review"])
        today.append("/etc/cron.hourly/gcc.sh [Not from a Debian package]")
        self.assertEqual(self.severities(today), ["review", "review", "urgent"])

    def test_owner_note(self):
        path = "/usr/lib/modules/9/vdso/.build-id"
        today = BASE + [path + " [From Debian package: linux-modules-9]"]
        self.assertEqual(self.severities(today, packaged=(path,)), [])
        self.assertEqual(self.severities(BASE + ["/usr/lib/.x [Not from a Debian package]"]), ["review"])

    def test_number_of_known_sniffers(self):
        line = "<interface>: PACKET SNIFFER([NetworkManager]{PID})"
        self.assertEqual(self.severities(BASE + [line, line], base=BASE + [line]), [])
        self.assertEqual(self.severities(BASE + [line]), ["review"])

    def test_incomplete_scan(self):
        self.assertEqual(chk.missing_checks(BASE, BASE[:-1]), ["wted"])
        self.assertEqual(chk.missing_checks(BASE, BASE), [])


class System(unittest.TestCase):
    def test_package_paths(self):
        self.assertTrue(chk.owning_packages("/usr/bin/dpkg"))
        self.assertEqual(chk.owning_packages("/usr/bin/dpk?"), [])
        self.assertFalse(chk.is_unmodified_package_path("/no/such/file"))

    def test_own_process_is_not_chronyd(self):
        self.assertFalse(chk.is_host_chronyd(str(os.getpid())))
        self.assertFalse(chk.is_host_chronyd("999999999"))

    def test_port_status(self):
        v6 = "udp UNCONN 0 0 [fe80::fef7:600a]%veth7:3702 [::]:*"
        self.assertEqual(chk.port_status("600", [v6]), "address")
        self.assertEqual(chk.port_status("600", [v6, "tcp LISTEN 0 128 0.0.0.0:600 0.0.0.0:*"]), "open")
        self.assertEqual(chk.port_status("600", ["tcp ESTAB 0 0 10.0.0.1:600 10.0.0.2:5"]), "unknown")

    def test_programs(self):
        self.assertTrue(chk.is_unmodified_program("dpkg"))
        self.assertFalse(chk.is_unmodified_program("no-such-program"))

    def test_label_escaping(self):
        self.assertEqual(chk.label('/a "b"\n<!channel>\\'), '/a \\"b\\" _!channel_\\\\')


if __name__ == "__main__":
    unittest.main()
