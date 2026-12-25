import tempfile, unittest, concurrent.futures, re
from pathlib import Path
from datetime import date,timedelta
from decimal import Decimal
import bank
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.path=self.root/"bank.sqlite3";self.app=bank.create_app(self.root,testing=True)
        with bank.tx(self.path) as db:
            self.admin=bank.add_user(db,None,"parent","Parent","fictional-password-123","ADMIN",False)
            self.a=bank.add_user(db,self.admin,"kid-a","Kid A","fictional-a","CHILD",False)
            self.b=bank.add_user(db,self.admin,"kid-b","Kid B","fictional-b","CHILD",False)
            self.aa=bank.acct(db,self.a)["id"];self.bb=bank.acct(db,self.b)["id"]
    def tearDown(self):self.tmp.cleanup()
    def test_ledger_and_reversal(self):
        with bank.tx(self.path) as db:
            e=bank.deposit(db,self.admin,self.aa,2000,True,"1",2000)
            self.assertEqual(e,bank.deposit(db,self.admin,self.aa,2000,True,"1",2000))
            self.assertEqual(bank.balance(db,self.aa),4000)
            bank.transfer(db,self.a,self.aa,self.bb,750,"2")
            bank.transfer(db,self.b,self.bb,bank.counterpart(db,"HOUSE"),200,"3")
            self.assertEqual(bank.balance(db,self.aa),2500);self.assertEqual(bank.balance(db,self.bb),550)
            self.assertEqual(bank.summary(db,self.aa)["totals"]["MATCH"],2000)
            with self.assertRaises(bank.BankError):bank.reverse(db,self.admin,e,"4","spent")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM (SELECT event FROM legs GROUP BY event HAVING SUM(cents)!=0)").fetchone()[0],0)
    def test_adjust_and_reverse(self):
        with bank.tx(self.path) as db:
            e=bank.deposit(db,self.admin,self.aa,2000,True,"1")
            bank.reverse(db,self.admin,e,"2","mistake")
            self.assertEqual(bank.balance(db,self.aa),0)
            with self.assertRaises(bank.BankError):bank.reverse(db,self.admin,e,"3","again")
    def test_concurrency(self):
        with bank.tx(self.path) as db:bank.deposit(db,self.admin,self.aa,2000,True,"1")
        def send(i):
            try:
                with bank.tx(self.path) as db:bank.transfer(db,self.a,self.aa,self.bb,1500,str(i))
                return True
            except bank.BankError:return False
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:self.assertEqual(sum(ex.map(send,[2,3])),1)
        with bank.tx(self.path) as db:self.assertEqual(bank.balance(db,self.aa),1000);self.assertEqual(bank.balance(db,self.bb),1500)
    def test_interest(self):
        with bank.tx(self.path) as db:
            start=date(2024,1,1)
            db.execute("UPDATE accounts SET opened=? WHERE id=?",(start.isoformat(),self.aa))
            bank.post(db,"OPENING",self.admin,[(self.aa,"DEPOSIT",10000),(bank.counterpart(db,"EXTERNAL"),"CASH",-10000)],"init","init",effective=start.isoformat())
            today=(start+timedelta(days=365)).isoformat()
            pending=bank.accrue(db,self.aa,today)
            n=bank.balance(db,self.aa)+pending-10000
            self.assertLess(abs(n-Decimal(500)),Decimal(1))
            self.assertEqual(bank.accrue(db,self.aa,today),pending)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM accrual WHERE account=?",(self.aa,)).fetchone()[0],365)
    def test_conditional_match_principal_interest_and_reversal(self):
        with bank.tx(self.path) as db:
            bank.deposit(db,self.admin,self.aa,10000,True,"deposit",10000)
            self.assertEqual(bank.summary(db,self.aa)["available"],10000)
            self.assertEqual(bank.summary(db,self.aa)["savings"],20000)
            house=bank.counterpart(db,"HOUSE")
            with self.assertRaises(bank.BankError):bank.transfer(db,self.a,self.aa,house,10001,"over")
            receipt=bank.transfer(db,self.a,self.aa,house,2500,"spend",forfeit_expected=2500)
            self.assertEqual(bank.balances(db,self.aa)["MATCH"],7500)
            self.assertEqual(bank.summary(db,self.aa)["savings"],15000)
            self.assertEqual(bank.balance(db,house),2500)
            self.assertEqual(bank.transfer(db,self.a,self.aa,house,2500,"spend",forfeit_expected=2500),receipt)
            bank.reverse(db,self.admin,receipt,"reverse-spend","test correction")
            self.assertEqual(bank.summary(db,self.aa)["savings"],20000)
            bank.post(db,"INTEREST",None,[(self.aa,"INTEREST",123),(bank.counterpart(db,"FUNDING"),"CASH",-123)],"interest","interest")
            bank.transfer(db,self.a,self.aa,self.bb,100,"interest-spend",forfeit_expected=0)
            self.assertEqual(bank.balances(db,self.aa)["MATCH"],10000)
            self.assertEqual(bank.balances(db,self.aa)["INTEREST"],23)
            self.assertEqual(bank.summary(db,self.bb)["b"]["RECEIVED"],100)
            self.assertEqual(bank.summary(db,self.bb)["b"]["MATCH"],0)
            bank.assert_lots(db,self.aa)
    def test_pending_interest_survives_principal_forfeit(self):
        from unittest.mock import patch
        with patch.object(bank,"day",return_value="2026-06-15"), bank.tx(self.path) as db:
            yesterday=(date.fromisoformat(bank.day())-timedelta(days=1)).isoformat()
            db.execute("UPDATE accounts SET opened=? WHERE id=?",(yesterday,self.aa))
            bank.post(db,"DEPOSIT",self.admin,[(self.aa,"DEPOSIT",100000),(self.aa,"MATCH",100000),(bank.counterpart(db,"EXTERNAL"),"CASH",-100000),(bank.counterpart(db,"FUNDING"),"CASH",-100000)],"dated","dated",rate=10000,effective=yesterday)
            pending=bank.accrue(db,self.aa)
            self.assertGreater(pending,0)
            bank.transfer(db,self.a,self.aa,bank.counterpart(db,"HOUSE"),25000,"spend",forfeit_expected=25000)
            self.assertEqual(bank.accrue(db,self.aa),pending)
            self.assertEqual(bank.balances(db,self.aa)["MATCH"],75000)
    def test_variable_rate_and_rounding(self):
        with bank.tx(self.path) as db:
            house=bank.counterpart(db,"HOUSE")
            db.execute("UPDATE policies SET rate=3333 WHERE kind='MATCH'")
            bank.deposit(db,self.admin,self.aa,1001,True,"lot-a",334)
            db.execute("UPDATE policies SET rate=10000 WHERE kind='MATCH'")
            bank.deposit(db,self.admin,self.aa,200,True,"lot-b",200)
            for i in range(10):
                bank.transfer(db,self.a,self.aa,house,100,"round-"+str(i))
            self.assertEqual(bank.balances(db,self.aa)["DEPOSIT"],201)
            self.assertEqual(bank.balances(db,self.aa)["MATCH"],200)
            bank.transfer(db,self.a,self.aa,house,201,"last")
            self.assertEqual(bank.balance(db,self.aa),0)
    def test_migration_preserves_legacy_rows(self):
        with bank.tx(self.path) as db:
            # Simulate legacy data before match lots exist using an isolated temporary DB.
            db.execute("DELETE FROM settings WHERE key IN ('conditional_match_v1','conditional_match_terms_v2')")
            eid=db.execute("INSERT INTO events(kind,actor,effective,processed,memo,rate,idem,request_hash) VALUES('DEPOSIT',?,?,?,?,10000,'legacy','legacy')",(self.admin,bank.day(),bank.stamp(),"legacy")).lastrowid
            db.executemany("INSERT INTO legs VALUES(?,?,?,?)",[(eid,self.aa,"DEPOSIT",2000),(eid,self.aa,"MATCH",2000),(eid,bank.counterpart(db,"EXTERNAL"),"CASH",-2000),(eid,bank.counterpart(db,"FUNDING"),"CASH",-2000)])
            legacy=db.execute("INSERT INTO events(kind,actor,effective,processed,memo,idem,request_hash) VALUES('TRANSFER',?,?,?,?, 'legacy-spend','legacy-spend')",(self.a,bank.day(),bank.stamp(),"legacy")).lastrowid
            db.executemany("INSERT INTO legs VALUES(?,?,?,?)",[(legacy,self.aa,"DEPOSIT",-300),(legacy,self.bb,"RECEIVED",300)])
            bank.migrate_lots(db);bank.migrate_lot_terms(db)
            self.assertEqual(bank.balance(db,self.aa),3700)
            self.assertEqual(bank.spendable(db,self.aa),1700)
            self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0],2)
            bank.transfer(db,self.a,self.aa,self.bb,100,"new-partial",forfeit_expected=100)
            self.assertEqual(bank.balances(db,self.aa)["MATCH"],1900)
            bank.transfer(db,self.a,self.aa,self.bb,1600,"new",forfeit_expected=1900)
            self.assertEqual(bank.balance(db,self.aa),0)
            self.assertEqual(bank.balance(db,self.bb),2000)
    def login(self,client,alias,pw):
        client.get("/login")
        with client.session_transaction() as s:csrf=s["csrf"]
        return client.post("/login",data=dict(alias=alias,password=pw,csrf=csrf))
    def test_http_roles(self):
        with self.app.test_client() as c:
            self.assertEqual(self.login(c,"kid-a","fictional-a").status_code,302)
            self.assertEqual(c.get("/app").status_code,200)
            self.assertEqual(c.get("/admin").status_code,403)
            with c.session_transaction() as s:csrf=s["csrf"]
            self.assertEqual(c.post("/preview",data=dict(csrf=csrf,kind="DEPOSIT")).status_code,403)
        with self.app.test_client() as c:
            self.assertEqual(self.login(c,"parent","fictional-password-123").status_code,302)
            resp=c.get("/admin");self.assertEqual(resp.status_code,200)
            with c.session_transaction() as s:csrf=s["csrf"]
            idem=bank.token()
            r=c.post("/preview",data=dict(csrf=csrf,kind="DEPOSIT",account=self.aa,amount="20",idem=idem))
            self.assertEqual(r.status_code,200);self.assertIn(b"parent match",r.data)
            self.assertEqual(c.post("/confirm",data=dict(csrf=csrf,preview_id=idem)).status_code,302)
            self.assertEqual(c.post("/confirm",data=dict(csrf=csrf,preview_id=idem)).status_code,302)
            with bank.tx(self.path) as db:self.assertEqual(bank.balance(db,self.aa),4000)
            self.assertEqual(c.get("/admin/reconcile").status_code,200)
            self.assertEqual(c.get("/admin/export").status_code,200)
if __name__=="__main__":unittest.main()
