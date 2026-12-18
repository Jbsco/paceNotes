#!/usr/bin/env python3
"""Sends an invented drive to a panel's DiRT Rally 2.0 port, to see the live strip with no game running.

    tools/drive.py [PORT [SECONDS]]

PORT is 20777 when left out, and SECONDS 60. The drive goes out as a race of two laps, a hundred readings a
second. The panel shows such a race live and logs no run from it.
"""
import math
import os
import socket
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sample  # noqa: E402

RATE = 100


def datagram(row, metres):
    """One reading as the 66 floats DiRT Rally 2.0 sends."""
    f = [0.0] * 66
    f[1], f[2], f[7], f[29], f[31] = row[6], row[7] * metres, row[1] / 3.6, row[3], row[4]
    f[4], f[6] = row[8], row[9]
    f[33], f[37], f[60], f[61] = float(row[5]), row[2] * 2 * math.pi / 60, 2.0, metres
    f[63], f[64], f[65] = 6500 * 2 * math.pi / 60, 900 * 2 * math.pi / 60, 4.0
    return struct.pack("<66f", *f)


def send(port=20777, seconds=60.0):
    rows, metres = sample.invented_drive(rate=RATE)
    sock, began, sent = socket.socket(socket.AF_INET, socket.SOCK_DGRAM), time.time(), 0
    with sock:
        while sent < seconds * RATE:
            wait = began + sent / RATE - time.time()
            if wait > 0:
                time.sleep(wait)
            sock.sendto(datagram(rows[sent % len(rows)], metres), ("127.0.0.1", port))
            sent += 1
    return sent


if __name__ == "__main__":
    if len(sys.argv) > 3:
        sys.exit("usage: drive.py [PORT [SECONDS]]")
    print("drive: %d readings sent" % send(*[float(text) if at else int(text) for at, text in enumerate(sys.argv[1:3])]))
