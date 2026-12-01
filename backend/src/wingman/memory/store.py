"""Portable, sourced facts and experiences; separate from provider/session history."""
from contextlib import contextmanager
import sqlite3
import time
import uuid


class Memory:
    def __init__(self, database):
        self.database = database
        database.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute('''create table if not exists memories (
                id text primary key, collection text not null, owner text not null,
                kind text not null, text text not null, source text not null,
                verified integer not null, actor text not null, created_at real not null
            )''')
            db.execute('create index if not exists memory_scope on memories(collection, owner)')

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.database)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def remember(self, collection, owner, text, source, actor, kind='fact', verified=False):
        if kind not in {'fact', 'experience'} or not text.strip() or not source.strip():
            raise ValueError('Memory requires a fact/experience, text and source')
        if len(text) > 20000 or len(source) > 2000:
            raise ValueError('Memory is too large')
        value = dict(id=uuid.uuid4().hex, collection=collection, owner=owner, kind=kind,
                     text=text, source=source, actor=actor, verified=bool(verified), created_at=time.time())
        with self.connection() as db:
            db.execute('insert into memories values (:id,:collection,:owner,:kind,:text,:source,:verified,:actor,:created_at)', value)
        return value

    def search(self, collection, owner, query=''):
        with self.connection() as db:
            # Bound context and use literal matching; no vector infrastructure is needed here.
            rows = db.execute('''select * from memories where collection=? and owner=?
                and instr(lower(text), lower(?)) > 0 order by created_at desc, id limit 20''',
                (collection, owner, query)).fetchall()
        return [dict(row) for row in rows]
