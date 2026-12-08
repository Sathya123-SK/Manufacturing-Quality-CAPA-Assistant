import pytest
from app import ml, knowledge as K
from app.config import CATEGORIES


def test_every_category_has_training_data_and_playbook():
    assert set(K.TRAINING) == set(CATEGORIES) == set(K.PLAYBOOKS)
    assert all(len(v) >= 30 for v in K.TRAINING.values())


# Independently written sentences (not copied from the training files)
CASES = [
    ('A nurse skipped washing her hands before touching the next bed', 'infection_control'),
    ('The infusion pump alarm failed its test and the unit was tagged out', 'equipment_safety'),
    ('Vaccine refrigerator temperature went above range overnight and the log was unchecked', 'medication_storage'),
    ('Sample label showed a different patient number than the request slip', 'patient_identification'),
    ('Autoclave load record shows the indicator did not change colour after the cycle', 'sterilisation'),
    ('The register has missing signatures and overwritten entries', 'documentation'),
    ('Fire exit corridor blocked by trolleys and boxes', 'facility_hazard'),
    ('Staff roster gaps left the shift short of required people', 'administrative'),
]


@pytest.mark.parametrize('text,expected', CASES)
def test_classifies_independent_examples(text, expected):
    r = ml.classify(text)
    assert r['category'] == expected, r


def test_gibberish_is_low_confidence():
    r = ml.classify('zzzz qqqq xkcd')
    assert r['low_confidence'] and r['low_confidence_reason']


def test_unrelated_text_is_low_confidence():
    assert ml.classify('I enjoy hiking on weekends with my dog')['low_confidence']


def test_confidence_is_probability_and_alternatives_sorted():
    r = ml.classify(CASES[0][0])
    assert 0 < r['confidence'] <= 1
    probs = [a['probability'] for a in r['alternatives']]
    assert probs == sorted(probs, reverse=True) and len(probs) == 3


def test_severity_rules_are_transparent_and_deterministic():
    a = ml.assess_severity('Wrong patient label was used on a specimen during a procedure', 'patient_identification')
    assert a['level'] == 'Critical' and any(r['rule'] == 'C1' for r in a['reasons'])
    b = ml.assess_severity('Wet floor without sign', 'facility_hazard')
    assert b['level'] == 'Medium' and [r['rule'] for r in b['reasons']] == ['B']
    assert ml.assess_severity('Wet floor without sign', 'facility_hazard') == b


def test_severity_mitigation_and_quantity_modifiers():
    base = ml.assess_severity('Expired medicine found', 'medication_storage')['level']
    mitig = ml.assess_severity('Expired medicine found, near miss caught before use', 'medication_storage')
    assert base == 'Medium' and mitig['level'] == 'Low'
    big = ml.assess_severity('Expired medicine found', 'medication_storage', 40)
    assert big['level'] == 'High' and any(r['rule'] == 'Q1' for r in big['reasons'])


def test_severity_bounds():
    s = ml.assess_severity('ventilator failed during the procedure again outbreak exposure reached the patient', 'equipment_safety', 100)
    assert s['level'] == 'Critical' and 1 <= s['score'] <= 4
    assert ml.assess_severity('minor note, near miss, no harm', 'documentation')['level'] == 'Low'


def test_retrieval_finds_relevant_reference_and_scores_in_range():
    res = ml.retrieve_similar('Medicine refrigerator temperature above permitted range overnight, log not reviewed')
    assert res and res[0]['id'] == 'REF-005' and 0 < res[0]['similarity'] <= 1
    assert res == sorted(res, key=lambda r: -r['similarity'])


def test_retrieval_returns_nothing_for_unrelated_text():
    assert ml.retrieve_similar('qwerty zxcvb plugh') == []


def test_retrieval_excludes_self_and_uses_facility_records():
    extra = [{'id': 'HQ-1', 'source': 'Facility record', 'category': 'facility_hazard', 'title': 'Ceiling tile fell in corridor',
              'description': 'Ceiling tile fell in the corridor near radiology', 'root_cause': 'Water leak above the tile'}]
    r = ml.retrieve_similar('Ceiling tile fell in the corridor near radiology', extra)
    assert r[0]['id'] == 'HQ-1' and r[0]['source'] == 'Facility record'
    assert all(x['id'] != 'HQ-1' for x in ml.retrieve_similar('Ceiling tile fell in the corridor', extra, exclude_id='HQ-1'))


def test_recommendations_structure_and_low_confidence_note():
    rec = ml.recommend('sterilisation', [], low_confidence=True)
    assert rec['corrective'] and rec['preventive'] and rec['containment'] and rec['verification']
    assert 'low' in rec['notes'][0].lower()


def test_cross_validation_is_measured_not_hardcoded():
    rep = ml.cross_validation_report()
    assert rep['examples'] == sum(len(v) for v in K.TRAINING.values())
    assert 0.5 < rep['accuracy'] <= 1.0 and 'NOT a clinical' in rep['caveat']


def test_model_info_makes_no_false_claims():
    info = ml.model_info()
    assert 'Not a vector database' in info['retrieval'] and info['external_ai'].startswith('None')
    assert 'Not implemented' in info['image_analysis'] and info['clinical_validation'].startswith('None')
