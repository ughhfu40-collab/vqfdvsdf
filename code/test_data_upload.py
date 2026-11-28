#!/usr/bin/env python3
"""Свои данные, база знаний, очередь вопросов, резервные копии и защита от второго экземпляра.

  python3 code/test_data_upload.py
"""
import os, sys, json, tempfile, csv, io, hashlib, subprocess, socket, time, urllib.request
os.environ['KSM_STATE'] = tempfile.mkdtemp(prefix='ksm_data_')
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import app
from csvcheck import detect, CsvError

OPEN = os.path.join(ROOT, 'data', 'open')
FAILS, N = [], [0]


def check(name, ok, info=''):
    N[0] += 1
    print(f"[{'OK ' if ok else 'НЕТ'}] {name}" + (f' — {info}' if info else ''))
    if not ok:
        FAILS.append(name)


def text(name):
    return open(os.path.join(OPEN, name), encoding='utf8').read()


def digest():
    fs = [app.SP(k) for k in app.FILES] + [os.path.join(app.STATE, 'reservations.json')]
    return hashlib.sha1(b''.join(open(f, 'rb').read() for f in fs)).hexdigest()


def rejected(fn):
    try:
        fn()
    except (CsvError, ValueError) as e:
        return str(e)
    return None


def csv_text(header, rows):
    b = io.StringIO()
    w = csv.writer(b)
    w.writerow(header)
    w.writerows(rows)
    return b.getvalue()


s = app.Store(iters=3000)
check('1. первый запуск: пять рабочих файлов и подписи источника «демоданные»',
      all(os.path.exists(app.SP(k)) for k in app.FILES) and all('демоданные' in k['source'] for k in s.data_info()['kinds'] if not k.get('batch')))

# ---- 2. тип файла по содержимому
kinds = {f: detect(f, text(f)) for f in ('stock_open.csv', 'orders_open.csv', 'materials.csv', 'ksm_knowledge_base.json',
                                         'applications_open.csv', 'questions_open.csv', 'dialogs_open.csv')}
check('2. тип файла определяется по первой строке', list(kinds.values()) == ['stock', 'orders', 'materials', 'kb', 'applications', 'questions', 'dialogs'], str(kinds))
check('   solution.csv не принимается как данные', 'файл решения' in (rejected(lambda: detect('solution.csv', text('solution_example.csv'))) or ''))

# ---- 3. плохой файл: прежние данные целы
before = digest()
e = rejected(lambda: s.upload_files([dict(name='stock_bad.csv', content=text('stock_open.csv').replace('clear-4,', 'glass-9,', 1))]))
check('3. склад с неизвестным материалом отклонён со строкой и подсказкой, данные целы',
      e and 'строка 5' in e and 'glass-9' in e and 'materials.csv' in e and digest() == before, (e or '')[:110])

# ---- 4. materials.csv без материала, который есть на складе → блок с объяснением
mats = text('materials.csv').splitlines()
e = rejected(lambda: s.upload_files([dict(name='materials.csv', content='\n'.join(l for l in mats if not l.startswith('bronze-8')) + '\n')]))
check('4. новый materials.csv без bronze-8 без склада и заказов — отклонён, просит загрузить вместе',
      e and 'bronze-8' in e and 'вместе' in e and digest() == before, (e or '')[:110])

# ---- 5. совместная замена: новый материал + склад + заказы
mats2 = text('materials.csv').rstrip('\n') + '\nglass-x,Стекло тестовое 5 мм,5,9000,0\n'
stock2 = text('stock_open.csv').rstrip('\n') + '\nR901,glass-x,1500,1000,1,0,"Стеллаж Z, ячейка 1"\n'
orders2 = text('orders_open.csv').rstrip('\n') + '\nO901,P9001,glass-x,800,600,0,полка\n'
r = s.upload_files([dict(name='materials_my.csv', content=mats2), dict(name='stock_my.csv', content=stock2), dict(name='orders_my.csv', content=orders2)])
check('5. материалы, склад и заказы загружены вместе; P9001 закрыт новым R901; validate.py 0 ошибок',
      s.plan.place.get('P9001', ('',))[0] == 'R901' and s.check['errors'] == 0 and s.check['missing'] == 0
      and {k['kind']: k['source'] for k in s.data_info()['kinds'] if not k.get('batch')}['stock'] == 'stock_my.csv',
      f"{len(r['files'])} файла, P9001 → {s.plan.place.get('P9001', ('NEW',))[0]}")
check('   перед заменой сделана резервная копия', any('stock_my.csv' in b['why'] for b in s.backups()))

# ---- 6. активный резерв нельзя потерять
o20 = s.order_card('O020', 'P0052')
s.reserve('P0052', next(c['id'] for c in o20['parts'][[p['part'] for p in o20['parts']].index('P0052')]['candidates']))
rem = s.reservations['P0052']['remnant']
before = digest()
e = rejected(lambda: s.upload_files([dict(name='orders_no52.csv', content='\n'.join(l for l in orders2.splitlines() if ',P0052,' not in l) + '\n')]))
check('6. заказы без детали с резервом P0052 — отклонены, резерв на месте',
      e and 'P0052' in e and 'резерв' in e and digest() == before and s.reservations['P0052']['status'] == 'reserved', (e or '')[:110])
e = rejected(lambda: s.upload_files([dict(name='stock_no.csv', content='\n'.join(l for l in stock2.splitlines() if not l.startswith(rem + ',')) + '\n')]))
check(f'   склад без зарезервированного {rem} — отклонён', e and rem in e and digest() == before)

# ---- 7. списанная позиция уходит в историю, а не теряется
s.use('P0052')
r = s.upload_files([dict(name='stock_after_cut.csv', content='\n'.join(l for l in stock2.splitlines() if not l.startswith(rem + ',')) + '\n')])
hist = json.load(open(os.path.join(app.STATE, 'written_off.json'), encoding='utf8'))
check('7. склад без списанного остатка принят; запись о списании — в истории', any(h['part'] == 'P0052' and h['remnant'] == rem for h in hist)
      and 'P0052' not in s.reservations, str(r['archived']))

# ---- 8. новая база знаний: цена, новый товар, удалённые правила
kb = json.loads(text('ksm_knowledge_base.json'))
for t in kb['товары']:
    if t['название'] == 'Стекло серое 8 мм':
        t['цена_за_м2_тг'] = 21000
kb['товары'].append({'id': 'zerkalo-test', 'название': 'Зеркало графит 4 мм', 'вид': 'material', 'цена_за_м2_тг': 17000, 'цена_листа_тг': None})
kb['правила'] = [x for x in kb['правила'] if 'Монтаж' not in x['правило'] and 'кромк' not in x['правило']]
kb['источник'] = 'прайс KSM от 01.12.2026 (тест)'
s.upload_files([dict(name='kb_dec.json', content=json.dumps(kb, ensure_ascii=False))])
a1 = s.ask('Сколько стоит стекло серое 8 мм за квадратный метр?')
check('8. новая цена из загруженной базы в ответе', '21 000' in a1['answer'] and not a1['handoff'], a1['answer'][:80])
q = s.quote('P0050') if s.d.P['P0050']['material_id'] == 'grey-8' else next(s.quote(p) for p in s.d.P if s.d.P[p]['material_id'] == 'grey-8')
check('   цена на карточке и источник — из новой базы', q['tariff'] == 21000 and 'kb_dec.json' == q['source_file'] and '01.12.2026' in q['source'], f"{q['tariff']} · {q['source_file']}")
a2 = s.ask('Почём зеркало графит 4 мм за м2?')
check('   новый товар отвечается по новой базе', '17 000' in a2['answer'], a2['answer'][:80])
a3 = s.ask('Вы установите перегородку у нас в офисе?')
check('   правило о монтаже удалено → к менеджеру, без старого текста', a3['handoff'] and 'не выполняет' not in a3['answer'], a3['answer'][:90])
a4 = s.ask('Евро-кромка зеркала 4 мм, 3 метра — сколько?')
check('   правило о кромке удалено → без старого тарифа 300 ₸', a4['handoff'] and '300' not in a4['answer'], a4['answer'][:90])
a5 = s.ask('Сколько стоит профиль ZX-9000?')
check('   неизвестный артикул → менеджеру', a5['handoff'], a5['answer'][:80])
a6 = s.ask('Сколько стоит стекло 8 мм?')
check('   неоднозначный запрос → уточняющий вопрос без одной цены', 'Уточните' in a6['answer'] or a6['handoff'], a6['answer'][:90])
s2 = app.Store(iters=3000)
check('   после перезапуска действует новая база и источник', '21 000' in s2.ask('Сколько стоит стекло серое 8 мм за м2?')['answer']
      and s2.cat.label == 'kb_dec.json')

# ---- 9. очередь «Требует ответа»
opened = [x for x in s2.queue if x['status'] == 'open']
check('9. вопросы без ответа записаны в очередь и сохранились после перезапуска', len(opened) == 3 and any('ZX-9000' in x['question'] for x in opened), f'{len(opened)} открытых')
s2.queue_done(opened[0]['id'])
check('   «Отметить обработанным» сохраняется', app.Store(iters=3000).queue[0]['status'] == 'done')
n_before = len(s2.queue)
r = s2.upload_files([dict(name='questions_open.csv', content=text('questions_open.csv')), dict(name='dialogs_open.csv', content=text('dialogs_open.csv'))])
ans = list(csv.DictReader(open(os.path.join(app.STATE, 'batch', 'answers.csv'), encoding='utf8')))
ver = list(csv.DictReader(open(os.path.join(app.STATE, 'batch', 'verdicts.csv'), encoding='utf8')))
check('   пакет вопросов и диалогов → answers.csv и verdicts.csv, очередь не пополняется',
      len(ans) == 18 and len(ver) == 8 and len(s2.queue) == n_before and r['batch']['questions']['to_manager'] > 0,
      f"answers {len(ans)}, verdicts {len(ver)}, к менеджеру {r['batch']['questions']['to_manager']}")

# ---- 10. заявки без метки
apps = list(csv.DictReader(io.StringIO(text('applications_open.csv'))))
hdr = [c for c in apps[0] if c != 'вернулся_за_60_дней']
s2.upload_files([dict(name='applications_work.csv', content=csv_text(hdr, [[a[c] for c in hdr] for a in apps[:260]]))])
check('10. заявки без метки: прогноз — моделью с открытого набора, это показано', 'открытый набор' in s2.model_source and len(s2.apps) == 260,
      s2.model_source)

# ---- 11. сброс к демоданным и восстановление копии
s2.reset_demo()
check('11. сброс: демоданные на месте, резервов нет, очередь сохранена', s2.cat.label.startswith('демоданные') and not s2.reservations and len(s2.queue) == n_before)
b = s2.restore()
check('   «Вернуть последнюю копию» возвращает рабочие файлы', 'kb_dec.json' == s2.cat.label and 'R901' in s2.d.S, b['why'])

# ---- 12. второй экземпляр и занятый порт
env = dict(os.environ, KSM_STATE=os.environ['KSM_STATE'])
busy = socket.socket(); busy.bind(('127.0.0.1', 0)); busy.listen(1)
port = busy.getsockname()[1]
p1 = subprocess.Popen([sys.executable, os.path.join(HERE, 'app.py'), '--port', str(port), '--iters', '3000'], env=env,
                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
ready, lines, t0 = None, [], time.time()
while time.time() - t0 < 120:
    line = p1.stdout.readline()
    lines.append(line)
    if line.startswith('Готово.'):
        ready = line
        break
used_port = int(json.load(open(os.path.join(app.STATE, 'server.json')))['port'])
check('12. порт занят другой программой — KSM сообщает и берёт следующий', ready and used_port == port + 1
      and any('занят другой программой' in l for l in lines), f'порт {used_port}')
p2 = subprocess.run([sys.executable, os.path.join(HERE, 'app.py'), '--port', str(port)], env=env, capture_output=True, text=True, timeout=30)
check('   второй запуск с тем же хранилищем не стартует второй сервер', p2.returncode == 0 and 'уже запущен' in p2.stdout, p2.stdout.strip()[:80])
ping = json.loads(urllib.request.urlopen(f'http://127.0.0.1:{used_port}/api/ping', timeout=5).read())
check('   первый экземпляр работает, данные не сброшены', ping['ready'] and 'R901' in app.Store(iters=3000).d.S)
p1.terminate(); p1.wait(10); busy.close()

print(f'ИТОГ: {N[0]} проверок, ' + ('все пройдены' if not FAILS else f'не прошли {len(FAILS)}: ' + '; '.join(FAILS)))
sys.exit(1 if FAILS else 0)
