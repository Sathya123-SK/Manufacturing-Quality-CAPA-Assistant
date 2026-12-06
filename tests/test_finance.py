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
