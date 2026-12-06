"""Load SYNTHETIC demonstration data (optional).

Creates one demo user per role and a handful of synthetic, non-identifiable incidents in
different lifecycle stages so the dashboard has real records to show.

    python seed_demo.py                 # random password is generated and printed once
    CAPA_DEMO_PASSWORD='...' python seed_demo.py

Refuses to run if incidents already exist (so it never mixes with real records).
"""
import os
import secrets
import sys
from datetime import date, timedelta

from app.db import db
from app.main import UserError, create_user
from app import workflow as W

ROLES = ['hospital_staff', 'safety_auditor', 'quality_officer', 'department_manager']
DOMAIN = 'demo.example'


def main():
    con = db()
    if con.execute('SELECT COUNT(*) FROM tickets').fetchone()[0]:
        sys.exit('Database already contains incidents; refusing to seed demo data.')
    password = os.getenv('CAPA_DEMO_PASSWORD') or secrets.token_urlsafe(12)
    users = {}
    for role in ROLES:
        email = f'{role}@{DOMAIN}'
        try:
            create_user(role.replace('_', ' ').title(), email, password, role)
        except UserError as exc:
            if exc.status != 409:
                raise
        users[role] = dict(con.execute('SELECT id,name,email,role FROM users WHERE email=?', (email,)).fetchone())
    staff, aud, qo, dm = (users[r] for r in ROLES)
    due = (date.today() + timedelta(days=21)).isoformat()
    today = date.today()

    def mk(user, title, desc, dept, loc, days_ago, **fin):
        d = {'title': title, 'description': desc, 'department': dept, 'location': loc,
             'occurred_on': (today - timedelta(days=days_ago)).isoformat(), **fin}
        return W.create_incident(con, user, d)['id']

    def plan(tid, cat, root, owner):
        W.start_investigation(con, qo, tid)
        W.save_investigation(con, qo, tid, {'root_cause': root, 'category': cat})
        W.add_action(con, qo, tid, {'kind': 'corrective', 'description': 'Correct the immediate problem and document it', 'owner_id': owner['id'], 'due_date': due})
        W.add_action(con, qo, tid, {'kind': 'preventive', 'description': 'Add a recurring check to the department schedule', 'owner_id': owner['id'], 'due_date': due})
        W.submit_for_approval(con, qo, tid)

    a = mk(staff, 'Sterilisation indicator failed on instrument pack', 'Chemical indicator inside the instrument pack showed an incomplete sterilisation result when opened in the theatre store.', 'Central Sterile Services', 'CSSD Autoclave 2', 9, quantity_affected='20', rework_cost_per_unit='150', downtime_hours='2', downtime_cost_per_hour='2000')
    plan(a, 'sterilisation', 'Packs were released before the indicator check was completed.', staff)
    W.manager_decision(con, dm, a, 'approve', 'Plan accepted.')
    for act in con.execute('SELECT id FROM actions WHERE ticket_id=?', (a,)).fetchall():
        W.update_action(con, staff, a, act['id'], 'Completed', 'Completed and checked')
    W.record_verification(con, qo, a, 'Effective', 'No indicator failures across 30 days of loads.')
    W.closure_decision(con, dm, a, 'accept', 'Accepted')

    b = mk(aud, 'Fire exit blocked by linen trolleys', 'Fire exit door on the ward corridor was blocked by stored linen trolleys and boxes during the safety round.', 'Inpatient Ward', 'Ward 3 east corridor', 6, quantity_affected='0')
    plan(b, 'facility_hazard', 'No designated storage bay for trolleys.', staff)
    W.manager_decision(con, dm, b, 'approve', '')

    c = mk(staff, 'Medicine refrigerator temperature above range overnight', 'The medicine refrigerator logged a temperature above the permitted range overnight and the log was not reviewed in the morning.', 'Pharmacy', 'Ward 5 treatment room', 4, quantity_affected='35', rework_cost_per_unit='90')
    W.start_investigation(con, qo, c)

    mk(aud, 'Hand rub dispensers empty at isolation ward entrance', 'Hand rub dispensers were empty at the isolation ward entrance during the observation audit and staff skipped hand hygiene.', 'Inpatient Ward', 'Isolation ward', 3)
    mk(staff, 'Wristband missing at specimen collection', 'Specimen was collected from a patient in bed 12 without an identification wristband and the label did not match the request form.', 'Laboratory', 'Ward 2, bed 12', 2)
    mk(staff, 'Unclear thing observed', 'Something zzzz qqqq was seen near the thing in the corridor and stuff.', 'Other', '', 1)
    d = mk(aud, 'Cleaning log entries left blank', 'The theatre cleaning log had blank entries for two consecutive shifts and no supervisor signature.', 'Operating Theatre', 'Theatre 1', 5)
    plan(d, 'documentation', 'Paper log kept in the store room away from point of use.', staff)
    con.close()
    print('Demo data loaded. Logins (all share one password):')
    for u in users.values():
        print('  ', u['email'])
    print('Password:', password)


if __name__ == '__main__':
    main()
