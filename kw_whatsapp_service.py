"""Worker WhatsApp UNICO da KW Promos: postagem + captura de cupons.

Antes havia dois processos node com a mesma sessao auth-promo: o captador
de cupons dentro do admin e a postagem no subprocesso do kw_auto. Um
substituia a conexao do outro (connectionReplaced) e a captura morria
("Worker encerrou durante captura") mesmo com a postagem funcionando.

Agora o processo do admin e o DONO da sessao: sobe UM BaileysWorker
local (destinos de postagem + grupos de captura) e expoe um servidor
TCP em 127.0.0.1, porta efemera, com token aleatorio gravado em
whatsapp-test/service.json. Todo mundo (captura dentro do admin,
postagem no subprocesso, CLI) fala com esse servico pelo cliente
WhatsAppServiceClient, que tem a mesma cara do worker antigo
(request/close/_alive). A fila do servico e serial: send e captura
nunca intercalam no mesmo socket, e o buffer de cupons acumula no
worker entre ciclos do captador.

close() do cliente NAO mata o worker do dono. Servico indisponivel
(admin fechado, CLI manual, service.json velho): o cliente cai para o
comportamento antigo, worker local com lease cross-process — nesse
modo postagem e captura voltam a disputar a sessao, entao o caminho
normal e o admin aberto com o servico de pe. KW_WA_OWNER=1 forca
worker local (so para o processo dono da sessao; nunca no subprocesso
de postagem, que o admin lanca sem essa variavel).

Protocolo: uma conexao por pedido, JSON linha a linha.
  pedido:  {"token": ..., "payload": {...cmd do worker...},
            "allowed_targets": [...]|null,
            "allowed_coupon_groups": [...]|null}
  resposta: o dict que worker.request(payload) devolveria.
Listas null = manter as atuais do servico; lista presente substitui
(ex.: grupos de captura mudaram). A troca vai para o worker vivo via
cmd set-allowed, sem reconectar; worker.mjs antigo, sem esse comando,
faz o servico recriar o worker (fecha o antigo antes: nunca dois
vivos). ping/status nao entram na fila.
"""
from __future__ import annotations

import atexit
import hmac
import json
import os
import secrets
import socket
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SERVICE_FILE_PADRAO = ROOT / "whatsapp-test" / "service.json"

# Erros em que reconectar na hora so piora: sessao deslogada/inexistente
# precisa de acao manual, e conexao substituida significa outro processo
# com a mesma sessao — insistir vira ping-pong de substituicao.
_CATEGORIAS_BLOQUEIO = (
    ("session_logged_out", "session_logged_out: sessao do WhatsApp "
     "deslogada; reconecte o WhatsApp na aba Automacao"),
    ("logged_out", "session_logged_out: sessao do WhatsApp deslogada; "
     "reconecte o WhatsApp na aba Automacao"),
    ("session_missing", "session_missing: sessao do WhatsApp nao "
     "pareada; reconecte o WhatsApp na aba Automacao"),
    ("session_replaced", "session_replaced: conexao do WhatsApp "
     "substituida por outro processo com a mesma sessao; feche o outro "
     "processo e aguarde, sem reconectar em loop"),
    ("connectionreplaced", "session_replaced: conexao do WhatsApp "
     "substituida por outro processo com a mesma sessao; feche o outro "
     "processo e aguarde, sem reconectar em loop"),
)
_ERROS_RECRIAR = ("encerrou", "desconectado", "nao conectou",
                  "não conectou", "nao respondeu", "não respondeu")


def _categoria_bloqueio(erro: str) -> str | None:
    baixo = str(erro or "").lower()
    for chave, mensagem in _CATEGORIAS_BLOQUEIO:
        if chave in baixo:
            return mensagem
    return None


class _FilaPrioritaria:
    """Fila serial com prioridade: postagem (send) passa na frente de
    captura/historico que ainda esperam. Nao preempta o pedido ja em
    execucao no worker (por isso a captura vai em pedacos por grupo),
    mas send nunca fica atras de uma fila de capturas."""

    def __init__(self):
        self._cond = threading.Condition()
        self._ocupada = False
        self._esperando = []  # (prioridade, seq)
        self._seq = 0

    def acquire(self, prioridade: int = 1) -> None:
        with self._cond:
            self._seq += 1
            meu = (prioridade, self._seq)
            self._esperando.append(meu)
            try:
                while self._ocupada or min(self._esperando) != meu:
                    self._cond.wait()
            finally:
                self._esperando.remove(meu)
            self._ocupada = True

    def release(self) -> None:
        with self._cond:
            self._ocupada = False
            self._cond.notify_all()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()
        return False


def _prioridade(cmd: str) -> int:
    # send = postagem do operador: fura a fila. Captura/historico e
    # listagem sao fundo: cedem. Resto no meio.
    if cmd == "send":
        return 0
    if cmd in ("coupon-history", "coupon-listen", "coupon-groups"):
        return 2
    return 1


def _normalizar(lista) -> tuple:
    return tuple(sorted({str(item) for item in (lista or []) if item}))


def _factory_local_padrao(**kwargs):
    from notifiers import BaileysWorkerLocal
    return BaileysWorkerLocal(**kwargs)


class WhatsAppService:
    """Dono da sessao: um worker, fila serial, servidor TCP local."""

    def __init__(self, *, allowed_targets=(), allowed_coupon_groups=(),
                 worker_factory=None, service_file=None, log=None,
                 backoff_recriacao=3.0, backoff_bloqueio=120.0,
                 dormir=time.sleep):
        self._targets = _normalizar(allowed_targets)
        self._groups = _normalizar(allowed_coupon_groups)
        self._worker_factory = worker_factory or _factory_local_padrao
        self.service_file = Path(service_file or SERVICE_FILE_PADRAO)
        self._log = log or (lambda _texto: None)
        self._backoff_recriacao = float(backoff_recriacao)
        self._backoff_bloqueio = float(backoff_bloqueio)
        self._dormir = dormir
        self._fila = _FilaPrioritaria()  # serial, send na frente
        self._worker = None
        self._servidor: socket.socket | None = None
        self._token = ""
        self.porta: int | None = None
        self._rodando = False
        self._bloqueado_ate = 0.0
        self._erro_bloqueio = ""
        self._ultimo_erro = ""
        self._criado_em = time.time()

    # -- ciclo de vida -------------------------------------------------
    def start(self, *, eager: bool = True) -> "WhatsAppService":
        servidor = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        servidor.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        servidor.bind(("127.0.0.1", 0))
        servidor.listen(16)
        servidor.settimeout(1.0)
        self._servidor = servidor
        self.porta = servidor.getsockname()[1]
        self._token = secrets.token_urlsafe(32)
        self._rodando = True
        self._gravar_service_file()
        threading.Thread(target=self._aceitar, daemon=True,
                         name="kw-whatsapp-service").start()
        self._log("WhatsApp: servico unico ativo (postagem + captura de "
                  "cupons na mesma sessao, um worker so).")
        if eager and (self._targets or self._groups):
            threading.Thread(target=self._subir_worker, daemon=True,
                             name="kw-whatsapp-worker").start()
        return self

    def stop(self) -> None:
        self._rodando = False
        if self._servidor is not None:
            try:
                self._servidor.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self._servidor.close()
            except OSError:
                pass
            self._servidor = None
        self._remover_service_file()
        with self._fila:
            self._fechar_worker()

    def _gravar_service_file(self) -> None:
        self.service_file.parent.mkdir(parents=True, exist_ok=True)
        dados = {"port": self.porta, "token": self._token,
                 "pid": os.getpid(), "criado_em": int(time.time())}
        temporario = self.service_file.with_suffix(".json.tmp")
        temporario.write_text(json.dumps(dados), encoding="utf-8")
        try:
            os.chmod(temporario, 0o600)
        except OSError:
            pass
        os.replace(temporario, self.service_file)
        try:
            os.chmod(self.service_file, 0o600)
        except OSError:
            pass

    def _remover_service_file(self) -> None:
        try:
            dados = json.loads(self.service_file.read_text(encoding="utf-8"))
            if dados.get("token") == self._token:
                self.service_file.unlink()
        except (OSError, ValueError):
            pass

    # -- worker ---------------------------------------------------------
    def _fechar_worker(self) -> None:
        worker, self._worker = self._worker, None
        if worker is not None:
            try:
                worker.close()
            except Exception:
                pass

    def _criar_worker(self):
        worker = self._worker_factory(
            allowed_targets=list(self._targets),
            allowed_coupon_groups=list(self._groups),
            lease_timeout=30,
            request_timeout=300,
            diag_log=self._log,
        )
        if isinstance(worker, WhatsAppServiceClient):
            raise RuntimeError(
                "factory do dono devolveu cliente do servico; "
                "use BaileysWorkerLocal")
        self._worker = worker
        return worker

    def _subir_worker(self) -> None:
        """Sobe a conexao ja na abertura do admin: o buffer de cupons
        acumula desde cedo e o log prova a sessao de pe."""
        with self._fila:
            if not self._rodando or self._worker is not None:
                return
            try:
                worker = self._criar_worker()
                subir = getattr(worker, "_start", None)
                if callable(subir):
                    subir()
            except Exception as exc:
                self._fechar_worker()
                self._registrar_falha(str(exc))
                self._log(f"WhatsApp: worker unico nao subiu ainda "
                          f"({self._ultimo_erro}); tenta de novo no "
                          "primeiro pedido, sem loop.")
                return
            self._log("WhatsApp: worker unico conectado; captura e "
                      "postagem compartilham esta sessao.")

    def _registrar_falha(self, erro: str) -> str:
        bloqueio = _categoria_bloqueio(erro)
        self._ultimo_erro = (bloqueio or str(erro))[:200]
        if bloqueio:
            self._bloqueado_ate = time.monotonic() + self._backoff_bloqueio
            self._erro_bloqueio = bloqueio
            return bloqueio
        return str(erro)

    def _garantir_worker(self, targets, groups):
        """Worker vivo com as listas pedidas. Sob a fila. Pode levantar
        excecao da factory (ex.: lease ocupado) — quem chama traduz."""
        mudou = False
        if targets is not None and _normalizar(targets) != self._targets:
            self._targets = _normalizar(targets)
            mudou = True
        if groups is not None and _normalizar(groups) != self._groups:
            self._groups = _normalizar(groups)
            mudou = True
        worker = self._worker
        vivo = worker is not None and (
            not hasattr(worker, "_alive") or worker._alive())
        if worker is not None and vivo and mudou:
            resposta = worker.request({
                "cmd": "set-allowed",
                "targets": list(self._targets),
                "coupon_groups": list(self._groups),
            })
            if isinstance(resposta, dict) and resposta.get("ok") is True:
                self._log("WhatsApp: listas atualizadas no worker vivo "
                          f"({len(self._targets)} destino(s), "
                          f"{len(self._groups)} grupo(s) de captura), "
                          "sem reconectar.")
                return worker
            # worker.mjs antigo, sem set-allowed: recria com as listas
            # novas, fechando o antigo antes (nunca dois vivos).
            self._log("WhatsApp: worker antigo sem set-allowed; "
                      "recriando com as listas novas (extraia "
                      "kw-worker-unico.zip para atualizar sem "
                      "reconectar).")
            self._fechar_worker()
            worker, vivo = None, False
        if worker is None or not vivo:
            if worker is not None:
                self._fechar_worker()
            worker = self._criar_worker()
        return worker

    def atualizar(self, *, allowed_targets=None,
                  allowed_coupon_groups=None) -> dict:
        """Troca destinos/grupos no worker vivo (ou guarda para o
        proximo). Sincrono sob a fila; quem chama de endpoint pode
        rodar em thread."""
        with self._fila:
            try:
                self._garantir_worker(allowed_targets, allowed_coupon_groups)
            except Exception as exc:
                return {"ok": False, "error": self._registrar_falha(str(exc))}
            return {"ok": True, "destinos": len(self._targets),
                    "grupos_captura": len(self._groups)}

    def status(self) -> dict:
        worker = self._worker
        return {
            "ok": True,
            "servico": "kw-whatsapp-unico",
            "pid": os.getpid(),
            "porta": self.porta,
            "worker_criado": worker is not None,
            "worker_vivo": bool(worker is not None and (
                not hasattr(worker, "_alive") or worker._alive())),
            "destinos": len(self._targets),
            "grupos_captura": len(self._groups),
            "bloqueado": time.monotonic() < self._bloqueado_ate,
            "ultimo_erro": self._ultimo_erro,
            "no_ar_desde": int(self._criado_em),
        }

    # -- pedidos ---------------------------------------------------------
    def handle(self, envelope: dict) -> dict:
        """Um pedido do protocolo (token ja conferido no socket)."""
        payload = envelope.get("payload") if isinstance(envelope, dict) else None
        if not isinstance(payload, dict) or not payload.get("cmd"):
            return {"ok": False, "error": "pedido invalido"}
        cmd = payload["cmd"]
        if cmd in ("ping", "status"):
            return {**self.status(), "cmd": cmd}
        if not self._rodando:
            # Shutdown limpo: nada foi despachado ao worker, o cliente
            # pode cair para o local sem risco de duplicar envio.
            return {"ok": False, "error": "servico_encerrando",
                    "uncertain": False}
        if cmd == "exit":
            return {"ok": False, "permanent": True,
                    "error": "exit nao permitido via servico unico; "
                             "o worker e do admin"}
        self._fila.acquire(_prioridade(cmd))
        try:
            return self._executar(payload, envelope.get("allowed_targets"),
                                  envelope.get("allowed_coupon_groups"))
        finally:
            self._fila.release()

    def _executar(self, payload, targets, groups) -> dict:
        if time.monotonic() < self._bloqueado_ate:
            return {"ok": False, "error": self._erro_bloqueio,
                    "uncertain": False}
        resultado = self._despachar(payload, targets, groups)
        if resultado.get("ok") is True:
            self._ultimo_erro = ""
            return resultado
        erro = str(resultado.get("error") or "")
        bloqueio = _categoria_bloqueio(erro)
        if bloqueio:
            self._registrar_falha(erro)
            self._fechar_worker()
            return {"ok": False, "error": bloqueio,
                    "uncertain": bool(resultado.get("uncertain")),
                    "partial": bool(resultado.get("partial")),
                    **({"messages": resultado["messages"]}
                       if isinstance(resultado.get("messages"), list)
                       else {})}
        # Worker caiu no meio: recria UMA vez e repete so se o pedido
        # nao foi despachado com incerteza (send incerto nunca repete:
        # duplicaria no grupo).
        caiu = any(chave in erro.lower() for chave in _ERROS_RECRIAR)
        if caiu and not resultado.get("uncertain"):
            self._log(f"WhatsApp: worker caiu ({erro[:80]}); recriando "
                      "uma vez e repetindo o pedido.")
            self._fechar_worker()
            if self._backoff_recriacao > 0:
                self._dormir(self._backoff_recriacao)
            # coupon-history e o pedido longo: repetir igual estoura
            # o timeout de novo e mata o worker recriado. Repete so
            # lendo o buffer (sem historico sob demanda).
            if payload.get("cmd") == "coupon-history":
                payload = {**payload, "historico": False,
                           "duration_ms": 0}
            repetido = self._despachar(payload, targets, groups)
            if repetido.get("ok") is not True:
                self._registrar_falha(str(repetido.get("error") or ""))
            return repetido
        if caiu:
            # Caiu com incerteza: descarta para o proximo pedido subir
            # worker novo, sem repetir este.
            self._fechar_worker()
        self._ultimo_erro = erro[:200]
        return resultado

    def _despachar(self, payload, targets, groups) -> dict:
        try:
            worker = self._garantir_worker(targets, groups)
        except Exception as exc:
            # Ex.: lease ocupado por processo antigo ainda vivo.
            return {"ok": False, "uncertain": False,
                    "error": self._registrar_falha(str(exc))}
        try:
            resultado = worker.request(payload)
        except Exception as exc:
            return {"ok": False,
                    "uncertain": payload.get("cmd") == "send",
                    "error": f"worker do WhatsApp encerrou ({type(exc).__name__})"}
        if not isinstance(resultado, dict):
            return {"ok": False, "error": "resposta invalida do worker",
                    "uncertain": payload.get("cmd") == "send"}
        return resultado

    # -- socket -----------------------------------------------------------
    def _aceitar(self) -> None:
        while self._rodando and self._servidor is not None:
            try:
                conexao, _endereco = self._servidor.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            threading.Thread(target=self._atender, args=(conexao,),
                             daemon=True).start()

    def _atender(self, conexao: socket.socket) -> None:
        try:
            conexao.settimeout(300)
            arquivo = conexao.makefile("rwb")
            linha = arquivo.readline(1_000_001)
            if not linha or len(linha) > 1_000_000:
                resposta = {"ok": False, "error": "pedido invalido"}
            else:
                try:
                    envelope = json.loads(linha.decode("utf-8"))
                except (ValueError, UnicodeError):
                    envelope = None
                if not isinstance(envelope, dict) or not hmac.compare_digest(
                        str(envelope.get("token") or ""), self._token):
                    resposta = {"ok": False, "permanent": True,
                                "error": "token do servico WhatsApp recusado"}
                else:
                    resposta = self.handle(envelope)
            arquivo.write((json.dumps(resposta) + "\n").encode("utf-8"))
            arquivo.flush()
        except (OSError, ValueError):
            pass
        finally:
            try:
                conexao.close()
            except OSError:
                pass


class WhatsAppServiceClient:
    """Mesma cara do BaileysWorker antigo, falando com o dono.

    close() nao mata o worker do admin. Se o servico sumir antes do
    despacho (admin fechado), cai para o worker local com lease
    (local_factory), o comportamento antigo.
    """

    def __init__(self, *, porta: int, token: str, pid: int | None = None,
                 allowed_targets=None, allowed_coupon_groups=None,
                 request_timeout: float = 120.0, local_factory=None,
                 secrets=None):
        self.porta = int(porta)
        self._token = token
        self.pid = pid
        self.allowed_targets = (None if allowed_targets is None
                                else list(allowed_targets))
        self.allowed_coupon_groups = (None if allowed_coupon_groups is None
                                      else list(allowed_coupon_groups))
        self.request_timeout = float(request_timeout)
        self._local_factory = local_factory
        self._local = None
        self.secrets = list(secrets or [])
        self._lock = threading.Lock()

    # -- descoberta -------------------------------------------------------
    @classmethod
    def descobrir(cls, service_file=None, **kwargs):
        """Cliente se o service.json aponta para um servico vivo de
        verdade (ping + pid conferem); arquivo velho devolve None."""
        caminho = Path(service_file
                       or os.environ.get("KW_WA_SERVICE_FILE")
                       or SERVICE_FILE_PADRAO)
        try:
            dados = json.loads(caminho.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(dados, dict):
            return None
        porta, token, pid = dados.get("port"), dados.get("token"), dados.get("pid")
        if (type(porta) is not int or not 1 <= porta <= 65535
                or not isinstance(token, str) or len(token) < 16
                or type(pid) is not int or pid <= 0):
            return None
        cliente = cls(porta=porta, token=token, pid=pid, **kwargs)
        status = cliente.ping(timeout=3.0)
        if status.get("ok") is not True or status.get("pid") != pid:
            return None
        return cliente

    def ping(self, timeout: float = 3.0) -> dict:
        try:
            return self._falar({"cmd": "ping"}, timeout=timeout,
                               com_listas=False)
        except _ServicoIndisponivel:
            return {"ok": False, "error": "servico WhatsApp indisponivel"}

    def status(self) -> dict:
        return self.ping()

    def _alive(self) -> bool:
        if self._local is not None:
            return not hasattr(self._local, "_alive") or self._local._alive()
        return self.ping(timeout=2.0).get("ok") is True

    # -- API compativel ---------------------------------------------------
    def request(self, payload: dict) -> dict:
        with self._lock:
            if self._local is not None:
                return self._local.request(payload)
            try:
                # Fila do servico + pedido: folga sobre o timeout do
                # worker para nao desistir com o pedido ainda na fila.
                resposta = self._falar(
                    payload, timeout=self.request_timeout + 180)
                if (resposta.get("error") == "servico_encerrando"
                        and self._local_factory is not None):
                    raise _ServicoIndisponivel("servico encerrando")
                return resposta
            except _ServicoIndisponivel:
                if self._local_factory is None:
                    return {"ok": False, "uncertain": False,
                            "error": "servico unico do WhatsApp "
                                     "indisponivel (admin fechado?)"}
                self._local = self._local_factory()
                return self._local.request(payload)
            except _DespachoIncerto as exc:
                return {"ok": False,
                        "uncertain": payload.get("cmd") == "send",
                        "error": f"servico unico do WhatsApp nao "
                                 f"respondeu ({exc})"}

    def close(self) -> None:
        """Nao mata o worker do dono; so fecha um eventual fallback
        local deste processo."""
        with self._lock:
            if self._local is not None:
                try:
                    self._local.close()
                except Exception:
                    pass
                self._local = None

    def _falar(self, payload: dict, *, timeout: float,
               com_listas: bool = True) -> dict:
        envelope = {"token": self._token, "payload": payload}
        if com_listas:
            envelope["allowed_targets"] = self.allowed_targets
            envelope["allowed_coupon_groups"] = self.allowed_coupon_groups
        try:
            conexao = socket.create_connection(("127.0.0.1", self.porta),
                                               timeout=5.0)
        except OSError as exc:
            raise _ServicoIndisponivel(str(exc)) from exc
        try:
            conexao.settimeout(timeout)
            arquivo = conexao.makefile("rwb")
            arquivo.write((json.dumps(envelope) + "\n").encode("utf-8"))
            arquivo.flush()
            linha = arquivo.readline(8_000_001)
            if not linha:
                raise _DespachoIncerto("conexao fechada sem resposta")
            resposta = json.loads(linha.decode("utf-8"))
            if not isinstance(resposta, dict):
                raise _DespachoIncerto("resposta invalida")
            return resposta
        except _DespachoIncerto:
            raise
        except (OSError, ValueError, UnicodeError) as exc:
            raise _DespachoIncerto(type(exc).__name__) from exc
        finally:
            try:
                conexao.close()
            except OSError:
                pass


class _ServicoIndisponivel(Exception):
    """Nem conectou: nada foi despachado, fallback local e seguro."""


class _DespachoIncerto(Exception):
    """Conectou e despachou, mas a resposta nao veio."""


def cliente_se_disponivel(*, service_file=None, **kwargs):
    return WhatsAppServiceClient.descobrir(service_file, **kwargs)


# -- singleton do processo dono (admin) -----------------------------------
_servico: WhatsAppService | None = None
_servico_lock = threading.Lock()


def iniciar_servico(*, allowed_targets=(), allowed_coupon_groups=(),
                    worker_factory=None, service_file=None, log=None,
                    eager: bool = True) -> WhatsAppService:
    global _servico
    with _servico_lock:
        if _servico is not None and _servico._rodando:
            servico = _servico
        else:
            servico = WhatsAppService(
                allowed_targets=allowed_targets,
                allowed_coupon_groups=allowed_coupon_groups,
                worker_factory=worker_factory,
                service_file=service_file, log=log).start(eager=eager)
            _servico = servico
            atexit.register(parar_servico)
            return servico
    servico.atualizar(allowed_targets=list(allowed_targets),
                      allowed_coupon_groups=list(allowed_coupon_groups))
    return servico


def servico_atual() -> WhatsAppService | None:
    return _servico if _servico is not None and _servico._rodando else None


def atualizar_grupos_captura(grupos) -> None:
    """Aplica a nova selecao no worker vivo, sem travar quem chamou
    (endpoint do admin): a fila pode estar num pedido longo."""
    servico = servico_atual()
    if servico is None:
        return
    threading.Thread(
        target=lambda: servico.atualizar(
            allowed_coupon_groups=list(grupos)),
        daemon=True, name="kw-whatsapp-grupos").start()


def parar_servico() -> None:
    global _servico
    with _servico_lock:
        servico, _servico = _servico, None
    if servico is not None:
        servico.stop()
