#!/usr/bin/env python3
"""Пять сценариев «Цены выбора» + резерв/списание + экспорт. Запуск: python3 code/test_scenarios.py
Работает во временной папке состояния, рабочий склад и резервы не трогает."""
import os, sys, tempfile, subprocess, csv

os.environ['KSM_STATE'] = tempfile.mkdtemp(prefix='ksm_test_')
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from app import Store

ok_all = True


def check(name, cond, info=''):
    global ok_all
    ok_all &= bool(cond)
    print(f"[{'OK ' if cond else 'FAIL'}] {name}" + (f' — {info}' if info else ''), flush=True)


s = Store(reset=True)
base_csv = s.plan_path
check('базовый план проходит validate.py', s.check['errors'] == 0 and s.check['missing'] == 0,
      f"покрытие {s.check['coverage']:.2%}")

# 1. два валидных варианта с разным результатом
r = s.compare('P0052', 'R101', 'R074', seed=2)
va, vb = r['validation']['A'], r['validation']['B']
check('1. разные результаты: P0052 R101 vs R074', r['status'] == 'ok' and r['delta_tg'] == 7360
      and va['errors'] == vb['errors'] == 0 and va['missing'] == vb['missing'] == 0 and va['forced_ok'] and vb['forced_ok'],
      f"Δ={r['delta_tg']} ₸, A {va['coverage']:.2%} / B {vb['coverage']:.2%}, затронуто: "
      + ', '.join(f"{x['part']} {x['in_A']}→{x['in_B']}" for x in r['affected']))
check('   доказательство по P0116', any('P0116' in p for p in r['proofs']), r['proofs'][0] if r['proofs'] else '')
check('   то же структурно (для фразы на экране)', any(o['part'] == 'P0116' and o['remnant'] == r['A'] and o['lost_in'] == 'A' for o in r['only']), str(r['only']))

# 2. два варианта с одинаковым результатом — без выдуманной выгоды
r = s.compare('P0028', 'R030', 'R046')
check('2. одинаковый результат: P0028 R030 vs R046', r['status'] == 'same' and r['delta_tg'] == 0 and r['better'] is None,
      f"площадь A {r['area_A_m2']:.4f} = B {r['area_B_m2']:.4f} м², Δ={r['delta_tg']} ₸")

# 3. доступен только один остаток
card = s.order_card('O042', 'P0116')
f = next(p for p in card['parts'] if p['part'] == 'P0116')
r = s.compare('P0116', 'R101', 'R060')
check('3. только один остаток: P0116', len(f['candidates']) == 1 and r['status'] == 'unavailable',
      f"кандидаты {[c['id'] for c in f['candidates']]}; сравнение: {r['reason']}")

# 4a. остаток уже зарезервирован под другой заказ
s.reserve('P0116', 'R101')
r = s.compare('P0052', 'R101', 'R074', seed=2)
check('4a. R101 зарезервирован под O042', r['status'] == 'unavailable' and 'зарезервирован' in r['reason'], r['reason'])
try:
    s.reserve('P0052', 'R101')
    check('4a. второй резерв того же остатка запрещён', False)
except ValueError as e:
    check('4a. второй резерв того же остатка запрещён', True, str(e))
s.unreserve('P0116')
# 4b. несовместимый остаток: премиум-деталь в остаток с дефектом
r = s.compare('P0001', 'R020', next(x for x in s.d.S if s.d.compatible('P0001', x)))
check('4b. премиум P0001 в дефектный R020', r['status'] == 'unavailable', r['reason'])

# 5. решатель не успел построить второй план
before = open(s.plan_path).read()
r = s.compare('P0052', 'R101', 'R074', time_limit=0.0001, seed=3)
check('5. тайм-аут решателя', r['status'] == 'unavailable' and 'не успел' in r['reason']
      and open(s.plan_path).read() == before and r['base_check']['errors'] == 0, r['reason'])

# резерв → карточки продажи → списание
r = s.compare('P0052', 'R101', 'R074', seed=2)
s.reserve('P0052', 'R074', r['validation']['B']['csv'])
cards = s.sale_cards()
check('резерв: план B принят как базовый и проходит validate.py', s.check['errors'] == 0 and s.check['missing'] == 0
      and s.plan.place['P0052'][0] == 'R074', f"покрытие {s.check['coverage']:.2%}")
check('резерв: R074 не попадает в карточки продажи', all(c['remnant_id'] != 'R074' for c in cards))
s.use('P0052')
try:
    s.unreserve('P0052')
    check('списание: отменить нельзя', False)
except ValueError:
    check('списание: отменить нельзя', True)

# экспорт с резервами не сломан
out = tempfile.mkdtemp(prefix='ksm_export_')
op = os.path.join(ROOT, 'data', 'open')
subprocess.run([sys.executable, os.path.join(HERE, 'export.py'), '--stock', f'{op}/stock_open.csv', '--orders', f'{op}/orders_open.csv',
                '--questions', f'{op}/questions_open.csv', '--apps', f'{op}/applications_open.csv', '--dialogs', f'{op}/dialogs_open.csv',
                '--reservations', s.res_path, '--iters', '5000', '--seeds', '1,2', '--improve-iters', '5000', '--out', out], check=True, capture_output=True)
files = sorted(os.listdir(out))
v = subprocess.run([sys.executable, f'{op}/validate.py', f'{op}/stock_open.csv', f'{op}/orders_open.csv', f'{out}/solution.csv',
                    f'{op}/materials.csv'], capture_output=True, text=True).stdout.strip().splitlines()[-1]
sol = {r['part_id']: r['remnant_id'] for r in csv.DictReader(open(f'{out}/solution.csv'))}
sc = [r['remnant_id'] for r in csv.DictReader(open(f'{out}/sale_cards.csv'))]
check('экспорт с резервом: 5 файлов, 0 ошибок, P0052→R074, R074 не в карточках',
      files == ['answers.csv', 'picks.csv', 'sale_cards.csv', 'solution.csv', 'verdicts.csv'] and 'invalid=0' in v
      and sol['P0052'] == 'R074' and 'R074' not in sc, v)
print('ИТОГ:', 'все проверки пройдены' if ok_all else 'есть ошибки')
sys.exit(0 if ok_all else 1)
