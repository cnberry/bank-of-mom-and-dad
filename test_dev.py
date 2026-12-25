import unittest,tempfile
from pathlib import Path
from bank import create_app,tx
class DevModeTest(unittest.TestCase):
    def test_dev_and_secure_setup(self):
        for dev in (False,True):
            with tempfile.TemporaryDirectory() as d:
                app=create_app(Path(d),testing=True,dev=dev)
                self.assertEqual(app.config["SESSION_COOKIE_SECURE"],not dev)
                with app.test_client() as c:
                    r=c.get("/setup")
                    self.assertEqual(b'name="code"' in r.data,not dev)
                    with c.session_transaction() as s:csrf=s["csrf"]
                    r=c.post("/setup",data=dict(csrf=csrf,alias="parent",name="Parent",password="fictional-parent-123",apy="5",match="100"))
                    self.assertEqual(r.status_code,302 if dev else 403)
                    with tx(Path(d)/"bank.sqlite3") as db:
                        self.assertEqual(db.execute("SELECT count(*) FROM users").fetchone()[0],int(dev))
                    if dev:self.assertEqual(c.get("/setup").status_code,404)

class ShortPasswordTest(unittest.TestCase):
    def test_short_dev_passwords_and_production_constraints(self):
        from bank import valid_pw,BankError
        for role in ("ADMIN","CHILD"):
            with self.assertRaises(BankError):valid_pw("a",role)
            with self.assertRaises(BankError):valid_pw("",role,True)
            valid_pw("a",role,True)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d); app=create_app(path,testing=True,dev=True)
            with app.test_client() as c:
                c.get("/setup")
                with c.session_transaction() as s:csrf=s["csrf"]
                r=c.post("/setup",data=dict(csrf=csrf,alias="parent",name="Parent",password="p",apy="5",match="100"))
                self.assertEqual(r.status_code,302)
                def login(alias,password):
                    c.get("/login")
                    with c.session_transaction() as s:csrf=s["csrf"]
                    self.assertEqual(c.post("/login",data=dict(csrf=csrf,alias=alias,password=password)).status_code,302)
                    with c.session_transaction() as s:return s["csrf"]
                csrf=login("parent","p")
                self.assertNotIn(b'minlength',c.get("/admin").data)
                self.assertEqual(c.post("/admin/users",data=dict(csrf=csrf,alias="kid",name="Kid",password="k")).status_code,302)
                with tx(path/"bank.sqlite3") as db:uid=db.execute("SELECT id FROM users WHERE alias='kid'").fetchone()[0]
                self.assertEqual(c.post("/admin/users/update",data=dict(csrf=csrf,uid=uid,action="reset",password="r")).status_code,302)
                c.post("/logout",data=dict(csrf=csrf))
                csrf=login("kid","r")
                self.assertNotIn(b'minlength',c.get("/password").data)
                self.assertEqual(c.post("/password",data=dict(csrf=csrf,old="r",password="n")).status_code,302)
                login("kid","n")

class ClaimTest(unittest.TestCase):
    def test_claim_once_change_and_secure_disabled(self):
        from bank import add_user, token, acct, balance
        with tempfile.TemporaryDirectory() as d:
            path=Path(d); app=create_app(path,testing=True,dev=True)
            with tx(path/"bank.sqlite3") as db:
                admin=add_user(db,None,"parent","Parent","test",role="ADMIN",reset=False,dev=True)
                kid=add_user(db,admin,"kid","Kid",token(),reset=False,dev=True,claimed=False)
                account=acct(db,kid)["id"];self.assertEqual(balance(db,account),0)
                self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0],0)
            with app.test_client() as c:
                r=c.get("/claim");self.assertIn(b'Kid',r.data);self.assertIn(b'Create your password',r.data)
                with c.session_transaction() as s:csrf=s["csrf"]
                data=dict(csrf=csrf,alias="kid",password="a",confirm_password="a")
                self.assertEqual(c.post("/claim",data=data).status_code,302)
                self.assertEqual(c.post("/claim",data=data).status_code,422)
                self.assertEqual(c.post("/claim",data=dict(data,password="b",confirm_password="b")).status_code,422)
                self.assertNotIn(b'<option value="kid">',c.get("/claim").data)
                self.assertEqual(c.post("/login",data=dict(csrf=csrf,alias="kid",password="a")).status_code,302)
                with c.session_transaction() as s:csrf=s["csrf"]
                self.assertEqual(c.get("/app").status_code,200)
                self.assertIn(b'Change my password',c.get("/app").data)
                self.assertEqual(c.post("/password",data=dict(csrf=csrf,old="a",password="z")).status_code,302)
                c.get("/login")
                with c.session_transaction() as s:csrf=s["csrf"]
                self.assertEqual(c.post("/login",data=dict(csrf=csrf,alias="kid",password="z")).status_code,302)
            with tx(path/"bank.sqlite3") as db:
                self.assertEqual(balance(db,account),0)
                self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0],0)
            secure=create_app(path,testing=True,dev=False)
            with secure.test_client() as c:self.assertEqual(c.get("/claim").status_code,404)

class DemoTest(unittest.TestCase):
    def test_demo_isolated(self):
        from bank import add_user,seed_demo,acct,balance,transfer,BankError
        with tempfile.TemporaryDirectory() as d:
            path=Path(d);app=create_app(path,testing=True,dev=True);dbpath=path/"bank.sqlite3"
            with tx(dbpath) as db:
                admin=add_user(db,None,"parent","Parent","p",role="ADMIN",reset=False,dev=True)
                kid=add_user(db,admin,"kid","Kid","k",reset=False,dev=True)
                k=acct(db,kid)["id"]
                seed_demo(db);seed_demo(db)
                demo=db.execute("SELECT id FROM users WHERE alias='demo' AND demo=1").fetchone()[0]
                a=acct(db,demo)["id"]
                self.assertEqual(balance(db,a),3410);self.assertEqual(balance(db,k),0)
                with self.assertRaises(BankError):transfer(db,demo,a,k,100,"forbidden")
                with self.assertRaises(BankError):transfer(db,kid,k,a,100,"forbidden2")
            def login(c,alias,password):
                c.get("/login")
                with c.session_transaction() as s:csrf=s["csrf"]
                self.assertEqual(c.post("/login",data=dict(csrf=csrf,alias=alias,password=password)).status_code,302)
            with app.test_client() as c:
                login(c,"parent","p")
                self.assertNotIn(b"Demo account",c.get("/admin").data)
                self.assertNotIn(b"Example deposit",c.get("/admin/export").data)
            with app.test_client() as c:
                login(c,"kid","k")
                page=c.get("/app").data
                self.assertNotIn(b"Demo friend",page);self.assertNotIn(b"Demo House",page)
            with app.test_client() as c:
                c.get("/login")
                with c.session_transaction() as s:csrf=s["csrf"]
                self.assertEqual(c.post("/demo",data=dict(csrf=csrf)).status_code,302)
                page=c.get("/app").data
                self.assertIn(b"$34.10",page);self.assertIn(b"Demo friend",page);self.assertNotIn(b'>Kid</option>',page)
            secure=create_app(path,testing=True,dev=False)
            with secure.test_client() as c:
                c.get("/login")
                with c.session_transaction() as s:csrf=s["csrf"]
                self.assertEqual(c.post("/demo",data=dict(csrf=csrf)).status_code,404)
                self.assertEqual(c.post("/login",data=dict(csrf=csrf,alias="demo",password="demo")).status_code,401)

class DemoCLITest(unittest.TestCase):
    def test_demo_seed_requires_explicit_dev_and_is_idempotent(self):
        import os, subprocess, sys
        from bank import balance, acct
        with tempfile.TemporaryDirectory() as d:
            base=Path(d); secure=base/"secure"; dev=base/"example-dev"
            env=os.environ.copy(); env.pop("BANK_DEV",None)
            cmd=[sys.executable,str(Path(__file__).with_name("manage.py")),"--data"]
            result=subprocess.run(cmd+[str(dev),"demo"],env=env,capture_output=True)
            self.assertNotEqual(result.returncode,0)
            self.assertFalse(dev.exists())
            env["BANK_DEV"]="1"
            result=subprocess.run(cmd+[str(secure),"demo"],env=env,capture_output=True)
            self.assertNotEqual(result.returncode,0)
            self.assertFalse(secure.exists())
            for _ in range(2):
                subprocess.run(cmd+[str(dev),"demo"],env=env,capture_output=True,check=True)
            with tx(dev/"bank.sqlite3") as db:
                u=db.execute("SELECT id FROM users WHERE alias='demo' AND demo=1").fetchone()
                self.assertEqual(balance(db,acct(db,u["id"])["id"]),3410)
                self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0],3)
                self.assertEqual(db.execute("SELECT count(*) FROM users WHERE demo=0").fetchone()[0],0)

if __name__=="__main__":unittest.main()
