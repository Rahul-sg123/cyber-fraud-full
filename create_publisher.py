"""Run locally as the database administrator. Never promote a demo identity."""
from getpass import getpass
from werkzeug.security import generate_password_hash
from ledger import initialize, connect, ROOT


if __name__=='__main__':
    path=ROOT/'cyberguard.db'
    initialize(path)
    email=input('New publisher email: ').strip().lower()
    name=input('Full name: ').strip()
    password=getpass('New password (16–200 characters): ')
    if (not name or not 0<len(email)<=100 or '@' not in email or email.endswith('.demo')
            or password!=password.strip() or not 16<=len(password)<=200 or password!=getpass('Repeat password: ')):
        raise SystemExit('Check name, email and password.')
    db=connect(path)
    with db:
        db.execute("insert into users values(?,?,'investigator',?)",(email,name,generate_password_hash(password)))
        db.execute('insert into publishers values(?)',(email,))
    db.close()
    print('Publisher created. Use the investigator sign-in form.')
