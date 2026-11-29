#!/usr/bin/env python3
"""Движок раскроя KSM: подбор остатков под детали + принудительная фиксация детали за остатком.

Правила (раздел 3 ТЗ, совпадают с validate.py):
  * материал детали == материал остатка;
  * обрезь 5 мм от края, зазор 3 мм между деталями, поворот на 90° разрешён;
  * калёное стекло (закалённое=1) не режется: размеры совпадают ±2 мм, одна деталь на остаток;
  * премиум-деталь нельзя класть в остаток с дефектом.

Только стандартная библиотека Python 3.
"""
import csv, random, time, itertools, os

TRIM, GAP, TOL = 5, 3, 2


# ---------------------------------------------------------------- данные
def rd(path):
    with open(path, encoding='utf-8-sig') as f:  # BOM (файл сохранён в Excel) не ломает заголовок
        return list(csv.DictReader(f))


class Data:
    def __init__(self, stock_path, orders_path, materials_path):
        self.stock = rd(stock_path)
        self.orders = rd(orders_path)
        self.mats = {m['material_id']: m for m in rd(materials_path)}
        self.S = {s['remnant_id']: s for s in self.stock}
        self.P = {o['part_id']: o for o in self.orders}
        self.order_of = {o['part_id']: o['order_id'] for o in self.orders}

    def dims(self, pid):
        p = self.P[pid]
        return int(p['длина_мм']), int(p['ширина_мм'])

    def rdims(self, rid):
        s = self.S[rid]
        return int(s['длина_мм']), int(s['ширина_мм'])

    def area(self, pid):
        w, h = self.dims(pid)
        return w * h

    def price(self, mid):
        return int(self.mats[mid]['цена_нового_стекла_тг_за_м2'])

    def tempered(self, mid):
        return self.mats[mid]['закалённое'] == '1'

    def compatible(self, pid, rid, excluded=()):
        """Может ли деталь в принципе лечь в остаток (без учёта других деталей)."""
        if rid in excluded:
            return False
        p, s = self.P[pid], self.S[rid]
        if p['material_id'] != s['material_id']:
            return False
        if p['премиум'] == '1' and s['дефект'] == '1':
            return False
        pw, ph = self.dims(pid)
        W, H = self.rdims(rid)
        if self.tempered(p['material_id']):
            return (abs(pw - W) <= TOL and abs(ph - H) <= TOL) or (abs(pw - H) <= TOL and abs(ph - W) <= TOL)
        uw, uh = W - 2 * TRIM, H - 2 * TRIM
        return (pw <= uw and ph <= uh) or (ph <= uw and pw <= uh)


# ---------------------------------------------------------------- упаковка в один остаток
def _maxrects(W, H, items, heur):
    """items: [(pid, w, h)] в «раздутых» размерах (+GAP). Возвращает {pid:(x,y,rot)} или None."""
    free = [(0, 0, W, H)]
    out = {}
    for pid, w, h in items:
        best = None
        for (fx, fy, fw, fh) in free:
            for rot, (iw, ih) in ((0, (w, h)), (1, (h, w))):
                if iw <= fw and ih <= fh:
                    if heur == 'bssf':
                        k = (min(fw - iw, fh - ih), max(fw - iw, fh - ih))
                    elif heur == 'baf':
                        k = (fw * fh - iw * ih, min(fw - iw, fh - ih))
                    else:  # bottom-left
                        k = (fy + ih, fx)
                    if best is None or k < best[0]:
                        best = (k, fx, fy, iw, ih, rot)
        if best is None:
            return None
        _, x, y, iw, ih, rot = best
        out[pid] = (x, y, rot)
        nf = []
        for (fx, fy, fw, fh) in free:
            if x >= fx + fw or x + iw <= fx or y >= fy + fh or y + ih <= fy:
                nf.append((fx, fy, fw, fh))
                continue
            if x > fx: nf.append((fx, fy, x - fx, fh))
            if x + iw < fx + fw: nf.append((x + iw, fy, fx + fw - x - iw, fh))
            if y > fy: nf.append((fx, fy, fw, y - fy))
            if y + ih < fy + fh: nf.append((fx, y + ih, fw, fy + fh - y - ih))
        # удалить вложенные
        nf.sort(key=lambda r: -r[2] * r[3])
        pr = []
        for r in nf:
            if not any(r[0] >= q[0] and r[1] >= q[1] and r[0] + r[2] <= q[0] + q[2] and r[1] + r[3] <= q[1] + q[3] for q in pr):
                pr.append(r)
        free = pr
    return out


class Packer:
    """Проверка «помещается ли набор деталей в остаток» с кэшем."""

    def __init__(self, data):
        self.d = data
        self.cache = {}
        self.calls = 0

    def pack(self, rid, pids):
        key = (rid, frozenset(pids))
        if key in self.cache:
            return self.cache[key]
        self.calls += 1
        res = self._pack(rid, list(pids))
        self.cache[key] = res
        return res

    def _pack(self, rid, pids):
        d = self.d
        W, H = d.rdims(rid)
        mid = d.S[rid]['material_id']
        if d.tempered(mid):
            if len(pids) == 1 and d.compatible(pids[0], rid):
                return {pids[0]: (0, 0, 0)}
            return None if pids else {}
        if not pids:
            return {}
        BW, BH = W - 2 * TRIM + GAP, H - 2 * TRIM + GAP
        items = [(p, d.dims(p)[0] + GAP, d.dims(p)[1] + GAP) for p in pids]
        if sum(w * h for _, w, h in items) > BW * BH:
            return None
        for _, w, h in items:
            if not ((w <= BW and h <= BH) or (h <= BW and w <= BH)):
                return None
        orders = [
            sorted(items, key=lambda t: (-t[1] * t[2], t[0])),
            sorted(items, key=lambda t: (-max(t[1], t[2]), t[0])),
            sorted(items, key=lambda t: (-min(t[1], t[2]), t[0])),
            sorted(items, key=lambda t: (-(t[1] + t[2]), t[0])),
        ]
        if len(items) <= 4:
            orders += [list(p) for p in itertools.permutations(sorted(items))]
        for heur in ('bssf', 'bl', 'baf'):
            for o in orders:
                r = _maxrects(BW, BH, o, heur)
                if r is not None:
                    return {p: (x + TRIM, y + TRIM, rot) for p, (x, y, rot) in r.items()}
        return None


# ---------------------------------------------------------------- оптимизация
class Plan:
    """assign: {rid: [pid,...]} ; place: {pid: (rid,x,y,rot)}"""

    def __init__(self, data, assign, place, meta=None):
        self.d, self.assign, self.place = data, assign, place
        self.meta = meta or {}

    def covered_area(self):
        return sum(self.d.area(p) for p in self.place)

    def money(self):
        return sum(self.d.area(p) / 1e6 * self.d.price(self.d.P[p]['material_id']) for p in self.place)

    def rows(self):
        out = []
        for o in self.d.orders:
            pid = o['part_id']
            if pid in self.place:
                rid, x, y, rot = self.place[pid]
                if self.d.tempered(o['material_id']):
                    out.append((pid, rid, '', '', ''))
                else:
                    out.append((pid, rid, x, y, rot))
            else:
                out.append((pid, 'NEW', '', '', ''))
        return out

    def write_csv(self, path):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, 'w', encoding='utf8', newline='') as f:
            w = csv.writer(f)
            w.writerow(['part_id', 'remnant_id', 'x_mm', 'y_mm', 'rot'])
            w.writerows(self.rows())


class Timeout(Exception):
    pass


def _match_tempered(d, parts, rems, pinned):
    """Макс. площадь паросочетания деталь↔остаток (жадно по площади + увеличивающие пути — оптимально
    для весов на стороне деталей, т.к. это трансверсальный матроид)."""
    assign = {r: [p] for p, r in pinned.items()}
    used_r = set(pinned.values())
    free_r = [r for r in rems if r not in used_r]
    cand = {p: [r for r in free_r if d.compatible(p, r)] for p in parts if p not in pinned}
    match_r = {}

    def aug(p, seen):
        for r in cand[p]:
            if r in seen:
                continue
            seen.add(r)
            if r not in match_r or aug(match_r[r], seen):
                match_r[r] = p
                return True
        return False

    for p in sorted(cand, key=lambda p: (-d.area(p), p)):
        aug(p, set())
    for r, p in match_r.items():
        assign[r] = [p]
    place = {}
    for r, ps in assign.items():
        place[ps[0]] = (r, 0, 0, 0)
    return assign, place


def _optimize_material(d, pk, mid, pinned, iters, rng, deadline, excluded, parts_subset=None, rems_subset=None, anytime=False):
    parts = [p for p in d.P if d.P[p]['material_id'] == mid and (parts_subset is None or p in parts_subset or p in pinned)]
    rems = [r for r in d.S if d.S[r]['material_id'] == mid and r not in excluded and (rems_subset is None or r in rems_subset)]
    if d.tempered(mid):
        return _match_tempered(d, parts, rems, pinned)
    rems_set = set(rems)
    comp = {p: [r for r in rems if d.compatible(p, r, excluded)] for p in parts}
    assert all(r in rems_set for r in pinned.values()), 'закреплённый остаток вне набора'
    assign = {r: [] for r in rems}
    for p, r in pinned.items():
        assign[r].append(p)
    pinned_set = set(pinned)
    area = d.area
    rarea = {r: (d.rdims(r)[0] - 2 * TRIM) * (d.rdims(r)[1] - 2 * TRIM) for r in rems}

    def used(r):
        return sum(area(p) for p in assign[r])

    def insert(p, noise=0.0):
        best = None
        for r in comp[p]:
            left = rarea[r] - used(r) - area(p)
            if left < 0:
                continue
            k = left * (1 + noise * rng.random()) if noise else left
            if best is not None and k >= best[0]:
                continue
            if pk.pack(r, assign[r] + [p]) is not None:
                best = (k, r)
        if best:
            assign[best[1]].append(p)
            return True
        return False

    def total():
        return sum(used(r) for r in rems)

    pool = sorted([p for p in parts if p not in pinned_set], key=lambda p: (-area(p), p))
    for p in pool:
        insert(p)
    best_val, best_assign = total(), {r: list(v) for r, v in assign.items()}
    cur_val = best_val
    if not rems:  # остатков этого материала на складе нет: все его детали — на новый лист, улучшать нечего
        iters = 0
    for it in range(iters):
        if time.monotonic() > deadline:
            if anytime:  # вернуть лучший найденный план: он полный и допустимый
                break
            raise Timeout()
        snapshot = {r: list(v) for r, v in assign.items()}
        usedr = [r for r in rems if assign[r]]
        k = rng.randint(1, 3)
        victims = set(rng.sample(usedr, min(k, len(usedr))))
        victims.add(rng.choice(rems))
        for r in victims:
            assign[r] = [p for p in assign[r] if p in pinned_set]
        placed = {p for v in assign.values() for p in v}
        free = [p for p in parts if p not in placed]
        rng.shuffle(free)
        mode = rng.random()
        if mode < 0.6:
            free.sort(key=lambda p: -area(p) * (0.7 + 0.6 * rng.random()))
        for p in free:
            insert(p, noise=0.3 if mode > 0.8 else 0.0)
        val = total()
        if val >= cur_val:
            cur_val = val
            if val > best_val:
                best_val, best_assign = val, {r: list(v) for r, v in assign.items()}
        else:
            assign = snapshot
    place = {}
    for r, ps in best_assign.items():
        if ps:
            pl = pk.pack(r, ps)
            for p, (x, y, rot) in pl.items():
                place[p] = (r, x, y, rot)
    return {r: v for r, v in best_assign.items() if v}, place


def solve(d, pinned=None, iters=400, seed=1, time_limit=120.0, excluded=(), packer=None, deadline=None, anytime=False):
    """pinned: {pid: rid} — принудительно зафиксированные детали. excluded: остатки, которые нельзя трогать
    (зарезервированы под другие заказы). Бросает Timeout, если не уложились в time_limit;
    с anytime=True вместо этого возвращает лучший план, найденный к сроку (deadline — по time.monotonic())."""
    pinned = dict(pinned or {})
    excluded = set(excluded)
    pk = packer or Packer(d)
    for p, r in pinned.items():
        if r in excluded or not d.compatible(p, r):
            raise ValueError(f'деталь {p} не помещается в остаток {r} по правилам раскроя')
    # несколько закреплённых деталей в одном остатке
    byr = {}
    for p, r in pinned.items():
        byr.setdefault(r, []).append(p)
    for r, ps in byr.items():
        if pk.pack(r, ps) is None:
            raise ValueError(f'закреплённые детали {ps} не помещаются вместе в {r}')
    deadline = deadline if deadline is not None else time.monotonic() + time_limit
    assign, place = {}, {}
    for mid in sorted(d.mats):
        rng = random.Random(f'{seed}-{mid}')
        pm = {p: r for p, r in pinned.items() if d.P[p]['material_id'] == mid}
        a, pl = _optimize_material(d, pk, mid, pm, iters, rng, deadline, excluded, anytime=anytime)
        assign.update(a)
        place.update(pl)
    return Plan(d, assign, place, {'seed': seed, 'iters': iters, 'pinned': pinned})


def solve_material(d, mid, pinned=None, iters=400, seed=1, time_limit=60.0, excluded=(), packer=None,
                   parts_subset=None, rems_subset=None, deadline=None, anytime=False):
    """Тот же оптимизатор, но только для одного материала (материалы независимы).
    parts_subset / rems_subset ограничивают задачу частью деталей и остатков (для локальной перестройки)."""
    pk = packer or Packer(d)
    rng = random.Random(f'{seed}-{mid}')
    dl = deadline if deadline is not None else time.monotonic() + time_limit
    return _optimize_material(d, pk, mid, dict(pinned or {}), iters, rng, dl, set(excluded),
                              parts_subset, rems_subset, anytime=anytime)


if __name__ == '__main__':
    import sys
    base = sys.argv[1] if len(sys.argv) > 1 else '.'
    d = Data(f'{base}/stock_open.csv', f'{base}/orders_open.csv', f'{base}/materials.csv')
    t = time.time()
    pl = solve(d, iters=int(sys.argv[2]) if len(sys.argv) > 2 else 400)
    tot = sum(d.area(p) for p in d.P)
    print(f'coverage={pl.covered_area() / tot:.4f} placed={len(pl.place)} time={time.time() - t:.1f}s')
    pl.write_csv(sys.argv[3] if len(sys.argv) > 3 else 'solution.csv')
