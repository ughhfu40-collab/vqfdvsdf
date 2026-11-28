"""«Вторая жизнь остатка»: что останется после резки детали и кому это пригодится.

Только предпросмотр. Склад, резервы, план и итоги не меняются: будущий кусок существует,
только когда мастер его обмерит и менеджер внесёт его через «Склад».

Модель (MVP, только то, что проверяем):
- деталь из проверенного плана лежит на остатке одна; остаток без дефекта; стекло не калёное;
- полезная зона исходного остатка — без обрези 5 мм по краям; ширина реза 3 мм;
- два порядка прямолинейных (гильотинных) резов: сначала вертикальный или сначала горизонтальный;
  каждый кусок — физически отделимый прямоугольник;
- у нового куска снова обрезь 5 мм по краям: полезный размер = размер − 10 мм;
- кандидаты — детали того же материала из очереди без резерва: на новом листе (NEW)
  или единственные на другом незарезервированном остатке (тогда тот остаток сохраняется целым);
- поворот на 90° разрешён.
"""
import copy

TRIM, KERF = 5, 3

LABEL = {'v': 'Сначала вертикальный рез', 'h': 'Сначала горизонтальный рез'}


def fits(part, useful):
    """Ориентация (ширина, высота) детали, которая помещается в полезный размер, или None. Сначала без поворота."""
    (a, b), (W, H) = part, useful
    if a <= W and b <= H:
        return (a, b, 0)
    if b <= W and a <= H:
        return (b, a, 1)
    return None


def pieces(W, H, px, py, pw, ph, order):
    """Куски после двух прямолинейных резов вокруг детали (px, py, pw, ph) в остатке W×H.
    Возвращает куски (x0, y0, x1, y1) и линии резов (x0, y0, x1, y1) по середине пропила."""
    a0, b0, a1, b1 = TRIM, TRIM, W - TRIM, H - TRIM
    out, cuts = [], []
    if order == 'v':
        if px - KERF > a0:
            out.append((a0, b0, px - KERF, b1)); cuts.append((px - KERF / 2, b0, px - KERF / 2, b1))
        if px + pw + KERF < a1:
            out.append((px + pw + KERF, b0, a1, b1)); cuts.append((px + pw + KERF / 2, b0, px + pw + KERF / 2, b1))
        if py - KERF > b0:
            out.append((px, b0, px + pw, py - KERF)); cuts.append((px, py - KERF / 2, px + pw, py - KERF / 2))
        if py + ph + KERF < b1:
            out.append((px, py + ph + KERF, px + pw, b1)); cuts.append((px, py + ph + KERF / 2, px + pw, py + ph + KERF / 2))
    else:
        if py - KERF > b0:
            out.append((a0, b0, a1, py - KERF)); cuts.append((a0, py - KERF / 2, a1, py - KERF / 2))
        if py + ph + KERF < b1:
            out.append((a0, py + ph + KERF, a1, b1)); cuts.append((a0, py + ph + KERF / 2, a1, py + ph + KERF / 2))
        if px - KERF > a0:
            out.append((a0, py, px - KERF, py + ph)); cuts.append((px - KERF / 2, py, px - KERF / 2, py + ph))
        if px + pw + KERF < a1:
            out.append((px + pw + KERF, py, a1, py + ph)); cuts.append((px + pw + KERF / 2, py, px + pw + KERF / 2, py + ph))
    return out, cuts


def candidates(d, plan, pid, rid, reservations):
    """Детали того же материала, которым кусок может помочь, с тем, что это даёт."""
    mid = d.P[pid]['material_id']
    reserved_parts = set(reservations)
    reserved_rems = {v['remnant'] for v in reservations.values()}
    out = []
    for o in d.orders:
        q = o['part_id']
        if q == pid or o['material_id'] != mid or q in reserved_parts:
            continue
        if q not in plan.place:
            out.append(dict(part=q, kind='new', saved=None))
            continue
        qr = plan.place[q][0]
        if qr != rid and qr not in reserved_rems and plan.assign.get(qr) == [q]:
            out.append(dict(part=q, kind='save', saved=qr))
    return out


def _rank(d, c):
    # сначала деталь, уходящая с нового листа (растёт покрытие), затем — сохранение большего остатка целым
    if c['kind'] == 'new':
        return (1, d.area(c['part']))
    W, H = d.rdims(c['saved'])
    return (0, W * H)


def _validate(d, plan, validator, rid, piece, best):
    """validate.py на модели: добавляем будущий кусок как остаток и переносим на него деталь. Ничего не сохраняем."""
    new_id = f'{rid}-обрезок'
    src = d.S[rid]
    row = dict(copy.copy(src), remnant_id=new_id, длина_мм=str(piece[0]), ширина_мм=str(piece[1]), возраст_дней='0')
    stock = list(d.stock) + [row]
    sol = []
    for p, r, x, y, rot in plan.rows():
        if p == best['part']:
            r, x, y, rot = new_id, TRIM, TRIM, best['rot']
        sol.append(dict(part_id=p, remnant_id=r, x_mm=str(x), y_mm=str(y), rot=str(rot)))
    P, M, ok, bad = validator.check(stock, d.orders, sol, list(d.mats.values()))
    tot = sum(d.area(o['part_id']) for o in d.orders)
    cov = sum(int(P[q]['длина_мм']) * int(P[q]['ширина_мм']) for q in ok) / tot
    covered = {s['part_id'] for s in sol if s['remnant_id'] != 'NEW'}
    return dict(errors=len(bad), missing=len([o for o in d.orders if o['part_id'] not in {s['part_id'] for s in sol}]),
                coverage=cov, error_list=[str(b) for b in bad[:3]], moved=best['part'], remnant_id=new_id,
                covered_parts=len(covered))


def analyze(d, plan, pid, reservations, validator=None):
    if pid not in d.P:
        return dict(status='unavailable', reason='Нет такой детали.')
    p = d.P[pid]
    mid = p['material_id']
    base = dict(part=pid, order=d.order_of[pid], material=d.mats[mid]['название'], size=list(d.dims(pid)))
    if pid not in plan.place:
        return dict(base, status='unavailable',
                    reason='Деталь режется из нового листа: в проверенном плане у неё нет остатка, после которого что-то останется.')
    rid, px, py, rot = plan.place[pid]
    W, H = d.rdims(rid)
    s = d.S[rid]
    base.update(remnant=dict(id=rid, size=[W, H], place=s['место']))
    if d.tempered(mid):
        return dict(base, status='unavailable', reason='Калёное стекло после закалки не режут: обрезок от него не считаем.')
    if s['дефект'] == '1':
        return dict(base, status='unavailable', reason=f'{rid} с дефектом: будущий кусок может его унаследовать, предпросмотр не строим.')
    if plan.assign.get(rid) != [pid]:
        others = [q for q in plan.assign.get(rid, []) if q != pid]
        return dict(base, status='unavailable',
                    reason=f'На {rid} по плану режут ещё {", ".join(others)}. В этой версии предпросмотр — только для остатка с одной деталью.')
    a, b = d.dims(pid)
    pw, ph = (b, a) if int(rot) else (a, b)
    px, py = int(px), int(py)
    base['part_rect'] = [px, py, pw, ph]
    cands = candidates(d, plan, pid, rid, reservations)

    variants = []
    for order in ('v', 'h'):
        rects, cuts = pieces(W, H, px, py, pw, ph, order)
        ps = []
        for (x0, y0, x1, y1) in rects:
            w, h = x1 - x0, y1 - y0
            if min(w, h) <= 2 * TRIM:
                continue  # уже обрезки 5 мм с двух сторон ничего не остаётся — отход, а не кусок
            ps.append(dict(rect=[x0, y0, w, h], size=[w, h], useful=[w - 2 * TRIM, h - 2 * TRIM]))
        best = None
        for i, pc in enumerate(ps):
            if min(pc['useful']) <= 0:
                continue
            for c in cands:
                f = fits(d.dims(c['part']), pc['useful'])
                if not f:
                    continue
                pw2, ph2, r2 = f
                # сторона куска, по которой запас меньше: при каком размере деталь уже не встанет
                sx, sy = pc['useful'][0] - pw2, pc['useful'][1] - ph2
                axis = 0 if sx <= sy else 1
                need = (pw2, ph2)[axis] + 2 * TRIM
                cand = dict(c, piece=i, order=d.order_of[c['part']], size=list(d.dims(c['part'])), rot=r2,
                            placed=[pw2, ph2], slack=[sx, sy], tight_axis=axis, min_side=need, fails_at=need - 1)
                if c['saved']:
                    cand['saved_size'] = list(d.rdims(c['saved']))
                    cand['saved_place'] = d.S[c['saved']]['место']
                if best is None or _rank(d, cand) > _rank(d, best):
                    best = cand
        variants.append(dict(key=order, title=LABEL[order], pieces=ps, cuts=[list(c) for c in cuts], best=best))

    for v in variants:
        if v['best'] and validator is not None:
            v['best']['validate'] = _validate(d, plan, validator, rid, v['pieces'][v['best']['piece']]['size'], v['best'])

    found = [v for v in variants if v['best']]
    if not found:
        better = None
    elif len(found) == 1:
        better = found[0]['key']
    else:
        ra, rb = (_rank(d, v['best']) for v in variants)
        better = None if ra == rb else ('v' if ra > rb else 'h')
    res = dict(base, status='ok', variants=variants, better=better, trim=TRIM, kerf=KERF)
    top = next((v for v in variants if v['key'] == better), found[0] if found else None)
    if not top:
        res['headline'] = 'Из кусков ничего не выходит: деталям из очереди того же материала без резерва они не подходят.'
    elif top['best']['kind'] == 'save':
        res['headline'] = f"Можно сохранить {top['best']['saved']} целым после обмера"
    else:
        res['headline'] = f"{top['best']['part']} из {top['best']['order']} можно закрыть обрезком вместо нового листа после обмера"
    res['equal'] = len(found) == 2 and better is None
    return res
