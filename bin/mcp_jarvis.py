#!/usr/bin/env python3
"""Servidor MCP do Jarvis: as mesmas ferramentas para o cérebro, o Claude Code e o Claude Desktop.

    mcp_jarvis.py            servidor por stdio (quem chama é o cliente MCP)
    mcp_jarvis.py --teste    confere que as ferramentas carregam e os scripts existem; sai 0 se ok

Cada ferramenta chama o script de sempre (tarefa.sh, editar-tarefa.py, acao.py...). A lógica
continua lá; aqui só tem nome, parâmetros com tipo e a montagem da linha de comando. Assim o
Claude preenche campos em vez de montar comando, e nenhum cliente precisa de regra de Bash.

Só biblioteca padrão, de propósito: o protocolo por stdio é JSON-RPC, uma mensagem por linha,
e o pacote `mcp` traria pydantic e meio segundo de import a cada sessão.

Registrar:
    claude mcp add --scope user jarvis -- ~/.claude/bin/mcp_jarvis.py
    Desktop: ~/.config/Claude/claude_desktop_config.json → mcpServers.jarvis.command
"""
import datetime as dt
import json
import os
import re
import subprocess
import sys

BIN = os.path.dirname(os.path.realpath(__file__))
CACHE = os.path.expanduser("~/.claude/cache")
VERSAO_PROTOCOLO = "2025-06-18"


def rodar(script, *args, limite=30):
    """Roda um script do Jarvis e devolve (texto, deu_erro)."""
    cmd = [os.path.join(BIN, script), *[str(a) for a in args]]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=limite, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return f"{script} passou de {limite} s e foi interrompido.", True
    except OSError as e:
        return f"não consegui rodar {script}: {e}", True
    texto = "\n".join(p for p in (r.stdout.strip(), r.stderr.strip()) if p)
    return texto or "feito.", r.returncode != 0


def carregar(nome):
    try:
        with open(os.path.join(CACHE, nome)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------- leituras do cache

def gitlab(_):
    g = carregar("gitlab.json")
    if not g:
        return "sem dados do GitLab (o gitlab.json não existe; o timer das 7h ou o 'atualiza o gitlab' gera).", True
    linhas = [f"GitLab de {g.get('gerado_em', '?')}" + (f" (erro na coleta: {g['erro']})" if g.get("erro") else "")]
    linhas.append("Meus MRs:")
    for m in g.get("meus_mrs") or []:
        sua_vez = sum(1 for t in m.get("minhas") or [] if t.get("sua_vez"))
        linhas.append(f"- MR !{m['iid']} {m['titulo']}: {m['threads_abertas']} thread(s) aberta(s), "
                      f"{sua_vez} esperando você. {m['url']}")
    if not g.get("meus_mrs"):
        linhas.append("- nenhum")
    linhas.append("Reviews para mim:")
    for r in g.get("reviews") or []:
        linhas.append(f"- MR !{r['iid']} {r['titulo']} ({r['papeis']}): {r['status']}. {r['url']}")
    if not g.get("reviews"):
        linhas.append("- nenhum")
    outros = [m for m in g.get("outros_mrs") or [] if any(t.get("aberta") for t in m.get("minhas") or [])]
    linhas.append("MRs de outras pessoas com thread minha aberta (me marcaram ou comentei):")
    for m in outros:
        linhas.append(f"- MR !{m['iid']} {m['titulo']} (de {m.get('autor', '?')}). {m['url']}")
        for t in m["minhas"]:
            if not t.get("aberta"):
                continue
            ultima = (t.get("notas") or [{}])[-1]
            corpo = " ".join((ultima.get("corpo") or "").split())
            linhas.append(f"  - thread {t['n']} ({t.get('origem', '')}){' — SUA VEZ' if t.get('sua_vez') else ''}: "
                          f"{ultima.get('autor', '?')}: {corpo[:300]}{'…' if len(corpo) > 300 else ''} {t['url']}")
    if not outros:
        linhas.append("- nenhum")
    return "\n".join(linhas), False


def agenda(args):
    a = carregar("agenda.json")
    if not a:
        return "sem agenda (o agenda.json não existe; o timer das 7h gera).", True
    hoje = dt.date.today()
    dias = max(1, min(int(args.get("dias") or 1), 7))
    fim = (hoje + dt.timedelta(days=dias)).isoformat()
    evs = [e for e in a.get("eventos") or [] if hoje.isoformat() <= e["inicio"][:10] < fim]
    if not evs:
        return f"nenhuma reunião nos próximos {dias} dia(s) (agenda de {a.get('gerado_em', '?')}).", False
    agora = dt.datetime.now().astimezone().isoformat()[:16]
    linhas = [f"Agora são {agora[11:16]}. Agenda (coletada em {a.get('gerado_em', '?')[:16].replace('T', ' ')}; "
              "reunião criada depois disso não aparece):"]
    for e in evs:
        marca = " (já passou)" if e["inicio"][:16] < agora else ""
        link = f" {e['link']}" if e.get("link") else ""
        linhas.append(f"- {e['inicio'][:16].replace('T', ' ')} {e['titulo']}{marca}{link}")
    return "\n".join(linhas), False


# ---------------------------------------------------------------- ações pelos scripts

def tarefas_listar(args):
    return rodar("editar-tarefa.py", "listar", *([args["busca"]] if args.get("busca") else []))


def tarefa_criar(args):
    cmd = []
    if args.get("pedido_por"):
        cmd += ["-p", args["pedido_por"]]
    if args.get("prazo"):
        cmd += ["-d", args["prazo"]]
    cmd += [args["texto"], args.get("quando") or "hoje", args.get("issue") or "", args.get("tag") or ""]
    return rodar("tarefa.sh", *cmd)


def tarefa_editar(args):
    acao = args["acao"]
    valor = args.get("valor")
    if acao in ("renomear", "data", "issue", "tag", "prazo") and not valor:
        return f"'{acao}' precisa de valor.", True
    return rodar("editar-tarefa.py", acao, args["tarefa"], *([valor] if valor and acao not in
                                                               ("concluir", "reabrir", "apagar") else []))


def lembrete(args):
    acao = args["acao"]
    if acao == "listar":
        return rodar("lembrar.py", "listar")
    if acao == "cancelar":
        return rodar("lembrar.py", "cancelar", args.get("texto") or "")
    if not args.get("quando") or not args.get("texto"):
        return f"'{acao}' precisa de quando e texto.", True
    extra = ["--comando"] if acao == "rotina" and args.get("e_comando") else []
    return rodar("lembrar.py", acao, args["quando"], *extra, args["texto"])


def memoria(args):
    acao = args["acao"]
    if acao != "listar" and not args.get("texto"):
        return f"'{acao}' precisa de texto.", True
    return rodar("memoria.py", acao, *([args["texto"]] if acao != "listar" else []))


def abrir(args):
    alvo = args["alvo"].strip()
    return rodar("acao.py", "apps") if alvo.lower() == "apps" else rodar("acao.py", "abrir", alvo)


def abrir_url(args):
    return rodar("acao.py", "url", args["url"])


def tocar(args):
    sufixo = {"youtube_music": " no youtube music", "youtube": " no youtube"}.get(args.get("onde") or "", "")
    return rodar("acao.py", "tocar", args["busca"] + sufixo, limite=60)


def descobrir_musicas(args):
    texto, erro = rodar("descoberta.py", args["base"], limite=90)
    # o descoberta.py loga o andamento com a hora na frente ("12:52:50 …"): só a frase final interessa
    linhas = [l for l in texto.splitlines() if not re.match(r"^\d\d:\d\d:\d\d ", l)]
    return "\n".join(linhas) or texto, erro


def midia(args):
    return rodar("acao.py", "agora") if args["acao"] == "agora" else rodar("acao.py", "midia", args["acao"])


def volume(args):
    return rodar("acao.py", "volume", *(["sistema"] if args.get("sistema") else []), args["nivel"])


def futebol(args):
    return rodar("fontes.py", "futebol", *([args["time"]] if args.get("time") else []))


def noticias(args):
    return rodar("fontes.py", "noticias", args["tema"])


# ---------------------------------------------------------------- SYDLE ONE (só leitura)
# Usa o `one` da skill sydle-one. Só subcomandos de leitura, argumentos validados um a um e
# nenhuma flag livre: pelo Jarvis não existe caminho para gravar no ONE (os hooks ficam desligados
# no cérebro, então a trava do --confirm do Claude Code não valeria aqui). Gravar é só no Claude Code.

ONE_PY = os.path.expanduser("~/.claude/skills/sydle-one/one.py")
ONE_HOST_PADRAO = "educacao-dev.sydle.one"
ONE_LEITURAS = ["classes", "search", "get", "methods", "relations", "history", "perm", "layout", "drafts",
                "script"]
ONE_SAIDA_MAX = 6000
ONE_SCRIPT_MAX = 30000
CLASSE_DAS_CLASSES = "000000000000000000000000"
CLASSE_DAS_EXTENSOES = "000000000000000000000901"
_ID = re.compile(r"^[0-9a-f]{24}$")
_METODO = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,80}$")
_HOST = re.compile(r"^[a-z0-9-]+\.sydle\.one$")
_URL = re.compile(r"^https://[a-z0-9-]+\.sydle\.one/view/[0-9a-f]{24}(/[0-9a-f]{24})?(/[\w./?=&%-]*)?$")
_CAMPOS = re.compile(r"^[\w.\[\]-]+(,[\w.\[\]-]+)*$")


def _one_json(host, *argv):
    """Roda uma leitura do `one` com --json e devolve (dados, erro)."""
    try:
        r = subprocess.run(["python3", ONE_PY, "--host", host, *argv, "--json"], capture_output=True, text=True,
                           timeout=60, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return None, "o ONE passou de 60 s."
    try:
        return json.loads(r.stdout), None
    except ValueError:
        return None, (r.stderr.strip() or r.stdout.strip() or "resposta vazia do ONE")[-800:]


def one_script(host, classe, metodo):
    """O código que roda quando o método é chamado: os scripts do método na classe, os interceptors
    das extensões para ele (rodam antes) e, se for _ext..., o método de extensão."""
    partes = []
    cls, erro = _one_json(host, "get", CLASSE_DAS_CLASSES, classe, "--fields", "name,identifier,methods")
    if erro:
        return f"não consegui ler a classe: {erro}", True
    nome_classe = cls.get("name") or cls.get("identifier") or classe
    if isinstance(nome_classe, dict):
        nome_classe = nome_classe.get("pt") or next(iter(nome_classe.values()), classe)
    for m in cls.get("methods") or []:
        if m.get("identifier") == metodo:
            scripts = [s for s in m.get("scripts") or [] if s]
            for i, s in enumerate(scripts):
                partes.append(f"=== script {i + 1} de {len(scripts)} do {metodo} na classe {nome_classe}\n{s}")
            if not scripts:
                partes.append(f"=== o {metodo} da classe {nome_classe} não tem script próprio (comportamento padrão da plataforma)")
    exts, erro = _one_json(host, "search", CLASSE_DAS_EXTENSOES, "--query",
                           json.dumps({"term": {"class._id": classe}}), "--size", "50",
                           "--fields", "name,interceptors,extensionMethods")
    if erro:
        partes.append(f"(não consegui ler as extensões da classe: {erro})")
    for e in (exts or {}).get("hits") or []:
        for it in e.get("interceptors") or []:
            if it.get("method") == metodo:
                corpo = "\n".join(s for s in it.get("script") or [] if s) or "(vazio)"
                partes.append(f"=== interceptor do {metodo} (roda ANTES do script da classe, order "
                              f"{it.get('order')}) na extensão \"{e.get('name')}\"\n{corpo}")
        for m in e.get("extensionMethods") or []:
            if m.get("identifier") == metodo:
                corpo = "\n".join(s for s in m.get("scripts") or [] if s) or "(vazio)"
                partes.append(f"=== método de extensão {metodo} na extensão \"{e.get('name')}\"\n{corpo}")
    if not partes:
        return (f"a classe {nome_classe} não tem método {metodo}, nem extensão com ele. "
                f"Use comando=methods para ver os nomes certos."), True
    texto = "\n\n".join(partes)
    if len(texto) > ONE_SCRIPT_MAX:
        texto = texto[:ONE_SCRIPT_MAX] + f"\n… (cortado em {ONE_SCRIPT_MAX} caracteres)"
    return texto, False


def one_consultar(args):
    cmd = args["comando"]
    if cmd not in ONE_LEITURAS:
        return f"'{cmd}' não é leitura. Pelo Jarvis só dá para consultar: {', '.join(ONE_LEITURAS)}.", True
    host = (args.get("host") or ONE_HOST_PADRAO).strip().lower()
    if not _HOST.match(host):
        return f"host inválido: {host} (esperado <org>.sydle.one).", True
    classe, objeto = args.get("class_id"), args.get("object_id")
    metodo, url = args.get("metodo"), args.get("url")
    for nome, valor in (("class_id", classe), ("object_id", objeto)):
        if valor and not _ID.match(valor):
            return f"{nome} inválido: {valor} (24 caracteres hexadecimais).", True
    if metodo and not _METODO.match(metodo):
        return f"método inválido: {metodo}.", True
    if url and not _URL.match(url):
        return "url inválida: precisa ser a tela de um objeto, https://<org>.sydle.one/view/<classe>/<objeto>/...", True

    if cmd == "script":
        if not classe or not metodo:
            return "script precisa de class_id e metodo (o identifier, ex.: _save).", True
        if not os.path.isfile(ONE_PY):
            return "a skill sydle-one não está instalada (~/.claude/skills/sydle-one).", True
        return one_script(host, classe, metodo)

    argv = ["--host", host, cmd]
    if cmd == "classes":
        termo = (args.get("texto") or "").strip()
        if not termo or termo.startswith("-"):
            return "classes precisa de 'texto' (o nome ou pedaço do nome da classe).", True
        argv.append(termo)
    elif url:
        argv += ["--url", url]
    elif not classe:
        return f"{cmd} precisa de class_id (ou url).", True
    else:
        argv.append(classe)
        if cmd in ("methods", "layout") and metodo:
            argv.append(metodo)
        elif cmd in ("get", "relations", "history", "perm", "drafts") and objeto:
            argv.append(objeto)
        elif cmd == "get":
            return "get precisa de object_id (ou url).", True
    if cmd == "perm" and metodo:
        argv += ["-m", metodo]
    if cmd == "search" and args.get("query"):
        try:
            json.loads(args["query"])
        except ValueError:
            return "query precisa ser JSON (filtro do Elasticsearch).", True
        argv += ["--query", args["query"]]
    if cmd in ("search", "get") and args.get("campos"):
        if not _CAMPOS.match(args["campos"]):
            return "campos inválidos: lista separada por vírgula, ex.: name,status.", True
        argv += ["--fields", args["campos"]]
    if cmd in ("search", "classes"):
        argv += ["--size", str(max(1, min(int(args.get("quantidade") or 10), 50)))]

    if any(a.startswith("--confirm") or a == "--allow-sydle-write" for a in argv):  # cinto e suspensório
        return "pelo Jarvis não se grava no ONE.", True
    if not os.path.isfile(ONE_PY):
        return "a skill sydle-one não está instalada (~/.claude/skills/sydle-one).", True
    try:
        r = subprocess.run(["python3", ONE_PY, *argv], capture_output=True, text=True, timeout=60,
                           stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return "o ONE passou de 60 s e a consulta foi interrompida.", True
    texto = "\n".join(p for p in (r.stdout.strip(), r.stderr.strip()) if p)
    # o aviso de versão do ONE vem em toda chamada e só atrapalha a resposta falada
    texto = re.sub(r"aviso: .*?revalida com o test_live\.py\.\n?", "", texto, flags=re.S).strip()
    if len(texto) > ONE_SAIDA_MAX:
        texto = texto[:ONE_SAIDA_MAX] + f"\n… (cortado em {ONE_SAIDA_MAX} caracteres)"
    return texto or "sem saída.", r.returncode != 0


# ---------------------------------------------------------------- catálogo

def texto(desc):
    return {"type": "string", "description": desc}


def opcoes(desc, valores):
    return {"type": "string", "description": desc, "enum": valores}


def ferramenta(nome, funcao, descricao, props=None, obrigatorios=(), so_leitura=False, destrutiva=False,
               externa=False):
    return nome, funcao, {
        "name": nome,
        "description": descricao,
        "inputSchema": {"type": "object", "properties": props or {}, "required": list(obrigatorios),
                        "additionalProperties": False},
        "annotations": {"readOnlyHint": so_leitura, "destructiveHint": destrutiva, "openWorldHint": externa},
    }


QUANDO = texto("hoje | amanha (próximo dia útil) | segunda..sexta | AAAA-MM-DD")

FERRAMENTAS = [
    ferramenta("tarefas_listar", tarefas_listar,
               "Lista as tarefas do quadro da semana (vault, 07 Tarefas), com data, issue e tag.",
               {"busca": texto("filtra por um pedaço do nome (opcional)")}, so_leitura=True),
    ferramenta("tarefa_criar", tarefa_criar,
               "Cria uma tarefa no quadro da semana. 'quando' é o dia em que ele vai fazer (a coluna); "
               "'prazo' é quando precisa estar pronto. Depois de criar, confirme o que e para quando.",
               {"texto": texto("o que fazer, curto"), "quando": QUANDO,
                "issue": texto("código da issue, ex.: MLH037260 (opcional)"),
                "tag": opcoes("cor do cartão (opcional)", ["codigo", "vault", "decisao", "pedido"]),
                "pedido_por": texto("quem pediu, quando for pedido de alguém (opcional)"),
                "prazo": texto("AAAA-MM-DD (opcional)")},
               ["texto"]),
    ferramenta("tarefa_editar", tarefa_editar,
               "Muda uma tarefa que já existe. 'tarefa' pode ser um pedaço do nome; se casar com mais de uma, "
               "nada muda e volta a lista de candidatas (pergunte qual). 'apagar' manda para a lixeira; "
               "para tarefa feita, use 'concluir' (o fechamento do dia colhe).",
               {"tarefa": texto("nome ou pedaço do nome da tarefa"),
                "acao": opcoes("o que mudar", ["renomear", "data", "concluir", "reabrir", "issue", "tag",
                                               "prazo", "apagar"]),
                "valor": texto("renomear: nome novo; data: " + QUANDO["description"] +
                               "; issue/tag/prazo: o valor, ou nenhuma/nenhum para limpar")},
               ["tarefa", "acao"], destrutiva=True),
    ferramenta("gitlab_pendencias", gitlab,
               "Meus MRs abertos (threads abertas e quantas esperam resposta minha) e os reviews atribuídos a mim, "
               "com o status. Vem do cache das 7h (ou do último 'atualiza o gitlab').", so_leitura=True),
    ferramenta("agenda", agenda,
               "Reuniões de hoje (e dos próximos dias, se pedir), com horário e link do Meet. Do cache das 7h.",
               {"dias": {"type": "integer", "minimum": 1, "maximum": 7, "description": "quantos dias a partir de hoje (padrão 1)"}},
               so_leitura=True),
    ferramenta("lembrete", lembrete,
               "Lembretes falados e rotinas (timers do systemd). em: 'quando' = 20m, 1h30m; as: 'quando' = 15:30; "
               "rotina: 'quando' no formato OnCalendar (Fri 17:00, Mon..Fri 09:00, *-*-01 10:00). 'texto' é o que vai "
               "ser falado na hora, escrito como lembrete curto. cancelar: 'texto' = trecho do lembrete.",
               {"acao": opcoes("o que fazer", ["em", "as", "rotina", "listar", "cancelar"]),
                "quando": texto("depende da ação (ver descrição)"), "texto": texto("o lembrete, ou o trecho para cancelar"),
                "e_comando": {"type": "boolean", "description": "rotina que roda um comando local do Jarvis "
                              "('toca lofi', 'volume 3') em vez de falar um lembrete"}},
               ["acao"]),
    ferramenta("memoria", memoria,
               "Memória permanente do Jarvis (o que ele pediu para lembrar). Fica em 00 Inbox/Jarvis - memória.md.",
               {"acao": opcoes("o que fazer", ["guardar", "esquecer", "listar"]),
                "texto": texto("guardar: o fato; esquecer: trecho das linhas a apagar")},
               ["acao"]),
    ferramenta("abrir", abrir,
               "Abre um app instalado ou um site conhecido pelo apelido ('obsidian', 'vs codium', 'gitlab'). "
               "Com alvo='apps', lista os apelidos.",
               {"alvo": texto("apelido do app ou site, ou 'apps'")}, ["alvo"]),
    ferramenta("abrir_url", abrir_url, "Abre um endereço http/https no navegador (ex.: o link de um MR).",
               {"url": texto("https://...")}, ["url"], externa=True),
    ferramenta("tocar", tocar,
               "Toca música, artista ou playlist (Spotify; YouTube Music se o Spotify falhar), ou um vídeo do YouTube.",
               {"busca": texto("o que tocar"),
                "onde": opcoes("só quando ele pedir um serviço", ["padrao", "youtube_music", "youtube"])},
               ["busca"], externa=True),
    ferramenta("descobrir_musicas", descobrir_musicas,
               "Modo descoberta: monta e toca no Spotify uma fila de ~25 músicas que ele ouviu pouco ou nunca, "
               "de muitos artistas, a partir de um gênero ou de uma música/artista. Use quando ele quer conhecer "
               "música nova ou diferente; para uma música certa, use tocar. Leva de 10 a 40 s.",
               {"base": texto("gênero, clima, música ou artista de partida, ex.: sertanejo raiz, Evidências")},
               ["base"], externa=True),
    ferramenta("midia", midia, "Controla o que está tocando, ou diz o que está tocando (agora).",
               {"acao": opcoes("comando", ["pausar", "continuar", "proxima", "anterior", "inicio", "agora"])},
               ["acao"]),
    ferramenta("volume", volume,
               "Muda o volume. Com o Spotify tocando muda o dele; sistema=true muda o do computador.",
               {"nivel": texto("mais | menos | muito mais | muito menos | maximo | minimo | metade | mudo | 0-10 | N%"),
                "sistema": {"type": "boolean", "description": "volume do computador em vez do player"}},
               ["nivel"]),
    ferramenta("futebol", futebol,
               "Placar ao vivo, último resultado ou próximo jogo (ESPN, instantâneo). Prefira à busca na web.",
               {"time": texto("time (padrão: o do local.env)")}, so_leitura=True, externa=True),
    ferramenta("noticias", noticias, "Manchetes das últimas 24 h sobre um tema (Google Notícias).",
               {"tema": texto("tema")}, ["tema"], so_leitura=True, externa=True),
    ferramenta("one_consultar", one_consultar,
               "Consulta o SYDLE ONE (padrão: educacao-dev) pela skill sydle-one, SÓ LEITURA. Fluxo comum: "
               "'classes' com o nome acha o class_id; depois 'search' conta e lista objetos (o total vem na "
               "saída), 'methods' lista os métodos (com metodo= detalha um), 'perm' diz o que ele pode chamar, "
               "'relations' mostra as ligações de um objeto, 'history' as versões, 'get' lê um objeto, "
               "'layout' a tela, 'drafts' os rascunhos, 'script' traz o CÓDIGO de um método (class_id + "
               "metodo): os scripts da classe e os interceptors de extensão, que rodam antes e também contam "
               "na lógica. Nome de classe se repete entre pacotes: prefira a do "
               "pacote Educação e não a DESCONTINUADO; se ficar ambíguo, pergunte. Não grava nada.",
               {"comando": opcoes("o que consultar", ONE_LEITURAS),
                "texto": texto("classes: nome ou pedaço do nome da classe"),
                "class_id": texto("id da classe (24 hex), saído de 'classes'"),
                "object_id": texto("id do objeto (24 hex), saído de 'search'"),
                "metodo": texto("script: identifier do método (ex.: _save); methods/layout: o método a "
                                "detalhar; perm: só esse método"),
                "url": texto("tela do objeto no ONE (https://<org>.sydle.one/view/...), no lugar dos ids"),
                "query": texto("search: filtro Elasticsearch em JSON, ex.: {\"term\":{\"status\":\"open\"}}"),
                "campos": texto("search/get: campos a mostrar, separados por vírgula, ex.: name,status"),
                "quantidade": {"type": "integer", "minimum": 1, "maximum": 50,
                               "description": "search/classes: quantos itens listar (padrão 10)"},
                "host": texto("outra org, ex.: sybox-dev.sydle.one (padrão educacao-dev.sydle.one)")},
               ["comando"], so_leitura=True, externa=True),
]
POR_NOME = {nome: funcao for nome, funcao, _ in FERRAMENTAS}

INSTRUCOES = ("Ferramentas do Jarvis, o assistente pessoal do Eduardo: quadro de tarefas do vault Obsidian, "
              "pendências do GitLab, agenda, lembretes, memória, música e volume do computador, e consulta "
              "só de leitura ao SYDLE ONE (one_consultar). Tarefas e lembretes são dele: crie ou mude só "
              "quando ele pedir.")


# ---------------------------------------------------------------- protocolo (JSON-RPC por stdio)

def responder(id_, resultado=None, erro=None):
    msg = {"jsonrpc": "2.0", "id": id_}
    msg.update({"error": erro} if erro else {"result": resultado})
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def chamar(params):
    nome, args = params.get("name"), params.get("arguments") or {}
    funcao = POR_NOME.get(nome)
    if not funcao:
        return {"content": [{"type": "text", "text": f"ferramenta desconhecida: {nome}"}], "isError": True}
    try:
        saida, erro = funcao(args)
    except (KeyError, ValueError, TypeError) as e:
        saida, erro = f"parâmetro faltando ou inválido: {e}", True
    return {"content": [{"type": "text", "text": saida}], "isError": erro}


def atender(msg):
    metodo, id_ = msg.get("method"), msg.get("id")
    if id_ is None:  # notificação (initialized, cancelled): não tem resposta
        return
    if metodo == "initialize":
        pedida = (msg.get("params") or {}).get("protocolVersion")
        responder(id_, {"protocolVersion": pedida or VERSAO_PROTOCOLO,
                        "capabilities": {"tools": {"listChanged": False}},
                        "serverInfo": {"name": "jarvis", "version": "1.0.0"},
                        "instructions": INSTRUCOES})
    elif metodo == "tools/list":
        responder(id_, {"tools": [d for _, _, d in FERRAMENTAS]})
    elif metodo == "tools/call":
        responder(id_, chamar(msg.get("params") or {}))
    elif metodo == "ping":
        responder(id_, {})
    else:
        responder(id_, erro={"code": -32601, "message": f"método não suportado: {metodo}"})


def servir():
    for linha in sys.stdin:
        linha = linha.strip()
        if not linha:
            continue
        try:
            msg = json.loads(linha)
        except ValueError:
            responder(None, erro={"code": -32700, "message": "JSON inválido"})
            continue
        for m in msg if isinstance(msg, list) else [msg]:
            atender(m)


def teste():
    faltando = [s for s in ("tarefa.sh", "editar-tarefa.py", "acao.py", "lembrar.py", "memoria.py", "fontes.py")
                if not os.access(os.path.join(BIN, s), os.X_OK)]
    if faltando:
        print("scripts faltando ou sem permissão de execução:", ", ".join(faltando))
        return 1
    print(f"{len(FERRAMENTAS)} ferramentas: " + ", ".join(POR_NOME))
    return 0


if __name__ == "__main__":
    sys.exit(teste() if "--teste" in sys.argv else servir())
