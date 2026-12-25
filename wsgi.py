import os
os.umask(0o077)
from bank import create_app
dev=os.environ.get("BANK_DEV")=="1"
if dev and not os.environ.get("BANK_DATA","").rstrip("/").endswith("-dev"):
    raise RuntimeError("Dev mode requires a separate -dev data directory.")
app=create_app(dev=dev)
