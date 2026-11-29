#!/usr/bin/env python3
"""Локальный сервер KSM: экран заказа («Цена выбора», «Откуда взялась цена»), показатели M1–M5, склад.

Запуск:  python3 code/app.py         → http://localhost:8000
Только стандартная библиотека Python 3.9+. Аккаунты, платные API и GPU не нужны.
"""
import csv, filecmp, hashlib, io, json, os, shutil, sys, tempfile, threading, time, argparse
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
from assistant import answer as kb_answer, answer_full, check_dialog
from csvcheck import parse as parse_csv, parse_kb, detect as detect_kind, CsvError, TITLE, LABEL

OPEN = os.path.join(ROOT, 'data', 'open')
STATE = os.environ.get('KSM_STATE', os.path.join(ROOT, 'data', 'state'))
ITERS = 20000          # тот же лимит, что и в export.py → план на экране совпадает с solution.csv
GROUP = {'mirror-4': 'зеркала', 'temp-4': 'калёное', 'temp-6': 'калёное'}
# Рабочие файлы в хранилище STATE и их демо-версии из пакета кейса (data/open). Обычный запуск их не перезаписывает.
FILES = {'stock': ('stock.csv', 'stock_open.csv'), 'orders': ('orders.csv', 'orders_open.csv'),
         'materials': ('materials.csv', 'materials.csv'), 'kb': ('ksm_knowledge_base.json', 'ksm_knowledge_base.json'),
         'applications': ('applications.csv', 'applications_open.csv')}
BATCH = {'questions': ('questions_open.csv', 'answers.csv'), 'dialogs': ('dialogs_open.csv', 'verdicts.csv')}
KEEP_BACKUPS = 15


def SP(kind):
    return os.path.join(STATE, FILES[kind][0])
LOCK = threading.RLock()


def h(*paths_or_text):
    m = hashlib.sha1()
    for x in paths_or_text:
        if isinstance(x, (str, bytes, os.PathLike)) and os.path.isfile(x):
            with open(x, 'rb') as f:
                m.update(f.read())
        else:
            m.update(str(x).encode())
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
        self.res_path = os.path.join(STATE, 'reservations.json')
        self.queue_path = os.path.join(STATE, 'queue.json')
        self.sources_path = os.path.join(STATE, 'sources.json')
        self.history_path = os.path.join(STATE, 'written_off.json')
        if reset:
            self.backup('перед сбросом к демоданным')
        for kind, (name, demo) in FILES.items():
            if reset or not os.path.exists(SP(kind)):
                shutil.copy(os.path.join(OPEN, demo), SP(kind))
                self._source(kind, f'демоданные кейса ({demo})')
        if reset or not os.path.exists(self.res_path):
            json.dump({}, open(self.res_path, 'w'))
        for p, empty in ((self.queue_path, []), (self.history_path, [])):
            if not os.path.exists(p):
                json.dump(empty, open(p, 'w'))
        # рабочие файлы проверяются при каждом запуске: испорченный файл не ломает приложение молча
        try:
            mats = {r_['material_id'] for r_ in parse_csv('materials', open(SP('materials'), encoding='utf8').read())}
            for kind in ('stock', 'orders', 'applications'):
                parse_csv(kind, open(SP(kind), encoding='utf8').read(), mats)
            parse_kb(open(SP('kb'), encoding='utf8').read())
        except CsvError as e:
            raise SystemExit(f'Рабочие файлы в {STATE} не проходят проверку: {e} '
                             'Восстановите их из папки backups или запустите с --reset (вернёт демоданные).')
        self.validator = load_validator()
        self.compare_cache = {}
        self.inflight = {}      # ключ сравнения → threading.Event: одинаковый расчёт идёт один раз
        self.version = 0        # растёт при каждой смене плана, резервов или данных
        self.demo_cfg = json.load(open(os.path.join(ROOT, 'data', 'demo_case.json'), encoding='utf8'))
        self.reload()

    # ------------------------------------------------------------ источники, резервные копии, очередь
    def _json(self, path, default):
        try:
            return json.load(open(path, encoding='utf8'))
        except (OSError, ValueError):
            return default

    def _source(self, kind, name):
        src = self._json(self.sources_path, {})
        src[kind] = dict(name=name, at=time.strftime('%Y-%m-%d %H:%M'))
        json.dump(src, open(self.sources_path, 'w', encoding='utf8'), ensure_ascii=False, indent=1)

    def backup(self, why):
        """Полная копия рабочих файлов в STATE/backups/<время>/ — из неё можно восстановиться."""
        if not any(os.path.exists(SP(k)) for k in FILES):
            return None
        stamp = time.strftime('%Y%m%d-%H%M%S')
        dst = os.path.join(STATE, 'backups', stamp)
        n = 1
        while os.path.exists(dst):
            n += 1
            dst = os.path.join(STATE, 'backups', f'{stamp}-{n}')
        os.makedirs(dst)
        for kind in FILES:
            if os.path.exists(SP(kind)):
                shutil.copy(SP(kind), dst)
        for p in (self.res_path, self.sources_path, self.history_path):
            if os.path.exists(p):
                shutil.copy(p, dst)
        open(os.path.join(dst, 'ПРИЧИНА.txt'), 'w', encoding='utf8').write(why + '\n')
        all_b = sorted(os.listdir(os.path.join(STATE, 'backups')))
        for old in all_b[:-KEEP_BACKUPS]:
            shutil.rmtree(os.path.join(STATE, 'backups', old), ignore_errors=True)
        return dst

    def backups(self):
        root = os.path.join(STATE, 'backups')
        out = []
        for b in sorted(os.listdir(root), reverse=True) if os.path.isdir(root) else []:
            why = ''
            try:
                why = open(os.path.join(root, b, 'ПРИЧИНА.txt'), encoding='utf8').read().strip()
            except OSError:
                pass
            out.append(dict(id=b, why=why))
        return out

    def restore(self, bid=None):
        """Вернуть рабочие файлы из резервной копии (по умолчанию — последней). Текущие сначала тоже копируются."""
        bs = self.backups()
        if not bs:
            raise ValueError('резервных копий пока нет — они появляются при каждой загрузке файлов')
        b = next((x for x in bs if x['id'] == bid), None) if bid else bs[0]
        if not b:
            raise ValueError('нет такой резервной копии')
        src = os.path.join(STATE, 'backups', b['id'])
        self.backup(f'перед восстановлением копии {b["id"]}')
        for f in os.listdir(src):
            if f != 'ПРИЧИНА.txt':
                shutil.copy(os.path.join(src, f), os.path.join(STATE, f))
        self.compare_cache.clear()
        self.reload()
        return b

    @property
    def queue(self):
        return self._json(self.queue_path, [])

    def enqueue(self, question, answer, order=None, part=None):
        q = self.queue
        item = dict(id=(max([x['id'] for x in q] or [0]) + 1), at=time.strftime('%Y-%m-%d %H:%M'), question=question,
                    answer=answer, order=order, part=part, status='open')
        q.append(item)
        tmp = self.queue_path + '.new'
        json.dump(q, open(tmp, 'w', encoding='utf8'), ensure_ascii=False, indent=1)
        os.replace(tmp, self.queue_path)  # «Передано менеджеру» показываем только после записи на диск
        return item

    def queue_done(self, qid):
        q = self.queue
        for x in q:
            if x['id'] == int(qid):
                x['status'], x['done_at'] = 'done', time.strftime('%Y-%m-%d %H:%M')
                json.dump(q, open(self.queue_path, 'w', encoding='utf8'), ensure_ascii=False, indent=1)
                return x
        raise ValueError('нет такого вопроса в очереди')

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
        tmp = self.res_path + '.new'
        with open(tmp, 'w', encoding='utf8') as fh:
            json.dump(r, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, self.res_path)  # читатель видит либо старый, либо новый файл целиком

    def pinned(self):
        return {p: v['remnant'] for p, v in self.reservations.items()}

    def _plan_path(self, pinned):
        key = h(SP('stock'), SP('orders'), SP('materials'), json.dumps(pinned, sort_keys=True), self.iters)
        return os.path.join(STATE, f'plan_{key}.csv')

    def reload(self):
        self.d = Data(SP('stock'), SP('orders'), SP('materials'))
        self.cat = Catalog(SP('kb'), label=self._json(self.sources_path, {}).get('kb', {}).get('name'))
        self.apps = rd(SP('applications'))
        # Метка «вернулся» есть — модель учится на этих заявках; нет (рабочий файл) — на открытом наборе кейса
        self.apps_labeled = bool(self.apps) and all((a.get(LABEL) or '') != '' for a in self.apps)
        mkey = (h(SP('applications')), self.apps_labeled)
        if getattr(self, '_model_key', None) != mkey:  # обучение ≈ 1 с: только когда сменились заявки, не на каждый резерв
            train = self.apps if self.apps_labeled else rd(os.path.join(OPEN, 'applications_open.csv'))
            self.model = ReturnModel().fit(train)
            self._model_key = mkey
        self.model_source = 'загруженные заявки с меткой «вернулся»' if self.apps_labeled else \
            'открытый набор кейса (700 заявок с меткой); в загруженных заявках метки нет'
        self.packer = Packer(self.d)
        allres = self.reservations
        res = {p: v for p, v in allres.items() if p in self.d.P and v['remnant'] in self.d.S}
        gone = [dict(v, part=p) for p, v in allres.items() if p not in res and v.get('status') == 'used']
        if gone:  # запись о списании не теряется: уходит в историю списаний
            json.dump(self._json(self.history_path, []) + gone, open(self.history_path, 'w', encoding='utf8'), ensure_ascii=False, indent=1)
        self.save_res(res)
        pinned = self.pinned()
        self.plan_path = self._plan_path(pinned)
        if os.path.exists(self.plan_path):
            self.plan = plan_from_csv(self.d, self.plan_path)
        else:
            t = time.time()
            print(f'Считаю базовый раскрой ({self.iters} итераций)…', flush=True)
            self.plan = solve(self.d, pinned=pinned, iters=self.iters, time_limit=900, packer=self.packer)
            print(f'  готово за {time.time() - t:.0f} с', flush=True)
        self.check = validate_plan(self.d, self.plan, self.plan_path, self.validator)
        self._set_plan_version(h(self.plan_path, json.dumps(pinned, sort_keys=True)))

    def _set_plan_version(self, state_key):
        self.version += 1  # сравнения прежней версии устарели
        # содержимое состояния, от которого зависит сравнение: план (файлы + закрепления) и резервы.
        # После «резерв → снять резерв» оно совпадает с прежним — готовое сравнение отдаётся сразу, без пересчёта.
        self.state_key = state_key

    def adopt(self, plan_csv):
        """Принять уже проверенный план сравнения как базовый (после резерва)."""
        dst = self._plan_path(self.pinned())
        shutil.copy(os.path.join(ROOT, plan_csv), dst)
        self.reload()

    # ------------------------------------------------------------ карточка заказа
    def remnant_view(self, rid, plan=None, d=None):
        plan = plan or self.plan
        d = d or self.d
        s = d.S[rid]
        res = self.reservations
        return dict(id=rid, place=s['место'], size=d.rdims(rid), material=s['material_id'], defect=s['дефект'] == '1',
                    age=int(s['возраст_дней']),
                    parts=[dict(part=p, order=d.order_of[p], x=plan.place[p][1], y=plan.place[p][2], rot=plan.place[p][3],
                                size=d.dims(p)) for p in plan.assign.get(rid, [])],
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
        return dict(group=group, clients=out, offer=offer_rid, model_source=self.model_source)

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
                    reminder=self.reminder(mid, offer['remnant_id'] if offer else None), offer=offer, plan_check=self.check, version=self.version)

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
        """«Цена выбора». Тяжёлый расчёт (десятки секунд при первом открытии) идёт ВНЕ общего LOCK — на снимке данных:
        заказы, поиск, «Вопросы» и «Менеджеры» в это время отвечают сразу. Одинаковые запросы ждут один расчёт.
        Результат помечен версией состояния: если пока считали, сменились план, резервы или данные — он не кэшируется
        и помечается stale, а резерв по нему сервер отклонит."""
        with LOCK:
            d, plan, packer, version, check = self.d, self.plan, self.packer, self.version, self.check
            res = self.reservations
            key = (self.state_key, pid, A, B, time_limit, seed)
            if key in self.compare_cache:  # то же состояние — результат верен и сейчас, с текущей версией
                return dict(self.compare_cache[key], version=self.version, stale=False)
            ev = self.inflight.get(key)
            mine = ev is None
            if mine:
                ev = self.inflight[key] = threading.Event()
                ev.cancel = threading.Event()   # отмена: менеджер ушёл к другому заказу
        if not mine:  # тот же расчёт уже идёт (повторное открытие, двойной клик) — ждём его, не считаем второй раз
            ev.wait(time_limit + 120)
            with LOCK:
                if key in self.compare_cache:
                    return dict(self.compare_cache[key], version=self.version, stale=False)
            return dict(status='unavailable', reason='Сравнение не завершилось — попробуйте ещё раз.', part=pid, A=A, B=B,
                        version=version, base_check=check)
        try:
            if pid not in d.P:
                raise ValueError('нет такой детали')
            if A not in d.S or B not in d.S:
                raise ValueError(f'нет такого остатка: {A if A not in d.S else B}')
            pinned = {p: v['remnant'] for p, v in res.items() if p != pid}
            reserved_other = {v['remnant'] for p, v in res.items() if p != pid and d.order_of.get(p) != d.order_of[pid]}
            # остаток, зарезервированный под другой заказ, нельзя предлагать; детали этого заказа держим
            excluded = {r_ for r_ in reserved_other if r_ not in (A, B)} | ({A, B} & reserved_other)
            pinned = {p: r_ for p, r_ in pinned.items() if r_ not in excluded}
            out = compare(d, plan, pid, A, B, pinned=pinned, excluded=excluded, iters=self.iters, seed=seed, time_limit=time_limit,
                          validator=self.validator, packer=packer, out_dir=os.path.join(ROOT, 'out', 'choice'), cancel=ev.cancel)
            if out['status'] != 'unavailable':
                out['views'] = {tag: {rid: self.remnant_view(rid, plan_from_csv(d, os.path.join(ROOT, out['validation'][tag]['csv'])), d=d)
                                      for rid in out['remnants']} for tag in ('A', 'B')}
            out['base_check'] = check
            out['version'] = version
            with LOCK:
                out['stale'] = version != self.version
                if not out['stale'] and not out.get('cancelled'):
                    self.compare_cache[key] = out
            return out
        finally:
            with LOCK:
                self.inflight.pop(key, None)
            ev.set()

    def cancel_compares(self, keep_part=None):
        """Отменить идущие сравнения других деталей (интерфейс ушёл к другому заказу) — они не тормозят новое."""
        n = 0
        with LOCK:
            for key, ev in self.inflight.items():
                if key[1] != keep_part:
                    ev.cancel.set()
                    n += 1
        return n

    def remnant_view_from_csv(self, rid, rel):
        return self.remnant_view(rid, plan_from_csv(self.d, os.path.join(ROOT, rel)))

    def reserve(self, pid, rid, plan_csv=None, version=None):
        d = self.d
        if plan_csv and version is not None and int(version) != self.version:
            # сравнение посчитано по прежнему плану (резерв, списание, импорт) — по нему резервировать нельзя
            raise ValueError('сравнение устарело: план изменился после расчёта. Обновляю сравнение — нажмите ещё раз')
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
        pinned = {p: v['remnant'] for p, v in res.items()}
        dst = self._plan_path(pinned)
        if plan_csv:
            plan = plan_from_csv(d, os.path.join(ROOT, plan_csv))
        elif self.plan.place.get(pid, (None,))[0] == rid:
            plan = self.plan
        elif os.path.exists(dst):
            plan = plan_from_csv(d, dst)
        else:
            plan = solve(d, pinned=pinned, iters=self.iters, time_limit=900, packer=self.packer)
        if any(plan.place.get(p, (None,))[0] != r for p, r in pinned.items()):
            raise ValueError('план раскроя не учитывает все резервы')

        # Сначала готовим план. При сбое расчёта или проверки резерв и текущий план остаются прежними.
        with tempfile.TemporaryDirectory(dir=STATE) as stage:
            candidate = os.path.join(stage, 'plan.csv')
            check = validate_plan(d, plan, candidate, self.validator)
            if check['errors'] or check['missing']:
                raise ValueError('план раскроя для резерва не прошёл проверку')
            state_key = h(candidate, json.dumps(pinned, sort_keys=True))
            os.replace(candidate, dst)
            self.save_res(res)

        self.plan, self.plan_path, self.check = plan, dst, dict(check, csv=os.path.relpath(dst, ROOT))
        self._set_plan_version(state_key)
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
        if os.path.exists(self._plan_path(self.pinned())):
            self.reload()  # план для этого набора резервов уже посчитан (например, исходный без резервов)
        else:
            # снять закрепление — текущий проверенный план остаётся допустимым; полный пересчёт (десятки секунд
            # под общим LOCK) не нужен
            self.adopt(os.path.relpath(self.plan_path, ROOT))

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
                # новая деталь — новый заказ: остаток в резерве под другой заказ ей не предлагаем (как и в reserve)
                if rid in busy or rid in reserved or not d.compatible('__new__', rid):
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
        orders_p = SP('orders')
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
                taken = next((v for v in self.reservations.values() if v['remnant'] == rid), None)
                if taken:
                    raise ValueError(f'остаток {rid} уже зарезервирован под заказ {taken["order"]}')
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
            self.d = Data(SP('stock'), orders_p, SP('materials'))
            key = h(SP('stock'), orders_p, SP('materials'), json.dumps(self.pinned(), sort_keys=True), self.iters)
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

    def ask(self, q, order=None, part=None):
        """Ответ по активной базе знаний. Если база не отвечает — вопрос записывается в очередь «Требует ответа»."""
        q = (q or '').strip()
        if not q:
            raise ValueError('введите вопрос клиента')
        a = answer_full(self.cat, q)
        item = self.enqueue(q, a['text'], order, part) if a['handoff'] else None
        return dict(question=q, answer=a['text'], handoff=a['handoff'], queued=item)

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
        text = open(SP('stock'), encoding='utf8').read()
        with open(SP('stock'), 'a', encoding='utf8', newline='') as fh:
            if text and not text.endswith('\n'):
                fh.write('\n')  # иначе новая строка склеится с последней (файл без перевода строки в конце)
            csv.writer(fh).writerow([rid, mid, L, W, 0, '1' if str(f.get('дефект')) in ('1', 'true', 'on') else '0', f.get('место', '')])
        self.reload()
        return rid

    def upload(self, kind, content):
        """Совместимость: загрузка одного файла известного типа."""
        r = self.upload_files([dict(name=f'{kind}.csv', content=content, kind=kind)])
        r['rows'] = r['files'][0]['rows'] if r['files'] else 0
        return r

    def upload_files(self, files):
        """Загрузка набора файлов кейса из браузера. Тип — по первой строке. Рабочие файлы (склад, заказы, материалы,
        база знаний, заявки) заменяются вместе и только если: каждый файл проходит проверку, связи между ними целы
        (материалы склада и заказов есть в materials.csv), не теряются активные резервы, а новый раскрой проходит
        официальный validate.py без ошибок. Перед заменой — полная резервная копия. Вопросы и диалоги обрабатываются
        пакетом и дают answers.csv / verdicts.csv для скачивания; очередь менеджера они не пополняют."""
        if not files:
            raise CsvError('Выберите один или несколько файлов.')
        new, batch, names = {}, {}, {}
        for f in files:
            name, content = f.get('name') or 'файл', (f.get('content') or '').lstrip('\ufeff')
            kind = f.get('kind') or detect_kind(name, content)
            if kind in new or kind in batch:
                raise CsvError(f'Два файла одного типа («{TITLE[kind]}»): {names[kind]} и {name}. Оставьте один.')
            names[kind] = name
            (batch if kind in BATCH else new)[kind] = content
        mats_text = new.get('materials') or open(SP('materials'), encoding='utf8').read()
        mats = {m['material_id'] for m in parse_csv('materials', mats_text)} if 'materials' in new else set(self.d.mats)
        rows = {}
        for kind, content in new.items():
            try:
                rows[kind] = parse_kb(content) if kind == 'kb' else parse_csv(kind, content, mats)
            except CsvError as e:
                raise CsvError(f'«{names[kind]}» ({TITLE[kind]}): {e}')
        # связи: новые materials.csv должны покрывать склад и заказы, которые остаются прежними
        if 'materials' in new:
            for kind in ('stock', 'orders'):
                if kind in new:
                    continue
                miss = sorted({r_['material_id'] for r_ in rd(SP(kind))} - mats)
                if miss:
                    raise CsvError(f'В новом materials.csv нет материалов {", ".join(miss)}, а они есть в текущем файле '
                                   f'«{TITLE[kind]}». Загрузите вместе с materials.csv исправленные склад и заказы '
                                   '(выберите несколько файлов сразу) или добавьте эти материалы в materials.csv.')
        # активные резервы и списания
        parts = {r_['part_id']: r_ for r_ in rows['orders']} if 'orders' in rows else None
        rems = {r_['remnant_id']: r_ for r_ in rows['stock']} if 'stock' in rows else None
        conflicts, archived = [], []
        for p, v in self.reservations.items():
            lost = (parts is not None and p not in parts) or (rems is not None and v['remnant'] not in rems)
            if not lost and parts is not None and rems is not None and parts[p]['material_id'] != rems[v['remnant']]['material_id']:
                lost = True
            if lost and v.get('status') == 'used':
                archived.append(f"{p} → {v['remnant']}")
            elif lost:
                conflicts.append(f"{p} (заказ {v['order']}) → {v['remnant']}")
        if conflicts:
            raise CsvError('Файлы не загружены: в них нет деталей или остатков с активным резервом: ' + '; '.join(conflicts) +
                           '. Снимите эти резервы на экране заказа или оставьте эти строки в файлах, затем загрузите снова.')
        result = dict(files=[dict(name=names[k], kind=k, title=TITLE[k],
                                  rows=len(rows[k]['товары']) if k == 'kb' else len(rows[k])) for k in new],
                      archived=archived, batch={}, dropped_reservations=[])
        if new:
            bdir = self.backup('перед загрузкой: ' + ', '.join(names[k] for k in new))
            for kind, content in new.items():
                tmp = SP(kind) + '.new'
                open(tmp, 'w', encoding='utf8').write(content if content.endswith('\n') else content + '\n')
                os.replace(tmp, SP(kind))
            self.compare_cache.clear()
            try:
                self.reload()
                if self.check['errors'] or self.check['missing']:
                    raise RuntimeError(f"validate.py: ошибок {self.check['errors']}, пропусков {self.check['missing']}")
            except Exception as e:
                for f in os.listdir(bdir):
                    if f != 'ПРИЧИНА.txt':
                        shutil.copy(os.path.join(bdir, f), os.path.join(STATE, f))
                self.compare_cache.clear()
                self.reload()
                raise CsvError(f'Файлы не загружены: новый раскрой не прошёл проверку ({e}). Прежние данные и резервы восстановлены.')
            for kind in new:
                self._source(kind, names[kind])
            self.reload()  # подпись источника базы знаний в «Как посчитано»
            if new.keys() & {'stock', 'orders', 'materials'}:  # раскрой зависит только от этих файлов
                result['plan_check'] = dict(coverage=self.check['coverage'], errors=self.check['errors'], missing=self.check['missing'])
        for kind, content in batch.items():
            try:
                rows_b = parse_csv(kind, content)
            except CsvError as e:
                raise CsvError(f'«{names[kind]}» ({TITLE[kind]}): {e}' + (' Рабочие файлы при этом обновлены.' if new else ''))
            out = os.path.join(STATE, 'batch', BATCH[kind][1])
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with open(out, 'w', encoding='utf8', newline='') as fh:
                w = csv.writer(fh)
                if kind == 'questions':
                    w.writerow(['id', 'answer'])
                    hand = 0
                    for q in rows_b:
                        a = answer_full(self.cat, q['question'])
                        hand += a['handoff']
                        w.writerow([q['id'], a['text']])
                    result['batch'][kind] = dict(file=BATCH[kind][1], rows=len(rows_b), to_manager=hand, name=names[kind])
                else:
                    w.writerow(['id', 'verdict', 'correct'])
                    err, manual = 0, []
                    for x in rows_b:
                        v = check_dialog(self.cat, x['client'], x['manager'])
                        err += v['verdict'] == 'ERROR'
                        if v.get('status') == 'manual':
                            manual.append(x['id'])
                        w.writerow([x['id'], v['verdict'], v['correct']])
                    result['batch'][kind] = dict(file=BATCH[kind][1], rows=len(rows_b), errors=err, name=names[kind], manual=manual)
        return result

    def reset_demo(self):
        """Демоданные кейса вместо рабочих файлов. Текущие файлы сначала копируются в backups; очередь вопросов остаётся."""
        self.backup('перед сбросом к демоданным')
        for kind, (name, demo) in FILES.items():
            shutil.copy(os.path.join(OPEN, demo), SP(kind))
            self._source(kind, f'демоданные кейса ({demo})')
        json.dump({}, open(self.res_path, 'w'))
        self.compare_cache.clear()
        self.reload()

    def data_info(self):
        src = self._json(self.sources_path, {})
        counts = dict(stock=len(self.d.S), orders=len(self.d.P), materials=len(self.d.mats), kb=len(self.cat.items),
                      applications=len(self.apps))
        kinds = [dict(kind=k, title=TITLE[k], file=FILES[k][0], source=src.get(k, {}).get('name', '—'),
                      at=src.get(k, {}).get('at', ''), rows=counts[k], example=f'/api/example/{k}', demo=FILES[k][1]) for k in FILES]
        for k in BATCH:
            out = os.path.join(STATE, 'batch', BATCH[k][1])
            kinds.append(dict(kind=k, title=TITLE[k], file=BATCH[k][1], example=f'/api/example/{k}', batch=True, demo=BATCH[k][0],
                              result=f'/api/batch/{BATCH[k][1]}' if os.path.exists(out) else None))
        return dict(kinds=kinds, backups=self.backups()[:5], state_dir=STATE, model_source=self.model_source,
                    kb_source=self.cat.source, reservations=len(self.reservations),
                    history=len(self._json(self.history_path, [])))


# ---------------------------------------------------------------- HTTP
class H(BaseHTTPRequestHandler):
    store: Store = None

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype='application/json; charset=utf-8', filename=None):
        b = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        if filename:  # скачивание файла из браузера
            self.send_header('Content-Disposition', f'attachment; filename="{filename}"')
        self.send_header('Content-Length', str(len(b)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        s = self.store
        if u.path == '/api/ping':  # проверка «это KSM и с каким хранилищем» для защиты от второго экземпляра
            return self.send(200, dict(app='ksm', state=os.path.realpath(STATE), ready=s is not None))
        if s is None and u.path.startswith('/api/'):
            return self.send(503, {'error': 'Готовлю данные и раскрой — подождите несколько секунд и обновите страницу.'})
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
                                               materials=list(d.mats), reservations=s.reservations, open_data=s.open_data(), version=s.version))
                if u.path == '/api/order':
                    c = s.order_card(q.get('id', ''), q.get('part'))
                    return self.send(200 if c else 404, c or {'error': 'нет такого заказа'})
                if u.path == '/api/second_life':
                    return self.send(200, s.second_life(q.get('part', '')))
                if u.path == '/api/data':
                    return self.send(200, s.data_info())
                if u.path == '/api/queue':
                    return self.send(200, s.queue)
                if u.path.startswith('/api/example/'):
                    k = u.path.rsplit('/', 1)[1]
                    demo = FILES[k][1] if k in FILES else BATCH[k][0] if k in BATCH else None
                    if not demo:
                        return self.send(404, {'error': 'нет такого примера'})
                    ct = 'application/json; charset=utf-8' if demo.endswith('.json') else 'text/csv; charset=utf-8'
                    return self.send(200, open(os.path.join(OPEN, demo), 'rb').read(), ct, filename=demo)
                if u.path.startswith('/api/file/'):
                    k = u.path.rsplit('/', 1)[1]
                    if k not in FILES:
                        return self.send(404, {'error': 'нет такого файла'})
                    ct = 'application/json; charset=utf-8' if k == 'kb' else 'text/csv; charset=utf-8'
                    return self.send(200, open(SP(k), 'rb').read(), ct, filename=FILES[k][0])
                if u.path.startswith('/api/batch/'):
                    f = u.path.rsplit('/', 1)[1]
                    if f not in ('answers.csv', 'verdicts.csv') or not os.path.exists(os.path.join(STATE, 'batch', f)):
                        return self.send(404, {'error': 'файл ещё не готов — загрузите вопросы или диалоги'})
                    return self.send(200, open(os.path.join(STATE, 'batch', f), 'rb').read(), 'text/csv; charset=utf-8', filename=f)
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
        if s is None:
            return self.send(503, {'error': 'Готовлю данные и раскрой — подождите несколько секунд.'})
        try:
            if u.path == '/api/compare/cancel':
                return self.send(200, {'cancelled': s.cancel_compares(body.get('keep'))})
            if u.path == '/api/compare':  # долгий расчёт — без общего LOCK (лок берётся внутри только на снимок и запись)
                return self.send(200, s.compare(body['part'], body['A'], body['B'], float(body.get('time_limit', 60)), int(body.get('seed', 1))))
            with LOCK:
                if u.path == '/api/quick':
                    return self.send(200, s.quick_find(body))
                if u.path == '/api/quick/confirm':
                    return self.send(200, s.quick_confirm(body))
                if u.path == '/api/ask':
                    return self.send(200, s.ask(body.get('q'), body.get('order'), body.get('part')))
                if u.path == '/api/queue/done':
                    return self.send(200, s.queue_done(body['id']))
                if u.path == '/api/upload_files':
                    return self.send(200, s.upload_files(body.get('files') or []))
                if u.path == '/api/restore':
                    return self.send(200, s.restore(body.get('id')))
                if u.path == '/api/reserve':
                    return self.send(200, s.reserve(body['part'], body['remnant'], body.get('plan_csv'), body.get('version')))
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
                    s.reset_demo()
                    return self.send(200, {'ok': True})
            self.send(404, {'error': 'not found'})
        except Exception as e:
            self.send(400, {'error': str(e)})


def _ping(port):
    """Ответ KSM на порту: dict(app, state, ready) или None (порт свободен или там другая программа)."""
    import urllib.request
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/ping', timeout=1.5) as r:
            j = json.loads(r.read().decode())
            return j if j.get('app') == 'ksm' else None
    except Exception:
        return None


def _open_browser(url):
    import webbrowser
    try:
        webbrowser.open(url)
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser(description='KSM: рабочее место менеджера. Данные хранятся в data/state.')
    ap.add_argument('--port', type=int, default=8000)
    ap.add_argument('--reset', action='store_true',
                    help='заменить рабочие данные демоданными кейса (текущие сначала копируются в data/state/backups)')
    ap.add_argument('--iters', type=int, default=ITERS)
    ap.add_argument('--open', action='store_true', help='открыть браузер, когда приложение готово')
    a = ap.parse_args()
    os.makedirs(STATE, exist_ok=True)
    me = os.path.realpath(STATE)
    lock = os.path.join(STATE, 'server.json')
    # 1. Уже запущено с этим хранилищем? Тогда не запускаем второй экземпляр поверх тех же файлов.
    try:
        prev = json.load(open(lock, encoding='utf8'))
        info = _ping(prev.get('port'))
        if info and os.path.realpath(info['state']) == me:
            url = f"http://localhost:{prev['port']}"
            print(f'KSM уже запущен: {url}. Второй экземпляр не нужен — открываю браузер.' if info['ready']
                  else f'KSM уже запускается ({url}) — подождите, браузер откроется сам.', flush=True)
            if a.open and info['ready']:
                _open_browser(url)
            return
    except (OSError, ValueError, TypeError):
        pass
    # 2. Свободный порт: запрошенный или следующие 20
    srv, port = None, None
    for p in range(a.port, a.port + 21):
        info = _ping(p)
        if info and os.path.realpath(info['state']) == me:
            print(f'KSM уже запущен: http://localhost:{p}', flush=True)
            if a.open:
                _open_browser(f'http://localhost:{p}')
            return
        try:
            srv = ThreadingHTTPServer(('127.0.0.1', p), H)
            port = p
            break
        except OSError:
            if p == a.port:
                print(f'Порт {p} занят другой программой — пробую следующий.', flush=True)
    if not srv:
        print(f'Не удалось открыть порт {a.port}–{a.port + 20}: все заняты. Закройте лишние программы или запустите '
              f'с другим портом: python3 code/app.py --port 9000', flush=True)
        sys.exit(2)
    json.dump(dict(port=port, pid=os.getpid()), open(lock, 'w'))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f'http://localhost:{port}'
    print(f'KSM запускается на {url}. Данные: {me}', flush=True)
    print('Готовлю данные и раскрой — при первом запуске около 30–60 секунд…', flush=True)
    st = Store(iters=a.iters, reset=a.reset)
    print(f"Базовый план: покрытие {st.check['coverage']:.2%}, ошибок {st.check['errors']}, пропусков {st.check['missing']}", flush=True)
    dm = st.demo
    if dm:
        print(f"Готовлю демо-сравнение {dm['part']}: {dm['A']} против {dm['B']}…", flush=True)
        st.compare(dm['part'], dm['A'], dm['B'], seed=dm.get('seed', 1))
    H.store = st
    print(f'Готово. Откройте {url} — окно браузера можно закрывать и открывать снова.', flush=True)
    print('Чтобы остановить KSM, закройте это окно (или нажмите Ctrl+C).', flush=True)
    if a.open:
        _open_browser(url)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        print('KSM остановлен. Данные сохранены.', flush=True)
    finally:
        try:
            if json.load(open(lock, encoding='utf8')).get('pid') == os.getpid():
                os.remove(lock)
        except (OSError, ValueError):
            pass


if __name__ == '__main__':
    main()
