"""Ассистент по базе знаний и проверка диалогов. Без LLM: детерминированные правила поверх pricing.Catalog.

Ассистент отвечает только тем, что есть в ksm_knowledge_base.json. Всё остальное — «уточню у менеджера».
"""
import re
from pricing import Catalog, norm, fmt, fmt_num, stem, tokens

MANAGER = 'Уточню у менеджера и вернусь с ответом.'


def _dims(q, item):
    """Размер детали из вопроса (пара чисел через ×), не считая чисел из названия товара."""
    own = set(re.findall(r'\d+', item['название'])) if item else set()
    for a, b in re.findall(r'(\d{2,5})\s*x\s*(\d{2,5})', norm(q)):
        if not (a in own and b in own):
            return int(a), int(b)
    return None


def _qty(q, item):
    """Количество штук или листов из вопроса: «30 полкодержателей», «120 штук», «2 листа».
    Не считаем: числа из названия товара, размеры «a×b», порог «от 100», толщину «8 мм», «150 Вт», проценты."""
    n = norm(q)
    own = set(re.findall(r'\d+', item['название'])) if item else set()
    n = re.sub(r'\d+\s*x\s*\d+(\s*x\s*\d+)?', ' ', n)          # размеры
    n = re.sub(r'\bот\s+\d+', ' ', n)                            # «от 100 штук» — порог опта
    m = re.search(r'\b(\d{1,5})\s*(лист|шт)', n)                  # «4 листа», «30 шт» — явное количество
    if m and int(m.group(1)) > 0:
        return int(m.group(1))
    for m in re.finditer(r'\b(\d{1,5})\b(?!\s*(мм|см|вт|w|м\b|метр|%|процент|дн|день|дней))', n):
        if m.group(1) not in own and int(m.group(1)) > 0:
            return int(m.group(1))
    return None


def _meters(q):
    """Длина в метрах: «3 метра», «2,5 м» (не «мм»)."""
    m = re.search(r'(\d+(?:[.,]\d+)?)\s*(?:м\b|метр|пог)', q.lower().replace('ё', 'е'))
    return float(m.group(1).replace(',', '.')) if m else None


def _unknown_word(cat, q):
    """Слово запроса, которого нет ни в одной позиции каталога («триплекс»): тогда список похожих цен не даём —
    это была бы цена не того товара."""
    stop = {'скольк', 'стоит', 'стоят', 'почем', 'цен', 'нужн', 'надо', 'хочу', 'купит', 'будет', 'выйдет', 'какая',
            'какой', 'подскажит', 'пожалуйст', 'здравствуйт', 'добр', 'ден', 'метр', 'квадратн', 'квадрат', 'лист',
            'листом', 'целик', 'цел', 'штук', 'размер', 'есть', 'вас', 'нас', 'мне', 'для', 'это', 'сумм', 'заказ',
            'розниц', 'розничн', 'оптов', 'оптом', 'стоимост', 'посчитайт', 'посчитат', 'рассчитайт', 'нужен', 'нужна',
            'сколько', 'дайте', 'скажит', 'интересует', 'интересуют', 'возьм', 'возьмем', 'купим', 'берем', 'общая',
            'итого', 'получится', 'обойдется', 'обойдет', 'скольк', 'хотел', 'хотим', 'можно', 'тысяч', 'метров', 'метра'}
    from pricing import SYN
    vocab = {w for i in cat.items for w in i['_tok'] + i['_code']}
    for w in tokens(q):
        s = SYN.get(stem(w), stem(w))
        if not w.isalpha() or len(w) < 5 or len(s) < 4 or s in stop or s in vocab:
            continue
        if any(len(v) >= 4 and len(s) >= 4 and (s.startswith(v) or v.startswith(s)) for v in vocab):
            continue
        return w
    return None


def _partial(cat, q, item):
    """Найден ли товар по части слов названия (не все слова позиции есть в вопросе)."""
    return any(sc[3] is item and sc[0] < 1.0 for sc in cat._score(q))


HANDOFF = (MANAGER, 'Передам ваш запрос менеджеру.')


def answer_full(cat: Catalog, q: str) -> dict:
    """Ответ и признак «передать менеджеру» (handoff): база не отвечает, запрос неоднозначен или нужен менеджер."""
    text = answer(cat, q)
    return dict(text=text, handoff=any(h in text for h in HANDOFF))


def _edge_rates(rule_text):
    """Тарифы кромки из текста правила активной базы: «4 мм — 300 ₸ за метр, 6 мм — 400 ₸» → {4: 300, 6: 400}."""
    out = {}
    for t, p in re.findall(r'(\d{1,2})\s*мм\s*[—–-]\s*(\d[\d\s\u00a0]*)\s*(?:₸|тг)', rule_text or ''):
        out[int(t)] = int(re.sub(r'\D', '', p))
    return out


def _ab_rule(cat):
    """Правило о моделях зеркал AB из активной базы: диапазон моделей и модели, которых нет в каталоге."""
    t = cat.rule('ab')
    if not t:
        return None
    rng = re.search(r'AB\s*(\d{3,4})\s*[–—-]\s*AB\s*(\d{3,4})', t, re.I)
    absent = set(re.findall(r'[Мм]одел\w*\s+AB\s*(\d{3,4})\s+в\s+каталоге\s+нет', t))
    return dict(text=t, lo=int(rng.group(1)) if rng else None, hi=int(rng.group(2)) if rng else None, absent=absent)


def answer(cat: Catalog, q: str) -> str:
    n = norm(q)
    has = lambda *ws: any(w in n for w in ws)
    hello = 'Здравствуйте! '
    # --- правила из активной базы знаний (поиск по смыслу правила, не по id): нет правила — к менеджеру
    if has('установ', 'монтаж', 'приедет', 'приедете', 'смонтир', 'выезд'):
        r = cat.rule('монтаж')
        return hello + (f'{r} Детали подскажет менеджер.' if r else 'В базе нет сведений о монтаже. ' + MANAGER)
    if has('скидк', 'акци', 'промокод', 'дешевле'):
        r = cat.rule('скид')
        return hello + (f'{r} Передам ваш запрос менеджеру.' if r else 'Условия скидок в базе не указаны. ' + MANAGER)
    if has('оплат', 'kaspi', 'каспи', 'картой', 'доставк', 'рассрочк'):
        r = cat.rule('оплат') or cat.rule('доставк')
        return hello + (f'{r} Передам ваш запрос менеджеру.' if r else 'Об оплате и доставке в базе сведений нет. ' + MANAGER)
    if has('фацет', 'пескостру', 'гравир', 'фотопечат', 'срок', 'когда будет', 'в наличии', 'наличи'):
        return hello + 'В базе нет цены или сведений по этому вопросу. ' + MANAGER
    m = re.search(r'\bab\s*(\d{3,4})\b', n)
    if m:
        ab = _ab_rule(cat)
        code = m.group(1)
        if ab and code in ab['absent']:
            return hello + f'Модели AB{code} в нашем каталоге нет. ' + MANAGER
        if ab and ab['lo'] and ab['lo'] <= int(code) <= ab['hi']:
            return hello + 'Цены моделей зеркал AB в базе не указаны, стоимость рассчитывает менеджер. ' + MANAGER
        return hello + f'Модели AB{code} в нашей базе нет. ' + MANAGER
    if has('кромк'):
        rates = _edge_rates(cat.rule('кромк'))
        tm = re.search(r'\b(\d{1,2})\s*мм', n)
        rate = rates.get(int(tm.group(1))) if tm else None
        if rate is None:
            return hello + 'Для этой толщины цену кромки называет менеджер. ' + MANAGER
        s = f"{hello}Евро-кромка для стекла и зеркала {tm.group(1)} мм: {fmt(rate)} ₸ за метр."
        L = _meters(q)
        if L:
            s += f' {fmt_num(L).replace(",00", "")} м × {fmt(rate)} ₸ = {fmt(L * rate)} ₸. Окончательную цену подтвердит менеджер.'
        return s
    item, st, note = cat.find(q)
    # Слово, которого нет ни в одной позиции («матовое», «триплекс»), при неполном совпадении названия:
    # иначе ответ был бы ценой другого товара.
    if (st != 'ok' or _partial(cat, q, item)) and _unknown_word(cat, q):
        return 'Здравствуйте! Такой позиции нет в нашей базе. ' + MANAGER
    thick = set(re.findall(r'\b(\d{1,2})\s*мм', n))
    if st == 'ambiguous' and thick:
        opts = cat.candidates(q)
        if opts and not any(t in re.findall(r'\d+', o['название']) for o in opts for t in thick):
            return f"Здравствуйте! Позиции толщиной {', '.join(sorted(thick))} мм в нашей базе нет. " + MANAGER
    if st == 'ambiguous':
        opts = cat.candidates(q)
        if opts and all(o['вид'] == 'material' and o.get('цена_за_м2_тг') for o in opts):
            lst = '; '.join(f"{o['название']} — {fmt(o['цена_за_м2_тг'])} ₸ за м²" for o in opts)
            return f'Здравствуйте! В базе несколько позиций: {lst}. Уточните, какой лист нужен, и я посчитаю.'
    if st != 'ok':
        return 'Здравствуйте! ' + ('Уточните, пожалуйста, какой именно товар или лист нужен. ' if st == 'ambiguous' else 'Такой позиции нет в нашей базе. ') + MANAGER
    name = item['название']
    if item['вид'] != 'material':
        r, w = item.get('цена_розница_тг'), item.get('цена_от_100_шт_тг')
        if r is None:
            return f'Здравствуйте! Цены на «{name}» в базе нет. ' + MANAGER
        s = f'Здравствуйте! {name}: {fmt(r)} ₸ в розницу'
        s += f', {fmt(w)} ₸ за штуку при заказе от 100 штук.' if w else '. Цену от 100 штук уточнит менеджер.'
        k = _qty(q, item)
        if k and k > 1:
            if k >= 100 and not w:
                return s
            unit = w if k >= 100 else r
            s += f' За {k} шт.: {k} × {fmt(unit)} ₸ = {fmt(k * unit)} ₸ ({"оптовая" if k >= 100 else "розничная"} цена).'
        return s
    d = _dims(q, item)
    m2, sheet = item.get('цена_за_м2_тг'), item.get('цена_листа_тг')
    if d:
        if not m2:
            return f'Здравствуйте! Для «{name}» в базе нет цены за м², расчёт по размерам сделает менеджер.'
        area = d[0] * d[1] / 1e6
        return (f'Здравствуйте! {name}, {d[0]}×{d[1]} мм: {fmt_num(area)} м² × {fmt(m2)} ₸/м² = {fmt(area * m2)} ₸. '
                'Это предварительная цена, окончательную подтвердит менеджер.')
    per_m2 = bool(re.search(r'м2|м²|метр|квадратн|\bквадрат\b|\bкв\b', n))  # «квадратик» — название, не м²
    own = norm(item['название'])
    wants_sheet = (re.search(r'цел\w* лист|лист\w* целик|за лист|цен\w* лист|листом|\d+\s*лист(а|ов)\b|\bлист(а|ов)\b', n)
                   or ('лист' in n and 'лист' not in own))
    if wants_sheet and not per_m2:
        if sheet:
            k = _qty(q, item)
            if k and k > 1:
                word = 'лист' if k % 10 == 1 and k % 100 != 11 else 'листа' if 2 <= k % 10 <= 4 and not 12 <= k % 100 <= 14 else 'листов'
                return f'Здравствуйте! {name}: целый лист {fmt(sheet)} ₸; {k} {word} × {fmt(sheet)} ₸ = {fmt(k * sheet)} ₸.'
            return f'Здравствуйте! {name}: целый лист {fmt(sheet)} ₸.'
        return f'Здравствуйте! Цены целого листа «{name}» в базе нет. ' + MANAGER
    if m2:
        return f'Здравствуйте! {name}: {fmt(m2)} ₸ за м².'
    if sheet:
        return f'Здравствуйте! {name}: продаётся листом, {fmt(sheet)} ₸ за лист; цены за м² в базе нет.'
    return f'Здравствуйте! Цены на «{name}» в базе нет. ' + MANAGER


# ------------------------------------------------------------------ проверка диалогов
def check_dialog(cat: Catalog, client: str, manager: str):
    """Возвращает dict(verdict, correct, item, said, kb_price, unit, status, note)."""
    # Цена в ответе менеджера в любой форме: «: 15 500 тг.», «— 20 000 тг», «11 000 ₸ за м²», «12000 тенге».
    m = re.search(r'(\d[\d\s  ]*(?:[.,]\d+)?)\s*(?:тг|₸|тенге)', manager)
    said = float(re.sub(r'[^\d.]', '', m.group(1).replace(',', '.'))) if m else None
    # Товар — по вопросу клиента; если там неоднозначно, по ответу менеджера.
    item, st, note = cat.find(client)
    if st != 'ok':
        item, st, note = cat.find(manager)
    res = dict(verdict='OK', correct='', item=None, said=said, kb_price=None, unit=None, status='manager', note=note)
    if st != 'ok' or said is None:
        res['note'] = (note or 'в ответе нет цены') + ' → проверить вручную у менеджера'
        return res
    price, unit = cat.unit_price(item)
    # Клиент спрашивает про лист (а «лист» не часть названия) — сверяем с ценой листа.
    if 'лист' in norm(client) and 'лист' not in norm(item['название']) and item.get('цена_листа_тг'):
        price, unit = item['цена_листа_тг'], 'тг/лист'
    res.update(item=item['название'], kb_price=price, unit=unit)
    if price is None:
        res['note'] = 'в базе нет цены → проверить вручную у менеджера'
        return res
    res['status'] = 'ok'
    if abs(said - price) > 0.5:
        res.update(verdict='ERROR', correct=price)
    else:
        res['correct'] = price
    return res
