"""Decide the next host step from the USB identities that are present.

This does not open a device. Accessory mode must not trigger another handshake.
"""

from aoa_handshake import ACCESSORY_IDS, BOOTSTRAP_IDS, DEBUG_IDS


def classify_present(identities):
    identities = list(identities)
    debug = [item for item in identities if item in DEBUG_IDS or item in BOOTSTRAP_IDS]
    accessory = [item for item in identities if item in ACCESSORY_IDS]
    if len(accessory) == 1 and not debug:
        return "wait_tablet"
    if len(debug) == 1 and not accessory:
        return "handshake"
    if not debug and not accessory:
        return "idle"
    return "ambiguous"
