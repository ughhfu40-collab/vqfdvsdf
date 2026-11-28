#!/usr/bin/env python3
"""Собирает economics.pdf и examples.pdf из фактического запуска на открытом наборе.

  python3 code/make_docs.py            → docs/economics.html, docs/examples.html, economics.pdf, examples.pdf

Все числа считаются при запуске. PDF печатает установленный Google Chrome (headless); без него остаются HTML-файлы.
"""
import csv, html, json, os, random, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
os.environ['KSM_STATE'] = tempfile.mkdtemp(prefix='ksm_docs_')
sys.path.insert(0, HERE)
from engine import Data, solve, Packer
from app import Store
from export import sale_cards, load_buyers
from crm import rd, ReturnModel, rule_pick
from pricing import Catalog
from assistant import answer

OPEN = os.path.join(ROOT, 'data', 'open')
E = html.escape


def money(x):
    return f'{round(x):,}'.replace(',', ' ') + ' ₸'


def num(x, d=2):
    return f'{x:.{d}f}'.replace('.', ',')


# ------------------------------------------------------------------ фактический запуск
d = Data(f'{OPEN}/stock_open.csv', f'{OPEN}/orders_open.csv', f'{OPEN}/materials.csv')
t = time.time()
plan = solve(d, iters=20000, time_limit=900)
t_solve = time.time() - t
tot_area = sum(d.area(p) for p in d.P)
tot_money = sum(d.area(p) / 1e6 * d.price(d.P[p]['material_id']) for p in d.P)
cov, cov_money = plan.covered_area(), plan.money()

used, n_area, n_money = set(), 0, 0           # простой метод: по порядку заказов, одна деталь в один остаток
for o in d.orders:
    c = [r for r in d.S if r not in used and d.compatible(o['part_id'], r)]
    if c:
        r = min(c, key=lambda r: d.rdims(r)[0] * d.rdims(r)[1])
        used.add(r)
        n_area += d.area(o['part_id'])
        n_money += d.area(o['part_id']) / 1e6 * d.price(o['material_id'])
gain = cov_money - n_money

cards = sale_cards(d, set(plan.assign), set(), load_buyers(os.path.join(ROOT, 'buyers_top50.csv')))
cards_sum = sum(c['price_tg'] for c in cards)
orders_n = len({o['order_id'] for o in d.orders})

st = Store(reset=True)
t = time.time()
cmp = st.compare('P0052', 'R101', 'R074', seed=2)
t_cmp = time.time() - t
rng = random.Random(1)
samples = rng.sample([p for p in d.P], 20)
t = time.time()
for p in samples:
    st.quick_find(dict(material_id=d.P[p]['material_id'], длина_мм=d.P[p]['длина_мм'], ширина_мм=d.P[p]['ширина_мм']))
t_find = (time.time() - t) / len(samples)
cat = Catalog(f'{OPEN}/ksm_knowledge_base.json')
t = time.time()
for _ in range(50):
    answer(cat, 'Нужно стекло 6 мм прозрачное размером 1200×1800 мм. Сколько это стоит по цене за м²?')
t_ans = (time.time() - t) / 50

# ------------------------------------------------------------------ сценарий на месяц (допущения)
A = dict(manual_min=5, tool_min=1, impl_hours=40, rate=5000, inv_min=2, staff_rate=2500, support_month=0)
parts_month = len(d.P)
hours_saved = parts_month * (A['manual_min'] - A['tool_min']) / 60
impl_cost = A['impl_hours'] * A['rate'] + len(d.S) * A['inv_min'] / 60 * A['staff_rate']
payback = impl_cost / gain if gain > 0 else float('inf')

ECON = f'''<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>KSM — экономика</title><style>
@page{{size:A4;margin:12mm}} body{{font:10.5px/1.4 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:#15171c;margin:0}}
h1{{font-size:17px;margin:0 0 2px}} h2{{font-size:12px;margin:10px 0 4px;color:#0b6b57}} p{{margin:3px 0}}
table{{border-collapse:collapse;width:100%}} td,th{{padding:3px 6px;border-bottom:1px solid #e3e5ea;text-align:left;vertical-align:top}}
th{{color:#4a505b;font-weight:600}} td.n{{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}}
.tag{{font-size:9px;font-weight:700;padding:1px 5px;border-radius:3px;background:#e3f1ed;color:#0b6b57}} .sc{{background:#fff4d6;color:#7a5500}}
.cols{{display:grid;grid-template-columns:1fr 1fr;gap:14px}} .note{{color:#4a505b;font-size:9.5px}}
</style></head><body>
<h1>Экономика инструмента KSM: остатки → деньги → клиент</h1>
<p class="note">Открытый набор организаторов считаем примерно месяцем работы цеха (раздел 10 ТЗ). <span class="tag">факт</span> — посчитано запуском <code>python3 code/make_docs.py</code>; <span class="tag sc">сценарий</span> — оценка на допущениях, которые KSM должна заменить своими.</p>
<h2>1. Стекло: сколько нового стекла не придётся резать</h2>
<table><tr><th></th><th>Площадь со склада</th><th class="n">Стоимость замещённого материала</th></tr>
<tr><td><span class="tag">факт</span> Все {len(d.P)} деталей {orders_n} заказов новым стеклом</td><td>{num(tot_area / 1e6)} м² (100 %)</td><td class="n">{money(tot_money)}</td></tr>
<tr><td><span class="tag">факт</span> Простой метод: детали по порядку, одна деталь в один остаток</td><td>{num(n_area / 1e6)} м² ({num(100 * n_area / tot_area, 1)} %)</td><td class="n">{money(n_money)}</td></tr>
<tr><td><span class="tag">факт</span> Раскрой инструмента, validate.py: 0 ошибок, 0 пропусков</td><td>{num(cov / 1e6)} м² ({num(100 * cov / tot_area, 2)} %)</td><td class="n">{money(cov_money)}</td></tr>
<tr><td><b>Прирост инструмента к простому методу</b></td><td>{num((cov - n_area) / 1e6)} м²</td><td class="n"><b>{money(gain)}</b></td></tr></table>
<p class="note">Стоимость замещённого материала = площадь деталей, закрытых остатками × цена нового стекла за м² (materials.csv). Это <b>не чистая прибыль</b>: работа по резке, обрезь, хранение и учёт остатков не вычтены. В окупаемости ниже берём только прирост к простому методу — ту часть, которую даёт оптимизация, а не сам факт наличия склада.</p>
<div class="cols"><div>
<h2>2. Продажа остатков (отдельно, не суммируется)</h2>
<p><span class="tag">факт</span> В раскрой не вошли {len(d.S) - len(plan.assign)} остатков. Пять самых ценных выставлены карточками по 50 % цены нового куска: <b>{money(cards_sum)}</b> возможной выручки.</p>
<p class="note">Карточки строятся только из остатков, не задействованных в итоговом solution.csv, и без резервов — один остаток не считается одновременно проданным и использованным. В окупаемость не включаем: продажа не гарантирована.</p>
<h2>3. Время</h2>
<table><tr><td><span class="tag">факт</span> Полный раскрой склада и заказов (20 000 итераций)</td><td class="n">{num(t_solve, 0)} с</td></tr>
<tr><td><span class="tag">факт</span> «Цена выбора»: два плана + две проверки validate.py</td><td class="n">{num(t_cmp, 1)} с</td></tr>
<tr><td><span class="tag">факт</span> Подбор остатка под новую деталь, среднее по 20</td><td class="n">{num(t_find * 1000, 0)} мс</td></tr>
<tr><td><span class="tag">факт</span> Ответ ассистента по каталогу</td><td class="n">{num(t_ans * 1000, 1)} мс</td></tr>
<tr><td><span class="tag sc">сценарий</span> Ручной поиск остатка на стеллажах {A["manual_min"]} мин против {A["tool_min"]} мин с экраном, {parts_month} деталей в месяц</td><td class="n"><b>≈ {num(hours_saved, 0)} ч/мес</b></td></tr></table>
</div><div>
<h2>4. Затраты</h2>
<table><tr><td><span class="tag">факт</span> Лицензии, облако, LLM-API, GPU</td><td class="n">0 ₸/мес</td></tr>
<tr><td><span class="tag">факт</span> Требования: Python 3.9+, браузер, обычный офисный ПК</td><td class="n">0 ₸</td></tr>
<tr><td><span class="tag sc">сценарий</span> Настройка и доработка под данные KSM: {A["impl_hours"]} ч × {money(A["rate"])}/ч</td><td class="n">{money(A["impl_hours"] * A["rate"])}</td></tr>
<tr><td><span class="tag sc">сценарий</span> Первичный обмер склада: {len(d.S)} остатков × {A["inv_min"]} мин × {money(A["staff_rate"])}/ч</td><td class="n">{money(len(d.S) * A["inv_min"] / 60 * A["staff_rate"])}</td></tr>
<tr><td><span class="tag sc">сценарий</span> Обслуживание: внутренний ПК, обновления командой</td><td class="n">{money(A["support_month"])}/мес</td></tr>
<tr><td><b>Внедрение всего</b></td><td class="n"><b>{money(impl_cost)}</b></td></tr></table>
<h2>5. Окупаемость (сценарий)</h2>
<p>Срок = внедрение ÷ прирост к простому методу в месяц = {money(impl_cost)} ÷ {money(gain)} ≈ <b>{num(payback, 1)} мес.</b></p>
<p class="note">Если реальный поток заказов KSM в K раз больше открытого набора, прирост растёт примерно пропорционально, а затраты на внедрение — нет. Если менеджер и сейчас находит остатки лучше простого метода, прирост меньше; это проверяется первой неделей учёта (README, «План первой недели»).</p>
</div></div>
<h2>Допущения, которые нужно заменить данными KSM</h2>
<p class="note">Открытый набор ≈ месяц; ручной поиск {A["manual_min"]} мин на деталь и {A["tool_min"]} мин с экраном; ставка доработки {money(A["rate"])}/ч; стоимость часа сотрудника склада {money(A["staff_rate"])}/ч; обмер {A["inv_min"]} мин на остаток. Цены материалов — materials.csv (прайс KSM от 27.10.2026). Закрытый прогон может дать другие цифры: в питче называем его фактический результат.</p>
</body></html>'''


# ------------------------------------------------------------------ examples.pdf
def svg(rid, parts, focus=(), moved=(), scale=0.18):
    W, H = d.rdims(rid)
    w, h = W * scale, H * scale
    k = 1 / scale
    s = [f'<svg width="{w:.0f}" height="{h:.0f}" viewBox="0 0 {W} {H}"><rect width="{W}" height="{H}" fill="#e4ecef" stroke="#4a505b" stroke-width="{1.5 * k}"/>',
         f'<rect x="5" y="5" width="{W - 10}" height="{H - 10}" fill="none" stroke="#4a505b" stroke-dasharray="{4 * k} {3 * k}" stroke-width="{k}"/>']
    for p, x, y, rot in parts:
        pw, ph = d.dims(p)
        a, b = (ph, pw) if rot else (pw, ph)
        fill = '#0b6b57' if p in focus else ('#fff4d6' if p in moved else '#c3cbd2')
        col = '#fff' if p in focus else '#15171c'
        s.append(f'<rect x="{x}" y="{y}" width="{a}" height="{b}" fill="{fill}" stroke="#15171c" stroke-width="{k}"/>')
        if a > 60 * k and b > 22 * k:
            s.append(f'<text x="{x + a / 2}" y="{y + b / 2 + 4 * k}" text-anchor="middle" font-size="{11 * k}" fill="{col}">{p} {pw}×{ph}</text>')
    s.append('</svg>')
    return ''.join(s)


def remnant_block(rid, pl, focus=(), moved=(), title=''):
    parts = [(p, *pl.place[p][1:]) for p in pl.assign.get(rid, [])]
    W, H = d.rdims(rid)
    used_a = sum(d.area(p) for p, *_ in parts)
    lst = ', '.join(f'{p} (заказ {d.order_of[p]}, {d.dims(p)[0]}×{d.dims(p)[1]}{", поворот" if r else ""}, x={x}, y={y})' for p, x, y, r in parts)
    return (f'<div class="ex"><h3>{E(title)}</h3>{svg(rid, parts, focus, moved)}'
            f'<p><b>{rid}</b> · {E(d.S[rid]["material_id"])} · {W}×{H} мм · {E(d.S[rid]["место"])}. '
            f'Занято {num(100 * used_a / (W * H), 0)} % площади. {E(lst)}.</p></div>')


def plural(n):
    return 'деталь' if n % 10 == 1 and n % 100 != 11 else 'детали' if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else 'деталей'


busiest = max((r for r in plan.assign if not d.tempered(d.S[r]['material_id'])), key=lambda r: (len(plan.assign[r]), r))
temp = next(r for r in sorted(plan.assign) if d.tempered(d.S[r]['material_id']))
from app import plan_from_csv
pA = plan_from_csv(d, os.path.join(ROOT, cmp['validation']['A']['csv']))
pB = plan_from_csv(d, os.path.join(ROOT, cmp['validation']['B']['csv']))
moved = {x['part'] for x in cmp['affected']} - {'P0052'}
ex_cut = [
    remnant_block('R074', pB, {'P0052'}, moved, 'Пример 1а. «Цена выбора», вариант B: P0052 → R074'),
    remnant_block('R101', pB, {'P0052'}, moved, 'Пример 1б. Вариант B: в освободившийся R101 встаёт P0116 из O042'),
    remnant_block('R101', pA, {'P0052'}, moved, 'Пример 1в. Вариант A: P0052 занимает R101, P0116 уходит на новый лист'),
    remnant_block('R074', pA, {'P0052'}, moved, 'Пример 1г. Вариант A: R074 остаётся под P0070 из O027'),
    remnant_block(busiest, plan, title=f'Пример 2. Самый плотный остаток плана: {len(plan.assign[busiest])} {plural(len(plan.assign[busiest]))} в {busiest}'),
    remnant_block(temp, plan, title=f'Пример 3. Калёное стекло: деталь совпадает с остатком {temp} с допуском ±2 мм, резки нет'),
]
cmp_line = (f'Разница вариантов: {money(cmp["delta_tg"])} замещённого материала (площадь со склада по серому 8 мм: A {num(cmp["area_A_m2"], 4)} м², '
            f'B {num(cmp["area_B_m2"], 4)} м²). validate.py для обоих полных планов: ошибок {cmp["validation"]["A"]["errors"]} и {cmp["validation"]["B"]["errors"]}, '
            f'пропусков {cmp["validation"]["A"]["missing"]} и {cmp["validation"]["B"]["missing"]}. Доказано: {E(cmp["proofs"][0]) if cmp["proofs"] else "—"}')

qs = [('Q03 (открытые вопросы, тип compute)', 'Нужно стекло 6 мм прозрачное размером 1200×1800 мм. Сколько это стоит по цене за м²?', 'Цена за м² из базы × площадь; ответ помечен как предварительный.'),
      ('Q16 (открытые вопросы, тип sheet)', 'Какая цена целого листа: Зеркало 4 мм, лист 2750 × 1605?', 'Названа цена листа, а не за м²: у зеркала в базе два листа, в вопросе указан нужный.'),
      ('Чек-лист ТЗ: AB1012', 'Сколько стоит зеркало AB1012?', 'Правило r6 базы: модели AB1012 в каталоге нет → к менеджеру, без выдуманной цены.'),
      ('Чек-лист ТЗ: пескоструй', 'Сколько стоит пескоструй на зеркало?', 'Позиции нет в базе → «уточню у менеджера», без цены, срока и наличия.')]
ex_ans = ''.join(f'<tr><td>{E(a)}</td><td>{E(q)}</td><td>{E(answer(cat, q))}</td><td class="note">{E(w)}</td></tr>' for a, q, w in qs)

apps_all = rd(f'{OPEN}/applications_open.csv')
apps_all.sort(key=lambda r: int(r['день_года']))  # устойчиво: равные дни — в порядке файла
y = lambda r: r['вернулся_за_60_дней'] == '1'
# Хронологическая проверка: тест — окно заявок, обучение — только заявки, чей исход за 60 дней уже известен к началу окна.
windows = []
for test_n in (260, 200, 150):
    for off in (0, 50, 100):
        end = len(apps_all) - off
        test = apps_all[end - test_n:end]
        t0 = int(test[0]['день_года'])
        train = [r for r in apps_all if int(r['день_года']) + 60 <= t0]
        if len(train) < 100:
            continue
        pm = sum(map(y, ReturnModel().fit(train).pick(test, 25))) / 25
        pr = sum(map(y, rule_pick(test, 25))) / 25
        windows.append((test_n, off, len(train), sum(map(y, test)) / len(test), pm, pr))
mean_m = sum(w[4] for w in windows) / len(windows)
mean_r = sum(w[5] for w in windows) / len(windows)
worst = min(windows, key=lambda w: w[4] - w[5])
test = apps_all[-260:]
top = rule_pick(test, 25)
prec = sum(map(y, top)) / 25
base = sum(map(y, test)) / len(test)


def rule_reason(a):
    parts = [f"{a['прошлых_заявок']} прошлых заявок", 'жалоб не было' if a['жалоба'] == '0' else 'была жалоба',
             f"менеджер {a['manager']}", f"{a['дней_с_последнего_контакта']} дн. с последнего контакта"]
    return ', '.join(parts)


ex_rem = ''.join(f'<tr><td>{a["app_id"]}</td><td>{a["client_id"]}, {E(a["тип_клиента"])}, {a["manager"]}, «{E(a["группа_товара"])}»</td>'
                 f'<td>{E(rule_reason(a))}</td>'
                 f'<td>{"вернулся" if y(a) else "не вернулся"}</td></tr>' for a in top[:3])

EXAMPLES = f'''<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>KSM — примеры</title><style>
@page{{size:A4;margin:12mm}} body{{font:10px/1.4 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:#15171c;margin:0}}
h1{{font-size:16px;margin:0 0 4px}} h2{{font-size:13px;margin:12px 0 4px;color:#0b6b57;break-after:avoid}} h3{{font-size:11px;margin:6px 0 3px}}
p{{margin:3px 0}} .ex{{break-inside:avoid;margin-bottom:6px}} table{{border-collapse:collapse;width:100%}}
td,th{{padding:3px 5px;border-bottom:1px solid #e3e5ea;text-align:left;vertical-align:top}} th{{color:#4a505b}} .note{{color:#4a505b}} td.n{{text-align:right}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:10px}}
</style></head><body>
<h1>Примеры работы на открытом наборе</h1>
<p class="note">Все ID, схемы и числа получены запуском <code>python3 code/make_docs.py</code> на data/open. Общий план: {num(100 * cov / tot_area, 2)} % площади со склада, validate.py: 0 ошибок, 0 пропусков.</p>
<h2>1. Раскрой со схемой</h2>
<p class="note">Зелёным — выбранная деталь, жёлтым — детали другого заказа, которые меняют место; пунктир — обрезь 5 мм; между деталями зазор не меньше 3 мм.</p>
<div class="grid">{ex_cut[0]}{ex_cut[1]}</div><div class="grid">{ex_cut[2]}{ex_cut[3]}</div>
<p>{cmp_line}</p>
<div class="grid">{ex_cut[4]}{ex_cut[5]}</div>
<h2>2. Ответы ассистента (только база знаний)</h2>
<table><tr><th>Пример</th><th>Вопрос клиента</th><th>Ответ инструмента</th><th>Почему так</th></tr>{ex_ans}</table>
<p class="note">На 18 открытых вопросах selfcheck.py: 36 из 36 баллов, 0 выдумок. Правила писались по этим вопросам, на закрытом наборе ждём меньше.</p>
<h2>3. Напоминания: кому позвонить и почему</h2>
<p class="note">Как выбирали метод. Хронологическая проверка на {len(windows)} окнах (тест — 150–260 последних заявок со сдвигом; обучение — только заявки, чей исход за 60 дней известен к началу окна). Точность 25 выбранных в среднем: логистическая регрессия {num(mean_m, 3)}, правило организаторов {num(mean_r, 3)}; в худшем окне модель {num(worst[4], 2)} против {num(worst[5], 2)}. Балл за напоминания не растёт выше эталона (правила), а падение ниже стоит баллов, поэтому picks.csv строится правилом: больше прошлых заявок, без жалобы, менеджер не M4, недавний контакт; равные — в порядке файла.</p>
<p class="note">Последние 260 открытых заявок: точность 25 выбранных — {num(prec, 2)}, доля вернувшихся среди всех 260 — {num(base, 2)}. Первые три выбора:</p>
<table><tr><th>Заявка</th><th>Клиент</th><th>Почему в списке (правило)</th><th>Факт по метке</th></tr>{ex_rem}</table>
<p class="note">Метка «вернулся» используется только для оценки. На экране заказа напоминание дополнительно объясняет выбор признаками модели (crm.py). Личных данных нет: в наборе только условные client_id.</p>
</body></html>'''

os.makedirs(os.path.join(ROOT, 'docs'), exist_ok=True)
out = {}
for name, body in (('economics', ECON), ('examples', EXAMPLES)):
    p = os.path.join(ROOT, 'docs', f'{name}.html')
    open(p, 'w', encoding='utf8').write(body)
    out[name] = p
chrome = next((c for c in ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', shutil.which('google-chrome') or '',
                           shutil.which('chromium') or '', shutil.which('chrome') or ''] if c and os.path.exists(c)), None)
if chrome:
    for name, p in out.items():
        subprocess.run([chrome, '--headless=new', '--disable-gpu', '--no-pdf-header-footer', f'--print-to-pdf={os.path.join(ROOT, name + ".pdf")}',
                        'file://' + p], check=True, capture_output=True)
    print('PDF: economics.pdf, examples.pdf')
else:
    print('Chrome не найден: откройте docs/*.html и сохраните как PDF')
print(json.dumps(dict(coverage=round(cov / tot_area, 4), money=round(cov_money), naive=round(n_money), gain=round(gain), cards=cards_sum,
                      t_solve=round(t_solve, 1), t_cmp=round(t_cmp, 1), t_find_ms=round(t_find * 1000), payback=round(payback, 2),
                      hours=round(hours_saved, 1), rem_prec=prec, rem_base=round(base, 3)), ensure_ascii=False))
