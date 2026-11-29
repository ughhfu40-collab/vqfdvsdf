#!/usr/bin/env python3
"""Выгрузка пяти файлов закрытого прогона: solution.csv, sale_cards.csv, answers.csv, picks.csv, verdicts.csv.

Пример (открытые данные):
  python3 code/export.py --stock data/open/stock_open.csv --orders data/open/orders_open.csv \
     --questions data/open/questions_open.csv --apps data/open/applications_open.csv \
     --dialogs data/open/dialogs_open.csv --out closed_run_open
Закрытый прогон: те же ключи с файлами *_closed*.csv и --out closed_run.
"""
import argparse, contextlib, csv, io, json, os, shutil, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from engine import Data, Plan, solve, solve_material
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


FILES = ('solution.csv', 'sale_cards.csv', 'answers.csv', 'picks.csv', 'verdicts.csv')
CARD_COLS = ['remnant_id', 'title', 'price_tg', 'description', 'target_buyer', 'top3_buyers']


def _stage_and_promote(a, d, plan, pinned, buyers, fixed, tag, force=False):
    """Пишет полный комплект из пяти файлов в отдельную папку, проверяет его check_submission.py и только потом
    переносит в --out. Если проверка не прошла — в --out остаётся прежний полный проверенный комплект."""
    stage = os.path.join(a.out, f'.stage_{tag}')
    shutil.rmtree(stage, ignore_errors=True)
    os.makedirs(stage)
    plan.write_csv(os.path.join(stage, 'solution.csv'))
    cards = sale_cards(d, set(plan.assign), set(pinned.values()), buyers)  # из этого самого solution.csv
    write(os.path.join(stage, 'sale_cards.csv'), CARD_COLS, cards)
    for name, (header, rows) in fixed.items():
        write(os.path.join(stage, name), header, rows)
    from check_submission import main as check_main
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = check_main(['--dir', stage, '--stock', a.stock, '--orders', a.orders, '--questions', a.questions,
                         '--apps', a.apps, '--dialogs', a.dialogs, '--materials', a.materials, '--buyers', a.buyers])
    if rc and force:  # базовый комплект: лучше записать с предупреждением, чем оставить папку пустой
        for f in FILES:
            os.replace(os.path.join(stage, f), os.path.join(a.out, f))
        shutil.rmtree(stage, ignore_errors=True)
        return False, buf.getvalue()
    if rc:
        print(f'  комплект «{tag}» не прошёл проверку — оставляю прежний:', flush=True)
        print('\n'.join('    ' + l for l in buf.getvalue().splitlines() if 'НЕ ПРОШЁЛ' in l), flush=True)
        shutil.rmtree(stage, ignore_errors=True)
        return False, buf.getvalue()
    for f in ('sale_cards.csv', 'solution.csv', 'answers.csv', 'picks.csv', 'verdicts.csv'):
        os.replace(os.path.join(stage, f), os.path.join(a.out, f))  # та же файловая система: замена мгновенная
    shutil.rmtree(stage, ignore_errors=True)
    return True, buf.getvalue()


def _compose(d, best, pinned):
    assign, place = {}, {}
    for mid, (area, asg, pl) in best.items():
        assign.update(asg)
        place.update(pl)
    return Plan(d, assign, place, {'pinned': pinned})


def export_plans(d, pinned, a, t0, buyers, fixed):
    """1) Базовый план сида 1 — сразу полный проверенный комплект в --out (даже при крошечном бюджете: решатель
    отдаёт лучший план к сроку). 2) Улучшение до срока: каждый материал отдельно пересчитывается другими сидами
    с --improve-iters, по материалу берётся лучший вариант; новый комплект заменяет прежний, только если
    закрывает больше площади, проходит validate.py без ошибок и check_submission.py целиком."""
    validator = load_validator()
    tot = sum(d.area(o['part_id']) for o in d.orders) or 1
    deadline = t0 + a.budget
    seeds = [int(x) for x in str(a.seeds).split(',') if x.strip()]
    plan = solve(d, pinned=pinned, iters=a.iters, seed=seeds[0], deadline=deadline, anytime=True)
    area, bad = _safe(d, plan, validator)
    ok, log = _stage_and_promote(a, d, plan, pinned, buyers, fixed, f'seed{seeds[0]}', force=True)
    if not ok:
        print(log)
        raise SystemExit(f'ВНИМАНИЕ: пять файлов записаны в {a.out}, но комплект НЕ прошёл проверку — см. строки [НЕ ПРОШЁЛ] выше. '
                         'Исправьте входные файлы и запустите экспорт снова; если времени нет — сдавайте эти файлы.')
    print(f'  сид {seeds[0]}: покрытие {area / tot:.4%}, ошибок {len(bad)} — полный комплект записан '
          f'({time.monotonic() - t0:.0f} с)', flush=True)
    best_area, best_log = area, log
    best = {}
    for mid in sorted(d.mats):
        asg = {r: v for r, v in plan.assign.items() if d.S[r]['material_id'] == mid}
        pl = {p: v for p, v in plan.place.items() if d.P[p]['material_id'] == mid}
        best[mid] = (sum(d.area(p) for p in pl), asg, pl)
    for seed in seeds[1:]:
        if time.monotonic() > deadline:
            break
        improved = []
        for mid in sorted(d.mats):
            if time.monotonic() > deadline:
                break
            pm = {p: r for p, r in pinned.items() if d.P[p]['material_id'] == mid}
            try:
                asg, pl = solve_material(d, mid, pinned=pm, iters=a.improve_iters, seed=seed, deadline=deadline, anytime=True)
            except Exception as e:
                print(f'  сид {seed}, {mid}: сбой ({e}) — оставляю прежний вариант', flush=True)
                continue
            ar = sum(d.area(p) for p in pl)
            if ar > best[mid][0]:
                best[mid] = (ar, asg, pl)
                improved.append(mid)
        if not improved:
            continue
        cand = _compose(d, best, pinned)
        area, bad = _safe(d, cand, validator)
        if bad or area <= best_area:
            continue
        ok, log = _stage_and_promote(a, d, cand, pinned, buyers, fixed, f'seed{seed}')
        if ok:
            best_area, best_log, plan = area, log, cand
            print(f'  сид {seed}: лучше по {", ".join(improved)} → покрытие {area / tot:.4%} — комплект заменён '
                  f'({time.monotonic() - t0:.0f} с)', flush=True)
    if time.monotonic() > deadline:
        print(f'  срок --budget {a.budget:.0f} с — остаётся лучший проверенный комплект', flush=True)
    return plan, best_area / tot, best_log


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
    ap.add_argument('--iters', type=int, default=20000, help='итераций базового плана (сид 1)')
    ap.add_argument('--improve-iters', type=int, default=60000, help='итераций на материал при улучшении')
    ap.add_argument('--seeds', default='1,2,3,4,5,6,7,8', help='первый — базовый план, остальные — улучшение по материалам')
    ap.add_argument('--budget', type=float, default=600,
                    help='секунд на весь раскрой (монотонные часы); решатель возвращает лучший план к сроку')
    ap.add_argument('--crm', choices=['rule', 'model'], default='rule',
                    help='rule — опубликованное правило организаторов (по умолчанию), model — логистическая регрессия')
    ap.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    t0 = time.monotonic()

    d = Data(a.stock, a.orders, a.materials)
    pinned = json.load(open(a.reservations)) if a.reservations and os.path.exists(a.reservations) else {}
    pinned = {p: (r['remnant'] if isinstance(r, dict) else r) for p, r in pinned.items()}  # формат app.py или {part: remnant}
    pinned = {p: r for p, r in pinned.items() if p in d.P and r in d.S}
    buyers = load_buyers(a.buyers)
    if not buyers:
        print(f'ВНИМАНИЕ: нет {a.buyers} — колонка top3_buyers в sale_cards.csv будет пустой', file=sys.stderr)

    # Файлы, не зависящие от раскроя, — сразу (секунды)
    cat = Catalog(a.kb)
    qs = rd(a.questions)
    apps = rd(a.apps)
    picks = rule_pick(apps, 25) if a.crm == 'rule' else ReturnModel().fit(rd(a.train)).pick(apps, 25)
    vs, manual = [], []
    for x in rd(a.dialogs):
        v = check_dialog(cat, x['client'], x['manager'])
        vs.append(dict(id=x['id'], verdict=v['verdict'], correct=v['correct']))
        if v.get('status') == 'manual':
            manual.append(f"{x['id']} ({v['note']})")
    if manual:  # формат verdicts.csv не меняется; эти вердикты стоит перечитать глазами до сдачи
        print('verdicts.csv: на ручную проверку — ' + '; '.join(manual), flush=True)
    fixed = {'answers.csv': (['id', 'answer'], [dict(id=q['id'], answer=answer(cat, q['question'])) for q in qs]),
             'picks.csv': (['app_id'], [dict(app_id=x['app_id']) for x in picks]),
             'verdicts.csv': (['id', 'verdict', 'correct'], vs)}
    print(f'picks.csv: {a.crm} — ' + ('опубликованное правило: больше прошлых заявок, без жалобы, не M4, недавний контакт' if a.crm == 'rule' else 'модель'), flush=True)

    plan, cov, log = export_plans(d, pinned, a, t0, buyers, fixed)
    print('--- проверка комплекта (check_submission.py):')
    print(log, end='')
    print(f'готово за {time.monotonic() - t0:.0f} с → {a.out}/: solution.csv (покрытие {cov:.2%}), '
          f'sale_cards.csv (5), answers.csv ({len(qs)}), picks.csv (25), verdicts.csv ({len(vs)})')
    return 0


if __name__ == '__main__':
    sys.exit(main())
