# closed_run — регламент закрытого прогона (29 ноября, время Астаны)

| Время | Что делаем |
|---|---|
| до 10:00 | Свежий клон ветки, проверка репетиции (шаг 0). Ноутбук на зарядке, Python 3.9+. |
| 10:00 | Скачать пять файлов организаторов в `data/closed/` (папка в `.gitignore`, в git не попадает). |
| 10:00–10:12 | Шаг 1: экспорт — не дольше 10 мин (`--budget 600`), полный проверенный комплект на диске уже через ≈ 20 с. |
| 10:10–10:20 | Шаг 2: проверки. |
| до 10:45 | Шаг 3: загрузить пять CSV в подпапку `closed_run` на Google Диске. **Файлы позже 11:05 не принимаются.** |
| до 12:00 | Отправить ссылку на папку проекта («все, у кого есть ссылка») в личном кабинете, раздел «Сдача». |

## Шаг 0. Репетиция на открытых данных (накануне или в 9:30)

```bash
git clone -b feature/ksm-cena-vybora https://github.com/ughhfu40-collab/vqfdvsdf ksm && cd ksm
```

```bash
python3 code/export.py --stock data/open/stock_open.csv --orders data/open/orders_open.csv --questions data/open/questions_open.csv --apps rehearsal_open/applications_260_nolabel.csv --dialogs data/open/dialogs_open.csv --out /tmp/rehearsal
```

Ожидаем в конце `ИТОГ: комплект прошёл проверку` и покрытие 59,08 % (на ноутбуке команды ≈ 7 мин; на более медленном компьютере срок `--budget` может оборвать последние сиды — тогда покрытие чуть ниже, а комплект всё равно полный и проверенный). Файлы должны совпасть с `rehearsal_open/closed_run/`:

```bash
for f in solution sale_cards answers picks verdicts; do cmp /tmp/rehearsal/$f.csv rehearsal_open/closed_run/$f.csv && echo "$f совпадает"; done
```

## Шаг 1. Экспорт (10:00)

Файлы организаторов: `stock_closed_A.csv`, `orders_closed_A.csv`, `questions_closed.csv`, `applications_closed.csv`, `dialogs_closed.csv` → в `data/closed/`. Если имена другие, поправьте их в команде.

```bash
python3 code/export.py --stock data/closed/stock_closed_A.csv --orders data/closed/orders_closed_A.csv --questions data/closed/questions_closed.csv --apps data/closed/applications_closed.csv --dialogs data/closed/dialogs_closed.csv --out closed_run
```

Быстрый запасной вариант (только базовый план, ≈ 20 с) — если что-то пошло не так или времени мало:

```bash
python3 code/export.py --stock data/closed/stock_closed_A.csv --orders data/closed/orders_closed_A.csv --questions data/closed/questions_closed.csv --apps data/closed/applications_closed.csv --dialogs data/closed/dialogs_closed.csv --out closed_run --seeds 1
```

Что делает экспорт:

- Сначала, за секунды, — `answers.csv`, `picks.csv`, `verdicts.csv` (от раскроя не зависят).
- Базовый раскрой сида 1. Решатель останавливается к сроку `--budget` по монотонным часам и отдаёт лучший найденный план. Полный комплект из пяти файлов (с `sale_cards.csv` из этого же `solution.csv`) собирается в отдельной папке, проверяется `check_submission.py` и `validate.py` и только потом переносится в `closed_run/`.
- Улучшение до срока: каждый материал пересчитывается сидами 2–8, по материалу берётся лучший вариант. Новый комплект заменяет прежний, только если закрывает больше площади и целиком проходит проверку. Сбой или срок оставляют в `closed_run/` прежний полный комплект — его можно сдавать в любой момент.
- Детали, которые `validate.py` не принял бы, уходят на NEW: ошибка стоит −0,3 балла, NEW — ничего.
- `sale_cards.csv` — 5 разных остатков, свободных в итоговом `solution.csv` и не зарезервированных, цена 50 % нового куска, 3 разных покупателя из `buyers_top50.csv`.
- `answers.csv` — только по базе знаний; `picks.csv` — ровно 25 `app_id` по опубликованному правилу организаторов (те же id и порядок, что у `ref_precision` в `selfcheck.py`); `verdicts.csv` — `OK`/`ERROR` и верная цена.

## Шаг 2. Проверки (10:10)

Экспорт в конце сам запускает `code/check_submission.py`. Нужно `ИТОГ: комплект прошёл проверку` и шесть строк `[OK]`:

- `buyers_top50.csv`: 50 организаций, в Астане ≥ 30, категорий ≥ 5;
- `solution.csv`: все детали ровно по разу, ошибок `validate.py` 0;
- `sale_cards.csv`: 5 карточек, остатки свободны, цена 30–70 %, 3 покупателя из списка;
- `answers.csv`: id совпадают с вопросами, пустых нет;
- `picks.csv`: 25 разных `app_id` из файла заявок;
- `verdicts.csv`: id совпадают с диалогами, для `ERROR` — число.

Отдельно официальным скриптом (записать число в питч):

```bash
python3 data/open/validate.py data/closed/stock_closed_A.csv data/closed/orders_closed_A.csv closed_run/solution.csv data/open/materials.csv
```

Повторить проверку комплекта вручную:

```bash
python3 code/check_submission.py --dir closed_run --stock data/closed/stock_closed_A.csv --orders data/closed/orders_closed_A.csv --questions data/closed/questions_closed.csv --apps data/closed/applications_closed.csv --dialogs data/closed/dialogs_closed.csv
```

Если какая-то строка `[НЕ ПРОШЁЛ]` — исправить причину и перезапустить только экспорт; остальные файлы перезапишутся теми же значениями. Если `materials.csv` в закрытом наборе свой, добавить `--materials data/closed/materials.csv` и в экспорт, и в `validate.py`.

## Чек-лист перед загрузкой

- [ ] В выводе `ИТОГ: комплект прошёл проверку`, шесть строк `[OK]`.
- [ ] `validate.py` по `closed_run/solution.csv`: `invalid=0`.
- [ ] В `closed_run/` ровно пять CSV, нет папок `.stage_*`.
- [ ] `picks.csv` — 25 строк, `sale_cards.csv` — 5 строк, `answers.csv` и `verdicts.csv` — по числу вопросов и диалогов.
- [ ] Файлы `data/closed/` не добавлены в git (`git status` их не показывает).

## Шаг 3. Сдача

1. Загрузить пять CSV из `closed_run/` в подпапку `closed_run` на Google Диске до 11:00 (крайний срок по времени создания файлов — 11:05).
2. Проверить, что в корне папки на Диске лежат `README.md`, `code/`, `economics.pdf`, `examples.pdf`, `buyers_top50.csv`, `closed_run/`.
3. Вписать в `docs/pitch.md` фактические числа: покрытие и ошибки `validate.py`; остальные баллы объявят организаторы.
4. До 12:00 отправить ссылку на папку в личном кабинете.
