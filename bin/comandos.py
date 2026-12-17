#!/usr/bin/env python3
"""As ações que a tela (e o deck) podem pedir: uma lista fechada, sem comando livre.

A página nunca manda um comando: manda o número de um botão do deck.json, um número de volume,
um texto para o Jarvis ou o nome de um item que já está numa lista daqui (serviço, fato da
memória, lembrete). Quem decide o que roda é este arquivo.

    comandos.py servicos     o estado dos serviços do Jarvis (para conferir no terminal)
"""
import datetime as dt
import importlib.util
import json
import os
import re
import subprocess
import sys
import threading
import time

BIN = os.path.dirname(os.path.realpath(__file__))
BOTOES = os.path.expanduser("~/.config/jarvis/deck.json")
JV = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "jarvis")
CONVERSA = os.path.join(JV, "conversa.json")
DIARIO_CONVERSAS = os.path.expanduser("~/.local/share/jarvis/conversas")  # o jarvis.py grava, um arquivo por dia
ESPERA_S = 8      # depois disso o botão responde "rodando" e o comando segue sozinho
PEDIDO_S = 120    # o Claude buscando na web pode levar um minuto
PEDIDO_MAX = 500
SAIDA, ENTRADA = "@DEFAULT_AUDIO_SINK@", "@DEFAULT_AUDIO_SOURCE@"
# os serviços que a aba "Jarvis" mostra e pode reiniciar; nenhum outro nome passa
SERVICOS = ["jarvis-escuta", "jarvis-cerebro", "jarvis-fala", "jarvis-aec", "jarvis-spotifyd", "jarvis-tela",
            "jarvis-deck"]
ENV = dict(os.environ, PATH=os.path.expanduser("~/.local/bin") + ":/usr/local/bin:/usr/bin:/bin")

pedindo = threading.Lock()


def _modulo(nome):
    spec = importlib.util.spec_from_file_location(nome, os.path.join(BIN, f"{nome}.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------------------ botões (config/deck.json)
def ler_botoes():
    """As seções com um id em cada botão (a ordem no arquivo) e a versão, para a página saber
    quando se refazer. O comando não sai daqui: a página só vê rótulo e ícone."""
    try:
        secoes = json.load(open(BOTOES, encoding="utf-8"))
        versao = os.stat(BOTOES).st_mtime
    except (OSError, ValueError) as erro:
        return {"versao": 0, "secoes": [], "erro": f"deck.json: {erro}"}, []
    comandos, publico = [], []
    for s in secoes:
        itens = []
        for b in s.get("botoes", []):
            itens.append({"id": len(comandos), "rotulo": b["rotulo"], "icone": b.get("icone", ""),
                          "estado": b.get("estado", ""), "destaque": b.get("destaque", ""),
                          "tipo": b.get("tipo", "")})
            comandos.append([os.path.expanduser(p) for p in b["comando"]] if b.get("comando") else None)
        publico.append({"secao": s.get("secao", ""), "botoes": itens})
    return {"versao": versao, "secoes": publico}, comandos


def apertar(n):
    _, comandos = ler_botoes()
    if not 0 <= n < len(comandos) or not comandos[n]:
        return {"ok": False, "saida": "Esse botão não existe mais. A página vai se refazer."}
    try:
        p = subprocess.Popen(comandos[n], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             env=ENV, start_new_session=True)
    except OSError as erro:
        return {"ok": False, "saida": str(erro)}
    try:
        saida, _ = p.communicate(timeout=ESPERA_S)
    except subprocess.TimeoutExpired:
        threading.Thread(target=p.communicate, daemon=True).start()  # recolhe quando terminar
        return {"ok": True, "saida": "Rodando…"}
    linhas = [l for l in saida.strip().splitlines() if l.strip()]
    return {"ok": p.returncode == 0, "saida": linhas[-1] if linhas else ("Feito." if p.returncode == 0 else
                                                                          f"Saiu com {p.returncode}.")}


# ------------------------------------------------------------------ som
def nivel(no):
    """(volume em %, mudo) de uma saída ou entrada do PipeWire; (None, False) se não deu."""
    try:
        r = subprocess.run(["wpctl", "get-volume", no], capture_output=True, text=True, timeout=2).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None, False
    m = re.search(r"([\d.]+)", r)
    return (round(float(m[1]) * 100) if m else None), "MUTED" in r


def volume(n):
    """A barra mexe no volume do computador, sempre. O "volume" do acao.py, com o Spotify tocando,
    mexe no do Spotify: a barra mostraria um número e o som seria outro."""
    n = max(0, min(100, n))
    subprocess.run(["wpctl", "set-mute", SAIDA, "0"], check=False)
    subprocess.run(["wpctl", "set-volume", SAIDA, f"{n}%"], check=False)
    return {"ok": True, "saida": f"Volume em {n}%."}


def mudo():
    subprocess.run(["wpctl", "set-mute", SAIDA, "toggle"], check=False)
    return {"ok": True, "saida": "Som desligado." if nivel(SAIDA)[1] else "Som de volta."}


def microfone():
    """O mudo vale para a entrada padrão, que é a que o Meet usa. O microfone sem eco do Jarvis lê
    dela também, então o "Ei Jarvis" fica surdo junto, e é o esperado de um mudo."""
    subprocess.run(["wpctl", "set-mute", ENTRADA, "toggle"], check=False)
    return "Microfone mudo." if nivel(ENTRADA)[1] else "Microfone ligado."


# ------------------------------------------------------------------ conversa
def conversa(n=30):
    """As trocas de hoje (o diário de conversas do jarvis.py), as mais novas por último. Sem o
    diário, a conversa recente (conversa.json, só os últimos minutos)."""
    trocas = []
    try:
        with open(os.path.join(DIARIO_CONVERSAS, f"{dt.date.today()}.jsonl"), encoding="utf-8") as f:
            for l in f:
                try:
                    trocas.append(json.loads(l))
                except ValueError:
                    pass
    except OSError:
        try:
            trocas = json.load(open(CONVERSA))
        except (OSError, ValueError):
            return []
    return [{"quando": t["quando"], "voce": t["voce"], "jarvis": t["jarvis"]} for t in trocas[-n:]
            if "quando" in t and "voce" in t and "jarvis" in t]


def pedir(texto, origem="tela"):
    """O texto vai para o jarvis.py como se fosse falado depois de "Ei Jarvis". Um pedido por vez:
    dois jarvis.py juntos falariam um por cima do outro."""
    texto = " ".join(str(texto).split())[:PEDIDO_MAX]
    if not texto:
        return {"ok": False, "resposta": "Pedido vazio."}
    if not pedindo.acquire(blocking=False):
        return {"ok": False, "resposta": "Ainda estou no pedido anterior."}
    try:
        desde = time.time()
        try:
            r = subprocess.run(["python3", os.path.join(BIN, "jarvis.py"), f"Jarvis, {texto}"],
                               capture_output=True, text=True, timeout=PEDIDO_S,
                               env=dict(ENV, JARVIS_ORIGEM=origem))
        except subprocess.TimeoutExpired:
            return {"ok": False, "resposta": "Demorou demais. Se ele terminar, a resposta aparece na conversa."}
        novas = [t for t in conversa(5) if t["quando"] >= desde]
        if novas:
            return {"ok": True, "resposta": novas[-1]["jarvis"]}
        # música, volume e afins não entram na conversa: vale o que ele imprimiu, se imprimiu
        linhas = [l for l in r.stdout.strip().splitlines() if l.strip()]
        return {"ok": r.returncode == 0, "resposta": linhas[-1] if linhas else "Feito."}
    finally:
        pedindo.release()


# ------------------------------------------------------------------ serviços
def servicos():
    """[{nome, descricao, ativo, estado, desde}] dos serviços instalados (os não instalados ficam de fora)."""
    campos = "Id,LoadState,ActiveState,SubState,Description,ActiveEnterTimestamp"
    try:
        saida = subprocess.run(["systemctl", "--user", "show", "-p", campos, *[f"{s}.service" for s in SERVICOS]],
                               capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    lista = []
    for bloco in saida.strip().split("\n\n"):
        p = dict(l.split("=", 1) for l in bloco.splitlines() if "=" in l)
        if p.get("LoadState") != "loaded":
            continue
        desc = p.get("Description", "")
        lista.append({"nome": p["Id"].removesuffix(".service"),
                      "descricao": desc.split(" — ", 1)[1] if " — " in desc else desc,
                      "ativo": p.get("ActiveState") == "active",
                      "estado": f"{p.get('ActiveState', '')} ({p.get('SubState', '')})",
                      "desde": p.get("ActiveEnterTimestamp", "")})
    return lista


def reiniciar(nome):
    if nome not in SERVICOS:
        return {"ok": False, "saida": "Serviço desconhecido."}
    # solto, sem esperar: reiniciar a jarvis-tela derruba este processo no meio da resposta
    subprocess.Popen(["systemctl", "--user", "restart", f"{nome}.service"], stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    return {"ok": True, "saida": f"Reiniciando {nome}…"}


# ------------------------------------------------------------------ memória e lembretes
def memoria():
    return _modulo("memoria").fatos()


def esquecer(fato):
    """Só um fato que está na lista agora, pelo texto inteiro: nada de trecho solto apagando vários."""
    mem = _modulo("memoria")
    if fato not in mem.fatos():
        return {"ok": False, "saida": "Esse fato não está mais na memória."}
    fora = mem.esquecer(fato)
    return {"ok": bool(fora), "saida": "Esquecido." if fora else "Não consegui apagar."}


def lembretes():
    return [{"descricao": desc, "quando": quando.strftime("%d/%m %H:%M") if quando else ""}
            for _, desc, quando in _modulo("lembrar").listar()]


def cancelar_lembrete(descricao):
    lem = _modulo("lembrar")
    if descricao not in [d for _, d, _ in lem.listar()]:
        return {"ok": False, "saida": "Esse lembrete não existe mais."}
    feitos = lem.cancelar(descricao)
    return {"ok": bool(feitos), "saida": "Cancelado." if feitos else "Não consegui cancelar."}


# ------------------------------------------------------------------ música
# Na aba Música você está olhando a tela: tocar e playlist vão direto ao acao.py, sem o Jarvis falar.
# A descoberta passa pelo jarvis.py, que é onde ela mora (o Claude sugere, o Spotify acha).
MIDIA = {"anterior", "alternar", "proxima"}
BUSCA_MAX = 120


def _acao(*args, espera=30):
    try:
        r = subprocess.run(["python3", os.path.join(BIN, "acao.py"), *args], capture_output=True, text=True,
                           timeout=espera, env=ENV)
    except subprocess.TimeoutExpired:
        return {"ok": False, "saida": "Demorou demais."}
    linhas = [l for l in r.stdout.strip().splitlines() if l.strip()]
    return {"ok": r.returncode == 0, "saida": linhas[-1] if linhas else ("Feito." if r.returncode == 0 else "Não deu.")}


def midia(o_que):
    if o_que not in MIDIA:
        return {"ok": False, "saida": "Comando de mídia desconhecido."}
    return _acao("midia", o_que, espera=10)


def tocar(busca):
    busca = " ".join(str(busca).split())[:BUSCA_MAX]
    if not busca:
        return {"ok": False, "saida": "Diga o que tocar."}
    return _acao("tocar", busca)


def fila(n=10):
    """As próximas da fila do Spotify: [{titulo, artista, capa}]. [] sem Spotify."""
    sp = _modulo("spotify")
    if not sp.ligado():
        return []
    try:
        q = sp.api("GET", "/me/player/queue").get("queue") or []
    except sp.SemSpotify:
        return []
    saida = []
    for t in q[:n]:
        imagens = (t.get("album") or {}).get("images") or []
        saida.append({"titulo": t.get("name", ""), "artista": ", ".join(a["name"] for a in t.get("artists", [])[:2]),
                      "capa": imagens[-1]["url"] if imagens else ""})
    return saida


def playlists():
    """As suas playlists, sem a "Jarvis" (a fila que o próprio Jarvis monta)."""
    sp = _modulo("spotify")
    if not sp.ligado():
        return []
    try:
        return [p["nome"] for p in sp.playlists() if p["nome"] != sp.NOME_FILA]
    except sp.SemSpotify:
        return []


def tocar_playlist(nome, conhecidas):
    """Só uma playlist que está na lista que a página mostrou (conhecidas, do cache da tela)."""
    if nome not in conhecidas:
        return {"ok": False, "saida": "Essa playlist não está mais na lista."}
    return _acao("tocar", f"playlist {nome}")


def descobrir(base):
    base = " ".join(str(base).split())[:BUSCA_MAX]
    if not base:
        return {"ok": False, "resposta": "Diga um gênero ou uma música de partida."}
    return pedir(f"modo descoberta de {base}", origem="tela")


# ------------------------------------------------------------------ trabalho
GITLAB = os.path.expanduser("~/.claude/cache/gitlab.json")
AGENDA = os.path.expanduser("~/.claude/cache/agenda.json")


def _ler_json(caminho):
    try:
        return json.load(open(caminho, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _mr(m):
    """O MR para a aba Trabalho, com as suas threads abertas (no seu MR, todas; no dos outros, as que
    você abriu ou em que te marcaram). sua_vez: a última palavra não é sua."""
    threads = [{"n": t.get("n"), "local": t.get("local", ""), "sua_vez": bool(t.get("sua_vez"))}
               for t in m.get("minhas") or [] if isinstance(t, dict) and t.get("aberta")]
    return {"iid": m.get("iid"), "ref": m.get("ref", ""), "titulo": m.get("titulo", ""), "draft": bool(m.get("draft")),
            "issue": m.get("issue") or "", "autor": m.get("autor", ""), "threads": threads}


def _tarefas_mod():
    spec = importlib.util.spec_from_file_location("editar_tarefa", os.path.join(BIN, "editar-tarefa.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def tarefas_abertas():
    """As tarefas do quadro que não estão feitas, pela data: [{nome, dia, data, issue, tag, prazo}]."""
    t = _tarefas_mod()
    saida = []
    for caminho, nome in t.tarefas().items():
        try:
            cab, _ = t.ler(caminho)
        except (OSError, ValueError):
            continue
        g = lambda k: (re.search(rf"^{k}:[ \t]*(.*)$", cab, re.M) or [None, ""])[1].strip().strip('"')
        if g("feito") == "true":
            continue
        saida.append({"nome": nome, "dia": g("dia"), "data": g("data"), "issue": g("issue"),
                      "tag": g("tag"), "prazo": g("prazo")})
    return sorted(saida, key=lambda x: (x["data"] or "9999", x["nome"]))


def trabalho():
    g = _ler_json(GITLAB)
    hoje = dt.date.today().isoformat()
    eventos = [e for e in (_ler_json(AGENDA).get("eventos") or [])
               if not e.get("dia_inteiro") and str(e.get("inicio", ""))[:10] == hoje]
    return {"gerado_em": g.get("gerado_em"), "erro": g.get("erro"),
            "meus": [_mr(m) for m in g.get("meus_mrs") or []], "reviews": [_mr(m) for m in g.get("reviews") or []],
            "outros": [_mr(m) for m in g.get("outros_mrs") or []],
            "agenda": [{"id": e.get("id", ""), "titulo": e.get("titulo", ""), "inicio": e.get("inicio", ""),
                        "fim": e.get("fim", ""), "tem_link": bool(e.get("link"))}
                       for e in sorted(eventos, key=lambda e: e["inicio"])],
            "tarefas": tarefas_abertas()}


def abrir(tipo, ident):
    """Abre no navegador um link que já está nos dados: o MR pelo número, a reunião pelo id.
    A página nunca manda a URL."""
    url = None
    if tipo == "mr":
        g = _ler_json(GITLAB)
        url = next((m.get("url") for k in ("meus_mrs", "reviews", "outros_mrs") for m in g.get(k) or []
                    if str(m.get("iid")) == str(ident)), None)
    elif tipo == "thread":  # "280:2": a thread 2 do MR 280
        iid, _, n = str(ident).partition(":")
        g = _ler_json(GITLAB)
        url = next((t.get("url") for k in ("meus_mrs", "reviews", "outros_mrs") for m in g.get(k) or []
                    if str(m.get("iid")) == iid for t in m.get("minhas") or [] if str(t.get("n")) == n), None)
    elif tipo == "reuniao":
        url = next((e.get("link") for e in _ler_json(AGENDA).get("eventos") or [] if e.get("id") == ident), None)
    if not url or not re.match(r"^https://", url):
        return {"ok": False, "saida": "Não achei esse link."}
    subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return {"ok": True, "saida": "Abrindo no navegador."}


def atualizar_gitlab():
    subprocess.Popen([os.path.join(BIN, "atualiza.sh")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, env=ENV)
    return {"ok": True, "saida": "Atualizando o GitLab… leva uns segundos."}


def tarefa_criar(texto, quando):
    texto = " ".join(str(texto).split())[:200]
    if not texto:
        return {"ok": False, "saida": "Escreva a tarefa."}
    if quando not in ("hoje", "amanha"):
        return {"ok": False, "saida": "Quando: hoje ou amanhã."}
    try:
        r = subprocess.run([os.path.join(BIN, "tarefa.sh"), texto, quando], capture_output=True, text=True,
                           timeout=15, env=ENV)
    except subprocess.TimeoutExpired:
        return {"ok": False, "saida": "Demorou demais."}
    return {"ok": r.returncode == 0, "saida": "Tarefa criada." if r.returncode == 0 else (r.stderr.strip() or "Não deu.")}


def tarefa_concluir(nome):
    """Só uma tarefa aberta, pelo nome inteiro: o editar-tarefa acha pelo nome exato primeiro."""
    if nome not in [t["nome"] for t in tarefas_abertas()]:
        return {"ok": False, "saida": "Essa tarefa não está mais aberta."}
    try:
        r = subprocess.run(["python3", os.path.join(BIN, "editar-tarefa.py"), "concluir", nome],
                           capture_output=True, text=True, timeout=15, env=ENV)
    except subprocess.TimeoutExpired:
        return {"ok": False, "saida": "Demorou demais."}
    return {"ok": r.returncode == 0, "saida": "Concluída." if r.returncode == 0 else (r.stdout.strip() or "Não deu.")}


if __name__ == "__main__":
    if sys.argv[1:] == ["servicos"]:
        for s in servicos():
            print(f"{'●' if s['ativo'] else '○'} {s['nome']:16} {s['estado']:22} {s['descricao']}")
    else:
        sys.exit(__doc__)
