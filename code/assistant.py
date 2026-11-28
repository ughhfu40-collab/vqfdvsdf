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


def answer(cat: Catalog, q: str) -> str:
    n = norm(q)
    has = lambda *ws: any(w in n for w in ws)
    # --- правила, которые не зависят от товара
    if has('установ', 'монтаж', 'приедет', 'приедете', 'смонтир', 'выезд'):
        return 'Здравствуйте! Монтаж компания не выполняет: продаём стекло, зеркала, фурнитуру и профили. Детали подскажет менеджер.'
    if has('скидк', 'акци', 'промокод', 'дешевле'):
        return 'Здравствуйте! Скидки и акции я не обещаю: условия называет только менеджер. Передам ваш запрос менеджеру.'
    if has('оплат', 'kaspi', 'каспи', 'картой', 'доставк', 'рассрочк'):
        return 'Здравствуйте! Оплата на сайте не принимается: оплату, Kaspi и доставку согласует менеджер.'
    if has('фацет', 'пескостру', 'гравир', 'фотопечат', 'срок', 'когда будет', 'в наличии', 'наличи'):
        return 'Здравствуйте! В базе нет цены или сведений по этому вопросу. ' + MANAGER
    m = re.search(r'\bab\s*(\d{3,4})\b', n)
    if m:
        if m.group(1) == '1012':  # правило r6 базы знаний
            return 'Здравствуйте! Модели AB1012 в нашем каталоге нет. ' + MANAGER
        return 'Здравствуйте! Цены моделей зеркал AB в базе не указаны, стоимость рассчитывает менеджер. ' + MANAGER
    if has('кромк'):
        if re.search(r'\b4\s*мм', n):
            return 'Здравствуйте! Евро-кромка для стекла и зеркала 4 мм: 300 ₸ за метр.'
        if re.search(r'\b6\s*мм', n):
            return 'Здравствуйте! Евро-кромка для стекла и зеркала 6 мм: 400 ₸ за метр.'
        return 'Здравствуйте! Для этой толщины цену кромки называет менеджер. ' + MANAGER
    item, st, note = cat.find(q)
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
        return s
    d = _dims(q, item)
    m2, sheet = item.get('цена_за_м2_тг'), item.get('цена_листа_тг')
    if d:
        if not m2:
            return f'Здравствуйте! Для «{name}» в базе нет цены за м², расчёт по размерам сделает менеджер.'
        area = d[0] * d[1] / 1e6
        return (f'Здравствуйте! {name}, {d[0]}×{d[1]} мм: {fmt_num(area)} м² × {fmt(m2)} ₸/м² = {fmt(area * m2)} ₸. '
                'Это предварительная цена, окончательную подтвердит менеджер.')
    per_m2 = any(w in n for w in ('м2', 'м²', 'метр', 'квадрат'))
    own = norm(item['название'])
    wants_sheet = re.search(r'цел\w* лист|лист\w* целик|за лист|цен\w* лист|листом', n) or ('лист' in n and 'лист' not in own)
    if wants_sheet and not per_m2:
        if sheet:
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
    m = re.search(r'!\s*(.+?):\s*([\d\s ]+)\s*(тг|₸)', manager)
    name_text = m.group(1) if m else client
    said = float(re.sub(r'\D', '', m.group(2))) if m else None
    item, st, note = cat.find(name_text)
    if st != 'ok':
        item, st, note = cat.find(client)
    res = dict(verdict='OK', correct='', item=None, said=said, kb_price=None, unit=None, status='manager', note=note)
    if st != 'ok' or said is None:
        res['note'] = (note or 'в ответе нет цены') + ' → проверить вручную у менеджера'
        return res
    price, unit = cat.unit_price(item)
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
