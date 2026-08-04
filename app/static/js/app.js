/* ============================================================================
   Runtime do site público do usebusão.

   Saiu de dentro de base.html (697 linhas de <script> inline reenviadas em toda
   página, sem cache) para cá: o nginx serve /static/* com
   `Cache-Control: public, max-age=604800, immutable`. O cache-bust é o
   ?v={{ cache_v }} da tag <script>, igual ao dos CSS.

   Fica FORA daqui, inline em base.html de propósito:
     - o gate `.anim` no <head>: script síncrono, ES5, que precisa escrever a
       classe no <html> antes da primeira pintura;
     - a revelação do banner de voto: mesma razão (o banner não pode "pular"
       depois do primeiro paint).

   FORMA DE ROTA: tudo que entra (JSON da home, localStorage, data-* dos botões)
   passa por rotaCanonica(). A forma canônica é a do servidor:
   {id, slug, numero, nome, origem, empresaSlug, empresaNome}.
   ========================================================================== */

// ---------------------------------------------------------------- utilitários

function prmReduzido() {
    return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

// Paleta dos badges de linha: cor alternada por número (hash estável), sem marrom.
// ESPELHO de LINE_COLORS/cor_linha() em app/routers/pages.py — mudou lá, muda aqui.
// Não dá para vir só do servidor: favoritos e histórico moram no localStorage e
// guardam apenas o número da linha.
const LINE_COLORS = ['#D6336C', '#6A4BD1', '#00805B', '#1971C2', '#E03131', '#0B7285'];

function corLinha(numero) {
    if (!numero) return LINE_COLORS[0];
    let s = 0;
    for (const c of String(numero)) s += c.charCodeAt(0);
    return LINE_COLORS[s % LINE_COLORS.length];
}

function fmtMinutos(minutos) {
    if (minutos < 60) return `${minutos} min`;
    const horas = Math.floor(minutos / 60);
    const resto = minutos % 60;
    return resto > 0 ? `${horas}h ${resto}min` : `${horas}h`;
}

// Rola até o elemento (respeitando reduce-motion) e pisca um anel de realce.
function scrollComRealce(el) {
    el.scrollIntoView({ behavior: prmReduzido() ? 'auto' : 'smooth' });
    el.classList.remove('fav-flash'); void el.offsetWidth; el.classList.add('fav-flash');
}

// ------------------------------------------------------- forma canônica + card

/* Único adapter de forma de rota do site. Aceita, e devolve sempre a forma do
   servidor:
     - JSON de rotas_populares      {id, slug, numero, nome, empresa_slug, ...}
     - localStorage (favorito/acesso, inclusive gravado antes desta versão)
                                    {rotaId, rotaSlug, rotaNumero, ...}
     - dataset do botão de favoritar (data-rota-id → dataset.rotaId, tudo string)
   Nada além desta função converte forma de rota. */
function rotaCanonica(o) {
    if (!o) return null;
    return {
        id: Number(o.id ?? o.rotaId),
        slug: o.slug ?? o.rotaSlug ?? '',
        numero: o.numero ?? o.rotaNumero ?? '',
        nome: o.nome ?? o.rotaNome ?? '',
        origem: o.origem ?? o.rotaOrigem ?? '',
        empresaSlug: o.empresaSlug ?? o.empresa_slug ?? '',
        empresaNome: o.empresaNome ?? o.empresa_nome ?? '',
    };
}

/* Card de linha: badge colorido + nome + viação + conteúdo à direita.
   ESPELHO da macro ui.linha_row() de templates/_partials.html — mesma marcação,
   mesma forma de rota. Mudou lá, muda aqui.

   href ausente renderiza <button> (o seletor "trocar" escolhe, não navega).
   Sem view-transition-name de propósito: estes cards convivem na mesma página
   com os do servidor, e nome repetido CANCELA a transição inteira. */
function linhaRow(rota, { variante = 'popular', href = '', trailing = '' } = {}) {
    const el = document.createElement(href ? 'a' : 'button');
    if (href) el.href = href; else el.type = 'button';
    el.className = `linha-row linha-row--${variante} brutal-press`;
    el.innerHTML =
        `<span class="linha-badge" style="background: ${corLinha(rota.numero)};">${rota.numero}</span>` +
        '<div class="flex-grow-1 text-start" style="min-width: 0;">' +
            `<div class="fw-bold text-truncate">${rota.nome}</div>` +
            `<div class="small" style="color: var(--brutal-gray-500);">${rota.empresaNome || ''}</div>` +
        '</div>' +
        trailing;
    return el;
}

// -------------------------------------------------------------------- favoritos

const FAV_KEY = 'horariobus_favoritos';
const FAV_COOKIE = 'horariobus_fav_backup';

function favGetAll() {
    try {
        const raw = localStorage.getItem(FAV_KEY);
        return raw ? JSON.parse(raw).map(rotaCanonica) : [];
    } catch (e) {
        return [];
    }
}

function favSalvar(favoritos) {
    try {
        localStorage.setItem(FAV_KEY, JSON.stringify(favoritos));
        const expira = new Date(Date.now() + 30 * 24 * 60 * 60 * 1000).toUTCString();
        document.cookie = `${FAV_COOKIE}=${encodeURIComponent(JSON.stringify(favoritos))};expires=${expira};path=/;SameSite=Lax`;
    } catch (e) {
        console.error('Erro ao salvar favoritos:', e);
    }
}

function favTem(id) {
    return favGetAll().some(f => f.id === id);
}

function favRemover(id) {
    favSalvar(favGetAll().filter(f => f.id !== id));
}

// Pede ao service worker para guardar a página da linha. Favoritar sem isso
// não deixava nada disponível offline: a pessoa favoritava em casa e no ponto,
// sem sinal, caía na home em vez da linha.
function guardarRotaOffline(slug) {
    if (!slug || !navigator.serviceWorker || !navigator.serviceWorker.controller) return;
    try {
        navigator.serviceWorker.controller.postMessage({ tipo: 'guardar-rota', url: `/rota/${slug}` });
    } catch (e) {}
}

function favToggle(rota) {
    const favoritos = favGetAll();
    if (favoritos.some(f => f.id === rota.id)) {
        favSalvar(favoritos.filter(f => f.id !== rota.id));
        return false;
    }
    favSalvar(favoritos.concat([rota]));
    guardarRotaOffline(rota.slug);
    return true;
}

// localStorage vazio (limpeza de dados, navegador novo): recupera do cookie.
function favRestaurarBackup() {
    if (favGetAll().length > 0) return;
    const par = document.cookie.split(';').map(c => c.trim().split('=')).find(p => p[0] === FAV_COOKIE);
    if (!par || !par[1]) return;
    try {
        const backup = JSON.parse(decodeURIComponent(par[1]));
        if (Array.isArray(backup) && backup.length > 0) favSalvar(backup.map(rotaCanonica));
    } catch (e) {
        console.error('Erro ao restaurar favoritos do backup:', e);
    }
}

// Botões .js-fav-btn da página de rota (aparecem no header mobile E no desktop:
// os dois carregam os mesmos data-*, e clicar em um repinta os dois).
function ligarBotoesFavoritar() {
    const btns = Array.from(document.querySelectorAll('.js-fav-btn'));
    if (btns.length === 0) return;
    const rota = rotaCanonica(btns[0].dataset);

    // Favoritar é sempre amarelo (design): só trocam ícone e texto.
    function pintar(ehFav, animar) {
        btns.forEach(btn => {
            const icone = btn.querySelector('.js-fav-icon');
            const texto = btn.querySelector('.js-fav-text');
            if (icone) icone.className = `bi bi-star${ehFav ? '-fill' : ''} js-fav-icon`;
            if (texto) texto.textContent = ehFav ? 'Favoritado' : 'Favoritar';
            if (animar && ehFav && icone) {
                icone.classList.remove('fav-pop'); void icone.offsetWidth; icone.classList.add('fav-pop');
            }
        });
    }

    pintar(favTem(rota.id), false);
    btns.forEach(btn => btn.addEventListener('click', () => pintar(favToggle(rota), true)));
}

// Botões .js-share-btn: abrem o menu nativo do sistema (WhatsApp, etc). O link
// vai com ?ref=share porque essa é a única forma de o painel saber que alguém
// chegou por compartilhamento — sem isso, tudo cai em "direto/orgânico".
// Onde não há Web Share API (desktop, na maioria), copia o link.
function ligarBotoesCompartilhar() {
    const btns = Array.from(document.querySelectorAll('.js-share-btn'));
    if (btns.length === 0) return;

    const url = location.origin + location.pathname + '?ref=share';

    function avisar(btn, texto) {
        const alvo = btn.querySelector('.js-share-text');
        if (!alvo) return;
        const antes = alvo.textContent;
        alvo.textContent = texto;
        setTimeout(() => { alvo.textContent = antes; }, 1800);
    }

    btns.forEach(btn => btn.addEventListener('click', async () => {
        const dados = { title: btn.dataset.shareTitulo || document.title, url: url };
        if (btn.dataset.shareTexto) dados.text = btn.dataset.shareTexto;

        if (navigator.share) {
            // Cancelar o menu rejeita a promise (AbortError) — não é erro nosso.
            try { await navigator.share(dados); } catch (e) {}
            return;
        }
        try {
            await navigator.clipboard.writeText(url);
            avisar(btn, 'Link copiado!');
        } catch (e) {
            avisar(btn, 'Copie da barra de endereço');
        }
    }));
}

async function buscarProximos(rotaId) {
    try {
        const resposta = await fetch(`/api/rotas/${rotaId}/proximos?limite=2`);
        if (resposta.status === 404) return { gone: true };  // rota removida/renomeada
        if (!resposta.ok) return null;
        return await resposta.json();
    } catch (e) {
        return null;  // erro transitório (rede): não remove nada
    }
}

function renderFavoritosHome() {
    const secao = document.getElementById('favoritos-section');
    const lista = document.getElementById('favoritos-list');
    if (!secao || !lista) return;

    const favoritos = favGetAll();
    const dica = document.getElementById('favoritos-empty');
    // Card sempre visível (tamanho fixo); mostra a dica quando não há favoritos.
    secao.classList.remove('d-none');
    lista.innerHTML = '';
    if (dica) dica.style.display = favoritos.length === 0 ? 'block' : 'none';

    favoritos.forEach(fav => {
        const item = document.createElement('div');
        item.className = 'fav-item position-relative';
        item.appendChild(linhaRow(fav, {
            variante: 'favorito',
            href: `/rota/${fav.slug || fav.id}`,
            trailing: '<div class="text-end proximos-horarios"><div class="skeleton" style="width: 56px; height: 20px;"></div></div>',
        }));
        item.insertAdjacentHTML(
            'beforeend',
            '<button class="remove-fav" type="button" title="Remover dos favoritos" aria-label="Remover"><i class="bi bi-trash-fill"></i></button>'
        );
        item.querySelector('.remove-fav').addEventListener('click', e => {
            e.preventDefault();
            favRemover(fav.id);
            renderFavoritosHome();
        });
        lista.appendChild(item);

        buscarProximos(fav.id).then(data => {
            // Rota removida/renomeada: limpa o favorito morto e some o card.
            if (data && data.gone) {
                favRemover(fav.id);
                item.remove();
                if (favGetAll().length === 0) secao.classList.add('d-none');
                return;
            }
            const alvo = item.querySelector('.proximos-horarios');
            if (!alvo) return;
            if (!data || !data.proximos || data.proximos.length === 0) {
                alvo.innerHTML = '<small style="color: var(--brutal-gray-500);"><i class="bi bi-moon"></i></small>';
                return;
            }
            const h = data.proximos[0];
            const sub = h.dia_label
                ? `<span style="color: var(--brutal-gray-500);">${h.dia_label}</span>`
                : `<span style="color: ${h.minutos_restantes <= 20 ? 'var(--brutal-danger)' : 'var(--brutal-cyan)'};">em ${fmtMinutos(h.minutos_restantes)}</span>`;
            alvo.innerHTML =
                `<div style="font-family: var(--font-display); font-weight: 700; font-size: 1.15rem; line-height: 1;">${h.hora}</div>` +
                `<div style="font-size: 0.75rem; font-weight: 700;">${sub}</div>`;
        });
    });
}

// ------------------------------------------------- histórico / linha de sempre

const ACESSOS_KEY = 'usebusao_acessos';
const FIXADA_KEY = 'usebusao_linha_fixada';

function acessosGetAll() {
    try {
        const raw = localStorage.getItem(ACESSOS_KEY);
        return raw ? JSON.parse(raw) : {};
    } catch (e) {
        return {};
    }
}

function registrarAcesso(rota) {
    if (!rota || !rota.id) return;
    try {
        const acessos = acessosGetAll();
        const atual = acessos[rota.id];
        acessos[rota.id] = Object.assign({}, rota, {
            count: (atual ? atual.count : 0) + 1,
            lastAccess: new Date().toISOString(),
        });
        localStorage.setItem(ACESSOS_KEY, JSON.stringify(acessos));
    } catch (e) {}
}

function linhaFixada() {
    try {
        const raw = localStorage.getItem(FIXADA_KEY);
        return raw ? rotaCanonica(JSON.parse(raw)) : null;
    } catch (e) {
        return null;
    }
}

function fixarLinha(rota) {
    try { localStorage.setItem(FIXADA_KEY, JSON.stringify(rota)); } catch (e) {}
}

function removerAcesso(id) {
    try {
        const acessos = acessosGetAll();
        delete acessos[id];
        localStorage.setItem(ACESSOS_KEY, JSON.stringify(acessos));
        const fixada = linhaFixada();
        if (fixada && fixada.id === id) localStorage.removeItem(FIXADA_KEY);
    } catch (e) {}
}

function linhaMaisAcessada() {
    const entradas = Object.values(acessosGetAll());
    if (entradas.length === 0) return null;
    entradas.sort((a, b) => b.count - a.count || new Date(b.lastAccess) - new Date(a.lastAccess));
    return rotaCanonica(entradas[0]);
}

// A linha fixada manualmente ("trocar") tem prioridade sobre o histórico.
function linhaDeSempre() {
    return linhaFixada() || linhaMaisAcessada();
}

// ---------------------------------------------------------- navegação e chrome

function updateActiveNav() {
    const path = window.location.pathname;
    const hash = window.location.hash;
    document.querySelectorAll('.bottom-nav-item').forEach(el => {
        el.classList.remove('active');
        const i = el.querySelector('i');
        if (i) {
            if (i.classList.contains('bi-lightning-charge-fill')) { i.classList.replace('bi-lightning-charge-fill', 'bi-lightning-charge'); }
            if (i.classList.contains('bi-star-fill')) { i.classList.replace('bi-star-fill', 'bi-star'); }
        }
    });

    let activeId = 'nav-home';
    if (path.startsWith('/rota') || path.startsWith('/empresa')) activeId = 'nav-buscar';
    else if (hash === '#favoritos-section') activeId = 'nav-fav';

    const activeEl = document.getElementById(activeId);
    if (activeEl) {
        activeEl.classList.add('active');
        const i = activeEl.querySelector('i');
        if (i) {
            if (i.classList.contains('bi-lightning-charge')) { i.classList.remove('bi-lightning-charge'); i.classList.add('bi-lightning-charge-fill'); }
            if (i.classList.contains('bi-star')) { i.classList.remove('bi-star'); i.classList.add('bi-star-fill'); }
        }
    }
}

function handleNavClick(id, url) {
    if (window.location.pathname !== '/') {
        window.location.href = url;
        return;
    }
    const targetId = url.split('#')[1];
    const targetEl = document.getElementById(targetId);
    if (targetEl) {
        scrollComRealce(targetEl);
        history.pushState(null, null, '#' + targetId);
        updateActiveNav();
    }
}

window.addEventListener('load', () => {
    updateActiveNav();
    // Veio de outra página via "/?#favoritos-section": realça ao chegar.
    if (window.location.hash === '#favoritos-section') {
        const el = document.getElementById('favoritos-section');
        if (el) scrollComRealce(el);
    }
});
window.addEventListener('hashchange', updateActiveNav);

// Indicador "líquido" (slug) que desliza sob o botão ativo de um seletor.
// Retorna uma função move() para reposicionar quando o ativo muda.
function attachSlug(container) {
    if (!container || container.querySelector(':scope > .slug-indicator')) return null;
    const slug = document.createElement('div');
    slug.className = 'slug-indicator slug-instant';
    container.classList.add('slug-host');
    container.prepend(slug);
    let first = true;
    function move() {
        const btn = container.querySelector('.active');
        if (!btn) { slug.style.opacity = '0'; return; }
        slug.style.opacity = '1';
        slug.style.width = btn.offsetWidth + 'px';
        slug.style.height = btn.offsetHeight + 'px';
        slug.style.transform = `translate(${btn.offsetLeft}px, ${btn.offsetTop}px)`;
        if (first) {
            // 1ª pintura sem animar; libera a transição no próximo frame.
            requestAnimationFrame(() => slug.classList.remove('slug-instant'));
            first = false;
        }
    }
    if ('ResizeObserver' in window) {
        // Observa o container E os botões: reflow por fonte/viewport reposiciona.
        const ro = new ResizeObserver(move);
        ro.observe(container);
        container.querySelectorAll('button').forEach(b => ro.observe(b));
    }
    window.addEventListener('load', move);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(move);
    return move;
}
window.attachSlug = attachSlug;

// View Transitions (MPA): nomes duplicados na mesma página CANCELAM a transição
// inteira. Zera repetições (ex.: mesma linha em 2 seções da home). A convenção
// vt-badge-<slug> é definida em ui.linha_row() (_partials.html).
document.addEventListener('DOMContentLoaded', () => {
    const vistos = new Set();
    document.querySelectorAll('[style*="view-transition-name"]').forEach(el => {
        const n = el.style.viewTransitionName;
        if (!n || n === 'none') return;
        if (vistos.has(n)) el.style.viewTransitionName = 'none';
        else vistos.add(n);
    });
});

// Relógio "agora" da navbar
function tickClock() {
    const el = document.getElementById('clock-agora');
    if (!el) return;
    el.textContent = new Date().toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
}
tickClock();
setInterval(tickClock, 30000);

// Scroll animations (com stagger por ordem de entrada). Gate = html.anim
// (definido no <head> com feature detection): sem .anim o CSS nem esconde os
// elementos, então não há branch de fallback — tudo já está visível.
if (document.documentElement.classList.contains('anim')) {
    const scrollObserver = new IntersectionObserver(entries => {
        entries.forEach(entry => {
            if (entry.isIntersecting) {
                entry.target.classList.add('visible');
                scrollObserver.unobserve(entry.target);
            }
        });
    }, { threshold: 0.1 });

    document.addEventListener('DOMContentLoaded', () => {
        document.querySelectorAll('.animate-on-scroll').forEach((el, i) => {
            el.style.setProperty('--stagger-i', Math.min(i, 6));
            scrollObserver.observe(el);
        });
    });
}

// ---- Busca com sugestões (compartilhada: header, home, todas as rotas) ----
// A sugestão NÃO é um linha-row: é uma linha de list-group com o badge dentro.
// Só o badge (corLinha) é compartilhado.
function attachSearch(form) {
    const input = form.querySelector('.search-input');
    const box = form.querySelector('.search-suggestions');
    if (!input || !box) return;
    let timer;

    function render(data, query) {
        box.innerHTML = '';
        if (!data || data.length === 0) {
            box.innerHTML = `<div class="list-group-item text-center py-3" style="border:none; color: var(--brutal-gray-500);"><i class="bi bi-emoji-neutral me-1"></i> Nenhum resultado${query ? ' para "' + query + '"' : ''}</div>`;
        } else {
            data.forEach(item => {
                const a = document.createElement('a');
                a.href = item.href || (item.tipo === 'viacao' ? `/rotas?viacao=${item.empresa_slug || item.slug}` : `/rota/${item.slug}`);
                a.className = 'list-group-item list-group-item-action sugestao-item' + (item.tipo === 'viacao' ? ' sugestao-item--viacao' : '');
                if (item.tipo === 'viacao') {
                    a.innerHTML = `<span><i class="bi bi-building me-2"></i><strong>${item.nome}</strong></span><small style="color: var(--brutal-gray-500);">${item.empresa_nome || ''}</small>`;
                } else {
                    a.innerHTML = `<span><span class="linha-badge me-2" style="background:${corLinha(item.numero)}; font-size:0.78rem; padding:3px 8px; min-width:0;">${item.numero}</span><strong>${item.nome}</strong></span><small style="color: var(--brutal-gray-500);">${item.empresa_nome || ''}</small>`;
                }
                box.appendChild(a);
            });
        }
        box.style.display = 'block';
        box.classList.remove('open');
        void box.offsetWidth;
        box.classList.add('open');
    }

    function fetchSug(query, cb) {
        fetch(`/api/rotas/sugestoes?q=${encodeURIComponent(query)}`)
            .then(r => r.json()).then(cb)
            .catch(() => { box.style.display = 'none'; });
    }

    input.addEventListener('input', function () {
        const query = this.value.trim();
        clearTimeout(timer);
        if (query.length < 1) { box.style.display = 'none'; return; }
        timer = setTimeout(() => fetchSug(query, d => render(d, query)), 250);
    });

    form.addEventListener('submit', function (e) {
        e.preventDefault();
        const query = input.value.trim();
        if (query.length < 1) return;
        fetchSug(query, d => {
            if (d && d.length === 1) {
                const it = d[0];
                window.location.href = it.href || `/rota/${it.slug}`;
                return;
            }
            render(d, query);
        });
    });

    document.addEventListener('click', function (e) {
        if (!form.contains(e.target)) box.style.display = 'none';
    });
}

document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('form[data-search]').forEach(attachSearch);
});

if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => {
        navigator.serviceWorker.register('/sw.js').catch(() => {});
    });
}

// Teclado do mobile aberto: o CSS usa .keyboard-open para não brigar com a
// bottom-nav fixa.
document.querySelectorAll('input, textarea, select').forEach(input => {
    input.addEventListener('focus', () => document.body.classList.add('keyboard-open'));
    input.addEventListener('blur', () => {
        setTimeout(() => {
            if (!document.activeElement || !['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName)) {
                document.body.classList.remove('keyboard-open');
            }
        }, 100);
    });
});

// ------------------------------------------------------- banner de voto do v2
// A revelação (remover .d-none) fica inline em base.html, antes do primeiro
// paint. Aqui ficam só as reações ao clique.

function collapseBannerVoto() {
    const el = document.getElementById('banner-voto');
    if (!el || el.classList.contains('d-none')) return;
    if (prmReduzido()) {
        el.classList.add('d-none');
    } else {
        el.classList.add('banner-collapsing');
        setTimeout(() => { el.classList.add('d-none'); el.classList.remove('banner-collapsing'); }, 260);
    }
}

function dismissBannerVoto() {
    localStorage.setItem('usebusao_voto_banner_dismiss', '1');
    collapseBannerVoto();
}

// Chuva de confete: cores vivas se gostou, tons de tinta se não.
function votoConfete(gostou) {
    if (prmReduzido()) return;
    const vivas = ['#F6558C', '#FFD02E', '#7C5CE0', '#00B37E', '#17130D'];
    const tinta = ['#57534E', '#A8A29E', '#E7E5E4', '#17130D'];
    const cores = gostou ? vivas : tinta;

    let layer = document.getElementById('voto-fx');
    if (!layer) {
        layer = document.createElement('div');
        layer.id = 'voto-fx';
        document.body.appendChild(layer);
    }

    const total = gostou ? 44 : 24;
    for (let i = 0; i < total; i++) {
        const el = document.createElement('span');
        el.className = 'confete';
        const size = 8 + Math.random() * 10;
        el.style.left = (Math.random() * 100) + 'vw';
        el.style.width = size + 'px';
        el.style.height = size + 'px';
        el.style.background = cores[Math.floor(Math.random() * cores.length)];
        if (Math.random() < 0.5) el.style.borderRadius = '50%';  // mistura quadrados e bolinhas
        el.style.animationDelay = (Math.random() * 0.4) + 's';
        el.style.animationDuration = (1.2 + Math.random() * 0.8) + 's';
        layer.appendChild(el);
        el.addEventListener('animationend', e => e.target.remove());
    }
    setTimeout(() => { if (layer) layer.innerHTML = ''; }, 2600);
}

document.querySelectorAll('#voto-banner-botoes .voto-btn').forEach(btn => {
    btn.addEventListener('click', () => {
        const gostou = btn.dataset.voto === '1';
        try { localStorage.setItem('usebusao_voto_design', gostou ? 'sim' : 'nao'); } catch (e) {}
        votoConfete(gostou);
        document.getElementById('voto-banner-botoes').style.display = 'none';
        document.getElementById('voto-banner-obrigado').style.display = 'inline';
        fetch('/api/voto-design', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ gostou: gostou }),
        }).catch(() => {});  // falha silenciosa: o voto local já foi registrado
        // Recolhe a faixa depois do agradecimento.
        setTimeout(collapseBannerVoto, 1800);
    });
});

// ------------------------------------------------------- instalar na tela inicial
//
// Nunca na primeira visita: quem chegou de uma busca do Google ainda não sabe
// se o site serve para alguma coisa, e um convite nesse momento é só ruído —
// pior, no iOS o convite de notificação depois depende de a pessoa ter
// instalado, então queimar a boa vontade aqui custa caro adiante.
const VISITAS_KEY = 'usebusao_visitas';
const INSTALL_DISPENSADO_KEY = 'usebusao_install_dispensado';
const VISITAS_MINIMAS = 2;

function contarVisita() {
    try {
        const n = parseInt(localStorage.getItem(VISITAS_KEY) || '0', 10) + 1;
        localStorage.setItem(VISITAS_KEY, String(n));
        return n;
    } catch (e) { return 0; }
}

function jaInstalado() {
    return window.matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
}

function ehIOS() {
    return /iphone|ipad|ipod/i.test(navigator.userAgent);
}

(function convidarParaInstalar() {
    const visitas = contarVisita();
    if (jaInstalado()) return;
    try { if (localStorage.getItem(INSTALL_DISPENSADO_KEY)) return; } catch (e) {}

    let prompt = null;
    window.addEventListener('beforeinstallprompt', e => { e.preventDefault(); prompt = e; mostrar(); });
    // iOS não dispara beforeinstallprompt: lá o caminho é manual, pelo menu
    // Compartilhar do Safari, então o convite vira instrução.
    if (ehIOS()) document.addEventListener('DOMContentLoaded', mostrar);

    function mostrar() {
        if (visitas < VISITAS_MINIMAS) return;
        const faixa = document.getElementById('install-banner');
        if (!faixa || faixa.dataset.aberto) return;
        faixa.dataset.aberto = '1';
        faixa.querySelector('.js-install-dica').style.display = prompt ? 'none' : 'block';
        faixa.querySelector('.js-install-acao').style.display = prompt ? 'inline-flex' : 'none';
        faixa.style.display = 'block';

        faixa.querySelector('.js-install-acao').addEventListener('click', async () => {
            if (!prompt) return;
            prompt.prompt();
            await prompt.userChoice;
            prompt = null;
            faixa.style.display = 'none';
        });
        faixa.querySelector('.js-install-nao').addEventListener('click', () => {
            try { localStorage.setItem(INSTALL_DISPENSADO_KEY, '1'); } catch (e) {}
            faixa.style.display = 'none';
        });
    }
})();

// Não depende do DOM (só localStorage + cookie) e precisa rodar ANTES de
// qualquer render de favoritos — por isso é síncrono, não em DOMContentLoaded.
favRestaurarBackup();
