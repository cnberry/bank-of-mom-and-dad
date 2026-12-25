"""Synthetic dev browser tests for the isolated demo and child claim."""
import tempfile, threading, os
from pathlib import Path
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright
from bank import create_app, tx, add_user, seed_demo, token

with tempfile.TemporaryDirectory() as d:
    root=Path(d);app=create_app(root,testing=True,dev=True)
    with tx(root/"bank.sqlite3") as db:
        admin=add_user(db,None,"parent","Parent","p",role="ADMIN",reset=False,dev=True)
        add_user(db,admin,"kid","Kid",token(),reset=False,claimed=False,dev=True)
        seed_demo(db)
    srv=make_server("127.0.0.1",0,app,threaded=True)
    threading.Thread(target=srv.serve_forever,daemon=True).start()
    base=f"http://localhost:{srv.server_port}"
    try:
        with sync_playwright() as p:
            b=p.chromium.launch(executable_path=os.environ.get("CHROMIUM","/usr/bin/chromium"),headless=True)
            pg=b.new_page(viewport={"width":390,"height":844})
            def art():
                pg.wait_for_function("Array.from(document.images).length>0 && Array.from(document.images).every(i=>i.complete && i.naturalWidth>0)")
                assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            pg.goto(base+"/login");art()
            assert pg.locator(".login-hero img").count()==1
            pg.get_by_role("button",name="Try the demo account").click()
            pg.wait_for_url("**/app");art()
            assert pg.locator(".balance").inner_text()=="$37.05"
            assert pg.locator(".portfolio-card").count()==4
            assert len(set(pg.locator(".portfolio-card img").evaluate_all("imgs => imgs.map(i=>i.src)")))==4
            assert pg.get_by_label("To").locator("option").all_text_contents()==["Demo friend","Demo House"]
            if os.environ.get("BANK_TEST_SCREENSHOT"):
                pg.screenshot(path=os.environ["BANK_TEST_SCREENSHOT"],full_page=True)
            pg.get_by_label("To").select_option(label="Demo House")
            pg.get_by_label("Amount ($)").fill("2")
            pg.get_by_role("button",name="Review transfer").click();art()
            pg.get_by_role("button",name="Confirm transaction").click()
            assert pg.locator(".balance").inner_text()=="$35.05"
            pg.get_by_role("button",name="Sign out").click()
            pg.get_by_text("First time? Create your password").click();art()
            pg.get_by_label("New password").fill("k")
            pg.get_by_label("Confirm password").fill("k")
            pg.get_by_role("button",name="Create password").click()
            pg.wait_for_url("**/login")
            pg.get_by_label("Alias").fill("kid")
            pg.get_by_label("Password").fill("k")
            pg.get_by_role("button",name="Sign in").click()
            pg.wait_for_url("**/app");art()
            assert pg.locator(".balance").inner_text()=="$0.00"
            assert pg.get_by_label("To").locator("option").all_text_contents()==["The House"]
            b.close()
            print("Dev browser smoke passed: one-click demo, illustrations, demo-only payment, isolated child self-enrollment, $0.00 real child balance.")
    finally:srv.shutdown()
