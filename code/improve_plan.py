#!/usr/bin/env python3
"""Доводка готового плана раскроя локальным поиском (общий алгоритм, без привязки к конкретным ID).

Берёт проверенный solution.csv и по каждому материалу пытается увеличить закрытую площадь:
  1. вставка детали с NEW в остаток (крупные первыми), упаковка с перебором порядков деталей и эвристик;
  2. вытеснение 1–2 меньших деталей из остатка ради крупной детали с NEW и переселение вытесненных
     в другие остатки того же материала;
  3. совместная перепаковка пары остатков (их детали + деталь с NEW).
Изменение принимается только при росте закрытой площади. Итог проверяется официальным validate.py.
Правила раскроя (обрезь, зазор, поворот, дефект/премиум, калёное) — те же, что в engine.py и validate.py.

  python3 code/improve_plan.py --stock S --orders O --materials M --plan in/solution.csv --out out/solution.csv --budget 600
"""
import argparse, csv, itertools, os, random, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from engine import Data, Packer, Plan, _maxrects, TRIM, GAP
from choice import load_validator


class PlanMismatch(ValueError):
    """План не соответствует входным файлам (другой склад или другие заказы)."""


def plan_problems(d, assign):
    """Что в плане не сходится со входами: неизвестные остатки и детали, деталь дважды."""
    out, seen = [], set()
    for rid, ps in assign.items():
        if rid not in d.S:
            out.append(f'остатка {rid} нет на складе')
        for p in ps:
            if p not in d.P:
                out.append(f'детали {p} нет в заказах')
            elif p in seen:
                out.append(f'деталь {p} в плане дважды')
            seen.add(p)
    return out


def read_plan(d, path):
    """{remnant_id: [part_id, ...]} из solution.csv. Если план от других входов — PlanMismatch с понятным текстом."""
    assign = {}
    with open(path, encoding='utf-8-sig') as f:
        for r in csv.DictReader(f):
            rid = (r['remnant_id'] or '').strip()
            if not rid or rid.upper() == 'NEW':
                continue
            assign.setdefault(rid, []).append(r['part_id'].strip())
    bad = plan_problems(d, assign)
    if bad:
        raise PlanMismatch(f'План {path} не соответствует входным файлам (другой склад или заказы?): '
                           + '; '.join(bad[:5]) + (f' и ещё {len(bad) - 5}' if len(bad) > 5 else ''))
    return assign


def load_plan_or_exit(d, path):
    """Для скриптов командной строки: понятная ошибка и код 2 вместо KeyError."""
    try:
        return read_plan(d, path)
    except PlanMismatch as e:
        print(f'ОШИБКА: {e}', file=sys.stderr)
        raise SystemExit(2)


class Fit:
    """Упаковка с дополнительным перебором случайных порядков (поверх Packer из engine.py)."""

    def __init__(self, d, tries, seed):
        self.d, self.pk, self.tries, self.rng, self.cache = d, Packer(d), tries, random.Random(seed), {}

    def pack(self, rid, pids):
        key = (rid, frozenset(pids))
        if key in self.cache:
            return self.cache[key]
        res = self.pk.pack(rid, pids)
        d = self.d
        if res is None and pids and not d.tempered(d.S[rid]['material_id']) and len(pids) > 4:
            W, H = d.rdims(rid)
            BW, BH = W - 2 * TRIM + GAP, H - 2 * TRIM + GAP
            items = [(p, d.dims(p)[0] + GAP, d.dims(p)[1] + GAP) for p in pids]
            if sum(w * h for _, w, h in items) <= BW * BH:
                for _ in range(self.tries):
                    o = items[:]
                    self.rng.shuffle(o)
                    for heur in ('bssf', 'bl', 'baf'):
                        r = _maxrects(BW, BH, o, heur)
                        if r is not None:
                            res = {p: (x + TRIM, y + TRIM, rot) for p, (x, y, rot) in r.items()}
                            break
                    if res is not None:
                        break
        self.cache[key] = res
        return res


def improve_material(d, fit, mid, assign, deadline, log, lns=False):
    parts = [p for p in d.P if d.P[p]['material_id'] == mid]
    rems = [r for r in d.S if d.S[r]['material_id'] == mid]
    if not parts or not rems:
        return 0
    area = d.area
    comp = {p: [r for r in rems if d.compatible(p, r)] for p in parts}
    where = {p: r for r, ps in assign.items() for p in ps if d.P[p]['material_id'] == mid}
    gained = 0

    def free_parts():
        return sorted([p for p in parts if p not in where and comp[p]], key=lambda p: (-area(p), p))

    def try_insert(p, avoid=()):
        best = None
        for r in comp[p]:
            if r in avoid:
                continue
            cur = assign.get(r, [])
            if fit.pack(r, cur + [p]) is not None:
                left = d.rdims(r)[0] * d.rdims(r)[1] - sum(area(q) for q in cur)
                if best is None or left < best[0]:
                    best = (left, r)
        if best:
            assign.setdefault(best[1], []).append(p)
            where[p] = best[1]
            return True
        return False

    improved = True
    while improved and time.monotonic() < deadline:
        improved = False
        # 1. прямая вставка
        for p in free_parts():
            if time.monotonic() > deadline:
                break
            if try_insert(p):
                gained += area(p)
                improved = True
        # 2. вытеснение 1–2 меньших деталей
        for p in free_parts():
            if time.monotonic() > deadline:
                break
            done = False
            for r in comp[p]:
                cur = assign.get(r, [])
                for k in (1, 2):
                    for S in itertools.combinations([q for q in cur if area(q) < area(p)], k):
                        if sum(area(q) for q in S) >= area(p):
                            continue
                        rest = [q for q in cur if q not in S]
                        if fit.pack(r, rest + [p]) is None:
                            continue
                        # пробуем вытеснить и переселить
                        assign[r] = rest + [p]
                        where[p] = r
                        for q in S:
                            where.pop(q, None)
                        lost = 0
                        moved = []
                        for q in sorted(S, key=lambda q: -area(q)):
                            if try_insert(q, avoid=(r,)):
                                moved.append(q)
                            else:
                                lost += area(q)
                        gain = area(p) - lost
                        if gain > 0:
                            gained += gain
                            improved = done = True
                            break
                        # откат
                        for q in moved:
                            rr = where.pop(q)
                            assign[rr].remove(q)
                        assign[r] = cur
                        where.pop(p, None)
                        for q in S:
                            where[q] = r
                    if done:
                        break
                if done:
                    break
        # 3. совместная перепаковка пары остатков
        for p in free_parts():
            if time.monotonic() > deadline:
                break
            done = False
            for r1 in comp[p]:
                for r2 in rems:
                    if r2 == r1 or time.monotonic() > deadline:
                        continue
                    a1, a2 = assign.get(r1, []), assign.get(r2, [])
                    pool = a1 + a2 + [p]
                    base = sum(area(q) for q in a1 + a2)
                    W1 = d.rdims(r1)[0] * d.rdims(r1)[1] + d.rdims(r2)[0] * d.rdims(r2)[1]
                    if sum(area(q) for q in pool) > W1:
                        continue
                    for t in range(6):
                        order = sorted(pool, key=lambda q: -area(q)) if t == 0 else fit.rng.sample(pool, len(pool))
                        b1, b2 = [], []
                        for q in order:
                            if r1 in comp.get(q, []) and fit.pack(r1, b1 + [q]) is not None:
                                b1.append(q)
                            elif r2 in comp.get(q, []) and fit.pack(r2, b2 + [q]) is not None:
                                b2.append(q)
                        new = sum(area(q) for q in b1 + b2)
                        if new > base:
                            for q in a1 + a2:
                                where.pop(q, None)
                            assign[r1], assign[r2] = b1, b2
                            for q in b1:
                                where[q] = r1
                            for q in b2:
                                where[q] = r2
                            # выпавшие детали — попробовать вставить куда-то ещё
                            for q in sorted([q for q in pool if q not in where], key=lambda q: -area(q)):
                                if try_insert(q):
                                    new += area(q)
                            gained += new - base
                            improved = done = True
                            break
                    if done:
                        break
                if done:
                    break
    if lns:
        # 4. «разрушить и пересобрать» от текущего плана: очищаем 2–3 остатка (чаще — с большим свободным местом)
        # и заново вставляем все свободные детали со случайным шумом; принимаем, если площадь не уменьшилась
        rng = fit.rng
        cur_total = sum(area(p) for p in where)
        while time.monotonic() < deadline:
            def slack(r):
                W, H = d.rdims(r)
                return (W - 2 * TRIM) * (H - 2 * TRIM) - sum(area(q) for q in assign.get(r, []))
            ws = [max(1, slack(r)) for r in rems]
            k = rng.randint(2, 3)
            vict = set()
            while len(vict) < min(k, len(rems)):
                vict.add(rng.choices(rems, ws)[0])
            snap = {r: list(assign.get(r, [])) for r in vict}
            snap_where = dict(where)
            snap_assign = {r: list(v) for r, v in assign.items()}
            for r in vict:
                for q in assign.get(r, []):
                    where.pop(q, None)
                assign[r] = []
            free = [p for p in parts if p not in where and comp[p]]
            noise = rng.random() * 0.5
            free.sort(key=lambda p: -area(p) * (1 + noise * rng.random()))
            for p in free:
                try_insert(p)
            new_total = sum(area(p) for p in where)
            if new_total > cur_total:
                gained += new_total - cur_total
                cur_total = new_total
            elif new_total < cur_total:
                assign.clear()
                assign.update(snap_assign)
                where.clear()
                where.update(snap_where)
    if gained:
        log(f'  {mid}: +{gained / 1e6:.3f} м²')
    return gained


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--stock', required=True)
    ap.add_argument('--orders', required=True)
    ap.add_argument('--materials', required=True)
    ap.add_argument('--plan', required=True, help='исходный solution.csv (проверенный)')
    ap.add_argument('--out', required=True, help='куда записать улучшенный solution.csv')
    ap.add_argument('--budget', type=float, default=300)
    ap.add_argument('--tries', type=int, default=30, help='случайных порядков упаковки на остаток')
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--lns', action='store_true', help='после локальных ходов — «разрушить и пересобрать» до срока')
    ap.add_argument('--only', default='', help='материалы через запятую (по умолчанию все)')
    a = ap.parse_args(argv)
    t0 = time.monotonic()
    d = Data(a.stock, a.orders, a.materials)
    tot = sum(d.area(p) for p in d.P)
    assign = load_plan_or_exit(d, a.plan)
    before = sum(d.area(p) for ps in assign.values() for p in ps)
    fit = Fit(d, a.tries, a.seed)
    mats = sorted(d.mats, key=lambda m: -sum(d.area(p) for p in d.P if d.P[p]['material_id'] == m))
    if a.only:
        mats = [m for m in mats if m in a.only.split(',')]
    per = a.budget / max(1, len(mats))
    for i, mid in enumerate(mats):
        dl = min(t0 + a.budget, time.monotonic() + per)
        improve_material(d, fit, mid, assign, dl, print, lns=a.lns)
    place = {}
    for r, ps in assign.items():
        if ps:
            pl = fit.pack(r, ps)
            for p, (x, y, rot) in pl.items():
                place[p] = (r, x, y, rot)
    plan = Plan(d, {r: v for r, v in assign.items() if v}, place)
    rows = [dict(part_id=p, remnant_id=r, x_mm=str(x), y_mm=str(y), rot=str(rot)) for p, r, x, y, rot in plan.rows()]
    v = load_validator()
    _, _, ok, bad = v.check(d.stock, d.orders, rows, list(d.mats.values()))
    after = sum(d.area(q) for q in ok)
    print(f'покрытие {before / tot:.6f} → {after / tot:.6f}, ошибок validate.py {len(bad)}, {time.monotonic() - t0:.0f} с')
    if bad:
        print('ошибки — файл не записан:', bad[:5])
        return 1
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    plan.write_csv(a.out)
    return 0


if __name__ == '__main__':
    sys.exit(main())
