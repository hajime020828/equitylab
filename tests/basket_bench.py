"""Time taken by analyze() (by basket size): python tests\bench.py"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np

from equitylab.basket import engine
d = engine.load()
order = np.argsort(-d.bw)
for n in (10, 50, 225, 500, 1636):
    pos = [[d.code[i], float(d.bw[i])] for i in order[:n]]
    ts = []
    for _ in range(30):
        t = time.perf_counter()
        engine.analyze(dict(positions=pos, unit="weight", notional=1e10))
        ts.append(time.perf_counter() - t)
    print(f"{n:5d} names: median {np.median(ts) * 1000:6.2f} ms")
