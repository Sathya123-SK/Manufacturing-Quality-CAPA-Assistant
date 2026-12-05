# Manufacturing Quality Inspection and CAPA Assistant

A small full-stack prototype based on the supplied workflow. It accepts text complaints and optional image evidence, classifies defect descriptions using a supervised text model, prioritizes issues using transparent rules, retrieves similar historical cases, drafts recommendations, and supports a three-role approval workflow.

## Important scope boundary
- Text classification is supervised: TF-IDF features + Logistic Regression trained on the labelled examples in `app/main.py`.
- Historical retrieval uses TF-IDF cosine similarity over the demo historical cases.
- Image uploads are validated and stored against the ticket as evidence. This version does **not** classify image defects with AI. For genuine supervised image classification, add a labelled image dataset (folders by defect class) and train/evaluate a CNN or transfer-learning model.
- Severity is a simple, explainable rule-based triage, not a learned severity model.
- Recommendations are retrieved/adapted from demo history and must be reviewed by quality staff.
- Role selection is a prototype workflow demonstration, not production authentication. Add login, password hashing, signed sessions/JWT and server-side user-role mapping before deployment.

## Run locally (Windows)
1. Install Python 3.10 or newer.
2. Open a terminal in this folder.
3. Create and activate a virtual environment:
   ```powershell
   python -m venv .venv
   .venv\Scripts\activate
   ```
4. Install packages:
   ```powershell
   pip install -r requirements.txt
   ```
5. Start the backend:
   ```powershell
   uvicorn app.main:app --reload
   ```
6. Open http://127.0.0.1:8000
7. API documentation: http://127.0.0.1:8000/docs

## Workflow
1. Complaint reporter creates a ticket with product, batch, machine, description and optional image.
2. Supervised model predicts one of: Crack, Dimensional, Surface, Electrical, Contamination.
3. Rule-based severity assigns High/Medium/Low.
4. Similar historical cases are retrieved.
5. System shows suggested containment, corrective and verification actions.
6. Quality Controller reviews and prioritizes.
7. Financial Advisor records estimated cost.
8. Manager approves or rejects the proposed action.

## Replace demo training data
Edit `TRAINING` in `app/main.py` with real labelled defect descriptions reviewed by your quality team. Keep enough examples per class, split into train/test sets, evaluate precision/recall/F1 and confusion matrix, and avoid training and testing on near-duplicate records.

## Suggested image model phase
Organize images as `dataset/train/<class_name>/...` and `dataset/validation/<class_name>/...`. Use a pretrained CNN (e.g. MobileNetV2/EfficientNet transfer learning) when you have permission to use the images and enough labelled examples. Evaluate per-class recall, especially for safety-critical defects. Do not rely on image predictions alone for product release decisions.
