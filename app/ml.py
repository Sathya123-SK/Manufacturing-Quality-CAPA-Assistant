"""Local, dependency-light intelligence layer.

Implemented (all local, no external services, no API keys):
  * Text classification: TF-IDF (word + character n-grams) -> Logistic Regression.
  * Confidence handling: the top probability is compared with CONFIDENCE_THRESHOLD; texts with
    no known vocabulary are always low-confidence.
  * Transparent severity: an additive rule table (see knowledge.py) that reports every rule fired.
  * Similar-incident retrieval: TF-IDF cosine similarity over synthetic reference cases plus
    investigated/closed incidents from the facility's own database. This is lexical similarity,
    not a vector database and not semantic embeddings.
  * Recommendations: category playbooks plus the actions of retrieved cases.

NOT implemented: clinical validation, embeddings, LLM calls, image classification.
"""
import re
import threading

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.pipeline import FeatureUnion, Pipeline

from . import knowledge as K
from .config import CATEGORIES, CONFIDENCE_THRESHOLD, SEVERITIES

RULES_VERSION = 'severity-rules-1.0'
MODEL_VERSION = 'tfidf-logreg-synthetic-1.0'
MIN_RETRIEVAL_SCORE = 0.08

_lock = threading.Lock()
_model = None
_cv_cache = None


def _training_arrays():
    X, y = [], []
    for cat, texts in K.TRAINING.items():
        for t in texts:
            X.append(t)
            y.append(cat)
    return X, y


def _build_pipeline():
    features = FeatureUnion([
        ('word', TfidfVectorizer(ngram_range=(1, 2), stop_words='english', sublinear_tf=True)),
        ('char', TfidfVectorizer(analyzer='char_wb', ngram_range=(3, 5), sublinear_tf=True)),
    ])
    return Pipeline([('features', features),
                     ('clf', LogisticRegression(max_iter=2000, C=20.0, class_weight='balanced'))])


def get_model():
    global _model
    with _lock:
        if _model is None:
            X, y = _training_arrays()
            _model = _build_pipeline().fit(X, y)
        return _model


def classify(text: str) -> dict:
    """Return predicted category key, confidence, alternatives and a low-confidence flag."""
    model = get_model()
    clf = model.named_steps['clf']
    probs = model.predict_proba([text])[0]
    order = np.argsort(probs)[::-1]
    word_vec = model.named_steps['features'].transformer_list[0][1]
    known_terms = word_vec.transform([text]).nnz
    top = clf.classes_[order[0]]
    conf = float(probs[order[0]])
    low = conf < CONFIDENCE_THRESHOLD or known_terms == 0
    reason = None
    if known_terms == 0:
        reason = 'The description contains no vocabulary the model recognises.'
    elif conf < CONFIDENCE_THRESHOLD:
        reason = f'Top probability {conf:.0%} is below the {CONFIDENCE_THRESHOLD:.0%} confidence threshold.'
    alternatives = [{'category': clf.classes_[i], 'label': CATEGORIES[clf.classes_[i]],
                     'probability': round(float(probs[i]), 3)} for i in order[:3]]
    return {'category': top, 'label': CATEGORIES[top], 'confidence': round(conf, 3),
            'low_confidence': bool(low), 'low_confidence_reason': reason,
            'alternatives': alternatives, 'model_version': MODEL_VERSION}


# --------------------------------------------------------------------------- severity
_COMPILED_MODS = [(rid, label, pts, re.compile(rx, re.I)) for rid, label, pts, rx in K.SEVERITY_MODIFIERS]
_COMPILED_CRIT = [(rid, label, re.compile(rx, re.I)) for rid, label, rx in K.SEVERITY_CRITICAL_RULES]


def assess_severity(text: str, category: str, quantity_affected: float = 0) -> dict:
    """Additive, fully explained severity. Score 1..4 maps to Low/Medium/High/Critical."""
    base = K.SEVERITY_BASE.get(category, 1)
    score = base
    reasons = [{'rule': 'B', 'effect': base, 'text': f'Baseline for category "{CATEGORIES.get(category, category)}"'}]
    critical = False
    for rid, label, rx in _COMPILED_CRIT:
        m = rx.search(text)
        if m:
            critical = True
            reasons.append({'rule': rid, 'effect': 'set Critical', 'text': label, 'matched': m.group(0)[:60]})
    mitigated = False
    for rid, label, pts, rx in _COMPILED_MODS:
        m = rx.search(text)
        if m:
            score += pts
            mitigated = mitigated or pts < 0
            reasons.append({'rule': rid, 'effect': pts, 'text': label, 'matched': m.group(0)[:60]})
    if quantity_affected and quantity_affected >= K.SEVERITY_QTY_THRESHOLD:
        score += 1
        reasons.append({'rule': 'Q1', 'effect': 1, 'text': f'{int(quantity_affected)} units affected (threshold {K.SEVERITY_QTY_THRESHOLD})'})
    score = max(1, min(4, score))
    if critical:
        score = 4 if not mitigated else 3  # a mitigating phrase can lower a critical trigger to High, never lower
    return {'level': SEVERITIES[score - 1], 'score': score, 'reasons': reasons, 'rules_version': RULES_VERSION,
            'note': 'Rule-based prioritisation to be confirmed by the Quality Officer.'}


# --------------------------------------------------------------------------- retrieval
def _doc(case: dict) -> str:
    return ' '.join([case.get('title', ''), case.get('description', ''), case.get('root_cause', '')])


def retrieve_similar(text: str, extra_cases=None, exclude_id=None, top_k=3) -> list:
    """TF-IDF cosine similarity over reference cases + facility records."""
    corpus = list(K.REFERENCE_CASES) + list(extra_cases or [])
    corpus = [c for c in corpus if c.get('id') != exclude_id]
    if not corpus or not text.strip():
        return []
    vec = TfidfVectorizer(ngram_range=(1, 2), stop_words='english', sublinear_tf=True)
    try:
        matrix = vec.fit_transform([_doc(c) for c in corpus] + [text])
    except ValueError:
        return []
    sims = cosine_similarity(matrix[-1], matrix[:-1])[0]
    out = []
    for idx in np.argsort(sims)[::-1][:top_k]:
        score = float(sims[idx])
        if score < MIN_RETRIEVAL_SCORE:
            continue
        c = corpus[idx]
        out.append({'id': c['id'], 'source': c.get('source', 'Synthetic reference case'),
                    'category': c['category'], 'category_label': CATEGORIES.get(c['category'], c['category']),
                    'title': c.get('title', ''), 'root_cause': c.get('root_cause', ''),
                    'corrective': c.get('corrective', ''), 'preventive': c.get('preventive', ''),
                    'severity': c.get('severity', ''), 'similarity': round(score, 3)})
    return out


# --------------------------------------------------------------------------- recommendations
def recommend(category: str, similar: list, low_confidence: bool = False) -> dict:
    play = K.PLAYBOOKS.get(category, K.PLAYBOOKS['other'])
    corrective = list(play['corrective'])
    preventive = list(play['preventive'])
    for s in similar[:2]:
        if s.get('corrective') and s['corrective'] not in corrective:
            corrective.append(s['corrective'])
        if s.get('preventive') and s['preventive'] not in preventive:
            preventive.append(s['preventive'])
    notes = ['Recommendations are rule-based suggestions from a playbook and similar past records, '
             'not clinical advice. They require Quality Officer validation.']
    if low_confidence:
        notes.insert(0, 'Classification confidence is low: confirm the category before relying on these suggestions.')
    return {'containment': list(play['containment']), 'corrective': corrective, 'preventive': preventive,
            'verification': list(play['verification']), 'notes': notes,
            'basis': 'category playbook + retrieved similar cases'}


def analyse(text: str, quantity_affected: float = 0, extra_cases=None, exclude_id=None) -> dict:
    cls = classify(text)
    sev = assess_severity(text, cls['category'], quantity_affected)
    similar = retrieve_similar(text, extra_cases, exclude_id)
    recs = recommend(cls['category'], similar, cls['low_confidence'])
    return {'classification': cls, 'severity': sev, 'similar_cases': similar, 'recommendations': recs}


# --------------------------------------------------------------------------- honest evaluation
def cross_validation_report() -> dict:
    """5-fold stratified CV on the SYNTHETIC training set. Measured when called, never hard-coded."""
    global _cv_cache
    with _lock:
        if _cv_cache is not None:
            return _cv_cache
    X, y = _training_arrays()
    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    pred = cross_val_predict(_build_pipeline(), X, y, cv=cv)
    acc = float(np.mean(np.array(pred) == np.array(y)))
    report = {'method': '5-fold stratified cross-validation on the synthetic training set',
              'examples': len(X), 'classes': len(set(y)), 'accuracy': round(acc, 3),
              'caveat': 'Measured on synthetic, template-like sentences written for this demo. It is NOT a clinical '
                        'validation and will not predict accuracy on real incident reports.'}
    with _lock:
        _cv_cache = report
    return report


def model_info(with_cv=False) -> dict:
    X, y = _training_arrays()
    info = {'model': 'TF-IDF (word 1-2 grams + char 3-5 grams) + Logistic Regression',
            'model_version': MODEL_VERSION, 'severity_rules_version': RULES_VERSION,
            'training_examples': len(X), 'categories': len(set(y)),
            'confidence_threshold': CONFIDENCE_THRESHOLD,
            'reference_cases': len(K.REFERENCE_CASES),
            'retrieval': 'TF-IDF cosine similarity (lexical). Not a vector database; no embeddings.',
            'external_ai': 'None. Runs locally without API keys.',
            'image_analysis': 'Not implemented. Images are stored as evidence only.',
            'clinical_validation': 'None. Non-clinical operational incidents only; synthetic demonstration data.',
            'severity_rules': {
                'scale': 'Score 1-4 = Low, Medium, High, Critical',
                'baseline_by_category': {CATEGORIES[k]: v for k, v in K.SEVERITY_BASE.items()},
                'modifiers': [{'id': r[0], 'rule': r[1], 'points': r[2]} for r in K.SEVERITY_MODIFIERS],
                'quantity_rule': f'+1 when units affected >= {K.SEVERITY_QTY_THRESHOLD}',
                'critical_triggers': [{'id': r[0], 'rule': r[1]} for r in K.SEVERITY_CRITICAL_RULES]}}
    if with_cv:
        info['cross_validation'] = cross_validation_report()
    return info
