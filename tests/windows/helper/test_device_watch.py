import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "apps" / "windows" / "helper"))

from device_watch import DeviceWatch, apply_presence
from session_machine import DeviceSeen, SessionMachine


def accessory(key="tablet-a"):
    return DeviceSeen(key, 0x18D1, 0x2D00, 0, True)


class Bus:
    def __init__(self, present, early=()):
        self.present = list(present)
        self.early = list(early)
        self.order = []
        self.callback = None
        self.stopped = 0

    def subscribe(self, callback):
        self.order.append("subscribe")
        self.callback = callback
        for kind, device in self.early:
            callback(kind, device)
        return self.stop

    def enumerate_present(self):
        self.order.append("enumerate")
        return list(self.present)

    def stop(self):
        self.stopped += 1


class DeviceWatchTests(unittest.TestCase):
    def test_late_start_subscribes_before_enumerate_and_reports_existing(self):
        device = accessory()
        bus = Bus([device])
        watch = DeviceWatch(bus.subscribe, bus.enumerate_present)
        watch.start()
        self.assertEqual(bus.order, ["subscribe", "enumerate"])
        self.assertEqual([kind for kind, _ in watch.events], ["arrive"])
        self.assertIs(watch.events[0][1], device)

    def test_arrival_during_subscribe_is_not_repeated_by_snapshot(self):
        device = accessory()
        bus = Bus([device], early=(("arrive", device),))
        watch = DeviceWatch(bus.subscribe, bus.enumerate_present)
        watch.start()
        self.assertEqual(watch.events, [("arrive", device)])

    def test_duplicate_notification_and_replug_after_removal(self):
        device = accessory()
        bus = Bus([])
        watch = DeviceWatch(bus.subscribe, bus.enumerate_present)
        watch.start()
        bus.callback("arrive", device)
        bus.callback("arrive", device)
        bus.callback("remove", device)
        bus.callback("remove", device)
        bus.callback("arrive", device)
        self.assertEqual(
            [kind for kind, item in watch.events],
            ["arrive", "remove", "arrive"],
        )
        self.assertTrue(all(item is device for _, item in watch.events))

    def test_removal_of_later_snapshot_item_during_replay_is_delivered_last(self):
        a, b = accessory("a"), accessory("b")
        bus = Bus([a, b])
        forwarded = []
        def deliver(kind, device):
            forwarded.append((kind, device.key))
            if device is a:
                bus.callback("remove", b)
        watch = DeviceWatch(bus.subscribe, bus.enumerate_present, deliver)
        watch.start()
        self.assertEqual(forwarded, [("arrive", "a"), ("arrive", "b"), ("remove", "b")])
        bus.callback("arrive", b)
        self.assertEqual(forwarded[-1], ("arrive", "b"))

    def test_snapshot_failure_unsubscribes_and_late_old_notification_is_ignored(self):
        bus = Bus([])
        attempts = []
        def enumerate_present():
            if not attempts:
                attempts.append(1)
                raise OSError("snapshot failed")
            return []
        watch = DeviceWatch(bus.subscribe, enumerate_present)
        with self.assertRaises(OSError):
            watch.start()
        self.assertEqual(bus.stopped, 1)
        stale = bus.callback
        watch.start()
        stale("arrive", accessory("old"))
        bus.callback("arrive", accessory("new"))
        self.assertEqual([device.key for _, device in watch.events], ["new"])
        watch.stop()

    def test_started_notification_replaces_not_ready_snapshot_once(self):
        ready = accessory()
        late = DeviceSeen(ready.key, ready.vendor_id, ready.product_id, 28, False)
        bus = Bus([late])
        machine = SessionMachine((ready.key,))
        watch = DeviceWatch(bus.subscribe, bus.enumerate_present,
                            lambda kind, device: apply_presence(machine, kind, device))
        watch.start()
        self.assertEqual(machine.phase, "needs_setup")
        bus.callback("arrive", ready)
        bus.callback("arrive", ready)
        self.assertEqual(machine.phase, "waiting_tablet")
        self.assertEqual(len(watch.events), 2)

    def test_stop_unsubscribes_once(self):
        bus = Bus([])
        watch = DeviceWatch(bus.subscribe, bus.enumerate_present)
        watch.start()
        watch.stop()
        watch.stop()
        self.assertEqual(bus.stopped, 1)

    def test_presence_feeds_one_session_and_unplug_cleans_it(self):
        device = accessory()
        other = accessory("other-tablet")
        machine = SessionMachine(("tablet-a",))
        bus = Bus([device])
        watch = DeviceWatch(bus.subscribe, bus.enumerate_present)
        watch.start()
        for kind, item in watch.events:
            apply_presence(machine, kind, item)
        apply_presence(machine, "arrive", device)
        apply_presence(machine, "remove", other)
        self.assertEqual(machine.phase, "waiting_tablet")
        self.assertEqual(machine.actions.count("handshake"), 0)
        apply_presence(machine, "remove", device)
        apply_presence(machine, "remove", device)
        self.assertEqual(machine.phase, "disconnected")
        self.assertEqual(machine.actions.count("cleanup"), 1)
        self.assertFalse(machine.display_connected)

    def test_events_are_forwarded_to_runtime_callback_once(self):
        device = accessory()
        bus = Bus([])
        forwarded = []
        watch = DeviceWatch(
            bus.subscribe,
            bus.enumerate_present,
            on_event=lambda kind, item: forwarded.append((kind, item)),
        )
        watch.start()
        bus.callback("arrive", device)
        bus.callback("arrive", device)
        bus.callback("remove", device)
        self.assertEqual(forwarded, [("arrive", device), ("remove", device)])


if __name__ == "__main__":
    unittest.main()
