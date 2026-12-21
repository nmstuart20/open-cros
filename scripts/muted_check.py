"""Read-only serial check of the normal build. Does not measure acoustic output."""
import argparse
import re
import time
from pathlib import Path


def capture(port_name, seconds, path):
    import serial

    with path.open("x") as log, serial.Serial(port_name, 115200, timeout=.5) as port:
        start = time.monotonic()
        while time.monotonic() - start < seconds:
            line = port.readline().decode().strip()
            if line:
                print(f"{time.monotonic()-start:.3f} {line}", file=log, flush=True)


def check(lines, seconds):
    last = dict(meter=0, status=0, health=0)
    limits = dict(meter=.6, status=1.8, health=12)
    reset = None
    previous = None
    cpu = memory = 0
    now = 0
    for row in lines:
        stamp, line = row.strip().split(" ", 1)
        if not now <= float(stamp) <= seconds + 1:
            raise ValueError("invalid timestamp or wrong duration")
        now = float(stamp)
        if line.startswith("watchdog "):
            if reset is not None:
                raise ValueError("second boot banner or serial reconnect")
            reset = line.split("last reset ")[-1]
        elif line.startswith("front "):
            if not line.endswith("| missed 0") or line.count("dBFS") != 2:
                raise ValueError(line)
            last["meter"] = update(last, limits, "meter", now)
        elif line.startswith("ctl "):
            if not all(s in line for s in ("out MUTED", "codec OK hp muted",
                                            "out pk silent", "clip 0")) or "FAULT" in line:
                raise ValueError(line)
            last["status"] = update(last, limits, "status", now)
        elif line.startswith("# uptime"):
            match = re.fullmatch(
                r"# uptime (\d+) s \| audio updates (\d+) \| audio mem max (\d+)/(\d+)"
                r" \| missed blocks 0 \| cpu max ([\d.]+)%", line)
            if not match:
                raise ValueError(line)
            uptime, blocks, used, capacity = map(int, match.groups()[:4])
            if previous and (uptime <= previous[0] or blocks <= previous[1]):
                raise ValueError("uptime or audio updates stopped advancing")
            previous = uptime, blocks
            cpu = max(cpu, float(match[5]))
            memory = max(memory, used)
            last["health"] = update(last, limits, "health", now)
    if not reset or not all(last.values()) or now < seconds - .6:
        raise ValueError("incomplete capture or missing banner")
    for key in last:
        update(last, limits, key, seconds)
    return (f"{seconds}s muted check passed | last reset {reset} | "
            f"missed blocks 0 | peak CPU {cpu}% | peak audio memory {memory}/{capacity}")


def update(last, limits, key, now):
    if now - last[key] > limits[key]:
        raise ValueError(f"serial gap in {key} near {now}s")
    return now


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--port", help="capture to a new log, otherwise replay an existing log")
    parser.add_argument("--seconds", type=int, default=65)
    args = parser.parse_args()
    if args.seconds < 20:
        parser.error("allow at least 20 seconds for health reports")
    try:
        if args.port:
            capture(args.port, args.seconds, args.log)
        with args.log.open() as stream:
            print(check(stream, args.seconds))
    except (ValueError, OSError) as error:
        parser.exit(1, f"Check failed: {error}\n")
