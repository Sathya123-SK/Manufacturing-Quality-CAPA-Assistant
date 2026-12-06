import io
import pytest
from PIL import Image
from tests.conftest import INCIDENT, png_bytes


def _post(c, content, name='evidence.png', ctype='image/png', **extra):
    return c['hospital_staff'].post('/api/incidents', data={**INCIDENT, **extra}, files={'image': (name, content, ctype)})


def test_valid_png_stored_and_served_to_authorised_only(team, env):
    _, c = team
    r = _post(c, png_bytes())
    assert r.status_code == 201, r.text
    tid = r.json()['id']
    assert len(list((env / 'uploads').iterdir())) == 1
    ok = c['quality_officer'].get(f'/api/incidents/{tid}/image')
    assert ok.status_code == 200 and ok.headers['content-type'] == 'image/png'
    assert c['hospital_staff'].get(f'/api/incidents/{tid}/image').status_code == 200
    assert c['safety_auditor'].get(f'/api/incidents/{tid}/image').status_code == 404  # no IDOR
    assert c['safety_auditor'].get(f'/api/incidents/{tid}').status_code == 404


def test_direct_uploads_path_is_not_public(team):
    _, c = team
    r = _post(c, png_bytes())
    assert c['hospital_staff'].get('/uploads/anything.png').status_code == 404


def test_unauthenticated_image_denied(team, client):
    _, c = team
    tid = _post(c, png_bytes()).json()['id']
    assert client.get(f'/api/incidents/{tid}/image').status_code == 401


def test_fake_image_with_png_extension_rejected(team, env):
    _, c = team
    r = _post(c, b'<?php system($_GET["c"]); ?>')
    assert r.status_code == 400 and 'not a valid image' in r.json()['detail']
    r = _post(c, b'<script>alert(1)</script>', name='x.png')
    assert r.status_code == 400
    up = env / 'uploads'
    assert not up.exists() or not list(up.iterdir())


def test_svg_and_gif_rejected_even_if_valid_images(team):
    _, c = team
    assert _post(c, b'<svg xmlns="http://www.w3.org/2000/svg"/>', 'a.svg', 'image/svg+xml').status_code == 400
    buf = io.BytesIO(); Image.new('P', (5, 5)).save(buf, format='GIF')
    assert _post(c, buf.getvalue(), 'a.gif', 'image/gif').status_code == 400


def test_wrong_extension_but_real_png_is_stored_with_detected_type(team, env):
    _, c = team
    r = _post(c, png_bytes(), name='photo.exe', ctype='application/octet-stream')
    assert r.status_code == 201
    names = [p.name for p in (env / 'uploads').iterdir()]
    assert names[0].endswith('.png') and 'photo' not in names[0]


def test_oversize_rejected(team):
    _, c = team
    big = png_bytes((2400, 2400), color=(1, 2, 3))
    big = big + b'\0' * (5 * 1024 * 1024 + 10 - len(big)) if len(big) < 5 * 1024 * 1024 + 10 else big
    r = _post(c, big)
    assert r.status_code == 400 and '5 MB' in r.json()['detail']


def test_truncated_image_rejected(team):
    _, c = team
    assert _post(c, png_bytes((200, 200))[:120]).status_code == 400


def test_exif_metadata_stripped(team, env):
    _, c = team
    tid = _post(c, png_bytes(fmt='JPEG', exif=True), 'a.jpg', 'image/jpeg').json()['id']
    stored = next((env / 'uploads').iterdir())
    with Image.open(stored) as im:
        assert dict(im.getexif()) == {}
    assert b'SecretCameraMaker' not in stored.read_bytes()


def test_empty_file_field_is_ignored(team):
    _, c = team
    assert c['hospital_staff'].post('/api/incidents', data=INCIDENT, files={'image': ('', b'', 'application/octet-stream')}).status_code == 201


def test_rejected_incident_cleans_up_uploaded_file(team, env):
    _, c = team
    r = _post(c, png_bytes(), title='no')
    up = env / 'uploads'
    assert r.status_code == 400 and (not up.exists() or not list(up.iterdir()))


def test_path_traversal_in_stored_name_cannot_escape(team, env):
    _, c = team
    tid = _post(c, png_bytes()).json()['id']
    from app.db import db
    con = db(); con.execute('UPDATE tickets SET image_path=? WHERE id=?', ('../../etc/passwd', tid)); con.commit(); con.close()
    assert c['quality_officer'].get(f'/api/incidents/{tid}/image').status_code == 404


# ---------------- privacy guard
@pytest.mark.parametrize('text', [
    'Reported by jane.doe@hospital.org about the pump alarm failing in the ward during the check',
    'Call the family on 9876543210 about the cracked wheelchair frame found in the ward corridor',
    'Aadhaar 1234 5678 9012 was written on the wrong specimen label in the lab store',
    'MRN: A123456 was on the label but the wristband showed a different number for the bed',
    'Patient name: Ramesh Kumar was mislabelled on the specimen tube at the collection desk',
    'Wristband DOB: 12/03/1980 did not match the admission record in the ward',
])
def test_pii_rejected(team, text):
    _, c = team
    r = c['hospital_staff'].post('/api/incidents', data={**INCIDENT, 'description': text})
    assert r.status_code == 400 and 'appears to contain' in r.json()['detail']


def test_operational_text_not_flagged(team):
    _, c = team
    ok = 'Bed 12 wristband was missing at specimen collection in Ward 3 and the label did not match the request form.'
    assert c['hospital_staff'].post('/api/incidents', data={**INCIDENT, 'description': ok}).status_code == 201


def test_clinical_scope_warning(team):
    _, c = team
    r = c['hospital_staff'].post('/api/incidents', data={**INCIDENT, 'description': 'Please advise the diagnosis and treatment plan for the equipment fault in the ward today.'})
    assert r.status_code == 201 and 'does not provide diagnosis' in r.json()['scope_warning']


def test_xss_payload_is_stored_as_text_and_json_escaped(team):
    _, c = team
    payload = '<script>alert(1)</script> blocked exit door in the ward corridor today'
    tid = c['hospital_staff'].post('/api/incidents', data={**INCIDENT, 'description': payload}).json()['id']
    d = c['hospital_staff'].get(f'/api/incidents/{tid}')
    assert d.headers['content-type'].startswith('application/json') and d.json()['description'] == payload
