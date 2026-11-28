#!/usr/bin/env python3
"""Регрессии финального аудита: входные файлы и резерв новой детали.

  python3 code/test_input_robustness.py
"""
import os, sys, json, shutil, tempfile, subprocess
os.environ['KSM_STATE'] = tempfile.mkdtemp(prefix='ksm_robust_')
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import app
from csvcheck import parse, CsvError

FAILS, N = [], [0]


def check(name, ok, info=''):
    N[0] += 1
    print(f"[{'OK ' if ok else 'НЕТ'}] {name}" + (f' — {info}' if info else ''))
    if not ok:
        FAILS.append(name)


OPEN = os.path.join(ROOT, 'data', 'open')

# 1. Файлы с BOM (сохранены в Excel) — экспорт не падает и даёт тот же комплект
tmp = tempfile.mkdtemp(prefix='ksm_bom_')
src = dict(stock='stock_open.csv', orders='orders_open.csv', questions='questions_open.csv', dialogs='dialogs_open.csv')
for k, f in src.items():
    open(os.path.join(tmp, f), 'wb').write(b'\xef\xbb\xbf' + open(os.path.join(OPEN, f), 'rb').read())
apps = os.path.join(ROOT, 'rehearsal_open', 'applications_260_nolabel.csv')
open(os.path.join(tmp, 'apps.csv'), 'wb').write(b'\xef\xbb\xbf' + open(apps, 'rb').read())
out = os.path.join(tmp, 'out')
r = subprocess.run([sys.executable, os.path.join(HERE, 'export.py'), '--stock', os.path.join(tmp, src['stock']),
                    '--orders', os.path.join(tmp, src['orders']), '--questions', os.path.join(tmp, src['questions']),
                    '--apps', os.path.join(tmp, 'apps.csv'), '--dialogs', os.path.join(tmp, src['dialogs']),
                    '--out', out, '--seeds', '1', '--iters', '3000', '--budget', '120'], capture_output=True, text=True)
same = all(open(os.path.join(out, f), 'rb').read() == open(os.path.join(ROOT, 'rehearsal_open', 'closed_run', f), 'rb').read()
           for f in ('answers.csv', 'picks.csv', 'verdicts.csv')) if r.returncode == 0 else False
check('1. экспорт по файлам с BOM: комплект прошёл проверку, answers/picks/verdicts как на репетиции',
      r.returncode == 0 and 'ИТОГ: комплект прошёл проверку' in r.stdout and same, (r.stdout + r.stderr).strip().splitlines()[-1][:160])

# 2. Строка с лишними значениями (две строки слились) — файл не принимается
txt = open(os.path.join(OPEN, 'stock_open.csv'), encoding='utf8').read().rstrip('\n') + 'R201,clear-4,800,600,0,0,"Стеллаж A"\n'
try:
    parse('stock', txt, {'clear-4', 'clear-6', 'clear-8', 'grey-8', 'bronze-8', 'mirror-4', 'temp-4', 'temp-6'})
    err = None
except CsvError as e:
    err = str(e)
check('2. склад, где две строки слились в одну, отклонён с номером строки', bool(err) and 'значений больше' in err, (err or 'принят')[:120])

s = app.Store(iters=3000)

# 3. Добавить остаток в склад, загруженный без перевода строки в конце
noeol = open(os.path.join(OPEN, 'stock_open.csv'), encoding='utf8').read().rstrip('\r\n')
s.upload_files([dict(name='stock_noeol.csv', content=noeol)])
n0 = len(s.d.S)
rid = s.add_remnant({'material_id': 'clear-4', 'длина_мм': 800, 'ширина_мм': 600, 'место': 'Стеллаж A, ячейка 41'})
last = sorted(s.d.S)[-2]
check('3. остаток добавлен в склад без \\n в конце: он есть, соседняя строка не испорчена',
      rid in s.d.S and len(s.d.S) == n0 + 1 and s.d.S[last]['место'].endswith(tuple('0123456789')) and None not in s.d.S[last],
      f"{rid}: {len(s.d.S)} остатков, {last}: {s.d.S[last]['место']}")

# 4. Новая деталь не получает остаток, зарезервированный под другой заказ
d = s.d
found = None
for r_, parts in s.plan.assign.items():
    if not parts:
        continue
    mid = d.S[r_]['material_id']
    alone = s.quick_find({'material_id': mid, 'длина_мм': 100, 'ширина_мм': 100})
    if any(o['id'] == r_ for o in alone['options']):
        found = (parts[0], r_, mid)
        break
p, r_, mid = found
s.reserve(p, r_)
q = s.quick_find({'material_id': mid, 'длина_мм': 100, 'ширина_мм': 100})
check('4. подбор новой детали не предлагает остаток в резерве под другой заказ', all(o['id'] != r_ for o in q['options']), f'{r_} в резерве под {d.order_of[p]}')
try:
    s.quick_confirm({'material_id': mid, 'длина_мм': 100, 'ширина_мм': 100, 'remnant': r_})
    err = None
except ValueError as e:
    err = str(e)
holders = {v['order'] for v in s.reservations.values() if v['remnant'] == r_}
check('   прямой запрос на этот остаток отклонён, резерв только у одного заказа', bool(err) and len(holders) == 1, err or f'держатели {holders}')
s.unreserve(p)

# 5. Неизвестный остаток в сравнении — понятная ошибка, а не KeyError
try:
    s.compare(p, r_, 'R999', 5, 1)
    err = None
except ValueError as e:
    err = str(e)
check('5. сравнение с несуществующим остатком — понятная ошибка', bool(err) and 'R999' in err, err or 'нет ошибки')

shutil.rmtree(tmp, ignore_errors=True)
print(f'ИТОГ: {N[0]} проверок, ' + ('все пройдены' if not FAILS else f'не прошли {len(FAILS)}: ' + '; '.join(FAILS)))
sys.exit(1 if FAILS else 0)
