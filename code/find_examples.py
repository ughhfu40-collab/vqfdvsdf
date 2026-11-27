#!/usr/bin/env python3
"""Поиск примеров (запуск: python3 code/find_examples.py data/open 1500) «Цены выбора» на открытых данных.

Кандидат: деталь X, у которой РОВНО ОДИН совместимый остаток A; деталь P того же материала, которая помещается
в A и хотя бы в один другой остаток B, но P и X ВМЕСТЕ в A не помещаются (точная проверка для двух прямоугольников:
два непересекающихся прямоугольника разделены либо по x, либо по y). Тогда в плане «P → A» деталь X гарантированно NEW.
Затем строятся два полных плана (P→A и P→B) одним и тем же оптимизатором и сравниваются.
"""
import sys, itertools, json, os
from engine import Data, Packer, solve_material, TRIM, GAP


def two_fit(d, rid, p, x):
    W, H = d.rdims(rid)
    uw, uh = W - 2 * TRIM, H - 2 * TRIM
    a, b = d.dims(p), d.dims(x)
    for (w1, h1) in (a, a[::-1]):
        for (w2, h2) in (b, b[::-1]):
            if w1 + GAP + w2 <= uw and max(h1, h2) <= uh:
                return True
            if h1 + GAP + h2 <= uh and max(w1, w2) <= uw:
                return True
    return False


MAXC = 3


def main(base, iters=1500):
    d = Data(f'{base}/stock_open.csv', f'{base}/orders_open.csv', f'{base}/materials.csv')
    pk = Packer(d)
    comp = {p: [r for r in d.S if d.compatible(p, r)] for p in d.P}
    found = []
    for x, cx in comp.items():
        if len(cx) != 1:
            continue
        A = cx[0]
        for p in d.P:
            if p == x or d.P[p]['material_id'] != d.P[x]['material_id'] or A not in comp[p] or not (2 <= len(comp[p]) <= MAXC):
                continue
            if d.tempered(d.P[p]['material_id']):
                proven = True  # в калёный остаток одна деталь
            else:
                proven = not two_fit(d, A, p, x)
            if not proven:
                continue
            for B in comp[p]:
                if B == A:
                    continue
                mid = d.P[p]['material_id']
                aA, plA = solve_material(d, mid, {p: A}, iters=iters, packer=pk)
                aB, plB = solve_material(d, mid, {p: B}, iters=iters, packer=pk)
                sA = sum(d.area(q) for q in plA)
                sB = sum(d.area(q) for q in plB)
                moved_in = sorted(set(plB) - set(plA))   # NEW в A-плане → склад в B-плане
                moved_out = sorted(set(plA) - set(plB))
                found.append(dict(p=p, x=x, A=A, B=B, mid=mid, dA=sA, dB=sB, gain=sB - sA,
                                  money=(sB - sA) / 1e6 * d.price(mid),
                                  to_stock=moved_in, to_new=moved_out, nA=len(comp[p])))
    found.sort(key=lambda f: (-(f['gain'] > 0), len(f['to_stock']) + len(f['to_new']), -f['money']))
    for f in found[:40]:
        print(json.dumps(f, ensure_ascii=False))
    os.makedirs(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'out'), exist_ok=True)
    json.dump(found, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'out', 'examples_found.json'), 'w'), ensure_ascii=False, indent=1)
    print('total candidates', len(found))


if __name__ == '__main__':
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1500)
