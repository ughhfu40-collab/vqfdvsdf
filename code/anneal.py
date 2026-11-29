#!/usr/bin/env python3
"""Имитация отжига по одному материалу от готового плана: ход — очистить 1–3 остатка (чаще те, куда влезают
крупнейшие NEW-детали) и вставить свободные детали в случайном порядке; временные потери допускаются
(критерий Метрополиса), лучший план сохраняется сразу после каждого улучшения (validate-проверка — при сборке)."""
import argparse, math, os, random, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from engine import Data, Plan, TRIM
from improve_plan import load_plan_or_exit, Fit
ap = argparse.ArgumentParser()
for k in ('stock', 'orders', 'materials', 'plan', 'out', 'material'): ap.add_argument('--' + k, required=True)
ap.add_argument('--budget', type=float, default=280); ap.add_argument('--seed', type=int, default=1); ap.add_argument('--t0', type=float, default=0.02)
a = ap.parse_args(); T0 = time.monotonic(); dl = T0 + a.budget
d = Data(a.stock, a.orders, a.materials); fit = Fit(d, 40, a.seed); rng = fit.rng; mid = a.material
assign = load_plan_or_exit(d, a.plan)
rems = [r for r in d.S if d.S[r]['material_id'] == mid]; parts = [p for p in d.P if d.P[p]['material_id'] == mid]
comp = {p: [r for r in rems if d.compatible(p, r)] for p in parts}
A = {r: list(assign.get(r, [])) for r in rems}
area = d.area
def total(X): return sum(area(p) for v in X.values() for p in v)
cur = total(A); best = cur; bestA = {r: list(v) for r, v in A.items()}
scale = sum(area(p) for p in parts) / max(1, len(parts))
def save():
    place = {}
    full = {r: v for r, v in assign.items() if r not in A}; full.update({r: v for r, v in bestA.items() if v})
    for r, ps in full.items():
        if ps:
            for p, (x, y, rot) in fit.pack(r, ps).items(): place[p] = (r, x, y, rot)
    Plan(d, {r: v for r, v in full.items() if v}, place).write_csv(a.out + '.tmp'); os.replace(a.out + '.tmp', a.out)
it = 0
if not rems or not any(comp.values()):  # у материала нет остатков или ни одна деталь никуда не помещается
    print(f'{mid}: нечего улучшать — остатков {len(rems)}, деталей, которые куда-то помещаются, нет', flush=True)
    dl = T0
while time.monotonic() < dl:
    it += 1
    temp = a.t0 * scale * (1 - (time.monotonic() - T0) / a.budget)
    placed = {p for v in A.values() for p in v}
    free = [p for p in parts if p not in placed and comp[p]]
    if not free: break
    big = max(free, key=lambda p: area(p) * (0.5 + rng.random()))
    vict = set(rng.sample(comp[big], min(len(comp[big]), rng.randint(1, 2))))
    want = min(rng.randint(2, 4), len(rems))  # не больше, чем остатков у материала (иначе цикл не кончится)
    while len(vict) < want: vict.add(rng.choice(rems))
    old = {r: A[r] for r in vict}
    for r in vict: A[r] = []
    placed = {p for v in A.values() for p in v}
    pool = [p for p in parts if p not in placed and any(r in vict for r in comp[p])]
    pool.sort(key=lambda p: -area(p) * (0.6 + 0.8 * rng.random()))
    if rng.random() < 0.5 and big in pool: pool.remove(big); pool.insert(0, big)
    for p in pool:
        for r in sorted([r for r in comp[p] if r in vict], key=lambda r: rng.random()):
            if fit.pack(r, A[r] + [p]) is not None: A[r].append(p); break
    new = total(A); delta = new - cur
    if delta >= 0 or (temp > 0 and rng.random() < math.exp(delta / temp)):
        cur = new
        if cur > best:
            best = cur; bestA = {r: list(v) for r, v in A.items()}; save()
            print(f'{mid} it {it}: best {best / 1e6:.3f} m2 ({time.monotonic() - T0:.0f} s)', flush=True)
    else:
        for r, v in old.items(): A[r] = v
print(f'{mid}: done it {it} best {best / 1e6:.3f}', flush=True)
