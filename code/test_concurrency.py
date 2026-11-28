#!/usr/bin/env python3
"""Задержки и гонки: долгое сравнение не блокирует остальные запросы, одинаковый расчёт идёт один раз,
результат по устаревшему плану не кэшируется и не даёт зарезервировать.

  python3 code/test_concurrency.py
"""
import os, sys, json, tempfile, threading, time, subprocess, socket, urllib.request
os.environ['KSM_STATE'] = tempfile.mkdtemp(prefix='ksm_conc_')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import app

FAILS, N = [], [0]


def check(name, ok, info=''):
    N[0] += 1
    print(f"[{'OK ' if ok else 'НЕТ'}] {name}" + (f' — {info}' if info else ''))
    if not ok:
        FAILS.append(name)


s = app.Store(iters=3000)
d = s.d
# деталь с двумя кандидатами и базовым остатком
pid = next(p for p in d.P if (c := [r for r in d.S if d.compatible(p, r)]) and len(c) >= 2 and p in s.plan.place)
cands = [r for r in d.S if d.compatible(pid, r)]
A = s.plan.place[pid][0]
B = next(r for r in cands if r != A)

# 1. дедупликация: два одновременных одинаковых запроса — один расчёт
calls = [0]
orig = app.compare


def counting(*a, **k):
    calls[0] += 1
    time.sleep(0.5)  # чтобы второй запрос точно пришёл, пока первый считает
    return orig(*a, **k)


app.compare = counting
out = [None, None]
ts = [threading.Thread(target=lambda i=i: out.__setitem__(i, s.compare(pid, A, B, 60, 1))) for i in range(2)]
[t.start() for t in ts]
[t.join() for t in ts]
check('1. два одинаковых сравнения одновременно — один расчёт, один ответ', calls[0] == 1 and out[0] is out[1], f'расчётов {calls[0]}')

# 2. устаревший результат: пока считали, план изменился (резерв другой детали)
calls[0] = 0
other = next(p for p in d.P if p != pid and d.order_of[p] != d.order_of[pid] and p in s.plan.place)
started = threading.Event()


def slow(*a, **k):
    started.set()
    time.sleep(1.0)
    return orig(*a, **k)


app.compare = slow
res = {}
t = threading.Thread(target=lambda: res.setdefault('r', s.compare(pid, A, B, 60, 2)))
t.start()
started.wait(10)
with app.LOCK:
    s.reserve(other, s.plan.place[other][0])
t.join()
r = res['r']
check('2. сравнение, посчитанное по прежнему плану, помечено stale и не кэшируется',
      r.get('stale') is True and not any(k[0] == r['version'] and k[1] == pid and k[5] == 2 for k in s.compare_cache), f"версия {r['version']} → {s.version}")
err = None
try:
    if r['status'] != 'unavailable':
        s.reserve(pid, r['B'], r['validation']['B']['csv'], r['version'])
except ValueError as e:
    err = str(e)
check('   резерв по устаревшему сравнению отклонён', err and 'устарело' in err, err or 'резерв прошёл')
app.compare = orig

# 2б. отмена: менеджер ушёл к другому заказу — расчёт прерывается, результат не кэшируется
box = {}
t0 = time.monotonic()
tc = threading.Thread(target=lambda: box.setdefault('r', s.compare(pid, A, B, 60, 11)))
tc.start()
time.sleep(0.5)
n_cancel = s.cancel_compares(keep_part='другая-деталь')
tc.join()
el = time.monotonic() - t0
rc = box['r']
check('2б. отмена сравнения: остановлено быстро, помечено cancelled, не в кэше',
      n_cancel >= 1 and rc.get('cancelled') and el < 10 and not any(k[1] == pid and k[5] == 11 for k in s.compare_cache),
      f'{el:.1f} с, {rc.get("reason")}')

# 3. HTTP: пока идёт сравнение, заказы, список и разделы отвечают быстро (раньше ждали общий LOCK десятки секунд)
sock = socket.socket(); sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]; sock.close()
env = dict(os.environ)
p = subprocess.Popen([sys.executable, os.path.join(HERE, 'app.py'), '--port', str(port), '--iters', '3000'], env=env,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
base = f'http://127.0.0.1:{port}'
for _ in range(240):
    try:
        if json.loads(urllib.request.urlopen(base + '/api/ping', timeout=1).read())['ready']:
            break
    except Exception:
        pass
    time.sleep(0.5)


def call(path, body=None, timeout=300):
    t0 = time.monotonic()
    rq = urllib.request.Request(base + path, json.dumps(body).encode() if body is not None else None,
                                {'Content-Type': 'application/json'} if body is not None else {})
    with urllib.request.urlopen(rq, timeout=timeout) as rr:
        rr.read()
    return time.monotonic() - t0


# свежая пара, которой нет в кэше сервера: сравнение заведомо долгое (seed 7)
th = threading.Thread(target=lambda: res.__setitem__('cmp', call('/api/compare', dict(part=pid, A=A, B=B, seed=7, time_limit=60))))
th.start()
time.sleep(0.4)
waits = {k: call(path) for k, path in (('список заказов', '/api/state'), ('заказ', f"/api/order?id={d.order_of[other]}"),
                                       ('вопросы', '/api/queue'), ('менеджеры', '/api/managers'), ('данные', '/api/data'))}
th.join()
slowest = max(waits.values())
check('3. во время сравнения список, заказ, «Вопросы», «Менеджеры» и «Данные» отвечают быстрее 2 с',
      slowest < 2.0 and res['cmp'] > slowest, ', '.join(f'{k} {v * 1000:.0f} мс' for k, v in waits.items()) + f"; сравнение {res['cmp']:.1f} с")
p.terminate(); p.wait(10)

print(f'ИТОГ: {N[0]} проверок, ' + ('все пройдены' if not FAILS else f'не прошли {len(FAILS)}: ' + '; '.join(FAILS)))
sys.exit(1 if FAILS else 0)
