#!/usr/bin/env python3
"""Замер маршрута из записи: O002 → сравнение → поиск O023 → «Вопросы» и «Менеджеры» во время расчёта.

Повторяет запросы интерфейса к запущенному KSM и печатает задержки. Ничего не меняет в данных.

  python3 code/perf_route.py                 # KSM на http://localhost:8000
  python3 code/perf_route.py --url http://localhost:8001
"""
import argparse, json, threading, time, urllib.request


def call(base, path, body=None, timeout=300):
    t = time.monotonic()
    req = urllib.request.Request(base + path, json.dumps(body).encode() if body is not None else None,
                                 {'Content-Type': 'application/json'} if body is not None else {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode())
    return time.monotonic() - t, data


def pair(card):
    """Какую пару остатков сравнивает интерфейс: как main.js — базовый остаток и первый другой кандидат."""
    f = next(p for p in card['parts'] if p['part'] == card['focus'])
    c = [x['id'] for x in f['candidates']]
    if len(c) < 2:
        return f['part'], None, None
    A = f['baseline']['id'] if f.get('baseline') and f['baseline']['id'] in c else c[0]
    return f['part'], A, next(x for x in c if x != A)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--url', default='http://localhost:8000')
    ap.add_argument('--first', default='O002')
    ap.add_argument('--second', default='O023')
    a = ap.parse_args(argv)
    B = a.url
    out = {}
    out['заказ_1'], card = call(B, f'/api/order?id={a.first}')
    part, A, Bb = pair(card)
    res = {}

    def run_compare():
        res['t'], res['r'] = call(B, '/api/compare', dict(part=part, A=A, B=Bb, seed=1))
    th = threading.Thread(target=run_compare)
    t0 = time.monotonic()
    th.start()
    time.sleep(0.3)  # интерфейс уже показывает «Строю два плана…», менеджер жмёт дальше
    out['поиск_список_во_время'], _ = call(B, '/api/state')
    out['заказ_2_во_время'], _ = call(B, f'/api/order?id={a.second}')
    out['вопросы_во_время'], _ = call(B, '/api/queue')
    out['менеджеры_во_время'], _ = call(B, '/api/managers')
    th.join()
    out['сравнение'] = res['t']
    out['повтор_сравнения'], _ = call(B, '/api/compare', dict(part=part, A=A, B=Bb, seed=1))
    out['повтор_заказа_1'], _ = call(B, f'/api/order?id={a.first}')
    status = res['r'].get('status')
    print(f'{a.first}/{part}: сравнение {A} и {Bb} → {status}')
    for k, v in out.items():
        print(f'  {k:26s} {v * 1000:8.0f} мс')
    return out


if __name__ == '__main__':
    main()
