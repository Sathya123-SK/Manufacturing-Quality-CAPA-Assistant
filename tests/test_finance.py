import pytest
from app import finance
from tests.conftest import INCIDENT


def test_required_scenario_unit():
    e = finance.estimate(20, 150, 2, 2000)
    assert e['rework_cost'] == 3000 and e['downtime_cost'] == 4000 and e['total'] == 7000 and e['provided']


def test_string_inputs_commas_and_rupee_sign():
    e = finance.estimate('20', '1,500', '2.5', '₹2,000')
    assert e['rework_cost'] == 30000 and e['downtime_cost'] == 5000 and e['total'] == 35000


def test_decimal_precision_no_float_drift():
    assert finance.estimate(3, '0.10', 0, 0)['total'] == 0.30


def test_empty_means_not_provided():
    e = finance.estimate('', None, '', '')
    assert e['total'] == 0 and e['provided'] is False


def test_downtime_only_is_not_hidden():
    # regression for the legacy 'complete' gate that hid totals when quantity was 0
    e = finance.estimate(0, 0, 3, 1000)
    assert e['total'] == 3000 and e['provided']


@pytest.mark.parametrize('field,val', [('quantity_affected', -1), ('rework_cost_per_unit', '-5'), ('downtime_hours', 'abc'),
                                       ('downtime_cost_per_hour', 'nan'), ('quantity_affected', 10**9), ('downtime_hours', True)])
def test_invalid_inputs_rejected(field, val):
    with pytest.raises(finance.FinanceInputError):
        finance.estimate(**{field: val})


def test_end_to_end_form_submission_matches_expected(team):
    """Trace: multipart form (as the browser sends) -> parsing -> DB -> detail API -> list API."""
    _, c = team
    r = c['hospital_staff'].post('/api/incidents', data=INCIDENT)
    assert r.status_code == 201, r.text
    est = r.json()['financial_estimate']
    assert (est['rework_cost'], est['downtime_cost'], est['total']) == (3000, 4000, 7000)
    tid = r.json()['id']
    d = c['quality_officer'].get(f'/api/incidents/{tid}').json()
    assert d['estimate']['total'] == 7000 and d['estimated_total'] == 7000
    listed = [i for i in c['quality_officer'].get('/api/incidents').json() if i['id'] == tid][0]
    assert listed['estimated_total'] == 7000


def test_estimate_persisted_in_database_columns(team, env):
    _, c = team
    tid = c['hospital_staff'].post('/api/incidents', data=INCIDENT).json()['id']
    from app.db import db
    con = db()
    row = con.execute('SELECT quantity_affected,rework_cost_per_unit,downtime_hours,downtime_cost_per_hour,estimated_rework_cost,estimated_downtime_cost,estimated_cost FROM tickets WHERE id=?', (tid,)).fetchone()
    con.close()
    assert tuple(row) == (20, 150, 2, 2000, 3000, 4000, 7000)


def test_quality_officer_updates_estimate_and_total_changes(team):
    _, c = team
    tid = c['hospital_staff'].post('/api/incidents', data=INCIDENT).json()['id']
    qo = c['quality_officer']
    assert qo.post(f'/api/incidents/{tid}/start-investigation', json={}).status_code == 200
    r = qo.put(f'/api/incidents/{tid}/investigation', json={'quantity_affected': 10, 'rework_cost_per_unit': 200, 'downtime_hours': 1.5, 'downtime_cost_per_hour': 1000})
    assert r.status_code == 200, r.text
    assert qo.get(f'/api/incidents/{tid}').json()['estimate']['total'] == 3500


def test_invalid_finance_values_rejected_by_api(team):
    _, c = team
    bad = dict(INCIDENT, quantity_affected='-4')
    assert c['hospital_staff'].post('/api/incidents', data=bad).status_code == 400
    bad = dict(INCIDENT, downtime_hours='lots')
    assert c['hospital_staff'].post('/api/incidents', data=bad).status_code == 400


def test_preview_endpoint(team):
    _, c = team
    r = c['hospital_staff'].post('/api/finance/estimate', json={'quantity_affected': 20, 'rework_cost_per_unit': 150, 'downtime_hours': 2, 'downtime_cost_per_hour': 2000})
    assert r.json()['total'] == 7000
    assert c['hospital_staff'].post('/api/finance/estimate', json={'quantity_affected': -1}).status_code == 400


# ----------------------------------------------------------------------------- v2 edge-case verification
from decimal import Decimal


def test_limits_boundaries():
    top = finance.estimate(1_000_000, 100_000_000, 10_000, 100_000_000)
    assert top['rework_cost'] == 1e14 and top['downtime_cost'] == 1e12 and top['total'] == 101_000_000_000_000.0
    for f, v in (('quantity_affected', 1_000_001), ('rework_cost_per_unit', 100_000_001), ('downtime_hours', 10_001), ('downtime_cost_per_hour', 100_000_001)):
        with pytest.raises(finance.FinanceInputError):
            finance.estimate(**{f: v})


def test_zero_and_empty_and_whitespace():
    for z in (0, '0', '0.00', '', '   ', None):
        e = finance.estimate(z, z, z, z)
        assert e['total'] == 0 and not e['provided'] and not e['incomplete']


@pytest.mark.parametrize('args,total', [((2.5, 100, 0, 0), 250), (('3', '0.10', 0, 0), 0.3), ((0, 0, '1.5', '1000'), 1500), (('1e3', '2', 0, 0), 2000),
                                        (('1,000', '₹2,50.5', 0, 0), 250500), ((7, '19.99', 0, 0), 139.93)])
def test_decimal_and_formatted_inputs(args, total):
    assert finance.estimate(*args)['total'] == pytest.approx(total, abs=1e-9)


@pytest.mark.parametrize('bad', ['Infinity', '-Infinity', 'NaN', '1e999999', '--5', '5 units', 'three', [], {}])
def test_garbage_rejected(bad):
    with pytest.raises(finance.FinanceInputError):
        finance.estimate(bad)


def test_missing_cost_information_is_flagged_not_silently_zero():
    e = finance.estimate(20, 0, 0, 0)
    assert e['total'] == 0 and e['provided'] and e['incomplete'] and e['missing'] == ['rework cost per unit']
    e = finance.estimate(0, 0, 3, 0)
    assert e['incomplete'] and e['missing'] == ['downtime cost per hour']
    assert not finance.estimate(20, 150, 2, 2000)['incomplete']


def test_incomplete_flag_reaches_the_api(team):
    _, c = team
    r = c['hospital_staff'].post('/api/incidents', data={**INCIDENT, 'rework_cost_per_unit': '', 'downtime_hours': '', 'downtime_cost_per_hour': ''})
    assert r.status_code == 201 and r.json()['financial_estimate']['incomplete']
    d = c['quality_officer'].get(f'/api/incidents/{r.json()["id"]}').json()
    assert d['estimate']['missing'] == ['rework cost per unit'] and d['estimate']['total'] == 0


def test_same_total_everywhere_detail_list_manager_dashboard(team):
    ids, c = team
    from tests.test_workflow import _approve, _submit, _to_pending_approval
    a = _submit(c)                                                         # 7,000
    b = _submit(c, quantity_affected='3', rework_cost_per_unit='850', downtime_hours='4', downtime_cost_per_hour='1200')   # 2,550 + 4,800
    _to_pending_approval(ids, c, a)
    assert c['quality_officer'].get(f'/api/incidents/{b}').json()['estimate']['total'] == 7350
    assert c['department_manager'].get(f'/api/incidents/{a}').json()['estimate']['total'] == 7000   # manager review view
    listed = {i['id']: i['estimated_total'] for i in c['department_manager'].get('/api/incidents').json()}
    assert listed == {a: 7000, b: 7350}
    assert c['department_manager'].get('/api/dashboard').json()['total_estimated_impact'] == 14350
    assert c['admin'].get('/api/dashboard').json()['total_estimated_impact'] == 14350
    assert c['hospital_staff'].get('/api/dashboard').json()['total_estimated_impact'] == 14350   # same user reported both
    assert c['safety_auditor'].get('/api/dashboard').json()['total_estimated_impact'] == 0


def test_quality_officer_correction_updates_dashboard(team):
    ids, c = team
    from tests.test_workflow import _submit
    a = _submit(c)
    qo = c['quality_officer']
    qo.post(f'/api/incidents/{a}/start-investigation', json={})
    assert qo.get('/api/dashboard').json()['total_estimated_impact'] == 7000
    qo.put(f'/api/incidents/{a}/investigation', json={'quantity_affected': 5, 'rework_cost_per_unit': '100', 'downtime_hours': 0, 'downtime_cost_per_hour': 0})
    assert qo.get('/api/dashboard').json()['total_estimated_impact'] == 500
    d = qo.get(f'/api/incidents/{a}').json()
    assert any('financial estimate' in x['detail'] for x in d['activity'])


def test_calculation_uses_persisted_values_not_constants(team):
    _, c = team
    for q, r, h, k in ((1, 1, 1, 1), (13, '17.5', '0.5', 999), (200, 3, 12, '250.25')):
        tid = c['hospital_staff'].post('/api/incidents', data={**INCIDENT, 'quantity_affected': q, 'rework_cost_per_unit': r, 'downtime_hours': h, 'downtime_cost_per_hour': k}).json()['id']
        expect = float(Decimal(str(q)) * Decimal(str(r)) + Decimal(str(h)) * Decimal(str(k)))
        assert c['quality_officer'].get(f'/api/incidents/{tid}').json()['estimate']['total'] == pytest.approx(expect)


def test_empty_dashboard_has_sensible_zero_state(team):
    _, c = team
    for role in ('quality_officer', 'department_manager', 'admin', 'hospital_staff'):
        d = c[role].get('/api/dashboard').json()
        assert d['total'] == d['open'] == d['closed'] == d['overdue_actions'] == d['open_actions'] == 0
        assert d['total_estimated_impact'] == 0 and d['avg_days_to_close'] is None and d['verification_effective_rate'] is None
        assert len(d['by_category']) == 9 and all(x['count'] == 0 for x in d['by_category'])
        assert sum(d['by_severity'].values()) == 0 and len(d['monthly']) == 6 and d['recent_activity'] == []


def test_legacy_stored_total_without_breakdown_is_kept(team, env):
    ids, c = team
    from tests.test_workflow import _submit
    tid = _submit(c, quantity_affected='0', rework_cost_per_unit='0', downtime_hours='0', downtime_cost_per_hour='0')
    from app.db import db
    con = db(); con.execute('UPDATE tickets SET estimated_cost=1250 WHERE id=?', (tid,)); con.commit(); con.close()
    d = c['quality_officer'].get(f'/api/incidents/{tid}').json()
    assert d['estimate']['total'] == 1250 and d['estimate']['legacy_total_only'] and d['estimate']['rework_cost'] is None
    assert c['quality_officer'].get('/api/dashboard').json()['total_estimated_impact'] == 1250
