#!/usr/bin/env python3
"""O rastro dos pedidos: o que ele ouviu, como entendeu, o que respondeu e se ouviu a continuação.

    rastro.py          os últimos pedidos, um por bloco (para ler no terminal)

A aba "Jarvis" da tela mostra isto. Antes, achar por que ele "não ouviu" pedia ler o escuta.log,
o voz.log e o conversa.json juntos (em 17/12: ouviu "Modo descoberto", o pedido foi para o
Claude, e a continuação foi pulada porque tinha música tocando).

Quem grava, cada um no seu momento:
- jarvis.py: "pedido" (texto, tipo, origem) logo depois de reconhecer, e "resposta" no notificar;
- escuta.py: "continuacao" (ouvindo ou pulada, e o motivo) e "silencio" (acordou e ninguém falou).

Uma linha JSON por evento em $XDG_RUNTIME_DIR/jarvis/rastro.jsonl (some no reinício, como o resto
do estado). O arquivo é cortado para as últimas MAX_LINHAS de vez em quando.
"""
import json
import os
import sys
import time

ARQUIVO = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "jarvis", "rastro.jsonl")
MAX_LINHAS = 600
CORTAR_ACIMA = 200_000  # bytes: passou disso, fica só o fim


def registrar(evento, **campos):
    """Nunca derruba quem chamou: o rastro é diagnóstico, não pode virar o problema."""
    try:
        os.makedirs(os.path.dirname(ARQUIVO), exist_ok=True)
        linha = json.dumps({"quando": time.time(), "evento": evento, **campos}, ensure_ascii=False)
        with open(ARQUIVO, "a", encoding="utf-8") as f:
            f.write(linha + "\n")
        if os.path.getsize(ARQUIVO) > CORTAR_ACIMA:
            _cortar()
    except OSError:
        pass


def _cortar():
    linhas = open(ARQUIVO, encoding="utf-8").readlines()[-MAX_LINHAS:]
    tmp = f"{ARQUIVO}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.writelines(linhas)
    os.replace(tmp, ARQUIVO)


def eventos():
    try:
        linhas = open(ARQUIVO, encoding="utf-8").readlines()[-MAX_LINHAS:]
    except OSError:
        return []
    saida = []
    for l in linhas:
        try:
            saida.append(json.loads(l))
        except ValueError:
            pass  # linha cortada no meio por dois processos escrevendo juntos
    return saida


def turnos(n=30):
    """Os eventos agrupados por pedido, o mais novo primeiro. A resposta e a decisão da continuação
    vão para o último pedido antes delas; o silêncio sem pedido vira uma linha sozinha."""
    lista = []
    for e in eventos():
        tipo = e.get("evento")
        if tipo == "pedido":
            lista.append({"quando": e["quando"], "texto": e.get("texto", ""), "tipo": e.get("tipo", ""),
                          "origem": e.get("origem", "voz"), "resposta": None, "pergunta": False,
                          "continuacao": None, "motivo": ""})
        elif tipo == "resposta" and lista and lista[-1]["resposta"] is None:
            lista[-1]["resposta"] = e.get("resposta", "")
            lista[-1]["pergunta"] = bool(e.get("pergunta"))
        elif tipo == "continuacao" and lista and lista[-1]["continuacao"] is None:
            lista[-1]["continuacao"] = e.get("decisao", "")
            lista[-1]["motivo"] = e.get("motivo", "")
        elif tipo == "silencio":
            # a continuação que ninguém respondeu completa o pedido; o "Ei Jarvis" sem fala vira linha
            if e.get("contexto") == "continuacao" and lista and lista[-1]["continuacao"] == "ouvindo":
                lista[-1]["continuacao"], lista[-1]["motivo"] = "sem resposta", "ninguém falou a tempo"
            else:
                lista.append({"quando": e["quando"], "texto": "", "tipo": "silencio", "origem": "voz",
                              "resposta": None, "pergunta": False, "continuacao": None,
                              "motivo": e.get("motivo", "acordou e ninguém falou")})
    return lista[::-1][:n]


if __name__ == "__main__":
    for t in turnos(int(sys.argv[1]) if sys.argv[1:] and sys.argv[1].isdigit() else 10)[::-1]:
        hora = time.strftime("%H:%M:%S", time.localtime(t["quando"]))
        print(f"{hora} [{t['origem']}] {t['texto'] or '—'} → {t['tipo']}")
        if t["resposta"]:
            print(f"    resposta{' (pergunta)' if t['pergunta'] else ''}: {t['resposta'][:140]}")
        if t["continuacao"] or t["motivo"]:
            print(f"    continuação: {t['continuacao'] or '—'} {('· ' + t['motivo']) if t['motivo'] else ''}")
