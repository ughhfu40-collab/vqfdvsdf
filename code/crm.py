"""CRM: показатели менеджеров M1–M5 и выбор 25 заявок для напоминания.

Модель напоминаний — логистическая регрессия на чистом Python, обучается на applications_open.csv
(там есть метка вернулся_за_60_дней). Признаки объяснимы, вклад каждого показывается менеджеру.
"""
import csv, math, collections

NUM = ['прошлых_заявок', 'дней_с_последнего_контакта', 'жалоба', 'доставка', 'скидка', 'ответ_через_мин', 'продано']
CAT = ['manager', 'канал', 'тип_клиента', 'группа_товара']
LABELS = {
    'прошлых_заявок': 'прошлых заявок', 'дней_с_последнего_контакта': 'дней с последнего контакта',
    'жалоба': 'жалоба', 'доставка': 'доставка', 'скидка': 'скидка', 'ответ_через_мин': 'ответ, мин',
    'продано': 'продано', 'log_сумма': 'сумма заявки',
}


def plural(n, one, few, many):
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def phrase(k, a):
    """Признак модели → короткая фраза для менеджера."""
    if '=' in k:
        f, v = k.split('=', 1)
        return {'тип_клиента': f'тип клиента — {v}', 'manager': f'ведёт менеджер {v}', 'канал': f'обращается через {v}',
                'группа_товара': f'покупает группу «{v}»'}.get(f)
    key = {'log_прошлых': 'прошлых_заявок', 'log_сумма': 'сумма_тг'}.get(k, k)
    v = a.get(key)
    if v is None:
        return None
    n = int(float(v))
    return {
        'прошлых_заявок': f"{n} {plural(n, 'прошлая заявка', 'прошлые заявки', 'прошлых заявок')}",
        'дней_с_последнего_контакта': f"{n} {plural(n, 'день', 'дня', 'дней')} с последнего контакта",
        'жалоба': 'без жалоб' if n == 0 else 'была жалоба',
        'скидка': 'получал скидку' if n else 'покупал без скидки',
        'доставка': 'заказывал доставку' if n else 'забирал сам',
        'ответ_через_мин': f"менеджер ответил за {n} мин",
        'продано': 'прошлая заявка закончилась продажей' if n else 'прошлая заявка без продажи',
        'сумма_тг': f"сумма заявки {n:,} ₸".replace(',', ' '),
    }.get(key)


def rd(p):
    with open(p, encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


def manager_stats(apps):
    g = collections.defaultdict(list)
    for a in apps:
        g[a['manager']].append(a)
    out = []
    for m in sorted(g):
        L = g[m]
        n = len(L)
        sold = [a for a in L if a['продано'] == '1']
        mean = lambda k: sum(float(a[k]) for a in L) / n
        row = dict(manager=m, заявок=n,
                   среднее_время_ответа_мин=round(mean('ответ_через_мин'), 1),
                   конверсия=round(mean('продано'), 3),
                   доля_повторных=round(sum(1 for a in L if int(a['прошлых_заявок']) > 0) / n, 3),
                   средний_чек_продажи=round(sum(float(a['сумма_тг']) for a in sold) / len(sold)) if sold else 0,
                   средняя_сумма_заявки=round(mean('сумма_тг')),
                   доля_жалоб=round(mean('жалоба'), 3),
                   доля_со_скидкой=round(mean('скидка'), 3))
        # Метка есть только в обучающем файле. Нет колонки или пустые значения хотя бы в одной строке —
        # долю не считаем (на экране прочерк с пояснением), а не делим на неполные данные.
        if all((a.get('вернулся_за_60_дней') or '') != '' for a in L):
            row['доля_вернувшихся_60д'] = round(mean('вернулся_за_60_дней'), 3)
        out.append(row)
    return out


class ReturnModel:
    def __init__(self):
        self.w = {}
        self.mu, self.sd = {}, {}

    def _raw(self, a):
        f = {k: float(a[k]) for k in NUM}
        f['log_сумма'] = math.log1p(float(a['сумма_тг']))
        f['log_прошлых'] = math.log1p(float(a['прошлых_заявок']))
        for c in CAT:
            f[f'{c}={a[c]}'] = 1.0
        return f

    def _x(self, a):
        f = self._raw(a)
        return {k: ((v - self.mu[k]) / self.sd[k] if k in self.mu else v) for k, v in f.items()}

    def fit(self, apps, epochs=300, lr=0.1, l2=1e-3):
        raws = [self._raw(a) for a in apps]
        for k in list(NUM) + ['log_сумма', 'log_прошлых']:
            vals = [r[k] for r in raws]
            m = sum(vals) / len(vals)
            s = math.sqrt(sum((v - m) ** 2 for v in vals) / len(vals)) or 1
            self.mu[k], self.sd[k] = m, s
        X = [self._x(a) for a in apps]
        y = [float(a['вернулся_за_60_дней']) for a in apps]
        w = collections.defaultdict(float)
        n = len(X)
        for _ in range(epochs):
            g = collections.defaultdict(float)
            for xi, yi in zip(X, y):
                z = w['_b'] + sum(w[k] * v for k, v in xi.items())
                p = 1 / (1 + math.exp(-max(-30, min(30, z))))
                e = p - yi
                g['_b'] += e
                for k, v in xi.items():
                    g[k] += e * v
            for k, v in g.items():
                w[k] -= lr * (v / n + (l2 * w[k] if k != '_b' else 0))
        self.w = dict(w)
        return self

    def score(self, a):
        xi = self._x(a)
        z = self.w.get('_b', 0) + sum(self.w.get(k, 0) * v for k, v in xi.items())
        return 1 / (1 + math.exp(-z))

    def reasons(self, a, top=3):
        xi = self._x(a)
        contrib = sorted(((self.w.get(k, 0) * v, k) for k, v in xi.items()), reverse=True)
        out = []
        for c, k in contrib:
            if c <= 0 or len(out) >= top:
                break
            txt = phrase(k, a)
            if txt and txt not in out:
                out.append(txt)
        return out

    def pick(self, apps, k=25):
        return sorted(apps, key=lambda a: (-self.score(a), a['app_id']))[:k]


def rule_key(x):
    """Опубликованное правило организаторов (selfcheck.py, ref_precision): больше прошлых заявок, без жалобы,
    менеджер не M4, меньше дней с последнего контакта. Равные — в порядке файла (sorted устойчив)."""
    return (-int(x['прошлых_заявок']), int(x['жалоба']), x['manager'] == 'M4', int(x['дней_с_последнего_контакта']))


def rule_pick(apps, k=25):
    return sorted(apps, key=rule_key)[:k]


def train_default(open_apps_path):
    return ReturnModel().fit(rd(open_apps_path))
