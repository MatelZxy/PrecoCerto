"""Compatibilidade das consultas existentes com PostgreSQL/Supabase."""
import re
import ssl
import os
from pathlib import Path
from urllib.parse import urlparse, unquote


def traduzir_sql(sql):
    first = re.search(r'\bSELECT\s+FIRST\s+(\d+)\s+', sql, re.I)
    if first:
        sql = sql[:first.start()] + 'SELECT ' + sql[first.end():]
        sql = sql.rstrip().rstrip(';') + ' LIMIT ' + first.group(1)
    return sql.replace('?', '%s')


class Cursor:
    def __init__(self, connection):
        self.connection = connection
        self.raw = connection.raw.cursor()

    def execute(self, sql, args=()):
        if not self.connection.configured:
            self.raw.execute('SET LOCAL search_path TO precocerto, public')
            self.raw.execute("SET LOCAL statement_timeout TO '15s'")
            self.connection.configured = True
        self.raw.execute(traduzir_sql(sql), args)
        return self

    def fetchone(self): return self.raw.fetchone()
    def fetchall(self): return self.raw.fetchall()
    def close(self): self.raw.close()


class Connection:
    def __init__(self, raw):
        self.raw = raw
        self.configured = False

    def cursor(self): return Cursor(self)
    def commit(self):
        self.raw.commit()
        self.configured = False
    def rollback(self):
        self.raw.rollback()
        self.configured = False
    def close(self): self.raw.close()


def ssl_context():
    context = ssl.create_default_context()
    context.load_verify_locations(cafile=str(Path(__file__).resolve().parent / 'certs' / 'supabase-ca.crt'))
    return context


def connect(url=None):
    import pg8000.dbapi
    parsed = urlparse(url or '')
    if not url and os.environ.get('PGHOST'):
        return Connection(pg8000.dbapi.connect(
            user=os.environ['PGUSER'], password=os.environ['PGPASSWORD'],
            host=os.environ['PGHOST'], port=int(os.environ.get('PGPORT', '6543')),
            database=os.environ.get('PGDATABASE', 'postgres'),
            ssl_context=ssl_context(), timeout=15,
        ))
    if parsed.scheme not in ('postgres', 'postgresql') or not parsed.hostname:
        raise ValueError('Configure DATABASE_URL com a conexão PostgreSQL do projeto.')
    raw = pg8000.dbapi.connect(
        user=unquote(parsed.username or ''), password=unquote(parsed.password or ''),
        host=parsed.hostname, port=parsed.port or 5432,
        database=parsed.path.lstrip('/') or 'postgres',
        ssl_context=ssl_context(), timeout=15,
    )
    return Connection(raw)
