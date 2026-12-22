"""Identidades locais de dois operadores, com MFA e sessões opacas."""
import hashlib
import ipaddress
import secrets
import sqlite3
import time
from contextlib import contextmanager

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError

ADMINS = ("kayan", "wallace")
MIN_PASSWORD_LENGTH = 10
HASHER = PasswordHasher()
IDLE = 1800
LIFETIME = 8 * 3600


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


class Denied(Exception):
    pass


class Limited(Denied):
    pass


def password_issue(password):
    if not password.strip():
        return "A senha não pode ficar vazia ou conter apenas espaços."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Senha curta. Use pelo menos {MIN_PASSWORD_LENGTH} caracteres."
    if len(password) > 128:
        return "Senha longa. Use no máximo 128 caracteres."
    if not password.isprintable():
        return "A senha contém caracteres de controle ou inválidos. Digite novamente."
    return None


class Auth:
    def __init__(self, directory, clock=time.time):
        self.directory = directory
        self.path = directory / "admin.sqlite"
        self.clock = clock
        self.dummy = HASHER.hash(secrets.token_hex(32))
        if directory.is_symlink() or self.path.is_symlink():
            raise ValueError("Diretório de autenticação inválido")
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.connection() as db:
            if db.execute("PRAGMA user_version").fetchone()[0] not in (0, 1):
                raise ValueError("Versão administrativa incompatível")
            db.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS operators(
                    name TEXT PRIMARY KEY CHECK(name IN ('kayan','wallace')),
                    password TEXT NOT NULL, seed TEXT NOT NULL, last_step INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS sessions(
                    hash TEXT PRIMARY KEY, name TEXT NOT NULL REFERENCES operators(name),
                    created INTEGER NOT NULL, touched INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS attempts(actor TEXT, origin TEXT, at INTEGER);
                CREATE TABLE IF NOT EXISTS audit(at INTEGER, actor TEXT, action TEXT, outcome TEXT);
                PRAGMA user_version=1;
                COMMIT;
            """)
        self.path.chmod(0o600)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=8)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db
        finally:
            db.close()

    def log(self, db, actor, action, outcome):
        db.execute("INSERT INTO audit VALUES(?,?,?,?)", (int(self.clock()), actor, action, outcome))
        db.execute("DELETE FROM audit WHERE rowid <= (SELECT max(rowid)-50000 FROM audit)")

    def has_account(self, name):
        with self.connection() as db:
            return db.execute("SELECT 1 FROM operators WHERE name=?", (name,)).fetchone() is not None

    def provision(self, name, password, seed, code):
        if name not in ADMINS or password_issue(password):
            raise ValueError("Conta ou senha inválida")
        now = int(self.clock())
        if not pyotp.TOTP(seed).verify(code, for_time=now):
            raise ValueError("Código inválido")
        with self.connection() as db:
            db.execute("INSERT INTO operators VALUES(?,?,?,?)", (name, HASHER.hash(password), seed, now // 30))
            self.log(db, name, "provision", "ok")

    def revoke(self, name, disable=False):
        if name not in ADMINS:
            raise ValueError("Conta inválida")
        with self.connection() as db:
            db.execute("DELETE FROM sessions WHERE name=?", (name,))
            if disable:
                db.execute("DELETE FROM operators WHERE name=?", (name,))
            self.log(db, name, "disable" if disable else "revoke", "ok")

    def login(self, username, password, code, ip):
        name = username.strip().lower()
        actor = name if name in ADMINS else "unknown"
        origin = digest(str(ipaddress.ip_address(ip)))
        now = int(self.clock())
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM attempts WHERE at<=?", (now - 600,))
            total, same, local = db.execute(
                "SELECT count(*),sum(actor=?),sum(origin=?) FROM attempts", (actor, origin)).fetchone()
            limited = total >= 30 or (same or 0) >= 5 or (local or 0) >= 12
            if limited:
                self.log(db, actor, "login", "limited")
            else:
                attempt = db.execute("INSERT INTO attempts VALUES(?,?,?)", (actor, origin, now)).lastrowid
                record = db.execute("SELECT password,seed FROM operators WHERE name=?", (actor,)).fetchone()
        if limited:
            raise Limited
        try:
            valid = HASHER.verify(record[0] if record else self.dummy, password)
        except VerificationError:
            valid = False
        if valid and record and pyotp.TOTP(record[1]).verify(code, for_time=now):
            with self.connection() as db:
                updated = db.execute("UPDATE operators SET last_step=? WHERE name=? AND password=? AND last_step<?",
                                     (now // 30, actor, record[0], now // 30))
                if updated.rowcount:
                    token = secrets.token_urlsafe(32)
                    db.execute("DELETE FROM attempts WHERE rowid=? AND actor=? AND at=?", (attempt, actor, now))
                    # PC e celular logados ao mesmo tempo (22/12): nao derrubar a outra sessao.
                    db.execute("DELETE FROM sessions WHERE created<=? OR touched<=?",
                               (now - LIFETIME, now - IDLE))
                    db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest(token), actor, now, now))
                    self.log(db, actor, "login", "ok")
                    return token
        with self.connection() as db:
            self.log(db, actor, "login", "denied")
        raise Denied

    def authorize(self, token, action):
        now = int(self.clock())
        key = digest(token)
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM sessions WHERE created<=? OR touched<=?", (now - LIFETIME, now - IDLE))
            result = db.execute("SELECT name FROM sessions JOIN operators USING(name) WHERE hash=?", (key,)).fetchone()
            if result and result[0] in ADMINS:
                if action == "logout":
                    db.execute("DELETE FROM sessions WHERE hash=?", (key,))
                else:
                    db.execute("UPDATE sessions SET touched=? WHERE hash=?", (now, key))
                self.log(db, result[0], action, "authorized")
                return result[0]
            self.log(db, "unknown", action, "denied")
        raise Denied
