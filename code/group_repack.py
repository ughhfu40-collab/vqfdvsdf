#!/usr/bin/env python3
"""Совместная перепаковка большой группы остатков (6–10) одного материала оптимизатором engine.solve_material
(parts_subset/rems_subset), остальной план заморожен. Группа: остатки, куда помещаются крупнейшие NEW-детали,
плюс остатки с наибольшим свободным местом. Принимается при росте площади группы."""
import argparse, os, sys, time, random
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from engine import Data, Packer, Plan, solve_material, TRIM
from improve_plan import load_plan_or_exit
from choice import load_validator
ap = argparse.ArgumentParser()
for k in ('stock', 'orders', 'materials', 'plan', 'out', 'material'): ap.add_argument('--' + k, required=True)
ap.add_argument('--budget', type=float, default=120); ap.add_argument('--seed', type=int, default=1); ap.add_argument('--k', type=int, default=8)
ap.add_argument('--validator', default=None)
a = ap.parse_args(); t0 = time.monotonic(); dl = t0 + a.budget
d = Data(a.stock, a.orders, a.materials); pk = Packer(d); rng = random.Random(a.seed)
assign = load_plan_or_exit(d, a.plan); tot = sum(d.area(p) for p in d.P); before = sum(d.area(p) for v in assign.values() for p in v)
mid = a.material; rems = [r for r in d.S if d.S[r]['material_id'] == mid]
it = 0
while time.monotonic() < dl - 5:
    it += 1
    placed = {p for v in assign.values() for p in v}
    free = sorted([p for p in d.P if d.P[p]['material_id'] == mid and p not in placed and any(d.compatible(p, r) for r in rems)], key=lambda p: -d.area(p))
    if not free: break
    big = free[rng.randint(0, min(3, len(free) - 1))]
    hot = [r for r in rems if d.compatible(big, r)]
    slack = lambda r: (d.rdims(r)[0] - 2 * TRIM) * (d.rdims(r)[1] - 2 * TRIM) - sum(d.area(q) for q in assign.get(r, []))
    group = set(rng.sample(hot, min(len(hot), a.k // 2)))
    for r in sorted(rems, key=lambda r: -slack(r)):
        if len(group) >= a.k: break
        if rng.random() < 0.7: group.add(r)
    cur = [p for r in group for p in assign.get(r, [])]
    sub = cur + [p for p in free if any(d.compatible(p, r) for r in group)]
    old = sum(d.area(p) for p in cur)
    try:
        asg, pl = solve_material(d, mid, iters=3000, seed=rng.randint(1, 10**6), parts_subset=sub, rems_subset=list(group), deadline=min(dl - 3, time.monotonic() + 15), anytime=True)
    except Exception as e:
        continue
    new = sum(d.area(p) for p in pl)
    if new > old:
        for r in group: assign[r] = list(asg.get(r, []))
        print(f'{mid} iter {it}: +{(new - old) / 1e6:.3f} m2', flush=True)
place = {}
for r, ps in assign.items():
    if ps:
        for p, (x, y, rot) in pk.pack(r, ps).items(): place[p] = (r, x, y, rot)
plan = Plan(d, {r: v for r, v in assign.items() if v}, place)
rows = [dict(part_id=p, remnant_id=r, x_mm=str(x), y_mm=str(y), rot=str(rot)) for p, r, x, y, rot in plan.rows()]
_, _, ok, bad = load_validator(a.validator).check(d.stock, d.orders, rows, list(d.mats.values()))
after = sum(d.area(q) for q in ok)
print(f'{mid}: {before / tot:.6f} -> {after / tot:.6f} bad {len(bad)} iters {it}', flush=True)
if not bad and after > before: plan.write_csv(a.out)
