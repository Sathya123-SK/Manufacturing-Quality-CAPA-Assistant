# Project status (v3 - Phase 3 checkpoint)

## Current application domain
The final V3 application is a **healthcare operational quality-management and patient-safety CAPA prototype**. It is a
non-clinical adaptation of the earlier Manufacturing Quality Inspection and CAPA Assistant concept. The healthcare framing
is a project design decision based on NovintiX's medical technology domain; the supplied project files do not establish an
explicit NovintiX request or approval. The original Phase 1/2/3 progress records and historical manufacturing lineage below
are retained as recorded and should not be read as milestones that originally took place in the healthcare domain. See
[docs/DOMAIN_ADAPTATION.md](docs/DOMAIN_ADAPTATION.md) for the conceptual mapping, implemented capabilities, and scope limits.

266 tests pass (Python 3.10.12 in this session; Starlette 1.7.0). See MILESTONE_PHASE3.md.

- Phase 1 (inspection): done.
- Phase 2 (bypass fixes + recovery-answer Unicode normalisation + main.py docstring corruption): done and verified.
- Phase 3 (effectiveness verification, overdue tracking, recommendation-filtering fixes, Docker volume fix): done — see MILESTONE_PHASE3.md.
Open: no GitHub push without explicit permission; synthetic-only ML data; not production-ready; Docker changes
reviewed statically only (Docker is not installed in this working environment); no real browser/UI click-through performed.
