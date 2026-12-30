"""Counterbalance every browser order, workload order and the additional per-request delay."""
import itertools
from cases import APPS, DRIVERS

ORDERS = tuple(itertools.permutations(DRIVERS))


def visits(block):
    for turn in range(4):
        seed = 1 + 2 * block + turn % 2
        pos = (turn + block) % len(APPS)
        for app in APPS[pos:] + APPS[:pos]:
            lag = 40 * ((APPS.index(app) + block + turn + turn // 2) % 2)
            yield app, seed, lag
