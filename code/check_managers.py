#!/usr/bin/env python3
"""Независимый пересчёт показателей M1–M5 по файлу заявок и сверка с экраном «Проверка менеджеров».

Считает напрямую из CSV своими формулами (не через crm.py) и сравнивает с тем, что показывает запущенный KSM
(/api/managers), и с тем, какой файл в KSM загружен (/api/data).

  python3 code/check_managers.py data/closed/applications_closed.csv
  python3 code/check_managers.py data/closed/applications_closed.csv --url http://localhost:8001

Код выхода 0 — всё совпало; 1 — есть расхождение (строки «РАСХОЖДЕНИЕ»); 2 — KSM не отвечает.
"""
import argparse, csv, json, sys, urllib.request
from collections import defaultdict

LABEL = 'вернулся_за_60_дней'
# (ключ API, заголовок на экране, допуск: экран показывает проценты с 1 знаком, время — с 1 знаком, суммы — целые)
FIELDS = [('заявок', 'Заявок', 0), ('среднее_время_ответа_мин', 'Время ответа, мин', 0.06), ('конверсия', 'Конверсия', 0.0006),
          ('доля_вернувшихся_60д', 'Вернувшиеся за 60 дней', 0.0006), ('доля_повторных', 'Повторные', 0.0006),
          ('средний_чек_продажи', 'Средний чек (продажи)', 0.6), ('средняя_сумма_заявки', 'Средняя сумма заявки', 0.6),
          ('доля_жалоб', 'Жалобы', 0.0006), ('доля_со_скидкой', 'Скидки', 0.0006)]


def recompute(path):
    rows = list(csv.DictReader(open(path, encoding='utf-8-sig')))
    has_label = bool(rows) and LABEL in rows[0] and all((r.get(LABEL) or '').strip() != '' for r in rows)
    by = defaultdict(list)
    for r in rows:
        by[r['manager'].strip()].append(r)
    out = {}
    for m, L in by.items():
        n = len(L)
        sold = [int(r['сумма_тг']) for r in L if r['продано'].strip() == '1']
        out[m] = {
            'заявок': n,
            'среднее_время_ответа_мин': sum(int(r['ответ_через_мин']) for r in L) / n,
            'конверсия': sum(r['продано'].strip() == '1' for r in L) / n,
            'доля_вернувшихся_60д': sum(r[LABEL].strip() == '1' for r in L) / n if has_label else None,
            'доля_повторных': sum(int(r['прошлых_заявок']) > 0 for r in L) / n,
            'средний_чек_продажи': sum(sold) / len(sold) if sold else 0,
            'средняя_сумма_заявки': sum(int(r['сумма_тг']) for r in L) / n,
            'доля_жалоб': sum(r['жалоба'].strip() == '1' for r in L) / n,
            'доля_со_скидкой': sum(r['скидка'].strip() == '1' for r in L) / n,
        }
    return rows, has_label, out


def get(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        return json.loads(r.read().decode())


def fmt(k, v):
    if v is None:
        return '—'
    if k in ('заявок',):
        return str(v)
    if k in ('средний_чек_продажи', 'средняя_сумма_заявки'):
        return f'{v:,.0f}'.replace(',', ' ') + ' ₸'
    if k == 'среднее_время_ответа_мин':
        return f'{v:.1f}'.replace('.', ',')
    return f'{v * 100:.1f}'.replace('.', ',') + ' %'


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('csv', help='тот же файл заявок, что загружен в KSM')
    ap.add_argument('--url', default='http://localhost:8000')
    a = ap.parse_args(argv)
    rows, has_label, mine = recompute(a.csv)
    print(f'Файл: {a.csv} — {len(rows)} заявок, менеджеров {len(mine)}, колонка «{LABEL}»: '
          + ('есть' if has_label else 'НЕТ — доля вернувшихся не считается (на экране «нет данных» с пояснением; организаторы это допускают)'))
    try:
        screen = {r['manager']: r for r in get(a.url + '/api/managers')}
        data = get(a.url + '/api/data')
    except Exception as e:
        print(f'KSM не отвечает на {a.url} ({e}). Запустите KSM и повторите.')
        return 2
    apps = next(k for k in data['kinds'] if k['kind'] == 'applications')
    bad = []
    print(f"В KSM загружено: {apps['source']}, {apps['rows']} заявок, {apps['at']}")
    if apps['rows'] != len(rows):
        bad.append(f"в KSM {apps['rows']} заявок, в файле {len(rows)} — загружен другой файл?")
    if set(screen) != set(mine):
        bad.append(f"менеджеры на экране {sorted(screen)}, в файле {sorted(mine)}")
    print('\n' + 'Менеджер'.ljust(9) + ''.join(t[:14].rjust(15) for _, t, _ in FIELDS))
    for m in sorted(mine):
        print(m.ljust(9) + ''.join(fmt(k, mine[m][k]).rjust(15) for k, _, _ in FIELDS))
        s = screen.get(m, {})
        for k, title, tol in FIELDS:
            mv, sv = mine[m][k], s.get(k)
            if mv is None or sv is None:
                if (mv is None) != (sv is None):
                    bad.append(f'{m} «{title}»: пересчёт {fmt(k, mv)}, экран {fmt(k, sv)}')
            elif abs(mv - sv) > tol:
                bad.append(f'{m} «{title}»: пересчёт {fmt(k, mv)}, экран {fmt(k, sv)}')
    print()
    for b in bad:
        print('РАСХОЖДЕНИЕ: ' + b)
    print('ИТОГ: ' + ('экран «Проверка менеджеров» совпадает с независимым пересчётом по CSV' if not bad else f'расхождений {len(bad)}'))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
