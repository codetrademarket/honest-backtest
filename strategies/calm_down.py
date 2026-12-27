"""Buys after days of falling, sells when things have calmed down. Needs --short for the other way round."""

NAME = "Calm down"
DAYS, LOW, HIGH = 5, 20, 80


def decide(past, me):
    if len(past) <= DAYS:
        return 0
    s = past.strength(DAYS)
    if s < LOW:
        me["side"] = 1
    elif s > HIGH:
        me["side"] = -1
    elif me.get("side") == 1 and s > 50 or me.get("side") == -1 and s < 50:
        me["side"] = 0
    return me.get("side", 0)
