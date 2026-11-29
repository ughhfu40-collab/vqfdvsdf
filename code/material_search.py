#!/usr/bin/env python3
"""Долгий поиск по одному материалу: оптимизатор engine.solve_material с разными сидами до срока.
Сохраняет лучший найденный вариант (json: area, assign) после каждого сида. Материалы независимы,
поэтому лучшие варианты по материалам потом объединяются (code/compose_plan.py) и проверяются validate.py.

  python3 code/material_search.py --stock S --orders O --materials M --material clear-4 --seeds 100-199 --iters 200000 --until 600 --out best_clear-4.json
"""
import argparse, json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from engine import Data, solve_material

ap = argparse.ArgumentParser()
for k in ('stock', 'orders', 'materials', 'material', 'seeds', 'out'):
    ap.add_argument('--' + k, required=True)
ap.add_argument('--iters', type=int, default=200000)
ap.add_argument('--until', type=float, required=True, help='секунд от старта')
a = ap.parse_args()
t0 = time.monotonic(); deadline = t0 + a.until
d = Data(a.stock, a.orders, a.materials)
lo, hi = map(int, a.seeds.split('-'))
best = json.load(open(a.out)) if os.path.exists(a.out) else {'area': -1}
for seed in range(lo, hi + 1):
    if time.monotonic() > deadline:
        break
    asg, pl = solve_material(d, a.material, iters=a.iters, seed=seed, deadline=deadline, anytime=True)
    ar = sum(d.area(p) for p in pl)
    if ar > best['area']:
        best = {'area': ar, 'seed': seed, 'assign': {r: list(v) for r, v in asg.items() if v}}
        json.dump(best, open(a.out + '.tmp', 'w')); os.replace(a.out + '.tmp', a.out)
        print(f'{a.material} seed {seed}: {ar / 1e6:.3f} m2 ({time.monotonic() - t0:.0f} s)', flush=True)
