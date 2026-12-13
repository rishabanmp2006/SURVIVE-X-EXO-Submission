"""Build a separate 0.1 degree cell index without changing GeoNames."""
import sqlite3
import sys
from pathlib import Path

source, dest = map(Path, sys.argv[1:])
with sqlite3.connect(dest) as db:
    db.execute("attach ? as w", (source.resolve().as_uri()+"?mode=ro",))
    db.executescript("""
    create table grid(cell integer,id integer,primary key(cell,id)) without rowid;
    insert into grid select cast((lat+90)*10 as int)*3600+(cast((lon+180)*10 as int)%3600),id
        from w.location order by 1,2;
    """)
    print(db.execute("pragma integrity_check").fetchone(), db.execute("select count(*) from grid").fetchone())
