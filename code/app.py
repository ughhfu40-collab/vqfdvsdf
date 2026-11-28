#!/usr/bin/env python3
"""Локальный сервер KSM: экран заказа («Цена выбора», «Откуда взялась цена»), показатели M1–M5, склад.

Запуск:  python3 code/app.py         → http://localhost:8000
Только стандартная библиотека Python 3.10+. Аккаунты, платные API и GPU не нужны.
"""
import csv, filecmp, hashlib, io, json, os, shutil, sys, threading, time, argparse
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from engine import Data, Plan, Packer, solve
from pricing import Catalog, material_cost, fmt
from crm import rd, manager_stats, ReturnModel
from choice import compare, load_validator, validate_plan
import second_life
from export import sale_cards, load_buyers
from assistant import answer as kb_answer
from csvcheck import parse as parse_csv, CsvError

OPEN = os.path.join(ROOT, 'data', 'open')
STATE = os.environ.get('KSM_STATE', os.path.join(ROOT, 'data', 'state'))
ITERS = 20000          # тот же лимит, что и в export.py → план на экране совпадает с solution.csv
GROUP = {'mirror-4': 'зеркала', 'temp-4': 'калёное', 'temp-6': 'калёное'}
LOCK = threading.RLock()


def h(*paths_or_text):
    m = hashlib.sha1()
    for x in paths_or_text:
        m.update(open(x, 'rb').read() if os.path.exists(x) else str(x).encode())
    return m.hexdigest()[:12]


def plan_from_csv(d, path):
    assign, place = {}, {}
    for r in rd(path):
        rid = r['remnant_id'].strip()
        if rid.upper() == 'NEW' or not rid:
            continue
        x = int(float(r['x_mm'])) if r['x_mm'] else 0
        y = int(float(r['y_mm'])) if r['y_mm'] else 0
        rot = int(float(r['rot'])) if r['rot'] else 0
        assign.setdefault(rid, []).append(r['part_id'])
        place[r['part_id']] = (rid, x, y, rot)
    return Plan(d, assign, place)


class Store:
    """Состояние инструмента: склад, заказы, резервы и проверенный базовый план."""

    def __init__(self, iters=ITERS, reset=False):
        self.iters = iters
        os.makedirs(STATE, exist_ok=True)
        for name in ('stock.csv', 'orders.csv'):
            p = os.path.join(STATE, name)
            if reset or not os.path.exists(p):
                shutil.copy(os.path.join(OPEN, name.replace('.csv', '_open.csv')), p)
        self.res_path = os.path.join(STATE, 'reservations.json')
        if reset or not os.path.exists(self.res_path):
            json.dump({}, open(self.res_path, 'w'))
        mats = {m['material_id'] for m in rd(os.path.join(OPEN, 'materials.csv'))}
        for kind in ('stock', 'orders'):
            try:
                parse_csv(kind, open(os.path.join(STATE, f'{kind}.csv'), encoding='utf8').read(), mats)
            except CsvError as e:
                raise SystemExit(f'Сохранённый файл data/state/{kind}.csv не проходит проверку: {e} '
                                 'Запустите с --reset, чтобы вернуть открытый набор.')
        self.cat = Catalog(os.path.join(OPEN, 'ksm_knowledge_base.json'))
        self.apps = rd(os.path.join(OPEN, 'applications_open.csv'))
        self.model = ReturnModel().fit(self.apps)
        self.validator = load_validator()
        self.compare_cache = {}
        self.demo_cfg = json.load(open(os.path.join(ROOT, 'data', 'demo_case.json'), encoding='utf8'))
        self.reload()

    @property
    def demo(self):
        """Демо-случай, только если его деталь и оба остатка есть в текущих данных и допустимы."""
        dm, d = self.demo_cfg, self.d
        ok = dm['part'] in d.P and all(r in d.S and d.compatible(dm['part'], r) for r in (dm['A'], dm['B']))
        return dm if ok else None

    def first_order(self):
        return self.d.orders[0]['order_id'] if self.d.orders else None

    # ------------------------------------------------------------ данные и план
    @property
    def reservations(self):
        return json.load(open(self.res_path, encoding='utf8'))

    def save_res(self, r):
        json.dump(r, open(self.res_path, 'w', encoding='utf8'), ensure_ascii=False, indent=1)

    def pinned(self):
        return {p: v['remnant'] for p, v in self.reservations.items()}

    def reload(self):
        self.d = Data(os.path.join(STATE, 'stock.csv'), os.path.join(STATE, 'orders.csv'), os.path.join(OPEN, 'materials.csv'))
        self.packer = Packer(self.d)
        res = {p: v for p, v in self.reservations.items() if p in self.d.P and v['remnant'] in self.d.S}
        self.save_res(res)
        key = h(os.path.join(STATE, 'stock.csv'), os.path.join(STATE, 'orders.csv'), json.dumps(self.pinned(), sort_keys=True), self.iters)
        self.plan_path = os.path.join(STATE, f'plan_{key}.csv')
        if os.path.exists(self.plan_path):
            self.plan = plan_from_csv(self.d, self.plan_path)
        else:
            t = time.time()
            print(f'Считаю базовый раскрой ({self.iters} итераций)…', flush=True)
            self.plan = solve(self.d, pinned=self.pinned(), iters=self.iters, time_limit=900, packer=self.packer)
            print(f'  готово за {time.time() - t:.0f} с', flush=True)
        self.check = validate_plan(self.d, self.plan, self.plan_path, self.validator)

    def adopt(self, plan_csv):
        """Принять уже проверенный план сравнения как базовый (после резерва)."""
        key = h(os.path.join(STATE, 'stock.csv'), os.path.join(STATE, 'orders.csv'), json.dumps(self.pinned(), sort_keys=True), self.iters)
        dst = os.path.join(STATE, f'plan_{key}.csv')
        shutil.copy(os.path.join(ROOT, plan_csv), dst)
        self.reload()

    # ------------------------------------------------------------ карточка заказа
    def remnant_view(self, rid, plan=None):
        plan = plan or self.plan
        s = self.d.S[rid]
        res = self.reservations
        return dict(id=rid, place=s['место'], size=self.d.rdims(rid), material=s['material_id'], defect=s['дефект'] == '1',
                    age=int(s['возраст_дней']),
                    parts=[dict(part=p, order=self.d.order_of[p], x=plan.place[p][1], y=plan.place[p][2], rot=plan.place[p][3],
                                size=self.d.dims(p)) for p in plan.assign.get(rid, [])],
                    reserved=[dict(part=p, order=v['order'], status=v['status']) for p, v in res.items() if v['remnant'] == rid])

    def quote(self, pid):
        d = self.d
        p = d.P[pid]
        mid = p['material_id']
        w, hh = d.dims(pid)
        q = self.cat.quote_area(d.mats[mid]['название'], w, hh, lookup='material')
        q['material_name'] = d.mats[mid]['название']
        q['ksm'] = dict(source='materials.csv', tariff=d.price(mid), unit='тг/м²', area_m2=round(w * hh / 1e6, 4),
                        cost=round(material_cost(w * hh, d.price(mid))),
                        formula=f"{w} × {hh} мм ÷ 1 000 000 = {w * hh / 1e6:.2f} м² × {fmt(d.price(mid))} ₸/м² = {fmt(material_cost(w * hh, d.price(mid)))} ₸".replace('.', ','))
        return q

    def reminder(self, mid, offer_rid=None):
        group = GROUP.get(mid, 'стекло')
        last = {}
        for a in self.apps:
            if a['группа_товара'] == group and (a['client_id'] not in last or int(a['день_года']) > int(last[a['client_id']]['день_года'])):
                last[a['client_id']] = a
        if not last:
            return None
        best = sorted(last.values(), key=lambda a: (-self.model.score(a), a['app_id']))[:3]
        out = []
        for a in best:
            out.append(dict(client=a['client_id'], app=a['app_id'], type=a['тип_клиента'], manager=a['manager'], group=group,
                            score=round(self.model.score(a), 2), reasons=self.model.reasons(a)))
        return dict(group=group, clients=out, offer=offer_rid)

    def order_card(self, oid, focus=None):
        d = self.d
        parts = [p for p in d.P if d.order_of[p] == oid]
        if not parts:
            return None
        if focus not in parts:
            focus = next((p for p in parts if len([r for r in d.S if d.compatible(p, r)]) >= 2), parts[0])
        res = self.reservations
        out = []
        for pid in parts:
            p = d.P[pid]
            base = self.plan.place.get(pid)
            cands = [r for r in d.S if d.compatible(pid, r)]
            out.append(dict(part=pid, size=d.dims(pid), material=p['material_id'], material_name=d.mats[p['material_id']]['название'],
                            premium=p['премиум'] == '1', type=p['тип_изделия'], tempered=d.tempered(p['material_id']),
                            baseline=(self.remnant_view(base[0]) | dict(x=base[1], y=base[2], rot=base[3])) if base else None,
                            candidates=[self.remnant_view(r) for r in cands],
                            reservation=res.get(pid), quote=self.quote(pid)))
        mid = d.P[focus]['material_id']
        offer = self.offer_for(mid)
        ok = [x for x in out if x['quote']['status'] == 'ok']
        bad = [x for x in out if x['quote']['status'] != 'ok']
        lines = [f"{x['material_name']} {x['size'][0]}×{x['size'][1]} мм — {fmt(x['quote']['price'])} ₸" for x in ok]
        answer = 'Здравствуйте! '
        if ok:
            answer += ('Предварительно: ' + '; '.join(lines) +
                       (f". Итого {fmt(sum(x['quote']['price'] for x in ok))} ₸" if len(ok) > 1 else '') + '. ')
        if bad:
            answer += ('Цену на ' + ', '.join(f"«{x['material_name']}»" for x in bad) +
                       ' уточню у менеджера: в базе два листа с разной ценой. ' if any('неоднознач' in x['quote']['note'] for x in bad)
                       else 'Цену на ' + ', '.join(f"«{x['material_name']}»" for x in bad) + ' уточню у менеджера. ')
        answer += 'Окончательную стоимость подтвердит менеджер.'
        return dict(order=oid, focus=focus, parts=out, client_answer=answer,
                    reminder=self.reminder(mid, offer['remnant_id'] if offer else None), offer=offer, plan_check=self.check)

    def offer_for(self, mid):
        """Свободный остаток того же материала (не в плане, без резерва) — что предложить клиенту из напоминания."""
        used = set(self.plan.assign) | {v['remnant'] for v in self.reservations.values()}
        free = [r for r in self.d.S if r not in used and self.d.S[r]['material_id'] == mid]
        if not free:
            return None
        cards = sale_cards(self.d, used, set(), [], n=len(self.d.S))
        return next((c for c in cards if c['remnant_id'] in free), None)

    def sale_cards(self):
        used = set(self.plan.assign)
        reserved = {v['remnant'] for v in self.reservations.values()}
        return sale_cards(self.d, used, reserved, load_buyers(os.path.join(ROOT, 'buyers_top50.csv')))

    # ------------------------------------------------------------ действия
    def compare(self, pid, A, B, time_limit=60.0, seed=1):
        key = (h(self.plan_path), json.dumps(self.reservations, sort_keys=True), pid, A, B, time_limit, seed)
        if key in self.compare_cache:
            return self.compare_cache[key]
        res = self.reservations
        pinned = {p: v['remnant'] for p, v in res.items() if p != pid}
        reserved_other = {v['remnant'] for p, v in res.items() if p != pid and self.d.order_of.get(p) != self.d.order_of[pid]}
        # остаток, зарезервированный под другой заказ, нельзя предлагать; детали этого заказа держим
        excluded = {r for r in reserved_other if r not in (A, B)} | ({A, B} & reserved_other)
        pinned = {p: r for p, r in pinned.items() if r not in excluded}
        r = compare(self.d, self.plan, pid, A, B, pinned=pinned, excluded=excluded, iters=self.iters, seed=seed, time_limit=time_limit,
                    validator=self.validator, packer=self.packer, out_dir=os.path.join(ROOT, 'out', 'choice'))
        if r['status'] != 'unavailable':
            r['views'] = {tag: {rid: self.remnant_view_from_csv(rid, r['validation'][tag]['csv']) for rid in r['remnants']}
                          for tag in ('A', 'B')}
        r['base_check'] = self.check
        self.compare_cache[key] = r
        return r

    def remnant_view_from_csv(self, rid, rel):
        return self.remnant_view(rid, plan_from_csv(self.d, os.path.join(ROOT, rel)))

    def reserve(self, pid, rid, plan_csv=None):
        d = self.d
        if pid not in d.P or rid not in d.S:
            raise ValueError('нет такой детали или остатка')
        res = self.reservations
        for p, v in res.items():
            if v['remnant'] == rid and d.order_of[p] != d.order_of[pid]:
                raise ValueError(f'остаток {rid} уже зарезервирован под заказ {v["order"]}')
        if not d.compatible(pid, rid):
            raise ValueError(f'деталь {pid} не помещается в {rid} по правилам раскроя')
        old = res.get(pid)
        if old and old['status'] == 'used':
            if old['remnant'] == rid:
                return old  # повторный клик: остаток уже списан, статус сохраняем
            raise ValueError(f'под деталь {pid} уже списан остаток {old["remnant"]}: выбрать другой нельзя')
        if old and old['remnant'] == rid:
            return old  # повторный клик по тому же резерву
        res[pid] = dict(remnant=rid, order=d.order_of[pid], status='reserved', at=time.strftime('%Y-%m-%d %H:%M'))
        self.save_res(res)
        if plan_csv:
            self.adopt(plan_csv)
        else:
            self.reload()
        return res[pid]

    def use(self, pid):
        res = self.reservations
        if pid not in res:
            raise ValueError('сначала подтвердите выбор (резерв)')
        if res[pid]['status'] == 'used':
            return res[pid]  # повторное списание ничего не меняет
        res[pid]['status'] = 'used'
        res[pid]['used_at'] = time.strftime('%Y-%m-%d %H:%M')
        self.save_res(res)
        return res[pid]

    def unreserve(self, pid):
        res = self.reservations
        if pid in res and res[pid]['status'] == 'used':
            raise ValueError('остаток уже списан: отменить нельзя')
        res.pop(pid, None)
        self.save_res(res)
        self.reload()

    # ------------------------------------------------------------ новая деталь (сценарий ТЗ) и вопрос клиента
    def _new_part_fields(self, f):
        mid = f.get('material_id')
        if mid not in self.d.mats:
            raise ValueError('выберите материал из списка')
        try:
            L, W = int(f.get('длина_мм')), int(f.get('ширина_мм'))
        except (TypeError, ValueError):
            raise ValueError('длина и ширина — целые миллиметры, например 900 и 670')
        if L <= 0 or W <= 0:
            raise ValueError('длина и ширина должны быть больше нуля')
        L, W = max(L, W), min(L, W)
        return mid, L, W, '1' if str(f.get('премиум')) in ('1', 'true', 'on') else '0'

    def _with_temp_part(self, mid, L, W, prem, pid='__new__', oid='__new__'):
        row = dict(order_id=oid, part_id=pid, material_id=mid, длина_мм=str(L), ширина_мм=str(W), премиум=prem, тип_изделия='деталь')
        self.d.P[pid] = row
        self.d.order_of[pid] = oid
        return row

    def _drop_temp_part(self, pid='__new__'):
        self.d.P.pop(pid, None)
        self.d.order_of.pop(pid, None)
        self.packer.cache = {k: v for k, v in self.packer.cache.items() if pid not in k[1]}

    def quick_find(self, f):
        """Подбор остатка под новую деталь при текущем проверенном плане: деталь должна поместиться
        к уже запланированным деталям остатка. Ничего не записывает."""
        mid, L, W, prem = self._new_part_fields(f)
        d, res = self.d, self.reservations
        busy = {v['remnant'] for v in res.values() if v['status'] == 'used'}
        self._with_temp_part(mid, L, W, prem)
        try:
            opts, displace = [], []
            reserved = {v['remnant'] for v in res.values()}
            for rid in d.S:
                if rid in busy or not d.compatible('__new__', rid):
                    continue
                parts = list(self.plan.assign.get(rid, []))
                pl = self.packer.pack(rid, parts + ['__new__'])
                if pl is None:
                    if rid not in reserved:
                        alone = self.packer.pack(rid, ['__new__'])
                        if alone is not None:
                            Wr, Hr = d.rdims(rid)
                            displace.append(dict(id=rid, place=d.S[rid]['место'], size=[Wr, Hr],
                                                 lost=[dict(part=p, order=d.order_of[p], size=list(d.dims(p))) for p in parts],
                                                 lost_m2=round(sum(d.area(p) for p in parts) / 1e6, 3),
                                                 lost_tg=round(sum(material_cost(d.area(p), d.price(mid)) for p in parts))))
                    continue
                Wr, Hr = d.rdims(rid)
                left = (Wr - 10) * (Hr - 10) - sum(d.area(p) for p in parts) - L * W
                view = dict(id=rid, place=d.S[rid]['место'], size=[Wr, Hr], defect=d.S[rid]['дефект'] == '1',
                            parts=[dict(part=('новая' if p == '__new__' else p), order=('новый заказ' if p == '__new__' else d.order_of[p]),
                                        x=x, y=y, rot=rot, size=list(d.dims(p))) for p, (x, y, rot) in pl.items()],
                            shared=len(parts), leftover_m2=round(left / 1e6, 3))
                opts.append(view)
            opts.sort(key=lambda o: (o['leftover_m2'], o['id']))
            displace.sort(key=lambda o: (o['lost_m2'], o['id']))
            q = self.cat.quote_area(d.mats[mid]['название'], L, W, lookup='material')
            ksm = round(material_cost(L * W, d.price(mid)))
        finally:
            self._drop_temp_part()
        return dict(material_id=mid, material_name=d.mats[mid]['название'], size=[L, W], premium=prem == '1',
                    status='ok' if opts else 'new', best=opts[0] if opts else None, options=opts[:5], quote=q, ksm_cost=ksm,
                    displace=displace[:3],
                    reason=None if opts else 'Подходящего остатка нет: ни один остаток этого материала не вмещает деталь '
                                             'с обрезью 5 мм и зазором 3 мм рядом с уже запланированными деталями.')

    def quick_confirm(self, f):
        """Добавляет деталь новым заказом и резервирует выбранный остаток (или оставляет NEW).
        План меняется только в этом остатке; итог проверяется validate.py, при ошибке всё откатывается."""
        mid, L, W, prem = self._new_part_fields(f)
        rid = f.get('remnant') or None
        d = self.d
        nums = [int(o['order_id'][1:]) for o in d.orders if o['order_id'][1:].isdigit()]
        pnums = [int(p[1:]) for p in d.P if p[1:].isdigit()]
        oid, pid = f'O{(max(nums) if nums else 0) + 1:03d}', f'P{(max(pnums) if pnums else 0) + 1:04d}'
        orders_p = os.path.join(STATE, 'orders.csv')
        backup = {p: open(p, 'rb').read() for p in (orders_p, self.res_path)}
        try:
            self._with_temp_part(mid, L, W, prem, pid, oid)
            assign = {r: list(v) for r, v in self.plan.assign.items()}
            place = dict(self.plan.place)
            if rid:
                if rid not in d.S or not d.compatible(pid, rid):
                    raise ValueError(f'деталь не помещается в {rid} по правилам раскроя')
                if any(v['remnant'] == rid and v['status'] == 'used' for v in self.reservations.values()):
                    raise ValueError(f'остаток {rid} уже списан')
                pl = self.packer.pack(rid, assign.get(rid, []) + [pid])
                if pl is None and str(f.get('displace')) in ('1', 'true'):
                    if any(v['remnant'] == rid for v in self.reservations.values()):
                        raise ValueError(f'остаток {rid} зарезервирован под другой заказ')
                    for p in assign.get(rid, []):
                        place.pop(p, None)          # вытесненные детали уходят на новый лист
                    assign[rid] = []
                    pl = self.packer.pack(rid, [pid])
                if pl is None:
                    raise ValueError(f'деталь не помещается в {rid} рядом с запланированными деталями — подберите заново')
                assign[rid] = list(pl)
                for p, (x, y, rot) in pl.items():
                    place[p] = (rid, x, y, rot)
            text = open(orders_p, encoding='utf8').read()
            with open(orders_p, 'a', encoding='utf8', newline='') as fh:
                if not text.endswith('\n'):
                    fh.write('\n')
                csv.writer(fh).writerow([oid, pid, mid, L, W, prem, 'деталь'])
            if rid:
                res = self.reservations
                res[pid] = dict(remnant=rid, order=oid, status='reserved', at=time.strftime('%Y-%m-%d %H:%M'))
                self.save_res(res)
            self._drop_temp_part(pid)
            self.d = Data(os.path.join(STATE, 'stock.csv'), orders_p, os.path.join(OPEN, 'materials.csv'))
            key = h(os.path.join(STATE, 'stock.csv'), orders_p, json.dumps(self.pinned(), sort_keys=True), self.iters)
            Plan(self.d, assign, place).write_csv(os.path.join(STATE, f'plan_{key}.csv'))
            self.compare_cache.clear()
            self.reload()
            if self.check['errors'] or self.check['missing']:
                raise ValueError(f"план не прошёл validate.py (ошибок {self.check['errors']}, пропусков {self.check['missing']})")
        except Exception:
            self._drop_temp_part(pid)
            for p, b in backup.items():
                open(p, 'wb').write(b)
            self.reload()
            raise
        return dict(order=oid, part=pid, remnant=rid, plan_check=self.check)

    def second_life(self, pid):
        """Предпросмотр «Второй жизни остатка»: ничего не сохраняет и не меняет итоги."""
        return second_life.analyze(self.d, self.plan, pid, self.reservations, self.validator)

    def open_data(self):
        """Загружен ли открытый набор кейса (тогда 58,75 % можно подписать как результат на открытых данных)."""
        return all(filecmp.cmp(os.path.join(STATE, f'{k}.csv'), os.path.join(OPEN, f'{k}_open.csv'), shallow=False)
                   for k in ('stock', 'orders'))

    def ask(self, q):
        q = (q or '').strip()
        if not q:
            raise ValueError('введите вопрос клиента')
        return dict(question=q, answer=kb_answer(self.cat, q))

    def add_remnant(self, f):
        d = self.d
        mid = f['material_id']
        if mid not in d.mats:
            raise ValueError('неизвестный материал')
        try:
            L, W = sorted([int(f['длина_мм']), int(f['ширина_мм'])], reverse=True)
        except (TypeError, ValueError):
            raise ValueError('длина и ширина — целые миллиметры, например 800 и 600')
        if W <= 0:
            raise ValueError('длина и ширина должны быть больше нуля')
        n = max(int(r[1:]) for r in d.S if r[1:].isdigit()) + 1 if d.S else 1
        rid = f'R{n:03d}'
        with open(os.path.join(STATE, 'stock.csv'), 'a', encoding='utf8', newline='') as fh:
            csv.writer(fh).writerow([rid, mid, L, W, 0, '1' if str(f.get('дефект')) in ('1', 'true', 'on') else '0', f.get('место', '')])
        self.reload()
        return rid

    def upload(self, kind, content):
        try:
            rows = parse_csv(kind, content, self.d.mats)      # CsvError — ничего не записано
        except CsvError as e:
            msg = str(e)
            raise CsvError(msg if msg.startswith('Файл не загружен') else 'Файл не загружен, прежние данные не изменены. ' + msg)
        target = os.path.join(STATE, f'{kind}.csv')
        backup = {p: open(p, 'rb').read() for p in (target, self.res_path)}
        before = set(self.reservations)
        tmp = target + '.new'
        open(tmp, 'w', encoding='utf8').write(content.lstrip('\ufeff'))
        os.replace(tmp, target)
        self.compare_cache.clear()
        try:
            self.reload()
        except Exception as e:
            for p, b in backup.items():
                open(p, 'wb').write(b)
            self.reload()
            raise CsvError(f'Файл не загружен: раскрой по нему не строится ({e}). Прежние данные восстановлены.')
        dropped = sorted(before - set(self.reservations))
        return dict(rows=len(rows), dropped_reservations=dropped)


# ---------------------------------------------------------------- HTTP
class H(BaseHTTPRequestHandler):
    store: Store = None

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype='application/json; charset=utf-8'):
        b = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(b)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        s = self.store
        try:
            with LOCK:
                if u.path in ('/', '/index.html'):
                    return self.send(200, open(os.path.join(HERE, 'static', 'index.html'), 'rb').read(), 'text/html; charset=utf-8')
                if u.path.startswith('/static/'):
                    root = os.path.realpath(os.path.join(HERE, 'static'))
                    f = os.path.realpath(os.path.join(root, u.path[len('/static/'):]))
                    types = {'.css': 'text/css; charset=utf-8', '.js': 'text/javascript; charset=utf-8'}
                    ext = os.path.splitext(f)[1]
                    if f.startswith(root + os.sep) and ext in types and os.path.isfile(f):
                        return self.send(200, open(f, 'rb').read(), types[ext])
                    return self.send(404, {'error': 'нет такого файла'})
                if u.path == '/api/state':
                    d = s.d
                    orders = {}
                    for o in d.orders:
                        orders.setdefault(o['order_id'], []).append(o['part_id'])
                    return self.send(200, dict(demo=s.demo, first_order=s.first_order(), plan_check=s.check, iters=s.iters,
                                               orders=[dict(id=k, parts=len(v), material=d.P[v[0]]['material_id'],
                                                            material_names=list(dict.fromkeys(d.mats[d.P[p]['material_id']]['название'] for p in v)),
                                                            covered=sum(1 for p in v if p in s.plan.place)) for k, v in orders.items()],
                                               materials=list(d.mats), reservations=s.reservations, open_data=s.open_data()))
                if u.path == '/api/order':
                    c = s.order_card(q.get('id', ''), q.get('part'))
                    return self.send(200 if c else 404, c or {'error': 'нет такого заказа'})
                if u.path == '/api/second_life':
                    return self.send(200, s.second_life(q.get('part', '')))
                if u.path == '/api/managers':
                    return self.send(200, manager_stats(s.apps))
                if u.path == '/api/sale_cards':
                    return self.send(200, s.sale_cards())
                if u.path == '/api/solution.csv':
                    return self.send(200, open(s.plan_path, 'rb').read(), 'text/csv; charset=utf-8')
            self.send(404, {'error': 'not found'})
        except Exception as e:
            self.send(400, {'error': str(e)})

    def do_POST(self):
        u = urlparse(self.path)
        n = int(self.headers.get('Content-Length') or 0)
        body = json.loads(self.rfile.read(n) or b'{}')
        s = self.store
        try:
            with LOCK:
                if u.path == '/api/compare':
                    return self.send(200, s.compare(body['part'], body['A'], body['B'], float(body.get('time_limit', 60)), int(body.get('seed', 1))))
                if u.path == '/api/quick':
                    return self.send(200, s.quick_find(body))
                if u.path == '/api/quick/confirm':
                    return self.send(200, s.quick_confirm(body))
                if u.path == '/api/ask':
                    return self.send(200, s.ask(body.get('q')))
                if u.path == '/api/reserve':
                    return self.send(200, s.reserve(body['part'], body['remnant'], body.get('plan_csv')))
                if u.path == '/api/use':
                    return self.send(200, s.use(body['part']))
                if u.path == '/api/unreserve':
                    s.unreserve(body['part'])
                    return self.send(200, {'ok': True})
                if u.path == '/api/remnant':
                    return self.send(200, {'remnant_id': s.add_remnant(body)})
                if u.path == '/api/upload':
                    return self.send(200, s.upload(body['kind'], body['content']))
                if u.path == '/api/reset':
                    H.store = Store(iters=s.iters, reset=True)
                    return self.send(200, {'ok': True})
            self.send(404, {'error': 'not found'})
        except Exception as e:
            self.send(400, {'error': str(e)})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8000)
    ap.add_argument('--reset', action='store_true', help='вернуть склад, заказы и резервы к открытому набору')
    ap.add_argument('--iters', type=int, default=ITERS)
    a = ap.parse_args()
    H.store = Store(iters=a.iters, reset=a.reset)
    st = H.store
    print(f"Базовый план: покрытие {st.check['coverage']:.2%}, ошибок {st.check['errors']}, пропусков {st.check['missing']} ({st.check['csv']})")
    dm = st.demo
    if dm:
        print(f"Готовлю демо-сравнение {dm['part']}: {dm['A']} против {dm['B']}…", flush=True)
        st.compare(dm['part'], dm['A'], dm['B'], seed=dm.get('seed', 1))
    else:
        print('Демо-случай O020/P0052 в текущих данных отсутствует — экран откроет первый заказ.', flush=True)
    print(f'Откройте http://localhost:{a.port}', flush=True)
    ThreadingHTTPServer(('127.0.0.1', a.port), H).serve_forever()


if __name__ == '__main__':
    main()
