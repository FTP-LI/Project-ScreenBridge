import queue
import tempfile
import unittest
from pathlib import Path
import sys
import subprocess
import threading
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "apps" / "windows" / "helper"))
sys.path.insert(0, str(ROOT / "prototypes" / "usb" / "host"))

from pairing import PairingStore
from host_session import HostSession
from session_machine import DeviceSeen, SessionMachine
from main import HelperRuntime
from protocol import encode_frame


class FakeBus:
    def __init__(self, present=()):
        self.present = list(present)
        self.callback = None
        self.unsubscribed = 0

    def subscribe(self, callback):
        self.callback = callback
        return self.unsubscribe

    def enumerate_present(self):
        return list(self.present)

    def unsubscribe(self):
        self.unsubscribed += 1


class FakeSession:
    def __init__(self):
        self.events = []
        self.machine = type("Machine", (), {"paired_keys": set(), "actions": []})()
        self.emit_handshake = False
        self.control_messages = []

    def handle(self, kind, device):
        self.events.append((kind, device))
        if self.emit_handshake:
            self.machine.actions.append("handshake")

    def stop(self, reason):
        self.events.append(("stop", reason))

    def accept_frame(self, payload):
        self.control_messages.append(payload)


class HelperRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = PairingStore(Path(self.tmp.name) / "pairing.json")
        self.device = DeviceSeen("tablet-a", 0x18D1, 0x2D00, 0, True)

    def test_start_subscribes_before_snapshot_and_forwards_events(self):
        bus = FakeBus([self.device])
        session = FakeSession()
        runtime = HelperRuntime(self.store, bus.subscribe, bus.enumerate_present, session)
        runtime.start()
        self.assertEqual(session.events, [("arrive", self.device)])
        self.assertIsNotNone(bus.callback)
        runtime.stop()
        self.assertEqual(bus.unsubscribed, 1)
        self.assertEqual(session.events[-1], ("stop", "background"))

    def test_pair_and_forget_updates_store_and_session_machine(self):
        runtime = HelperRuntime(self.store, lambda callback: lambda: None, lambda: (), FakeSession())
        runtime.pair("tablet-a")
        self.assertTrue(self.store.contains("tablet-a"))
        self.assertIn("tablet-a", runtime.session.machine.paired_keys)
        runtime.forget("tablet-a")
        self.assertFalse(self.store.contains("tablet-a"))
        self.assertNotIn("tablet-a", runtime.session.machine.paired_keys)

    def test_handshake_callback_only_runs_for_handshake_action(self):
        bus = FakeBus()
        session = FakeSession()
        session.machine.actions = ["handshake"]
        session.emit_handshake = True
        called = []
        runtime = HelperRuntime(self.store, bus.subscribe, bus.enumerate_present, session,
                                handshake=lambda device: called.append(device))
        runtime.start()
        bus.callback("arrive", self.device)
        self.assertEqual(called, [self.device])
        session.machine.actions = ["wait_tablet"]
        session.emit_handshake = False
        bus.callback("arrive", DeviceSeen("tablet-b", 0x18D1, 0x2D00, 0, True))
        self.assertEqual(called, [self.device])

    def test_handshake_failure_stops_session_without_killing_event_path(self):
        bus = FakeBus()
        session = FakeSession()
        session.emit_handshake = True
        runtime = HelperRuntime(
            self.store,
            bus.subscribe,
            bus.enumerate_present,
            session,
            handshake=lambda device: (_ for _ in ()).throw(RuntimeError("handshake failed")),
        )
        runtime.start()
        bus.callback("arrive", self.device)
        self.assertIn(("stop", "stop"), session.events)

    def test_accessory_arrival_reads_control_ready_from_injected_transport(self):
        bus = FakeBus()
        machine = SessionMachine(())
        session = HostSession(machine, lambda: self.fail("unexpected second USB open"))
        ready = encode_frame(7, b"SBC1\x02\x01\x00\x03")
        stop = encode_frame(8, b"SBC1\x03\x01\x00\x03")
        waiting = threading.Event()
        closed = threading.Event()
        reads = iter([TimeoutError(), ready + stop + ready])

        class ControlTransport:
            def read(self, size, timeout_ms):
                item = next(reads, None)
                if isinstance(item, Exception):
                    raise item
                if item is not None:
                    return item
                waiting.set()
                closed.wait(1)
                raise TimeoutError()

            def close(self):
                closed.set()

        runtime = HelperRuntime(self.store, bus.subscribe, bus.enumerate_present,
                                session, control_opener=ControlTransport)
        runtime.pair(self.device.key)
        runtime.start()
        self.addCleanup(runtime.stop)
        bus.callback("arrive", self.device)
        self.assertTrue(waiting.wait(1))
        self.assertEqual(machine.phase, "running")
        self.assertEqual(machine.actions.count("open_session"), 2)
        self.assertEqual(machine.actions.count("cleanup"), 1)
        other = DeviceSeen("other", 0x18D1, 0x2D00, 0, True)
        bus.callback("arrive", other)
        bus.callback("remove", other)
        self.assertFalse(closed.is_set())
        bus.callback("remove", self.device)
        self.assertTrue(closed.is_set())
        self.assertEqual(machine.phase, "disconnected")

    def video_runtime(self, stream):
        bus = FakeBus()
        self.store.add(self.device.key)
        session = HostSession(SessionMachine(()), lambda: self.fail("unexpected second handle"))
        packets = queue.Queue()
        closed = threading.Event()

        class DuplexTransport:
            def read(self, size, timeout_ms):
                packet = packets.get(timeout=3)
                if packet is None:
                    raise OSError("closed")
                return packet

            def close(self):
                if not closed.is_set():
                    closed.set()
                    packets.put(None)

        transport = DuplexTransport()
        runtime = HelperRuntime(self.store, bus.subscribe, bus.enumerate_present, session,
                                control_opener=lambda: transport, stream_session=stream)
        runtime.start()
        self.addCleanup(runtime.stop)
        bus.callback("arrive", self.device)
        return bus, runtime, packets, closed, transport

    def test_ready_streams_on_control_handle_and_stop_releases_before_restart(self):
        started = queue.Queue()
        ended = queue.Queue()

        def stream(transport, stopped, keyframe_sent):
            keyframe_sent()
            started.put(transport)
            stopped.wait(3)
            ended.put(transport)

        bus, runtime, packets, closed, transport = self.video_runtime(stream)
        ready = encode_frame(1, b"SBC1\x02\x01\x00\x03")
        stop = encode_frame(2, b"SBC1\x03\x01\x00\x03")
        cursor_capability = encode_frame(0, b"SBC1\x01\x02\x00\x03")
        packets.put(cursor_capability + ready + cursor_capability + ready)
        self.assertIs(started.get(timeout=2), transport)
        self.assertTrue(runtime.session.machine.display_connected)
        packets.put(stop + ready)
        self.assertIs(ended.get(timeout=2), transport)
        self.assertIs(started.get(timeout=2), transport)
        bus.callback("remove", self.device)
        self.assertIs(ended.get(timeout=2), transport)
        self.assertTrue(closed.is_set())
        self.assertEqual(runtime.session.machine.actions.count("show_display"), 2)
        self.assertEqual(runtime.session.machine.actions.count("hide_display"), 2)
        self.assertNotIn("reject_control", runtime.session.machine.actions)
        self.assertFalse(runtime.session.machine.display_connected)

    def test_explicit_stop_wakes_tablet_after_video_worker_exits(self):
        ended = threading.Event()

        def stream(transport, stopped, keyframe_sent):
            stopped.wait(3)
            ended.set()

        _, _, packets, _, transport = self.video_runtime(stream)
        replies = queue.Queue()

        def write(data, timeout_ms):
            replies.put((ended.is_set(), bytes(data)))
            return len(data)

        transport.write = write
        packets.put(encode_frame(0, b"SBC1\x02\x01\x00\x03"))
        stop = b"SBC1\x03\x01\x00\x01"
        packets.put(encode_frame(1, stop))
        self.assertEqual(replies.get(timeout=2), (True, encode_frame(0, stop)))

    def test_encoder_failure_wakes_reader_and_releases_session(self):
        def fail(transport, stopped, keyframe_sent):
            raise RuntimeError("encoder unavailable")

        _, runtime, packets, closed, _ = self.video_runtime(fail)
        worker = runtime._control_thread
        packets.put(encode_frame(1, b"SBC1\x02\x01\x00\x03"))
        self.assertTrue(closed.wait(2))
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertIn("video_error:RuntimeError", runtime.session.machine.actions)
        self.assertEqual(runtime.session.machine.phase, "disconnected")

    def test_control_error_reopens_still_attached_accessory_without_new_arrival(self):
        bus = FakeBus([self.device])
        self.store.add(self.device.key)
        machine = SessionMachine(())
        session = HostSession(machine, lambda: self.fail("unexpected separate video handle"))
        waiting = threading.Event()
        closed = threading.Event()

        class Broken:
            def read(self, size, timeout):
                raise OSError("app closed the accessory")

            def close(self):
                pass

        class Reopened:
            first = True

            def read(self, size, timeout):
                if self.first:
                    self.first = False
                    return encode_frame(1, b"SBC1\x02\x01\x00\x03")
                waiting.set()
                closed.wait(3)
                raise OSError("closed")

            def close(self):
                closed.set()

        handles = iter((Broken(), Reopened()))
        runtime = HelperRuntime(self.store, bus.subscribe, bus.enumerate_present, session,
                                control_opener=lambda: next(handles))
        self.addCleanup(runtime.stop)
        runtime.start()
        self.assertTrue(waiting.wait(2))
        self.assertEqual(machine.phase, "running")
        runtime.stop()
        self.assertTrue(closed.is_set())

    def test_runtime_module_imports_from_repository_package(self):
        result = subprocess.run(
            [sys.executable, "-c", "import apps.windows.helper.main"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
