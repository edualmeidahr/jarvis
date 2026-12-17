#!/usr/bin/env python3
"""A tela do Jarvis: um servidor local com a página (tela/index.html) e os dados de agora.

    tela.py          serviço (systemd --user jarvis-tela), em http://127.0.0.1:8765
    tela.py abrir    abre a tela numa janela do Chrome, em tela cheia
    tela.py demo     mostra o modo palco do bom dia com frases de exemplo, sem falar (para ver a tela)

Só escuta em 127.0.0.1: nada de fora da máquina chega aqui. A página pergunta /dados a cada
meio segundo; o servidor monta a resposta com o que já existe:
- estado.json: parado, ouvindo, pensando, falando — e a frase que está sendo falada
- briefing.json: clima, agenda, GitLab, tarefas, notícias, melhorias (o bom dia grava;
  se estiver velho, este servidor pede um novo, no máximo a cada 20 min)
- o que está tocando (acao.py agora) e os lembretes (lembrar.py listar), com cache curto

As abas Conversa e Jarvis também mandam ações (POST): os botões do deck.json, o volume, um pedido
em texto, reiniciar um serviço, esquecer um fato, cancelar um lembrete. Quem decide o que roda é o
comandos.py, por uma lista fechada. Mesmo só em 127.0.0.1, ação pede três travas, porque qualquer
site aberto no Chrome consegue mandar um fetch para cá:
- Host: só 127.0.0.1 e localhost na porta da tela. Barra o DNS rebinding (um domínio de fora que
  passa a apontar para 127.0.0.1 e lê a página, com o token dentro);
- token: sorteado a cada partida do serviço e escrito na página. Vai no cabeçalho X-Jarvis-Token,
  e cabeçalho próprio força o navegador a perguntar antes (preflight), que daqui sai sem permissão;
- Origin: se veio, tem de ser a própria tela.
"""
import datetime as dt
import hmac
import http.server
import importlib.util
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time

BIN = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(BIN)
PAGINA = os.path.join(REPO, "tela", "index.html")
ABAS = os.path.join(REPO, "tela", "abas.js")  # as abas Conversa e Jarvis
JV = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "jarvis")
ESTADO = os.path.join(JV, "estado.json")
CARTOES = os.path.join(JV, "briefing.json")
AGENDA = os.path.expanduser("~/.claude/cache/agenda.json")
PORTA = int(os.environ.get("JARVIS_TELA_PORTA", "8765"))
ENDERECO = f"http://127.0.0.1:{PORTA}/"
BRIEFING_VELHO_S = 1200
NIVEL_VOZ = os.path.join(JV, "voz-nivel.json")  # falar.py: a curva de volume da frase que toca
NIVEL_MIC = os.path.join(JV, "mic-nivel.json")
TOKEN = secrets.token_urlsafe(24)  # a página recebe no HTML; as ações só valem com ele
HOSTS = {f"127.0.0.1:{PORTA}", f"localhost:{PORTA}"}
PARTIDA = time.time()
ORIGENS = {f"http://{h}" for h in HOSTS}
CORPO_MAX = 8192
PALCO = os.path.join(JV, "palco")  # jarvis.py: existe enquanto o bom dia fala  # escuta.py: o volume do microfone enquanto ouve


def ler_json(caminho, padrao=None):
    try:
        return json.load(open(caminho))
    except (OSError, ValueError):
        return padrao


class Cache:
    """O resultado de um comando, refeito no máximo a cada `validade` segundos, sem travar a página."""

    def __init__(self, argv, validade):
        self.argv, self.validade, self.valor, self.quando, self.rodando = argv, validade, "", 0.0, False

    def get(self):
        if time.time() - self.quando > self.validade and not self.rodando:
            self.rodando = True
            threading.Thread(target=self._atualizar, daemon=True).start()
        return self.valor

    def _atualizar(self):
        try:
            self.valor = subprocess.run(self.argv, capture_output=True, text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            pass
        self.quando, self.rodando = time.time(), False


class CacheFn:
    """O resultado de uma função, refeito no máximo a cada `validade` segundos, sem travar a página."""

    def __init__(self, fn, validade):
        self.fn, self.validade, self.valor, self.quando, self.rodando = fn, validade, None, 0.0, False

    def get(self):
        if time.time() - self.quando > self.validade and not self.rodando:
            self.rodando = True
            threading.Thread(target=self._atualizar, daemon=True).start()
        return self.valor

    def _atualizar(self):
        try:
            self.valor = self.fn()
        except Exception:
            self.valor = None
        self.quando, self.rodando = time.time(), False


def _modulo(nome):
    spec = importlib.util.spec_from_file_location(nome, os.path.join(BIN, f"{nome}.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


spotify = _modulo("spotify")
comandos = _modulo("comandos")
modo = _modulo("modo")
_fila = {"quando": 0.0, "proxima": ""}


def musica_spotify():
    """O que toca no Spotify, para o cartão: capa, música, artista, progresso e a próxima da fila.
    None sem Spotify ou sem nada tocando (o cartão cai no texto do acao.py agora)."""
    if not spotify.ligado():
        return None
    r = spotify.api("GET", "/me/player")
    item = r.get("item") or {}
    if not item:
        return None
    imagens = (item.get("album") or {}).get("images") or []
    if time.time() - _fila["quando"] > 20:  # a fila muda pouco: 1 pedido a cada 20 s
        _fila["quando"] = time.time()
        try:
            q = (spotify.api("GET", "/me/player/queue").get("queue") or [{}])[0]
            _fila["proxima"] = f"{q.get('name', '')} — {', '.join(a['name'] for a in q.get('artists', [])[:1])}".strip(" —")
        except spotify.SemSpotify:
            _fila["proxima"] = ""
    return {"titulo": item.get("name", ""), "artista": ", ".join(a["name"] for a in item.get("artists", [])[:2]),
            "capa": (imagens[1] if len(imagens) > 1 else imagens[0])["url"] if imagens else "",
            "progresso_ms": r.get("progress_ms") or 0, "duracao_ms": item.get("duration_ms") or 0,
            "tocando": bool(r.get("is_playing")), "proxima": _fila["proxima"], "quando": time.time(),
            "dispositivo": (r.get("device") or {}).get("name", "")}


def nivel():
    """O volume de agora (0 a 1): a voz do Jarvis pela curva da frase que toca, e o microfone."""
    agora, voz, mic = time.time(), None, None
    v = ler_json(NIVEL_VOZ)
    if v:
        i = int((agora - v["inicio"]) / v["passo"])
        if 0 <= i < len(v["niveis"]):
            voz = v["niveis"][i]
    m = ler_json(NIVEL_MIC)
    if m and agora - m["t"] < 0.4:
        mic = m["nivel"]
    return {"voz": voz, "mic": mic}


musica = CacheFn(musica_spotify, 3)
tocando = Cache(["python3", os.path.join(BIN, "acao.py"), "agora"], 4)
lembretes = Cache(["python3", os.path.join(BIN, "lembrar.py"), "listar"], 30)
escuta = Cache(["systemctl", "--user", "is-active", "jarvis-escuta"], 5)
_briefing = {"pedido": 0.0}


def controles():
    """O que a aba Conversa mostra nos botões: volume, mudos, modo e se o "Ei Jarvis" está ligado."""
    vol, som_mudo = comandos.nivel(comandos.SAIDA)
    rs = reunioes()
    m = modo.estado()
    return {"volume": vol, "mudo": som_mudo, "pedindo": comandos.pedindo.locked(),
            "estados": {"escuta": escuta.get() == "active", "microfone-mudo": comandos.nivel(comandos.ENTRADA)[1],
                        "som-mudo": som_mudo, "reuniao-agora": bool(rs and rs[0]["agora"]),
                        "modo-reuniao": m["modo"] == "reuniao", "modo-foco": m["modo"] == "foco"}}


def painel_jarvis():
    return {"servicos": comandos.servicos(), "memoria": comandos.memoria(), "lembretes": comandos.lembretes()}


_controles = CacheFn(controles, 1)
_jarvis = CacheFn(painel_jarvis, 3)
_fila = CacheFn(comandos.fila, 8)
_playlists = CacheFn(comandos.playlists, 300)  # mudam pouco, e a lista inteira são várias páginas da API
_trabalho = CacheFn(comandos.trabalho, 5)


def agora_ou(cache):
    """O valor do cache; se ainda não tem (a primeira vez), calcula na hora."""
    v = cache.get()
    return cache.fn() if v is None else v


def cartoes():
    c = ler_json(CARTOES, {})
    velho = time.time() - (c.get("gerado_em") or 0) > BRIEFING_VELHO_S
    if velho and time.time() - _briefing["pedido"] > BRIEFING_VELHO_S:
        _briefing["pedido"] = time.time()
        subprocess.Popen(["python3", os.path.join(BIN, "briefing.py")], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    return c


def reunioes_do_dia():
    """Todas as reuniões de hoje, inclusive as que já passaram (a linha do tempo mostra o dia todo)."""
    hoje = dt.date.today().isoformat()
    evs = (ler_json(AGENDA, {}) or {}).get("eventos") or []
    return [{"titulo": e["titulo"], "inicio": e["inicio"], "fim": e["fim"]} for e in sorted(evs, key=lambda e: e["inicio"])
            if not e["dia_inteiro"] and e["inicio"][:10] == hoje]


def reunioes():
    """As reuniões de hoje daqui para frente, com a próxima primeiro."""
    agora = dt.datetime.now().astimezone()
    evs = (ler_json(AGENDA, {}) or {}).get("eventos") or []
    saida = []
    for e in sorted(evs, key=lambda e: e["inicio"]):
        if e["dia_inteiro"] or e["inicio"][:10] != agora.date().isoformat():
            continue
        if dt.datetime.fromisoformat(e["fim"]) > agora:
            saida.append({"hora": e["inicio"][11:16], "titulo": e["titulo"], "inicio": e["inicio"], "fim": e["fim"],
                          "agora": dt.datetime.fromisoformat(e["inicio"]) <= agora})
    return saida


def dados():
    e = ler_json(ESTADO, {}) or {}
    if e.get("validade") and time.time() - e.get("desde", 0) > e["validade"]:
        e = {"estado": "parado", "detalhe": ""}
    c = cartoes()
    return {
        "estado": e.get("estado", "parado"), "detalhe": e.get("detalhe", ""),
        "escuta": escuta.get() == "active",
        "clima": c.get("clima"), "noticias": c.get("noticias") or [], "melhorias": c.get("melhorias"),
        "ontem": c.get("ontem"), "futebol": c.get("futebol") or "",
        # o bom dia está falando: a tela vira apresentação (um assunto grande por vez)
        "palco": os.path.exists(PALCO) and time.time() - os.path.getmtime(PALCO) < 600,
        "mrs": c.get("mrs") or [], "reviews": c.get("reviews") or [], "tarefas": c.get("tarefas") or [],
        "reunioes": reunioes(), "dia": reunioes_do_dia(), "tocando": tocando.get(), "musica": musica.get(),
        "lembretes": [l for l in lembretes.get().splitlines() if l and not l.startswith("nenhum")],
        "controles": _controles.get(),
        "partida": PARTIDA,  # mudou: o serviço reiniciou, e a página se recarrega (token e HTML novos)
    }


class Pedido(http.server.BaseHTTPRequestHandler):
    def _responder(self, corpo, tipo, status=200):
        self.send_response(status)
        self.send_header("Content-Type", tipo)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(corpo)

    def _json(self, dado, status=200):
        self._responder(json.dumps(dado, ensure_ascii=False).encode(), "application/json; charset=utf-8", status)

    def _host_ok(self):
        if self.headers.get("Host", "") in HOSTS:
            return True
        self._responder(b"Host recusado.", "text/plain; charset=utf-8", 403)
        return False

    def do_GET(self):
        if not self._host_ok():
            return
        caminho = self.path.split("?", 1)[0]
        if caminho == "/nivel":
            self._json(nivel())
        elif caminho == "/dados":
            self._json(dados())
        elif caminho in ("/", "/index.html"):
            pagina = open(PAGINA, encoding="utf-8").read().replace("__TOKEN__", TOKEN)
            self._responder(pagina.encode(), "text/html; charset=utf-8")
        elif caminho == "/abas.js":
            self._responder(open(ABAS, "rb").read(), "text/javascript; charset=utf-8")
        elif caminho == "/botoes":
            self._json(comandos.ler_botoes()[0])
        elif caminho == "/conversa":
            self._json(comandos.conversa(40))
        elif caminho == "/rastro":
            self._json(_modulo("rastro").turnos(40))
        elif caminho == "/jarvis":
            self._json(agora_ou(_jarvis))
        elif caminho == "/musica":
            self._json({"fila": agora_ou(_fila), "playlists": agora_ou(_playlists)})
        elif caminho == "/trabalho":
            self._json(agora_ou(_trabalho))
        else:
            self.send_error(404)

    def _corpo(self):
        """O JSON do pedido, ou None. Só aceita application/json: formulário de outro site (que
        não precisa de preflight) nunca chega como JSON."""
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            return None
        try:
            tamanho = int(self.headers.get("Content-Length", 0))
            return json.loads(self.rfile.read(min(tamanho, CORPO_MAX)) or b"{}")
        except ValueError:
            return None

    def do_POST(self):
        if not self._host_ok():
            return
        origem = self.headers.get("Origin")
        if (origem and origem not in ORIGENS) or not hmac.compare_digest(self.headers.get("X-Jarvis-Token", ""), TOKEN):
            return self._json({"ok": False, "saida": "Pedido recusado: recarregue a tela."}, 403)
        corpo = self._corpo()
        if corpo is None or not isinstance(corpo, dict):
            return self._json({"ok": False, "saida": "Pedido mal formado."}, 400)
        caminho = self.path.split("?", 1)[0]
        if m := re.fullmatch(r"/botao/(\d+)", caminho):
            self._json(comandos.apertar(int(m[1])))
        elif m := re.fullmatch(r"/volume/(\d{1,3})", caminho):
            self._json(comandos.volume(int(m[1])))
        elif caminho == "/mudo":
            self._json(comandos.mudo())
        elif caminho == "/pedir":
            self._json(comandos.pedir(str(corpo.get("texto", "")), origem="tela"))
        elif caminho == "/servico/reiniciar":
            self._json(comandos.reiniciar(str(corpo.get("nome", ""))))
        elif caminho == "/memoria/esquecer":
            r = comandos.esquecer(str(corpo.get("fato", "")))
            _jarvis.quando = 0  # a lista muda: refaz no próximo pedido
            self._json(r)
        elif m := re.fullmatch(r"/midia/(\w+)", caminho):
            r = comandos.midia(m[1])
            musica.quando = _fila.quando = 0  # o cartão e a fila mudam: refaz no próximo pedido
            self._json(r)
        elif caminho == "/tocar":
            r = comandos.tocar(corpo.get("busca", ""))
            musica.quando = _fila.quando = 0
            self._json(r)
        elif caminho == "/playlist":
            r = comandos.tocar_playlist(str(corpo.get("nome", "")), agora_ou(_playlists))
            musica.quando = _fila.quando = 0
            self._json(r)
        elif caminho == "/descobrir":
            r = comandos.descobrir(corpo.get("base", ""))
            _fila.quando = 0
            self._json(r)
        elif caminho == "/abrir":
            self._json(comandos.abrir(str(corpo.get("tipo", "")), str(corpo.get("id", ""))))
        elif caminho == "/gitlab/atualizar":
            self._json(comandos.atualizar_gitlab())
        elif caminho == "/tarefa/criar":
            r = comandos.tarefa_criar(corpo.get("texto", ""), str(corpo.get("quando", "")))
            _trabalho.quando = 0
            self._json(r)
        elif caminho == "/tarefa/concluir":
            r = comandos.tarefa_concluir(str(corpo.get("nome", "")))
            _trabalho.quando = 0
            self._json(r)
        elif caminho == "/lembrete/cancelar":
            r = comandos.cancelar_lembrete(str(corpo.get("descricao", "")))
            _jarvis.quando = 0
            self._json(r)
        else:
            self.send_error(404)

    def log_message(self, *_):
        pass  # meio segundo por pedido: o log seria só ruído


def monitor_maior():
    """(x, y) do maior monitor ligado: com o notebook e um monitor externo, a tela abre no externo
    (no notebook, 768 px de altura, cabe menos)."""
    try:
        saida = subprocess.run(["xrandr", "--query"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    monitores = [tuple(map(int, m)) for m in re.findall(r" connected (?:primary )?(\d+)x(\d+)\+(\d+)\+(\d+)", saida)]
    if not monitores:
        return None
    w, h, x, y = max(monitores, key=lambda m: m[0] * m[1])
    return x, y


def abrir():
    pos = monitor_maior()
    onde = [f"--window-position={pos[0]},{pos[1]}"] if pos else []
    subprocess.Popen(["google-chrome", f"--app={ENDERECO}", *onde, "--start-fullscreen"], stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


DEMO = ["Bom dia, senhor. Todos os sistemas operacionais.",
        "Ontem o senhor ficou de revisar o MR duzentos e dezesseis.",
        "Agora faz vinte e dois graus em Belo Horizonte, com céu limpo.",
        "Hoje vai de dezenove a vinte e seis graus, com chance de chuva à tarde.",
        "A daily começa à uma e quarenta e cinco.",
        "No GitLab, o MR duzentos e dois tem threads esperando o senhor.",
        "Nas notícias, a pesquisa do segundo turno mostra empate técnico.",
        "A inteligência artificial muda o combate ao cibercrime.",
        "Quer ouvir alguma coisa? Posso tocar Queen ou uma playlist de eletrônica."]


def demo():
    """O modo palco com frases de exemplo: a mesma marca e o mesmo estado que o bom dia usa."""
    estado = _modulo("estado")
    os.makedirs(JV, exist_ok=True)
    open(PALCO, "w").close()
    try:
        import math
        import random
        for frase in DEMO:
            estado.marcar("falando", frase)
            # sem áudio na demo: uma curva de volume com cara de fala (sílabas subindo e descendo,
            # pausas entre palavras), para a esfera reagir como reage à voz de verdade
            niveis = [round(max(0.0, min(1.0, 0.55 + 0.4 * math.sin(i / 2.2) * random.uniform(0.6, 1.0)
                                          - (0.5 if i % 13 > 10 else 0))), 3) for i in range(60)]
            with open(NIVEL_VOZ + ".tmp", "w") as f:
                json.dump({"inicio": time.time(), "passo": 0.05, "niveis": niveis}, f)
            os.replace(NIVEL_VOZ + ".tmp", NIVEL_VOZ)
            time.sleep(3)
    finally:
        os.remove(PALCO)
        estado.marcar("parado")


if __name__ == "__main__":
    if sys.argv[1:] == ["abrir"]:
        abrir()
    elif sys.argv[1:] == ["demo"]:
        demo()
    else:
        def manter_fresco():
            """Clima (30 min) e notícias (1 h) sempre no cache: no "bom dia" eles não vão à internet."""
            while True:
                subprocess.run(["python3", os.path.join(BIN, "briefing.py")], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=60)
                time.sleep(900)

        threading.Thread(target=manter_fresco, daemon=True).start()
        http.server.ThreadingHTTPServer(("127.0.0.1", PORTA), Pedido).serve_forever()
