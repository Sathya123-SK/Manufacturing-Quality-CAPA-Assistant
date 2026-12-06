"""Create the first administrator account for the local CAPA application."""
import getpass
from app.main import create_user

name = input('Administrator name: ').strip() or 'System Administrator'
email = input('Administrator email: ').strip().lower()
password = getpass.getpass('Password (minimum 10 characters): ')
confirm = getpass.getpass('Confirm password: ')
if password != confirm:
    raise SystemExit('Passwords do not match.')
try:
    uid = create_user(name, email, password, 'admin')
    print(f'Administrator created successfully: {uid}')
except Exception as exc:
    print(f'Could not create administrator: {exc}')
    raise SystemExit(1)
