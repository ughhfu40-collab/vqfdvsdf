#!/usr/bin/env python3
"""Выбор раскладок по остаткам (column generation без внешнего солвера). Для каждого остатка материала
генерируются альтернативные допустимые раскладки (затравка — крупная деталь, в т.ч. уже стоящая в другом
остатке, дальше жадное заполнение в случайном порядке, упаковка — Packer/Fit по правилам validate.py).
Ход: поставить остатку альтернативную раскладку, у остальных остатков убрать конфликтующие детали
(подмножество допустимой упаковки остаётся допустимым), вытесненные/освободившиеся детали вставить куда
поместятся; принять при росте суммарной площади материала. Лучший план пишется сразу."""
import argparse, os, random, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from engine import Data, Plan
from improve_plan import load_plan_or_exit, Fit
ap = argparse.ArgumentParser()
for k in ('stock', 'orders', 'materials', 'plan', 'out', 'material'): ap.add_argument('--' + k, required=True)
ap.add_argument('--budget', type=float, default=600); ap.add_argument('--seed', type=int, default=1)
a = ap.parse_args(); T0 = time.monotonic(); dl = T0 + a.budget
d = Data(a.stock, a.orders, a.materials); fit = Fit(d, 25, a.seed); rng = fit.rng; mid = a.material
assign = load_plan_or_exit(d, a.plan); area = d.area
rems = [r for r in d.S if d.S[r]['material_id'] == mid]; parts = [p for p in d.P if d.P[p]['material_id'] == mid]
comp = {p: [r for r in rems if d.compatible(p, r)] for p in parts}
cr = {r: [p for p in parts if d.compatible(p, r)] for r in rems}
A = {r: list(assign.get(r, [])) for r in rems}
where = {p: r for r in rems for p in A[r]}
def tot(): return sum(area(p) for p in where)
best = tot()
def save():
    place = {}
    full = {r: v for r, v in assign.items() if r not in A}; full.update({r: v for r, v in A.items() if v})
    for r, ps in full.items():
        for p, (x, y, rot) in fit.pack(r, ps).items(): place[p] = (r, x, y, rot)
    Plan(d, {r: v for r, v in full.items() if v}, place).write_csv(a.out + '.tmp'); os.replace(a.out + '.tmp', a.out)
def gen_layout(r, seed_part):
    L = [seed_part]
    others = [p for p in cr[r] if p != seed_part]
    others.sort(key=lambda p: -area(p) * (0.5 + rng.random()))
    for p in others:
        if fit.pack(r, L + [p]) is not None: L.append(p)
    return L
def insert(p, avoid):
    for r in sorted(comp[p], key=lambda r: rng.random()):
        if r in avoid: continue
        if fit.pack(r, A[r] + [p]) is not None:
            A[r].append(p); where[p] = r; return True
    return False
big = sorted([p for p in parts if comp[p]], key=lambda p: -area(p))
it = 0
if not big:  # у материала нет остатков или ни одна деталь никуда не помещается — раскладок нет
    print(f'{mid}: нечего улучшать — остатков {len(rems)}, деталей, которые куда-то помещаются, нет', flush=True)
    dl = T0
while time.monotonic() < dl:
    it += 1
    free = [p for p in big if p not in where]
    # затравка: крупная свободная деталь (чаще) или любая крупная
    sp = (free[min(len(free) - 1, int(rng.random() ** 2 * len(free)))] if free and rng.random() < 0.8 else big[int(rng.random() ** 2 * len(big))])
    r = rng.choice(comp[sp])
    L = gen_layout(r, sp)
    if fit.pack(r, L) is None: continue
    snapA = {q: list(v) for q, v in A.items()}; snapW = dict(where); before = tot()
    for p in A[r]: where.pop(p, None)
    for p in L:
        if p in where and where[p] != r:
            A[where[p]].remove(p)
        where[p] = r
    A[r] = list(L)
    displaced = [p for p in snapA[r] if p not in where]
    freed = sorted([p for p in parts if p not in where and comp[p]], key=lambda p: -area(p))
    for p in freed: insert(p, ())
    after = tot()
    if after > before:
        if after > best:
            best = after; save()
            print(f'{mid} it {it}: {best / 1e6:.3f} m2 ({time.monotonic() - T0:.0f} s)', flush=True)
    elif after < before or rng.random() < 0.5:
        A.clear(); A.update(snapA); where.clear(); where.update(snapW)
print(f'{mid}: done it {it} best {best / 1e6:.3f}', flush=True)
