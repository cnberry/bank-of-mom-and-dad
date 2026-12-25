import os
os.umask(0o077)
from bank import create_app
app=create_app()
