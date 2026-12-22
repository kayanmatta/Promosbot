import argparse
import getpass
import hashlib
import ipaddress
import os
import sqlite3
import sys
import warnings
from datetime import datetime, timedelta, timezone

import pyotp
import segno
import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from .auth import ADMINS, MIN_PASSWORD_LENGTH, Auth, password_issue
from .server import BUILD, ORIGIN, PRIVATE, create_app


def certificate(folder):
    cert, key = folder / "local.crt", folder / "local.key"
    if not cert.exists() and not key.exists():
        private = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "KW Promos Local")])
        now = datetime.now(timezone.utc)
        signed = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                  .public_key(private.public_key()).serial_number(x509.random_serial_number())
                  .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(days=90))
                  .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
                                 critical=False).sign(private, hashes.SHA256()))
        with key.open("xb") as f:
            f.write(private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
        key.chmod(0o600)
        with cert.open("xb") as f:
            f.write(signed.public_bytes(serialization.Encoding.PEM))
    if cert.is_symlink() or key.is_symlink() or not key.is_file():
        raise ValueError("Certificado inválido")
    return cert, key


def hidden(prompt):
    try:
        with warnings.catch_warnings():
            # Never allow getpass to fall back to echoed input.
            warnings.simplefilter("error", getpass.GetPassWarning)
            return getpass.getpass(prompt)
    except (EOFError, KeyboardInterrupt):
        raise SystemExit("Provisionamento cancelado.") from None
    except (getpass.GetPassWarning, OSError):
        raise SystemExit("Leitura oculta indisponível. Abra o PowerShell em um terminal interativo.") from None


def choose_password():
    print("A digitação fica oculta, sem asteriscos. Pressione Enter após cada entrada.", flush=True)
    for _ in range(3):
        password = hidden(f"Senha exclusiva ({MIN_PASSWORD_LENGTH} a 128 caracteres): ")
        issue = password_issue(password)
        if issue:
            print(issue, flush=True)
            continue
        confirmation = hidden("Confirme a senha: ")
        if not confirmation:
            print("Confirmação vazia. Digite as duas senhas novamente.", flush=True)
        elif password != confirmation:
            print("As senhas não coincidem. Digite as duas novamente.", flush=True)
        else:
            return password
    raise SystemExit("Limite de tentativas atingido. Repita o comando.")


def provision(auth, name):
    if auth.has_account(name):
        raise SystemExit("Conta já provisionada. Use o login existente. Nenhuma credencial foi alterada.")
    password = choose_password()
    seed = pyotp.random_base32()
    otp = pyotp.TOTP(seed)
    print("Leia o QR no seu autenticador em ambiente privado. Não compartilhe a tela.", flush=True)
    segno.make(otp.provisioning_uri(name, issuer_name="KW Promos"), micro=False).terminal(compact=True)
    sys.stdout.flush()
    for _ in range(3):
        code = hidden("Código de seis dígitos: ")
        if len(code) != 6 or not code.isascii() or not code.isdecimal():
            print("Informe os seis dígitos do autenticador.", flush=True)
            continue
        try:
            auth.provision(name, password, seed, code)
        except ValueError:
            print("Código inválido ou expirado. Confira o relógio e use o código atual.", flush=True)
            continue
        except sqlite3.IntegrityError:
            raise SystemExit("Não foi possível criar a conta. Nenhuma conta foi substituída.") from None
        print("Conta criada. Aguarde o próximo código para entrar. Feche este terminal.")
        return
    raise SystemExit("MFA não confirmado. Descarte o QR desta tentativa e repita o comando.")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--sources", action="store_true", help="Habilita fontes configuradas no servidor")
    serve.add_argument("--auto", action="store_true", help="Descoberta Shopee adaptativa (padrão de 30 segundos)")
    for action in ("provision", "revoke", "disable"):
        commands.add_parser(action).add_argument("name", choices=ADMINS)
    args = parser.parse_args()
    if args.action == "provision" and not (sys.stdin and sys.stdin.isatty() and sys.stdout and sys.stdout.isatty()):
        raise SystemExit("Use o PowerShell em um terminal privado interativo, sem redirecionamento.")
    auth = Auth(PRIVATE)
    if args.action == "serve":
        from .catalog import Catalog
        from .discovery import Discovery, environment, enabled
        if not all((BUILD / name).is_file() for name in ("index.html", "login.html", "descoberta.html")):
            raise SystemExit("Execute o build do painel primeiro.")
        cert, key = certificate(PRIVATE)
        fingerprint = hashlib.sha256(x509.load_pem_x509_certificate(cert.read_bytes())
                                     .public_bytes(serialization.Encoding.DER)).hexdigest()
        print(ORIGIN, "SHA-256 do certificado local", fingerprint, flush=True)
        discovery = Discovery(Catalog(), environment() if args.sources else {})
        if args.auto:
            if not enabled(discovery.env):
                raise SystemExit("Automação requer --sources e API Shopee habilitada e configurada.")
            discovery.automate(auth)
        app = create_app(auth, discovery=discovery, ml_env=environment(oauth=True) if args.sources else {})
        # 0.0.0.0 para alcancar pelo Tailscale (celular/Kayan); login +
        # authenticator protegem, e nada e exposto na internet publica
        # sem encaminhar porta no roteador.
        # Reinicio pelo painel: o novo admin sobe antes do velho sair,
        # entao espera a porta liberar em vez de morrer no bind.
        import time as _time
        for _tentativa in range(30):
            try:
                uvicorn.run(app, host="0.0.0.0", port=8443, ssl_certfile=str(cert), ssl_keyfile=str(key),
                            proxy_headers=False, access_log=False, server_header=False)
                break
            except OSError:
                _time.sleep(2)
    elif args.action == "provision":
        provision(auth, args.name)
    else:
        auth.revoke(args.name, disable=args.action == "disable")
        print("Sessões revogadas.")


if __name__ == "__main__":
    try:
        main()
    except (sqlite3.Error, ValueError, OSError):
        raise SystemExit("Confira conta, código, permissões e arquivos locais. Não há substituição automática.") from None
