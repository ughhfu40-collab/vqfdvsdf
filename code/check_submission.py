#!/usr/bin/env python3
"""Проверка комплекта закрытого прогона по разделу 5 ТЗ (форматы и правила), до отправки.

  python3 code/check_submission.py --dir closed_run --stock stock_closed_A.csv --orders orders_closed_A.csv \
      --questions questions_closed.csv --apps applications_closed.csv --dialogs dialogs_closed.csv

Печатает по строке на файл: OK или причину. Код выхода 1, если что-то не прошло.
"""
import argparse, csv, os, re, sys, importlib.util

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CATS = {'мебельная фабрика', 'дизайн-студия', 'строительная компания', 'окна и двери', 'магазин', 'торговый центр',
        'кафе или ресторан', 'салон', 'другое'}


def rd(p):
    with open(p, encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


def header(p):
    with open(p, encoding='utf-8-sig') as f:
        return next(csv.reader(f))


def check_buyers(path):
    rows = rd(path)
    errs = []
    if header(path) != ['name', 'city', 'category', 'url', 'why', 'source_url', 'score']:
        errs.append('колонки должны быть name,city,category,url,why,source_url,score')
    if len(rows) != 50:
        errs.append(f'строк {len(rows)}, нужно ровно 50')
    if len({r['name'].strip().lower() for r in rows}) != len(rows):
        errs.append('есть повторяющиеся name')
    ast = sum(r['city'].strip() == 'Астана' for r in rows)
    if ast < 30:
        errs.append(f'в Астане {ast}, нужно не меньше 30')
    cats = {r['category'] for r in rows}
    bad = cats - CATS
    if bad:
        errs.append('категории не из ТЗ: ' + ', '.join(sorted(bad)))
    if len(cats & CATS) < 5:
        errs.append(f'категорий {len(cats & CATS)}, нужно не меньше 5')
    for r in rows:
        if not r['url'].startswith('http') or not r['source_url'].startswith('http'):
            errs.append(f"{r['name']}: url и source_url должны быть ссылками")
        if not r['why'].strip():
            errs.append(f"{r['name']}: пустой why")
        try:
            if not 0 <= float(r['score']) <= 100:
                raise ValueError
        except ValueError:
            errs.append(f"{r['name']}: score от 0 до 100")
    return errs, f'{len(rows)} организаций, в Астане {ast}, категорий {len(cats)}'


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--dir', required=True)
    ap.add_argument('--stock', required=True)
    ap.add_argument('--orders', required=True)
    ap.add_argument('--questions', required=True)
    ap.add_argument('--apps', required=True)
    ap.add_argument('--dialogs', required=True)
    ap.add_argument('--materials', default=os.path.join(ROOT, 'data/open/materials.csv'))
    ap.add_argument('--buyers', default=os.path.join(ROOT, 'buyers_top50.csv'))
    a = ap.parse_args(argv)
    D = lambda n: os.path.join(a.dir, n)
    results = []

    def add(name, errs, info=''):
        results.append((name, errs, info))

    # buyers_top50.csv
    if os.path.exists(a.buyers):
        add('buyers_top50.csv', *check_buyers(a.buyers))
        buyers = {r['name'] for r in rd(a.buyers)}
    else:
        add('buyers_top50.csv', ['файла нет в корне проекта'])
        buyers = set()

    stock = {r['remnant_id']: r for r in rd(a.stock)}
    orders = rd(a.orders)
    mats = {m['material_id']: m for m in rd(a.materials)}
    # solution.csv
    used = set()
    p = D('solution.csv')
    if not os.path.exists(p):
        add('solution.csv', ['файла нет'])
    else:
        errs = []
        if header(p) != ['part_id', 'remnant_id', 'x_mm', 'y_mm', 'rot']:
            errs.append('колонки должны быть part_id,remnant_id,x_mm,y_mm,rot')
        sol = rd(p)
        ids = [r['part_id'] for r in sol]
        need = {o['part_id'] for o in orders}
        if set(ids) != need or len(ids) != len(set(ids)):
            errs.append(f'деталей в решении {len(set(ids))} из {len(need)}, повторов {len(ids) - len(set(ids))}')
        spec = importlib.util.spec_from_file_location('v', os.path.join(ROOT, 'data/open/validate.py'))
        v = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(v)
        P, M, ok, bad = v.check(list(stock.values()), orders, sol, list(mats.values()))
        if bad:
            errs.append(f'validate.py: ошибок {len(bad)}')
        tot = sum(int(o['длина_мм']) * int(o['ширина_мм']) for o in orders)
        cov = sum(int(P[q]['длина_мм']) * int(P[q]['ширина_мм']) for q in ok) / tot
        used = {r['remnant_id'] for r in sol if r['remnant_id'] != 'NEW'}
        add('solution.csv', errs, f'покрытие {cov:.2%}, ошибок validate.py {len(bad)}')
    # sale_cards.csv
    p = D('sale_cards.csv')
    if not os.path.exists(p):
        add('sale_cards.csv', ['файла нет'])
    else:
        errs = []
        if header(p) != ['remnant_id', 'title', 'price_tg', 'description', 'target_buyer', 'top3_buyers']:
            errs.append('колонки должны быть remnant_id,title,price_tg,description,target_buyer,top3_buyers')
        cards = rd(p)
        if len(cards) != 5:
            errs.append(f'карточек {len(cards)}, нужно 5')
        if len({c['remnant_id'] for c in cards}) != len(cards):
            errs.append('остатки в карточках повторяются')
        for c in cards:
            rid = c['remnant_id']
            if rid not in stock:
                errs.append(f'{rid}: нет на складе')
                continue
            if rid in used:
                errs.append(f'{rid}: использован в solution.csv')
            s = stock[rid]
            new = int(s['длина_мм']) * int(s['ширина_мм']) / 1e6 * int(mats[s['material_id']]['цена_нового_стекла_тг_за_м2'])
            try:
                share = float(c['price_tg']) / new
                if not 0.30 <= share <= 0.70:
                    errs.append(f'{rid}: цена {c["price_tg"]} = {share:.0%} нового куска, нужно 30–70 %')
            except ValueError:
                errs.append(f'{rid}: price_tg не число')
            names = [x.strip() for x in c['top3_buyers'].split(';') if x.strip()]
            if len(names) != 3 or len(set(names)) != 3:
                errs.append(f'{rid}: в top3_buyers нужно 3 разных названия через «;»')
            missing = [n for n in names if n not in buyers]
            if missing:
                errs.append(f'{rid}: нет в buyers_top50.csv: {"; ".join(missing)}')
            if not c['target_buyer'].strip() or not c['description'].strip():
                errs.append(f'{rid}: пустой target_buyer или description')
        add('sale_cards.csv', errs, f'{len(cards)} карточек')
    # answers.csv
    p = D('answers.csv')
    if not os.path.exists(p):
        add('answers.csv', ['файла нет'])
    else:
        q = [r['id'] for r in rd(a.questions)]
        ans = rd(p)
        errs = []
        if header(p) != ['id', 'answer']:
            errs.append('колонки должны быть id,answer')
        if sorted(r['id'] for r in ans) != sorted(q):
            errs.append(f'id ответов не совпадают с вопросами ({len(ans)} из {len(q)})')
        if any(not r['answer'].strip() for r in ans):
            errs.append('есть пустые ответы')
        add('answers.csv', errs, f'{len(ans)} ответов на {len(q)} вопросов')
    # picks.csv
    p = D('picks.csv')
    if not os.path.exists(p):
        add('picks.csv', ['файла нет'])
    else:
        apps = {r['app_id'] for r in rd(a.apps)}
        pk = [r['app_id'] for r in rd(p)]
        errs = []
        if header(p) != ['app_id']:
            errs.append('одна колонка app_id')
        if len(pk) != 25 or len(set(pk)) != 25:
            errs.append(f'нужно ровно 25 разных app_id, сейчас {len(set(pk))} из {len(pk)}')
        if set(pk) - apps:
            errs.append('есть app_id не из файла заявок: ' + ', '.join(sorted(set(pk) - apps)[:5]))
        add('picks.csv', errs, f'{len(set(pk))} разных заявок из {len(apps)}')
    # verdicts.csv
    p = D('verdicts.csv')
    if not os.path.exists(p):
        add('verdicts.csv', ['файла нет'])
    else:
        dl = [r['id'] for r in rd(a.dialogs)]
        vs = rd(p)
        errs = []
        if header(p) != ['id', 'verdict', 'correct']:
            errs.append('колонки должны быть id,verdict,correct')
        if sorted(r['id'] for r in vs) != sorted(dl):
            errs.append(f'id не совпадают с диалогами ({len(vs)} из {len(dl)})')
        for r in vs:
            if r['verdict'] not in ('OK', 'ERROR'):
                errs.append(f"{r['id']}: verdict только OK или ERROR")
            if r['verdict'] == 'ERROR' and not re.fullmatch(r'\d+(\.\d+)?', r['correct'].strip()):
                errs.append(f"{r['id']}: для ERROR нужна верная цена числом")
        add('verdicts.csv', errs, f"{len(vs)} вердиктов, ERROR: {sum(r['verdict'] == 'ERROR' for r in vs)}")

    bad = 0
    for name, errs, info in results:
        if errs:
            bad += 1
            print(f'[НЕ ПРОШЁЛ] {name}: ' + '; '.join(errs))
        else:
            print(f'[OK] {name}: {info}')
    print('ИТОГ: ' + ('комплект прошёл проверку' if not bad else f'не прошли {bad} из {len(results)}'))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
