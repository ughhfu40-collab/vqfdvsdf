#!/usr/bin/env python3
"""Выгрузка пяти файлов закрытого прогона: solution.csv, sale_cards.csv, answers.csv, picks.csv, verdicts.csv.

Пример (открытые данные):
  python3 code/export.py --stock data/open/stock_open.csv --orders data/open/orders_open.csv \
     --questions data/open/questions_open.csv --apps data/open/applications_open.csv \
     --dialogs data/open/dialogs_open.csv --out closed_run_open
Закрытый прогон: те же ключи с файлами *_closed*.csv и --out closed_run.
"""
import argparse, csv, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from engine import Data, solve
from pricing import Catalog, fmt
from assistant import answer, check_dialog
from crm import rd, ReturnModel, rule_pick
from choice import load_validator

TARGET = {
    'mirror-4': ('салон', 'салоны красоты и барбершопы, мебельные фабрики: зеркала для рабочих мест и шкафов'),
    'clear-4': ('мебельная фабрика', 'мебельные фабрики: полки, фасады, стёкла для витрин'),
    'clear-6': ('мебельная фабрика', 'мебельные фабрики и магазины: полки, столешницы, витрины'),
    'clear-8': ('строительная компания', 'строительные и отделочные компании: перегородки, ограждения'),
    'grey-8': ('дизайн-студия', 'дизайн-студии и кафе: тонированные перегородки, столешницы'),
    'bronze-8': ('дизайн-студия', 'дизайн-студии и рестораны: декоративные перегородки и столешницы'),
    'temp-4': ('мебельная фабрика', 'мебельные фабрики: готовая калёная деталь под дверцу или полку (резать нельзя)'),
    'temp-6': ('окна и двери', 'компании «окна и двери», душевые: готовая калёная деталь (резать нельзя)'),
}
SALE_SHARE = 0.5  # 50 % стоимости такого же куска нового стекла (ТЗ: 30–70 %)


def load_buyers(path):
    if not os.path.exists(path):
        return []
    return rd(path)


def sale_cards(d, used_remnants, reserved, buyers, n=5):
    free = [r for r in d.S if r not in used_remnants and r not in reserved]

    def value(r):
        s = d.S[r]
        return int(s['длина_мм']) * int(s['ширина_мм']) / 1e6 * d.price(s['material_id'])
    free.sort(key=lambda r: (d.S[r]['дефект'] == '1', -value(r), r))
    cards = []
    for r in free[:n]:
        s = d.S[r]
        mid = s['material_id']
        W, H = int(s['длина_мм']), int(s['ширина_мм'])
        area = W * H / 1e6
        new_cost = area * d.price(mid)
        price = round(new_cost * SALE_SHARE)
        cat, who = TARGET.get(mid, ('другое', 'мастерские и частные мастера по стеклу'))
        ranked = sorted(buyers, key=lambda b: (-float(b.get('score') or 0), b['name']))
        top = [b['name'] for b in ranked if b.get('category') == cat][:3]
        top += [b['name'] for b in ranked if b['name'] not in top][:3 - len(top)]
        name = d.mats[mid]['название']
        desc = (f"{name}, {W}×{H} мм, {s['место']}. Цена {fmt(price)} ₸ = {int(SALE_SHARE * 100)} % от стоимости нового куска "
                f"({area:.2f} м² × {fmt(d.price(mid))} ₸/м² = {fmt(new_cost)} ₸).".replace(f'{area:.2f}', f'{area:.2f}'.replace('.', ','))
                + (' Есть дефект (скол), для премиум-изделий не подходит.' if s['дефект'] == '1' else '')
                + f' Кому: {who}.')
        cards.append(dict(remnant_id=r, title=f'Остаток: {name} {W}×{H} мм', price_tg=price, description=desc,
                          target_buyer=who, top3_buyers=';'.join(top)))
    return cards


def write(path, header, rows):
    with open(path, 'w', encoding='utf8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=header)
        w.writeheader()
        for r in rows:
            w.writerow({k: r[k] for k in header})


def _check(d, plan, validator):
    """validate.py для плана: (покрытая площадь, плохие детали)."""
    rows = [dict(part_id=p, remnant_id=r, x_mm=str(x), y_mm=str(y), rot=str(rot)) for p, r, x, y, rot in plan.rows()]
    P, M, ok, bad = validator.check(d.stock, d.orders, rows, list(d.mats.values()))
    return sum(d.area(q) for q in ok), sorted({b[0] for b in bad})


def _safe(d, plan, validator):
    """Детали, которые validate.py не принял, уходят на NEW: ошибка стоит −0,3 балла, NEW — ничего."""
    area, bad = _check(d, plan, validator)
    if bad:
        for p in bad:
            rid = plan.place.pop(p, (None,))[0]
            if rid in plan.assign and p in plan.assign[rid]:
                plan.assign[rid].remove(p)
                if not plan.assign[rid]:
                    del plan.assign[rid]
        print(f'  validate.py отклонил {len(bad)} деталей — они переведены на новый лист: {", ".join(bad[:10])}', flush=True)
        area, bad = _check(d, plan, validator)
    return area, bad


def best_plan(d, pinned, a, t0):
    """Базовый план (первый сид) сразу пишется в solution.csv; следующий сид заменяет его, только если проходит
    validate.py без ошибок и закрывает больше площади. Сбой или нехватка времени оставляют проверенный базовый план."""
    validator = load_validator()
    tot = sum(d.area(o['part_id']) for o in d.orders) or 1
    out = os.path.join(a.out, 'solution.csv')
    seeds = [int(x) for x in str(a.seeds).split(',') if x.strip()]
    best, best_area = None, -1
    for i, seed in enumerate(seeds):
        if i and time.time() - t0 > a.budget:
            print(f'  время на сиды вышло ({a.budget:.0f} с) — остаётся лучший проверенный план', flush=True)
            break
        try:
            plan = solve(d, pinned=pinned, iters=a.iters, seed=seed, time_limit=600)
            area, bad = _safe(d, plan, validator)
        except Exception as e:  # базовый план уже на диске
            if best is None:
                raise
            print(f'  сид {seed}: сбой ({e}) — оставляю проверенный план', flush=True)
            continue
        better = not bad and area > best_area
        print(f'  сид {seed}: покрытие {area / tot:.4%}, ошибок {len(bad)}' + (' — лучший, записан' if better else ''), flush=True)
        if better:
            best, best_area = plan, area
            plan.write_csv(out)
    if best is None:
        raise SystemExit('Не удалось построить план без ошибок validate.py')
    return best


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--stock', required=True)
    ap.add_argument('--orders', required=True)
    ap.add_argument('--questions', required=True)
    ap.add_argument('--apps', required=True, help='заявки, из которых выбрать 25 (в закрытом прогоне без метки)')
    ap.add_argument('--dialogs', required=True)
    ap.add_argument('--materials', default=os.path.join(ROOT, 'data/open/materials.csv'))
    ap.add_argument('--kb', default=os.path.join(ROOT, 'data/open/ksm_knowledge_base.json'))
    ap.add_argument('--train', default=os.path.join(ROOT, 'data/open/applications_open.csv'))
    ap.add_argument('--buyers', default=os.path.join(ROOT, 'buyers_top50.csv'))
    ap.add_argument('--reservations', default='', help='JSON {part_id: remnant_id} подтверждённых резервов')
    ap.add_argument('--iters', type=int, default=20000)
    ap.add_argument('--seeds', default='1,2,3,4', help='сиды раскроя по очереди; первый — базовый план, остальные заменяют его, только если лучше и проходят validate.py')
    ap.add_argument('--budget', type=float, default=900, help='секунд на перебор сидов (базовый план считается всегда)')
    ap.add_argument('--crm', choices=['rule', 'model'], default='rule',
                    help='rule — опубликованное правило организаторов (по умолчанию), model — логистическая регрессия')
    ap.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    t0 = time.time()

    d = Data(a.stock, a.orders, a.materials)
    pinned = json.load(open(a.reservations)) if a.reservations and os.path.exists(a.reservations) else {}
    pinned = {p: (r['remnant'] if isinstance(r, dict) else r) for p, r in pinned.items()}  # формат app.py или {part: remnant}
    pinned = {p: r for p, r in pinned.items() if p in d.P and r in d.S}
    plan = best_plan(d, pinned, a, t0)
    used = set(plan.assign)
    buyers = load_buyers(a.buyers)
    if not buyers:
        print(f'ВНИМАНИЕ: нет {a.buyers} — колонка top3_buyers в sale_cards.csv будет пустой', file=sys.stderr)
    cards = sale_cards(d, used, set(pinned.values()), buyers)
    write(os.path.join(a.out, 'sale_cards.csv'),
          ['remnant_id', 'title', 'price_tg', 'description', 'target_buyer', 'top3_buyers'], cards)

    cat = Catalog(a.kb)
    qs = rd(a.questions)
    write(os.path.join(a.out, 'answers.csv'), ['id', 'answer'], [dict(id=q['id'], answer=answer(cat, q['question'])) for q in qs])

    apps = rd(a.apps)
    picks = rule_pick(apps, 25) if a.crm == 'rule' else ReturnModel().fit(rd(a.train)).pick(apps, 25)
    write(os.path.join(a.out, 'picks.csv'), ['app_id'], [dict(app_id=x['app_id']) for x in picks])
    print(f'picks.csv: {a.crm} — ' + ('опубликованное правило: больше прошлых заявок, без жалобы, не M4, недавний контакт' if a.crm == 'rule' else 'модель'), flush=True)

    ds = rd(a.dialogs)
    vs = []
    for x in ds:
        v = check_dialog(cat, x['client'], x['manager'])
        vs.append(dict(id=x['id'], verdict=v['verdict'], correct=v['correct']))
    write(os.path.join(a.out, 'verdicts.csv'), ['id', 'verdict', 'correct'], vs)

    tot = sum(d.area(p) for p in d.P)
    from check_submission import main as check_main
    print('--- проверка комплекта (check_submission.py):')
    rc = check_main(['--dir', a.out, '--stock', a.stock, '--orders', a.orders, '--questions', a.questions,
                     '--apps', a.apps, '--dialogs', a.dialogs, '--materials', a.materials, '--buyers', a.buyers])
    print(f'готово за {time.time() - t0:.0f} с → {a.out}/: solution.csv (покрытие {plan.covered_area() / tot:.2%}), '
          f'sale_cards.csv ({len(cards)}), answers.csv ({len(qs)}), picks.csv (25), verdicts.csv ({len(vs)})')
    return rc


if __name__ == '__main__':
    sys.exit(main())
