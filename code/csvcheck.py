"""Проверка загружаемых CSV склада и заказов до записи. Ошибки — с номером строки и подсказкой, как исправить."""
import csv, io

COLS = {
    'stock': ['remnant_id', 'material_id', 'длина_мм', 'ширина_мм', 'возраст_дней', 'дефект', 'место'],
    'orders': ['order_id', 'part_id', 'material_id', 'длина_мм', 'ширина_мм', 'премиум', 'тип_изделия'],
}
ID = {'stock': 'remnant_id', 'orders': 'part_id'}
FLAG = {'stock': 'дефект', 'orders': 'премиум'}
NAME = {'stock': 'склада', 'orders': 'заказов'}


class CsvError(ValueError):
    pass


def parse(kind, content, materials):
    """Возвращает список строк или бросает CsvError с понятным текстом."""
    if kind not in COLS:
        raise CsvError('Неизвестный тип файла: выберите «Склад» или «Заказы».')
    text = content.lstrip('﻿')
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
    errs, seen = [], {}
    for i, r in enumerate(rows, start=2):  # строка 1 — заголовок
        rid = (r.get(ID[kind]) or '').strip()
        if not rid:
            errs.append(f'строка {i}: пустой {ID[kind]} — укажите уникальный номер')
        elif rid in seen:
            errs.append(f'строка {i}: {ID[kind]} {rid} уже был в строке {seen[rid]} — номера должны быть разными')
        else:
            seen[rid] = i
        if kind == 'orders' and not (r.get('order_id') or '').strip():
            errs.append(f'строка {i}: пустой order_id — укажите номер заказа')
        mid = (r.get('material_id') or '').strip()
        if mid not in materials:
            errs.append(f'строка {i}: материал «{mid}» не из materials.csv — допустимо: {", ".join(sorted(materials))}')
        for c in ('длина_мм', 'ширина_мм'):
            v = (r.get(c) or '').strip()
            if not v.isdigit() or int(v) <= 0:
                errs.append(f'строка {i}: {c} = «{v}» — нужно целое число миллиметров больше нуля')
        if kind == 'stock':
            v = (r.get('возраст_дней') or '').strip()
            if not v.isdigit():
                errs.append(f'строка {i}: возраст_дней = «{v}» — нужно целое число дней (0, если не знаете)')
        f = (r.get(FLAG[kind]) or '').strip()
        if f not in ('0', '1'):
            errs.append(f'строка {i}: {FLAG[kind]} = «{f}» — нужно 0 или 1')
        if len(errs) >= 8:
            break
    if errs:
        more = ' Показаны первые 8 ошибок.' if len(errs) >= 8 else ''
        raise CsvError('Файл не загружен, прежние данные не изменены. Исправьте: ' + '; '.join(errs) + '.' + more)
    return rows
