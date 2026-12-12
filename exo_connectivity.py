"""Discover the current Wi-Fi address and draw offline QR codes on the TFT."""
from functools import lru_cache
from ipaddress import IPv4Address
import json
import re
import socket

import segno


def wifi_status(command):
    rows = command("nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "device", "status")
    connected = set()
    for row in rows.splitlines():
        parts = row.split(":", 2)
        if len(parts) == 3 and parts[1] == "wifi" and parts[2].split(" ", 1)[0] == "connected":
            connected.add(parts[0])

    interfaces = json.loads(command("ip", "-j", "-4", "addr", "show", "up", "scope", "global") or "[]")
    addresses = []
    for interface in interfaces:
        name = interface["ifname"]
        if name.startswith(("docker", "br-", "veth")):
            continue
        for entry in interface["addr_info"]:
            addr = IPv4Address(entry["local"])
            if not addr.is_unspecified and not addr.is_link_local:
                addresses.append(dict(interface=name, address=str(addr), wifi=name in connected))
    routes = json.loads(command("ip", "-j", "-4", "route", "show", "default") or "[]") if connected else []
    defaults = [route.get("dev") for route in sorted(routes, key=lambda route: route.get("metric", 0))]
    active = next((name for name in defaults if name in connected), None)
    if active is None:
        active = next((item["interface"] for item in addresses if item["wifi"]), None)
    if active is None and connected:
        active = min(connected)
    details = command("nmcli", "-t", "-f", "GENERAL.STATE,GENERAL.CONNECTION,WIFI-PROPERTIES.AP",
                      "device", "show", active).splitlines() if active else []
    return {"addresses": addresses, "wifi": details, "wifi_interface": active}


def local_hostname():
    hostname = socket.gethostname().split(".", 1)[0].lower()
    if re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", hostname):
        return hostname + ".local"
    return None


def rectangles(matrix):
    """Merge module runs vertically; paint QR finder rings with three rectangles."""
    size = len(matrix)
    pixels = [list(row) for row in matrix]
    ops = []
    for x, y in ((0, 0), (size - 7, 0), (0, size - 7)):
        ops.extend(((x, y, 7, 7, True), (x + 1, y + 1, 5, 5, False),
                    (x + 2, y + 2, 3, 3, True)))
        for row in pixels[y:y + 7]:
            row[x:x + 7] = [0] * 7
    active = {}
    for y, row in enumerate(pixels):
        runs = {}
        x = 0
        while x < size:
            if not row[x]:
                x += 1
                continue
            start = x
            while x < size and row[x]:
                x += 1
            key = (start, x - start)
            runs[key] = active.pop(key, y)
        ops.extend((x, start, w, y - start, True) for (x, w), start in active.items())
        active = runs
    ops.extend((x, start, w, size - start, True) for (x, w), start in active.items())
    return ops


@lru_cache(maxsize=16)
def qr_rectangles(url):
    # Choosing a legal mask that uses fewer rectangles keeps the existing frame protocol.
    candidates = []
    for mask in range(8):
        qr = segno.make(url, error="L", mask=mask, micro=False, boost_error=False)
        for transpose in (False, True):
            matrix = tuple(zip(*qr.matrix)) if transpose else qr.matrix
            ops = rectangles(matrix)
            if transpose:
                ops = [(y, x, h, w, color) for x, y, w, h, color in ops]
            candidates.append((len(qr.matrix), ops))
    return min(candidates, key=lambda item: len(item[1]))


def draw_dashboard_qr(display, url, center_x, y, *, packet=False):
    size, ops = qr_rectangles(url)
    if len(ops) > (288 if packet else 114):
        return False
    scale = min(5, 164 // (size + 8)) if packet else 5
    if scale < 3:
        return False
    width = (size + 8) * scale
    x = center_x - width // 2
    white, black = (255, 255, 255), (0, 0, 0)
    display.draw_rect(x, y, width, width, white)
    for left, top, w, h, dark in ops:
        display.draw_rect(x + (left + 4) * scale, y + (top + 4) * scale,
                          w * scale, h * scale, black if dark else white)
    return True
