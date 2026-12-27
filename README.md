# Honest Backtest

![The report: 50.5% after costs, and below it the strategy against just holding, year by year](docs/picture.jpg)

Tries a trading idea on old prices and counts what it costs. You get one HTML file with the
result, and most of the time the result is worse than you hoped. That is what it is for.

```
$ python backtest.py invented.csv strategies/cross.py
Two averages made 51% after costs, 37 points less than holding.
The report is report.html
```

## An idea is a few lines of Python

```python
SHORT, LONG = 20, 60

def decide(past, me):
    if len(past) < LONG:
        return 0
    return 1 if past.mean(SHORT) > past.mean(LONG) else 0
```

`1` is everything, `0.5` half, `0` nothing, and `-1` all of it short, with `--short`. `None` keeps
what you have. `past` knows `past[-1].close`, `past.mean(20)`, `past.highest(40)`,
`past.lowest(15)` and `past.strength(14)`. `me` is a notebook that stays from day to day. Three ideas
come with it.

## What it does differently

- **No looking ahead.** An idea sees prices up to a close and acts at the next open. Asking for a
  later price is an error, not a gold mine.
- **Every trade costs something:** fee, half the spread, slippage. The report shows how the result
  changes when a trade costs more.
- **Compared with holding,** which is what you would have done without the idea.
- **Compared with luck.** A thousand traders buy on random days, as often and for as long. If a
  third of them did better, the idea found nothing.
- **The last third is shown on its own.** With `--sweep SHORT=5:60:5` you see whether the numbers
  that were best in the first part were any good in the rest.

## Start

Python 3.9 or newer, nothing to install.

```
python backtest.py invented.csv strategies/breakout.py
python backtest.py yours.csv your_idea.py --fee 0.1 --spread 0.05 --slip 0.02
```

Your prices are a CSV with date, open, high, low and close, days or hours. `invented.csv` is made by
`make_prices.py` and belongs to nothing that exists.

## What it is not

It is a calculator for old prices. It is no advice, it knows nothing about tomorrow, and it doesn't
trade. It has no taxes, no dividends and no orders that only fill in part. One market at a time.

`python test_backtest.py` runs the tests, with sums done by hand. The charts in the report are drawn
by Table to Chart. MIT licence, see [LICENSE](LICENSE).

## Also on the market

[![Get it on codetrademarket](https://codetrademarket.com/badge.svg)](https://codetrademarket.com/listing/cf516e59-600b-413d-8638-cfc3320e1ef6)

The same thing as one download, and the place for a question that isn't a bug. Made by
[codetrademarket](https://codetrademarket.com), where people sell and [swap code](https://codetrademarket.com/swap).

An AI helped to make this. What was tried, and what wasn't, stands above.
