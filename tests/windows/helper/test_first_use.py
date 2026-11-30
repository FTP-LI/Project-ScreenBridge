import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "apps/windows/helper"))
from pair_setup import pair_connected_tablet
from pairing import PairingStore
from pnp_source import device_from_instance, resolve_present_instance
from session_machine import DeviceSeen, SessionMachine


class FirstUseTests(unittest.TestCase):
    def setUp(self):
        self.accessory = DeviceSeen("a" * 16, 0x18D1, 0x2D00, 0, True)
        self.normal = DeviceSeen("b" * 16, 0x12D1, 0x107E, 0, True)

    def test_debug_composite_pairs_once_using_parent(self):
        parent = device_from_instance(r"USB\VID_12D1&PID_1101\demo", 0, False)
        child = device_from_instance(r"USB\VID_12D1&PID_1101&MI_00\demo", 0, True)
        self.assertIsNone(child)
        handshake = Mock()
        scan = Mock(side_effect=[[parent], [self.accessory], [self.accessory]])
        self.assertEqual(pair_connected_tablet(scan, handshake, lambda question: "y"), self.accessory.key)
        handshake.assert_called_once_with(parent)

    def test_pair_normal_mode_accessory_and_restart(self):
        opening = DeviceSeen(self.accessory.key, 0x18D1, 0x2D00, 0, False)
        scan = Mock(side_effect=[[self.normal], [], [opening], [self.accessory], [self.accessory]])
        handshake = Mock()
        with patch("pair_setup.time.sleep"):
            key = pair_connected_tablet(scan, handshake, lambda question: "y")
        handshake.assert_called_once_with(self.normal)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "pairing.json"
            PairingStore(path).add(key)
            machine = SessionMachine(PairingStore(path).keys())
            machine.attach(self.accessory)
            self.assertEqual(machine.phase, "waiting_tablet")
            self.assertNotIn(self.normal.key, path.read_text())

    def test_pair_rejects_cancel_ambiguity_and_changed_target(self):
        other = DeviceSeen("c" * 16, 0x18D1, 0x2D00, 0, True)
        for snapshots, answer in (([[]], "y"), ([[other, self.accessory]], "y"),
                                  ([[self.accessory]], ""), ([[self.accessory], [other]], "y")):
            with self.subTest(snapshots=snapshots):
                handshake = Mock()
                with self.assertRaises(RuntimeError):
                    pair_connected_tablet(Mock(side_effect=snapshots), handshake, lambda question: answer)
                handshake.assert_not_called()

    def test_instance_lookup_follows_exact_paired_key(self):
        first = r"USB\VID_18D1&PID_2D00\demo-a"
        second = r"USB\VID_18D1&PID_2D00\demo-b"
        device = device_from_instance(first, 0, True)
        with patch("pnp_source._present_instance_ids", return_value=[second, first]):
            self.assertEqual(resolve_present_instance(device), first)
        with patch("pnp_source._present_instance_ids", return_value=[second]):
            with self.assertRaises(RuntimeError):
                resolve_present_instance(device)

    def test_stale_store_preserves_other_instance_and_recovers_from_write_error(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "pairing.json"
            first, second = PairingStore(path), PairingStore(path)
            first.add("alpha")
            with patch("pairing.os.replace", side_effect=OSError("disk error")):
                with self.assertRaises(OSError):
                    second.add("beta")
            self.assertFalse(second.contains("beta"))
            second.add("beta")
            self.assertEqual(PairingStore(path).keys(), {"alpha", "beta"})
            first.forget("alpha")
            self.assertEqual(PairingStore(path).keys(), {"beta"})
