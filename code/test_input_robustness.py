#!/usr/bin/env python3
"""Регрессии финального аудита: входные файлы и резерв новой детали.

  python3 code/test_input_robustness.py
"""
import os, sys, json, shutil, tempfile, subprocess
from pathlib import Path
from unittest.mock import patch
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

# 6. Снять резерв — без полного пересчёта раскроя (раньше ≈ 40 с под общей блокировкой); исходный план не перезаписан
import time
base_plan = s.plan_path
base_bytes = open(base_plan, 'rb').read()
p2 = next(p for p in d.P if s.plan.place.get(p))
s.reserve(p2, s.plan.place[p2][0])            # остаток из плана — тот же план
p3 = next(p for p in d.P if s.plan.place.get(p) and d.order_of[p] != d.order_of[p2])
s.reserve(p3, s.plan.place[p3][0])
t = time.monotonic()
s.unreserve(p2)                               # набор резервов {p3} — новый, раньше здесь был полный пересчёт
el = time.monotonic() - t
check('6. снятие резерва без полного пересчёта, план проверен validate.py', el < 5 and s.check['errors'] == 0 and s.check['missing'] == 0, f'{el:.2f} с')
s.unreserve(p3)
check('   после снятия всех резервов — исходный план, файл не перезаписан',
      s.plan_path == base_plan and open(base_plan, 'rb').read() == base_bytes)
t = time.monotonic()
s.reload()
check('   reload без переобучения модели (заявки не менялись)', time.monotonic() - t < 0.5, f'{time.monotonic() - t:.2f} с')

# 7. Материал заказа, которого нет на складе, и склад меньше 5 свободных остатков — экспорт не падает
d7 = os.path.join(tmp, 'm7')
os.makedirs(d7)
mats7 = open(os.path.join(OPEN, 'materials.csv'), encoding='utf8').read().rstrip('\n') + '\nglass-x,Стекло экзотическое 10 мм,10,30000,0\n'
open(os.path.join(d7, 'materials.csv'), 'w', encoding='utf8').write(mats7)
ords7 = open(os.path.join(OPEN, 'orders_open.csv'), encoding='utf8').read().rstrip('\n') + '\nO900,P0900,glass-x,500,400,0,деталь\n'
open(os.path.join(d7, 'orders.csv'), 'w', encoding='utf8').write(ords7)
st5 = open(os.path.join(OPEN, 'stock_open.csv'), encoding='utf8').read().splitlines()[:6]
open(os.path.join(d7, 'stock5.csv'), 'w', encoding='utf8').write('\n'.join(st5) + '\n')


def exp(stock, out, applications=apps):
    return subprocess.run([sys.executable, os.path.join(HERE, 'export.py'), '--stock', stock, '--orders', os.path.join(d7, 'orders.csv'),
                           '--questions', os.path.join(OPEN, 'questions_open.csv'), '--apps', applications, '--dialogs', os.path.join(OPEN, 'dialogs_open.csv'),
                           '--materials', os.path.join(d7, 'materials.csv'), '--out', out, '--seeds', '1,2', '--iters', '2000',
                           '--improve-iters', '2000', '--budget', '60'], capture_output=True, text=True)


r = exp(os.path.join(OPEN, 'stock_open.csv'), os.path.join(d7, 'out'))
sol = open(os.path.join(d7, 'out', 'solution.csv'), encoding='utf8').read() if r.returncode == 0 else ''
check('7. деталь из материала без остатков на складе: комплект прошёл проверку, деталь на NEW',
      r.returncode == 0 and 'P0900,NEW' in sol, (r.stdout + r.stderr).strip().splitlines()[-1][:120])
r = exp(os.path.join(d7, 'stock5.csv'), os.path.join(d7, 'out5'))
files = sorted(os.listdir(os.path.join(d7, 'out5'))) if os.path.isdir(os.path.join(d7, 'out5')) else []
check('   склад из 5 остатков: пять файлов записаны, экспорт громко предупреждает и выходит с кодом 1',
      r.returncode == 1 and [f for f in files if f.endswith('.csv')] == sorted(['answers.csv', 'picks.csv', 'sale_cards.csv', 'solution.csv', 'verdicts.csv'])
      and 'НЕ прошёл проверку' in r.stderr, f'код {r.returncode}, файлов {len(files)}')

# 8. Ассистент и проверка диалогов: длинные числа и форматы цены
from pricing import Catalog
from assistant import answer_full, check_dialog
cat = Catalog(os.path.join(OPEN, 'ksm_knowledge_base.json'))
a = answer_full(cat, 'Сколько стоит стекло 4 мм прозрачное 100000×100000 мм?')['text']
check('8. размер 100000×100000 мм не превращается в «0×10000 мм = 0 ₸»', '= 0 ₸' not in a and '0×10000' not in a, a[:90])
v1 = check_dialog(cat, 'Почём стекло 4 мм прозрачное?', 'Стекло 4 мм прозрачное: 4.500 тг')
v2 = check_dialog(cat, 'Почём стекло 4 мм прозрачное?', 'Стекло 4 мм прозрачное: 4 500 KZT')
v3 = check_dialog(cat, 'Почём стекло 4 мм прозрачное?', 'Стекло 4 мм прозрачное: 4.5 тг')
check('   «4.500 тг» и «4 500 KZT» — верная цена (OK), «4.5 тг» — ERROR',
      v1['verdict'] == 'OK' and v2['verdict'] == 'OK' and v3['verdict'] == 'ERROR', f"{v1['verdict']}, {v2['verdict']}, {v3['verdict']}")

# 9. Сравнение → резерв → снять резерв → снова резерв: второй раз без пересчёта и без отказа «устарело»
s.upload_files([dict(name='stock_open.csv', content=open(os.path.join(OPEN, 'stock_open.csv'), encoding='utf8').read())])
c1 = s.compare('P0052', 'R074', 'R101', 60, 1)
tag = 'A' if c1['A'] == 'R074' else 'B'
s.reserve('P0052', 'R074', c1['validation'][tag]['csv'], c1['version'])
s.unreserve('P0052')
t = time.monotonic()
n_cache = len(s.compare_cache)
c2 = s.compare('P0052', 'R074', 'R101', 60, 1)
fresh = len(s.compare_cache) > n_cache          # True — посчитано заново, а не взято из готового
el = time.monotonic() - t
try:
    s.reserve('P0052', 'R074', c2['validation'][tag]['csv'], c2['version'])
    err = None
except ValueError as e:
    err = str(e)
check('9. после «снять резерв» сравнение того же состояния — сразу и с текущей версией, повторный резерв принят',
      el < 1 and not fresh and not err, f'{el * 1000:.0f} мс, {"пересчёт" if fresh else "из готового"}, {err or "резерв принят"}')
s.unreserve('P0052')

# 10. Провал первой проверки повторного экспорта сохраняет весь прежний комплект.
from export import FILES
bundle = Path(d7) / 'out'
snapshot = {name: (bundle / name).read_bytes() for name in FILES}
short_apps = Path(d7) / 'apps4.csv'
short_apps.write_text('\n'.join(Path(apps).read_text(encoding='utf8').splitlines()[:5]) + '\n', encoding='utf8')
r = exp(os.path.join(OPEN, 'stock_open.csv'), str(bundle), str(short_apps))
check('10. четыре заявки: прежние пять CSV сохранены побайтно', r.returncode == 1 and
      all((bundle / name).read_bytes() == snapshot[name] for name in FILES) and not list(bundle.glob('.stage*')))

# 11. Заголовки с кавычками распознаются при загрузке через обычное действие приложения.
try:
    batch = s.upload_files([dict(name='input.csv', content='"id","question"\n"Q1","Почём стекло 6 мм прозрачное?"\n')])
    quoted_ok = batch['batch']['questions']['rows'] == 1
except CsvError:
    quoted_ok = False
check('11. CSV с заголовком в кавычках распознан и обработан', quoted_ok)

# 12. Малое число итераций работает. Невозможный второй резерв не портит состояние и перезапуск.
with tempfile.TemporaryDirectory(prefix='ksm_reserve_') as state, patch.object(app, 'STATE', state):
    for kind, filename, row in (
        ('stock', 'stock_open.csv', 'RTEST,clear-4,1010,1010,0,0,Тест'),
        ('orders', 'orders_open.csv', 'OTEST,P1,clear-4,800,800,0,деталь\nOTEST,P2,clear-4,800,800,0,деталь'),
    ):
        header = (Path(OPEN) / filename).read_text(encoding='utf8').splitlines()[0]
        Path(app.SP(kind)).write_text(f'{header}\n{row}\n', encoding='utf8')
    startup = subprocess.run([sys.executable, '-c', 'import app; assert app.Store(iters=1).check["errors"] == 0'],
                             cwd=HERE, env=dict(os.environ, KSM_STATE=state), capture_output=True, text=True)
    check('12a. Store запускается с --iters 1', startup.returncode == 0)

    # Отдельное число итераций позволяет проверить резерв и на версии с багом --iters.
    tiny = app.Store(iters=3000)
    placed = next(iter(tiny.plan.place))
    unplaced = next(p for p in tiny.d.P if p != placed)
    tiny.reserve(placed, 'RTEST')
    before = (Path(tiny.res_path).read_bytes(), tiny.plan_path, tiny.version)
    try:
        tiny.reserve(unplaced, 'RTEST')
        rejected = False
    except ValueError:
        rejected = True
    after = (Path(tiny.res_path).read_bytes(), tiny.plan_path, tiny.version)
    try:
        restarted = app.Store(iters=3000)
        restart_ok = restarted.pinned() == {placed: 'RTEST'} and restarted.check['errors'] == 0
    except ValueError:
        restart_ok = False
    check('12b. невозможный резерв отклонён, состояние прежнее, перезапуск успешен', rejected and before == after and restart_ok)

# 13. У каждой цены своя единица, правильные итоги проходят, неверные отклоняются.
for label, question, reply, wrong_reply, expected in (
    ('итог после точки', 'Сколько стоит стекло 6 мм прозрачное 1200×800, 2 штуки?',
     '8 000 ₸ за м². Итого 15 360 ₸.', '8 000 ₸ за м². Итого 8 000 ₸.', 15360),
    ('два листа', 'Сколько стоят два листа зеркала 4 мм 2750×1605?',
     '24 000 ₸ за лист, итого 48 000 ₸.', '24 000 ₸ за лист, итого 9 500 ₸.', 48000),
    ('размер 900×5 мм', 'Сколько стоит стекло 6 мм прозрачное 900×5 мм?',
     'Деталь стоит 36 ₸.', 'Деталь стоит 8 000 ₸.', 36),
):
    good, bad = check_dialog(cat, question, reply), check_dialog(cat, question, wrong_reply)
    check(f'13. {label}: верный ответ OK, неверный ERROR',
          good['verdict'] == 'OK' and bad['verdict'] == 'ERROR' and bad['correct'] == expected)
a = answer_full(cat, 'Сколько стоит стекло 6 мм прозрачное 900×5 мм?')['text']
check('    размер 900×5 мм: ассистент показывает площадь и цену', '0,0045 м²' in a and '= 36 ₸' in a)

shutil.rmtree(tmp, ignore_errors=True)
print(f'ИТОГ: {N[0]} проверок, ' + ('все пройдены' if not FAILS else f'не прошли {len(FAILS)}: ' + '; '.join(FAILS)))
sys.exit(1 if FAILS else 0)
