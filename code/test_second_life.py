#!/usr/bin/env python3
"""Проверки «Второй жизни остатка» на открытых данных и на синтетических случаях.

  python3 code/test_second_life.py
"""
import os, sys, json, tempfile, csv, hashlib
os.environ['KSM_STATE'] = tempfile.mkdtemp(prefix='ksm_life_')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app
import second_life as sl
from engine import Data, Plan

FAILS = []


def check(name, ok, info=''):
    print(f"[{'OK ' if ok else 'НЕТ'}] {name}" + (f' — {info}' if info else ''))
    if not ok:
        FAILS.append(name)


def digest():
    files = ['stock.csv', 'orders.csv', 'reservations.json', os.path.basename(s.plan_path)]
    return hashlib.sha1(b''.join(open(os.path.join(app.STATE, f), 'rb').read() for f in files)).hexdigest()


s = app.Store(reset=True)
d, plan = s.d, s.plan

# ---------------------------------------------------------------- 1. пример O028 / P0075
check('P0075 одна на R195 в (5,5), P0028 одна на R198', plan.place['P0075'][:3] == ('R195', 5, 5) and plan.assign['R195'] == ['P0075']
      and plan.assign['R198'] == ['P0028'], f"{plan.place['P0075']}, R198: {plan.assign['R198']}")
before = digest()
r = s.second_life('P0075')
v, h = r['variants']
check('сначала вертикальный рез: куски 427×660 и 1000×117',
      [p['size'] for p in v['pieces']] == [[427, 660], [1000, 117]], str([p['size'] for p in v['pieces']]))
check('   полезный размер после новой обрези 417×650', v['pieces'][0]['useful'] == [417, 650])
b = v['best']
check('   P0028 из O010 с поворотом, R198 остаётся целым',
      b and b['part'] == 'P0028' and b['order'] == 'O010' and b['rot'] == 1 and b['kind'] == 'save' and b['saved'] == 'R198',
      b and f"{b['part']} rot={b['rot']} {b['kind']} {b['saved']}")
check('   посадка в размер по длинной стороне: 660 — можно, 659 — нельзя',
      b['slack'] == [167, 0] and b['min_side'] == 660 and b['fails_at'] == 659)
check('сначала горизонтальный рез: куски 1430×117 и 427×540, P0028 не входит',
      [p['size'] for p in h['pieces']] == [[1430, 117], [427, 540]] and h['best'] is None,
      str([p['size'] for p in h['pieces']]))
check('итог: вертикальный первым лучше, «Можно сохранить R198 целым после обмера»',
      r['better'] == 'v' and r['headline'] == 'Можно сохранить R198 целым после обмера' and not r['equal'], r['headline'])
val = b['validate']
check('validate.py на модели с куском: 0 ошибок, 0 пропусков, покрытие как у плана',
      val['errors'] == 0 and val['missing'] == 0 and abs(val['coverage'] - s.check['coverage']) < 1e-12,
      f"ошибок {val['errors']}, пропусков {val['missing']}, {val['coverage']:.4%} = {s.check['coverage']:.4%}")
check('предпросмотр ничего не меняет: склад, заказы, резервы и план те же', digest() == before)

# ---------------------------------------------------------------- 2. граница и геометрия
check('fits: 650×250 в 417×650 — с поворотом', sl.fits((650, 250), (417, 650)) == (250, 650, 1))
check('fits: кусок 427×659 (полезно 417×649) — не входит', sl.fits((650, 250), (417, 649)) is None)
pcs, _ = sl.pieces(1440, 670, 5, 5, 1000, 540, 'v')
check('pieces: обрезь 5 мм, рез 3 мм', pcs == [(1008, 5, 1435, 665), (5, 548, 1005, 665)], str(pcs))
pcs, _ = sl.pieces(1000, 800, 300, 200, 200, 100, 'v')
check('pieces: деталь не в углу — четыре отделимых куска', len(pcs) == 4 and all(x1 > x0 and y1 > y0 for x0, y0, x1, y1 in pcs), str(pcs))

r52 = s.second_life('P0052')
check('куски уже 10 мм не показываются как пригодные (P0052 на R074)',
      all(min(pc['size']) > 10 and min(pc['useful']) > 0 for v_ in r52['variants'] for pc in v_['pieces']),
      str([[pc['size'] for pc in v_['pieces']] for v_ in r52['variants']]))

# ---------------------------------------------------------------- 3. резерв, калёное, несколько деталей, NEW, дефект
s.save_res({'P0028': dict(remnant='R198', order='O010', status='reserved', at='тест')})
r2 = s.second_life('P0075')
check('P0028 в резерве — не предлагается', all(x['best'] is None or x['best']['part'] != 'P0028' for x in r2['variants']), r2['headline'])
s.save_res({})
temp = next(p for p in plan.place if d.tempered(d.P[p]['material_id']))
check('калёное стекло — предпросмотр не строится', s.second_life(temp)['status'] == 'unavailable', s.second_life(temp)['reason'])
multi = next(p for r_, ps in plan.assign.items() if len(ps) > 1 for p in ps)
check('остаток с несколькими деталями — не строится', s.second_life(multi)['status'] == 'unavailable', s.second_life(multi)['reason'])
new = next(o['part_id'] for o in d.orders if o['part_id'] not in plan.place)
check('деталь на новом листе — не строится', s.second_life(new)['status'] == 'unavailable')
defect = next((p for r_, ps in plan.assign.items() if len(ps) == 1 and d.S[r_]['дефект'] == '1' for p in ps), None)
if defect:
    check('остаток с дефектом — не строится', s.second_life(defect)['status'] == 'unavailable', s.second_life(defect)['reason'])

# ---------------------------------------------------------------- 4. по всему плану: обещания подтверждены
bad, counts = [], {'save': 0, 'new': 0, 'none': 0, 'n/a': 0}
for p in plan.place:
    a = sl.analyze(d, plan, p, {})
    if a['status'] != 'ok':
        counts['n/a'] += 1
        continue
    bs = [x['best'] for x in a['variants'] if x['best']]
    counts['none' if not bs else bs[0]['kind']] += 1
    for x in bs:
        if x['kind'] == 'save' and plan.assign.get(x['saved']) != [x['part']]:
            bad.append((p, x['part'], x['saved']))
        if d.P[x['part']]['material_id'] != d.P[p]['material_id']:
            bad.append((p, x['part'], 'материал'))
check('«сохранится целым» — только если деталь единственная на остатке, материал тот же', not bad, f'{counts}; нарушений {len(bad)}')

# ---------------------------------------------------------------- 5. равные варианты — без придуманного преимущества
tmp = tempfile.mkdtemp(prefix='ksm_life_eq_')
with open(os.path.join(tmp, 'stock.csv'), 'w', newline='', encoding='utf8') as f:
    w = csv.writer(f); w.writerow(['remnant_id', 'material_id', 'длина_мм', 'ширина_мм', 'возраст_дней', 'дефект', 'место'])
    w.writerow(['R1', 'grey-8', 1000, 1000, 10, 0, 'Стеллаж T, ячейка 1'])
with open(os.path.join(tmp, 'orders.csv'), 'w', newline='', encoding='utf8') as f:
    w = csv.writer(f); w.writerow(['order_id', 'part_id', 'material_id', 'длина_мм', 'ширина_мм', 'премиум', 'тип_изделия'])
    w.writerow(['T1', 'A', 'grey-8', 400, 400, 0, 'вставка']); w.writerow(['T2', 'B', 'grey-8', 300, 300, 0, 'вставка'])
dt = Data(os.path.join(tmp, 'stock.csv'), os.path.join(tmp, 'orders.csv'), os.path.join(app.OPEN, 'materials.csv'))
pt = Plan(dt, {'R1': ['A']}, {'A': ('R1', 5, 5, 0)})
e = sl.analyze(dt, pt, 'A', {})
check('равные варианты: better = None, equal = True', e['better'] is None and e['equal'] and all(x['best']['kind'] == 'new' for x in e['variants']), e['headline'])

print('ИТОГ: ' + ('все проверки пройдены' if not FAILS else f'не прошли {len(FAILS)}: ' + '; '.join(FAILS)))
sys.exit(1 if FAILS else 0)
