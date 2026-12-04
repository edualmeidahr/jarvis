#!/usr/bin/env bash
# Vigia da rotina da manhã. O sydle-manha.timer chama a cada 2 min nos dias úteis, das 7h às 20h.
#
# O GitLab só responde pela VPN, e a VPN pode entrar bem depois das 7h (a máquina liga tarde,
# ou você conecta só depois). O timer antigo rodava uma vez às 7h, tentava 6 vezes em 15 min
# e desistia: em 04/12 ficou "failed" e o painel só atualizou quando alguém rodou na mão.
#
# Regras:
#   - já teve um run completo hoje (manha-ok-<dia>, gravado pelo manha.sh) → nada a fazer;
#   - primeira vez do dia → roda mesmo sem VPN: rolagem e agenda não dependem dela;
#   - depois disso, roda de novo assim que a VPN aparecer, no máximo uma vez a cada 10 min.
#
#   manha-vigia.sh --vpn    só diz se a VPN está ligada (para testar)
set -uo pipefail

BIN="$HOME/.claude/bin"
CACHE="$HOME/.claude/cache"
PATH="$HOME/.local/bin:$PATH"
hoje=$(date +%F)
tentou="$CACHE/manha-tentou-$hoje"

vpn_ligada() {
  local url host ip
  url=$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import config; print(config.get("GITLAB_URL"))' "$BIN")
  host=${url#*://}; host=${host%%/*}
  [ -n "$host" ] || return 1
  ip=$(getent ahostsv4 "$host" | awk 'NR==1 {print $1}')
  [ -n "$ip" ] || return 1
  # o GitLab tem endereço público, mas só aceita quem chega pela VPN: o caminho até ele
  # tem de passar por uma interface de túnel (tun0 hoje)
  ip route get "$ip" 2>/dev/null | grep -qE ' dev (tun|tap|wg|ppp|vpn)[^ ]*' || return 1
  curl -s -o /dev/null --max-time 5 "$url"  # respondeu, com qualquer código HTTP
}

if [ "${1:-}" = "--vpn" ]; then
  vpn_ligada && echo "VPN ligada" || { echo "VPN desligada"; exit 1; }
  exit 0
fi

if [ -e "$CACHE/manha-ok-$hoje" ]; then
  # o dia já começou: de 10 em 10 min, com VPN, só o GitLab de novo. Thread que passou a esperar
  # você vira aviso falado (gitlab-novidades.py), em vez de esperar o bom dia de amanhã
  vigia="$CACHE/gitlab-vigia"
  [ -n "$(find "$vigia" -mmin -10 2>/dev/null)" ] && exit 0
  vpn_ligada || exit 0
  exec 9>"$CACHE/manha.lock"
  flock -n 9 || exit 0
  touch "$vigia"
  cp "$CACHE/gitlab.json" "$CACHE/gitlab-antes.json" 2>/dev/null || exit 0
  python3 "$BIN/gitlab.py" && python3 "$BIN/gitlab-novidades.py" "$CACHE/gitlab-antes.json" "$CACHE/gitlab.json"
  exit 0
fi

if [ -e "$tentou" ]; then
  vpn_ligada || exit 0
  # o GitLab caiu com a VPN de pé: não vira um run a cada 2 min
  [ -n "$(find "$tentou" -mmin -10)" ] && exit 0
fi

# mesma trava do atualiza.sh: se você apertou Ctrl+Alt+M agora, este espera a próxima volta
exec 9>"$CACHE/manha.lock"
flock -n 9 || exit 0

touch "$tentou"
find "$CACHE" -maxdepth 1 -name 'manha-tentou-*' ! -name "manha-tentou-$hoje" -delete 2>/dev/null
"$BIN/manha.sh"
exit 0  # falha é esperada sem VPN; a próxima volta do timer tenta de novo
