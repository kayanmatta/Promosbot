import json
import io
import os
import secrets
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import httpx
import pyotp

from . import __main__ as cli
from .auth import Auth, Denied, IDLE, LIFETIME
from .reports import Reports, LABELS
from .server import COOKIE, ORIGIN, create_app

HEADERS = {"origin": ORIGIN, "x-kw-request": "admin"}


class ProvisionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = 1800000000
        self.auth = Auth(Path(tmp.name), lambda: self.now)
        self.password = secrets.token_hex(5)
        self.otp = pyotp.TOTP(pyotp.random_base32())
        self.code = self.otp.at(self.now)
        self.out = io.StringIO()
        self.out.isatty = lambda: True

    def invoke(self, *answers, interactive=True):
        with (patch.object(sys, "argv", ["admin", "provision", "kayan"]),
              patch.object(sys.stdin, "isatty", return_value=interactive),
              patch.object(cli, "Auth", return_value=self.auth),
              patch.object(cli.getpass, "getpass", side_effect=answers) as reader,
              patch.object(pyotp, "random_base32", return_value=self.otp.secret),
              patch.object(cli.segno, "make") as qr, redirect_stdout(self.out),
              patch.object(os, "umask")):
            self.reader, self.qr = reader, qr
            cli.main()

    def test_short_or_empty_then_valid_complete_login(self):
        self.invoke("", "x"*9, self.password, self.password, self.code)
        self.assertIn("vazia", self.out.getvalue())
        self.assertIn("10 caracteres", self.out.getvalue())
        self.assertIn("Confirme", self.reader.call_args_list[3].args[0])
        self.qr.return_value.terminal.assert_called_once_with(compact=True)
        for secret in (self.password, self.otp.secret, self.code):
            self.assertNotIn(secret, self.out.getvalue())
        with self.auth.connection() as db:
            self.assertTrue(db.execute("SELECT password FROM operators").fetchone()[0].startswith("$argon2id$"))
        with self.assertRaises(Denied):
            self.auth.login("kayan", self.password, self.code, "127.0.0.1")
        self.now += 30
        session = self.auth.login("kayan", self.password, self.otp.at(self.now), "127.0.0.1")
        self.assertEqual(self.auth.authorize(session, "dashboard"), "kayan")

    def test_maximum_password_length(self):
        password = secrets.token_hex(64)
        self.invoke(password, password, self.code)
        self.assertTrue(self.auth.has_account("kayan"))

    def test_confirmation_retry(self):
        p = self.password
        self.invoke(p, "", p, p+"x", p, p, self.code)
        self.assertIn("Confirmação vazia", self.out.getvalue())
        self.assertIn("não coincidem", self.out.getvalue())
        self.assertTrue(self.auth.has_account("kayan"))

    def test_rejected_password_never_reaches_qr(self):
        with self.assertRaisesRegex(SystemExit, "Limite"):
            self.invoke(" "*15, "x"*129, "")
        self.qr.assert_not_called()
        self.assertFalse(self.auth.has_account("kayan"))

    def test_failed_mfa_then_retry(self):
        wrong = "111111" if self.code != "111111" else "222222"
        with self.assertRaisesRegex(SystemExit, "MFA"):
            self.invoke(self.password, self.password, "", "abc", wrong)
        self.assertFalse(self.auth.has_account("kayan"))
        self.invoke(self.password, self.password, self.code)
        self.assertTrue(self.auth.has_account("kayan"))

    def test_no_overwrite(self):
        self.invoke(self.password, self.password, self.code)
        with self.assertRaisesRegex(SystemExit, "já provisionada"):
            self.invoke()
        self.reader.assert_not_called()
        self.qr.assert_not_called()

    def test_no_echo_or_partial_account(self):
        with self.assertRaisesRegex(SystemExit, "interativo"):
            self.invoke(interactive=False)
        for failure in (EOFError, KeyboardInterrupt, cli.getpass.GetPassWarning):
            with self.assertRaises(SystemExit):
                self.invoke(self.password, self.password, failure)
        self.assertFalse(self.auth.has_account("kayan"))

    @unittest.skipUnless(sys.platform == "win32", "Console Windows")
    def test_windows_hidden_input_backspace_and_enter(self):
        import msvcrt
        with (patch.object(sys, "stdin", sys.__stdin__),
              patch.object(msvcrt, "getwch", side_effect=list(self.password+"x\b\r"+self.password+"\r")),
              patch.object(msvcrt, "putwch") as output, redirect_stdout(self.out)):
            self.assertTrue(cli.choose_password() == self.password)
            self.assertNotIn(self.password, "".join(call.args[0] for call in output.call_args_list))


class AdminTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.now = 1800000000
        self.auth = Auth(root / "private", lambda: self.now)
        self.reports = Reports(root / "feeds")
        self.password = secrets.token_urlsafe(24)
        self.otp = pyotp.TOTP(pyotp.random_base32())
        self.auth.provision("kayan", self.password, self.otp.secret, self.otp.at(self.now))
        self.now += 30
        self.client = httpx.AsyncClient(base_url=ORIGIN, transport=httpx.ASGITransport(
            app=create_app(self.auth, self.reports)))
        self.addAsyncCleanup(self.client.aclose)

    async def login(self, **overrides):
        body = dict(username="kayan", password=self.password, code=self.otp.at(self.now))
        return await self.client.post("/api/login", json=body | overrides, headers=HEADERS)

    async def test_private_routes(self):
        self.assertEqual((await self.client.get("/")).status_code, 303)
        self.assertEqual((await self.client.get("/api/candidates")).status_code, 401)
        for path in ("/docs", "/index.html", "/feeds/resumo.json", "/.private/admin.sqlite", "/openapi.json"):
            self.assertEqual((await self.client.get(path)).status_code, 404)
        self.assertEqual((await self.client.get("http://127.0.0.1:8443/")).status_code, 403)
        self.assertEqual((await self.client.get("/", headers={"host": "example.invalid"})).status_code, 403)

    async def test_cupons_manual_usa_banco_e_captura_exige_grupo(self):
        from types import SimpleNamespace
        from kw_coupons import list_active
        from . import kw_auto_admin

        caminho = self.auth.directory / "cupons-teste.sqlite"
        mensagem = "Mercado Livre\nCupom: PRECOSPECIALML\n15% OFF"
        rota = "/api/kw-auto/cupons"
        res = await self.client.post(rota + "/manual", json={"texto": mensagem}, headers=HEADERS)
        self.assertEqual(res.status_code, 401)
        self.assertEqual((await self.login()).status_code, 204)
        with patch.object(kw_auto_admin, "_cfg", return_value=SimpleNamespace(db_path=caminho)), \
                patch.object(kw_auto_admin, "log"):
            grupos = await self.client.get(rota + "/grupos")
            self.assertEqual(grupos.json(), {"ok": True, "grupos": []})
            captura = await self.client.post(rota + "/capturar", json={}, headers=HEADERS)
            self.assertFalse(captura.json()["ok"])
            manual = await self.client.post(rota + "/manual", json={"texto": mensagem}, headers=HEADERS)
            self.assertEqual(manual.status_code, 200)
            self.assertEqual(manual.json()["codigos"], ["PRECOSPECIALML"])
            self.assertEqual(manual.json()["capturados"], 1)
            ativos = list_active(caminho)
            self.assertEqual(ativos[0]["codigo"], "PRECOSPECIALML")
            self.assertEqual(ativos[0]["percentual"], 15)

    async def test_validation_does_not_echo_secrets(self):
        res = await self.login(password=[self.password])
        self.assertEqual(res.status_code, 422)
        self.assertNotIn(self.password, res.text)
        self.assertEqual((await self.login(password="x"*2500)).status_code, 413)

    async def test_mfa_and_allowlist(self):
        with self.assertRaises(ValueError):
            self.auth.provision("third", self.password, self.otp.secret, self.otp.at(self.now))
        self.assertEqual((await self.login(username="third")).status_code, 401)
        self.assertEqual((await self.login(password="incorrect")).status_code, 401)
        wrong = "111111" if self.otp.at(self.now) != "111111" else "222222"
        self.assertEqual((await self.login(code=wrong)).status_code, 401)
        self.assertEqual((await self.login()).status_code, 204)
        self.assertEqual((await self.login()).status_code, 401)

    async def test_throttling(self):
        for _ in range(5):
            self.assertEqual((await self.login(password="wrong")).status_code, 401)
        self.assertEqual((await self.login()).status_code, 429)
        self.now += 601
        self.assertEqual((await self.login()).status_code, 204)

    async def test_csrf_and_logout(self):
        login = await self.login()
        for flag in ("Secure", "HttpOnly", "SameSite=strict", "Path=/"):
            self.assertIn(flag, login.headers["set-cookie"])
        token = login.cookies[COOKIE]
        for headers in ({}, HEADERS | {"origin": "https://example.invalid"}, HEADERS | {"sec-fetch-site": "cross-site"}):
            res = await self.client.post("/api/logout", json={}, headers=headers)
            self.assertEqual(res.status_code, 403)
        self.assertEqual((await self.client.post("/api/logout", headers=HEADERS, json={})).status_code, 204)
        with self.assertRaises(Denied):
            self.auth.authorize(token, "dashboard")
        with self.auth.connection() as db:
            log = str(db.execute("SELECT * FROM audit").fetchall())
        self.assertIn("logout", log)
        for secret in (self.password, token, self.otp.secret):
            self.assertNotIn(secret, log)

    async def test_rotation_revoke_and_disable(self):
        first = (await self.login()).cookies[COOKIE]
        self.now += 30
        await self.login()
        with self.assertRaises(Denied):
            self.auth.authorize(first, "dashboard")
        self.auth.revoke("kayan")
        self.assertEqual((await self.client.get("/api/candidates")).status_code, 401)
        self.auth.provision("wallace", self.password, self.otp.secret, self.otp.at(self.now))
        self.now += 30
        await self.login(username="wallace")
        self.assertEqual((await self.client.get("/api/candidates")).json()["admin"], "wallace")
        self.auth.revoke("wallace", disable=True)
        self.assertEqual((await self.client.get("/api/candidates")).status_code, 401)

    async def test_expiry(self):
        await self.login()
        self.now += IDLE
        self.assertEqual((await self.client.get("/api/candidates")).status_code, 401)
        token = (await self.login()).cookies[COOKIE]
        for _ in range(LIFETIME // 900 - 1):
            self.now += 900
            self.auth.authorize(token, "dashboard")
        self.now += 900
        with self.assertRaises(Denied):
            self.auth.authorize(token, "dashboard")

    def fixture(self, legacy=False):
        folder = self.reports.root / "curadoria_20261216_142536"
        source = folder / "listas" if legacy else folder
        source.mkdir(parents=True)
        (folder / "monitoramento.json").write_text("{}")
        (folder / "resumo.json").write_text('{"decisoes":{"monitorar":2,"candidato":1}}')
        for state in LABELS:
            content = "id;marketplace;nome;categoria;decisao;link;vendedor\n"
            if state == "monitorar":
                content += "1;shopee;Mouse;PC;monitorar;private;https://example.invalid\n2;shopee;SSD;PC;monitorar;;\n"
            (source / (state + ".csv")).write_text(content)
        return folder

    async def test_legacy_pagination_filters(self):
        self.fixture(True)
        await self.login()
        res = await self.client.get("/api/candidates?size=1&page=2&category=PC&state=monitorar")
        self.assertTrue(res.json()["rodada"]["amostra"])
        self.assertEqual(res.json()["itens"][0]["nome"], "SSD")
        self.assertEqual(res.json()["total"], 2)
        res = await self.client.get("/api/candidates?search=mouse")
        self.assertEqual(res.json()["total"], 1)
        self.assertNotIn("private", res.text)
        self.assertNotIn("example.invalid", res.text)
        self.assertEqual(res.headers["cache-control"], "private, no-store")
        self.assertIn("frame-ancestors 'none'", res.headers["content-security-policy"])
        self.assertEqual((await self.client.get("/api/candidates?size=51")).status_code, 422)

    async def test_projection_and_empty(self):
        await self.login()
        self.assertIsNone((await self.client.get("/api/candidates")).json()["rodada"])
        folder = self.fixture()
        row = dict(id="3", marketplace="shopee", nome="ABC", decisao="candidato", motivos="preco_sem_opcao")
        (folder / "candidatos.jsonl").write_text(json.dumps(row))
        res = await self.client.get("/api/candidates?state=candidato")
        self.assertEqual(res.json()["itens"][0]["motivos"], ["preco_sem_opcao"])
        self.assertEqual(res.json()["rodada"]["disponiveis"], 3)

    async def test_corrupt_export_fails_closed(self):
        folder = self.fixture()
        (folder / "resumo.json").write_text("broken")
        await self.login()
        res = await self.client.get("/api/candidates")
        self.assertEqual(res.status_code, 503)
        self.assertNotIn(str(folder), res.text)
