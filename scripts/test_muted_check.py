import unittest

from muted_check import check


def trace():
    yield "0 watchdog RTWDOG 250 ms | last reset normal"
    for tick in range(1, 81):
        t = tick / 4
        yield f"{t} front -24 dBFS | rear -25 dBFS | missed 0"
        if tick % 4 == 0:
            yield (f"{t} ctl DISARMED | out MUTED | codec OK hp muted "
                   "| out pk silent clip 0")
        if tick % 40 == 0:
            yield (f"{t} # uptime {int(t)} s | audio updates {tick * 86} | "
                   "audio mem max 4/12 | missed blocks 0 | cpu max 0.9%")


class TestMutedCheck(unittest.TestCase):
    def test_clean(self):
        self.assertIn("passed", check(trace(), 20))

    def test_damaged(self):
        rows = list(trace())
        for damage in (rows[:-10], rows[:5] + rows[10:], rows[:12] + rows,
                       [s.replace("missed 0", "missed 1") for s in rows],
                       [s.replace("hp muted", "hp on") for s in rows],
                       [s.replace("updates 6880", "updates 3440") for s in rows],
                       [s for s in rows if "ctl " not in s]):
            with self.assertRaises(ValueError):
                check(damage, 20)
