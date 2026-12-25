import argparse, os, sqlite3, getpass
from pathlib import Path
from datetime import datetime
from bank import init, tx, add_user, accrue_all, connect, balances, token, BankError, seed_demo, assert_lots
os.umask(0o077)
parser=argparse.ArgumentParser()
parser.add_argument("--data",default=os.environ.get("BANK_DATA",str(Path.home()/".local/share/bank-of-mom-and-dad")))
parser.add_argument("command",choices=["prepare","admin","accrue","backup","reconcile","demo"])
args=parser.parse_args()
root=Path(args.data)
if args.command=="demo" and (os.environ.get("BANK_DEV")!="1" or not root.resolve().name.endswith("-dev")):
    parser.error("Demo seeding requires BANK_DEV=1 and a separate data directory ending in -dev.")
root.mkdir(mode=0o700,parents=True,exist_ok=True); dbpath=root/"bank.sqlite3"
init(dbpath)
if args.command=="prepare":
    with tx(dbpath) as db:
        if not db.execute("SELECT 1 FROM users WHERE role='ADMIN'").fetchone():
            p=root/"bootstrap-token"
            if not p.exists():
                fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
                with os.fdopen(fd,"w") as f:f.write(token()+"\n")
    print("Data prepared. Bootstrap code is in the restricted data directory.")
elif args.command=="demo":
    with tx(dbpath) as db: seed_demo(db)
    print("Fictional demo ready. Complete parent setup, then choose Try the demo account.")
elif args.command=="admin":
    alias=input("Parent alias: ");name=input("Display name: ");p=getpass.getpass("New admin passphrase: ");p2=getpass.getpass("Confirm: ")
    if p!=p2:raise SystemExit("Passwords differ")
    with tx(dbpath) as db:add_user(db,None,alias,name,p,"ADMIN",False)
    print("Admin created")
elif args.command=="accrue":
    with tx(dbpath) as db:accrue_all(db)
elif args.command=="backup":
    folder=root/"backups";folder.mkdir(mode=0o700,exist_ok=True)
    p=folder/("bank-"+datetime.now().strftime("%Y%m%d-%H%M%S")+".sqlite3")
    source=connect(dbpath);dest=sqlite3.connect(p);source.backup(dest);dest.close();source.close();p.chmod(0o600)
    db=sqlite3.connect(p);assert db.execute("PRAGMA integrity_check").fetchone()[0]=="ok";db.close()
    for old in sorted(folder.glob("bank-*.sqlite3"),reverse=True)[14:]:old.unlink()
    print("Backup checked:",p.name)
elif args.command=="reconcile":
    with tx(dbpath) as db:
        bad=db.execute("SELECT event FROM legs GROUP BY event HAVING SUM(cents)!=0 OR COUNT(*)<2").fetchall()
        for a in db.execute("SELECT id FROM accounts WHERE kind='CHILD'").fetchall():
            if min(balances(db,a[0]).values())<0:bad.append(a)
            assert_lots(db,a[0])
        integrity=db.execute("PRAGMA integrity_check").fetchone()[0]
        if bad or integrity!="ok":raise SystemExit("Ledger integrity failed")
    print("Ledger integrity OK")
