"""Проверка загружаемых файлов кейса (раздел 5) до записи. Ошибки — по-русски, с колонкой или номером строки.

Типы: stock, orders, materials, applications, questions, dialogs (CSV) и kb (ksm_knowledge_base.json).
"""
import csv, io, json

COLS = {
    'stock': ['remnant_id', 'material_id', 'длина_мм', 'ширина_мм', 'возраст_дней', 'дефект', 'место'],
    'orders': ['order_id', 'part_id', 'material_id', 'длина_мм', 'ширина_мм', 'премиум', 'тип_изделия'],
    'materials': ['material_id', 'название', 'толщина_мм', 'цена_нового_стекла_тг_за_м2', 'закалённое'],
    'applications': ['app_id', 'client_id', 'день_года', 'manager', 'группа_товара', 'сумма_тг', 'канал', 'тип_клиента',
                     'прошлых_заявок', 'дней_с_последнего_контакта', 'жалоба', 'доставка', 'скидка', 'ответ_через_мин', 'продано'],
    'questions': ['id', 'question'],
    'dialogs': ['id', 'client', 'manager'],
}
ID = {'stock': 'remnant_id', 'orders': 'part_id', 'materials': 'material_id', 'applications': 'app_id', 'questions': 'id', 'dialogs': 'id'}
NAME = {'stock': 'склада', 'orders': 'заказов', 'materials': 'материалов', 'applications': 'заявок',
        'questions': 'вопросов', 'dialogs': 'диалогов', 'kb': 'базы знаний'}
TITLE = {'stock': 'Склад', 'orders': 'Заказы', 'materials': 'Материалы', 'kb': 'База знаний (каталог и правила)',
         'applications': 'Заявки', 'questions': 'Вопросы клиентов', 'dialogs': 'Диалоги менеджеров'}
LABEL = 'вернулся_за_60_дней'  # в обучающем файле есть, в рабочем (закрытом) — нет


class CsvError(ValueError):
    pass


def detect(name, content):
    """Тип файла по содержимому (первой строке), а не по имени: менеджер просто выбирает файлы."""
    text = (content or '').lstrip('﻿').lstrip()
    if (name or '').lower().endswith('.json') or text.startswith('{'):
        return 'kb'
    try:
        head = [c.strip() for c in next(csv.reader(io.StringIO(text)), [])]
    except csv.Error as e:
        raise CsvError(f'Не удалось прочитать заголовок файла «{name}»: {e}.') from e
    hs = set(head)
    if {'x_mm', 'y_mm', 'rot'} <= hs:
        raise CsvError(f'«{name}» — файл решения (solution.csv). Его не загружают: инструмент строит раскрой сам. '
                       'Загрузите склад (stock*.csv) и заказы (orders*.csv).')
    if 'remnant_id' in hs:
        return 'stock'
    if 'part_id' in hs:
        return 'orders'
    if 'цена_нового_стекла_тг_за_м2' in hs or ('material_id' in hs and 'закалённое' in hs):
        return 'materials'
    if 'app_id' in hs:
        return 'applications'
    if {'client', 'manager'} <= hs:
        return 'dialogs'
    if 'question' in hs:
        return 'questions'
    hint = ' Похоже, разделитель «;» — сохраните файл с разделителем «,».' if len(head) == 1 and ';' in head[0] else ''
    raise CsvError(f'Не удалось определить, что в файле «{name}». Первая строка: «{",".join(head)[:120]}». '
                   f'Ожидаются файлы кейса: склад, заказы, materials.csv, заявки, вопросы, диалоги или ksm_knowledge_base.json.{hint}')


def _read(kind, content):
    text = (content or '').lstrip('﻿')
    if not text.strip():
        raise CsvError(f'Файл {NAME[kind]} пустой. Загрузите CSV с заголовком: {",".join(COLS[kind])}.')
    try:
        reader = csv.DictReader(io.StringIO(text))
        header = reader.fieldnames or []
        rows = list(reader)
    except csv.Error as e:
        raise CsvError(f'Файл не читается как CSV ({e}). Сохраните его как CSV в кодировке UTF-8 с разделителем «,».')
    missing = [c for c in COLS[kind] if c not in header]
    if missing:
        hint = ' Похоже, разделитель «;» — сохраните файл с разделителем «,».' if len(header) == 1 and ';' in header[0] else ''
        raise CsvError(f'В файле {NAME[kind]} нет колонок: {", ".join(missing)}. Первая строка должна быть: '
                       f'{",".join(COLS[kind])}.{hint}')
    if not rows:
        raise CsvError(f'В файле {NAME[kind]} есть заголовок, но нет ни одной строки данных.')
    return header, rows


def _int(errs, i, r, c, minimum=0, what='целое число'):
    v = (r.get(c) or '').strip()
    if not v.lstrip('-').isdigit() or int(v) < minimum:
        errs.append(f'строка {i}: {c} = «{v}» — нужно {what}')


def _flag(errs, i, r, c, allow_empty=False):
    v = (r.get(c) or '').strip()
    if v not in ('0', '1') and not (allow_empty and v == ''):
        errs.append(f'строка {i}: {c} = «{v}» — нужно 0 или 1')


def parse(kind, content, materials=()):
    """Возвращает список строк или бросает CsvError с понятным текстом. materials — допустимые material_id."""
    if kind not in COLS:
        raise CsvError('Неизвестный тип файла.')
    header, rows = _read(kind, content)
    errs, seen = [], {}
    for i, r in enumerate(rows, start=2):  # строка 1 — заголовок
        extra = [v for v in (r.get(None) or []) if (v or '').strip()]
        if extra:  # лишняя запятая или две строки слились в одну — значения сдвинулись бы молча
            errs.append(f'строка {i}: значений больше, чем колонок (лишнее: «{",".join(extra)[:60]}») — '
                        'проверьте запятые и перевод строки')
        rid = (r.get(ID[kind]) or '').strip()
        if not rid:
            errs.append(f'строка {i}: пустой {ID[kind]} — укажите уникальный номер')
        elif rid in seen:
            errs.append(f'строка {i}: {ID[kind]} {rid} уже был в строке {seen[rid]} — номера должны быть разными')
        else:
            seen[rid] = i
        if kind in ('stock', 'orders'):
            if kind == 'orders' and not (r.get('order_id') or '').strip():
                errs.append(f'строка {i}: пустой order_id — укажите номер заказа')
            mid = (r.get('material_id') or '').strip()
            if mid not in materials:
                errs.append(f'строка {i}: материал «{mid}» не из materials.csv — допустимо: {", ".join(sorted(materials))}. '
                            'Если это новый материал, загрузите вместе с этим файлом materials.csv, где он есть')
            for c in ('длина_мм', 'ширина_мм'):
                _int(errs, i, r, c, 1, 'целое число миллиметров больше нуля')
            if kind == 'stock':
                _int(errs, i, r, 'возраст_дней', 0, 'целое число дней (0, если не знаете)')
            _flag(errs, i, r, 'дефект' if kind == 'stock' else 'премиум')
        elif kind == 'materials':
            if not (r.get('название') or '').strip():
                errs.append(f'строка {i}: пустое название')
            _int(errs, i, r, 'цена_нового_стекла_тг_за_м2', 1, 'цена в тенге за м² — целое число больше нуля')
            v = (r.get('толщина_мм') or '').strip().replace(',', '.')
            try:
                if float(v) <= 0:
                    raise ValueError
            except ValueError:
                errs.append(f'строка {i}: толщина_мм = «{v}» — нужно число миллиметров')
            _flag(errs, i, r, 'закалённое')
        elif kind == 'applications':
            for c in ('день_года', 'сумма_тг', 'прошлых_заявок', 'дней_с_последнего_контакта', 'ответ_через_мин'):
                _int(errs, i, r, c, 0, 'целое число 0 или больше')
            for c in ('жалоба', 'доставка', 'скидка', 'продано'):
                _flag(errs, i, r, c)
            if LABEL in header:
                _flag(errs, i, r, LABEL, allow_empty=True)
            if not (r.get('manager') or '').strip() or not (r.get('client_id') or '').strip():
                errs.append(f'строка {i}: пустой manager или client_id')
        elif kind == 'questions':
            if not (r.get('question') or '').strip():
                errs.append(f'строка {i}: пустой question')
        elif kind == 'dialogs':
            if not (r.get('client') or '').strip() or not (r.get('manager') or '').strip():
                errs.append(f'строка {i}: пустой client или manager')
        if len(errs) >= 8:
            break
    if errs:
        more = ' Показаны первые 8 ошибок.' if len(errs) >= 8 else ''
        raise CsvError('Файл не загружен, прежние данные не изменены. Исправьте: ' + '; '.join(errs) + '.' + more)
    return rows


def parse_kb(content):
    """ksm_knowledge_base.json: «товары» с ценами и «правила». Возвращает словарь или бросает CsvError."""
    try:
        kb = json.loads((content or '').lstrip('﻿'))
    except json.JSONDecodeError as e:
        raise CsvError(f'Файл базы знаний не читается как JSON: строка {e.lineno}, позиция {e.colno} ({e.msg}). '
                       'Сохраните файл как JSON в UTF-8, как ksm_knowledge_base.json из пакета кейса.')
    if not isinstance(kb, dict) or not isinstance(kb.get('товары'), list) or not isinstance(kb.get('правила'), list):
        raise CsvError('В базе знаний должны быть списки «товары» и «правила», как в ksm_knowledge_base.json из пакета кейса.')
    errs, seen = [], set()
    price_keys = ('цена_за_м2_тг', 'цена_листа_тг', 'цена_розница_тг', 'цена_от_100_шт_тг')
    for n, t in enumerate(kb['товары'], start=1):
        if not isinstance(t, dict):
            errs.append(f'товар №{n}: запись должна быть объектом')
            continue
        tid, name = str(t.get('id') or '').strip(), str(t.get('название') or '').strip()
        if not tid or not name:
            errs.append(f'товар №{n}: нужны поля «id» и «название»')
        elif tid in seen:
            errs.append(f'товар №{n}: id «{tid}» повторяется')
        seen.add(tid)
        if t.get('вид') not in ('material', 'hardware'):
            errs.append(f'товар «{name or n}»: «вид» должен быть material или hardware')
        for k in price_keys:
            v = t.get(k)
            if v is not None and (not isinstance(v, (int, float)) or v <= 0):
                errs.append(f'товар «{name or n}»: {k} = «{v}» — нужно число больше нуля или null')
        if not any(t.get(k) for k in price_keys):
            errs.append(f'товар «{name or n}»: нет ни одной цены')
        if len(errs) >= 8:
            break
    for n, r in enumerate(kb['правила'], start=1):
        if not isinstance(r, dict) or not str(r.get('правило') or '').strip():
            errs.append(f'правило №{n}: нужно поле «правило» с текстом')
    if not kb['товары']:
        errs.append('список «товары» пустой')
    if errs:
        raise CsvError('База знаний не загружена, действует прежняя. Исправьте: ' + '; '.join(errs[:8]) + '.')
    return kb
