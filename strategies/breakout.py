"""Buys when a close is the highest in weeks, sells when one is the lowest in days."""

NAME = "Breakout"
ENTER, LEAVE = 40, 15


def decide(past, me):
    if len(past) <= ENTER:
        return 0
    now = past[-1].close
    # without today, or today would always be compared with itself
    before = past[-ENTER - 1 : -1]
    if now > max(b.high for b in before):
        return 1
    if now < min(b.low for b in before[-LEAVE:]):
        return 0
    return None  # nothing new: keep what you have
