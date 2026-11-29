#!/usr/bin/env python3
"""Ограниченный beam search по группам остатков одного материала (запасной метод без CP-SAT).

Для группы из 2–3 остатков с наибольшим свободным местом снимает их детали и вместе со всеми свободными
деталями материала заново распределяет: детали по убыванию площади, каждая — в один из остатков группы или
пропуск; упаковка проверяется Packer (правила engine/validate). Хранится beam лучших частичных решений.
Принимается, если площадь группы выросла. Остальной план заморожен.

  python3 code/beam_groups.py --stock S --orders O --materials M --plan in.csv --out out.csv --only clear-4,clear-6,grey-8 --budget 300
"""
import argparse, itertools, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from engine import Data, Packer, Plan, TRIM
from improve_plan import load_plan_or_exit
from choice import load_validator


def beam(d, pk, group, pool, width):
    states = [(0, tuple([] for _ in group))]
    for p in sorted(pool, key=lambda q: -d.area(q)):
        nxt = []
        for val, bins in states:
            nxt.append((val, bins))  # пропустить
            for i, r in enumerate(group):
                if d.compatible(p, r) and pk.pack(r, bins[i] + [p]) is not None:
                    nb = tuple(b + [p] if j == i else b for j, b in enumerate(bins))
                    nxt.append((val + d.area(p), nb))
        nxt.sort(key=lambda s: -s[0])
        seen, states = set(), []
        for s in nxt:
            k = tuple(frozenset(b) for b in s[1])
            if k not in seen:
                seen.add(k)
                states.append(s)
            if len(states) >= width:
                break
    return states[0]


def main():
    ap = argparse.ArgumentParser()
    for k in ('stock', 'orders', 'materials', 'plan', 'out'):
        ap.add_argument('--' + k, required=True)
    ap.add_argument('--only', default='')
    ap.add_argument('--budget', type=float, default=300)
    ap.add_argument('--width', type=int, default=60)
    ap.add_argument('--validator', default=None)
    a = ap.parse_args()
    t0 = time.monotonic()
    d = Data(a.stock, a.orders, a.materials)
    pk = Packer(d)
    assign = load_plan_or_exit(d, a.plan)
    tot = sum(d.area(p) for p in d.P)
    before = sum(d.area(p) for ps in assign.values() for p in ps)
    mats = a.only.split(',') if a.only else sorted(d.mats)
    per = a.budget / len(mats)
    for mid in mats:
        dl = time.monotonic() + per
        rems = [r for r in d.S if d.S[r]['material_id'] == mid]
        if d.tempered(mid) or len(rems) < 2:
            continue
        slack = lambda r: (d.rdims(r)[0] - 2 * TRIM) * (d.rdims(r)[1] - 2 * TRIM) - sum(d.area(q) for q in assign.get(r, []))
        placed0 = {p for ps in assign.values() for p in ps}
        free0 = [p for p in d.P if d.P[p]['material_id'] == mid and p not in placed0]
        rec = {r: sum(d.area(p) for p in free0 if d.compatible(p, r)) for r in rems}
        hot = sorted([r for r in rems if rec[r] > 0], key=lambda r: -rec[r])[:8]   # где можно вернуть площадь
        roomy = sorted(rems, key=lambda r: -slack(r))[:8]                           # куда переселить детали
        groups = [(h, r2) for h in hot for r2 in roomy if r2 != h] + [(h, r2, r3) for h in hot[:4] for r2, r3 in itertools.combinations(roomy[:6], 2) if h not in (r2, r3)]
        gain = 0
        for k in (0,):
            for group in groups:
                if time.monotonic() > dl:
                    break
                placed = {p for ps in assign.values() for p in ps}
                free = [p for p in d.P if d.P[p]['material_id'] == mid and p not in placed and any(d.compatible(p, r) for r in group)]
                cur = [p for r in group for p in assign.get(r, [])]
                old = sum(d.area(p) for p in cur)
                val, bins = beam(d, pk, list(group), cur + free, a.width)
                if val > old:
                    for r, b in zip(group, bins):
                        assign[r] = list(b)
                    gain += val - old
        if gain:
            print(f'  {mid}: +{gain / 1e6:.3f} м²', flush=True)
    place = {}
    for r, ps in assign.items():
        if ps:
            for p, (x, y, rot) in pk.pack(r, ps).items():
                place[p] = (r, x, y, rot)
    plan = Plan(d, {r: v for r, v in assign.items() if v}, place)
    rows = [dict(part_id=p, remnant_id=r, x_mm=str(x), y_mm=str(y), rot=str(rot)) for p, r, x, y, rot in plan.rows()]
    _, _, ok, bad = load_validator(a.validator).check(d.stock, d.orders, rows, list(d.mats.values()))
    after = sum(d.area(q) for q in ok)
    print(f'покрытие {before / tot:.6f} → {after / tot:.6f}, ошибок {len(bad)}, {time.monotonic() - t0:.0f} с')
    if not bad:
        plan.write_csv(a.out)


if __name__ == '__main__':
    main()
