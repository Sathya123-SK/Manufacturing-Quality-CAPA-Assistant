from pathlib import Path
from datetime import datetime
import json, shutil, sqlite3, uuid
from typing import Optional
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.metrics.pairwise import cosine_similarity

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / 'quality.db'
UPLOADS = ROOT / 'uploads'
UPLOADS.mkdir(exist_ok=True)
app = FastAPI(title='Quality Inspection and CAPA Assistant', version='1.0')
app.mount('/static', StaticFiles(directory=ROOT/'app'/'static'), name='static')

# Small labelled demonstration set. Replace/extend with real, quality-approved records.
TRAINING = [
 ('visible crack on metal housing near mounting hole','Crack'),
 ('hairline fracture found on aluminium component','Crack'),
 ('part has broken edge and crack after machining','Crack'),
 ('housing split during final inspection','Crack'),
 ('diameter is above tolerance and hole is oversized','Dimensional'),
 ('length measurement exceeds specification','Dimensional'),
 ('component thickness is below drawing tolerance','Dimensional'),
 ('shaft diameter is undersized','Dimensional'),
 ('rough surface scratches dents and paint peeling','Surface'),
 ('surface finish has deep scratches and discoloration','Surface'),
 ('paint coating is uneven and has bubbles','Surface'),
 ('rust spots and corrosion visible on outer surface','Surface'),
 ('connector does not conduct and electrical test failed','Electrical'),
 ('circuit board has short circuit during testing','Electrical'),
 ('sensor output is unstable and wiring is loose','Electrical'),
 ('motor fails electrical continuity test','Electrical'),
 ('dust particles oil contamination and foreign material found','Contamination'),
 ('grease residue and dirt found inside the product','Contamination'),
 ('foreign particles detected during visual inspection','Contamination'),
 ('component contaminated by coolant during production','Contamination'),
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

class Review(BaseModel):
    role: str
    action: str
    note: Optional[str] = ''

class CostReview(BaseModel):
    role: str
    estimated_cost: float
    note: Optional[str] = ''

class Approval(BaseModel):
    role: str
    decision: str
    note: Optional[str] = ''


def db():
    con=sqlite3.connect(DB); con.row_factory=sqlite3.Row
    con.execute('''CREATE TABLE IF NOT EXISTS tickets (
      id TEXT PRIMARY KEY, created_at TEXT, reporter TEXT, product TEXT, batch TEXT, machine TEXT,
      description TEXT, defect TEXT, confidence REAL, severity TEXT, image_path TEXT,
      similar_cases TEXT, recommendations TEXT, status TEXT, qc_note TEXT,
      estimated_cost REAL, finance_note TEXT, manager_note TEXT)''')
    con.commit(); return con

@app.on_event('startup')
def startup():
    con=db(); con.close()

@app.get('/')
def home(): return FileResponse(ROOT/'app'/'static'/'index.html')

@app.get('/api/health')
def health(): return {'status':'ok','model':'supervised TF-IDF + Logistic Regression','image_ai':'not enabled; images are stored as evidence'}

@app.get('/api/tickets')
def tickets():
    con=db(); rows=con.execute('SELECT * FROM tickets ORDER BY created_at DESC').fetchall(); con.close()
    return [dict(r) for r in rows]

@app.get('/api/history')
def history(): return [{'defect':x[0],'case':x[1],'root_cause':x[2],'action':x[3],'severity':x[4]} for x in HISTORY]

@app.post('/api/tickets')
async def create_ticket(reporter: str=Form(...), product: str=Form(...), batch: str=Form(''), machine: str=Form(''), description: str=Form(...), image: Optional[UploadFile]=File(None)):
    if len(description.strip()) < 8: raise HTTPException(400,'Please enter a more detailed defect description.')
    pred=MODEL.predict([description])[0]
    probs=MODEL.predict_proba([description])[0]
    confidence=float(max(probs))
    # Severity is a transparent rule-based triage, not a model prediction.
    text=description.lower()
    high_words=['crack','fracture','broken','short circuit','electrical failure','contamination','safety','leak']
    severity='High' if any(w in text for w in high_words) else ('Medium' if pred=='Dimensional' else 'Low')
    vectorizer=MODEL.named_steps['tfidf']; q=vectorizer.transform([description]); hist_text=[h[1]+' '+h[2] for h in HISTORY]
    sims=cosine_similarity(q,vectorizer.transform(hist_text))[0]
    best=sorted(enumerate(sims),key=lambda z:z[1],reverse=True)[:3]
    similar=[]
    for idx,score in best:
        h=HISTORY[idx]
        if score>0.02: similar.append({'defect':h[0],'case':h[1],'root_cause':h[2],'action':h[3],'similarity':round(float(score),3)})
    if not similar:
        similar=[{'defect':'No close match','case':'No sufficiently similar demo record found','root_cause':'Requires quality-engineer investigation','action':'Collect measurements, inspect machine settings and document the investigation.','similarity':0}]
    recs=[s['action'] for s in similar[:2]]
    recs.append('Containment: identify and hold potentially affected units until inspection is complete.')
    recs.append('Verify effectiveness: inspect the next production batch and record the results.')
    image_path=''
    if image and image.filename:
        suffix=Path(image.filename).suffix.lower()
        if suffix not in ['.jpg','.jpeg','.png','.webp']: raise HTTPException(400,'Upload JPG, PNG or WEBP images only.')
        name=f'{uuid.uuid4().hex}{suffix}'; dest=UPLOADS/name
        with dest.open('wb') as f: shutil.copyfileobj(image.file,f)
        image_path=f'/uploads/{name}'
    tid='QCAPA-'+uuid.uuid4().hex[:7].upper()
    con=db(); con.execute('''INSERT INTO tickets VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
      (tid,datetime.now().isoformat(timespec='seconds'),reporter,product,batch,machine,description,pred,confidence,severity,image_path,json.dumps(similar),json.dumps(recs),'Awaiting Quality Review','','','',''))
    con.commit(); con.close()
    return {'id':tid,'defect':pred,'confidence':round(confidence,3),'severity':severity,'similar_cases':similar,'recommendations':recs,'status':'Awaiting Quality Review','image_path':image_path}

@app.get('/uploads/{name}')
def uploaded_image(name:str):
    path=UPLOADS/name
    if not path.exists() or path.parent != UPLOADS: raise HTTPException(404)
    return FileResponse(path)

@app.post('/api/tickets/{tid}/quality-review')
def quality_review(tid:str, body:Review):
    if body.role!='Quality Controller': raise HTTPException(403,'Only the Quality Controller can review this step.')
    if body.action not in ['Prioritize','Request More Information']: raise HTTPException(400,'Invalid action')
    con=db(); row=con.execute('SELECT status FROM tickets WHERE id=?',(tid,)).fetchone()
    if not row: con.close(); raise HTTPException(404,'Ticket not found')
    status='Awaiting Financial Review' if body.action=='Prioritize' else 'More Information Required'
    con.execute('UPDATE tickets SET status=?, qc_note=? WHERE id=?',(status,body.note,tid)); con.commit(); con.close()
    return {'status':status}

@app.post('/api/tickets/{tid}/financial-review')
def financial_review(tid:str, body:CostReview):
    if body.role!='Financial Advisor': raise HTTPException(403,'Only the Financial Advisor can complete this step.')
    if body.estimated_cost<0: raise HTTPException(400,'Cost cannot be negative')
    con=db(); row=con.execute('SELECT status FROM tickets WHERE id=?',(tid,)).fetchone()
    if not row: con.close(); raise HTTPException(404,'Ticket not found')
    con.execute('UPDATE tickets SET status=?, estimated_cost=?, finance_note=? WHERE id=?',('Awaiting Manager Approval',body.estimated_cost,body.note,tid)); con.commit(); con.close()
    return {'status':'Awaiting Manager Approval'}

@app.post('/api/tickets/{tid}/manager-decision')
def manager_decision(tid:str, body:Approval):
    if body.role!='Manager': raise HTTPException(403,'Only the Manager can approve or reject.')
    if body.decision not in ['Approve','Reject']: raise HTTPException(400,'Invalid decision')
    status='Approved - Action to Implement' if body.decision=='Approve' else 'Rejected - Rework Required'
    con=db(); row=con.execute('SELECT id FROM tickets WHERE id=?',(tid,)).fetchone()
    if not row: con.close(); raise HTTPException(404,'Ticket not found')
    con.execute('UPDATE tickets SET status=?, manager_note=? WHERE id=?',(status,body.note,tid)); con.commit(); con.close()
    return {'status':status}
