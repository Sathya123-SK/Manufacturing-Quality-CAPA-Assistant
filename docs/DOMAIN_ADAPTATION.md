# Domain Adaptation: Manufacturing Quality to Healthcare Operational CAPA

## 1. Background

This project has evolved from a manufacturing quality-management concept into the **Healthcare Quality & Patient Safety
CAPA Assistant** supplied in this V3 archive. The adaptation changes the operational context and terminology while
retaining the central quality-management idea: record an issue, investigate it, decide and assign actions, verify
effectiveness, and preserve an accountable history.

The current application is explicitly non-clinical. It is intended for synthetic demonstration of healthcare operational
quality and patient-safety incident handling, not diagnosis or treatment.

## 2. Original Problem Statement

The original project problem statement was **Manufacturing Quality Inspection and CAPA Assistant**.

The original context concerned manufacturing quality inspection, defect tracking, batch-related quality issues,
historical quality records, root-cause investigation, and corrective and preventive actions (CAPA). These concepts
provide the quality-management foundation for the project.

The supplied archive identifies the repository lineage in the README as `main` (original manufacturing prototype),
`development` (enhanced manufacturing version), and `healthcare-capa` (the healthcare application). It does not contain
a complete original manufacturing requirements specification, so this document does not infer additional detailed
requirements or claim that those manufacturing capabilities are present in V3.

## 3. Reason for Domain Adaptation

The application was adapted to a healthcare operational quality context because NovintiX operates in the medical
technology domain. This is the design rationale for applying the project's quality-management and CAPA approach to
healthcare operations and patient-safety processes.

This statement describes the project's rationale only. The supplied project files do not establish that NovintiX
explicitly requested, reviewed, or approved the healthcare adaptation.

The resulting application uses healthcare operational concepts such as infection prevention and control, medical
equipment safety, medication storage and handling, patient-identification processes, sterilisation, documentation,
facility hazards, and administrative quality deviations.

## 4. Manufacturing-to-Healthcare Conceptual Mapping

| Original manufacturing concept | Healthcare adaptation |
|---|---|
| Product defects | Healthcare operational quality incidents |
| Inspection failures | Safety and quality reporting / observations |
| Production-related quality records | Healthcare incident records |
| Repeated manufacturing defects | Recurring healthcare operational issues |
| Historical quality records | Historical incident and CAPA records |
| Root-cause investigation | Healthcare operational quality investigation |
| Corrective-action plan | Healthcare CAPA plan |
| Quality engineer review | Quality Officer investigation and review |
| Production manager approval | Department Manager approval |
| Manufacturing quality cost | Estimated operational financial impact |

These are **conceptual mappings, not direct technical equivalents**. They explain how the project's quality-management ideas
are interpreted in the adapted domain. They do not imply that manufacturing production, product inspection, or batch
traceability is technically represented by the healthcare application.

## 5. Retained CAPA Principles

The healthcare adaptation retains the following principles from the original CAPA-oriented problem:

- **Structured issue capture:** operational incidents are recorded with descriptive information and category/severity context.
- **Investigation:** users record investigation findings and conclusions; root-cause fields and review steps support a
  documented investigation.
- **Human review and approval:** Quality Officer review and Department Manager decisions remain explicit workflow gates.
- **Corrective and preventive action:** actions can be assigned, given due dates, tracked through statuses, and reviewed.
- **Effectiveness verification:** a structured plan can define measurable criteria and a due date; results are recorded.
- **Closure and learning history:** closure acceptance and reopening are supported, with earlier cycles and activity history
  retained.
- **Traceability:** per-incident activity and administrator audit records provide a history of actions and decisions.

The recommendation engine is advisory. It provides category-playbook suggestions and similar-incident references; it does
not autonomously establish root cause or make approval decisions.

## 6. Implemented Capabilities

The following capabilities are supported by the supplied application modules, configuration, and tests:

1. **Healthcare operational incident intake:** incident reporting with categories for infection control, equipment safety,
   medication storage, patient identification, sterilisation, documentation, facility hazards, administrative issues, and
   other operational incidents.
2. **Text-based classification support:** a local TF-IDF and Logistic Regression model provides category predictions and
   confidence information. Low-confidence results are flagged for human confirmation.
3. **Rule-based severity assessment:** transparent rules produce severity levels and show the reasons/rules applied;
   permitted overrides require a recorded reason.
4. **Historical similarity and recommendations:** lexical TF-IDF cosine similarity retrieves relevant synthetic reference
   cases and eligible facility records. Category playbooks provide containment, corrective, preventive, and verification
   suggestions. This is not semantic embedding retrieval or autonomous root-cause analysis.
5. **Investigation and workflow review:** findings/conclusions, Quality Officer review, manager approval/rejection, and
   revision stages are implemented in the CAPA workflow.
6. **Action management:** corrective and preventive actions can be assigned and tracked; overdue detection/escalation is
   recorded as in-app audit activity when dashboard or incident-list reads occur.
7. **Effectiveness verification:** structured verification plans support criteria and due dates, and verification records
   capture outcomes and criterion assessments. Closure acceptance and reopening are supported.
8. **Evidence-image handling:** optional JPG, PNG, and WEBP uploads are validated, decoded, sanitised, and stored as
   evidence. Images are not analysed or AI-classified.
9. **Operational financial estimate:** the application calculates an estimate using supplied affected quantity, rework
   cost per unit, downtime hours, and downtime cost per hour. It is based on user-provided values and existing arithmetic
   rules; it is not a fully automated financial-impact assessment.
10. **Persistence and oversight:** SQLite stores application records; the application includes role/state workflow checks,
    incident activity history, an administrator audit log, and dashboard views.

The application modules provide the implementation evidence: `app/config.py` defines the healthcare categories and roles;
`app/workflow.py` implements the CAPA lifecycle; `app/ml.py` and `app/knowledge.py` implement local classification,
severity, retrieval, and playbooks; `app/finance.py` implements the estimate; `app/images.py` handles evidence images;
and `app/db.py` implements SQLite schema and migrations. The corresponding tests cover workflow, ML, finance, uploads,
authentication, and other V3 behaviour.

## 7. Scope and Limitations

### Manufacturing-specific scope not implemented

The current healthcare V3 application does not implement manufacturing production-line inspection, product-defect
inspection/disposition, batch or lot traceability, production process monitoring, or integrations with manufacturing
inspection equipment or production systems. Manufacturing-specific requirements from the original concept should not be
reported as completed features.

The database retains a legacy `tickets` table and maps older manufacturing-era role/status values during migration.
This is a compatibility and data-migration detail; it is not a user-facing manufacturing workflow.

### Healthcare and clinical boundaries

- The application handles **non-clinical operational quality incidents only**. It does not diagnose, prescribe, recommend
  treatment, or make clinical decisions.
- It is not clinically validated and is not a production-ready hospital or medical-device system.
- Bundled model training and reference material is synthetic. Reported evaluation metrics apply to synthetic text only
  and do not establish real-world healthcare performance.
- The classifier is lexical. Similarity retrieval uses TF-IDF cosine similarity, not semantic embeddings.
- No LLM-based or agentic AI system is implemented. Recommendations are rules/playbook suggestions for human consideration.
- Uploaded images are stored as sanitised evidence; image classification or AI image analysis is not implemented.
- The privacy filter is heuristic and cannot guarantee that submitted free text contains no personal identifiers.
  The README warns against entering patient identifiers or real patient information.
- Financial impact is an estimate based on user-supplied inputs and the existing formula, not an automatically verified
  accounting or cost-of-care calculation.
- SQLite is single-node; the application has no e-mail notification service, persistent cross-restart throttling,
  automatic retention/archiving policy, or background scheduler. Overdue checks occur opportunistically on dashboard
  and incident-list reads.
- The archive's completion and test documents describe the checks that were previously run and explicitly identify
  browser, Docker, deployment, security, and real-world ML validation that were not performed. This documentation update
  does not rerun or extend those checks.

## 8. Conclusion

The V3 deliverable is a **healthcare operational quality-management and patient-safety CAPA prototype** adapted from a
manufacturing quality inspection and CAPA concept. It retains the core quality-management pattern of structured reporting,
investigation, human review, corrective/preventive action, effectiveness verification, closure, and traceable history.
Its implemented healthcare scope is limited to non-clinical operational incidents and synthetic demonstration data.
The conceptual mapping explains the domain shift; it should not be interpreted as evidence that manufacturing-specific
inspection capabilities or clinically validated functionality are implemented.
