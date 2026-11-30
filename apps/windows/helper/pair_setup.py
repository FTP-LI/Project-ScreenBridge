"""Interactive first-use setup for the reference tablet, before starting its USB listener."""
import time

from session_machine import ACCESSORY_IDS, BOOTSTRAP_IDS, DEBUG_IDS


def _target(devices):
    if len(devices) != 1:
        raise RuntimeError("首次配对需要连接一台可识别的目标平板。")
    device = devices[0]
    identity = (device.vendor_id, device.product_id)
    if device.problem_code or (identity not in DEBUG_IDS and not device.interface_present):
        raise RuntimeError("目标设备的屏桥USB接口尚未就绪，请检查驱动配置。")
    return device


def pair_connected_tablet(enumerate_present, handshake, prompt):
    device = _target(list(enumerate_present()))
    identity = (device.vendor_id, device.product_id)
    if identity in BOOTSTRAP_IDS or identity in DEBUG_IDS:
        handshake(device)
        deadline = time.monotonic() + 15
        while True:
            devices = list(enumerate_present())
            if len(devices) > 1:
                raise RuntimeError("配件切换期间发现多个USB目标，请重新配对。")
            if devices:
                candidate = devices[0]
                if (candidate.vendor_id, candidate.product_id) in ACCESSORY_IDS:
                    if candidate.problem_code == 0 and candidate.interface_present:
                        device = candidate
                        break
                elif candidate.key != device.key:
                    raise RuntimeError("USB目标已更换，请重新开始配对。")
            if time.monotonic() >= deadline:
                raise TimeoutError("等待平板进入USB配件模式超时。")
            time.sleep(0.2)
    elif identity not in ACCESSORY_IDS:
        raise RuntimeError("请使用参考平板的正常USB模式或屏桥配件模式进行首次配对。")

    answer = prompt(f"将当前连接的平板（本机配对标识{device.key}）用于扩展桌面？[y/N] ")
    if answer.strip().lower() != "y":
        raise RuntimeError("已取消首次配对。")
    current = _target(list(enumerate_present()))
    if (current.key, current.vendor_id, current.product_id) != (device.key, device.vendor_id, device.product_id):
        raise RuntimeError("确认期间USB目标发生变化，请重新配对。")
    return device.key
