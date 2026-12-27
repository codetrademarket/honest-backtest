"""Makes invented.csv: six years of prices of a thing that doesn't exist. Another number gives other ones."""
import csv
import random
import sys
from datetime import date, timedelta
from math import exp

rng = random.Random(int(sys.argv[1]) if len(sys.argv) > 1 else 7)
day, price, drift, shake = date(2020, 1, 1), 100.0, 0.0004, 0.012
with open("invented.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["date", "open", "high", "low", "close", "volume"])
    while day < date(2026, 1, 1):
        if day.weekday() < 5:
            if rng.random() < 0.012:  # now and then the mood changes
                drift, shake = rng.gauss(0.0003, 0.0011), rng.uniform(0.006, 0.02)
            o = price * exp(rng.gauss(0, shake / 4))
            c = o * exp(rng.gauss(drift, shake))
            h, l = max(o, c) * exp(abs(rng.gauss(0, shake / 3))), min(o, c) * exp(-abs(rng.gauss(0, shake / 3)))
            w.writerow([day.isoformat(), *(f"{x:.2f}" for x in (o, max(h, o, c) + 0.01, l - 0.01, c)), rng.randint(2000, 9000)])
            price = c
        day += timedelta(1)
