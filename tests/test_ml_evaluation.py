"""Data-quality, leakage and metric-integrity tests for the classifier, plus independent tests of every severity rule."""
import numpy as np
import pytest
from app import knowledge as K, ml
from app.config import CATEGORIES
from tools import evaluate_model as ev
from tools.holdout_set import HOLDOUT


def test_training_data_is_balanced_and_unique():
    X, y = ev.flatten(K.TRAINING)
    a = ev.data_audit(X, y)
    assert a['exact_duplicates'] == [] and a['near_dupes_same_label'] == 0
    counts = list(a['counts'].values())
    assert min(counts) >= 40 and max(counts) / min(counts) <= 1.25


def test_holdout_covers_every_category_and_does_not_leak():
    assert set(HOLDOUT) == set(CATEGORIES) and all(len(v) >= 8 for v in HOLDOUT.values())
    X, _ = ev.flatten(K.TRAINING)
    Xh, _ = ev.flatten(HOLDOUT)
    leak = ev.leakage_audit(X, Xh)
    assert leak['exact_overlap'] == [] and leak['near_overlap_gt_0.7'] == []


def test_per_class_metrics_match_hand_calculation():
    y_true = ['a', 'a', 'a', 'b', 'b', 'c']
    y_pred = ['a', 'a', 'b', 'b', 'b', 'a']
    import sklearn.metrics as M
    p, r, f, s = M.precision_recall_fscore_support(y_true, y_pred, labels=['a', 'b', 'c'], zero_division=0)
    assert [round(x, 3) for x in p] == [0.667, 0.667, 0.0] and [round(x, 3) for x in r] == [0.667, 1.0, 0.0] and list(s) == [3, 2, 1]


def test_evaluation_pipeline_runs_and_reports_consistent_numbers():
    X, y = ev.flatten(K.TRAINING)
    Xh, yh = ev.flatten(HOLDOUT)
    model = ml._build_pipeline().fit(X, y)
    pred = model.predict(Xh)
    labels, p, r, f, s, cm = ev.per_class(yh, pred)
    assert cm.sum() == len(yh) == int(s.sum()) and int(np.trace(cm)) == int(sum(a == b for a, b in zip(yh, pred)))
    # regression guard only (NOT an accuracy claim): a broken pipeline would fall far below this
    assert f.mean() > 0.7


def test_cv_does_not_fit_vectoriser_outside_folds():
    from sklearn.pipeline import Pipeline
    assert isinstance(ml._build_pipeline(), Pipeline)          # vectoriser lives inside the estimator that CV clones


def test_low_confidence_threshold_flags_more_errors_than_confident_predictions():
    X, y = ev.flatten(K.TRAINING)
    from sklearn.model_selection import StratifiedKFold, cross_val_predict
    P = cross_val_predict(ml._build_pipeline(), X, y, cv=StratifiedKFold(5, shuffle=True, random_state=ev.SEED), method='predict_proba')
    c = ev.confidence_table(P, y, np.array(sorted(set(y))))
    assert c['acc_confident'] > c['acc_flagged'] and 0 < c['flagged_pct'] < 0.6


# ---------------------------------------------------- severity rules, each independently testable
SEV = ml.assess_severity


def rules(text, cat='facility_hazard', qty=0):
    return {r['rule'] for r in SEV(text, cat, qty)['reasons']}


@pytest.mark.parametrize('rule,text', [
    ('M1', 'The faulty item was administered during a scheduled procedure'),
    ('M2', 'The same fault was found again and was recurring this month'),
    ('M3', 'The ventilator in the intensive care unit lost its alarm'),
    ('M4', 'A cluster of surface contamination results was noted'),
    ('M5', 'Detected before use and nothing reached anyone, near miss'),
    ('M6', 'The fire exit was blocked by stored boxes'),
    ('M6', 'Smoke detector in the store room was covered with a bag'),
    ('C1', 'Specimen was labelled for the wrong patient'),
    ('C2', 'A non-sterile instrument was used in the theatre'),
    ('C3', 'Oxygen supply failure in the ward pipeline'),
    ('C4', 'The suction unit failed during a procedure in theatre'),
])
def test_each_rule_fires_on_its_trigger(rule, text):
    assert rule in rules(text)


@pytest.mark.parametrize('text', ['Paint peeling on the waiting hall wall', 'Visitor chairs are uncomfortable', 'Register page missing a date'])
def test_rules_do_not_fire_on_benign_text(text):
    assert rules(text) == {'B'}


def test_fire_exit_example_is_now_high():
    r = SEV('Fire exit obstructed by stored materials in the ward corridor', 'facility_hazard')
    assert r['level'] == 'High' and any(x['rule'] == 'M6' for x in r['reasons'])


def test_severity_is_monotonic_in_quantity_and_clamped():
    levels = [SEV('Expired stock found', 'medication_storage', q)['score'] for q in (0, 10, 25, 500)]
    assert levels == sorted(levels) and levels[-1] <= 4 and levels[0] >= 1


def test_critical_cannot_be_lowered_below_high_by_mitigation():
    r = SEV('Wrong patient label found, near miss caught before use', 'patient_identification')
    assert r['level'] in ('High', 'Critical') and r['level'] != 'Low'
