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
