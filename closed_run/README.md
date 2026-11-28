# closed_run — регламент закрытого прогона (29 ноября, время Астаны)

| Время | Что делаем |
|---|---|
| до 10:00 | Свежий клон ветки, проверка репетиции (шаг 0). Ноутбук на зарядке, Python 3.9+. |
| 10:00 | Скачать пять файлов организаторов в `data/closed/` (папка в `.gitignore`, в git не попадает). |
| 10:00–10:10 | Шаг 1: экспорт (≈ 2,5 мин на ноутбуке, четыре сида раскроя). |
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

Ожидаем в конце `ИТОГ: комплект прошёл проверку` и покрытие 58,87 %. Файлы должны совпасть с `rehearsal_open/closed_run/`:

```bash
for f in solution sale_cards answers picks verdicts; do cmp /tmp/rehearsal/$f.csv rehearsal_open/closed_run/$f.csv && echo "$f совпадает"; done
```

## Шаг 1. Экспорт (10:00)

Файлы организаторов: `stock_closed_A.csv`, `orders_closed_A.csv`, `questions_closed.csv`, `applications_closed.csv`, `dialogs_closed.csv` → в `data/closed/`. Если имена другие, поправьте их в команде.

```bash
python3 code/export.py --stock data/closed/stock_closed_A.csv --orders data/closed/orders_closed_A.csv --questions data/closed/questions_closed.csv --apps data/closed/applications_closed.csv --dialogs data/closed/dialogs_closed.csv --out closed_run
```

Что делает экспорт:

- `solution.csv` — раскрой. План сида 1 проверяется официальным `validate.py` и сразу пишется на диск. Сиды 2–4 заменяют его, только если проходят `validate.py` без ошибок и закрывают больше площади. Детали, которые `validate.py` не принял бы, уходят на NEW: ошибка стоит −0,3 балла, NEW — ничего. Если время поджимает (`--budget 300` — не дольше 5 мин на сиды), на диске всё равно остаётся проверенный план.
- `sale_cards.csv` — 5 разных остатков, не использованных в итоговом `solution.csv` и не зарезервированных, цена 50 % нового куска, 3 разных покупателя из `buyers_top50.csv`.
- `answers.csv` — ответы ассистента только по базе знаний, по одному на каждый `id` вопросов.
- `picks.csv` — ровно 25 разных `app_id` по опубликованному правилу организаторов (`--crm model` — логистическая регрессия; не используем, см. README).
- `verdicts.csv` — `OK`/`ERROR` и верная цена для каждого диалога.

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

## Шаг 3. Сдача

1. Загрузить пять CSV из `closed_run/` в подпапку `closed_run` на Google Диске до 11:00 (крайний срок по времени создания файлов — 11:05).
2. Проверить, что в корне папки на Диске лежат `README.md`, `code/`, `economics.pdf`, `examples.pdf`, `buyers_top50.csv`, `closed_run/`.
3. Вписать в `docs/pitch.md` фактические числа: покрытие и ошибки `validate.py`; остальные баллы объявят организаторы.
4. До 12:00 отправить ссылку на папку в личном кабинете.
