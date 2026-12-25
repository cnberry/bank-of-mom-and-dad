import os, sqlite3, secrets, hashlib, json, csv, io, ipaddress, re
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime, timedelta, date, timezone
from zoneinfo import ZoneInfo
from decimal import Decimal, localcontext, ROUND_HALF_UP, ROUND_FLOOR
from functools import wraps
from flask import Flask, request, session, redirect, url_for, render_template, abort, g, flash, Response
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError
from html import escape

BUCKETS = ("RECEIVED", "DEPOSIT", "INTEREST", "MATCH")
LABEL = dict(RECEIVED="Received", DEPOSIT="Deposited", INTEREST="Interest", MATCH="Parent match")
TZ = ZoneInfo("America/Los_Angeles")
PH = PasswordHasher()
MAX = 10_000_000
SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, alias TEXT UNIQUE NOT NULL, name TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN('ADMIN','CHILD')), hash TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, transfer_enabled INTEGER NOT NULL DEFAULT 1, must_reset INTEGER NOT NULL DEFAULT 0, claimed INTEGER NOT NULL DEFAULT 1 CHECK(claimed IN(0,1)), demo INTEGER NOT NULL DEFAULT 0 CHECK(demo IN(0,1)));
CREATE TABLE IF NOT EXISTS accounts(id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, user_id INTEGER UNIQUE REFERENCES users(id), opened TEXT NOT NULL,demo INTEGER NOT NULL DEFAULT 0 CHECK(demo IN(0,1)));
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, kind TEXT NOT NULL, actor INTEGER REFERENCES users(id), effective TEXT NOT NULL, processed TEXT NOT NULL, memo TEXT NOT NULL, rate INTEGER, idem TEXT NOT NULL UNIQUE, request_hash TEXT NOT NULL, reversal_of INTEGER UNIQUE REFERENCES events(id));
CREATE TABLE IF NOT EXISTS legs(event INTEGER NOT NULL REFERENCES events(id), account INTEGER NOT NULL REFERENCES accounts(id), bucket TEXT NOT NULL, cents INTEGER NOT NULL CHECK(cents != 0));
CREATE INDEX IF NOT EXISTS legs_account ON legs(account,event);
CREATE TABLE IF NOT EXISTS match_lots(id INTEGER PRIMARY KEY, account INTEGER NOT NULL REFERENCES accounts(id), source_event INTEGER REFERENCES events(id), original_principal INTEGER NOT NULL CHECK(original_principal>=0), original_match INTEGER NOT NULL CHECK(original_match>=0), base_principal INTEGER NOT NULL CHECK(base_principal>=0), base_match INTEGER NOT NULL CHECK(base_match>=0));
CREATE TABLE IF NOT EXISTS lot_terms(lot INTEGER PRIMARY KEY REFERENCES match_lots(id), original_principal INTEGER NOT NULL CHECK(original_principal>0), original_match INTEGER NOT NULL CHECK(original_match>=0), legacy_extra INTEGER NOT NULL CHECK(legacy_extra>=0));
CREATE TRIGGER IF NOT EXISTS terms_no_edit BEFORE UPDATE ON lot_terms BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TRIGGER IF NOT EXISTS terms_no_delete BEFORE DELETE ON lot_terms BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TABLE IF NOT EXISTS lot_moves(event INTEGER NOT NULL REFERENCES events(id),lot INTEGER NOT NULL REFERENCES match_lots(id),principal INTEGER NOT NULL,matched INTEGER NOT NULL,PRIMARY KEY(event,lot));
CREATE TRIGGER IF NOT EXISTS lots_no_edit BEFORE UPDATE ON match_lots BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TRIGGER IF NOT EXISTS lots_no_delete BEFORE DELETE ON match_lots BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TRIGGER IF NOT EXISTS moves_no_edit BEFORE UPDATE ON lot_moves BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TRIGGER IF NOT EXISTS moves_no_delete BEFORE DELETE ON lot_moves BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TABLE IF NOT EXISTS accrual(account INTEGER REFERENCES accounts(id), day TEXT NOT NULL, balance INTEGER NOT NULL, rate INTEGER NOT NULL, delta TEXT NOT NULL, remainder TEXT NOT NULL, PRIMARY KEY(account,day));
CREATE TABLE IF NOT EXISTS monthly(account INTEGER REFERENCES accounts(id),month TEXT,event INTEGER REFERENCES events(id),PRIMARY KEY(account,month));
CREATE TABLE IF NOT EXISTS policies(kind TEXT NOT NULL, effective TEXT NOT NULL, rate INTEGER NOT NULL, actor INTEGER REFERENCES users(id), PRIMARY KEY(kind,effective));
CREATE TABLE IF NOT EXISTS auth_sessions(token_hash TEXT PRIMARY KEY, uid INTEGER REFERENCES users(id), expires TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS attempts(key TEXT NOT NULL, time TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS attempt_key ON attempts(key,time);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, time TEXT NOT NULL, actor INTEGER REFERENCES users(id), action TEXT NOT NULL, target TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS events_no_edit BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TRIGGER IF NOT EXISTS legs_no_edit BEFORE UPDATE ON legs BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TRIGGER IF NOT EXISTS legs_no_delete BEFORE DELETE ON legs BEGIN SELECT RAISE(ABORT,'immutable'); END;
"""

class BankError(Exception): pass
def now(): return datetime.now(timezone.utc)
def day(): return now().astimezone(TZ).date().isoformat()
def stamp(): return now().isoformat()
def money(c): return f"{'-' if c<0 else ''}${abs(c)//100:,}.{abs(c)%100:02d}"
def cents(value):
    if not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,2})?",value or ""): raise BankError("Enter a valid dollar amount (up to two decimal places).")
    n=int(Decimal(value)*100)
    if not 0<n<=MAX: raise BankError("Amount must be between $0.01 and $100,000.")
    return n
def rate_bps(value, cap=10000):
    if not re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,2})?", value or ""): raise BankError("Enter a percentage with up to two decimal places.")
    n=int(Decimal(value)*100)
    if not 0<=n<=cap: raise BankError("Rate out of range.")
    return n
def percent(b): return f"{Decimal(b)/100:.2f}%"
def sha(s): return hashlib.sha256(s.encode()).hexdigest()
def token(): return secrets.token_urlsafe(32)
def digest(obj): return sha(json.dumps(obj,sort_keys=True,separators=(",",":")))
def alias_norm(s):
    s=(s or "").strip().lower()
    if not re.fullmatch("[a-z0-9_-]{2,32}",s): raise BankError("Choose an alias of 2–32 letters, numbers, underscores or dashes.")
    return s
def valid_pw(p, role, dev=False):
    if dev:
        if not p: raise BankError("Enter a password.")
        return
    if not (14 if role=="ADMIN" else 8)<=len(p)<=256: raise BankError("Use a passphrase at least 14 characters for parents or 8 for children.")
def connect(path):
    db=sqlite3.connect(path,timeout=30,isolation_level=None)
    db.row_factory=sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA busy_timeout=30000")
    return db
@contextmanager
def tx(path):
    db=connect(path)
    try:
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    except BaseException:
        db.rollback(); raise
    finally: db.close()
def init(path):
    db=connect(path)
    db.execute("PRAGMA journal_mode=WAL"); db.executescript(SCHEMA); db.close()
    with tx(path) as db:
        if not any(col["name"]=="claimed" for col in db.execute("PRAGMA table_info(users)")):
            db.execute("ALTER TABLE users ADD COLUMN claimed INTEGER NOT NULL DEFAULT 1 CHECK(claimed IN(0,1))")
        for table in ("users","accounts"):
            if not any(col["name"]=="demo" for col in db.execute(f"PRAGMA table_info({table})")):
                db.execute(f"ALTER TABLE {table} ADD COLUMN demo INTEGER NOT NULL DEFAULT 0 CHECK(demo IN(0,1))")
        for kind in ("HOUSE","EXTERNAL","FUNDING"):
            if not db.execute("SELECT 1 FROM accounts WHERE kind=?",(kind,)).fetchone(): db.execute("INSERT INTO accounts(name,kind,opened) VALUES(?,?,?)",(kind.title(),kind,day()))
        db.execute("INSERT OR IGNORE INTO policies VALUES('APY','0000-01-01',500,NULL)")
        db.execute("INSERT OR IGNORE INTO policies VALUES('MATCH','0000-01-01',10000,NULL)")
        migrate_lots(db)
        migrate_lot_terms(db)
def policy(db,kind,at=None):
    return db.execute("SELECT rate FROM policies WHERE kind=? AND effective<=? ORDER BY effective DESC LIMIT 1",(kind,at or (day() if kind=="APY" else stamp()))).fetchone()[0]
def acct(db,uid):
    row=db.execute("SELECT a.*,u.active,u.transfer_enabled FROM accounts a JOIN users u ON a.user_id=u.id WHERE u.id=?",(uid,)).fetchone()
    if not row: raise BankError("Account not available.")
    return row
def counterpart(db,kind,demo=False): return db.execute("SELECT id FROM accounts WHERE kind=? AND demo=?",(kind,int(demo))).fetchone()[0]
def is_demo(db,aid):
    r=db.execute("SELECT demo FROM accounts WHERE id=?",(aid,)).fetchone()
    if not r:raise BankError("Account not available.")
    return bool(r[0])
def balances(db,aid,through=None):
    args=[aid]; q="SELECT bucket, SUM(cents) n FROM legs l JOIN events e ON e.id=l.event WHERE account=?"
    if through: q+=" AND e.effective<=?";args.append(through)
    q+=" GROUP BY bucket"
    b={k:0 for k in BUCKETS}
    b.update({r["bucket"]:r["n"] for r in db.execute(q,args)})
    return b
def balance(db,aid,through=None): return sum(balances(db,aid,through).values())
def spendable(db,aid):
    b=balances(db,aid)
    return sum(b[k] for k in ("RECEIVED","INTEREST","DEPOSIT"))

def rounded_match(p,original_p,original_m):
    if not original_p:return 0
    return (p*original_m*2+original_p)//(2*original_p)

def lots(db,aid):
    return db.execute("""SELECT l.*,l.base_principal+COALESCE(SUM(m.principal),0) p,
        l.base_match+COALESCE(SUM(m.matched),0) m,
        COALESCE(t.original_principal,l.original_principal) term_p,
        COALESCE(t.original_match,l.original_match) term_m,
        COALESCE(t.legacy_extra,0) legacy_extra FROM match_lots l
        LEFT JOIN lot_terms t ON t.lot=l.id
        LEFT JOIN lot_moves m ON m.lot=l.id WHERE l.account=? GROUP BY l.id ORDER BY l.id""",(aid,)).fetchall()

def lot_match(r,p):
    return rounded_match(p,r["term_p"],r["term_m"])+(r["legacy_extra"] if p else 0)

def assert_lots(db,aid):
    rows=lots(db,aid); b=balances(db,aid)
    if any(not 0<=r['p']<=r['original_principal'] or not 0<=r['m']<=r['original_match'] for r in rows):
        raise BankError("Deposit lot balance is inconsistent.")
    if any(r["original_principal"] and r["m"]!=lot_match(r,r["p"]) for r in rows):
        raise BankError("Deposit lot match is inconsistent; reverse a later receipt first.")
    if sum(r['p'] for r in rows)!=b['DEPOSIT'] or sum(r['m'] for r in rows)!=b['MATCH']:
        raise BankError("Deposit lots do not match the ledger.")

def migrate_lots(db):
    """Preserve immutable old events and current balances; reconstruct surviving FIFO principal."""
    if db.execute("SELECT 1 FROM settings WHERE key='conditional_match_v1'").fetchone():return
    for a in db.execute("SELECT id FROM accounts WHERE kind='CHILD' ORDER BY id").fetchall():
        aid=a['id']; b=balances(db,aid); pending=[]
        entries=db.execute("""SELECT e.id, COALESCE(SUM(CASE WHEN l.bucket='DEPOSIT' THEN l.cents ELSE 0 END),0) p,
            COALESCE(SUM(CASE WHEN l.bucket='MATCH' THEN l.cents ELSE 0 END),0) m
            FROM events e JOIN legs l ON l.event=e.id WHERE l.account=? GROUP BY e.id ORDER BY e.id""",(aid,)).fetchall()
        for row in entries:
            p,m=row['p'],row['m']
            if p>0:pending.append([row['id'],p,max(m,0),p])
            elif p<0:
                remain=-p
                for lot in pending:
                    take=min(lot[3],remain);lot[3]-=take;remain-=take
                if remain:raise BankError("Cannot migrate inconsistent deposit history.")
        live=[l for l in pending if l[3]]
        if sum(l[3] for l in live)!=b['DEPOSIT']:raise BankError("Cannot migrate deposit balance.")
        remaining=b['MATCH']
        allocations=[]
        for e,op,om,cp in live:
            cm=min(remaining,rounded_match(cp,op,om));remaining-=cm
            allocations.append([e,op,om,cp,cm])
        # Legacy spent principal could leave extra match. Preserve it, never rewrite history;
        # attach remaining bonus to the surviving oldest principal, or lock an orphan separately.
        if remaining and allocations:
            allocations[0][4]+=remaining;remaining=0
        for e,op,om,cp,cm in allocations:
            if cm!=rounded_match(cp,op,om):op,om=cp,cm
            db.execute("INSERT INTO match_lots(account,source_event,original_principal,original_match,base_principal,base_match) VALUES(?,?,?,?,?,?)",(aid,e,op,om,cp,cm))
        if remaining:
            db.execute("INSERT INTO match_lots(account,original_principal,original_match,base_principal,base_match) VALUES(?,0,?,0,?)",(aid,remaining,remaining))
        assert_lots(db,aid)
    db.execute("INSERT INTO settings VALUES('conditional_match_v1','1')")

def migrate_lot_terms(db):
    """Keep historical surplus locked separately until its original lot is exhausted.
    Original receipt rate, not the grandfathered excess, governs partial forfeiture.
    """
    if db.execute("SELECT 1 FROM settings WHERE key='conditional_match_terms_v2'").fetchone():return
    for a in db.execute("SELECT id FROM accounts WHERE kind='CHILD'").fetchall():
        for r in lots(db,a['id']):
            if not r['base_principal'] or not r['source_event'] or not r['p']:continue
            old=db.execute("""SELECT COALESCE(SUM(CASE WHEN bucket='DEPOSIT' THEN cents ELSE 0 END),0) p,
                COALESCE(SUM(CASE WHEN bucket='MATCH' THEN cents ELSE 0 END),0) m
                FROM legs WHERE event=? AND account=?""",(r['source_event'],a['id'])).fetchone()
            op,om=old['p'],max(old['m'],0)
            if op<r['p'] or op<=0:continue
            extra=r['m']-rounded_match(r['p'],op,om)
            if extra>0:
                db.execute("INSERT INTO lot_terms VALUES(?,?,?,?)",(r['id'],op,om,extra))
        assert_lots(db,a['id'])
    db.execute("INSERT INTO settings VALUES('conditional_match_terms_v2','1')")

def principal_plan(db,aid,n):
    remaining=n; forfeited=0; moves=[]
    for r in lots(db,aid):
        p,m=r['p'],r['m']; take=min(p,remaining)
        if take:
            # Cumulative rounding against the original award means split withdrawals
            # remove exactly the same cents as one withdrawal.
            revised=lot_match(r,p-take)
            lost=m-revised
            if lost<0:raise BankError("Deposit lot rates are inconsistent.")
            moves.append((r['id'],-take,-lost)); forfeited+=lost;remaining-=take
        if not remaining:break
    if remaining:raise BankError("Insufficient deposited funds.")
    return moves,forfeited

def spending_plan(db,aid,n):
    b=balances(db,aid); output=[]; remaining=n
    if n>spendable(db,aid):raise BankError("Insufficient spendable funds. Parent matching is savings-only.")
    for k in ("RECEIVED","INTEREST"):
        take=min(remaining,b[k]);remaining-=take
        if take:output.append((aid,k,-take))
    moves, lost=principal_plan(db,aid,remaining)
    if remaining:output.append((aid,"DEPOSIT",-remaining))
    if lost:
        output.extend([(aid,"MATCH",-lost),(counterpart(db,"FUNDING",is_demo(db,aid)),"CASH",lost)])
    return output,moves,lost

def adjustment_plan(db,aid,bucket,amount):
    if bucket=="MATCH":raise BankError("Conditional match can only change with deposited principal.")
    if balances(db,aid)[bucket]+amount<0:raise BankError("Insufficient bucket balance.")
    legs=[(aid,bucket,amount),(counterpart(db,"FUNDING",is_demo(db,aid)),"CASH",-amount)]
    moves=[]; lost=0
    if bucket=="DEPOSIT" and amount<0:
        moves,lost=principal_plan(db,aid,-amount)
        if lost:legs.extend([(aid,"MATCH",-lost),(counterpart(db,"FUNDING",is_demo(db,aid)),"CASH",lost)])
    return legs,moves,lost

def audit(db,actor,action,target):
    db.execute("INSERT INTO audit(time,actor,action,target) VALUES(?,?,?,?)",(stamp(),actor,action,str(target)))
def existing(db,idem,req):
    r=db.execute("SELECT id,request_hash FROM events WHERE idem=?",(idem,)).fetchone()
    if r and r["request_hash"]!=req: raise BankError("This request ID was already used for a different operation.")
    return r["id"] if r else None
def post(db,kind,actor,legs,idem,req,memo="",rate=None,effective=None,reversal=None,movements=None):
    db.execute("SAVEPOINT ledger_post")
    try:
        result=_post(db,kind,actor,legs,idem,req,memo,rate,effective,reversal,movements)
        db.execute("RELEASE ledger_post")
        return result
    except BaseException:
        db.execute("ROLLBACK TO ledger_post")
        db.execute("RELEASE ledger_post")
        raise

def _post(db,kind,actor,legs,idem,req,memo="",rate=None,effective=None,reversal=None,movements=None):
    old=existing(db,idem,req)
    if old: return old
    combined={}
    for a,b,n in legs: combined[a,b]=combined.get((a,b),0)+n
    combined={k:n for k,n in combined.items() if n}
    if len(combined)<2 or sum(combined.values())!=0: raise BankError("Unbalanced entry.")
    if len({is_demo(db,a) for a,b in combined})!=1:raise BankError("Demo money cannot enter or leave the family ledger.")
    for (a,b),n in combined.items():
        k=db.execute("SELECT kind FROM accounts WHERE id=?",(a,)).fetchone()
        if not k: raise BankError("Missing account.")
        if k[0]=="CHILD" and (b not in BUCKETS or balances(db,a)[b]+n<0): raise BankError("Insufficient available funds.")
    cur=db.execute("INSERT INTO events(kind,actor,effective,processed,memo,rate,idem,request_hash,reversal_of) VALUES(?,?,?,?,?,?,?,?,?)",(kind,actor,effective or day(),stamp(),memo[:120],rate,idem,req,reversal))
    eid=cur.lastrowid
    db.executemany("INSERT INTO legs VALUES(?,?,?,?)",[(eid,a,b,n) for (a,b),n in combined.items()])
    moves=list(movements or [])
    affected={a for a,b in combined if db.execute("SELECT kind FROM accounts WHERE id=?",(a,)).fetchone()[0]=="CHILD"}
    if reversal is None:
        for aid in affected:
            principal=combined.get((aid,"DEPOSIT"),0); matched=combined.get((aid,"MATCH"),0)
            if principal>0:
                if matched<0:raise BankError("Invalid deposit lot.")
                lot=db.execute("INSERT INTO match_lots(account,source_event,original_principal,original_match,base_principal,base_match) VALUES(?,?,?,?,0,0)",(aid,eid,principal,matched)).lastrowid
                moves.append((lot,principal,matched))
    if moves:db.executemany("INSERT INTO lot_moves(event,lot,principal,matched) VALUES(?,?,?,?)",[(eid,*m) for m in moves])
    for aid in affected: assert_lots(db,aid)
    audit(db,actor,kind,eid)
    return eid
def split(db,aid,n):
    return spending_plan(db,aid,n)[0]
def accrue(db,aid,today=None):
    today=date.fromisoformat(today or day())
    opened=date.fromisoformat(db.execute("SELECT opened FROM accounts WHERE id=?",(aid,)).fetchone()[0])
    last=db.execute("SELECT day,remainder FROM accrual WHERE account=? ORDER BY day DESC LIMIT 1",(aid,)).fetchone()
    d=date.fromisoformat(last["day"])+timedelta(days=1) if last else opened
    pending=Decimal(last["remainder"]) if last else Decimal(0)
    with localcontext() as ctx:
        ctx.prec=40
        while d<today:
            ds=d.isoformat(); bal=balance(db,aid,ds); r=policy(db,"APY",ds)
            daily=(Decimal(1)+Decimal(r)/10000)**(Decimal(1)/365)-1
            delta=(Decimal(bal)+pending)*daily; pending+=delta
            nxt=d+timedelta(days=1)
            if nxt.month!=d.month:
                n=int(pending.to_integral_value(rounding=ROUND_FLOOR))
                if n:
                    key=f"interest:{aid}:{ds[:7]}"
                    eid=post(db,"INTEREST",None,[(aid,"INTEREST",n),(counterpart(db,"FUNDING",is_demo(db,aid)),"CASH",-n)],key,sha(key),effective=ds)
                    db.execute("INSERT INTO monthly VALUES(?,?,?)",(aid,ds[:7],eid)); pending-=n
                else: db.execute("INSERT INTO monthly VALUES(?,?,NULL)",(aid,ds[:7]))
            db.execute("INSERT INTO accrual VALUES(?,?,?,?,?,?)",(aid,ds,bal,r,str(delta),str(pending)))
            d=nxt
    return pending
def accrue_all(db):
    for a in db.execute("SELECT id FROM accounts WHERE kind='CHILD'").fetchall(): accrue(db,a[0])
def deposit(db,actor,aid,n,eligible,idem,match_expected=None,memo=""):
    req=digest(["deposit",aid,n,eligible,memo,match_expected]); old=existing(db,idem,req)
    if old:return old
    accrue(db,aid)
    r=policy(db,"MATCH") if eligible else 0
    m=int((Decimal(n)*r/10000).quantize(Decimal(1),rounding=ROUND_HALF_UP))
    if match_expected is not None and m!=match_expected: raise BankError("Match changed. Preview the deposit again.")
    return post(db,"DEPOSIT" if eligible else "OPENING",actor,[(aid,"DEPOSIT",n),(counterpart(db,"EXTERNAL",is_demo(db,aid)),"CASH",-n),(aid,"MATCH",m),(counterpart(db,"FUNDING",is_demo(db,aid)),"CASH",-m)],idem,req,memo,r)
def transfer(db,actor,aid,dest,n,idem,memo="",kind="TRANSFER",forfeit_expected=None):
    req=digest([kind,aid,dest,n,memo]); old=existing(db,idem,req)
    if old:return old
    if dest==aid: raise BankError("Choose another recipient.")
    if is_demo(db,aid)!=is_demo(db,dest):raise BankError("Recipient unavailable.")
    source=db.execute("SELECT u.active,u.transfer_enabled FROM accounts a JOIN users u ON a.user_id=u.id WHERE a.id=?",(aid,)).fetchone()
    r=db.execute("SELECT a.kind,u.active FROM accounts a LEFT JOIN users u ON a.user_id=u.id WHERE a.id=?",(dest,)).fetchone()
    if not source or not source["active"] or (kind!="WITHDRAWAL" and not source["transfer_enabled"]): raise BankError("Transfers are disabled.")
    if not r or (r["kind"]=="CHILD" and not r["active"]) or r["kind"] not in (("EXTERNAL",) if kind=="WITHDRAWAL" else ("CHILD","HOUSE")): raise BankError("Recipient unavailable.")
    accrue(db,aid)
    if r["kind"]=="CHILD": accrue(db,dest)
    legs,moves,lost=spending_plan(db,aid,n)
    if forfeit_expected is not None and lost!=forfeit_expected:raise BankError("Match removal changed. Please review the transfer again.")
    return post(db,kind,actor,legs+[(dest,"RECEIVED" if r["kind"]=="CHILD" else "CASH",n)],idem,req,memo,movements=moves)
def reverse(db,actor,eid,idem,memo):
    if not memo.strip():raise BankError("A correction reason is required.")
    req=digest(["reverse",eid,memo]);old=existing(db,idem,req)
    if old:return old
    original=db.execute("SELECT kind FROM events WHERE id=?",(eid,)).fetchone()
    if not original or original[0]=="REVERSAL" or db.execute("SELECT 1 FROM events WHERE reversal_of=?",(eid,)).fetchone():raise BankError("Event cannot be reversed.")
    accrue_all(db)
    legs=[(r["account"],r["bucket"],-r["cents"]) for r in db.execute("SELECT * FROM legs WHERE event=?",(eid,))]
    moves=[(r['lot'],-r['principal'],-r['matched']) for r in db.execute("SELECT * FROM lot_moves WHERE event=?",(eid,))]
    if not moves and any(b in ("DEPOSIT","MATCH") for a,b,n in legs):
        # A pre-upgrade receipt can be reversed only if original surviving lot is intact.
        if original[0] not in ("DEPOSIT","OPENING"):raise BankError("Legacy principal transaction requires a documented correction.")
        for aid,b,n in legs:
            if b=="DEPOSIT" and n<0:
                candidates=[r for r in lots(db,aid) if r['source_event']==eid]
                match=-sum(v for a,k,v in legs if a==aid and k=="MATCH")
                if len(candidates)!=1 or candidates[0]['p']!=-n or candidates[0]['m']!=match:
                    raise BankError("Original deposit lot is no longer intact.")
                moves.append((candidates[0]['id'],n,-match))
    return post(db,"REVERSAL",actor,legs,idem,req,memo,reversal=eid,movements=moves)
def add_user(db,actor,alias,name,pw,role="CHILD",reset=True,dev=False,claimed=True,demo=False):
    alias=alias_norm(alias); name=name.strip()
    if not name or len(name)>40: raise BankError("Enter a display name.")
    if demo and (not dev or role!="CHILD"):raise BankError("Demo accounts are development-only.")
    if not claimed and (not dev or role!="CHILD"): raise BankError("Unclaimed accounts are development-only.")
    valid_pw(pw,role,dev)
    if db.execute("SELECT 1 FROM users WHERE alias=?",(alias,)).fetchone(): raise BankError("Alias is already taken.")
    uid=db.execute("INSERT INTO users(alias,name,role,hash,must_reset,claimed,demo) VALUES(?,?,?,?,?,?,?)",(alias,name,role,PH.hash(pw),int(reset),int(claimed),int(demo))).lastrowid
    if role=="CHILD": db.execute("INSERT INTO accounts(name,kind,user_id,opened,demo) VALUES(?,'CHILD',?,?,?)",(name,uid,day(),int(demo)))
    audit(db,actor,"CREATE_USER",uid)
    return uid
def summary(db,aid):
    pending=accrue(db,aid); b=balances(db,aid)
    totals={}
    for bucket,kind in [("DEPOSIT","DEPOSIT"),("INTEREST","INTEREST"),("MATCH","DEPOSIT")]:
        totals[bucket]=db.execute("""SELECT COALESCE(SUM(l.cents),0) FROM legs l JOIN events e ON l.event=e.id LEFT JOIN events orig ON e.reversal_of=orig.id WHERE l.account=? AND l.bucket=? AND (e.kind=? OR (e.kind='REVERSAL' AND orig.kind=?))""",(aid,bucket,kind,kind)).fetchone()[0]
    return dict(b=b,available=sum(b.values())-b["MATCH"],savings=sum(b.values()),pending=int(pending),totals=totals)
def history(db,aid=None):
    q="""SELECT e.id,e.kind,e.effective,e.processed,e.memo,e.rate,e.reversal_of,a.name, l.bucket,l.cents FROM events e JOIN legs l ON e.id=l.event JOIN accounts a ON a.id=l.account"""
    where=" WHERE l.account=?" if aid is not None else " WHERE a.demo=0"
    return db.execute(q+where+" ORDER BY e.id DESC,l.rowid",(aid,) if aid is not None else ()).fetchall()

def seed_demo(db):
    """Create separate fictional accounts and history once; never alter family balances."""
    if db.execute("SELECT 1 FROM users WHERE alias='demo'").fetchone():
        if not db.execute("SELECT 1 FROM users WHERE alias='demo' AND demo=1").fetchone():raise BankError("Demo alias conflicts with an existing account.")
        return
    for kind,label in (("HOUSE","Demo House"),("EXTERNAL","Demo Cash"),("FUNDING","Demo Parent Funding")):
        if not db.execute("SELECT 1 FROM accounts WHERE kind=? AND demo=1",(kind,)).fetchone():db.execute("INSERT INTO accounts(name,kind,opened,demo) VALUES(?,?,?,1)",(label,kind,day()))
    uid=add_user(db,None,"demo","Demo account","demo",reset=False,dev=True,demo=True)
    peer=add_user(db,None,"demo-friend","Demo friend",token(),reset=False,dev=True,demo=True)
    a=acct(db,uid)["id"]; b=acct(db,peer)["id"]
    post(db,"DEPOSIT",uid,[(a,"DEPOSIT",2000),(a,"MATCH",2000),(counterpart(db,"EXTERNAL",True),"CASH",-2000),(counterpart(db,"FUNDING",True),"CASH",-2000)],"demo-seed-deposit",sha("demo-seed-deposit"),"Example deposit and 100% match",10000)
    post(db,"INTEREST",uid,[(a,"INTEREST",5),(counterpart(db,"FUNDING",True),"CASH",-5)],"demo-seed-interest",sha("demo-seed-interest"),"Example interest credit")
    transfer(db,uid,a,b,300,"demo-seed-transfer","Example sibling payment")

def create_app(data=None,network=None,testing=False,dev=False):
    app=Flask(__name__)
    data=Path(data or os.environ["BANK_DATA"]); data.mkdir(mode=0o700,parents=True,exist_ok=True)
    dbpath=data/"bank.sqlite3"; init(dbpath)
    secret=data/"session-secret"
    if not secret.exists():
        try:
            fd=os.open(secret,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            with os.fdopen(fd,"w") as f:f.write(token())
        except FileExistsError:pass
    app.secret_key=secret.read_text()
    app.config.update(TESTING=testing,BANK_DEV=dev,SESSION_COOKIE_SECURE=not dev,SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE="Strict",MAX_CONTENT_LENGTH=16384)
    net=ipaddress.ip_network(network or os.environ.get("BANK_NETWORK","127.0.0.0/8"))
    app.jinja_env.filters["money"]=money; app.jinja_env.filters["percent"]=percent
    @app.before_request
    def auth():
        if not testing:
            try:
                if ipaddress.ip_address(request.remote_addr) not in net:abort(403)
            except ValueError:abort(403)
            allowed=os.environ.get("BANK_HOSTS","localhost,127.0.0.1").split(",")
            if request.host.split(":")[0] not in allowed:abort(403)
        g.user=None
        if "csrf" not in session:session["csrf"]=token()
        if request.method=="POST" and not secrets.compare_digest(str(request.form.get("csrf","")),session["csrf"]):abort(403)
        sid=session.get("sid")
        if sid:
            with tx(dbpath) as db:
                g.user=db.execute("SELECT u.* FROM auth_sessions s JOIN users u ON u.id=s.uid WHERE s.token_hash=? AND s.expires>? AND u.active=1",(sha(sid),stamp())).fetchone()
        if g.user and g.user["demo"] and not dev: g.user=None
        if g.user and g.user["must_reset"] and request.endpoint not in ("password","logout","static","health"):return redirect(url_for("password"))
    @app.after_request
    def headers(resp):
        resp.headers.update({"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY","Referrer-Policy":"no-referrer","Content-Security-Policy":"default-src 'self'; style-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"})
        return resp
    def require(role=None):
        def decorator(f):
            @wraps(f)
            def wrapped(*a,**kw):
                if not g.user:return redirect(url_for("login"))
                if role and g.user["role"]!=role:abort(403)
                return f(*a,**kw)
            return wrapped
        return decorator
    def page(name,**kw):return render_template(name+".html",csrf=session["csrf"],idem=token(),labels=LABEL,dev=dev,**kw)
    @app.errorhandler(BankError)
    def bad(e):return page("error",message=str(e)),422
    @app.get("/health")
    def health():return {"status":"ok"}
    @app.route("/setup",methods=["GET","POST"])
    def setup():
        with tx(dbpath) as db:
            if db.execute("SELECT 1 FROM users WHERE role='ADMIN'").fetchone():abort(404)
            p=data/"bootstrap-token"
            if request.method=="POST":
                if not dev and (not p.exists() or not secrets.compare_digest(request.form.get("code",""),p.read_text().strip())):abort(403)
                a=add_user(db,None,request.form["alias"],request.form["name"],request.form["password"],"ADMIN",False,dev=dev)
                db.execute("INSERT OR REPLACE INTO policies VALUES('APY','0000-01-01',?,?)",(rate_bps(request.form["apy"]),a))
                db.execute("INSERT OR REPLACE INTO policies VALUES('MATCH','0000-01-01',?,?)",(rate_bps(request.form["match"]),a))
                return redirect(url_for("login"))
        return page("setup")
    @app.route("/login",methods=["GET","POST"])
    def login():
        if request.method=="POST":
            alias=request.form.get("alias","").strip().lower(); pw=request.form.get("password","")
            with tx(dbpath) as db:
                cutoff=(now()-timedelta(minutes=15)).isoformat()
                db.execute("DELETE FROM attempts WHERE time<?",(cutoff,))
                keys=["ip:"+request.remote_addr,"alias:"+alias[:32]]
                counts=[db.execute("SELECT COUNT(*) FROM attempts WHERE key=?",(k,)).fetchone()[0] for k in keys]
                if max(counts)>=5:return page("login",error="Try again in 15 minutes."),429
                u=db.execute("SELECT * FROM users WHERE alias=? AND active=1 AND claimed=1",(alias,)).fetchone()
                ok=False
                try:
                    if u and (dev or not u["demo"]) and (dev or len(pw)<=256):ok=PH.verify(u["hash"],pw)
                except VerificationError:pass
                if not ok:
                    db.executemany("INSERT INTO attempts VALUES(?,?)",[(k,stamp()) for k in keys])
                    return page("login",error="Incorrect alias or password."),401
                db.execute("DELETE FROM attempts WHERE key=?",(keys[1],))
                sid=token(); db.execute("INSERT INTO auth_sessions VALUES(?,?,?)",(sha(sid),u["id"],(now()+timedelta(hours=12)).isoformat()))
                session.clear();session.update(sid=sid,csrf=token())
            return redirect(url_for("home"))
        with tx(dbpath) as db: unconfigured=not db.execute("SELECT 1 FROM users WHERE role='ADMIN'").fetchone()
        return page("login",unconfigured=unconfigured)
    @app.post("/demo")
    def demo_login():
        if not dev:abort(404)
        if g.user:return redirect(url_for("home"))
        with tx(dbpath) as db:
            u=db.execute("SELECT id FROM users WHERE alias='demo' AND demo=1 AND role='CHILD' AND active=1").fetchone()
            if not u:raise BankError("Demo account not available.")
            sid=token();db.execute("INSERT INTO auth_sessions VALUES(?,?,?)",(sha(sid),u["id"],(now()+timedelta(hours=12)).isoformat()))
        session.clear();session.update(sid=sid,csrf=token())
        return redirect(url_for("child"))
    @app.route("/claim",methods=["GET","POST"])
    def claim():
        if not dev: abort(404)
        if g.user: return redirect(url_for("home"))
        with tx(dbpath) as db:
            if not db.execute("SELECT 1 FROM users WHERE role='ADMIN'").fetchone():abort(404)
            if request.method=="POST":
                alias=alias_norm(request.form.get("alias",""))
                password=request.form.get("password","")
                valid_pw(password,"CHILD",True)
                if password!=request.form.get("confirm_password",""):raise BankError("Passwords must match.")
                u=db.execute("SELECT id FROM users WHERE alias=? AND role='CHILD' AND active=1 AND claimed=0 AND demo=0",(alias,)).fetchone()
                if not u:raise BankError("That account is unavailable or already has a password. Sign in or ask a parent.")
                updated=db.execute("UPDATE users SET hash=?,claimed=1,must_reset=0 WHERE id=? AND claimed=0 AND active=1",(PH.hash(password),u["id"]))
                if updated.rowcount!=1:raise BankError("That account has already been claimed.")
                audit(db,u["id"],"CLAIM_ACCOUNT",u["id"])
                flash("Password saved. Sign in with your new password.")
                return redirect(url_for("login"))
            names=db.execute("SELECT alias,name FROM users WHERE role='CHILD' AND active=1 AND claimed=0 AND demo=0 ORDER BY name").fetchall()
        return page("claim",names=names)
    @app.post("/logout")
    def logout():
        if session.get("sid"):
            with tx(dbpath) as db:db.execute("DELETE FROM auth_sessions WHERE token_hash=?",(sha(session["sid"]),))
        session.clear(); return redirect(url_for("login"))
    @app.route("/password",methods=["GET","POST"])
    @require()
    def password():
        if request.method=="POST":
            p=request.form["password"];valid_pw(p,g.user["role"],dev)
            with tx(dbpath) as db:
                try: ok=PH.verify(g.user["hash"],request.form["old"])
                except VerificationError: ok=False
                if not ok: raise BankError("Incorrect current password.")
                db.execute("UPDATE users SET hash=?,must_reset=0 WHERE id=?",(PH.hash(p),g.user["id"]))
                db.execute("DELETE FROM auth_sessions WHERE uid=?",(g.user["id"],))
                audit(db,g.user["id"],"PASSWORD_CHANGE",g.user["id"])
            session.clear();return redirect(url_for("login"))
        return page("password")
    @app.get("/")
    @require()
    def home():return redirect(url_for("admin" if g.user["role"]=="ADMIN" else "child"))
    def people(db,demo=False):return db.execute("SELECT a.id,a.name,u.id uid,u.alias,u.active,u.transfer_enabled,u.claimed FROM accounts a JOIN users u ON a.user_id=u.id WHERE a.demo=? ORDER BY a.id",(int(demo),)).fetchall()
    def recipients(db,aid=None):
        demo=is_demo(db,aid) if aid is not None else False
        return [(a["id"],a["name"]) for a in people(db,demo) if a["active"] and a["id"]!=aid]+[(counterpart(db,"HOUSE",demo),"Demo House" if demo else "The House")]
    @app.get("/app")
    @require("CHILD")
    def child():
        with tx(dbpath) as db:
            a=acct(db,g.user["id"])
            return page("child",a=a,s=summary(db,a["id"]),apy=policy(db,"APY"),match=policy(db,"MATCH"),recipients=recipients(db,a["id"]),rows=history(db,a["id"]))
    @app.get("/admin")
    @require("ADMIN")
    def admin():
        with tx(dbpath) as db:
            ps=people(db); children=[(a,summary(db,a["id"])) for a in ps]
            return page("admin",children=children,total=sum(s["savings"] for a,s in children),house=balance(db,counterpart(db,"HOUSE")),apy=policy(db,"APY"),match=policy(db,"MATCH"),scheduled=db.execute("SELECT effective,rate FROM policies WHERE kind='APY' AND effective>? ORDER BY effective",(day(),)).fetchall(),recipients=recipients(db),rows=history(db))
    def number(key):
        try:return int(request.form[key])
        except (KeyError,ValueError):raise BankError("Invalid account or operation.")
    def child_id(db,aid):
        if not db.execute("SELECT 1 FROM accounts WHERE id=? AND kind='CHILD' AND demo=0",(aid,)).fetchone():raise BankError("Invalid child account.")
        return aid
    @app.post("/preview")
    @require()
    def preview():
        kind=request.form.get("kind"); actor=g.user["id"]; is_admin=g.user["role"]=="ADMIN"
        if not is_admin and kind!="TRANSFER":abort(403)
        with tx(dbpath) as db:
            aid=child_id(db,number("account")) if is_admin else acct(db,actor)["id"]
            n=cents(request.form.get("amount"));memo=request.form.get("memo","")[:120]; idem=request.form.get("idem","")
            if not re.fullmatch(r"[A-Za-z0-9_-]{40,64}",idem):raise BankError("Invalid operation ID.")
            info={"kind":kind,"account":aid,"amount":str(Decimal(n)/100),"memo":memo,"idem":idem}
            name=db.execute("SELECT name FROM accounts WHERE id=?",(aid,)).fetchone()[0]
            s=summary(db,aid); before=s["available"]
            if kind in ("DEPOSIT","OPENING"):
                m=int((Decimal(n)*policy(db,"MATCH")/10000).quantize(Decimal(1),rounding=ROUND_HALF_UP)) if kind=="DEPOSIT" else 0
                info["expected"]=m; after=before+n
                detail=f"Deposit to {name}: {money(n)}, conditional parent match {money(m)}."
                savings_after=s["savings"]+n+m; forfeited=0
            elif kind in ("TRANSFER","WITHDRAWAL"):
                dest=counterpart(db,"EXTERNAL") if kind=="WITHDRAWAL" else number("dest")
                if dest==aid or (kind=="TRANSFER" and dest not in [r[0] for r in recipients(db,aid)]):raise BankError("Recipient unavailable.")
                _,_,forfeited=spending_plan(db,aid,n); info["dest"]=dest; info["forfeit"]=forfeited; after=before-n
                savings_after=s["savings"]-n-forfeited
                target=db.execute("SELECT name FROM accounts WHERE id=?",(dest,)).fetchone()[0]
                detail=f"{name} sends {money(n)} to {target}."
            elif kind=="ADJUSTMENT":
                bucket=request.form.get("bucket");sign=number("sign")
                if bucket not in BUCKETS or sign not in (-1,1) or not memo.strip():raise BankError("A reason and valid bucket are required.")
                _,_,forfeited=adjustment_plan(db,aid,bucket,n*sign)
                info.update(bucket=bucket,sign=sign,forfeit=forfeited);after=before+sign*n
                savings_after=s["savings"]+sign*n-forfeited
                detail=f"Non-matchable adjustment to {name} {LABEL[bucket]}: {money(n*sign)}."
            else:raise BankError("Unknown operation.")
        # signed, session-specific preview; confirmed data cannot be modified by browser.
        session["preview"]=info
        return page("preview",detail=detail,before=before,after=after,savings_before=s["savings"],savings_after=savings_after,forfeited=forfeited,preview_id=idem)
    @app.post("/confirm")
    @require()
    def confirm():
        info=session.get("preview")
        if not info or request.form.get("preview_id")!=info["idem"]:raise BankError("Preview an operation first.")
        kind=info["kind"];actor=g.user["id"];idem=f"{actor}:{info['idem']}";aid=info["account"];n=cents(info["amount"]);memo=info["memo"]
        if g.user["role"]!="ADMIN" and kind!="TRANSFER":abort(403)
        with tx(dbpath) as db:
            if g.user["role"]=="CHILD" and acct(db,actor)["id"]!=aid:abort(403)
            if kind in ("DEPOSIT","OPENING"):eid=deposit(db,actor,aid,n,kind=="DEPOSIT",idem,info["expected"],memo)
            elif kind in ("TRANSFER","WITHDRAWAL"):
                if "forfeit" not in info:raise BankError("Please review this transfer again under the updated bank rules.")
                eid=transfer(db,actor,aid,info["dest"],n,idem,memo,kind,info.get("forfeit"))
            elif kind=="ADJUSTMENT":
                accrue(db,aid);amount=n*info["sign"];req=digest(info)
                old=existing(db,idem,req)
                if old:eid=old
                else:
                    legs,moves,lost=adjustment_plan(db,aid,info["bucket"],amount)
                    if lost!=info.get("forfeit",0):raise BankError("Match removal changed. Please review again.")
                    eid=post(db,kind,actor,legs,idem,req,memo,movements=moves)
            else:abort(400)
        with tx(dbpath) as db:
            lost=-db.execute("SELECT COALESCE(SUM(cents),0) FROM legs WHERE event=? AND account=? AND bucket='MATCH' AND cents<0",(eid,aid)).fetchone()[0]
        flash(f"Transaction recorded. Receipt #{eid}."+ (f" Conditional match removed: {money(lost)}." if lost else ""))
        return redirect(url_for("home"))
    @app.post("/admin/users")
    @require("ADMIN")
    def users():
        with tx(dbpath) as db:
            add_user(db,g.user["id"],request.form["alias"],request.form["name"],request.form["password"],dev=dev)
        flash("Child account created.");return redirect(url_for("admin"))
    @app.post("/admin/users/update")
    @require("ADMIN")
    def user_update():
        uid=number("uid"); action=request.form["action"]
        with tx(dbpath) as db:
            u=db.execute("SELECT * FROM users WHERE id=? AND role='CHILD' AND demo=0",(uid,)).fetchone()
            if not u:raise BankError("Invalid child.")
            if action=="reset":
                p=request.form["password"];valid_pw(p,"CHILD",dev);db.execute("UPDATE users SET hash=?,must_reset=1,claimed=1 WHERE id=?",(PH.hash(p),uid))
            elif action=="toggle":db.execute("UPDATE users SET active=1-active WHERE id=?",(uid,))
            elif action=="transfers":db.execute("UPDATE users SET transfer_enabled=1-transfer_enabled WHERE id=?",(uid,))
            else:raise BankError("Invalid action.")
            if action!="transfers":db.execute("DELETE FROM auth_sessions WHERE uid=?",(uid,))
            audit(db,g.user["id"],action,uid)
        flash("Account updated.");return redirect(url_for("admin"))
    @app.post("/admin/policies")
    @require("ADMIN")
    def policies():
        a=rate_bps(request.form["apy"]);m=rate_bps(request.form["match"]);actor=g.user["id"]
        with tx(dbpath) as db:
            accrue_all(db)
            db.execute("INSERT OR REPLACE INTO policies VALUES('APY',?,?,?)",((date.fromisoformat(day())+timedelta(days=1)).isoformat(),a,actor))
            db.execute("INSERT INTO policies VALUES('MATCH',?,?,?)",(stamp(),m,actor))
            audit(db,actor,"POLICIES","rates")
        flash("Match updated; APY takes effect tomorrow.");return redirect(url_for("admin"))
    @app.post("/admin/reversal")
    @require("ADMIN")
    def reversal():
        with tx(dbpath) as db:
            e=number("event");memo=request.form["memo"][:120]
            if request.form.get("confirm")!="yes":raise BankError("Confirm the reversal.")
            if db.execute("SELECT 1 FROM legs l JOIN accounts a ON l.account=a.id WHERE l.event=? AND a.demo=1",(e,)).fetchone():raise BankError("Demo entries are separate from the family ledger.")
            eid=reverse(db,g.user["id"],e,f"{g.user['id']}:{request.form['idem']}",memo)
        flash(f"Reversal recorded. Receipt #{eid}.");return redirect(url_for("admin"))
    @app.get("/admin/export")
    @require("ADMIN")
    def export():
        with tx(dbpath) as db:
            accrue_all(db); rows=history(db)
            out=io.StringIO();w=csv.writer(out);w.writerow(rows[0].keys() if rows else ["id","kind","effective","processed","memo","rate","reversal_of","name","bucket","cents"])
            for r in rows:w.writerow(["'"+x if isinstance(x,str) and x.startswith(("=","+","-","@","\t","\r")) else x for x in r])
        return Response(out.getvalue(),mimetype="text/csv",headers={"Content-Disposition":"attachment; filename=ledger.csv"})
    @app.get("/admin/reconcile")
    @require("ADMIN")
    def reconcile():
        with tx(dbpath) as db:
            accrue_all(db)
            broken=db.execute("SELECT e.id FROM events e LEFT JOIN legs l ON e.id=l.event GROUP BY e.id HAVING COALESCE(SUM(l.cents),1)!=0 OR COUNT(l.event)<2").fetchall()
            bad=[]
            for a in people(db):
                try:assert_lots(db,a["id"])
                except BankError:bad.append(a["name"]);continue
                if min(balances(db,a["id"]).values())<0:bad.append(a["name"])
            return page("reconcile",broken=broken,bad=bad)
    return app
