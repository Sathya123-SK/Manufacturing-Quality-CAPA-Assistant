from pathlib import Path
from datetime import datetime, timezone
import hashlib, hmac, json, os, secrets, shutil, sqlite3, uuid
from typing import Optional

from fastapi import FastAPI, UploadFile, File, Form, HTTPException, Depends, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.metrics.pairwise import cosine_similarity

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / 'quality.db'
UPLOADS = ROOT / 'uploads'
UPLOADS.mkdir(exist_ok=True)
SECRET_KEY = os.getenv('CAPA_SECRET_KEY', 'CHANGE_THIS_DEVELOPMENT_SECRET_BEFORE_DEPLOYMENT')
COOKIE_NAME = 'capa_session'
SESSION_MAX_AGE = 60 * 60 * 8
serializer = URLSafeTimedSerializer(SECRET_KEY, salt='capa-auth-v1')

app = FastAPI(title='Quality Inspection and CAPA Assistant', version='1.1')
app.mount('/static', StaticFiles(directory=ROOT/'app'/'static'), name='static')

TRAINING = [
 ('visible crack on metal housing near mounting hole','Crack'), ('hairline fracture found on aluminium component','Crack'),
 ('part has broken edge and crack after machining','Crack'), ('housing split during final inspection','Crack'),
 ('diameter is above tolerance and hole is oversized','Dimensional'), ('length measurement exceeds specification','Dimensional'),
 ('component thickness is below drawing tolerance','Dimensional'), ('shaft diameter is undersized','Dimensional'),
 ('rough surface scratches dents and paint peeling','Surface'), ('surface finish has deep scratches and discoloration','Surface'),
 ('paint coating is uneven and has bubbles','Surface'), ('rust spots and corrosion visible on outer surface','Surface'),
 ('connector does not conduct and electrical test failed','Electrical'), ('circuit board has short circuit during testing','Electrical'),
 ('sensor output is unstable and wiring is loose','Electrical'), ('motor fails electrical continuity test','Electrical'),
 ('dust particles oil contamination and foreign material found','Contamination'), ('grease residue and dirt found inside the product','Contamination'),
 ('foreign particles detected during visual inspection','Contamination'), ('component contaminated by coolant during production','Contamination'),
]
MODEL = Pipeline([('tfidf', TfidfVectorizer(ngram_range=(1,2), stop_words='english')), ('clf', LogisticRegression(max_iter=1000, class_weight='balanced'))])
MODEL.fit([x[0] for x in TRAINING], [x[1] for x in TRAINING])
HISTORY = [
 ('Crack','Hairline cracks near mounting hole on batch B-104','Machine M-02 vibration was above normal; tool holder was worn.','Inspect tool holder, reduce vibration, replace worn tool and inspect affected batch.','High'),
 ('Dimensional','Oversized bore found in batch B-118','CNC offset was not updated after tool replacement.','Recalibrate CNC offset and verify first-off measurements.','Medium'),
 ('Surface','Scratches and coating defects on batch B-121','Improper handling between polishing and painting.','Add protective separators and revise handling instructions.','Low'),
 ('Electrical','Intermittent connector failure in batch B-130','Loose crimping die caused inconsistent terminal connection.','Replace crimping die and perform 100% continuity checks.','High'),
 ('Contamination','Foreign particles inside sealed component batch B-133','Cleaning station filter was blocked.','Clean station, replace filter and introduce hourly checks.','High'),
 ('Crack','Repeated fracture during final inspection','Excessive clamping pressure during machining.','Review clamping settings and perform a controlled trial.','High'),
 ('Dimensional','Shaft diameter below tolerance','Incorrect wear compensation entered by operator.','Lock approved offset ranges and add second-person verification.','Medium'),
]

ROLES = {'quality_controller','manager','customer','inspector','admin'}


def db():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    con.execute('''CREATE TABLE IF NOT EXISTS tickets (
      id TEXT PRIMARY KEY, created_at TEXT, reporter TEXT, product TEXT, batch TEXT, machine TEXT,
      description TEXT, defect TEXT, confidence REAL, severity TEXT, image_path TEXT,
      similar_cases TEXT, recommendations TEXT, status TEXT, qc_note TEXT,
      estimated_cost REAL, finance_note TEXT, manager_note TEXT)''')
    con.execute('''CREATE TABLE IF NOT EXISTS users (
      id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
      password_hash TEXT NOT NULL, role TEXT NOT NULL,
      active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL)''')
    con.execute("PRAGMA table_info(tickets)")
    cols = {r['name'] for r in con.execute('PRAGMA table_info(tickets)').fetchall()}
    migrations = {
      'created_by': 'TEXT', 'source_type': "TEXT NOT NULL DEFAULT 'customer_complaint'",
      'finance_requested': 'INTEGER NOT NULL DEFAULT 0', 'inspection_result': 'TEXT',
      'quantity_affected': 'INTEGER NOT NULL DEFAULT 0', 'rework_cost_per_unit': 'REAL NOT NULL DEFAULT 0',
      'downtime_hours': 'REAL NOT NULL DEFAULT 0', 'downtime_cost_per_hour': 'REAL NOT NULL DEFAULT 0',
      'estimated_rework_cost': 'REAL', 'estimated_downtime_cost': 'REAL',
      'financial_estimate_json': 'TEXT', 'equipment_line': 'TEXT'
    }
    for name, definition in migrations.items():
        if name not in cols:
            con.execute(f'ALTER TABLE tickets ADD COLUMN {name} {definition}')
    # Retire the former manual Financial Advisor role; those accounts become Managers.
    con.execute("UPDATE users SET role='manager' WHERE role='financial_advisor'")
    con.commit()
    return con


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def hash_password(password: str) -> str:
    if len(password) < 10:
        raise HTTPException(400, 'Password must contain at least 10 characters.')
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 310_000)
    return 'pbkdf2_sha256$310000$' + salt.hex() + '$' + digest.hex()


def verify_password(password: str, encoded: str) -> bool:
    try:
        _, rounds, salt_hex, digest_hex = encoded.split('$')
        digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt_hex), int(rounds))
        return hmac.compare_digest(digest.hex(), digest_hex)
    except Exception:
        return False


def public_user(row):
    return {'id': row['id'], 'name': row['name'], 'email': row['email'], 'role': row['role']}


def current_user(request: Request):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise HTTPException(401, 'Please log in to continue.')
    try:
        data = serializer.loads(token, max_age=SESSION_MAX_AGE)
    except SignatureExpired:
        raise HTTPException(401, 'Your session expired. Please log in again.')
    except BadSignature:
        raise HTTPException(401, 'Invalid session. Please log in again.')
    con = db()
    row = con.execute('SELECT * FROM users WHERE id=? AND active=1', (data.get('uid'),)).fetchone()
    con.close()
    if not row:
        raise HTTPException(401, 'Account is unavailable. Please contact an administrator.')
    return public_user(row)


def require_roles(*allowed):
    def dependency(user=Depends(current_user)):
        if user['role'] not in allowed:
            raise HTTPException(403, 'You do not have permission to perform this action.')
        return user
    return dependency


def create_user(name, email, password, role):
    con = db()
    try:
        uid = 'USR-' + uuid.uuid4().hex[:10].upper()
        con.execute('INSERT INTO users (id,name,email,password_hash,role,created_at) VALUES (?,?,?,?,?,?)',
                    (uid, name.strip(), email.strip().lower(), hash_password(password), role, now()))
        con.commit()
        return uid
    except sqlite3.IntegrityError:
        raise HTTPException(409, 'An account with this email already exists.')
    finally:
        con.close()


@app.on_event('startup')
def startup():
    con = db()
    # One-time bootstrap admin. Configure these environment variables before first launch.
    admin_email = os.getenv('CAPA_ADMIN_EMAIL', '').strip().lower()
    admin_password = os.getenv('CAPA_ADMIN_PASSWORD', '')
    if admin_email and admin_password:
        exists = con.execute('SELECT id FROM users WHERE email=?', (admin_email,)).fetchone()
        if not exists:
            uid = 'USR-' + uuid.uuid4().hex[:10].upper()
            con.execute('INSERT INTO users (id,name,email,password_hash,role,created_at) VALUES (?,?,?,?,?,?)',
                        (uid, 'System Administrator', admin_email, hash_password(admin_password), 'admin', now()))
            con.commit()
    con.close()


@app.get('/')
def home():
    return FileResponse(ROOT/'app'/'static'/'index.html')


@app.get('/api/health')
def health():
    return {'status':'ok','model':'supervised TF-IDF + Logistic Regression','image_ai':'not enabled; images are stored as evidence','financial_estimation':'rule-based estimate from user-supplied cost inputs'}


@app.post('/api/auth/signup')
def signup(body: dict, response: Response):
    name = str(body.get('name','')).strip()
    email = str(body.get('email','')).strip().lower()
    password = str(body.get('password',''))
    if len(name) < 2 or '@' not in email:
        raise HTTPException(400, 'Enter a valid name and email address.')
    uid = create_user(name, email, password, 'quality_controller')
    return login_user(uid, response)


@app.post('/api/auth/signup/customer')
def signup_customer(body: dict, response: Response):
    return signup_with_role(body, response, 'customer')


@app.post('/api/auth/signup/inspector')
def signup_inspector(body: dict, response: Response):
    return signup_with_role(body, response, 'inspector')


def signup_with_role(body, response, role):
    name = str(body.get('name','')).strip(); email = str(body.get('email','')).strip().lower(); password = str(body.get('password',''))
    if len(name) < 2 or '@' not in email:
        raise HTTPException(400, 'Enter a valid name and email address.')
    uid = create_user(name, email, password, role)
    return login_user(uid, response)


def login_user(uid, response):
    con = db(); row = con.execute('SELECT * FROM users WHERE id=?', (uid,)).fetchone(); con.close()
    token = serializer.dumps({'uid': uid})
    response.set_cookie(COOKIE_NAME, token, max_age=SESSION_MAX_AGE, httponly=True, secure=False, samesite='lax', path='/')
    return {'user': public_user(row)}


@app.post('/api/auth/login')
def login(body: dict, response: Response):
    email = str(body.get('email','')).strip().lower(); password = str(body.get('password',''))
    con = db(); row = con.execute('SELECT * FROM users WHERE email=? AND active=1', (email,)).fetchone(); con.close()
    if not row or not verify_password(password, row['password_hash']):
        raise HTTPException(401, 'Incorrect email or password.')
    return login_user(row['id'], response)


@app.post('/api/auth/logout')
def logout(response: Response):
    response.delete_cookie(COOKIE_NAME, path='/')
    return {'message':'Logged out successfully.'}


@app.get('/api/auth/me')
def me(user=Depends(current_user)):
    return {'user': user}


@app.get('/api/admin/users')
def list_users(user=Depends(require_roles('admin'))):
    con = db(); rows = con.execute('SELECT id,name,email,role,active,created_at FROM users ORDER BY created_at DESC').fetchall(); con.close()
    return [dict(r) for r in rows]


class RoleUpdate(BaseModel):
    role: str
    active: bool = True


@app.patch('/api/admin/users/{uid}')
def update_user(uid: str, body: RoleUpdate, user=Depends(require_roles('admin'))):
    if body.role not in ROLES or body.role == 'admin':
        raise HTTPException(400, 'Invalid assignable role.')
    con = db(); cur = con.execute('UPDATE users SET role=?, active=? WHERE id=?', (body.role, int(body.active), uid)); con.commit(); con.close()
    if cur.rowcount == 0: raise HTTPException(404, 'User not found.')
    return {'message':'User account updated.'}


@app.get('/api/tickets')
def tickets(user=Depends(current_user)):
    con=db()
    if user['role'] in ('quality_controller','manager','admin'):
        rows=con.execute('SELECT * FROM tickets ORDER BY created_at DESC').fetchall()
    else:
        rows=con.execute('SELECT * FROM tickets WHERE created_by=? ORDER BY created_at DESC',(user['id'],)).fetchall()
    con.close(); return [dict(r) for r in rows]


@app.get('/api/history')
def history(user=Depends(require_roles('quality_controller','manager','admin'))):
    return [{'defect':x[0],'case':x[1],'root_cause':x[2],'action':x[3],'severity':x[4]} for x in HISTORY]


@app.post('/api/tickets')
async def create_ticket(request: Request, reporter: str=Form(...), product: str=Form(...), batch: str=Form(''), machine: str=Form(''), description: str=Form(...), quantity_affected: int=Form(0), rework_cost_per_unit: float=Form(0), downtime_hours: float=Form(0), downtime_cost_per_hour: float=Form(0), equipment_line: str=Form(''), image: Optional[UploadFile]=File(None), user=Depends(require_roles('quality_controller','customer','inspector'))):
    if len(description.strip()) < 8: raise HTTPException(400,'Please enter a more detailed defect description.')
    if quantity_affected < 0 or rework_cost_per_unit < 0 or downtime_hours < 0 or downtime_cost_per_hour < 0:
        raise HTTPException(400, 'Quantity and cost inputs cannot be negative.')
    pred=MODEL.predict([description])[0]; probs=MODEL.predict_proba([description])[0]; confidence=float(max(probs))
    text=description.lower(); high_words=['crack','fracture','broken','short circuit','electrical failure','contamination','safety','leak']
    severity='High' if any(w in text for w in high_words) else ('Medium' if pred=='Dimensional' else 'Low')
    vectorizer=MODEL.named_steps['tfidf']; q=vectorizer.transform([description]); hist_text=[h[1]+' '+h[2] for h in HISTORY]
    sims=cosine_similarity(q,vectorizer.transform(hist_text))[0]; best=sorted(enumerate(sims),key=lambda z:z[1],reverse=True)[:3]
    similar=[]
    for idx,score in best:
        h=HISTORY[idx]
        if score>0.02: similar.append({'defect':h[0],'case':h[1],'root_cause':h[2],'action':h[3],'similarity':round(float(score),3)})
    if not similar: similar=[{'defect':'No close match','case':'No sufficiently similar demo record found','root_cause':'Requires quality-engineer investigation','action':'Collect measurements, inspect machine settings and document the investigation.','similarity':0}]
    recs=[s['action'] for s in similar[:2]] + ['Containment: identify and hold potentially affected units until inspection is complete.','Verify effectiveness: inspect the next production batch and record the results.']
    image_path=''
    if image and image.filename:
        suffix=Path(image.filename).suffix.lower()
        if suffix not in ['.jpg','.jpeg','.png','.webp']: raise HTTPException(400,'Upload JPG, PNG or WEBP images only.')
        content = await image.read()
        if len(content) > 5 * 1024 * 1024: raise HTTPException(400, 'Image must be 5 MB or smaller.')
        from PIL import Image
        import io
        try:
            with Image.open(io.BytesIO(content)) as im:
                im.verify()
        except Exception:
            raise HTTPException(400, 'The uploaded file is not a valid image.')
        name=f'{uuid.uuid4().hex}{suffix}'; dest=UPLOADS/name
        dest.write_bytes(content)
        image_path=f'/uploads/{name}'
    rework_total = quantity_affected * rework_cost_per_unit
    downtime_total = downtime_hours * downtime_cost_per_hour
    estimate_total = rework_total + downtime_total
    estimate = {'currency':'INR','quantity_affected':quantity_affected,'rework_cost':round(rework_total,2),'downtime_cost':round(downtime_total,2),'total':round(estimate_total,2),'complete': bool(quantity_affected > 0 and (rework_cost_per_unit > 0 or downtime_cost_per_hour > 0)), 'basis':'quantity × rework cost per unit + downtime hours × downtime cost per hour'}
    tid='QCAPA-'+uuid.uuid4().hex[:7].upper()
    source_type = 'customer_complaint' if user['role']=='customer' else ('inspection_defect' if user['role']=='inspector' else 'quality_team_entry')
    initial_status = 'Submitted - Awaiting Quality Review'
    con=db(); con.execute('''INSERT INTO tickets (id,created_at,reporter,product,batch,machine,description,defect,confidence,severity,image_path,similar_cases,recommendations,status,qc_note,estimated_cost,finance_note,manager_note,created_by,source_type,finance_requested,inspection_result,quantity_affected,rework_cost_per_unit,downtime_hours,downtime_cost_per_hour,estimated_rework_cost,estimated_downtime_cost,financial_estimate_json,equipment_line) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
      (tid,now(),reporter,product,batch,machine,description,pred,confidence,severity,image_path,json.dumps(similar),json.dumps(recs),initial_status,'',estimate_total if estimate['complete'] else None,'','',user['id'],source_type,0,'',quantity_affected,rework_cost_per_unit,downtime_hours,downtime_cost_per_hour,rework_total,downtime_total,json.dumps(estimate),equipment_line))
    con.commit(); con.close()
    return {'id':tid,'defect':pred,'confidence':round(confidence,3),'severity':severity,'similar_cases':similar,'recommendations':recs,'status':initial_status,'image_path':image_path,'source_type':source_type,'financial_estimate':estimate}


@app.get('/uploads/{name}')
def uploaded_image(name:str, user=Depends(current_user)):
    path=UPLOADS/name
    if not path.exists() or path.parent != UPLOADS: raise HTTPException(404)
    return FileResponse(path)


class Review(BaseModel):
    action: str
    note: Optional[str] = ''

class CostReview(BaseModel):
    estimated_cost: float = Field(ge=0)
    note: Optional[str] = ''

class Approval(BaseModel):
    decision: str
    note: Optional[str] = ''


@app.post('/api/tickets/{tid}/quality-review')
def quality_review(tid:str, body:Review, user=Depends(require_roles('quality_controller'))):
    if body.action not in ['Prioritize','Request More Information']: raise HTTPException(400,'Invalid action')
    con=db(); row=con.execute('SELECT status FROM tickets WHERE id=?',(tid,)).fetchone()
    if not row: con.close(); raise HTTPException(404,'Ticket not found')
    status='Reviewed - Awaiting Manager Decision' if body.action=='Prioritize' else 'More Information Required'
    con.execute('UPDATE tickets SET status=?, qc_note=? WHERE id=?',(status,body.note,tid)); con.commit(); con.close()
    return {'status':status}


@app.post('/api/tickets/{tid}/manager-decision')
def manager_decision(tid:str, body:Approval, user=Depends(require_roles('manager'))):
    if body.decision not in ['Approve','Reject']: raise HTTPException(400,'Invalid decision')
    con=db(); row=con.execute('SELECT id FROM tickets WHERE id=?',(tid,)).fetchone()
    if not row: con.close(); raise HTTPException(404,'Ticket not found')
    status='Approved - Action to Implement' if body.decision=='Approve' else 'Rejected - Rework Required'
    con.execute('UPDATE tickets SET status=?, manager_note=? WHERE id=?',(status,body.note,tid)); con.commit(); con.close()
    return {'status':status}
