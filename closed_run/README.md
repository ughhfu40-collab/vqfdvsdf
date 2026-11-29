# closed_run — регламент закрытого прогона (29 ноября, время Астаны)

| Время | Что делаем |
|---|---|
| до 10:00 | Свежий клон ветки, проверка репетиции (шаг 0). Ноутбук на зарядке, Python 3.9+. |
| 10:00 | Скачать пять файлов организаторов в `data/closed/` (папка в `.gitignore`, в git не попадает). |
| 10:00–10:12 | Шаг 1: экспорт — не дольше 10 мин (`--budget 600`), полный проверенный комплект на диске уже через ≈ 25 с. |
| 10:02–10:15 | Шаг 1а (второй человек, параллельно с экспортом): заявки в интерфейс, «Проверка менеджеров», независимый пересчёт M1–M5, путь «остаток → цена → ответ → напоминание». |
| 10:12–10:20 | Шаг 2: проверки пяти CSV валидаторами. |
| до 11:00 | Шаг 3: загрузить пять CSV в подпапку `closed_run` на Google Диске. **Отсечка по времени создания файлов на Диске — 11:05.** |
| до 12:00 | Отправить ссылку на папку проекта («все, у кого есть ссылка») в личном кабинете, раздел «Сдача». |

## Шаг 0. Репетиция на открытых данных (накануне или в 9:30)

```bash
git clone -b feature/ksm-cena-vybora https://github.com/ughhfu40-collab/vqfdvsdf ksm && cd ksm
```

```bash
python3 code/export.py --stock data/open/stock_open.csv --orders data/open/orders_open.csv --questions data/open/questions_open.csv --apps rehearsal_open/applications_260_nolabel.csv --dialogs data/open/dialogs_open.csv --out /tmp/rehearsal
```

Ожидаем в конце `ИТОГ: комплект прошёл проверку` и покрытие 59,08 % (на ноутбуке команды 7–10 мин: 398 с на Python 3.14, 523 с на 3.15; в финальном аудите 29.11 из чистого клона — 600 с, срок `--budget` оборвал последний сид, итог тот же 59,08 % и все пять файлов совпали с репетицией; на более медленном компьютере срок `--budget` может оборвать последние сиды — тогда покрытие чуть ниже, а комплект всё равно полный и проверенный). Файлы должны совпасть с `rehearsal_open/closed_run/`:

```bash
for f in solution sale_cards answers picks verdicts; do cmp /tmp/rehearsal/$f.csv rehearsal_open/closed_run/$f.csv && echo "$f совпадает"; done
```

## Шаг 1. Экспорт (10:00)

Файлы организаторов: `stock_closed_A.csv`, `orders_closed_A.csv`, `questions_closed.csv`, `applications_closed.csv`, `dialogs_closed.csv` → в `data/closed/`. Если имена другие, поправьте их в команде. **Не открывайте и не пересохраняйте их в Excel:** BOM экспорт переносит, но разделитель «;» после пересохранения он не прочитает. Смотреть файлы — в текстовом редакторе или в браузере.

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

## Шаг 1а. Заявки в интерфейсе и «Проверка менеджеров» (10:02, параллельно с экспортом)

Экспорт из шага 1 работает в своём окне и интерфейс не трогает. Делает второй человек на том же ноутбуке:

1. Запустить KSM (`KSM-start-macOS.command` / `KSM-start-Windows.bat` или `python3 code/app.py --open`).
2. «Склад» → «Данные» → «Файлы CSV или JSON» → выбрать `data/closed/applications_closed.csv` → «Проверить и загрузить». Ждём зелёное «Загружено: Заявки — applications_closed.csv (260)».
3. Открыть «Менеджеры» («Проверка менеджеров»). Под заголовком должно быть: «по файлу заявок: **applications_closed.csv**, **260** заявок, загружен <время>». Если там другое имя или число — загружен не тот файл, повторить п. 2.
4. Независимо пересчитать M1–M5 по тому же CSV (свои формулы, не код экрана) и сверить с экраном:

```bash
python3 code/check_managers.py data/closed/applications_closed.csv
```

   Нужно `ИТОГ: экран «Проверка менеджеров» совпадает с независимым пересчётом по CSV`. Если KSM запущен не на 8000 — добавить `--url http://localhost:8001`. Любая строка «РАСХОЖДЕНИЕ» — остановиться и разобраться до защиты.
5. **Колонки `вернулся_за_60_дней` в закрытом файле нет** (так в ТЗ: 260 заявок без метки). Тогда в колонке «Вернувшиеся за 60 дней» — «нет данных», под таблицей пояснение, а `check_managers.py` пишет «колонка … НЕТ». Это ожидаемо и, по окончательному уточнению организаторов, допустимо без штрафа: долю вернувшихся считаем по метке только на открытых данных, на закрытом файле ничего не подставляем и не досчитываем. Средний чек — только по проданным заявкам, время ответа — среднее по всем заявкам менеджера. Остальные показатели (заявки, время ответа, конверсия, повторные, средний чек, сумма заявки, жалобы, скидки) должны совпасть.
6. Путь «остаток → цена → ответ ассистента → напоминание»: «Найти заказ» → любой заказ, у которого есть остаток → видны остаток и ячейка, «Предварительная цена клиенту» с «Как посчитано» → «Вопрос клиента»: «Сколько стоит зеркало AB1012?» — ответ «…уточню у менеджера», вопрос появляется в «Вопросы» → «Зарезервировать» → внизу ответ клиенту и напоминание (подпись «обучена на: открытый набор кейса…», потому что в закрытых заявках нет метки) → «Снять резерв» в шаге 1. После проверки отметить вопрос в «Вопросы» обработанным.

Склад и заказы закрытого набора в интерфейс загружать не обязательно: `solution.csv` строит только шаг 1. Если хотите показать жюри закрытые данные на экране — загрузите `stock_closed_A.csv` и `orders_closed_A.csv` в «Данные» после 11:00, когда пять CSV уже сданы.

## Шаг 2. Проверки (10:12)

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

Если какая-то строка `[НЕ ПРОШЁЛ]` — исправить причину и перезапустить только экспорт; остальные файлы перезапишутся теми же значениями. Даже тогда пять файлов уже лежат в `closed_run/` (экспорт пишет «ВНИМАНИЕ: … НЕ прошёл проверку» и выходит с кодом 1): если времени нет — сдавайте их, это лучше пустой папки. Детали из материала, которого нет на складе, уходят на NEW, экспорт не падает. **Если организаторы дадут свой `materials.csv`** (положить в `data/closed/materials.csv`), путь передаётся по-разному — так устроены сами скрипты:

- `export.py` и `check_submission.py` — ключом `--materials`;
- официальный `validate.py` — **четвёртым позиционным аргументом** (ключа `--materials` у него нет; без аргумента он берёт `materials.csv` из своей папки).

```bash
python3 code/export.py --stock data/closed/stock_closed_A.csv --orders data/closed/orders_closed_A.csv --questions data/closed/questions_closed.csv --apps data/closed/applications_closed.csv --dialogs data/closed/dialogs_closed.csv --materials data/closed/materials.csv --out closed_run
```

```bash
python3 code/check_submission.py --dir closed_run --stock data/closed/stock_closed_A.csv --orders data/closed/orders_closed_A.csv --questions data/closed/questions_closed.csv --apps data/closed/applications_closed.csv --dialogs data/closed/dialogs_closed.csv --materials data/closed/materials.csv
```

```bash
python3 data/open/validate.py data/closed/stock_closed_A.csv data/closed/orders_closed_A.csv closed_run/solution.csv data/closed/materials.csv
```

Если в экспорте есть строка «verdicts.csv: на ручную проверку — …», перечитайте эти диалоги: менеджер назвал цену в единице, для которой в базе нет цены (например, «за лист» у стекла с ценой только за м²). Формат `verdicts.csv` не меняется: там `ERROR` и цена из базы.

### Что можно и что нельзя проверить на закрытых данных

Эталонов жюри (`*_KEY.csv`) на закрытом наборе нет, поэтому баллы ассистента, напоминаний и диалогов заранее не считаются. Проверяется:

- формат и полнота всех пяти файлов — `check_submission.py` (id ответов и диалогов совпадают с входными, 25 разных `app_id` из файла заявок, `ERROR` — с числом);
- раскрой — официальным `validate.py` (`invalid=0`); организаторы подтвердили, что раскрой оценивается по правилам `validate.py`, последовательность сквозных резов не требуется;
- `picks.csv` — по опубликованному правилу организаторов; те же 25 `app_id`, что даёт `ref_precision` из `selfcheck.py`, в том числе при равенствах (тест `test_regressions.py`, п. 8). Фактическую точность возврата на закрытом файле без метки посчитать нельзя;
- выборочно глазами: 3–5 ответов из `answers.csv` (нет ли цены там, где нужен менеджер) и 2–3 вердикта.

Баллы на открытом наборе (36/36, 8/8, CRM 10/10 на `applications_open.csv`) — репетиция, не результат закрытого прогона.

## Чек-лист перед загрузкой

- [ ] В выводе `ИТОГ: комплект прошёл проверку`, шесть строк `[OK]`.
- [ ] `validate.py` по `closed_run/solution.csv`: `invalid=0`.
- [ ] В `closed_run/` ровно пять CSV, нет папок `.stage_*`.
- [ ] `picks.csv` — 25 строк, `sale_cards.csv` — 5 строк, `answers.csv` и `verdicts.csv` — по числу вопросов и диалогов.
- [ ] Файлы `data/closed/` не добавлены в git (`git status` их не показывает).
- [ ] «Проверка менеджеров» показывает `applications_closed.csv`, 260 заявок; `check_managers.py` — «совпадает»; «нет данных» у вернувшихся с пояснением.

## Шаг 3. Сдача

1. Загрузить пять CSV из `closed_run/` в подпапку `closed_run` на Google Диске до 11:00 (крайний срок по времени создания файлов — 11:05).
2. Проект на Диске лежит **распакованным** (не только ZIP). Проверить, что в корне папки есть `README.md`, `code/`, `economics.pdf`, `examples.pdf`, `buyers_top50.csv`, `closed_run/` с пятью итоговыми CSV, а также файлы запуска (`KSM-start-macOS.command`, `KSM-start-Windows.bat`) и данные для демо (`data/open/`, `rehearsal_open/`, `docs/`). Папку `data/closed/` и `data/state/` на Диск не класть. ZIP того же SHA — дополнительная копия рядом.
3. Вписать в `docs/pitch.md` фактические числа: покрытие и ошибки `validate.py`; остальные баллы объявят организаторы.
4. До 12:00 отправить ссылку на папку в личном кабинете.
