"""Holds while the average of the last days is above the average of the last months."""

NAME = "Two averages"
SHORT, LONG = 20, 60


def decide(past, me):
    if len(past) < LONG:
        return 0
    return 1 if past.mean(SHORT) > past.mean(LONG) else 0
