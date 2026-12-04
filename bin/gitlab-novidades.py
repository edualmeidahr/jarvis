#!/usr/bin/env python3
"""Avisa, falando, quando uma thread do GitLab passou a esperar resposta sua.

    gitlab-novidades.py ANTES.json DEPOIS.json    compara dois retratos do gitlab.json
    gitlab-novidades.py --mostrar ANTES DEPOIS    só imprime o que falaria

O manha-vigia.sh atualiza o GitLab a cada 10 min durante o dia (com VPN) e chama este script
com o retrato de antes e o de agora. Thread nova "sua vez" (alguém respondeu ou te marcou)
vira uma frase curta e uma bolha. É a proatividade da Alexa com hora certa: o falar.py já não
fala com o "não perturbe" ligado, e o modo reunião e o foco ligam o "não perturbe".
"""
import json
import os
import subprocess
import sys

BIN = os.path.dirname(os.path.abspath(__file__))


def carregar(caminho):
    try:
        return json.load(open(caminho))
    except (OSError, ValueError):
        return {}


def esperando_voce(retrato):
    """{chave da thread: (iid do MR, título, de quem é o MR)} das threads em que é a sua vez."""
    vez = {}
    for grupo, de_quem in (("meus_mrs", "seu"), ("outros_mrs", "outro")):
        for mr in retrato.get(grupo) or []:
            for t in mr.get("minhas") or []:
                if t.get("sua_vez"):
                    chave = t.get("url") or f"{mr.get('url')}#{t.get('n')}"
                    vez[chave] = (mr["iid"], mr.get("titulo", ""), de_quem)
    return vez


def frase(novas):
    """"Responderam sua thread no MR 266." / "Há 3 threads novas esperando você: no MR 266 e no MR 265." """
    mrs = sorted({iid for iid, _, _ in novas.values()})
    lista = " e no ".join(f"MR {i}" for i in mrs)
    if len(novas) == 1:
        return f"Responderam uma thread sua no {lista}."
    return f"Há {len(novas)} threads novas esperando você: no {lista}."


def main():
    args = [a for a in sys.argv[1:] if a != "--mostrar"]
    if len(args) != 2:
        print(__doc__.strip().splitlines()[2], file=sys.stderr)
        return 2
    antes, depois = carregar(args[0]), carregar(args[1])
    if not antes or depois.get("erro") or antes.get("erro"):
        return 0  # sem retrato bom dos dois lados, toda thread pareceria nova
    agora = esperando_voce(depois)
    novas = {k: v for k, v in agora.items() if k not in esperando_voce(antes)}
    if not novas:
        return 0
    texto = frase(novas)
    if "--mostrar" in sys.argv:
        print(texto)
        return 0
    titulos = "\n".join(sorted({f"MR {i}: {t}" for i, t, _ in novas.values()}))
    subprocess.run([sys.executable, os.path.join(BIN, "bolha.py"), "--importante", texto, titulos], check=False)
    subprocess.run([sys.executable, os.path.join(BIN, "falar.py"), texto], check=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
