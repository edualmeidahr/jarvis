#!/usr/bin/env python3
"""O cérebro do Jarvis: uma sessão do Claude sempre aberta, para não pagar a partida a cada pedido.

    cerebro.py              serviço (systemd --user jarvis-cerebro)
    cerebro.py "pergunta"   manda uma pergunta ao serviço e imprime a resposta (teste)

Medido em 08/10: ligar o `claude -p` leva ~3 s, e a resposta inteira ~3,5 s. Com a sessão
aberta (entrada e saída em stream-json), cada pergunta sai em ~1,3 s, e a própria sessão
lembra a conversa ("e da Nova Zelândia?" funciona sem mandar histórico).

As instruções e as permissões são as do jarvis.py (INSTRUCOES, ferramentas liberadas). O que
muda a cada pedido (tarefas, GitLab, agenda, memória) vai junto com a pergunta.

A sessão é renovada depois de OCIOSA_S parada ou MAX_TURNOS perguntas: conversa velha não
ajuda e deixa cada resposta mais cara. Uma pergunta por vez; quem chega espera a vez.
Fora do ar, o jarvis.py volta a chamar o `claude -p` direto, como antes.
"""
import importlib.util
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time

BIN = os.path.dirname(os.path.abspath(__file__))
SOCKET = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "jarvis", "cerebro.sock")
OCIOSA_S = 600
MAX_TURNOS = 20
LIMITE_S = 90
LIMITE_FECHAMENTO_S = 240  # gravar diária, nota da issue e conhecimento são várias edições seguidas
# o claude respondeu com erro de login ("Failed to authenticate… Run `claude auth login`"): o Jarvis
# não tem como resolver sozinho, então diz o que fazer em vez de ficar mudo depois do "Um momento."
ERRO_DE_LOGIN = re.compile(r"authenticat|auth login|setup-token|oauth|\blog ?in\b|\b401\b", re.I)
LOGIN_VENCIDO = "O login do Claude venceu. Entre de novo com claude auth login no terminal e me chame."


def falta_login(texto):
    return bool(texto and ERRO_DE_LOGIN.search(texto))


def log(msg):
    print(f"{time.strftime('%T')} {msg}", flush=True)


class Sessao:
    def __init__(self, cmd, cwd, max_turnos=MAX_TURNOS, limite_s=LIMITE_S):
        self.cmd, self.cwd, self.max_turnos, self.limite_s = cmd, cwd, max_turnos, limite_s
        self.proc, self.turnos, self.ultimo, self.erro = None, 0, 0.0, None
        self.respondendo, self.abandonada = False, False
        self.trava_escrita = threading.Lock()

    def abandonar(self):
        """Quem perguntou foi embora (você interrompeu a fala, ou o cliente desistiu): manda o
        Claude parar a resposta. Antes ele escrevia até o fim, e a pergunta nova (que espera a vez)
        ficava esperando uma resposta que ninguém ia ouvir. O interrupt do stream-json devolve um
        result de erro na hora, e a sessão continua (testado em 04/12)."""
        with self.trava_escrita:
            if not self.respondendo or self.abandonada or not self.proc or self.proc.poll() is not None:
                return
            self.abandonada = True
            try:
                self.proc.stdin.write(json.dumps({"type": "control_request", "request_id": f"parar-{time.time_ns()}",
                                                  "request": {"subtype": "interrupt"}}) + "\n")
                self.proc.stdin.flush()
                log("quem perguntou foi embora: resposta interrompida")
            except OSError:
                pass

    def _abrir(self):
        self.fechar()
        self.proc = subprocess.Popen(self.cmd, cwd=self.cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, bufsize=1,
                                     env={**os.environ, "CLAUDE_VAULT_RECALL": "0"})
        self.turnos = 0
        log(f"sessão nova (pid {self.proc.pid})")

    def fechar(self):
        if self.proc and self.proc.poll() is None:
            self.proc.stdin.close()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None

    def perguntar(self, texto, ao_escrever=None, tentativa=0, ao_ferramenta=None, foi_embora=None):
        """A resposta inteira. ao_escrever(pedaço) recebe o texto conforme o Claude escreve:
        quem fala pode começar pela primeira frase (o bom dia longo ganha uns 3 s).
        ao_ferramenta(nome) é chamado quando uma ferramenta começa (o Jarvis diz o que vai fazer).
        None se não respondeu ou deu erro; o erro fica em self.erro."""
        acabou = threading.Event()
        try:
            self.respondendo, self.abandonada = True, False
            if foi_embora is not None:
                def vigiar():  # quem perguntou fechou a conexão no meio: para a resposta
                    while not acabou.is_set():
                        if foi_embora.wait(0.2) and not acabou.is_set():
                            self.abandonar()
                            return
                threading.Thread(target=vigiar, daemon=True).start()
            return self._perguntar(texto, ao_escrever, tentativa, ao_ferramenta)
        finally:
            acabou.set()
            with self.trava_escrita:
                self.respondendo = False

    def _perguntar(self, texto, ao_escrever, tentativa, ao_ferramenta):
        texto_pedido = texto
        velha = time.time() - self.ultimo > OCIOSA_S or self.turnos >= self.max_turnos
        if self.proc is None or self.proc.poll() is not None or velha:
            self._abrir()
        self.ultimo = time.time()
        self.turnos += 1
        with self.trava_escrita:
            self.proc.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": texto}}) + "\n")
            self.proc.stdin.flush()
        resultado = {}
        escreveu = [False]

        def ler():
            for linha in self.proc.stdout:
                try:
                    ev = json.loads(linha)
                except ValueError:
                    continue
                if ao_ferramenta and ev.get("type") == "stream_event":
                    e = ev.get("event") or {}
                    bloco = e.get("content_block") or {}
                    if e.get("type") == "content_block_start" and bloco.get("type") == "tool_use":
                        try:
                            ao_ferramenta(bloco.get("name") or "")
                        except Exception:
                            pass
                if ao_escrever and ev.get("type") == "stream_event":
                    e = ev.get("event") or {}
                    pedaco = None
                    if e.get("type") == "content_block_delta" and (e.get("delta") or {}).get("type") == "text_delta":
                        pedaco = e["delta"]["text"]
                    elif (e.get("type") == "content_block_start" and escreveu[0]
                          and (e.get("content_block") or {}).get("type") == "text"):
                        pedaco = "\n"  # texto novo depois de uma ferramenta: não emenda com o de antes
                    if pedaco:
                        escreveu[0] = True
                        try:
                            ao_escrever(pedaco)
                        except Exception:
                            pass
                if ev.get("type") == "result":
                    resultado["texto"] = ev.get("result") or ""
                    resultado["erro"] = ev.get("is_error")
                    return

        leitor = threading.Thread(target=ler, daemon=True)
        leitor.start()
        leitor.join(self.limite_s)
        if leitor.is_alive() or "texto" not in resultado:
            log("sem resposta a tempo: sessão descartada")
            self.proc.kill()
            self.proc = None
            return None
        texto = resultado["texto"].strip()
        if self.abandonada:  # o result de erro é o do interrupt: a sessão segue boa
            self.erro = None
            return None
        if resultado.get("erro"):
            # o texto é a mensagem de erro do claude, não uma resposta. Em 04/12 o login venceu e
            # o Jarvis devolvia "Failed to authenticate…" como resposta por 3 min. Uma sessão nova
            # lê as credenciais de novo: se você já entrou de novo (claude auth login), ela funciona
            log(f"erro do claude: {texto[:200]}")
            self.proc.kill()
            self.proc = None
            self.erro = texto
            if tentativa == 0 and not escreveu[0]:
                return self._perguntar(texto_pedido, ao_escrever, 1, ao_ferramenta)
            return None
        self.erro = None
        return texto


def carregar_jarvis():
    """O jarvis.py: as instruções e as permissões moram lá."""
    spec = importlib.util.spec_from_file_location("jarvis", os.path.join(BIN, "jarvis.py"))
    jarvis = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(jarvis)
    return jarvis


def servir():
    jarvis = carregar_jarvis()
    sessao = Sessao(jarvis.comando_claude(sessao=True), jarvis.VAULT)
    # o fechamento do dia por voz tem sessão própria: outras instruções (a skill) e outras
    # permissões (escreve em issues e conhecimento). Nasce a cada "encerrar o dia"
    outras = {}
    vez = threading.Lock()
    os.makedirs(os.path.dirname(SOCKET), exist_ok=True)
    try:
        os.remove(SOCKET)
    except OSError:
        pass
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(SOCKET)
    os.chmod(SOCKET, 0o600)
    srv.listen(4)
    # aquece: a primeira pergunta de uma sessão nova é a mais lenta
    with vez:
        sessao.perguntar("Responda só: pronto.")
    log("esperando perguntas")

    def atender(con):
        with con:
            try:
                pedido = json.loads(con.makefile().readline())

                def repassar(pedaco):  # em fluxo: cada pedaço vai na hora, uma linha por pedaço
                    con.sendall(json.dumps({"pedaco": pedaco}, ensure_ascii=False).encode() + b"\n")

                def avisar_ferramenta(nome):
                    con.sendall(json.dumps({"ferramenta": nome}, ensure_ascii=False).encode() + b"\n")

                # o cliente não manda mais nada: recv só volta quando ele fecha a conexão
                foi_embora = threading.Event()

                def vigiar_cliente():
                    try:
                        con.recv(1)
                    except OSError:
                        pass
                    foi_embora.set()
                threading.Thread(target=vigiar_cliente, daemon=True).start()

                nome = pedido.get("sessao") or ""
                if nome and nome != "fechamento":
                    raise ValueError(f"sessão desconhecida: {nome}")
                if nome and pedido.get("fechar"):
                    with vez:
                        if nome in outras:
                            outras.pop(nome).fechar()
                    con.sendall(b'{"ok": true, "texto": ""}\n')
                    return
                with vez:
                    if nome and (pedido.get("nova") or nome not in outras):
                        if nome in outras:
                            outras.pop(nome).fechar()
                        outras[nome] = Sessao(jarvis.comando_fechamento(), jarvis.VAULT,
                                               max_turnos=80, limite_s=LIMITE_FECHAMENTO_S)
                    alvo = outras[nome] if nome else sessao
                    if foi_embora.is_set():  # desistiu enquanto esperava a vez: nem pergunta
                        log("quem perguntou foi embora antes da vez")
                        return
                    t = time.time()
                    fluxo = pedido.get("fluxo")
                    texto = alvo.perguntar(pedido["texto"], repassar if fluxo else None,
                                           ao_ferramenta=avisar_ferramenta if fluxo else None, foi_embora=foi_embora)
                    log(f"pergunta respondida em {time.time() - t:.1f}s")
                    if texto is None and falta_login(alvo.erro):
                        texto = LOGIN_VENCIDO
                resposta = {"ok": texto is not None, "texto": texto or ""}
            except Exception as e:  # um pedido ruim não derruba o serviço
                resposta = {"ok": False, "erro": str(e)}
            try:
                con.sendall(json.dumps(resposta, ensure_ascii=False).encode() + b"\n")
            except OSError:
                pass

    while True:
        con, _ = srv.accept()
        threading.Thread(target=atender, args=(con,), daemon=True).start()


def perguntar(texto, limite=LIMITE_S + 5, ao_escrever=None, sessao=None, nova=False, fechar=False,
              ao_ferramenta=None):
    """Cliente (jarvis.py): a resposta, ou None se o cérebro não está de pé.
    ao_escrever(pedaço): recebe o texto conforme o Claude escreve.
    ao_ferramenta(nome): uma ferramenta começou (só em fluxo).
    sessao="fechamento": a sessão do fechamento do dia (nova=True começa outra; fechar=True encerra)."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
            c.settimeout(limite)
            c.connect(SOCKET)
            c.sendall(json.dumps({"texto": texto, "fluxo": bool(ao_escrever), "sessao": sessao, "nova": nova,
                                  "fechar": fechar}, ensure_ascii=False).encode() + b"\n")
            for linha in c.makefile():
                r = json.loads(linha)
                if "pedaco" in r:
                    if ao_escrever:
                        ao_escrever(r["pedaco"])
                    continue
                if "ferramenta" in r:
                    if ao_ferramenta:
                        ao_ferramenta(r["ferramenta"])
                    continue
                return r.get("texto") if r.get("ok") else None
    except (OSError, ValueError):
        return None
    return None


if __name__ == "__main__":
    if len(sys.argv) > 1:
        print(perguntar(" ".join(sys.argv[1:])))
    else:
        servir()
