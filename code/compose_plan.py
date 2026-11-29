#!/usr/bin/env python3
"""Сборка лучшего плана из нескольких кандидатов: по каждому материалу берётся вариант с наибольшей закрытой
площадью (материалы независимы), итог проверяется validate.py, затем собирается полный комплект из пяти файлов:
solution.csv — этот план, sale_cards.csv — из этого же плана (export.sale_cards), answers/picks/verdicts — копия
из исходного комплекта тех же входов (от раскроя не зависят).

  python3 code/compose_plan.py --stock S --orders O --materials M --base base_dir \
      --plans run1/solution.csv run2/solution.csv --jsons best_*.json --out out_dir
"""
import argparse, csv, json, os, shutil, sys
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from engine import Data, Packer, Plan
from choice import load_validator
from export import sale_cards, load_buyers, write, CARD_COLS


def plan_assign(path):
    a = {}
    with open(path, encoding='utf-8-sig') as f:
        for r in csv.DictReader(f):
            rid = (r['remnant_id'] or '').strip()
            if rid and rid.upper() != 'NEW':
                a.setdefault(rid, []).append(r['part_id'])
    return a


def main(argv=None):
    ap = argparse.ArgumentParser()
    for k in ('stock', 'orders', 'materials', 'base', 'out'):
        ap.add_argument('--' + k, required=True)
    ap.add_argument('--plans', nargs='*', default=[])
    ap.add_argument('--jsons', nargs='*', default=[])
    ap.add_argument('--validator', default=None, help='официальный validate.py (по умолчанию data/open/validate.py)')
    ap.add_argument('--buyers', default=os.path.join(ROOT, 'buyers_top50.csv'))
    a = ap.parse_args(argv)
    d = Data(a.stock, a.orders, a.materials)
    pk = Packer(d)
    tot = sum(d.area(p) for p in d.P)
    cands = [(os.path.join(a.base, 'solution.csv'), plan_assign(os.path.join(a.base, 'solution.csv')))]
    cands += [(p, plan_assign(p)) for p in a.plans if os.path.exists(p)]
    for j in a.jsons:
        if os.path.exists(j):
            cands.append((j, json.load(open(j))['assign']))
    best = {}
    for mid in d.mats:
        for src, asg in cands:
            sub = {r: ps for r, ps in asg.items() if r in d.S and d.S[r]['material_id'] == mid}
            parts = [p for ps in sub.values() for p in ps]
            if len(parts) != len(set(parts)) or any(d.P[p]['material_id'] != mid or not d.compatible(p, r)
                                                    for r, ps in sub.items() for p in ps):
                continue
            if any(pk.pack(r, ps) is None for r, ps in sub.items()):
                continue
            ar = sum(d.area(p) for p in parts)
            if mid not in best or ar > best[mid][0]:
                best[mid] = (ar, sub, src)
    assign, place = {}, {}
    for mid, (ar, sub, src) in sorted(best.items()):
        print(f'  {mid:9s} {ar / 1e6:7.3f} м²  ← {os.path.basename(os.path.dirname(src)) or src}/{os.path.basename(src)}')
        for r, ps in sub.items():
            if ps:
                assign[r] = list(ps)
                for p, (x, y, rot) in pk.pack(r, ps).items():
                    place[p] = (r, x, y, rot)
    plan = Plan(d, assign, place)
    rows = [dict(part_id=p, remnant_id=r, x_mm=str(x), y_mm=str(y), rot=str(rot)) for p, r, x, y, rot in plan.rows()]
    v = load_validator(a.validator)
    _, _, ok, bad = v.check(d.stock, d.orders, rows, list(d.mats.values()))
    cov = sum(d.area(q) for q in ok) / tot
    print(f'покрытие {cov:.6f}, ошибок validate.py {len(bad)}')
    if bad:
        print('ошибки — комплект не записан:', bad[:5])
        return 1
    os.makedirs(a.out, exist_ok=True)
    plan.write_csv(os.path.join(a.out, 'solution.csv'))
    cards = sale_cards(d, set(plan.assign), set(), load_buyers(a.buyers))
    write(os.path.join(a.out, 'sale_cards.csv'), CARD_COLS, cards)
    for f in ('answers.csv', 'picks.csv', 'verdicts.csv'):
        shutil.copy(os.path.join(a.base, f), os.path.join(a.out, f))
    print(f'комплект записан в {a.out}: карточек {len(cards)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
