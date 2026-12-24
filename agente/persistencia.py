"""Persistência do carrinho, dos imóveis descartados, da conversa, do histórico de buscas e do uso (custos) em banco.

Backend escolhido pelos secrets/variáveis de ambiente:
  DATABASE_URL = "postgresql://..."  → Postgres (ex.: Supabase; use a connection string do pooler)
  DB_PATH      = "/caminho/agente.db" → SQLite nesse arquivo
  (nenhum)                            → SQLite em agente.db, ao lado do app.py

No Streamlit Community Cloud o disco é apagado a cada reinício do app: lá só o Postgres guarda os dados.

Suposição: o app tem um único usuário (como o cart.json antigo). As tabelas já têm a coluna `usuario`
para quando houver login; hoje tudo é gravado como "padrao".
Na primeira abertura com banco vazio, importa cart.json e usage_log.json se existirem.
"""
import hashlib
import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
USUARIO = "padrao"
MAX_RUNS = 500

_SCHEMA = [
    """CREATE TABLE IF NOT EXISTS carrinho (
        usuario TEXT NOT NULL, url TEXT NOT NULL, pos INTEGER NOT NULL, dados TEXT NOT NULL, criado_em REAL NOT NULL,
        PRIMARY KEY (usuario, url))""",
    """CREATE TABLE IF NOT EXISTS descartados (
        usuario TEXT NOT NULL, url TEXT NOT NULL, dados TEXT NOT NULL, criado_em REAL NOT NULL,
        PRIMARY KEY (usuario, url))""",
    """CREATE TABLE IF NOT EXISTS mensagens (
        id {pk}, usuario TEXT NOT NULL, ts REAL NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS buscas (
        id {pk}, usuario TEXT NOT NULL, ts REAL NOT NULL, pergunta TEXT NOT NULL, perfil TEXT NOT NULL,
        top3 TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS uso_runs (
        id {pk}, ts REAL NOT NULL, provider TEXT, dados TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS uso_cfg (chave TEXT PRIMARY KEY, valor TEXT NOT NULL)""",
]


def _setting(name):
    v = os.environ.get(name)
    if v:
        return v.strip()
    try:
        from agente.infra import secret

        return secret(name)
    except Exception:
        return None


def _com_tls(url):
    """Exige conexão cifrada com banco remoto, a menos que a URL já defina sslmode."""
    u = urlparse(url)
    if u.scheme not in ("postgres", "postgresql") or "sslmode=" in u.query or u.hostname in (None, "localhost", "127.0.0.1", "::1"):
        return url
    return url + ("&" if u.query else "?") + "sslmode=require"


class _DB:
    """Conexão única, protegida por lock (o Streamlit roda cada sessão numa thread)."""

    def __init__(self, url=None, path=None):
        self.lock = threading.RLock()
        self.pg = bool(url)
        if self.pg:
            import psycopg

            self.conn = psycopg.connect(_com_tls(url), autocommit=True)
            pk = "BIGSERIAL PRIMARY KEY"
        else:
            self.path = Path(path or ROOT / "agente.db")
            self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
            self.conn.execute("PRAGMA journal_mode=WAL")
            pk = "INTEGER PRIMARY KEY AUTOINCREMENT"
        for ddl in _SCHEMA:
            self.run(ddl.format(pk=pk))
        if self.pg:
            self._fechar_api_supabase()

    def _fechar_api_supabase(self):
        """Liga o RLS nas tabelas do app. Sem ele, o Supabase pode publicá-las na API REST, legíveis com a chave "anon".
        O app não é afetado: ele é dono das tabelas, e o RLS não se aplica ao dono."""
        for ddl in _SCHEMA:
            tabela = ddl.split("IF NOT EXISTS ")[1].split()[0]
            try:
                self.run(f"ALTER TABLE {tabela} ENABLE ROW LEVEL SECURITY")
            except Exception:
                pass  # tabela criada por outro usuário do banco: só o dono pode mudar

    def run(self, sql, args=(), fetch=False):
        if self.pg:
            sql = sql.replace("?", "%s")
        with self.lock:
            cur = self.conn.execute(sql, args)
            return cur.fetchall() if fetch else None

    def tx(self, stmts):
        """Executa vários comandos numa transação."""
        with self.lock:
            if self.pg:
                with self.conn.transaction():
                    for sql, args in stmts:
                        self.conn.execute(sql.replace("?", "%s"), args)
            else:
                self.conn.execute("BEGIN")
                try:
                    for sql, args in stmts:
                        self.conn.execute(sql, args)
                    self.conn.execute("COMMIT")
                except Exception:
                    self.conn.execute("ROLLBACK")
                    raise


_db = None
_db_lock = threading.Lock()


def db():
    global _db
    with _db_lock:
        if _db is None:
            _db = _DB(url=_setting("DATABASE_URL"), path=_setting("DB_PATH"))
            _import_legacy(_db)
        return _db


def reset(url=None, path=None):
    """Troca a conexão (usado nos testes e após mudar a configuração)."""
    global _db
    with _db_lock:
        if _db is not None:
            try:
                _db.conn.close()
            except Exception:
                pass
        _db = _DB(url=url, path=path) if (url or path) else None
    return _db


def backend():
    try:
        d = db()
    except Exception:  # o erro do driver pode citar trechos da DATABASE_URL: não vai para a tela
        return "nenhum lugar: o banco não respondeu (confira a DATABASE_URL nos secrets)"
    return "Postgres" if d.pg else f"SQLite ({d.path.name})"


def _import_legacy(d):
    """Importa cart.json e usage_log.json da versão antiga, uma única vez, se o banco estiver vazio."""
    try:
        cart_file, usage_file = ROOT / "cart.json", ROOT / "usage_log.json"
        if cart_file.exists() and not d.run("SELECT 1 FROM carrinho LIMIT 1", fetch=True):
            _cart_write(d, json.loads(cart_file.read_text()))
        if usage_file.exists() and not d.run("SELECT 1 FROM uso_runs LIMIT 1", fetch=True) \
                and not d.run("SELECT 1 FROM uso_cfg LIMIT 1", fetch=True):
            u = json.loads(usage_file.read_text())
            for r in u.get("runs", [])[-MAX_RUNS:]:
                usage_add_run(r, d)
            _usage_cfg_write(d, u)
    except Exception:
        pass  # arquivo antigo corrompido: segue sem importar


# ---------------------------------------------------------------------------
# Carrinho
# ---------------------------------------------------------------------------
def cart_key(url):
    return "cart_" + hashlib.md5(url.encode()).hexdigest()[:10]


def cart_load(usuario=USUARIO):
    try:
        rows = db().run("SELECT dados FROM carrinho WHERE usuario = ? ORDER BY pos", (usuario,), fetch=True)
        return [json.loads(r[0]) for r in rows]
    except Exception:
        return []


def _cart_write(d, items, usuario=USUARIO):
    now = time.time()
    stmts = [("DELETE FROM carrinho WHERE usuario = ?", (usuario,))]
    seen = set()
    for i, it in enumerate(items):
        if it.get("url") and it["url"] not in seen:
            seen.add(it["url"])
            stmts.append(("INSERT INTO carrinho (usuario, url, pos, dados, criado_em) VALUES (?, ?, ?, ?, ?)",
                          (usuario, it["url"], i, json.dumps(it, ensure_ascii=False), now)))
    d.tx(stmts)


def cart_save(items, usuario=USUARIO):
    """Grava o carrinho inteiro (substitui o anterior). Devolve False se o banco falhar."""
    try:
        _cart_write(db(), items, usuario)
        return True
    except Exception:
        return False  # o carrinho continua valendo na sessão (use o CSV para guardar)


# ---------------------------------------------------------------------------
# Imóveis descartados pelo usuário
# ---------------------------------------------------------------------------
def discard_load(usuario=USUARIO):
    """Descartados mais recentes primeiro."""
    try:
        rows = db().run("SELECT dados FROM descartados WHERE usuario = ? ORDER BY criado_em DESC", (usuario,), fetch=True)
        return [json.loads(r[0]) for r in rows]
    except Exception:
        return []


def discard_add(item, usuario=USUARIO):
    try:
        db().run("INSERT INTO descartados (usuario, url, dados, criado_em) VALUES (?, ?, ?, ?) "
                 "ON CONFLICT (usuario, url) DO UPDATE SET dados = excluded.dados, criado_em = excluded.criado_em",
                 (usuario, item["url"], json.dumps(item, ensure_ascii=False), time.time()))
        return True
    except Exception:
        return False  # o descarte continua valendo na sessão


def discard_remove(url, usuario=USUARIO):
    try:
        db().run("DELETE FROM descartados WHERE usuario = ? AND url = ?", (usuario, url))
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Conversa e histórico de buscas
# ---------------------------------------------------------------------------
def messages_load(usuario=USUARIO, limit=200):
    try:
        rows = db().run("SELECT role, content FROM mensagens WHERE usuario = ? ORDER BY id DESC LIMIT ?",
                        (usuario, limit), fetch=True)
        return [{"role": r, "content": c} for r, c in reversed(rows)]
    except Exception:
        return []


def messages_add(msgs, usuario=USUARIO):
    try:
        now = time.time()
        db().tx([("INSERT INTO mensagens (usuario, ts, role, content) VALUES (?, ?, ?, ?)",
                  (usuario, now, m["role"], m["content"])) for m in msgs])
        return True
    except Exception:
        return False


def messages_clear(usuario=USUARIO):
    try:
        db().run("DELETE FROM mensagens WHERE usuario = ?", (usuario,))
        return True
    except Exception:
        return False


def search_add(pergunta, perfil, top3, usuario=USUARIO):
    try:
        db().run("INSERT INTO buscas (usuario, ts, pergunta, perfil, top3) VALUES (?, ?, ?, ?, ?)",
                 (usuario, time.time(), pergunta, json.dumps(perfil, ensure_ascii=False),
                  json.dumps(top3, ensure_ascii=False)))
        return True
    except Exception:
        return False


def search_list(usuario=USUARIO, limit=50):
    """Buscas mais recentes primeiro: [{id, ts, pergunta, perfil, top3}]."""
    try:
        rows = db().run("SELECT id, ts, pergunta, perfil, top3 FROM buscas WHERE usuario = ? ORDER BY id DESC LIMIT ?",
                        (usuario, limit), fetch=True)
        return [{"id": i, "ts": ts, "pergunta": q, "perfil": json.loads(p), "top3": json.loads(t)}
                for i, ts, q, p, t in rows]
    except Exception:
        return []


def search_clear(usuario=USUARIO):
    try:
        db().run("DELETE FROM buscas WHERE usuario = ?", (usuario,))
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Uso (custo por consulta, saldo informado)
# ---------------------------------------------------------------------------
def usage_load():
    d = {"budget": {}, "since": {}, "runs": []}
    try:
        conn = db()
        for k, v in conn.run("SELECT chave, valor FROM uso_cfg", fetch=True):
            d[k] = json.loads(v)
        rows = conn.run("SELECT dados FROM uso_runs ORDER BY id DESC LIMIT ?", (MAX_RUNS,), fetch=True)
        d["runs"] = [json.loads(r[0]) for r in reversed(rows)]
    except Exception:
        pass
    return d


def _usage_cfg_write(d, u):
    d.tx([("INSERT INTO uso_cfg (chave, valor) VALUES (?, ?) ON CONFLICT (chave) DO UPDATE SET valor = excluded.valor",
           (k, json.dumps(u.get(k, {}), ensure_ascii=False))) for k in ("budget", "since", "ia")])


def usage_save(u):
    """Grava saldo informado, início do contador e escolha de provedor/modelo de IA (as consultas entram por usage_add_run)."""
    try:
        _usage_cfg_write(db(), u)
    except Exception:
        pass


def usage_add_run(run, conn=None):
    try:
        conn = conn or db()
        conn.run("INSERT INTO uso_runs (ts, provider, dados) VALUES (?, ?, ?)",
                 (run.get("ts", time.time()), run.get("provider"), json.dumps(run, ensure_ascii=False)))
        conn.run("DELETE FROM uso_runs WHERE id NOT IN (SELECT id FROM uso_runs ORDER BY id DESC LIMIT ?)", (MAX_RUNS,))
    except Exception:
        pass
