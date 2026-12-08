"""Load SYNTHETIC demonstration data (optional).

Creates one demo user per role and eight synthetic, non-identifiable facility-quality incidents in
different lifecycle stages. Image evidence is generated locally as clearly labelled illustrations
(not photographs). Financial figures are operational planning estimates, not accounting values.

    python seed_demo.py                 # random password is generated and printed once
    CAPA_DEMO_PASSWORD='...' python seed_demo.py

Refuses to run if incidents already exist (so it never mixes with real records).
"""
import io
import os
import secrets
import sys
from datetime import date, timedelta

from PIL import Image, ImageDraw

from app import images
from app import workflow as W
from app.db import db
from app.main import UserError, create_user

ROLES = ['hospital_staff', 'safety_auditor', 'quality_officer', 'department_manager']
DOMAIN = 'demo.example'
W_, H_ = 640, 400


def illustration(kind: str, caption: str) -> bytes:
    """Simple pictogram of the situation, stamped 'SYNTHETIC ILLUSTRATION'."""
    im = Image.new('RGB', (W_, H_), '#eaf4f6')
    d = ImageDraw.Draw(im)
    d.rectangle([0, 300, W_, H_], fill='#cfdde3')                      # floor
    if kind == 'fire_exit':
        d.rectangle([230, 70, 410, 300], fill='#ffffff', outline='#0b7a75', width=5)
        d.rectangle([260, 20, 380, 60], fill='#1b9a73'); d.text((282, 33), 'EXIT', fill='white')
        for x, y, w, h in ((200, 220, 120, 80), (300, 250, 130, 50), (250, 160, 100, 70)):
            d.rectangle([x, y, x + w, y + h], fill='#c89a62', outline='#7a5a2d', width=3)
    elif kind == 'ac_unit':
        d.rectangle([140, 80, 500, 190], fill='#ffffff', outline='#2575c4', width=5)
        d.ellipse([200, 105, 270, 165], outline='#2575c4', width=4)
        d.rectangle([330, 120, 470, 130], fill='#bcd8f3'); d.rectangle([330, 145, 470, 155], fill='#bcd8f3')
        d.rectangle([380, 210, 560, 270], fill='#fdf0cf', outline='#8a5a00', width=3); d.text((395, 232), 'PM DUE DATE: OVERDUE', fill='#8a5a00')
    elif kind == 'dispenser':
        d.rectangle([260, 90, 380, 250], fill='#ffffff', outline='#0b7a75', width=5)
        d.rectangle([290, 120, 350, 170], fill='#d9f2ef'); d.text((296, 138), 'EMPTY', fill='#a31d2e')
        d.line([420, 100, 500, 180], fill='#a31d2e', width=8); d.line([500, 100, 420, 180], fill='#a31d2e', width=8)
    elif kind == 'water_leak':
        d.rectangle([0, 0, W_, 70], fill='#dfe7ea'); d.polygon([(280, 70), (360, 70), (320, 130)], fill='#7fb4e3')
        for y in (140, 190, 240):
            d.ellipse([312, y, 328, y + 24], fill='#4f95d6')
        d.ellipse([200, 285, 440, 335], fill='#8fc0ea', outline='#2575c4', width=3)
        d.polygon([(470, 300), (540, 300), (505, 240)], fill='#f2c200'); d.text((492, 272), '!', fill='black')
    elif kind == 'socket':
        d.rectangle([250, 90, 390, 230], fill='#ffffff', outline='#34536b', width=5)
        d.ellipse([290, 130, 310, 150], fill='#34536b'); d.ellipse([330, 130, 350, 150], fill='#34536b')
        d.line([270, 100, 340, 160, 375, 215], fill='#a31d2e', width=4)   # crack
    elif kind == 'waste_bins':
        for i, c in enumerate(('#f2c200', '#a31d2e', '#2575c4', '#1b9a73')):
            x = 120 + i * 120
            d.rectangle([x, 160, x + 90, 300], fill=c, outline='#12324a', width=3)
        d.rectangle([150, 60, 490, 120], fill='#ffffff', outline='#a31d2e', width=3, ); d.text((205, 85), 'NO SEGREGATION SIGNAGE', fill='#a31d2e')
    elif kind == 'checklist':
        d.rectangle([220, 40, 420, 300], fill='#ffffff', outline='#12324a', width=4)
        for i in range(5):
            y = 80 + i * 44
            d.rectangle([240, y, 262, y + 22], outline='#12324a', width=3)
            if i < 2:
                d.line([243, y + 11, 250, y + 19, 260, y + 3], fill='#1b9a73', width=4)
            d.line([280, y + 11, 400, y + 11], fill='#c4d4de', width=4)
    elif kind == 'records':
        d.rectangle([180, 120, 460, 300], fill='#fdf0cf', outline='#8a5a00', width=4)
        for i in range(4):
            d.rectangle([205 + i * 55, 140, 245 + i * 55, 280], fill='#ffffff', outline='#8a5a00', width=2)
        d.rectangle([425, 150, 445, 270], fill='#eaf4f6', outline='#a31d2e', width=2)  # missing page gap
    d.rectangle([0, 0, W_ - 1, H_ - 1], outline='#12324a', width=2)
    d.rectangle([0, H_ - 48, W_, H_], fill='#12324a')
    d.text((14, H_ - 40), 'SYNTHETIC ILLUSTRATION - not a real photograph', fill='#ffffff')
    d.text((14, H_ - 24), caption[:90], fill='#b5e6e0')
    buf = io.BytesIO(); im.save(buf, format='PNG')
    return buf.getvalue()


def main():
    con = db()
    if con.execute('SELECT COUNT(*) FROM tickets').fetchone()[0]:
        sys.exit('Database already contains incidents; refusing to seed demo data.')
    password = os.getenv('CAPA_DEMO_PASSWORD') or secrets.token_urlsafe(12)
    users = {}
    for role in ROLES:
        email = f'{role}@{DOMAIN}'
        dept = 'Inpatient Ward' if role in ('hospital_staff', 'safety_auditor') else ''
        fac = role in ('safety_auditor', 'quality_officer', 'department_manager')
        try:
            create_user(role.replace('_', ' ').title(), email, password, role, department=dept, facility_access=fac)
        except UserError as exc:
            if exc.status != 409:
                raise
        users[role] = dict(con.execute('SELECT id,name,email,role,department,assigned_departments,facility_access FROM users WHERE email=?', (email,)).fetchone())
    staff, aud, qo, dm = (users[r] for r in ROLES)
    today, due = date.today(), (date.today() + timedelta(days=21)).isoformat()

    def mk(user, title, desc, dept, loc, days_ago, pic=None, **fin):
        img = images.store(illustration(pic, title)) if pic else ''
        data = {'title': title, 'description': desc, 'department': dept, 'location': loc,
                'occurred_on': (today - timedelta(days=days_ago)).isoformat(), **fin}
        return W.create_incident(con, user, data, img)['id']

    def plan(tid, cat, root, owner, corrective, preventive):
        W.start_investigation(con, qo, tid)
        W.save_investigation(con, qo, tid, {'root_cause': root, 'category': cat, 'containment': 'Area made safe and supervisor informed.',
                                            'findings': 'Site review and staff interviews completed; root cause confirmed.',
                                            'investigation_conclusion': 'Root cause confirmed; corrective and preventive actions required.'})
        W.submit_for_quality_review(con, qo, tid)
        W.review_investigation(con, qo, tid, 'accept', 'Investigation reviewed and accepted.')
        W.add_action(con, qo, tid, {'kind': 'corrective', 'description': corrective, 'owner_id': owner['id'], 'due_date': due})
        W.add_action(con, qo, tid, {'kind': 'preventive', 'description': preventive, 'owner_id': owner['id'], 'due_date': due})
        W.submit_for_approval(con, qo, tid)

    def finish_actions(tid, who):
        for a in con.execute('SELECT id FROM actions WHERE ticket_id=? AND status!=?', (tid, 'Completed')).fetchall():
            W.update_action(con, who, tid, a['id'], 'Completed', 'Completed and checked on site.')

    # 1 CLOSED: hand hygiene dispenser (full cycle)
    t = mk(aud, 'Hand hygiene station dispenser not functioning',
           'The wall-mounted hand rub dispenser at the Ward 3 entrance was found empty and the pump did not work during the observation round.',
           'Inpatient Ward', 'Ward 3 entrance', 14, 'dispenser', quantity_affected='4', rework_cost_per_unit='1800')
    plan(t, 'infection_control', 'Dispenser refill was not assigned to a named role and the pump was never inspected.', staff,
         'Replace the faulty dispenser and refill all dispensers on the ward', 'Add dispenser check to the daily housekeeping checklist with a named owner')
    W.manager_decision(con, dm, t, 'approve', 'Plan accepted.'); finish_actions(t, staff)
    W.record_verification(con, qo, t, 'Effective', 'Daily checks over 30 days found all dispensers working and full.')
    W.closure_decision(con, dm, t, 'accept', 'Accepted.')

    # 2 APPROVED, actions in progress: fire exit
    t = mk(staff, 'Fire exit obstructed by stored materials',
           'The fire exit door at the east corridor of Ward 3 was blocked by stored cartons and a linen trolley during the safety round.',
           'Inpatient Ward', 'Ward 3 east corridor', 6, 'fire_exit')
    plan(t, 'facility_hazard', 'No designated storage bay and exit routes are not part of the daily round.', staff,
         'Clear the fire exit and relocate the stored materials to a designated bay', 'Mark storage bays and add exit-route checks to the daily safety round')
    W.manager_decision(con, dm, t, 'approve', '')

    # 3 PENDING MANAGER APPROVAL: AC preventive maintenance overdue
    t = mk(staff, 'Preventive maintenance overdue for facility air-conditioning system',
           'The preventive maintenance sticker on the outpatient waiting-hall air-conditioning unit shows a due date three months ago and cooling has been poor.',
           'Facilities and Engineering', 'Outpatient waiting hall', 8, 'ac_unit', quantity_affected='1', rework_cost_per_unit='12000',
           downtime_hours='6', downtime_cost_per_hour='1500')
    plan(t, 'facility_hazard', 'Maintenance schedule was held by one engineer and had no deputy or reminder.', staff,
         'Service the air-conditioning unit and record the maintenance in the asset register', 'Add the unit to the shared maintenance calendar with reminders and a deputy')

    # 4 UNDER INVESTIGATION: water leakage
    t = mk(aud, 'Water leakage near hospital corridor',
           'Water is dripping from the ceiling panel near the radiology corridor and has formed a puddle on the floor.',
           'Facilities and Engineering', 'Radiology corridor', 3, 'water_leak', quantity_affected='3', rework_cost_per_unit='850',
           downtime_hours='4', downtime_cost_per_hour='1200')
    W.start_investigation(con, qo, t)

    # 5 SUBMITTED: damaged electrical socket
    mk(staff, 'Damaged electrical socket in non-clinical area',
       'The electrical socket cover in the staff pantry is cracked and exposes the wiring behind the plate.',
       'Administration', 'Staff pantry', 2, 'socket', quantity_affected='2', rework_cost_per_unit='600')

    # 6 SUBMITTED: waste signage
    mk(aud, 'Waste segregation signage missing',
       'Colour-coded waste bins in the ward utility room have no segregation signage, and mixed waste was seen in the yellow bin.',
       'Inpatient Ward', 'Ward 2 utility room', 2, 'waste_bins', quantity_affected='6', rework_cost_per_unit='250')

    # 7 MORE INFORMATION REQUIRED: cleaning checklist
    t = mk(staff, 'Cleaning checklist incomplete in common area',
           'The cleaning checklist for the main reception common area had blank entries for two consecutive shifts.',
           'Administration', 'Main reception', 4, 'checklist')
    W.request_info(con, qo, t, 'Which shifts and which supervisor was responsible for the sign-off?')

    # 8 REOPENED: biomedical documentation (ineffective verification)
    t = mk(aud, 'Biomedical equipment maintenance documentation incomplete',
           'The maintenance register for infusion pumps on the ward is missing the technician name and date for the last service visit.',
           'Inpatient Ward', 'Ward 4 equipment room', 20, 'records')
    plan(t, 'documentation', 'Service visit entries were completed by the vendor on separate paper and never transcribed.', staff,
         'Complete the missing register entries from the vendor service report', 'Require the technician to sign the register before leaving the ward')
    W.manager_decision(con, dm, t, 'approve', ''); finish_actions(t, staff)
    W.record_verification(con, qo, t, 'Ineffective', 'A follow-up audit found two further missing entries after the actions were completed.')
    con.close()
    print('Demo data loaded (synthetic). Logins (all share one password):')
    for u in users.values():
        print('  ', u['email'])
    print('Password:', password)


if __name__ == '__main__':
    main()
