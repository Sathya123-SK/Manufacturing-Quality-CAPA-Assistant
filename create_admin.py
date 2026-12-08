"""Create the first administrator account.   Usage:  python create_admin.py"""
import getpass

from app.main import UserError, create_user

name = input('Administrator name: ').strip() or 'System Administrator'
email = input('Administrator email: ').strip().lower()
password = getpass.getpass('Password (minimum 10 characters): ')
if password != getpass.getpass('Confirm password: '):
    raise SystemExit('Passwords do not match.')
try:
    print(f'Administrator created successfully: {create_user(name, email, password, "admin")}')
except UserError as exc:
    raise SystemExit(f'Could not create administrator: {exc.message}')
