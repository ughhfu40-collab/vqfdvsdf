# closed_run

Сюда в воскресенье 10:00–11:00 кладутся пять файлов закрытого прогона: `solution.csv`, `sale_cards.csv`, `answers.csv`, `picks.csv`, `verdicts.csv`.

Команда (файлы организаторов положить в `data/closed/`):

```bash
python3 code/export.py --stock data/closed/stock_closed_A.csv --orders data/closed/orders_closed_A.csv --questions data/closed/questions_closed.csv --apps data/closed/applications_closed.csv --dialogs data/closed/dialogs_closed.csv --out closed_run
```

В конце экспорт сам запускает `code/check_submission.py` и печатает OK или причину по каждому файлу.
