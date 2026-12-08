"""Regression tests for recovery-answer normalisation (Phase 2 follow-up).

Root cause being guarded: the apostrophe table in app/security.py was corrupted to literal '?' characters (a file-transfer /
encoding accident), so typographic apostrophes were treated as word separators ("Mary's" -> "mary s" instead of "marys").

The stored-hash vectors below were generated once with plain hashlib (PBKDF2-HMAC-SHA256, 310000 rounds), independently of app code,
so they detect any silent change to how existing users' answers are normalised.
"""
import re
import sqlite3
from pathlib import Path

import pytest

from app import security
from tests.test_recovery import NEWPW, QS, anon, db_row, reset, setup_recovery  # noqa: F401  (staff fixture is imported below)
from tests.test_recovery import staff  # noqa: F401

# Hash of the normalised text "st marys school": what a STRAIGHT-apostrophe answer has always produced.
STORED_CANONICAL = ('pbkdf2_sha256$310000$00112233445566778899aabbccddeeff$'
                    '1c586f6bb5aaa92e9b77d019a3332a970124c5bb86aa9d9edc3cd24a83785dce')
# Hash of "st mary s school": what a CURLY-apostrophe answer produced while the table was corrupted.
STORED_LEGACY = ('pbkdf2_sha256$310000$ffeeddccbbaa99887766554433221100$'
                 'f0ce7238c10efcfc202ec727849030cab4f3cd60b07c0a1ee33100aac7567ad2')

APOSTROPHE_VARIANTS = [
    "St. Mary's School",              # straight
    "st marys school",                # none
    "  ST. MARY\u2019S   school!! ",  # right single quotation mark (the common curly apostrophe)
    "St Mary\u2018s School",          # left single quotation mark
    "St. Mary\u02bcs School",         # modifier letter apostrophe
    "St. Mary`s School",              # backtick
    "\uff33\uff54\uff0e \uff2d\uff41\uff52\uff59's School",  # full-width letters + straight apostrophe (NFKC)
]


# ---- normalisation of the answer text -----------------------------------------------------------------------------
@pytest.mark.parametrize('variant', APOSTROPHE_VARIANTS)
def test_straight_and_curly_apostrophes_normalise_identically(variant):
    assert security.normalise_answer(variant) == 'st marys school'


@pytest.mark.parametrize('answer', ['He said \u201cBruno\u201d the \u201Abeagle\u2019', 'He said "Bruno" the \'beagle\'',
                                    'He said \u00abBruno\u00bb the \u201ebeagle\u201c'])
def test_straight_and_curly_quotation_marks_are_separators(answer):
    # Quotation marks never join words: curly and straight forms give the same canonical text.
    assert security.normalise_answer('\u201cBruno\u201d  the \u00abbeagle\u00bb') == 'bruno the beagle'
    assert security.normalise_answer(answer).split()[:3] == ['he', 'said', 'bruno']


def test_other_punctuation_still_separates_words_and_none_is_safe():
    assert security.normalise_answer('north-west/clinic?') == 'north west clinic'
    assert security.normalise_answer(None) == ''


# ---- compatibility with already-stored hashes ---------------------------------------------------------------------
@pytest.mark.parametrize('variant', APOSTROPHE_VARIANTS)
def test_stored_canonical_hash_still_verifies_every_variant(variant):
    assert security.verify_answer(variant, STORED_CANONICAL)


def test_stored_canonical_hash_rejects_wrong_answers():
    assert not security.verify_answer('St. Marcus School', STORED_CANONICAL)
    assert not security.verify_answer('', STORED_CANONICAL)


def test_stored_legacy_hash_still_verifies_only_the_curly_form_that_made_it():
    assert security.verify_answer('St. Mary\u2019s School', STORED_LEGACY)
    assert security.verify_answer('St. Mary\u2018s School', STORED_LEGACY)
    assert not security.verify_answer("St. Mary's School", STORED_LEGACY)   # never made this hash
    assert not security.verify_answer('St. Marcus School', STORED_LEGACY)


def test_new_hashes_always_use_canonical_form_never_legacy():
    h = security.hash_answer('St. Mary\u2019s School')
    assert security.verify_password('st marys school', h)
    assert not security.verify_password('st mary s school', h)


def test_normalise_function_is_not_changed_for_straight_apostrophe_users():
    # Frozen outputs: if these change, existing users' stored hashes break.
    assert security.normalise_answer("St. Mary's School") == 'st marys school'
    assert security.normalise_answer('Bruno the Beagle') == 'bruno the beagle'
    assert security.normalise_answer("O'Brien  & Sons!") == 'obrien sons'


# ---- end to end through the recovery API --------------------------------------------------------------------------
def test_recovery_reset_accepts_curly_apostrophe_for_answer_set_with_straight_apostrophe(staff):
    # answer saved as "St. Mary's School" (QS), reset typed with a typographic apostrophe
    r = reset(anon(), answers=('St. Mary\u2019s School', 'Bruno the Beagle'))
    assert r.status_code == 200, r.text


def test_recovery_reset_works_against_a_legacy_stored_hash(staff):
    from app.db import db
    legacy = STORED_LEGACY
    con = db(); con.execute('UPDATE users SET recovery_a1_hash=? WHERE email=?', (legacy, 'hospital_staff@example.test')); con.commit(); con.close()
    r = reset(anon(), answers=('St. Mary\u2019s School', 'Bruno the Beagle'))
    assert r.status_code == 200, r.text


def test_recovery_reset_still_rejects_wrong_answer(staff):
    r = reset(anon(), answers=('St. Marcus School', 'Bruno the Beagle'))
    assert r.status_code == 400


# ---- guard against the corruption coming back ---------------------------------------------------------------------
def test_apostrophe_table_is_written_with_escapes_not_literal_question_marks():
    src = Path(security.__file__).read_text(encoding='utf-8-sig')
    line = next(l for l in src.splitlines() if l.startswith('_APOSTROPHES'))
    assert '\\u2019' in line and not re.search(r'"\?"|\'\?\'', line)
    assert len(security._APOSTROPHES) == 5 and ord('?') not in security._APOSTROPHES


def test_no_mojibake_in_text_files():
    """Fails if double-encoded UTF-8 (e.g. an em dash shown as 'a-circumflex, euro, quote') or U+FFFD appears in source/docs."""
    root = Path(__file__).resolve().parent.parent
    bad = re.compile('\u00e2\u20ac|\u00c3[\u0080-\u00bf]|\u00c2[\u0080-\u00bf]|\ufffd')
    offenders = []
    for pattern in ('app/**/*.py', 'app/static/*.js', 'app/static/*.html', 'tests/*.py', 'tools/*.py', '*.py', '*.md', 'docs/*.md'):
        for p in root.glob(pattern):
            if p.name == Path(__file__).name:
                continue
            if bad.search(p.read_text(encoding='utf-8-sig')):
                offenders.append(str(p.relative_to(root)))
    assert not offenders, offenders
