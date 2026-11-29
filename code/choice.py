"""«Цена выбора»: что будет с очередью, если деталь P взять из остатка A или из остатка B.

Оба плана строятся на одинаковых заказах и складе: материал детали P переоптимизируется одним и тем же
оптимизатором (одинаковые seed, число итераций, правила), остальные материалы берутся из одного базового плана
без изменений (материалы между собой не зависят). Оба полных plan CSV проверяются официальным validate.py.
"""
import importlib.util, os, time
from engine import Plan, Packer, solve_material, Timeout, TRIM, GAP
from pricing import material_cost

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def load_validator(path=None):
    path = path or os.path.join(ROOT, 'data/open/validate.py')
    spec = importlib.util.spec_from_file_location('ksm_validate', path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def validate_plan(d, plan, csv_path, validator):
    plan.write_csv(csv_path)
    sol = validator.rd(csv_path)
    P, M, ok, bad = validator.check(d.stock, d.orders, sol, list(d.mats.values()))
    missing = len(set(P) - {r['part_id'].strip() for r in sol})
    tot = sum(d.area(p) for p in d.P)
    cov = sum(d.area(p) for p in ok)
    money = sum(d.area(p) / 1e6 * d.price(d.P[p]['material_id']) for p in ok)
    return dict(errors=len(bad), error_list=bad[:10], missing=missing, coverage=cov / tot, covered_m2=cov / 1e6,
                money=round(money), csv=os.path.relpath(csv_path, ROOT))


def two_fit(d, rid, p, x):
    """Точная проверка: помещаются ли ДВЕ детали вместе в остаток (разделение по x или по y)."""
    W, H = d.rdims(rid)
    uw, uh = W - 2 * TRIM, H - 2 * TRIM
    a, b = d.dims(p), d.dims(x)
    for (w1, h1) in (a, a[::-1]):
        for (w2, h2) in (b, b[::-1]):
            if (w1 + GAP + w2 <= uw and max(h1, h2) <= uh) or (h1 + GAP + h2 <= uh and max(w1, w2) <= uw):
                return True
    return False


def _with_material(d, base, mid, assign_m, place_m, meta):
    assign = {r: v for r, v in base.assign.items() if d.S[r]['material_id'] != mid}
    place = {p: v for p, v in base.place.items() if d.P[p]['material_id'] != mid}
    assign.update(assign_m)
    place.update(place_m)
    return Plan(d, assign, place, meta)


def _local_variant(d, pk, src, dst, mid, pid, target, pinned, excluded, seed, max_extra=2, budget_s=20.0):
    """Ищет план, равный src везде, кроме небольшого набора остатков K ∋ target, с P в target
    и площадью материала не меньше, чем у dst. Возвращает Plan или None."""
    import itertools
    goal = sum(d.area(p) for p in dst.place if d.P[p]['material_id'] == mid)
    rems = [r for r in d.S if d.S[r]['material_id'] == mid and r not in excluded]
    src_r = src.place.get(pid, (None,))[0]
    base_K = [r for r in (target, src_r) if r]
    others = [r for r in rems if r not in base_K]
    # сначала остатки, где в dst что-то лежит иначе, чем в src
    diff = lambda r: set(src.assign.get(r, [])) != set(dst.assign.get(r, []))
    others.sort(key=lambda r: (not diff(r), r))
    t0 = time.time()
    for k in range(0, max_extra + 1):
        for extra in itertools.combinations(others, k):
            if time.time() - t0 > budget_s:
                return None
            K = set(base_K) | set(extra)
            fixed = {p for p, v in src.place.items() if d.P[p]['material_id'] == mid and v[0] not in K}
            pool = {p for p in d.P if d.P[p]['material_id'] == mid and p not in fixed}
            pin = {p: r for p, r in pinned.items() if r in K}
            pin[pid] = target
            try:
                a, pl = solve_material(d, mid, pin, iters=300, seed=seed, time_limit=budget_s, excluded=excluded,
                                       packer=pk, parts_subset=pool, rems_subset=K)
            except Timeout:
                return None
            area = sum(d.area(p) for p in fixed) + sum(d.area(p) for p in pl)
            if area >= goal:
                assign = {r: v for r, v in src.assign.items() if r not in K}
                place = {p: v for p, v in src.place.items() if not (d.P[p]['material_id'] == mid and v[0] in K)}
                assign.update(a)
                place.update(pl)
                return Plan(d, assign, place, {'local_K': sorted(K)})
    return None


class _Deadline:
    """Срок решателя с отменой: решатель проверяет «time.monotonic() > deadline»; объект «истекает» по времени или
    когда менеджер ушёл к другому заказу (cancel). Сам алгоритм раскроя не меняется."""

    def __init__(self, seconds, cancel=None):
        self.t, self.cancel = time.monotonic() + seconds, cancel

    def __lt__(self, now):  # now > deadline
        return now > self.t or bool(self.cancel and self.cancel.is_set())

    def __gt__(self, now):
        return not self.__lt__(now)


def compare(d, base, pid, A, B, pinned=None, excluded=(), iters=20000, seed=1, time_limit=60.0,
            out_dir=None, validator=None, packer=None, cancel=None):
    """Возвращает dict со статусом: ok | same | unavailable."""
    validator = validator or load_validator()
    out_dir = out_dir or os.path.join(ROOT, 'out', 'choice')
    os.makedirs(out_dir, exist_ok=True)
    mid = d.P[pid]['material_id']
    pk = packer or Packer(d)
    pinned = {p: r for p, r in (pinned or {}).items() if d.P[p]['material_id'] == mid and p != pid}
    res = dict(part=pid, order=d.order_of[pid], A=A, B=B, material=mid, iters=iters, seed=seed)
    plans = {}
    for tag, rid in (('A', A), ('B', B)):
        if not d.compatible(pid, rid, excluded):
            why = 'остаток зарезервирован под другой заказ' if rid in excluded else 'деталь не помещается в остаток по правилам раскроя'
            res.update(status='unavailable', reason=f'Вариант {tag} ({rid}) недопустим: {why}.')
            return res
        if any(r == rid for r in pinned.values()) and pk.pack(rid, [p for p, r in pinned.items() if r == rid] + [pid]) is None:
            res.update(status='unavailable', reason=f'Вариант {tag} ({rid}): остаток уже занят зарезервированной деталью.')
            return res
        t = time.time()
        try:
            a, pl = solve_material(d, mid, {**pinned, pid: rid}, iters=iters, seed=seed, time_limit=time_limit,
                                   excluded=excluded, packer=pk, deadline=_Deadline(time_limit, cancel))
        except Timeout:
            if cancel and cancel.is_set():
                res.update(status='unavailable', cancelled=True, reason='Сравнение отменено: открыт другой заказ.')
                return res
            secs = f'{time_limit:g}'.replace('.', ',')
            res.update(status='unavailable', reason=f'Решатель не успел построить план {tag} за {secs} с.')
            return res
        plans[tag] = _with_material(d, base, mid, a, pl, {'forced': {pid: rid}, 'iters': iters, 'seed': seed})
        plans[tag].meta['seconds'] = round(time.time() - t, 1)
    # Показ с минимумом перестановок: худший по площади план перестраиваем только в нескольких остатках
    # от лучшего, пока его площадь не сравняется с площадью оптимизатора (площадь не уменьшается).
    area_m = lambda pl: sum(d.area(p) for p in pl.place if d.P[p]['material_id'] == mid)
    res['optimizer_area_m2'] = {k: area_m(v) / 1e6 for k, v in plans.items()}
    res['presentation'] = 'optimizer'
    for src, dst, target in (('A', 'B', B), ('B', 'A', A)):
        lv = _local_variant(d, pk, plans[src], plans[dst], mid, pid, target, pinned, excluded, seed)
        if lv is not None:
            lv.meta.update(plans[dst].meta)
            plans[dst] = lv
            res['presentation'] = f'план {dst} перестроен из плана {src} в остатках: ' + ', '.join(lv.meta['local_K'])
            break
    for tag, rid in (('A', A), ('B', B)):
        plan = plans[tag]
        v = validate_plan(d, plan, os.path.join(out_dir, f'plan_{tag}_{pid}_{rid}.csv'), validator)
        v['forced_ok'] = plan.place.get(pid, (None,))[0] == rid
        v['seconds'] = plan.meta.get('seconds')
        plans[tag] = (plan, v)
        if v['errors'] or v['missing'] or not v['forced_ok']:
            res.update(status='unavailable', validation={k: x[1] for k, x in plans.items() if isinstance(x, tuple)},
                       reason=f'План {tag} не прошёл проверку validate.py (ошибок {v["errors"]}, пропусков {v["missing"]}, '
                              f'фиксация соблюдена: {v["forced_ok"]}).')
            return res
    (pa, va), (pb, vb) = plans['A'], plans['B']
    res['validation'] = {'A': va, 'B': vb}
    parts_m = [p for p in d.P if d.P[p]['material_id'] == mid]
    changed = [p for p in parts_m if pa.place.get(p, (None,))[0] != pb.place.get(p, (None,))[0]]
    affected = []
    for p in changed:
        ra, rb = pa.place.get(p, ('NEW',))[0], pb.place.get(p, ('NEW',))[0]
        affected.append(dict(part=p, order=d.order_of[p], size=d.dims(p), in_A=ra, in_B=rb,
                             cost=round(material_cost(d.area(p), d.price(mid)))))
    rems = sorted(({x['in_A'] for x in affected} | {x['in_B'] for x in affected} | {A, B}) - {'NEW'})
    res['remnants'] = {r: dict(place=d.S[r]['место'], size=d.rdims(r), defect=d.S[r]['дефект'] == '1',
                               A=[(p, *pa.place[p][1:]) for p in pa.assign.get(r, [])],
                               B=[(p, *pb.place[p][1:]) for p in pb.assign.get(r, [])]) for r in rems}
    res['affected'] = affected
    covA = sum(d.area(p) for p in pa.place if d.P[p]['material_id'] == mid)
    covB = sum(d.area(p) for p in pb.place if d.P[p]['material_id'] == mid)
    res['area_A_m2'], res['area_B_m2'] = covA / 1e6, covB / 1e6
    res['delta_tg'] = round(material_cost(covB - covA, d.price(mid)))
    # доказуемость: деталь X ушла на NEW в одном плане, и у неё единственный совместимый остаток, занятый P
    proofs, only = [], []
    for x in affected:
        for tag, rid, lost in (('A', A, x['in_A'] == 'NEW'), ('B', B, x['in_B'] == 'NEW')):
            if not lost:
                continue
            comp = [r for r in d.S if d.compatible(x['part'], r, excluded)]
            if comp == [rid] and (d.tempered(mid) or not two_fit(d, rid, pid, x['part'])):
                proofs.append(f"{x['part']} подходит только к {rid}, а вместе с {pid} в {rid} не помещается — "
                              f"при выборе {rid} для {pid} она уходит на новый лист при любом раскрое.")
                only.append(dict(part=x['part'], order=x['order'], remnant=rid, lost_in=tag))
    res['proofs'] = proofs
    res['only'] = only  # то же, структурно: для фразы «подходит только к» на экране
    if covA == covB and not affected:
        res['status'] = 'same'
    else:
        res['status'] = 'ok' if covA != covB else 'same'
    res['better'] = 'B' if covB > covA else ('A' if covA > covB else None)
    return res
