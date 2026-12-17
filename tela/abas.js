// As abas da tela: Início (a de sempre, no index.html), Conversa, Música, Trabalho e Jarvis.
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

  const ABAS = ["inicio", "conversa", "musica", "trabalho", "jarvis"];  // a ordem dos atalhos 1 a 5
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
    if (!ABAS.includes(nova)) return;
    aba = nova;
    document.body.dataset.aba = nova;
    try { sessionStorage.setItem("jarvis-aba", nova); } catch (e) { /* sem storage: só não lembra a aba */ }
    document.querySelectorAll(".abas button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.aba === nova)));
    if (nova === "conversa") { buscarConversa(true); buscarBotoes(); if (focar) setTimeout(() => $("pedido").focus(), 0); }
    if (nova === "musica") { buscarMusica(); if (ultimosDados) desenharTocando(ultimosDados); }
    if (nova === "trabalho") buscarTrabalho();
    if (nova === "jarvis") { buscarRastro(); buscarJarvis(); }
  }
  document.body.dataset.aba = "inicio";
  document.querySelectorAll(".abas button").forEach((b) => b.addEventListener("click", () => irPara(b.dataset.aba)));

  const digitando = () => ["INPUT", "TEXTAREA"].includes(document.activeElement?.tagName);
  document.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === "Escape") { if (digitando()) document.activeElement.blur(); else irPara("inicio"); return; }
    if (digitando()) return;
    if (/^[1-5]$/.test(e.key)) {
      if (document.activeElement?.closest(".abas")) document.activeElement.blur();  // o anel ficava na aba clicada antes
      irPara(ABAS[+e.key - 1]);
    }
    else if (e.key === "/") { e.preventDefault(); irPara("conversa", true); }
  });

  // uso: qualquer mexida conta; o ponteiro some no Início parado
  const usou = () => { ultimoUso = Date.now(); if (document.body.dataset.ocioso === "1") document.body.dataset.ocioso = "0"; };
  ["mousemove", "mousedown", "keydown", "wheel", "touchstart"].forEach((ev) => document.addEventListener(ev, usou, { passive: true }));
  setInterval(() => {
    const parado = (Date.now() - ultimoUso) / 1000;
    document.body.dataset.ocioso = aba === "inicio" && parado > CURSOR_S ? "1" : "0";
    // fora do Início, sem uso: volta. Não volta com pedido em andamento nem com texto digitado
    const digitado = ["pedido", "i-tocar", "i-descobrir", "i-tarefa"].some((id) => $(id).value.trim());
    if (aba !== "inicio" && parado > OCIOSO_S && !esperando && !digitado) irPara("inicio");
  }, 1000);

  // chamado pelo desenhar() do index.html a cada /dados
  let ultimosDados = null;
  window.aoDados = (d) => {
    ultimosDados = d;
    if (partida === null) partida = d.partida;
    else if (d.partida && d.partida !== partida) location.reload();  // serviço reiniciou: token e página novos
    if (d.palco && aba !== "inicio") irPara("inicio");                // o bom dia começou: a apresentação manda
    if (d.controles) desenharControles(d.controles);
    if (aba === "musica") desenharTocando(d);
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

  // ---------------------------------------------------------------- música
  const mmss = (ms) => `${Math.floor(ms / 60000)}:${String(Math.floor(ms / 1000) % 60).padStart(2, "0")}`;
  let faixa = null;
  function desenharTocando(d) {
    faixa = d.musica || null;
    const texto = (d.tocando || "").replace(/^Está tocando /, "").replace(/^Está pausado: /, "");
    const nada = !faixa && (!texto || /^Não tem nada/.test(texto));
    const pausado = faixa ? !faixa.tocando : /^Está pausado/.test(d.tocando || "");
    $("mt-estado").textContent = nada ? "Silêncio" : pausado ? "Pausado" : "Tocando";
    $("mt-play").textContent = !nada && !pausado ? "⏸" : "▶";
    const capa = $("mt-capa");
    capa.hidden = !faixa?.capa;
    if (faixa?.capa && capa.getAttribute("src") !== faixa.capa) capa.src = faixa.capa;
    const onde = faixa ? "Spotify" : (texto.match(/ no (YouTube Music|Chrome|YouTube|Spotify)\.?$/) || [])[1];
    $("mt-onde").hidden = !onde || nada;
    $("mt-onde").textContent = onde || "";
    $("mt-titulo").textContent = nada ? "Nada tocando" : faixa ? faixa.titulo : texto.replace(/ no (YouTube Music|Chrome|YouTube|Spotify)\.?$/, "");
    $("mt-artista").textContent = faixa ? faixa.artista : "";
    progresso();
  }
  function progresso() {
    const f = faixa;
    if (!f || !f.duracao_ms) { $("mt-barra").style.width = "0"; $("mt-pos").textContent = $("mt-dur").textContent = ""; return; }
    const pos = Math.min(f.duracao_ms, f.progresso_ms + (f.tocando ? Date.now() - f.quando * 1000 : 0));
    $("mt-barra").style.width = `${(100 * pos) / f.duracao_ms}%`;
    $("mt-pos").textContent = mmss(pos);
    $("mt-dur").textContent = mmss(f.duracao_ms);
  }
  setInterval(() => { if (aba === "musica") progresso(); }, 1000);

  async function buscarMusica() {
    let m;
    try { m = await (await fetch("/musica", { cache: "no-store" })).json(); } catch (e) { return; }
    trocar($("fila"), m.fila.length ? m.fila.map((t) =>
      `<li>${t.capa ? `<img src="${esc(t.capa)}" alt="">` : ""}<span class="txt"><b>${esc(t.titulo)}</b> · ${esc(t.artista)}</span></li>`).join("")
      : `<li><span class="txt">Fila vazia, ou o Spotify não está tocando.</span></li>`);
    trocar($("playlists"), m.playlists.length ? m.playlists.map((p) =>
      `<li><button type="button" class="linha" data-playlist="${esc(p)}" title="Tocar ${esc(p)}">▶ ${esc(p)}</button></li>`).join("")
      : `<li><span class="txt">Sem playlists (o Spotify está ligado?).</span></li>`);
  }

  document.querySelector(".transporte").addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-midia]");
    if (!b) return;
    const r = await acao(`/midia/${b.dataset.midia}`);
    if (r) avisar(r.saida, !r.ok);
    setTimeout(buscarMusica, 1200);
  });
  $("playlists").addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-playlist]");
    if (!b) return;
    avisar(`Procurando ${b.dataset.playlist}…`);
    const r = await acao("/playlist", { nome: b.dataset.playlist });
    if (r) avisar(r.saida, !r.ok);
    setTimeout(buscarMusica, 1500);
  });
  $("f-tocar").addEventListener("submit", async (e) => {
    e.preventDefault();
    const busca = $("i-tocar").value.trim();
    if (!busca) return;
    $("i-tocar").value = "";
    avisar(`Procurando ${busca}…`);
    const r = await acao("/tocar", { busca });
    if (r) avisar(r.saida, !r.ok);
    setTimeout(buscarMusica, 1500);
  });
  $("f-descobrir").addEventListener("submit", async (e) => {
    e.preventDefault();
    const base = $("i-descobrir").value.trim();
    if (!base) return;
    $("i-descobrir").value = "";
    const botao = e.target.querySelector("button");
    botao.disabled = true;
    avisar("Montando a fila: a primeira música entra em uns segundos.");
    esperando = `descobrir: ${base}`;  // não volta ao Início no meio
    const r = await acao("/descobrir", { base });
    esperando = null;
    botao.disabled = false;
    if (r) avisar((r.resposta || "").split("\n")[0], !r.ok);
    buscarMusica();
  });

  // ---------------------------------------------------------------- trabalho
  const plural = (n, um, varios) => `${n} ${n === 1 ? um : varios}`;
  function blocoMr(m) {
    const vez = m.threads.filter((t) => t.sua_vez).length;
    const sub = [m.issue, m.draft ? "rascunho" : "", m.autor && !/Eduardo/.test(m.autor) ? m.autor.split(" ")[0] : "",
                 m.threads.length ? plural(m.threads.length, "thread aberta", "threads abertas") : "sem threads abertas"]
      .filter(Boolean).map(esc).join(" · ") + (vez ? ` · <span class="vez">${vez} na sua vez</span>` : "");
    return `<div class="mr"><div class="mr-cab"><span class="etiqueta">!${esc(m.iid)}</span><b title="${esc(m.titulo)}">${esc(m.titulo)}</b>` +
      `<button type="button" class="mini-botao" data-abrir="mr" data-id="${esc(m.iid)}">Abrir</button></div>` +
      `<div class="mr-sub">${sub}</div>` +
      (m.threads.length ? `<ul class="threads">${m.threads.map((t) =>
        `<li><button type="button" class="${t.sua_vez ? "vez" : ""}" data-abrir="thread" data-id="${esc(m.iid)}:${esc(t.n)}"` +
        ` title="Abrir a thread no GitLab">#${esc(t.n ?? "·")} ${esc(t.local)}</button></li>`).join("")}</ul>` : "") + `</div>`;
  }

  async function buscarTrabalho() {
    let t;
    try { t = await (await fetch("/trabalho", { cache: "no-store" })).json(); } catch (e) { return; }
    const vez = [...t.meus, ...t.reviews, ...t.outros].reduce((n, m) => n + m.threads.filter((x) => x.sua_vez).length, 0);
    $("gl-titulo").textContent = t.erro ? "Não consegui falar com o GitLab" : vez ? plural(vez, "thread esperando você", "threads esperando você") : "Nada esperando você";
    $("gl-quando").textContent = t.gerado_em ? `às ${t.gerado_em.slice(11, 16)}` : "—";
    const grupos = [["Seus MRs", t.meus], ["Para revisar", t.reviews], ["Threads em MRs de outros", t.outros.filter((m) => m.threads.length)]];
    trocar($("mrs"), grupos.filter(([, l]) => l.length).map(([nome, l]) => `<div class="grupo">${nome}</div>${l.map(blocoMr).join("")}`).join("")
      || `<div class="vazio-texto">Nada pendente no GitLab.</div>`);

    const agora = Date.now();
    const futuras = t.agenda.filter((e) => Date.parse(e.fim) > agora).length;
    $("tr-agenda-titulo").textContent = t.agenda.length ? (futuras ? plural(futuras, "reunião pela frente", "reuniões pela frente") : "Acabaram as reuniões") : "Agenda livre";
    trocar($("tr-agenda"), t.agenda.length ? t.agenda.map((e) => {
      const passou = Date.parse(e.fim) < agora, ja = Date.parse(e.inicio) <= agora && !passou;
      return `<li class="${passou ? "passou" : ja ? "agora" : ""}"><span class="txt"><b>${esc(e.inicio.slice(11, 16))}</b> ${esc(e.titulo)}</span>` +
        (e.tem_link && !passou ? `<button type="button" class="mini-botao" data-abrir="reuniao" data-id="${esc(e.id)}">Entrar</button>` : "") + `</li>`;
    }).join("") : `<li><span class="txt">Nenhuma reunião hoje.</span></li>`);

    $("tr-tarefas-titulo").textContent = t.tarefas.length ? plural(t.tarefas.length, "tarefa aberta", "tarefas abertas") : "Tarefas abertas";
    const hoje = new Date().toISOString().slice(0, 10);
    trocar($("tr-tarefas"), t.tarefas.length ? t.tarefas.map((x) =>
      `<li><span class="txt" title="${esc(x.nome)}"><b>${esc(x.data === hoje ? "hoje" : x.dia || x.data || "—")}</b> ${esc(x.nome)}${x.issue ? ` · ${esc(x.issue)}` : ""}</span>` +
      `<button type="button" class="mini-botao" data-concluir="${esc(x.nome)}">Concluir</button></li>`).join("")
      : `<li><span class="txt">Nada aberto no quadro.</span></li>`);
  }

  document.querySelector(".aba-trabalho").addEventListener("click", async (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    let r = null;
    if (b.dataset.abrir) r = await acao("/abrir", { tipo: b.dataset.abrir, id: b.dataset.id });
    else if (b.dataset.concluir) { if (!confirmar(b)) return; r = await acao("/tarefa/concluir", { nome: b.dataset.concluir }); setTimeout(buscarTrabalho, 800); }
    else if (b.id === "gl-atualizar") { r = await acao("/gitlab/atualizar"); setTimeout(buscarTrabalho, 15000); }
    if (r) avisar(r.saida, !r.ok);
  });
  $("f-tarefa").addEventListener("submit", async (e) => {
    e.preventDefault();
    const texto = $("i-tarefa").value.trim();
    if (!texto) return;
    const r = await acao("/tarefa/criar", { texto, quando: $("s-quando").value });
    if (r) { avisar(r.saida, !r.ok); if (r.ok) $("i-tarefa").value = ""; }
    setTimeout(buscarTrabalho, 800);
  });

  // recarregou (serviço reiniciado): volta para a aba em que estava
  try { const antes = sessionStorage.getItem("jarvis-aba"); if (antes && antes !== "inicio") irPara(antes); } catch (e) { /* sem storage */ }

  // cada aba só pergunta o que mostra, e só enquanto está aberta
  setInterval(() => {
    if (aba === "conversa") { buscarConversa(); buscarBotoes(); }
    if (aba === "jarvis") { buscarRastro(); buscarJarvis(); }
    if (aba === "musica") buscarMusica();
    if (aba === "trabalho") buscarTrabalho();
  }, 2500);
})();
