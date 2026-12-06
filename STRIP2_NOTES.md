# Strip 2 implementation notes

## Included
- Manufacturing complaint and inspection case intake retained in one ticket workflow.
- Product, batch, machine, production line and affected quantity fields.
- Text and image evidence; JPG/PNG/WEBP only, maximum 5 MB, image content validated with Pillow.
- Existing supervised text classification (TF-IDF + Logistic Regression) retained.
- Existing TF-IDF cosine-similarity retrieval and demo recommendations retained.
- Automated financial estimate based on explicitly entered affected quantity, rework unit cost, downtime hours and downtime hourly cost.
- Manager sees estimate breakdown and retains approve/reject authority.
- Former Financial Advisor role is removed from role assignment. Existing Financial Advisor accounts are migrated to Manager during DB initialization.

## Financial estimate formula
`(quantity_affected * rework_cost_per_unit) + (downtime_hours * downtime_cost_per_hour)`

Missing cost data is not guessed. The estimate is marked incomplete unless quantity is positive and at least one cost rate is positive. The estimate is indicative only.

## Not included yet
- CNN image classification. Uploaded images are evidence only.
- Production-grade manufacturing training data or a true vector database.
- ERP/MES integration, notifications, multi-step CAPA verification or deployment hardening.

## Existing database compatibility
New ticket columns are added using `ALTER TABLE` only when absent. Existing ticket records are retained. Legacy finance columns remain in the schema for compatibility, but the manual Financial Advisor API workflow is removed.
