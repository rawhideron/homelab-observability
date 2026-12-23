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


def classify(today, chronyd=("1336", "1333"), packaged=()):
    return chk.classify(BASE, today, chronyd_ok=lambda p: p in chronyd,
                        package_ok=lambda p: p in packaged, name_of=lambda p: "/tmp/x")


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

    def test_label_escaping(self):
        self.assertEqual(chk.label('/a "b"\n<!channel>\\'), '/a \\"b\\" _!channel_\\\\')


if __name__ == "__main__":
    unittest.main()
