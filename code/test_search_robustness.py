#!/usr/bin/env python3
"""Регрессии скриптов поиска раскроя (anneal, layout_select, compose_plan, improve_plan, beam_groups, group_repack).
Работает на временных копиях открытых данных, рабочие файлы и сданные комплекты не трогает.

  python3 code/test_search_robustness.py
"""
import csv, os, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OPEN = os.path.join(ROOT, 'data', 'open')
PY = sys.executable
FAILS, N = [], [0]


def check(name, ok, info=''):
    N[0] += 1
    print(f"[{'OK ' if ok else 'НЕТ'}] {name}" + (f' — {info}' if info else ''), flush=True)
    if not ok:
        FAILS.append(name)


def run(script, *args, timeout=60):
    t = time.monotonic()
    try:
        r = subprocess.run([PY, os.path.join(HERE, script), *args], capture_output=True, text=True, timeout=timeout,
                           env=dict(os.environ, KSM_STATE=os.path.join(T, 'state')))
        return r.returncode, (r.stdout + r.stderr).strip(), time.monotonic() - t
    except subprocess.TimeoutExpired:
        return 'timeout', '', time.monotonic() - t


def last(text):
    return text.splitlines()[-1][:140] if text else ''


T = tempfile.mkdtemp(prefix='ksm_search_')
stock = list(csv.reader(open(os.path.join(OPEN, 'stock_open.csv'), encoding='utf8')))
head, body = stock[0], stock[1:]
mat_col = head.index('material_id')
# склад, где у bronze-8 один остаток, и склад вовсе без bronze-8
one = [head] + [r for r in body if r[mat_col] != 'bronze-8'] + [next(r for r in body if r[mat_col] == 'bronze-8')]
none = [head] + [r for r in body if r[mat_col] != 'bronze-8']
for name, rows in (('stock_one.csv', one), ('stock_none.csv', none)):
    with open(os.path.join(T, name), 'w', encoding='utf8', newline='') as f:
        csv.writer(f).writerows(rows)
ORD, MAT = os.path.join(OPEN, 'orders_open.csv'), os.path.join(OPEN, 'materials.csv')
APPS = os.path.join(ROOT, 'rehearsal_open', 'applications_260_nolabel.csv')


def base_bundle(stock_name, out):
    rc, txt, _ = run('export.py', '--stock', os.path.join(T, stock_name), '--orders', ORD, '--materials', MAT,
                     '--questions', os.path.join(OPEN, 'questions_open.csv'), '--apps', APPS,
                     '--dialogs', os.path.join(OPEN, 'dialogs_open.csv'), '--out', out, '--seeds', '1', '--iters', '2000',
                     timeout=180)
    assert rc == 0, txt
    return out


B1 = base_bundle('stock_one.csv', os.path.join(T, 'base_one'))
B0 = base_bundle('stock_none.csv', os.path.join(T, 'base_none'))


def inputs(stock_name):
    return ['--stock', os.path.join(T, stock_name), '--orders', ORD, '--materials', MAT]


# B1. anneal: материал с одним остатком — укладывается в бюджет
rc, txt, el = run('anneal.py', *inputs('stock_one.csv'), '--plan', os.path.join(B1, 'solution.csv'), '--material', 'bronze-8',
                  '--budget', '3', '--out', os.path.join(T, 'a1.csv'), timeout=30)
check('B1. anneal: материал с одним остатком завершается в рамках бюджета', rc == 0 and el < 15, f'код {rc}, {el:.1f} с; {last(txt)}')
rc, txt, el = run('anneal.py', *inputs('stock_none.csv'), '--plan', os.path.join(B0, 'solution.csv'), '--material', 'bronze-8',
                  '--budget', '3', '--out', os.path.join(T, 'a0.csv'), timeout=30)
check('    anneal: материал без остатков — сразу и без ошибки', rc == 0 and el < 10, f'код {rc}, {el:.1f} с; {last(txt)}')

# B2. layout_select: материал без остатков и с одним остатком
rc, txt, el = run('layout_select.py', *inputs('stock_none.csv'), '--plan', os.path.join(B0, 'solution.csv'), '--material', 'bronze-8',
                  '--budget', '3', '--out', os.path.join(T, 'l0.csv'), timeout=30)
check('B2. layout_select: материал без остатков — без IndexError', rc == 0 and 'Traceback' not in txt, f'код {rc}; {last(txt)}')
rc, txt, el = run('layout_select.py', *inputs('stock_one.csv'), '--plan', os.path.join(B1, 'solution.csv'), '--material', 'bronze-8',
                  '--budget', '3', '--out', os.path.join(T, 'l1.csv'), timeout=30)
check('    layout_select: материал с одним остатком — в рамках бюджета', rc == 0 and el < 15, f'код {rc}, {el:.1f} с')

# B5. План от другого склада — понятная ошибка вместо KeyError во всех скриптах, читающих план
for script, extra in (('improve_plan.py', ['--only', 'bronze-8', '--budget', '3']), ('beam_groups.py', ['--only', 'bronze-8', '--budget', '3']),
                      ('group_repack.py', ['--material', 'bronze-8', '--budget', '3']), ('anneal.py', ['--material', 'bronze-8', '--budget', '3']),
                      ('layout_select.py', ['--material', 'bronze-8', '--budget', '3'])):
    rc, txt, _ = run(script, *inputs('stock_none.csv'), '--plan', os.path.join(B1, 'solution.csv'), *extra,
                     '--out', os.path.join(T, 'x.csv'), timeout=30)
    check(f'B5. {script}: план от другого склада — понятная ошибка, код 2', rc == 2 and 'KeyError' not in txt and 'не соответствует входным файлам' in txt,
          f'код {rc}; {last(txt)}')

# B3/B6. compose_plan: меньше пяти карточек — не публикует, прежний комплект цел, код ненулевой
used = {r['remnant_id'] for r in csv.DictReader(open(os.path.join(B1, 'solution.csv'), encoding='utf8'))}
tight = [head] + [r for r in one[1:] if r[0] in used] + [r for r in one[1:] if r[0] not in used][:2]
with open(os.path.join(T, 'stock_tight.csv'), 'w', encoding='utf8', newline='') as f:
    csv.writer(f).writerows(tight)
OUT = os.path.join(T, 'published')
os.makedirs(OUT)
open(os.path.join(OUT, 'solution.csv'), 'w').write('прежний проверенный комплект\n')
rc, txt, _ = run('compose_plan.py', *inputs('stock_tight.csv'), '--base', B1, '--out', OUT)
check('B3. compose_plan: 2 карточки вместо 5 — комплект не опубликован, код ≠ 0', rc not in (0, 'timeout') and 'карточек продажи 2' in txt, f'код {rc}; {last(txt)}')
check('B6.    прежний комплект в --out не тронут, временных папок не осталось',
      open(os.path.join(OUT, 'solution.csv')).read() == 'прежний проверенный комплект\n'
      and not [x for x in os.listdir(T) if '.stage-' in x])

# B4. compose_plan: кандидат с неизвестной деталью отклоняется, сборка идёт дальше
foreign = os.path.join(T, 'foreign.csv')
rows = list(csv.reader(open(os.path.join(B1, 'solution.csv'), encoding='utf8')))
rows.append(['P9999', rows[1][1] if rows[1][1] != 'NEW' else 'R001', '5', '5', '0'])
csv.writer(open(foreign, 'w', encoding='utf8', newline='')).writerows(rows)
OUT2 = os.path.join(T, 'published2')
rc, txt, _ = run('compose_plan.py', *inputs('stock_one.csv'), '--base', B1, '--plans', foreign, '--out', OUT2)
check('B4. compose_plan: кандидат с неизвестной деталью отклонён без KeyError, комплект собран из базы',
      rc == 0 and 'KeyError' not in txt and 'P9999' in txt and os.path.isfile(os.path.join(OUT2, 'sale_cards.csv')), f'код {rc}; {last(txt)}')
# успешная публикация поверх существующего комплекта: прежний сохраняется как .prev-*
rc, txt, _ = run('compose_plan.py', *inputs('stock_one.csv'), '--base', B1, '--out', OUT2)
prev = [x for x in os.listdir(T) if x.startswith('published2.prev-')]
check('    повторная успешная сборка: новый комплект в --out, прежний сохранён как .prev-*',
      rc == 0 and len(prev) == 1 and len(os.listdir(OUT2)) == 5 and len(os.listdir(os.path.join(T, prev[0]))) == 5, f'код {rc}, prev {prev}')
# базовый комплект от других входов — понятная ошибка
rc, txt, _ = run('compose_plan.py', *inputs('stock_none.csv'), '--base', B1, '--out', os.path.join(T, 'published3'))
check('    --base от другого склада — понятная ошибка, код 2, ничего не записано',
      rc == 2 and 'не соответствует входным файлам' in txt and not os.path.exists(os.path.join(T, 'published3')), f'код {rc}; {last(txt)}')

print(f'ИТОГ: {N[0]} проверок, ' + ('все пройдены' if not FAILS else f'не прошли {len(FAILS)}: ' + '; '.join(FAILS)))
sys.exit(1 if FAILS else 0)
