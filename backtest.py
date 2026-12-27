#!/usr/bin/env python3
"""
Honest Backtest: tries a trading idea on old prices, and counts what it costs.

    python backtest.py invented.csv strategies/cross.py
    python backtest.py mine.csv strategies/cross.py --fee 0.1 --spread 0.05 --set SHORT=10
    python backtest.py mine.csv strategies/cross.py --sweep SHORT=5:60:5

You get report.html, one file that opens anywhere. Only Python 3.9 is needed, no packages.

What makes most backtests look too good is left out here on purpose:
  * An idea sees prices up to a close and acts at the NEXT open. It can't see further.
  * Fee, spread and slippage are taken from every trade.
  * It is held against doing nothing but holding, and against a thousand traders who throw dice.
  * The last third is shown on its own. If you tuned your numbers, tune them on the rest.

It is a calculator for old prices, not advice. What worked then says little about tomorrow.
"""
from __future__ import annotations

import argparse
import csv
import html
import importlib.util
import json
import math
import random
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass(frozen=True)
class Bar:
    day: str
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


def load(path: Path) -> list[Bar]:
    """A CSV with date, open, high, low, close and maybe volume. Also with ; and with Unix times."""
    text = path.read_text("utf-8-sig")
    rows = list(csv.reader(text.splitlines(), delimiter=";" if text.split("\n", 1)[0].count(";") > 2 else ","))
    if len(rows) < 31:
        sys.exit(f"backtest: {path} has {max(0, len(rows) - 1)} lines of prices. It takes at least 30")
    head = [c.strip().lower() for c in rows[0]]
    def col(*names):
        return next((i for i, h in enumerate(head) if h in names or any(h.startswith(n + " ") or h.startswith("<" + n) for n in names)), None)
    at = [col("date", "time", "timestamp", "datetime", "day", "open time"), col("open", "o"), col("high", "h"), col("low", "l"), col("close", "c", "adj close"), col("volume", "vol", "v")]
    if None in at[:5]:
        sys.exit(f"backtest: the first line of {path} has to name date, open, high, low and close. It says: {', '.join(rows[0])}")
    bars = []
    for n, r in enumerate(rows[1:], 2):
        if not any(c.strip() for c in r):
            continue
        try:
            d = r[at[0]].strip()
            if d.replace(".", "", 1).isdigit() and len(d) >= 9:
                t = float(d) / (1000 if len(d.split(".")[0]) > 11 else 1)
                d = datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d %H:%M").replace(" 00:00", "")
            else:
                d = datetime.fromisoformat(d.replace("Z", "+00:00")).strftime("%Y-%m-%d %H:%M").replace(" 00:00", "")
            o, h, l, c = (float(r[i].replace(" ", "")) for i in at[1:5])
            bars.append(Bar(d, o, h, l, c, float(r[at[5]] or 0) if at[5] is not None and at[5] < len(r) else 0.0))
        except (ValueError, IndexError):
            sys.exit(f"backtest: line {n} of {path} can't be read: {','.join(r)[:80]}")
    bars.sort(key=lambda b: b.day)
    for a, b in zip(bars, bars[1:]):
        if a.day == b.day:
            sys.exit(f"backtest: {a.day} is in {path} twice")
    for b in bars:
        if min(b.open, b.high, b.low, b.close) <= 0 or b.high < max(b.open, b.close, b.low) - 1e-9 or b.low > min(b.open, b.close) + 1e-9:
            sys.exit(f"backtest: the prices of {b.day} don't fit together: {b}")
    return bars


class Past:
    """What an idea may see: everything up to now, and not one price more."""

    def __init__(self, bars: list[Bar]):
        self._bars, self._n = bars, 0
        self._sums = {k: [0.0] for k in ("open", "high", "low", "close", "volume")}
        for b in bars:
            for k, s in self._sums.items():
                s.append(s[-1] + getattr(b, k))

    def __len__(self) -> int:
        return self._n

    def __getitem__(self, i):
        if isinstance(i, slice):
            return self._bars[: self._n][i]
        j = i + self._n if i < 0 else i
        if not 0 <= j < self._n:
            raise IndexError("that price isn't known yet" if j >= self._n else "that is before the first price")
        return self._bars[j]

    def mean(self, n: int, what: str = "close") -> float:
        """The average of the last n."""
        n = min(n, self._n)
        s = self._sums[what]
        return (s[self._n] - s[self._n - n]) / n

    def highest(self, n: int, what: str = "high") -> float:
        return max(getattr(b, what) for b in self[-n:])

    def lowest(self, n: int, what: str = "low") -> float:
        return min(getattr(b, what) for b in self[-n:])

    def strength(self, n: int = 14) -> float:
        """RSI, 0 to 100: how much of the movement of the last n closes went up."""
        c = [b.close for b in self[-(n + 1) :]]
        up = sum(max(0, b - a) for a, b in zip(c, c[1:]))
        down = sum(max(0, a - b) for a, b in zip(c, c[1:]))
        return 50.0 if up + down == 0 else 100 * up / (up + down)


def wishes(bars: list[Bar], decide, short: bool) -> list[float]:
    """What the idea wants to hold after each close: 1 is everything, 0 nothing, -1 all of it short."""
    past, me, out, last = Past(bars), {}, [], 0.0
    for i in range(len(bars)):
        past._n = i + 1
        w = decide(past, me)
        w = last if w is None else float(w)
        if not math.isfinite(w):
            sys.exit(f"backtest: decide() gave {w} on {bars[i].day}")
        last = max(-1.0 if short else 0.0, min(1.0, w))
        out.append(last)
    return out


@dataclass
class Run:
    equity: list[float]  # at every close
    trades: list[dict]
    paid: float


def simulate(bars: list[Bar], want: list[float], cost: float, start: float = 10_000.0, borrow: float = 0.0) -> Run:
    """Acts on the wish of yesterday's close at today's open. `cost` is the share lost on every trade."""
    cash, units, held, paid = start, 0.0, 0.0, 0.0
    equity, trades, deal = [], [], None
    per_bar = borrow / bars_per_year(bars)
    for i, b in enumerate(bars):
        w = want[i - 1] if i else 0.0
        if w != held:
            p, worth = b.open, cash + units * b.open
            # so many that, after paying for the trade, exactly the wished share is held
            more = w * (worth + cost * p * units) / (p * (1 + w * cost))
            new = more if more >= units else w * (worth - cost * p * units) / (p * (1 - w * cost))
            fee = abs(new - units) * p * cost
            turned = held and (w == 0 or (w > 0) != (held > 0))
            if turned:
                closing = abs(units) * p * cost
                out = cash + units * p - closing
                deal.update({"out": b.day, "out_price": p, "gain": out / deal["money"] - 1})
                trades.append(deal)
                deal = None
            cash += (units - new) * p - fee
            paid += fee
            units = new
            if w and deal is None:
                deal = {"in": b.day, "in_price": p, "side": "long" if w > 0 else "short", "money": worth - (abs(held) and abs(held) * worth * cost)}
            held = w
        if units < 0:
            interest = -units * b.close * per_bar
            cash -= interest
            paid += interest
        value = cash + units * b.close
        if value <= 0:
            equity += [0.0] * (len(bars) - i)
            break
        equity.append(value)
    if deal:
        deal.update({"out": None, "out_price": bars[-1].close, "gain": equity[-1] / deal["money"] - 1})
        trades.append(deal)
    return Run(equity, trades, paid)


def when(s: str) -> datetime:
    return datetime.fromisoformat(s)


def bars_per_year(bars: list[Bar]) -> float:
    days = (when(bars[-1].day) - when(bars[0].day)).total_seconds() / 86400
    return max(1.0, (len(bars) - 1) / max(days, 1e-9) * 365.25)


def numbers(bars: list[Bar], equity: list[float], start: float) -> dict:
    years = max(1e-9, (when(bars[-1].day) - when(bars[0].day)).total_seconds() / 86400 / 365.25)
    whole = equity[-1] / start - 1
    peak, fall, top, worst = start, 0.0, bars[0].day, (bars[0].day, bars[0].day)
    for b, e in zip(bars, equity):
        if e > peak:
            peak, top = e, b.day
        if e / peak - 1 < fall:
            fall, worst = e / peak - 1, (top, b.day)
    steps = [b / a - 1 for a, b in zip([start] + equity, equity) if a > 0]
    mid = sum(steps) / len(steps)
    dev = math.sqrt(sum((s - mid) ** 2 for s in steps) / max(1, len(steps) - 1))
    return {"whole": whole, "year": (1 + whole) ** (1 / years) - 1 if whole > -1 else -1.0, "years": years, "fall": fall, "fall_from": worst[0], "fall_to": worst[1], "shake": dev * math.sqrt(bars_per_year(bars)), "sharpe": mid / dev * math.sqrt(bars_per_year(bars)) if dev else 0.0}


def dice(bars: list[Bar], want: list[float], cost: float, times: int, seed: int = 1) -> tuple[float, list[float]]:
    """The same number of trades, each as long as before, on random days. How often is that better?"""
    moves = [bars[i + 1].open / bars[i].open - 1 for i in range(1, len(bars) - 1)]
    held = want[: len(moves)]  # the wish of close i is held from open i+1 to open i+2
    runs: list[list[float]] = []
    for w in held:
        if runs and runs[-1][0] == w:
            runs[-1][1] += 1
        else:
            runs.append([w, 1])
    def result(blocks) -> float:
        worth, last, i = 1.0, 0.0, 0
        for w, n in blocks:
            worth *= 1 - cost * abs(w - last)
            last = w
            for m in moves[i : i + n]:
                worth *= 1 + w * m
            i += n
        return worth - 1
    own = result(runs)
    inside, outside = [r for r in runs if r[0]], sum(n for w, n in runs if not w)
    rng, all_ = random.Random(seed), []
    for _ in range(times if inside else 0):
        rng.shuffle(inside)
        cuts = sorted(rng.randint(0, outside) for _ in inside)
        blocks, before = [], 0
        for r, c in zip(inside, cuts):
            if c > before:
                blocks.append((0.0, c - before))
            blocks.append(tuple(r))
            before = c
        if outside > before:
            blocks.append((0.0, outside - before))
        all_.append(result(blocks))
    return own, all_


def pct(x: float, places: int = 1) -> str:
    return f"{'−' if x < -0.5 / 10 ** (places + 2) else '+'}{abs(x) * 100:.{places}f}%"


def thin(n: int, most: int = 320) -> list[int]:
    step = max(1, math.ceil(n / most))
    return sorted(set(range(0, n, step)) | {n - 1})


def table(kind: str, title: str, head: list[str], rows: list[list], more: str = "") -> str:
    e = html.escape
    body = "".join("<tr>" + "".join(f"<td>{e(str(c))}</td>" for c in r) + "</tr>" for r in rows)
    return f'<table data-chart="{kind}" {more}><caption>{e(title)}</caption><thead><tr>{"".join(f"<th>{e(h)}</th>" for h in head)}</tr></thead><tbody>{body}</tbody></table>'


STYLE = """
:root{--page:#f3f4f6;--card:#fff;--ink:#15171a;--soft:#5d646e;--line:#dfe2e7;--good:#006c10;--bad:#b3261e;--chart-surface:var(--card)}
@media (prefers-color-scheme:dark){:root{--page:#0d0f12;--card:#16191d;--ink:#eceef1;--soft:#9aa2ad;--line:#272c33;--good:#53c556;--bad:#ff8a80}}
*{box-sizing:border-box}body{margin:0;background:var(--page);color:var(--ink);font:16px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:1080px;margin:0 auto;padding:40px 22px 56px}h1{font-size:clamp(25px,3.4vw,34px);line-height:1.15;letter-spacing:-.02em;margin:0 0 6px;text-wrap:balance}
.sub{color:var(--soft);margin:0 0 24px}.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:20px 22px;margin-bottom:14px}
.top{display:grid;grid-template-columns:minmax(240px,1.1fr) 2.4fr;gap:14px;margin-bottom:14px}.top .card{margin:0}
.hero small,.tile small{display:block;color:var(--soft);font-size:14px}.hero b{display:block;font-size:54px;line-height:1.1;letter-spacing:-.03em;font-weight:650;margin:4px 0 8px}.hero p{margin:0;color:var(--soft);font-size:14.5px}
.tiles{display:grid;grid-template-columns:repeat(3,1fr);gap:18px 22px}.tile b{display:block;font-size:23px;font-weight:620;line-height:1.3}.tile span{color:var(--soft);font-size:13.5px}
.two{display:grid;grid-template-columns:1fr 1fr;gap:14px}.two .card{min-width:0}h2{font-size:18px;margin:0 0 6px}.card p{margin:0 0 12px;color:var(--soft)}.card p strong{color:var(--ink)}
.plain{width:100%;border-collapse:collapse;font-size:14.5px;font-variant-numeric:tabular-nums}.plain :is(th,td){text-align:right;padding:8px 0 8px 14px;border-bottom:1px solid var(--line)}.plain :is(th,td):first-child{text-align:left;padding-left:0}.plain th{font-weight:500;color:var(--soft)}.scroll .plain{white-space:nowrap}.plain td+td{white-space:nowrap}
.scroll{overflow:auto;max-height:420px}.good{color:var(--good)}.bad{color:var(--bad)}footer{color:var(--soft);font-size:14px;margin-top:20px}
@media (max-width:820px){.top,.two{grid-template-columns:1fr}.tiles{grid-template-columns:1fr 1fr}.hero b{font-size:46px}}
"""


def report(out: Path, name: str, about: str, source: str, bars, want, run: Run, free: Run, hold: Run, start, costs, split, luck, sweep, dearer) -> str:
    e = html.escape
    n, nf, nh = numbers(bars, run.equity, start), numbers(bars, free.equity, start), numbers(bars, hold.equity, start)
    own, others = luck
    ahead = n["whole"] - nh["whole"]
    done = [t for t in run.trades if t["out"]]
    won = [t for t in done if t["gain"] > 0]
    inside = sum(1 for w in want if w) / len(want)
    better = sum(o >= own for o in others) / len(others) if others else 1.0
    cls = lambda x: "good" if x > 0 else "bad"
    title = f"{name} {'made' if n['whole'] >= 0 else 'lost'} {abs(n['whole']) * 100:.0f}% after costs, {abs(ahead) * 100:.0f} points {'more' if ahead >= 0 else 'less'} than holding"
    pick = thin(len(bars))
    lines = table("line", f"What {start:,.0f} became", ["Day", name, "Just holding"], [[bars[i].day[:10], f"{run.equity[i]:.0f}", f"{hold.equity[i]:.0f}"] for i in pick], 'data-height="320"')
    peak, under = start, []
    for x in run.equity:
        peak = max(peak, x)
        under.append(x / peak - 1)
    falls = table("area", "How far it was below its best day", ["Day", "Below"], [[bars[i].day[:10], f"{under[i] * 100:.1f}%"] for i in pick], 'data-height="170"')
    if others:
        lo, hi = min(others + [own]), max(others + [own])
        size = (hi - lo) / 24 or 1e-9
        rows = [[0, 0] for _ in range(24)]
        for o in others:
            rows[min(23, int((o - lo) / size))][0 if o < own else 1] += 1
        thrown = table("stack", f"{len(others):,} traders with dice", ["Result", f"Worse than {name}", "As good or better"], [[pct(lo + size * (i + 0.5), 0), *r] for i, r in enumerate(rows)], 'data-height="330"')
        verdict = f"<strong>{better * 100:.0f} of 100</strong> traders who bought on random days, as often and for as long, did as well or better. " + ("That is what luck looks like." if better > 0.05 else "That is hard to get by luck alone. If you tried many ideas before this one, it is easier.")
    else:
        thrown, verdict = "", "It never traded, so there is nothing to compare."
    k = split
    first, rest = numbers(bars[: k + 1], run.equity[: k + 1], start), numbers(bars[k:], run.equity[k:], run.equity[k] or 1e-9)
    hfirst, hrest = numbers(bars[: k + 1], hold.equity[: k + 1], start), numbers(bars[k:], hold.equity[k:], hold.equity[k])
    month = lambda i: when(bars[i].day).strftime("%b %Y")
    price = table("column", "The result, when a trade costs more or less", ["Cost of a trade", "Result"], [[f"{c:g}%", f"{r * 100:.1f}%"] for c, r in dearer], 'data-height="200"')
    part = lambda a, b, h: f"<tr><td>{a}</td><td class='{cls(b['whole'])}'>{pct(b['whole'])}</td><td>{pct(h['whole'])}</td><td>{pct(b['fall'])}</td></tr>"
    parts = f"<table class='plain'><thead><tr><th></th><th>{e(name)}</th><th>Holding</th><th>Worst fall</th></tr></thead><tbody>{part(f'{month(0)} to {month(k)}', first, hfirst)}{part(f'{month(k)} to {month(-1)}', rest, hrest)}</tbody></table>"
    deals = "".join(f"<tr><td>{t['in']}</td><td>{t['side']}</td><td>{t['in_price']:,.2f}</td><td>{t['out'] or 'still open'}</td><td>{t['out_price']:,.2f}</td><td class='{cls(t['gain'])}'>{pct(t['gain'])}</td></tr>" for t in reversed(run.trades))
    turned = table("line", f"The same idea with other numbers for {sweep[0]}", [sweep[0], "First part", "The rest"], [[v, f"{a * 100:.1f}%", f"{b * 100:.1f}%"] for v, a, b in sweep[1]], 'data-height="240"') if sweep else ""
    tiles = [
        ("Holding", pct(nh["whole"]), "bought on the first day, never sold"),
        ("Without costs", pct(nf["whole"]), f"costs ate {abs(nf['whole'] - n['whole']) * 100:.1f} points"),
        ("Worst fall", pct(n["fall"]), f"{n['fall_from'][:10]} to {n['fall_to'][:10]}"),
        ("Per year", pct(n["year"]), f"over {n['years']:.1f} years"),
        ("Trades", f"{len(run.trades)}", f"{len(won)} of {len(done)} finished ones won" if done else "none finished"),
        ("Time in the market", f"{inside * 100:.0f}%", f"Sharpe {n['sharpe']:.2f}, holding {nh['sharpe']:.2f}".replace("-", "−")),
    ]
    chart = (Path(__file__).parent / "table-to-chart.min.js").read_text("utf-8").replace("</script", "<\\/script")
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{e(name)}: backtest</title><style>{STYLE}</style></head><body><main>
<h1>{e(title)}</h1><p class="sub">{e(about)} Prices: {e(source)}, {bars[0].day[:10]} to {bars[-1].day[:10]}, {len(bars):,} of them. {e(costs)}</p>
<div class="top"><section class="card hero"><small>After costs</small><b class="{cls(n['whole'])}">{pct(n['whole'])}</b><p>{start:,.0f} became {run.equity[-1]:,.0f}. {run.paid:,.0f} went to fees, spread and slippage.</p></section>
<section class="card tiles">{''.join(f'<div class="tile"><small>{a}</small><b>{b}</b><span>{c}</span></div>' for a, b, c in tiles)}</section></div>
<section class="card">{lines}<div style="height:20px"></div>{falls}</section>
<div class="two"><section class="card"><h2>Could it be luck?</h2><p>{verdict}</p>{thrown}</section>
<section class="card"><h2>Does it hold on new prices?</h2><p>If you tuned the numbers of this idea, do it on the first line only. The second one is the test, and it only counts the first time you look.</p>{parts}<div style="height:26px"></div>{price}</section></div>
{f'<section class="card"><p>When the two lines have nothing to do with each other, the best number was found by chance.</p>{turned}</section>' if turned else ''}
<section class="card"><h2>Every trade</h2><div class="scroll"><table class="plain"><thead><tr><th>In</th><th></th><th>Price</th><th>Out</th><th>Price</th><th>After costs</th></tr></thead><tbody>{deals or '<tr><td>None</td></tr>'}</tbody></table></div></section>
<footer>A calculation with old prices, not advice, and no promise about new ones. Taxes are not in it. Real orders can fill at worse prices than an open.</footer>
</main><script>{chart}</script></body></html>"""
    out.write_text(page, "utf-8")
    return title


def idea(path: Path, settings: dict):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    if not path.is_file() or spec is None:
        sys.exit(f"backtest: there is no {path}")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    if not callable(getattr(m, "decide", None)):
        sys.exit(f"backtest: {path} needs a function  decide(past, me)")
    for k, v in settings.items():
        if not hasattr(m, k):
            sys.exit(f"backtest: {path} has no {k}. It has: {', '.join(x for x in vars(m) if x.isupper()) or 'nothing to set'}")
        setattr(m, k, v)
    return m


def value(s: str):
    try:
        return json.loads(s)
    except ValueError:
        return s


def main() -> int:
    a = argparse.ArgumentParser(prog="backtest", description="Tries a trading idea on old prices, and counts what it costs.")
    a.add_argument("prices", type=Path, help="a CSV with date, open, high, low, close")
    a.add_argument("idea", type=Path, help="a Python file with decide(past, me)")
    a.add_argument("--fee", type=float, default=0.1, help="percent of every trade (default 0.1)")
    a.add_argument("--spread", type=float, default=0.05, help="percent between buying and selling price (default 0.05)")
    a.add_argument("--slip", type=float, default=0.02, help="percent you get a worse price than the open (default 0.02)")
    a.add_argument("--money", type=float, default=10_000)
    a.add_argument("--short", action="store_true", help="allow selling short, decide() may give -1")
    a.add_argument("--borrow", type=float, default=3.0, help="percent a year for what is short (default 3)")
    a.add_argument("--split", type=float, default=0.67, help="where the first part ends (default 0.67)")
    a.add_argument("--set", action="append", default=[], metavar="NAME=VALUE")
    a.add_argument("--sweep", metavar="NAME=FROM:TO:STEP", help="try the idea with many numbers")
    a.add_argument("--dice", type=int, default=1000, help="how many random traders (default 1000)")
    a.add_argument("--out", type=Path, default=Path("report.html"))
    o = a.parse_args()
    bars = load(o.prices)
    settings = {k: value(v) for k, v in (s.split("=", 1) for s in o.set)}
    m = idea(o.idea, settings)
    cost = (o.fee + o.spread / 2 + o.slip) / 100
    if not 0 <= cost < 0.5:
        sys.exit("backtest: these costs can't be right")
    k = min(len(bars) - 2, max(1, int(len(bars) * o.split)))
    want = wishes(bars, m.decide, o.short)
    play = lambda w, c: simulate(bars, w, c, o.money, o.borrow / 100)
    run, free, hold = play(want, cost), simulate(bars, want, 0.0, o.money, 0.0), play([1.0] * len(bars), cost)
    sweep = None
    if o.sweep:
        key, span = o.sweep.split("=", 1)
        lo, hi, step = (float(x) for x in span.split(":"))
        rows, v = [], lo
        while v <= hi + 1e-9 and len(rows) < 200:
            v_ = int(v) if float(v).is_integer() else round(v, 6)
            r = play(wishes(bars, idea(o.idea, {**settings, key: v_}).decide, o.short), cost)
            rows.append((v_, r.equity[k] / o.money - 1, r.equity[-1] / (r.equity[k] or 1e-9) - 1))
            v += step
        sweep = (key, rows)
    name = getattr(m, "NAME", o.idea.stem.replace("_", " ").capitalize())
    about = (m.__doc__ or "").strip().split("\n\n")[0].replace("\n", " ")
    costs = f"Every trade costs {o.fee:g}% fee, half of {o.spread:g}% spread and {o.slip:g}% slippage."
    dearer = [(c, play(want, c / 100).equity[-1] / o.money - 1) for c in (0, 0.05, 0.1, 0.2, 0.3, 0.5, 1)]
    title = report(o.out, name, about, o.prices.name, bars, want, run, free, hold, o.money, costs, k, dice(bars, want, cost, o.dice), sweep, dearer)
    print(title + ".")
    print(f"The report is {o.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
