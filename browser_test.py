"""Isolated synthetic browser smoke tests. Never uses production database."""
import tempfile, threading, os
from pathlib import Path
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright
from bank import create_app, tx

with tempfile.TemporaryDirectory() as d:
    root=Path(d)
    (root/"bootstrap-token").write_text("fictional-setup-token")
    app=create_app(root,testing=True)
    srv=make_server("127.0.0.1",0,app,threaded=True)
    threading.Thread(target=srv.serve_forever,daemon=True).start()
    base=f"http://localhost:{srv.server_port}"
    try:
        with sync_playwright() as p:
            b=p.chromium.launch(executable_path=os.environ.get("CHROMIUM","/usr/bin/chromium"),headless=True)
            ctx=b.new_context(viewport={"width":375,"height":812})
            pg=ctx.new_page()
            pg.goto(base+"/setup")
            pg.get_by_label("Setup code").fill("wrong")
            pg.get_by_label("Parent alias").fill("parent")
            pg.get_by_label("Display name").fill("Parent")
            pg.get_by_label("Strong admin password").fill("fictional-parent-123")
            pg.get_by_role("button",name="Create bank").click()
            pg.wait_for_url("**/setup")
            assert "Forbidden" in pg.content()
            pg.goto(base+"/setup")
            pg.get_by_label("Setup code").fill("fictional-setup-token")
            pg.get_by_label("Parent alias").fill("parent")
            pg.get_by_label("Display name").fill("Parent")
            pg.get_by_label("Strong admin password").fill("fictional-parent-123")
            pg.get_by_role("button",name="Create bank").click()
            pg.wait_for_url("**/login")
            pg.get_by_label("Alias").fill("parent")
            pg.get_by_label("Password").fill("fictional-parent-123")
            pg.get_by_role("button",name="Sign in").click()
            pg.wait_for_url("**/admin")
            for name,alias,pw in [("Kid A","kid-a","fictional-a"),("Kid B","kid-b","fictional-b")]:
                pg.get_by_label("Display name").fill(name)
                pg.get_by_label("Unique login alias").fill(alias)
                pg.get_by_label("Temporary password",exact=True).fill(pw)
                pg.get_by_role("button",name="Create child account").click()
                pg.wait_for_url("**/admin")
            pg.get_by_label("Amount ($)").fill("20")
            pg.get_by_role("button",name="Review transaction").click()
            pg.get_by_text("Deposit to Kid A: $20.00, parent match $20.00.").wait_for()
            pg.get_by_role("button",name="Confirm transaction").click()
            pg.get_by_text("Receipt #1.",exact=False).wait_for()
            assert pg.locator(".balance").inner_text()=="$40.00"
            assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            pg.get_by_role("button",name="Sign out").click()
            pg.get_by_label("Alias").fill("kid-a")
            pg.get_by_label("Password").fill("fictional-a")
            pg.get_by_role("button",name="Sign in").click()
            pg.wait_for_url("**/password")
            pg.get_by_label("Current password").fill("fictional-a")
            pg.get_by_label("New password").fill("new-fictional-a")
            pg.get_by_role("button",name="Save password").click()
            pg.wait_for_url("**/login")
            pg.get_by_label("Alias").fill("kid-a")
            pg.get_by_label("Password").fill("new-fictional-a")
            pg.get_by_role("button",name="Sign in").click()
            pg.wait_for_url("**/app")
            assert pg.locator(".balance").inner_text()=="$40.00"
            assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            pg.get_by_label("To").select_option(label="Kid B")
            pg.get_by_label("Amount ($)").fill("7.50")
            pg.get_by_role("button",name="Review transfer").click()
            pg.get_by_role("button",name="Confirm transaction").click()
            assert pg.locator(".balance").inner_text()=="$32.50"
            pg.get_by_label("To").select_option(label="The House")
            pg.get_by_label("Amount ($)").fill("2")
            pg.get_by_role("button",name="Review transfer").click()
            pg.get_by_role("button",name="Confirm transaction").click()
            assert pg.locator(".balance").inner_text()=="$30.50"
            assert pg.goto(base+"/admin").status==403
            pg.goto(base+"/app")
            pg.set_viewport_size({"width":1280,"height":800})
            assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            pg.get_by_role("button",name="Sign out").click()
            assert pg.goto(base+"/app").url.endswith("/login")
            b.close()
            print("Browser smoke passed: unauthorized setup rejected, onboarding, deposit/match, mobile and desktop layout, sibling/House transfers, role checks, logout.")
    finally:srv.shutdown()
