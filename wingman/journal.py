"""Local conversations and runtime metadata. Canonical tasks live elsewhere."""
import json
from pathlib import Path
import sqlite3


class Journal:
    def __init__(self, database: Path):
        database.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(database, isolation_level=None, check_same_thread=False)
        self.db.execute('pragma journal_mode=WAL')
        self.db.execute('pragma synchronous=FULL')
        self.db.executescript('''
            create table if not exists metadata (key text primary key, value text not null);
            create table if not exists conversations (id text primary key, value text not null);
        ''')

    def get(self, key, default=None):
        row = self.db.execute('select value from metadata where key=?', (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, key, value):
        self.db.execute('insert into metadata values (?,?) on conflict(key) do update set value=excluded.value',
                        (key, json.dumps(value)))

    def append(self, event):
        encoded = json.dumps(event, sort_keys=True)
        previous = self.db.execute('select value from conversations where id=?', (event['id'],)).fetchone()
        if previous and previous[0] != encoded:
            raise ValueError('Conflicting conversation event ID')
        self.db.execute('insert or ignore into conversations values (?,?)', (event['id'], encoded))

    def event(self, identifier):
        row = self.db.execute('select value from conversations where id=?', (identifier,)).fetchone()
        return json.loads(row[0]) if row else None

    def events(self, conversation_id=None):
        values = [json.loads(row[0]) for row in self.db.execute('select value from conversations')]
        return sorted([value for value in values if conversation_id is None or value['conversation_id'] == conversation_id],
                      key=lambda value: (value['at'], value['id']))

    def close(self):
        self.db.close()
