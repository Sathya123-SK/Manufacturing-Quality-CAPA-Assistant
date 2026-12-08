"""Honest evaluation of the incident classifier.   Usage (from the project root):

    python -m tools.evaluate_model            # prints and writes docs/ML_EVALUATION.md

What it does
  1. Data audit: class balance, exact and near duplicates, near-identical sentences with DIFFERENT labels.
  2. Leakage audit: hold-out sentences vs training (exact + near-duplicate), and confirmation that cross-validation
     fits the vectoriser INSIDE each fold (sklearn Pipeline).
  3. Model comparison by repeated stratified cross-validation on the training set only.
  4. Final model: out-of-fold per-class precision/recall/F1 + confusion matrix (CV), and the same on the independent
     hold-out set, which is NOT used for any selection.
  5. Confidence analysis at the application's low-confidence threshold.
All numbers come from this run; nothing is hard-coded. Data are SYNTHETIC: results are not real-world or clinical validity.
"""
import re
import sys
from pathlib import Path

import numpy as np
from sklearn.base import clone
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, confusion_matrix, precision_recall_fscore_support
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.model_selection import RepeatedStratifiedKFold, StratifiedKFold, cross_val_predict, cross_val_score
from sklearn.naive_bayes import ComplementNB
from sklearn.pipeline import FeatureUnion, Pipeline
from sklearn.svm import LinearSVC

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import knowledge as K  # noqa: E402
from app import ml  # noqa: E402
from app.config import CATEGORIES, CONFIDENCE_THRESHOLD  # noqa: E402
from tools.holdout_set import HOLDOUT  # noqa: E402

SEED = 42


def norm(t):
    return re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9 ]', ' ', t.lower())).strip()


def flatten(d):
    X, y = [], []
    for k, v in d.items():
        for t in v:
            X.append(t); y.append(k)
    return X, y


def data_audit(X, y):
    out = {'counts': {k: y.count(k) for k in CATEGORIES}}
    n = [norm(t) for t in X]
    out['exact_duplicates'] = [(X[i], X[j]) for i in range(len(X)) for j in range(i + 1, len(X)) if n[i] == n[j]]
    vec = TfidfVectorizer(stop_words='english').fit(X)
    S = cosine_similarity(vec.transform(X))
    np.fill_diagonal(S, 0)
    out['near_dupes_same_label'] = int(sum(1 for i in range(len(X)) for j in range(i + 1, len(X)) if S[i, j] > .8 and y[i] == y[j]))
    out['conflicts'] = sorted(((round(float(S[i, j]), 2), X[i], y[i], X[j], y[j]) for i in range(len(X)) for j in range(i + 1, len(X))
                              if S[i, j] > .6 and y[i] != y[j]), reverse=True)
    return out


def leakage_audit(Xtr, Xte):
    ntr = {norm(t) for t in Xtr}
    exact = [t for t in Xte if norm(t) in ntr]
    vec = TfidfVectorizer(stop_words='english').fit(list(Xtr) + list(Xte))
    S = cosine_similarity(vec.transform(Xte), vec.transform(Xtr))
    near = [(round(float(S[i].max()), 2), Xte[i]) for i in range(len(Xte)) if S[i].max() > .7]
    return {'exact_overlap': exact, 'near_overlap_gt_0.7': sorted(near, reverse=True), 'max_similarity': round(float(S.max()), 2),
            'mean_max_similarity': round(float(S.max(axis=1).mean()), 2)}


def candidates():
    word = lambda: TfidfVectorizer(ngram_range=(1, 2), stop_words='english', sublinear_tf=True)
    char = lambda: TfidfVectorizer(analyzer='char_wb', ngram_range=(3, 5), sublinear_tf=True)
    union = lambda: FeatureUnion([('word', word()), ('char', char())])
    return {
        'word 1-2gram + LogReg (C=10)': Pipeline([('f', word()), ('c', LogisticRegression(C=10, max_iter=3000, class_weight='balanced'))]),
        'char 3-5gram + LogReg (C=10)': Pipeline([('f', char()), ('c', LogisticRegression(C=10, max_iter=3000, class_weight='balanced'))]),
        'word+char + LogReg (C=5)': Pipeline([('f', union()), ('c', LogisticRegression(C=5, max_iter=3000, class_weight='balanced'))]),
        'word+char + LogReg (C=20)  <- production': ml._build_pipeline(),
        'word+char + LinearSVC (C=1)': Pipeline([('f', union()), ('c', LinearSVC(C=1.0))]),
        'word + ComplementNB': Pipeline([('f', word()), ('c', ComplementNB(alpha=0.3))]),
    }


def compare(X, y):
    cv = RepeatedStratifiedKFold(n_splits=5, n_repeats=3, random_state=SEED)
    rows = []
    for name, pipe in candidates().items():
        sc = cross_val_score(pipe, X, y, cv=cv, scoring='f1_macro')
        ac = cross_val_score(pipe, X, y, cv=cv, scoring='accuracy')
        rows.append((name, ac.mean(), ac.std(), sc.mean(), sc.std()))
    return rows


def per_class(y_true, y_pred):
    labels = list(CATEGORIES)
    p, r, f, s = precision_recall_fscore_support(y_true, y_pred, labels=labels, zero_division=0)
    return labels, p, r, f, s, confusion_matrix(y_true, y_pred, labels=labels)


def md_table(labels, p, r, f, s):
    rows = ['| Category | Precision | Recall | F1 | Support |', '|---|---|---|---|---|']
    for i, k in enumerate(labels):
        rows.append(f'| {CATEGORIES[k]} | {p[i]:.2f} | {r[i]:.2f} | {f[i]:.2f} | {int(s[i])} |')
    rows.append(f'| **Macro average** | {p.mean():.2f} | {r.mean():.2f} | {f.mean():.2f} | {int(s.sum())} |')
    return '\n'.join(rows)


def md_matrix(labels, cm):
    short = [k[:6] for k in labels]
    head = '| true \\ predicted | ' + ' | '.join(short) + ' |\n|---|' + '---|' * len(labels)
    body = '\n'.join(f'| **{k}** | ' + ' | '.join(str(int(v)) for v in row) + ' |' for k, row in zip(labels, cm))
    return head + '\n' + body


def confidence_table(model_probs, y_true, classes):
    pred = classes[model_probs.argmax(1)]
    conf = model_probs.max(1)
    ok = pred == np.array(y_true)
    keep = conf >= CONFIDENCE_THRESHOLD
    return {'flagged_pct': float(1 - keep.mean()), 'acc_all': float(ok.mean()),
            'acc_confident': float(ok[keep].mean()) if keep.any() else float('nan'),
            'acc_flagged': float(ok[~keep].mean()) if (~keep).any() else float('nan')}


def run():
    X, y = flatten(K.TRAINING)
    Xh, yh = flatten(HOLDOUT)
    audit, leak = data_audit(X, y), leakage_audit(X, Xh)
    comp = compare(X, y)
    final = ml._build_pipeline()
    cv = StratifiedKFold(5, shuffle=True, random_state=SEED)
    oof = cross_val_predict(final, X, y, cv=cv)
    oof_p = cross_val_predict(final, X, y, cv=cv, method='predict_proba')
    classes = np.array(sorted(set(y)))
    cv_pc = per_class(y, oof)
    final.fit(X, y)
    pred_h, prob_h = final.predict(Xh), final.predict_proba(Xh)
    h_pc = per_class(yh, pred_h)
    return dict(X=X, y=y, Xh=Xh, yh=yh, audit=audit, leak=leak, comp=comp, oof=oof, cv_pc=cv_pc, h_pc=h_pc, pred_h=pred_h,
                cv_conf=confidence_table(oof_p, y, classes), h_conf=confidence_table(prob_h, yh, classes),
                cv_acc=accuracy_score(y, oof), h_acc=accuracy_score(yh, pred_h))


def report(r) -> str:
    a, lk = r['audit'], r['leak']
    n, nh = len(r['X']), len(r['Xh'])
    best = max(r['comp'], key=lambda c: c[3])
    L = ['# ML evaluation (generated by `python -m tools.evaluate_model`)', '',
         '> **Synthetic data only.** Training sentences and the hold-out set were written for this demonstration. These figures '
         'describe behaviour on similar synthetic text. They are **not** real-world, operational or clinical validation. '
         'Real incident reports will be noisier; collect and label real (de-identified) reports before relying on the model.', '',
         f'Training examples: **{n}** ({len(CATEGORIES)} categories). Independent hold-out: **{nh}** sentences. Random seed {SEED}.', '',
         '## 1. Data audit', '', '| Category | Training examples | Hold-out |', '|---|---|---|']
    L += [f'| {CATEGORIES[k]} | {a["counts"][k]} | {r["yh"].count(k)} |' for k in CATEGORIES]
    L += ['', f'* Class balance: min {min(a["counts"].values())}, max {max(a["counts"].values())} examples per class (balanced).',
          f'* Exact duplicate training sentences: **{len(a["exact_duplicates"])}**.', f'* Near-duplicates (cosine > 0.8) with the same label: {a["near_dupes_same_label"]}.',
          f'* Pairs of similar sentences (cosine > 0.6) carrying **different labels** (genuine ambiguity): **{len(a["conflicts"])}**.']
    for sim, t1, l1, t2, l2 in a['conflicts'][:8]:
        L.append(f'  * ({sim}) "{t1}" [{l1}]  vs  "{t2}" [{l2}]')
    L += ['', '## 2. Leakage audit', '',
          f'* Hold-out sentences identical to a training sentence: **{len(lk["exact_overlap"])}**.',
          f'* Hold-out sentences with a training neighbour above cosine 0.7: **{len(lk["near_overlap_gt_0.7"])}** (max similarity {lk["max_similarity"]}, mean of per-sentence max {lk["mean_max_similarity"]}).']
    for sim, t in lk['near_overlap_gt_0.7'][:5]:
        L.append(f'  * ({sim}) "{t}"')
    L += ['* Cross-validation fits TF-IDF inside every fold (sklearn `Pipeline`), so vocabulary statistics from validation folds do not leak.',
          '* The hold-out set was **not** used to choose the model or the confidence threshold.', '',
          '## 3. Model comparison (5-fold x 3 repeats stratified CV, training set only)', '',
          '| Configuration | Accuracy | Macro-F1 |', '|---|---|---|']
    L += [f'| {c[0]} | {c[1]:.3f} ± {c[2]:.3f} | {c[3]:.3f} ± {c[4]:.3f} |' for c in r['comp']]
    L += ['', f'Best macro-F1 in this comparison: **{best[0]}** ({best[3]:.3f}). Differences smaller than one standard deviation are not meaningful. '
          'The production model is kept unless another configuration is clearly better.', '',
          f'## 4. Final model — cross-validated (out-of-fold) results: accuracy **{r["cv_acc"]:.3f}**', '', md_table(*r['cv_pc'][:5]), '',
          'Confusion matrix (rows = true, columns = predicted; labels truncated):', '', md_matrix(r['cv_pc'][0], r['cv_pc'][5]), '',
          f'## 5. Final model — independent hold-out results: accuracy **{r["h_acc"]:.3f}**', '', md_table(*r['h_pc'][:5]), '',
          'Confusion matrix:', '', md_matrix(r['h_pc'][0], r['h_pc'][5]), '']
    half = 1.96 * (r['h_acc'] * (1 - r['h_acc']) / nh) ** 0.5
    L += [f'**Caution:** with only {nh} hold-out sentences the 95% interval around the hold-out accuracy is roughly ±{half:.2f} '
          f'({max(0, r["h_acc"] - half):.2f}–{min(1, r["h_acc"] + half):.2f}), and the hold-out was written by the same author in a similar style, so it is '
          'easier than real data. If hold-out accuracy exceeds cross-validated accuracy, that reflects cleaner, more prototypical sentences, not a better model. '
          f'The cross-validated figure ({r["cv_acc"]:.3f}) is the more conservative one to quote.', '']
    misses = [(t, tr, p) for t, tr, p in zip(r['Xh'], r['yh'], r['pred_h']) if tr != p]
    L += [f'Hold-out misclassifications ({len(misses)}):', ''] + [f'* "{t}" — true `{tr}`, predicted `{p}`' for t, tr, p in misses] + ['']
    for name, c in (('Cross-validation', r['cv_conf']), ('Hold-out', r['h_conf'])):
        L.append(f'**{name}, confidence threshold {CONFIDENCE_THRESHOLD:.0%}:** {c["flagged_pct"]:.0%} of cases flagged for manual review; accuracy on confident '
                 f'predictions {c["acc_confident"]:.2f}, on flagged predictions {c["acc_flagged"]:.2f}, overall {c["acc_all"]:.2f}.  ')
    L += ['', '## 6. Interpretation and recommendations', '',
          '* The model is a lexical (bag of words / character n-gram) classifier. It recognises vocabulary it has seen; it does not understand context.',
          '* Categories with overlapping vocabulary (infection control vs documentation for cleaning logs; equipment vs facility hazards) are the main confusions — see the matrices and the ambiguity list above.',
          '* Low-confidence predictions are routed to a Quality Officer for confirmation, and a Quality Officer must confirm the category before a plan can be submitted. The model never makes a decision.',
          '* **Recommendation:** collect real, de-identified incident descriptions, have two reviewers label them, retrain, and re-run this tool. Until then treat accuracy figures as indicative of the demo data only.']
    return '\n'.join(L) + '\n'


if __name__ == '__main__':
    res = run()
    text = report(res)
    out = ROOT / 'docs' / 'ML_EVALUATION.md'
    out.write_text(text, encoding='utf-8')
    print(text)
    print(f'\nWritten to {out}')
