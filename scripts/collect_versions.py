import importlib.metadata as metadata
import platform
import sys

import psycopg

print("python", sys.version.replace("\n", " "))
print("platform", platform.platform())
for name in [
    "Django",
    "djangorestframework",
    "psycopg",
    "requests",
    "responses",
    "pytest",
    "pytest-django",
    "freezegun",
    "tzdata",
]:
    print(name, metadata.version(name))
conn = psycopg.connect(
    host="127.0.0.1",
    port=5433,
    user="postgres",
    password="clawhunt123",
    dbname="postgres",
    connect_timeout=5,
)
cur = conn.cursor()
cur.execute("select version()")
print("postgres", cur.fetchone()[0])
conn.close()
