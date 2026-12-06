# Manufacturing Quality Inspection and CAPA Assistant

A working prototype for complaint intake, supervised text defect classification, severity triage, historical case retrieval, and role-based quality review.

## Current capabilities

- Complaint and inspection ticket creation with optional JPG, PNG, or WEBP evidence images.
- Supervised text classification using TF-IDF and Logistic Regression.
- Rule-based severity prioritization.
- Similar historical case retrieval using cosine similarity.
- Role-based workflow for Quality Controller, Manager, Customer, Inspector, and Admin.
- Automated financial impact estimation from case-entered cost inputs; Manager retains approval authority.
- Manager approval or rejection.
- SQLite persistence. Existing `quality.db` ticket records are preserved by additive schema migrations.

**Image AI is not enabled yet.** Images are stored as evidence. CNN-based image classification requires a labelled image dataset and will be added in a later development strip. The historical dataset and classifier training examples are demonstration data, not validated industrial data.

## Technology stack

- Python, FastAPI, Uvicorn
- HTML, CSS, JavaScript
- SQLite
- Scikit-learn: TF-IDF, Logistic Regression, cosine similarity
- Signed HTTP-only session cookie; PBKDF2-HMAC-SHA256 password hashing

## Setup on Windows PowerShell

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Set a unique secret for the current terminal session before starting the server:

```powershell
$env:CAPA_SECRET_KEY = [guid]::NewGuid().ToString() + [guid]::NewGuid().ToString()
```

Create the initial administrator account:

```powershell
python create_admin.py
```

Then start the application:

```powershell
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000 . API documentation: http://127.0.0.1:8000/docs .

## Account registration and roles

- Public signup creates a Quality Controller account.
- The signup page also provides separate Customer and Inspector registration options.
- Manager accounts must be assigned by an Admin.
- The Admin can assign roles in the Administrator: user access panel.
- Quality Controllers share the team queue.
- Customers and Inspectors see only the tickets they created.
- Financial estimates are calculated automatically and shown to the Manager.

## Workflow

1. Customer, Inspector, or Quality Controller creates a ticket.
2. The system classifies the text, prioritizes severity, and retrieves similar historical cases.
3. Quality Controller reviews the case and submits findings.
4. The system calculates an indicative financial estimate from quantity, rework unit cost, downtime hours and downtime hourly cost.
5. Manager reviews the technical proposal and estimate, then approves or rejects the action.
6. Manager approves or rejects the proposed action.

## Important security notes

- Do not commit `.env`, database files, or uploaded complaint evidence.
- The local development cookie is configured for HTTP on localhost. For HTTPS deployment, set the cookie's `secure` flag to `True` and use a production secret.
- This is a prototype. Before public deployment, add rate limiting, email verification, password reset, stronger account administration, CSRF protections appropriate to the deployment architecture, and audit logging.
- The application uses a local SQLite database and local file storage. Multi-instance deployment requires shared persistent storage and a production database.

## Strip 2 additions

Strip 2 extends the existing manufacturing workflow with production-line and cost-input fields, validated image evidence, and an automatic financial impact estimate. The estimate is a transparent Python business-rule calculation:

`estimated total = (quantity affected × rework cost per unit) + (downtime hours × downtime cost per hour)`

The estimate is only marked complete when a positive affected quantity and at least one positive cost rate are supplied. Missing inputs are not guessed. It is an indicative estimate, not an accounting value.

The former Financial Advisor role is retired. On database initialization, existing users with that role are converted to Manager so they retain access to their accounts. The Manager reviews the automated estimate and makes the final decision. Legacy finance columns remain in SQLite for backward compatibility; the manual Financial Advisor endpoints and UI are removed.

Images are accepted as JPG, PNG or WEBP, validated as actual image files, and limited to 5 MB. Images are stored as evidence only. CNN-based image classification is not implemented in this strip.

The supervised text classifier and TF-IDF cosine-similarity historical retrieval remain the prototype implementations. Their current training/history data are small demonstration samples, not production-grade manufacturing datasets.
