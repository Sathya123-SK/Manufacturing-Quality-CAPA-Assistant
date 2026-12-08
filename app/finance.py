"""Financial impact estimation.

estimate = units_affected * rework_cost_per_unit + downtime_hours * downtime_cost_per_hour

All arithmetic uses Decimal so currency values never suffer float drift. Inputs are parsed
strictly: numbers may arrive as JSON numbers, form strings, or strings with thousands
separators / a rupee sign. Empty values mean "not provided" (treated as 0 in the arithmetic).
"""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

CURRENCY = 'INR'
LIMITS = {
    'quantity_affected': Decimal('1000000'),
    'rework_cost_per_unit': Decimal('100000000'),
    'downtime_hours': Decimal('10000'),
    'downtime_cost_per_hour': Decimal('100000000'),
}
LABELS = {
    'quantity_affected': 'Units affected',
    'rework_cost_per_unit': 'Rework cost per unit',
    'downtime_hours': 'Downtime hours',
    'downtime_cost_per_hour': 'Downtime cost per hour',
}
BASIS = 'units affected × rework cost per unit + downtime hours × downtime cost per hour'


class FinanceInputError(ValueError):
    pass


def parse_amount(field: str, value) -> Decimal:
    if value is None:
        return Decimal(0)
    if isinstance(value, bool):
        raise FinanceInputError(f'{LABELS[field]} must be a number.')
    if isinstance(value, (int, float, Decimal)):
        text = str(value)
    else:
        text = str(value).strip().replace(',', '').replace('₹', '').replace('Rs.', '').replace('Rs', '').strip()
    if text == '':
        return Decimal(0)
    try:
        d = Decimal(text)
    except InvalidOperation:
        raise FinanceInputError(f'{LABELS[field]} must be a number.')
    if not d.is_finite():
        raise FinanceInputError(f'{LABELS[field]} must be a finite number.')
    if d < 0:
        raise FinanceInputError(f'{LABELS[field]} cannot be negative.')
    if d > LIMITS[field]:
        raise FinanceInputError(f'{LABELS[field]} is unrealistically large (maximum {LIMITS[field]:,}).')
    return d


def _money(d: Decimal) -> Decimal:
    return d.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def estimate(quantity_affected=0, rework_cost_per_unit=0, downtime_hours=0, downtime_cost_per_hour=0) -> dict:
    q = parse_amount('quantity_affected', quantity_affected)
    r = parse_amount('rework_cost_per_unit', rework_cost_per_unit)
    h = parse_amount('downtime_hours', downtime_hours)
    c = parse_amount('downtime_cost_per_hour', downtime_cost_per_hour)
    rework = _money(q * r)
    downtime = _money(h * c)
    total = _money(rework + downtime)
    provided = any(x > 0 for x in (q, r, h, c))
    missing = []
    if q > 0 and r == 0:
        missing.append('rework cost per unit')
    if r > 0 and q == 0:
        missing.append('units affected')
    if h > 0 and c == 0:
        missing.append('downtime cost per hour')
    if c > 0 and h == 0:
        missing.append('downtime hours')
    return {
        'currency': CURRENCY,
        'inputs': {'quantity_affected': float(q), 'rework_cost_per_unit': float(r),
                   'downtime_hours': float(h), 'downtime_cost_per_hour': float(c)},
        'rework_cost': float(rework),
        'downtime_cost': float(downtime),
        'total': float(total),
        'provided': provided,
        'incomplete': bool(missing),
        'missing': missing,
        'basis': BASIS,
        'disclaimer': 'Planning estimate from the figures entered; not an accounting value.',
    }
