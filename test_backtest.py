import random
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

import backtest as B

HERE = Path(__file__).parent

def bars(*prices, gap=1):
    """Flat days: open, high, low and close are the same, so the sums can be done in the head."""
    return [B.Bar((date(2026, 1, 1) + timedelta(i * gap)).isoformat(), p, p, p, p) for i, p in enumerate(prices)]

near = lambda a, b, by=1e-9: abs(a - b) <= by * max(1, abs(b))

def test_acts_at_the_next_open():
    b = [B.Bar("2026-01-01", 100, 100, 100, 100), B.Bar("2026-01-02", 110, 130, 110, 130), B.Bar("2026-01-03", 130, 130, 130, 130)]
    r = B.simulate(b, [1, 1, 1], 0)
    # decided at the close of the first day, bought at 110 the day after, never at 100
    assert near(r.equity[-1], 10_000 * 130 / 110)

def test_costs_by_hand():
    r = B.simulate(bars(100, 100, 100, 100), [1, 0, 0, 0], 0.01)
    # 10,000 buys 10,000 / 1.01 worth of it, and 1% goes again on the way out
    assert near(r.equity[-1], 10_000 / 1.01 * 0.99) and near(r.paid, 10_000 - r.equity[-1])
    assert len(r.trades) == 1 and near(r.trades[0]["gain"], 0.99 / 1.01 - 1)

def test_half_is_half_after_paying():
    b = bars(*([100] * 5))
    for w in (0.5, 0.25, 1.0):
        r = B.simulate(b, [w] * 5, 0.02)
        paid = 10_000 - r.equity[-1]
        assert near(paid / 0.02, w * r.equity[-1])  # what was bought is exactly the wished share of what is left

def test_short():
    r = B.simulate(bars(100, 100, 90, 90), [-1, -1, -1, -1], 0)
    assert near(r.equity[-1], 11_000)
    r = B.simulate(bars(100, 100, 201, 201, 100), [-1] * 5, 0)
    assert r.equity[-1] == 0.0 and len(r.equity) == 5  # gone is gone

def test_turning_round_is_two_trades():
    r = B.simulate(bars(100, 100, 110, 110, 99, 99), [1, 1, -1, -1, 0, 0], 0)
    assert [t["side"] for t in r.trades] == ["long", "short"] and near(r.trades[0]["gain"], 0.1) and near(r.trades[1]["gain"], 0.1)
    assert near(r.equity[-1], 10_000 * 1.1 * 1.1)

def test_the_future_is_closed():
    b = bars(*range(100, 140))
    def cheat(past, me):
        try:
            past[len(past)]
        except IndexError as e:
            assert "isn't known yet" in str(e)
            return 0
        raise AssertionError("it could look ahead")
    B.wishes(b, cheat, False)
    seen = []
    B.wishes(b, lambda past, me: seen.append((len(past), past[-1].close, len(past[:]), past.mean(3))) or 0, False)
    assert seen[0] == (1, 100, 1, 100) and seen[9] == (10, 109, 10, 108) and seen[-1][2] == 40

def test_knowing_only_today_earns_nothing_on_dice():
    """Prices without memory: 'buy after a good day' must not earn anything before costs, on average."""
    total = 0
    for seed in range(60):
        rng, p, b = random.Random(seed), 100.0, []
        for i in range(500):
            c = p * (1 + rng.choice((-0.01, 0.01)))
            b.append(B.Bar((date(2024, 1, 1) + timedelta(i)).isoformat(), p, max(p, c), min(p, c), c))
            p = c
        w = B.wishes(b, lambda past, me: 1 if past[-1].close > past[-1].open else 0, False)
        total += B.simulate(b, w, 0).equity[-1] / 10_000 - 1
        # with yesterday's knowledge at yesterday's price it would be a gold mine. That is the mistake others make
        cheat = B.simulate(b, w[1:] + [0], 0).equity[-1] / 10_000 - 1
        assert cheat > 5
    assert abs(total / 60) < 0.05, total / 60

def test_dice_agree_with_the_real_run():
    b = B.load(HERE / "invented.csv")
    m = B.idea(HERE / "strategies/cross.py", {})
    w = B.wishes(b, m.decide, False)
    own, others = B.dice(b, w, 0.001, 300)
    r = B.simulate(b, w, 0.001)
    assert abs(own - (r.equity[-1] / 10_000 - 1)) < 0.03 and len(others) == 300 and len(set(others)) > 250

def test_worst_fall():
    n = B.numbers(bars(1, 1, 1, 1, 1), [100, 120, 60, 90, 130], 100)
    assert near(n["fall"], -0.5) and n["fall_from"] == "2026-01-02" and n["fall_to"] == "2026-01-03" and near(n["whole"], 0.3)

def test_reads_other_csvs_and_says_what_is_wrong():
    with tempfile.TemporaryDirectory() as t:
        f = Path(t, "p.csv")
        f.write_text("Time;Open;High;Low;Close\n" + "\n".join(f"{1767225600 + i * 86400};{i + 1};{i + 2};{i + 0.5};{i + 1.5}" for i in range(40)))
        b = B.load(f)
        assert b[0].day == "2026-01-01" and b[-1].close == 40.5
        for text, word in [("a,b\n" * 40, "has to name"), ("date,open,high,low,close\n" + "2026-01-01,1,1,1,1\n" * 40, "twice"), ("date,open,high,low,close\n" + "\n".join(f"{date(2026, 1, 1) + timedelta(i)},5,4,3,4" for i in range(40)), "don't fit"), ("date,open,high,low,close\n2026-01-01,1,1,1,1\n", "at least 30")]:
            f.write_text(text)
            try:
                B.load(f)
                raise AssertionError(text[:40])
            except SystemExit as e:
                assert word in str(e), (word, e)

def test_whole_report():
    with tempfile.TemporaryDirectory() as t:
        for s, more in (("cross", ["--sweep", "SHORT=5:50:15"]), ("breakout", ["--set", "ENTER=30"]), ("calm_down", ["--short"])):
            out = Path(t, s + ".html")
            r = subprocess.run([sys.executable, str(HERE / "backtest.py"), str(HERE / "invented.csv"), str(HERE / f"strategies/{s}.py"), "--dice", "50", "--out", str(out), *more], capture_output=True, text=True)
            assert r.returncode == 0, r.stderr
            page = out.read_text("utf-8")
            assert "not advice" in page and "nan" not in page.lower().replace("finance", "") and page.count("<table") >= 5
        r = subprocess.run([sys.executable, str(HERE / "backtest.py"), str(HERE / "invented.csv"), str(HERE / "strategies/cross.py"), "--set", "SHRT=3"], capture_output=True, text=True, cwd=t)
        assert r.returncode == 1 and "has no SHRT" in r.stderr

if __name__ == "__main__":
    n = 0
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
            n += 1
            print("ok  ", k)
    print(n, "tests passed")
