"""Единый расчёт цены по базе знаний KSM (ksm_knowledge_base.json).

Используется в трёх местах: карточка заказа («Откуда взялась цена»), ассистент (answers.csv) и проверка
диалогов (verdicts.csv). Ничего не выдумывает: если товара нет в базе, цены нет или товар неоднозначен,
возвращает status='manager' и причину.
"""
import json, re

UNIT_M2 = 'тг/м²'
UNIT_SHEET = 'тг/лист'
UNIT_PCS = 'тг/шт'


def norm(t):
    t = t.lower().replace('ё', 'е').replace('×', ' x ').replace('х', 'х')
    t = re.sub(r'(\d)\s*(?:[xх*]|на)\s*(\d)', r'\1 x \2', t)
    t = re.sub(r'[^\w\s]', ' ', t)
    return t


def tokens(t):
    return [w for w in norm(t).split() if w not in ('x',)]


_ENDINGS = sorted(['ами', 'ями', 'ов', 'ев', 'ого', 'его', 'ому', 'ему', 'ыми', 'ими', 'ая', 'яя', 'ое', 'ее', 'ой', 'ей', 'ые', 'ие', 'ых', 'их',
                   'ым', 'им', 'ую', 'юю', 'ый', 'ий', 'ом', 'ем', 'ам', 'ям', 'ах', 'ях', 'а', 'я', 'о', 'е', 'ы', 'и', 'у', 'ю'],
                  key=len, reverse=True)


def stem(w):
    """Лёгкая основа слова: «серое/серого/серым» → «сер», «стекло/стекла» → «стекл». Числа не трогаем."""
    if w.isdigit() or not w.isalpha():
        return w
    for e in _ENDINGS:
        if w.endswith(e) and len(w) - len(e) >= 3:
            return w[:-len(e)]
    return w


# Синонимы и беглые гласные в запросе клиента → слова из названий каталога (после stem).
SYN = {'выключател': 'переключател', 'выключатель': 'переключатель', 'петл': 'навес', 'петел': 'навес',
       'уголк': 'уголок', 'полочкодержател': 'полкодержател', 'блютуз': 'bluetooth', 'колонк': 'динамик'}


def is_code(w):
    """Артикул или модель (YZKJ, B3-13LTC, DS-100-12 → ds): не обязателен для совпадения, но засчитывается, если назван."""
    return bool(re.fullmatch(r'[a-z]+\d[\w]*|\d+[a-z][\w]*|yzkj|ds|etl\w*', w))


class Catalog:
    def __init__(self, path_or_kb, label=None):
        kb = path_or_kb if isinstance(path_or_kb, dict) else json.load(open(path_or_kb, encoding='utf-8-sig'))
        self.items = kb['товары']
        self.rules = {str(r.get('id') or i): r['правило'] for i, r in enumerate(kb['правила'], start=1)}
        # Откуда цены: поле «источник» базы и имя загруженного файла — показываются в «Как посчитано»
        self.source = (kb.get('источник') or 'база знаний KSM').strip()
        self.label = label or 'ksm_knowledge_base.json'
        self.by_name = {norm(i['название']).strip(): i for i in self.items}
        for i in self.items:
            toks = [stem(w) for w in tokens(i['название'])]
            i['_tok'] = [w for w in toks if not is_code(w)]
            i['_code'] = [w for w in toks if is_code(w)]

    def rule(self, *keys):
        """Текст правила активной базы, где есть все слова keys (по смыслу, не по id: в новой базе id другие)."""
        for t in self.rules.values():
            low = t.lower().replace('ё', 'е')
            if all(k in low for k in keys):
                return t
        return None

    # ------------------------------------------------------------ поиск товара
    def _score(self, text):
        """(доля совпавших слов позиции, число совпавших, совпало ли главное слово, позиция) для каждой позиции."""
        q = [stem(w) for w in tokens(text)]
        q = [SYN.get(w, w) for w in q]
        # «лист серого 8 мм» — слово «стекло» подразумевается, если не названо другое главное слово
        if 'стекл' not in q and not any(w.startswith(h) for w in q for h in ('зеркал', 'лакобел', 'мателюкс', 'золот', 'квадратик', 'луп')):
            q.append('стекл')
        qs = set(q)

        def hit(w):
            if w in qs:
                return True
            return not w.isdigit() and len(w) >= 4 and any(not t.isdigit() and len(t) >= 4 and (t.startswith(w) or w.startswith(t)) for t in q)
        out = []
        for i in self.items:
            hits = [hit(w) for w in i['_tok']]
            head = next((h for w, h in zip(i['_tok'], hits) if not w.isdigit() and w != 'мм'), False)
            # артикул, названный клиентом, добавляет совпадение; артикул другой позиции — штраф
            codes = sum(c in qs for c in i['_code'])
            alien = any(is_code(w) and w not in i['_code'] for w in q) and not codes
            out.append((sum(hits) / len(hits) - (0.5 if alien else 0), sum(hits) + codes, head, i))
        return out

    def find(self, text):
        """Возвращает (item|None, status, note). status: ok | ambiguous | not_found."""
        scored = self._score(text)
        full = sorted([s for s in scored if s[0] == 1.0], key=lambda s: -s[1])
        if full:
            if len(full) > 1 and full[0][1] == full[1][1]:
                return None, 'ambiguous', 'подходят: ' + '; '.join(s[3]['название'] for s in full[:3])
            return full[0][3], 'ok', ''
        part = sorted([s for s in scored if s[0] >= 0.5 and s[1] >= 2 and s[2]], key=lambda s: (-s[0], -s[1]))
        if len(part) == 1 and part[0][0] >= 0.6:
            return part[0][3], 'ok', ''
        if part:
            top = [s for s in part if s[0] == part[0][0]]
            if len(top) == 1 and part[0][0] >= 0.6:
                return top[0][3], 'ok', ''
            return None, 'ambiguous', 'подходят: ' + '; '.join(s[3]['название'] for s in part[:3])
        return None, 'not_found', 'товара нет в базе знаний'

    def candidates(self, text):
        """Позиции, которые одинаково хорошо подходят к неоднозначному запросу (для уточняющего ответа)."""
        scored = [s for s in self._score(text) if s[2] and s[1] >= 2]
        if not scored:
            return []
        best = max(s[0] for s in scored)
        return [s[3] for s in scored if s[0] == best and best >= 0.5][:3]

    def by_material_name(self, name):
        """Строгое сопоставление названия материала из materials.csv с базой знаний."""
        i = self.by_name.get(norm(name).strip())
        if i:
            return i, 'ok', ''
        return self.find(name)

    # ------------------------------------------------------------ расчёт
    def quote_area(self, item_text, w_mm, h_mm, lookup='find'):
        """Предварительная цена детали по размерам. Возвращает dict для показа «откуда цена»."""
        item, st, note = (self.by_material_name if lookup == 'material' else self.find)(item_text)
        res = dict(query=item_text, w=w_mm, h=h_mm, status='manager', item=None, unit=UNIT_M2, tariff=None,
                   area_m2=round(w_mm * h_mm / 1e6, 4), price=None, note=note,
                   rule=self.rule('цен', 'менеджер') or 'Если позиции или цены в базе нет, ответ даёт менеджер.',
                   source=self.source, source_file=self.label)
        if st != 'ok':
            res['note'] = ('товар неоднозначен: ' if st == 'ambiguous' else '') + note + ' → уточнит менеджер'
            if 'зеркал' in norm(item_text):
                res['rule'] = self.rule('зеркал', 'лист') or res['rule']
            return res
        res['item'] = {'id': item['id'], 'название': item['название'], 'вид': item['вид'],
                       'цена_за_м2_тг': item.get('цена_за_м2_тг'), 'цена_листа_тг': item.get('цена_листа_тг')}
        if item.get('вид') != 'material' or not item.get('цена_за_м2_тг'):
            res['note'] = 'в базе нет цены за м² для этого товара → уточнит менеджер'
            return res
        res['tariff'] = item['цена_за_м2_тг']
        res['price'] = round(res['area_m2'] * item['цена_за_м2_тг'])
        res['status'] = 'ok'
        res['formula'] = f"{w_mm} × {h_mm} мм ÷ 1 000 000 = {fmt_num(res['area_m2'])} м² × {fmt(item['цена_за_м2_тг'])} ₸/м² = {fmt(res['price'])} ₸"
        return res

    def unit_price(self, item):
        """(цена, единица) — та цена, которую менеджер называет «Почём X?»."""
        if item['вид'] == 'material':
            if item.get('цена_за_м2_тг'):
                return item['цена_за_м2_тг'], UNIT_M2
            if item.get('цена_листа_тг'):
                return item['цена_листа_тг'], UNIT_SHEET
            return None, None
        return item.get('цена_розница_тг'), UNIT_PCS


def fmt(n):
    return f'{int(round(n)):,}'.replace(',', ' ')


def fmt_num(x):
    return f'{x:.2f}'.replace('.', ',')


def material_cost(area_mm2, price_m2):
    """Стоимость замещённого материала для KSM: площадь × цена нового стекла из materials.csv."""
    return area_mm2 / 1e6 * price_m2
