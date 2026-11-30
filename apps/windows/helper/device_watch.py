"""Presence watch that subscribes before it enumerates.

Duplicate arrival notifications for a device that is already present are ignored.
Removal of that device allows a later arrival to be delivered again.
Notifications may arrive on another thread; the watch does not open USB itself.
"""
from collections import deque
import threading


class DeviceWatch:
    def __init__(self, subscribe, enumerate_present, on_event=None):
        self._subscribe = subscribe
        self._enumerate_present = enumerate_present
        self._on_event = on_event
        self._unsubscribe = None
        self._generation = None
        self._pending = deque()
        self._draining = False
        self._present = {}
        self._lock = threading.Lock()
        self._delivery = threading.RLock()
        self.events = []

    def start(self):
        with self._lock:
            if self._generation is not None:
                return
            generation = self._generation = object()
            self._present.clear()
            # Collect notifications behind the initial snapshot.
            self._draining = True
        try:
            unsubscribe = self._subscribe(lambda kind, device: self._notify(generation, kind, device))
            with self._lock:
                current = self._generation is generation
                if current:
                    self._unsubscribe = unsubscribe
            if not current:
                unsubscribe()
                return
            snapshot = tuple(self._enumerate_present())
            with self._lock:
                if self._generation is not generation:
                    return
                self._pending.extendleft(("arrive", device) for device in reversed(snapshot))
            self._drain(generation)
        except Exception:
            self._stop(generation)
            raise

    def stop(self):
        with self._lock:
            generation = self._generation
        self._stop(generation)

    def _stop(self, generation):
        with self._delivery, self._lock:
            if self._generation is not generation:
                return
            self._generation = None
            unsubscribe = self._unsubscribe
            self._unsubscribe = None
            self._pending.clear()
            self._draining = False
        if unsubscribe is not None:
            unsubscribe()

    def _notify(self, generation, kind, device):
        with self._lock:
            if self._generation is not generation:
                return
            self._pending.append((kind, device))
            if self._draining:
                return
            self._draining = True
        self._drain(generation)

    def _drain(self, generation):
        with self._delivery:
            while True:
                with self._lock:
                    if self._generation is not generation:
                        return
                    if not self._pending:
                        self._draining = False
                        return
                    kind, device = self._pending.popleft()
                try:
                    self._deliver(kind, device)
                except Exception:
                    with self._lock:
                        if self._generation is generation:
                            self._draining = False
                    raise

    def _deliver(self, kind, device):
        if kind == "arrive":
            state = (device.vendor_id, device.product_id, device.problem_code, device.interface_present)
            if self._present.get(device.key) == state:
                return
            self._present[device.key] = state
        elif kind == "remove":
            if self._present.pop(device.key, None) is None:
                return
        else:
            raise ValueError("unknown presence kind")
        self.events.append((kind, device))
        if self._on_event is not None:
            self._on_event(kind, device)


def apply_presence(machine, kind, device):
    if kind == "arrive":
        machine.attach(device)
        return
    if kind == "remove":
        if machine.device_key == device.key and machine.phase != "disconnected":
            machine.stop("unplug")
        return
    raise ValueError("unknown presence kind")
