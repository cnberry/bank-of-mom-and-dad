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
if __name__=="__main__":unittest.main()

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
