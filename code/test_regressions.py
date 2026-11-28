#!/usr/bin/env python3
"""Регрессии: импорт своих заказов без демо-детали, повторный резерв после списания, некорректный CSV,
перезапуск с пользовательскими данными. Запуск: python3 code/test_regressions.py (≈1 мин, рабочее состояние не трогает)."""
import csv, io, os, sys, tempfile

os.environ['KSM_STATE'] = tempfile.mkdtemp(prefix='ksm_reg_')
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import app
from app import Store
from csvcheck import CsvError

ITERS = 3000  # быстрее основного лимита: проверяем поведение, а не качество раскроя
ok_all, n = True, 0


def check(name, cond, info=''):
    global ok_all, n
    n += 1
    ok_all &= bool(cond)
    print(f"[{'OK ' if cond else 'FAIL'}] {name}" + (f' — {info}' if info else ''), flush=True)


def renamed_orders(k=120):
    rows = list(csv.DictReader(open(os.path.join(ROOT, 'data/open/orders_open.csv'), encoding='utf8')))[:k]
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=rows[0].keys())
    w.writeheader()
    for r in rows:
        r = dict(r, order_id='Z' + r['order_id'][1:], part_id='Q' + r['part_id'][1:])
        w.writerow(r)
    return out.getvalue()


def state_bytes():
    return {f: open(os.path.join(app.STATE, f), 'rb').read() for f in ('stock.csv', 'orders.csv', 'reservations.json')}


# 1. Свои заказы с новыми ID без P0052 → перезапуск без --reset не падает, открывается первый заказ
s = Store(iters=ITERS, reset=True)
r = s.upload('orders', renamed_orders())
s2 = Store(iters=ITERS, reset=False)
check('1. импорт заказов без P0052: перезапуск без --reset', s2.demo is None and s2.first_order() == 'Z001'
      and s2.check['errors'] == 0 and s2.check['missing'] == 0, f"строк {r['rows']}, первый заказ {s2.first_order()}, демо: {s2.demo}")
card = s2.order_card(s2.first_order())
check('   карточка первого заказа открывается', card is not None and card['order'] == 'Z001', f"деталей {len(card['parts'])}")

# 2. Резерв → списание → повторный резерв: статус «списан» сохраняется
s = Store(iters=ITERS, reset=True)
c = s.compare('P0052', 'R101', 'R074', seed=2)
s.reserve('P0052', 'R074', c['validation']['B']['csv'])
u = s.use('P0052')
again = s.reserve('P0052', 'R074')
again2 = s.reserve('P0052', 'R074')
used2 = s.use('P0052')
check('2. повторный резерв после списания не сбрасывает статус', again['status'] == 'used' and again2['status'] == 'used'
      and s.reservations['P0052']['status'] == 'used' and used2['used_at'] == u['used_at'],
      f"статус {s.reservations['P0052']['status']}, списан {u['used_at']}")
try:
    s.reserve('P0052', 'R101')
    check('   другой остаток после списания запрещён', False)
except ValueError as e:
    check('   другой остаток после списания запрещён', True, str(e))
s3 = Store(iters=ITERS, reset=False)
check('   после перезапуска P0052 всё ещё «списан»', s3.reservations['P0052']['status'] == 'used')

# 3. Некорректные CSV: понятная ошибка, прежние склад/заказы/резервы не меняются, перезапуск работает
before = state_bytes()
H = 'order_id,part_id,material_id,длина_мм,ширина_мм,премиум,тип_изделия\n'
bad = {
    'размер не число': H + 'O1,P1,clear-4,abc,500,0,полка\n',
    'неизвестный материал': H + 'O1,P1,glass-9,600,500,0,полка\n',
    'повтор part_id': H + 'O1,P1,clear-4,600,500,0,полка\nO1,P1,clear-4,600,500,0,полка\n',
    'разделитель ;': H.replace(',', ';') + 'O1;P1;clear-4;600;500;0;полка\n',
    'пустой файл': '',
    'премиум не 0/1': H + 'O1,P1,clear-4,600,500,да,полка\n',
}
for name, content in bad.items():
    try:
        s3.upload('orders', content)
        check(f'3. отклонён CSV: {name}', False, 'принят')
    except CsvError as e:
        check(f'3. отклонён CSV: {name}', state_bytes() == before, str(e)[:150])
try:
    s3.upload('stock', 'remnant_id,material_id,длина_мм,ширина_мм,возраст_дней,дефект,место\nR1,clear-4,0,500,1,0,"A, 1"\n')
    check('3. отклонён склад с нулевой длиной', False)
except CsvError as e:
    check('3. отклонён склад с нулевой длиной', state_bytes() == before, str(e)[:120])
s4 = Store(iters=ITERS, reset=False)
check('   перезапуск после отклонённых файлов', s4.check['errors'] == 0 and s4.reservations['P0052']['status'] == 'used')

# 4. Перезапуск с пользовательскими складом и заказами и резервом в них
s = Store(iters=ITERS, reset=True)
stock = open(os.path.join(ROOT, 'data/open/stock_open.csv'), encoding='utf8').read().splitlines()
s.upload('stock', '\n'.join(stock[:121]) + '\n')       # 120 остатков
s.upload('orders', renamed_orders(200))
pid = next(p for p in s.plan.place)
rid = s.plan.place[pid][0]
s.reserve(pid, rid)
s5 = Store(iters=ITERS, reset=False)
check('4. перезапуск со своими складом, заказами и резервом', len(s5.d.S) == 120 and len(s5.d.P) == 200
      and s5.reservations[pid]['remnant'] == rid and s5.plan.place[pid][0] == rid and s5.check['errors'] == 0
      and s5.check['missing'] == 0, f"резерв {pid}→{rid}, покрытие {s5.check['coverage']:.2%}")

# 5. Показатели M1–M5: независимый расчёт по исходному CSV
from crm import manager_stats, rd as rd_csv
apps = rd_csv(os.path.join(ROOT, 'data/open/applications_open.csv'))
mine = {r['manager']: r for r in manager_stats(apps)}
bad = []
for m in sorted({a['manager'] for a in apps}):
    L = [a for a in apps if a['manager'] == m]
    sold = [a for a in L if a['продано'] == '1']
    ref = {'заявок': len(L),
           'среднее_время_ответа_мин': sum(int(a['ответ_через_мин']) for a in L) / len(L),
           'конверсия': len(sold) / len(L),
           'доля_вернувшихся_60д': sum(a['вернулся_за_60_дней'] == '1' for a in L) / len(L),
           'доля_повторных': sum(int(a['прошлых_заявок']) > 0 for a in L) / len(L),
           'средний_чек_продажи': sum(int(a['сумма_тг']) for a in sold) / len(sold),
           'средняя_сумма_заявки': sum(int(a['сумма_тг']) for a in L) / len(L),
           'доля_жалоб': sum(a['жалоба'] == '1' for a in L) / len(L),
           'доля_со_скидкой': sum(a['скидка'] == '1' for a in L) / len(L)}
    for k, v in ref.items():
        tol = 0.6 if k in ('средний_чек_продажи', 'средняя_сумма_заявки') else 0.06 if k == 'среднее_время_ответа_мин' else 0.0006
        if abs(mine[m][k] - v) > tol:
            bad.append(f'{m} {k}: экран {mine[m][k]} / CSV {v:.4f}')
check('5. показатели M1–M5 совпадают с независимым расчётом по CSV', not bad and len(mine) == 5,
      '; '.join(bad) or ', '.join(f"{m}: {r['заявок']} заявок, конверсия {r['конверсия']:.1%}" for m, r in mine.items()))

# ---- 6. экспорт: короткий срок и неудачный кандидат не ломают полный комплект
import export as ex, hashlib, subprocess, time as _t
op = os.path.join(ROOT, 'data', 'open')
eo = tempfile.mkdtemp(prefix='ksm_exp_short_')
argv = ['--stock', f'{op}/stock_open.csv', '--orders', f'{op}/orders_open.csv', '--questions', f'{op}/questions_open.csv',
        '--apps', os.path.join(ROOT, 'rehearsal_open', 'applications_260_nolabel.csv'), '--dialogs', f'{op}/dialogs_open.csv']
t1 = _t.monotonic()
rc = ex.main(argv + ['--out', eo, '--budget', '2', '--seeds', '1,2,3'])
el = _t.monotonic() - t1
vres = subprocess.run([sys.executable, f'{op}/validate.py', f'{op}/stock_open.csv', f'{op}/orders_open.csv', f'{eo}/solution.csv',
                       f'{op}/materials.csv'], capture_output=True, text=True).stdout.strip().splitlines()[-1]
check('6a. --budget 2: полный комплект из 5 файлов, validate.py без ошибок, срок соблюдён',
      rc == 0 and sorted(f for f in os.listdir(eo) if f.endswith('.csv')) == sorted(ex.FILES) and 'invalid=0' in vres and el < 20,
      f'{el:.1f} с, {vres}')
before = {f: hashlib.sha1(open(os.path.join(eo, f), 'rb').read()).hexdigest() for f in ex.FILES}
A = ex.argparse.Namespace(out=eo, stock=f'{op}/stock_open.csv', orders=f'{op}/orders_open.csv', questions=f'{op}/questions_open.csv',
                          apps=argv[7], dialogs=f'{op}/dialogs_open.csv', materials=f'{op}/materials.csv',
                          buyers=os.path.join(ROOT, 'buyers_top50.csv'))
dd = ex.Data(A.stock, A.orders, A.materials)
bad_plan = ex.Plan(dd, {}, {})
ok_bad, _ = ex._stage_and_promote(A, dd, bad_plan, {}, [], {'answers.csv': (['id', 'answer'], []), 'picks.csv': (['app_id'], []),
                                                           'verdicts.csv': (['id', 'verdict', 'correct'], [])}, 'broken')
after = {f: hashlib.sha1(open(os.path.join(eo, f), 'rb').read()).hexdigest() for f in ex.FILES}
check('6b. кандидат, не прошедший check_submission, не заменяет прежний комплект',
      not ok_bad and before == after and not any(x.startswith('.stage') for x in os.listdir(eo)))

# ---- 7. независимый пересчёт M1–M5 (code/check_managers.py) = расчёт экрана; файл без метки — прочерк, а не ошибка
import check_managers as cm, crm as _crm
for label, path in (('с меткой', os.path.join(ROOT, 'data/open/applications_open.csv')),
                    ('без метки', os.path.join(ROOT, 'rehearsal_open/applications_260_nolabel.csv'))):
    rows_, has_, ind = cm.recompute(path)
    scr = {r_['manager']: r_ for r_ in _crm.manager_stats(_crm.rd(path))}
    diff = [f'{m} {k}' for m in ind for k, _, tol in cm.FIELDS
            if (ind[m][k] is None) != (scr[m].get(k) is None) or (ind[m][k] is not None and abs(ind[m][k] - scr[m][k]) > tol)]
    check(f'7. независимый пересчёт M1–M5 совпадает с экраном ({label})', not diff and has_ == (label == 'с меткой'),
          '; '.join(diff) or f'{len(rows_)} заявок, доля вернувшихся: ' + ('есть' if has_ else '«—»'))

# ---- 8. picks: те же 25 app_id, что у правила selfcheck.py (ref_precision), и при равенствах на 25-м месте
import importlib.util as _iu, random as _rnd
_sp = _iu.spec_from_file_location('sc', os.path.join(ROOT, 'data/open/selfcheck.py')); _sc = _iu.module_from_spec(_sp); _sp.loader.exec_module(_sc)
def _same(rows):
    ids = {x['app_id'] for x in _crm.rule_pick(rows, 25)}
    return len(ids) == 25 and _sc.ref_precision([dict(r, вернулся_за_60_дней='1' if r['app_id'] in ids else '0') for r in rows]) == 1.0
_g = _rnd.Random(7)
_syn = [dict(app_id=f'T{i:03d}', прошлых_заявок=str(_g.choice([3, 3, 3, 2])), жалоба='0', manager=_g.choice(['M1', 'M4']),
             дней_с_последнего_контакта=str(_g.choice([10, 10, 20]))) for i in range(120)]
check('8. picks = правило selfcheck: открытый набор 700, 260 без метки, синтетика с равенствами на границе',
      _same(_crm.rd(os.path.join(ROOT, 'data/open/applications_open.csv'))) and
      _same(_crm.rd(os.path.join(ROOT, 'rehearsal_open/applications_260_nolabel.csv'))) and _same(_syn))

print(f'ИТОГ: {n} проверок, ' + ('все пройдены' if ok_all else 'есть ошибки'))
sys.exit(0 if ok_all else 1)
