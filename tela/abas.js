// As abas da tela: Início (a de sempre, no index.html), Conversa e Jarvis.
// Servido pelo bin/tela.py em /abas.js. As ações vão por POST com o token que a página recebe no
// HTML (ver o começo do tela.py: por que o token, o Host e o Origin).
(() => {
  const TOKEN = document.querySelector('meta[name="jarvis-token"]').content;
  const OCIOSO_S = 90;          // sem mexer por isso, fora do Início: volta para o Início
  const CURSOR_S = 4;           // no Início, o ponteiro some depois disso parado
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const hhmm = (t) => new Date(t * 1000).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
  const trocar = (el, html) => { if (el.innerHTML !== html) el.innerHTML = html; };

  let aba = "inicio", ultimoUso = Date.now(), partida = null, esperando = null;

  // ---------------------------------------------------------------- ações
  async function acao(caminho, corpo = {}) {
    try {
      const r = await fetch(caminho, { method: "POST", headers: { "Content-Type": "application/json", "X-Jarvis-Token": TOKEN },
                                       body: JSON.stringify(corpo) });
      if (r.status === 403) { avisar("A tela reiniciou. Recarregando…", true); setTimeout(() => location.reload(), 800); return null; }
      return await r.json();
    } catch (e) {
      avisar("Sem resposta da tela. O serviço pode estar reiniciando.", true);
      return null;
    }
  }

  let avisoAte = 0;
  function avisar(texto, erro = false) {
    const el = $("aviso");
    el.textContent = texto;
    el.classList.toggle("erro", erro);
    el.classList.add("mostra");
    avisoAte = Date.now() + 2800;
    setTimeout(() => { if (Date.now() >= avisoAte) el.classList.remove("mostra"); }, 3000);
  }

  // botão que apaga algo: o primeiro clique pede confirmação, o segundo (em até 3 s) faz
  function confirmar(botao) {
    if (botao.classList.contains("confirmar")) return true;
    const antes = botao.textContent;
    botao.classList.add("confirmar");
    botao.textContent = "Confirmar?";
    setTimeout(() => { botao.classList.remove("confirmar"); botao.textContent = antes; }, 3000);
    return false;
  }

  // ---------------------------------------------------------------- abas
  function irPara(nova, focar = false) {
    if (!["inicio", "conversa", "jarvis"].includes(nova)) return;
    aba = nova;
    document.body.dataset.aba = nova;
    try { sessionStorage.setItem("jarvis-aba", nova); } catch (e) { /* sem storage: só não lembra a aba */ }
    document.querySelectorAll(".abas button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.aba === nova)));
    if (nova === "conversa") { buscarConversa(true); buscarBotoes(); if (focar) setTimeout(() => $("pedido").focus(), 0); }
    if (nova === "jarvis") { buscarRastro(); buscarJarvis(); }
  }
  document.body.dataset.aba = "inicio";
  document.querySelectorAll(".abas button").forEach((b) => b.addEventListener("click", () => irPara(b.dataset.aba)));

  const digitando = () => ["INPUT", "TEXTAREA"].includes(document.activeElement?.tagName);
  document.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === "Escape") { if (digitando()) document.activeElement.blur(); else irPara("inicio"); return; }
    if (digitando()) return;
    if (e.key === "1") irPara("inicio");
    else if (e.key === "2") irPara("conversa");
    else if (e.key === "3") irPara("jarvis");
    else if (e.key === "/") { e.preventDefault(); irPara("conversa", true); }
  });

  // uso: qualquer mexida conta; o ponteiro some no Início parado
  const usou = () => { ultimoUso = Date.now(); if (document.body.dataset.ocioso === "1") document.body.dataset.ocioso = "0"; };
  ["mousemove", "mousedown", "keydown", "wheel", "touchstart"].forEach((ev) => document.addEventListener(ev, usou, { passive: true }));
  setInterval(() => {
    const parado = (Date.now() - ultimoUso) / 1000;
    document.body.dataset.ocioso = aba === "inicio" && parado > CURSOR_S ? "1" : "0";
    // fora do Início, sem uso: volta. Não volta com pedido em andamento nem com texto digitado
    if (aba !== "inicio" && parado > OCIOSO_S && !esperando && !$("pedido").value.trim()) irPara("inicio");
  }, 1000);

  // chamado pelo desenhar() do index.html a cada /dados
  window.aoDados = (d) => {
    if (partida === null) partida = d.partida;
    else if (d.partida && d.partida !== partida) location.reload();  // serviço reiniciou: token e página novos
    if (d.palco && aba !== "inicio") irPara("inicio");                // o bom dia começou: a apresentação manda
    if (d.controles) desenharControles(d.controles);
  };

  // ---------------------------------------------------------------- conversa
  const SUGESTOES = ["Bom dia", "O que tenho pra hoje?", "Pendências do GitLab", "Modo descoberta de rock",
                     "Quais as notícias?", "Vai chover amanhã?"];
  $("sugestoes").innerHTML = SUGESTOES.map((s) => `<button type="button">${esc(s)}</button>`).join("");
  $("sugestoes").addEventListener("click", (e) => { if (e.target.tagName === "BUTTON") enviar(e.target.textContent); });

  let trocas = [];
  async function buscarConversa(rolar = false) {
    try { trocas = await (await fetch("/conversa", { cache: "no-store" })).json(); } catch (e) { return; }
    desenharConversa(rolar);
  }

  function desenharConversa(rolar) {
    const caixa = $("falas-rolagem");
    const noFim = caixa.scrollHeight - caixa.scrollTop - caixa.clientHeight < 40;
    let html = trocas.map((t) =>
      `<div class="bal voce"><small>Você · ${hhmm(t.quando)}</small>${esc(t.voce)}</div>` +
      `<div class="bal jarvis"><small>Jarvis</small>${esc(t.jarvis)}</div>`).join("");
    if (esperando) html += `<div class="bal voce"><small>Você · agora</small>${esc(esperando)}</div><div class="bal jarvis esperando">Pensando…</div>`;
    if (!html) html = `<div class="vazio-texto">Nenhuma conversa hoje.<br>Escreva um pedido abaixo ou diga “Ei Jarvis”.</div>`;
    trocar($("falas"), html);
    $("conversa-etq").textContent = `${trocas.length} ${trocas.length === 1 ? "troca" : "trocas"}`;
    if (rolar || noFim) caixa.scrollTop = caixa.scrollHeight;
  }

  async function enviar(texto) {
    texto = texto.trim();
    if (!texto || esperando) return;
    esperando = texto;
    $("pedido").value = "";
    $("enviar").disabled = true;
    desenharConversa(true);
    const r = await acao("/pedir", { texto });
    esperando = null;
    $("enviar").disabled = false;
    await buscarConversa(true);
    // música, volume e afins não entram na conversa: a resposta aparece no aviso
    if (r && !trocas.some((t) => t.jarvis === r.resposta)) avisar(r.resposta, !r.ok);
  }
  $("envio").addEventListener("submit", (e) => { e.preventDefault(); enviar($("pedido").value); });

  // ---------------------------------------------------------------- controles
  let versaoBotoes = null, mexendoVolume = false;
  async function buscarBotoes() {
    let b;
    try { b = await (await fetch("/botoes", { cache: "no-store" })).json(); } catch (e) { return; }
    if (b.versao === versaoBotoes) return;
    versaoBotoes = b.versao;
    $("botoes").innerHTML = (b.erro ? `<div class="vazio-texto">${esc(b.erro)}</div>` : "") + b.secoes.map((s) =>
      `<div class="secao-botoes"><small>${esc(s.secao)}</small><div class="grade">${s.botoes.map((x) =>
        `<button type="button" class="botao" data-id="${x.id}" data-tipo="${esc(x.tipo)}" data-estado="${esc(x.estado)}" data-destaque="${esc(x.destaque)}">` +
        `<span aria-hidden="true">${esc(x.icone)}</span>${esc(x.rotulo)}</button>`).join("")}</div></div>`).join("");
  }

  $("botoes").addEventListener("click", async (e) => {
    const b = e.target.closest(".botao");
    if (!b || b.classList.contains("ocupado")) return;
    if (b.dataset.tipo === "pedir") { $("pedido").focus(); return; }
    b.classList.add("ocupado");
    const r = await acao(`/botao/${b.dataset.id}`);
    b.classList.remove("ocupado");
    if (r) { avisar(r.saida, !r.ok); if (/não existe mais/.test(r.saida)) { versaoBotoes = null; buscarBotoes(); } }
  });

  function desenharControles(c) {
    const vol = $("volume");
    if (!mexendoVolume && c.volume != null && document.activeElement !== vol) vol.value = c.volume;
    $("volume-num").textContent = c.mudo ? "mudo" : `${mexendoVolume ? vol.value : c.volume ?? "—"}%`;
    $("mudo").textContent = c.mudo ? "🔇" : "🔊";
    document.querySelectorAll("#botoes .botao").forEach((b) => {
      b.classList.toggle("ligado", !!(b.dataset.estado && c.estados[b.dataset.estado]));
      b.classList.toggle("destaque", !!(b.dataset.destaque && c.estados[b.dataset.destaque]));
    });
  }

  $("volume").addEventListener("input", () => { mexendoVolume = true; $("volume-num").textContent = `${$("volume").value}%`; });
  $("volume").addEventListener("change", async () => {
    await acao(`/volume/${$("volume").value}`);
    mexendoVolume = false;
  });
  $("mudo").addEventListener("click", async () => { const r = await acao("/mudo"); if (r) avisar(r.saida); });

  // ---------------------------------------------------------------- jarvis
  const ORIGEM = { voz: "🎙", tela: "⌨", deck: "📱" };
  function continuacao(t) {
    if (!t.continuacao) return "";
    if (t.continuacao === "ouvindo") return `<div class="cont bom">Ouviu a continuação${t.motivo ? ` · ${esc(t.motivo)}` : ""}</div>`;
    if (t.continuacao === "pulada") return `<div class="cont ruim">Não ouviu a continuação · ${esc(t.motivo)}</div>`;
    return `<div class="cont">Continuação ${esc(t.continuacao)}${t.motivo ? ` · ${esc(t.motivo)}` : ""}</div>`;
  }

  async function buscarRastro() {
    let lista;
    try { lista = await (await fetch("/rastro", { cache: "no-store" })).json(); } catch (e) { return; }
    $("rastro-etq").textContent = `${lista.length} ${lista.length === 1 ? "evento" : "eventos"}`;
    trocar($("rastro"), lista.length ? lista.map((t) => t.tipo === "silencio"
      ? `<li class="silencio"><div class="linha1"><span class="hora">${hhmm(t.quando)}</span><span class="disse">${esc(t.motivo)}</span></div></li>`
      : `<li><div class="linha1"><span class="hora">${hhmm(t.quando)}</span><span title="${esc(t.origem)}">${ORIGEM[t.origem] || "•"}</span>` +
        `<span class="disse">${esc(t.texto)}</span><span class="etiqueta">${esc(t.tipo)}</span></div>` +
        (t.resposta ? `<div class="resp">${t.pergunta ? "❓ " : ""}${esc(t.resposta)}</div>` : "") + continuacao(t) + `</li>`).join("")
      : `<li class="silencio"><div class="linha1"><span class="disse">Nenhum pedido registrado ainda. O rastro fica na memória e recomeça quando o computador reinicia.</span></div></li>`);
  }

  async function buscarJarvis() {
    let j;
    try { j = await (await fetch("/jarvis", { cache: "no-store" })).json(); } catch (e) { return; }
    const ativos = j.servicos.filter((s) => s.ativo).length;
    $("servicos-titulo").textContent = `${ativos} de ${j.servicos.length} rodando`;
    trocar($("servicos"), j.servicos.map((s) =>
      `<li><i class="ponto ${s.ativo ? "ok" : /failed/.test(s.estado) ? "falha" : ""}"></i>` +
      `<span class="txt" title="${esc(s.descricao)} · ${esc(s.estado)}"><b>${esc(s.nome.replace(/^jarvis-/, ""))}</b> · ${esc(s.descricao)}</span>` +
      `<button type="button" class="mini-botao" data-reiniciar="${esc(s.nome)}">Reiniciar</button></li>`).join(""));
    trocar($("memoria"), j.memoria.length ? j.memoria.map((f) =>
      `<li><span class="txt" title="${esc(f)}">${esc(f)}</span><button type="button" class="mini-botao" data-esquecer="${esc(f)}">Esquecer</button></li>`).join("")
      : `<li><span class="txt">Nada guardado. Diga “lembra que…”.</span></li>`);
    trocar($("lembretes-lista"), j.lembretes.length ? j.lembretes.map((l) =>
      `<li><span class="txt" title="${esc(l.descricao)}"><b>${esc(l.quando)}</b> ${esc(l.descricao)}</span>` +
      `<button type="button" class="mini-botao" data-cancelar="${esc(l.descricao)}">Cancelar</button></li>`).join("")
      : `<li><span class="txt">Nenhum lembrete nem rotina.</span></li>`);
  }

  document.querySelector(".aba-jarvis").addEventListener("click", async (e) => {
    const b = e.target.closest(".mini-botao");
    if (!b) return;
    let r = null;
    if (b.dataset.reiniciar) r = await acao("/servico/reiniciar", { nome: b.dataset.reiniciar });
    else if (b.dataset.esquecer) { if (!confirmar(b)) return; r = await acao("/memoria/esquecer", { fato: b.dataset.esquecer }); }
    else if (b.dataset.cancelar) { if (!confirmar(b)) return; r = await acao("/lembrete/cancelar", { descricao: b.dataset.cancelar }); }
    if (r) { avisar(r.saida, !r.ok); setTimeout(buscarJarvis, 1500); }
  });

  // recarregou (serviço reiniciado): volta para a aba em que estava
  try { const antes = sessionStorage.getItem("jarvis-aba"); if (antes && antes !== "inicio") irPara(antes); } catch (e) { /* sem storage */ }

  // cada aba só pergunta o que mostra, e só enquanto está aberta
  setInterval(() => {
    if (aba === "conversa") { buscarConversa(); buscarBotoes(); }
    if (aba === "jarvis") { buscarRastro(); buscarJarvis(); }
  }, 2500);
})();
