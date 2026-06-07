// Jogo do 404 ("Linha 404"). Carregado como estático cacheável para que a
// página 404 em si fique leve (scanners/bots não baixam este arquivo).
const gameData = {
    start: {
        text: "PONTO DE ONIBUS FANTASMA, 23:47.\n\nVoce está num trecho vazio da cidade. Poste piscando, rua de pedra molhada e uma placa torta: LINHA 404.\n\nUm gato de olho amarelo te encara como se ja soubesse o final.",
        choices: [
            { text: "Seguir o gato de olho amarelo", next: "gato_filosofo" },
            { text: "Ir no carrinho do Picolé do Amado", next: "amado" },
            { text: "Seguir o som de guitarra distorcida", next: "jukebox_rua" },
            { text: "Entrar na Igreja São Francisco", next: "igreja" },
            { text: "Seguir pichação 'There Is A Light...'", next: "smiths_pista" },
            { text: "Checar celular (sem sinal)", next: "desespero" }
        ]
    },
    gato_filosofo: {
        text: "O gato anda em silencio pelo beco e olha pra tras, conferindo se voce entendeu o convite.",
        choices: [
            { text: "Fazer carinho e ganhar confiança", next: "gato_confia" },
            { text: "So observar de longe", next: "gato_distante" },
            { text: "Ignorar o gato", next: "start" }
        ]
    },
    gato_confia: {
        text: "Ele encosta em voce e te aceita no rolê.\n\nAgora ele parece te mostrar dois segredos.",
        choices: [
            { text: "Gato te leva a um orelhão escondido", next: "orelhao_gato" },
            { text: "Gato te mostra uma tampinha (moeda antiga)", next: "moeda_gato" }
        ]
    },
    orelhao_gato: {
        text: "ORELHAO_GATO.\n\nO aparelho chia baixo. O gato fica do lado ronronando.",
        choices: [
            { text: "Atender", next: "portal_felino" },
            { text: "Não atender", next: "gato_confia" }
        ]
    },
    portal_felino: {
        text: "PORTAL_FELINO.\n\nUma voz metálica: 'RESET DISPONIVEL'.",
        choices: [
            { text: "Apertar RESET", next: "final_bom" },
            { text: "Fazer carinho no gato antes", next: "final_secreto_gato" }
        ]
    },
    moeda_gato: {
        text: "A tampinha parece moeda de onibus antiga. O gato empurra ela com a pata pra voce.",
        choices: [
            { text: "Aceitar a moeda", next: "tem_moeda" },
            { text: "Recusar", next: "gato_filosofo" }
        ]
    },
    tem_moeda: {
        text: "TEM_MOEDA.\n\nCom isso, um orelhão especial pode abrir caminho dourado.",
        choices: [
            { text: "Usar no orelhão especial", next: "portal_upgrade" }
        ]
    },
    portal_upgrade: {
        text: "PORTAL_UPGRADE.\n\nA moeda encaixa. O botao RESET muda de vermelho para dourado.",
        choices: [
            { text: "RESET dourado", next: "final_secreto_moeda" },
            { text: "Voltar e pensar melhor", next: "gato_filosofo" }
        ]
    },
    gato_distante: {
        text: "Voce observa sem se envolver. O gato escolhe seu rumo sozinho.",
        choices: [
            { text: "Gato some em terreno baldio", next: "terreno_vazio" },
            { text: "Gato para na frente da Igreja São Francisco", next: "igreja" }
        ]
    },
    terreno_vazio: {
        text: "TERRENO_VAZIO.\n\nCapim alto, resto de parede e vento parado.",
        choices: [
            { text: "Procurar entre o mato", next: "final_limbo" },
            { text: "Voltar", next: "start" }
        ]
    },
    amado: {
        text: "No carrinho do Picolé do Amado, o vendedor te mede no olhar e fala: 'Hoje tem sabor de destino.'",
        choices: [
            { text: "Pedir 'o picolé que mostra o caminho'", next: "mapa_gelado" },
            { text: "Perguntar 'como sair da Linha 404?'", next: "amado_filosofa" },
            { text: "Pedir uma Pepsi e observar", next: "pepsi_contemplacao" }
        ]
    },
    mapa_gelado: {
        text: "MAPA_GELADO.\n\n'Pra funcionar, tem que lamber', ele diz.",
        choices: [
            { text: "Lamber: aparecem 3 endereços derretendo", next: "revelacao" },
            { text: "Guardar sem lamber", next: "desperdicio" }
        ]
    },
    revelacao: {
        text: "REVELACAO.\n\nTres caminhos pingam no ar como tinta.",
        choices: [
            { text: "'Rua do Baixo, onde o som não para'", next: "jukebox_rua" },
            { text: "'Adro da São Francisco'", next: "igreja" },
            { text: "'Orelhão da Pracinha'", next: "orelhao_normal" }
        ]
    },
    desperdicio: {
        text: "DESPERDICIO.\n\nDerreteu. Perdeu.",
        choices: [
            { text: "Voltar pro começo", next: "start" }
        ]
    },
    amado_filosofa: {
        text: "AMADO_FILOSOFA.\n\n'Às vezes o caminho toca, às vezes reza, às vezes nao tem saida, fi.'",
        choices: [
            { text: "'Segue a música, sempre seguiu'", next: "jukebox_rua" },
            { text: "'Entra na igreja e acende uma vela'", next: "igreja" },
            { text: "'Às vezes não tem saída, fi'", next: "niilismo" }
        ]
    },
    niilismo: {
        text: "NIILISMO.\n\nVoce aceita e senta. O tempo para.",
        choices: [
            { text: "Aceitar e ficar", next: "final_limbo" },
            { text: "Levantar e tentar de novo", next: "start" }
        ]
    },
    pepsi_contemplacao: {
        text: "PEPSI_CONTEMPLACAO.\n\nFria na medida. O mundo desacelera um segundo.",
        choices: [
            { text: "Reparar pichação 'There Is A Light...'", next: "smiths_pista" },
            { text: "Voltar", next: "start" }
        ]
    },
    jukebox_rua: {
        text: "JUKEBOX_RUA.\n\nGuitarra estourada vindo da Rua do Baixo.",
        choices: [
            { text: "Chegar na Rua do Baixo", next: "rua_musica" },
            { text: "Desistir", next: "start" }
        ]
    },
    rua_musica: {
        text: "RUA_MUSICA.\n\nUm orelhão coberto de letra pixada vibra com o grave.",
        choices: [
            { text: "Encarar o ORELHÃO_QUIZ", next: "orelhao_quiz" }
        ]
    },
    orelhao_quiz: {
        text: "ORELHAO_QUIZ.\n\nRegra: 3 rodadas certas para liberar RESET.",
        choices: [
            { text: "Começar RODADA 1", next: "rodada_1" },
            { text: "Recuar", next: "start" }
        ]
    },
    rodada_1: {
        text: "RODADA 1.\n\nComplete o verso certo.",
        choices: [
            { text: "Bauhaus: 'The _____ have just begun' -> BATS", next: "acertou_1" },
            { text: "The Cult: 'make my back _____' -> BURN", next: "acertou_1" },
            { text: "Joy Division: 'ambitions are _____' -> LOW", next: "acertou_1" },
            { text: "The Cure: 'makes me _____' -> SCREAM", next: "acertou_1" },
            { text: "Chutar qualquer outra palavra", next: "tente_outra_r1" }
        ]
    },
    tente_outra_r1: {
        text: "TENTE_OUTRA_R1.\n\nErrado. Ainda da tempo.",
        choices: [
            { text: "Tentar outra música da lista", next: "rodada_1" },
            { text: "Desistir", next: "start" }
        ]
    },
    acertou_1: {
        text: "ACERTOU 1/3.",
        choices: [
            { text: "Ir para RODADA 2", next: "rodada_2" }
        ]
    },
    rodada_2: {
        text: "RODADA 2.\n\nA batida muda, a pergunta também.",
        choices: [
            { text: "Siouxsie: 'meet a new _____' -> SUNRISE", next: "acertou_2" },
            { text: "Joy Division: 'talking, _____' -> LIFE REBUILDING", next: "acertou_2" },
            { text: "The Smiths: 'criminally _____' -> VULGAR", next: "acertou_2" },
            { text: "The Undertones: 'in the _____' -> NEIGHBOURHOOD", next: "acertou_2" },
            { text: "Responder no impulso", next: "tente_outra_r2" }
        ]
    },
    tente_outra_r2: {
        text: "TENTE_OUTRA_R2.\n\nNao foi dessa vez.",
        choices: [
            { text: "Tentar outra música da lista", next: "rodada_2" },
            { text: "Desistir", next: "start" }
        ]
    },
    acertou_2: {
        text: "ACERTOU 2/3.",
        choices: [
            { text: "Ir para RODADA 3", next: "rodada_3" }
        ]
    },
    rodada_3: {
        text: "RODADA 3.\n\nUltima pergunta. Atenção ao red flag.",
        choices: [
            { text: "The Smiths: 'bus crashes into _____' -> US", next: "red_flag_choice" },
            { text: "Joy Division: 'normal _____' -> MAN", next: "portal_desbloqueado" },
            { text: "Siouxsie: 'leaves me _____' -> IMPALED", next: "portal_desbloqueado" },
            { text: "The Cure: 'left to _____' -> LOOK AT", next: "portal_desbloqueado" },
            { text: "Errar e pedir mais uma", next: "tente_outra_r3" }
        ]
    },
    tente_outra_r3: {
        text: "TENTE_OUTRA_R3.\n\nUltima chance.",
        choices: [
            { text: "Tentar outra música da lista", next: "rodada_3" },
            { text: "Desistir", next: "start" }
        ]
    },
    red_flag_choice: {
        text: "RED FLAG WARNING detectado.",
        choices: [
            { text: "'Isso é red flag' e recuar", next: "portal_desbloqueado" },
            { text: "'Foda-se, eu amo Smiths'", next: "final_red_flag_smiths" }
        ]
    },
    portal_desbloqueado: {
        text: "PORTAL_DESBLOQUEADO.\n\n3/3 certas. O orelhão libera o botão RESET.",
        choices: [
            { text: "Apertar RESET (toca 'Atmosphere')", next: "final_bom_musical" },
            { text: "Gritar 'NO FUTURE!' antes de apertar", next: "final_manifesto" }
        ]
    },
    igreja: {
        text: "IGREJA SÃO FRANCISCO.\n\nPedra sabão, incenso e silencio pesado.",
        choices: [
            { text: "Acender vela para os mortos", next: "ritual" },
            { text: "Observar os anjinhos de pedra-sabão", next: "anjinhos" },
            { text: "Sair sem fazer nada", next: "start" }
        ]
    },
    ritual: {
        text: "RITUAL.\n\nA chama treme sem vento.",
        choices: [
            { text: "Ouvir sussurro: 'o telefone está na sacristia'", next: "sacristia" },
            { text: "Vela apaga sozinha", next: "assombro" }
        ]
    },
    sacristia: {
        text: "SACRISTIA.\n\nCheiro de cera, madeira antiga e um orelhão encostado no canto.",
        choices: [
            { text: "Entrar na sacristia", next: "orelhao_igreja" },
            { text: "Sair com medo", next: "igreja" }
        ]
    },
    orelhao_igreja: {
        text: "ORELHAO_IGREJA.\n\nA linha abre só depois de um silêncio longo.",
        choices: [
            { text: "Atender e rezar antes de apertar RESET", next: "final_barroco" }
        ]
    },
    assombro: {
        text: "ASSOMBRO.\n\nA vela apaga e o frio corta o corredor.",
        choices: [
            { text: "Correr", next: "start" }
        ]
    },
    anjinhos: {
        text: "ANJINHOS.\n\nUm deles parece te encarar de volta.",
        choices: [
            { text: "Esperar um sinal", next: "sinal_divino" },
            { text: "Ir embora", next: "start" }
        ]
    },
    sinal_divino: {
        text: "SINAL_DIVINO.\n\nUm anjinho pisca. O gato aparece no corredor.",
        choices: [
            { text: "Seguir o gato até o orelhão", next: "orelhao_gato" }
        ]
    },
    smiths_pista: {
        text: "SMITHS_PISTA.\n\nA pichação aponta para baixo: THERE IS A LIGHT...",
        choices: [
            { text: "Setas levam a um porão", next: "porao_indie" },
            { text: "Ignorar", next: "start" }
        ]
    },
    porao_indie: {
        text: "PORAO_INDIE.\n\nFranja, vinho barato e tristeza afinada.",
        choices: [
            { text: "Entrar", next: "final_red_flag_smiths" },
            { text: "Recuar", next: "start" }
        ]
    },
    desespero: {
        text: "DESESPERO.\n\nCelular sem sinal. Nenhum app te salva aqui.",
        choices: [
            { text: "Discar 404-4040", next: "codigo" },
            { text: "Guardar e respirar", next: "start" }
        ]
    },
    codigo: {
        text: "CODIGO.\n\nAo discar, um orelhão próximo começa a tocar.",
        choices: [
            { text: "Ir até ele", next: "orelhao_normal" }
        ]
    },
    orelhao_normal: {
        text: "ORELHAO_NORMAL.\n\nSem enfeite. Só chiado e uma chance.",
        choices: [
            { text: "Atender", next: "portal_basico" },
            { text: "Ignorar", next: "start" }
        ]
    },
    portal_basico: {
        text: "PORTAL_BASICO.\n\nBotão RESET disponível.",
        choices: [
            { text: "RESET", next: "final_bom" },
            { text: "Desligar antes", next: "quase" }
        ]
    },
    quase: {
        text: "QUASE.\n\nVoce travou na beira do reset.",
        choices: [
            { text: "Atender de novo", next: "portal_basico" },
            { text: "Desistir definitivo", next: "start" }
        ]
    },
    final_bom: {
        text: "FINAL_BOM.\n\nRESET. A Linha 404 reinicia. Sao 6h da manhã. O ônibus chega no horário. Vida normal.",
        choices: [
            { text: "Voltar para Home", action: "home" },
            { text: "Buscar outros finais", next: "start" }
        ]
    },
    final_bom_musical: {
        text: "FINAL_BOM_MUSICAL.\n\nRESET ao som de 'Atmosphere'. A cidade reseta. Ônibus chega com post-punk no rádio.",
        choices: [
            { text: "Voltar para Home", action: "home" },
            { text: "Rejogar", next: "start" }
        ]
    },
    final_manifesto: {
        text: "FINAL_MANIFESTO.\n\nVoce grita 'NO FUTURE!' e aperta RESET. Todos os orelhões tocam ao mesmo tempo. Linha 404 virou manifesto.",
        choices: [
            { text: "Voltar para Home", action: "home" },
            { text: "Rejogar", next: "start" }
        ]
    },
    final_secreto_gato: {
        text: "FINAL_SECRETO_GATO.\n\nCarinho antes do reset. O loop quebra suave. O gato te acompanha pra casa.",
        choices: [
            { text: "Voltar para Home", action: "home" },
            { text: "Rejogar", next: "start" }
        ]
    },
    final_secreto_moeda: {
        text: "FINAL_SECRETO_MOEDA.\n\nRESET dourado. A cidade volta em clima de 1985. Você decide ficar.",
        choices: [
            { text: "Voltar para Home", action: "home" },
            { text: "Rejogar", next: "start" }
        ]
    },
    final_barroco: {
        text: "FINAL_BARROCO.\n\nNa sacristia, reset rezando. Acorda na missa de domingo, tudo em paz.",
        choices: [
            { text: "Voltar para Home", action: "home" },
            { text: "Rejogar", next: "start" }
        ]
    },
    final_red_flag_smiths: {
        text: "FINAL_RED_FLAG_SMITHS.\n\nPorao indie eterno. Franja, violão desafinado e Morrissey em loop.",
        choices: [
            { text: "Tentar escapar", next: "start" },
            { text: "Aceitar o destino", action: "home" }
        ]
    },
    final_limbo: {
        text: "FINAL_LIMBO.\n\nVoce senta no vazio e o gato senta junto. O sol nunca nasce, mas a companhia fica.",
        choices: [
            { text: "Voltar para Home", action: "home" },
            { text: "Rejogar", next: "start" }
        ]
    }
};

const outputDiv = document.getElementById('game-output');
const choicesDiv = document.getElementById('choices-area');
const endingCounterDiv = document.getElementById('ending-counter');

const ENDING_SCENES = {
    final_bom: "Final Bom",
    final_bom_musical: "Final Bom Musical",
    final_manifesto: "Final Manifesto",
    final_secreto_gato: "Final Secreto Gato",
    final_secreto_moeda: "Final Secreto Moeda",
    final_barroco: "Final Barroco",
    final_red_flag_smiths: "Final Red Flag Smiths",
    final_limbo: "Final Limbo"
};
const ENDINGS_STORAGE_KEY = "usebusao_404_endings_v1"; // gitleaks:allow (chave de localStorage, não é segredo)

function loadEndings() {
    try {
        const raw = localStorage.getItem(ENDINGS_STORAGE_KEY);
        if (!raw) return [];
        const parsed = JSON.parse(raw);
        return Array.isArray(parsed) ? parsed : [];
    } catch (e) {
        return [];
    }
}

function saveEndings(endings) {
    localStorage.setItem(ENDINGS_STORAGE_KEY, JSON.stringify(endings));
}

function updateEndingCounter() {
    const discovered = loadEndings();
    const total = Object.keys(ENDING_SCENES).length;
    endingCounterDiv.innerHTML = `Finais descobertos: <strong>${discovered.length}/${total}</strong>`;
}

function markEndingIfNeeded(sceneId) {
    if (!ENDING_SCENES[sceneId]) return;

    enviarEvento("jogo_final", sceneId);

    const discovered = loadEndings();
    if (!discovered.includes(sceneId)) {
        discovered.push(sceneId);
        saveEndings(discovered);
    }
    updateEndingCounter();
}

function resetEndings() {
    localStorage.removeItem(ENDINGS_STORAGE_KEY);
    updateEndingCounter();
}

// Telemetria de engajamento: envia eventos (view/jogo_inicio/jogo_final) para o
// servidor. Como este arquivo so roda com JavaScript, bots nao contam. A dedupe
// por sessao (sessionStorage) evita inflar a contagem em re-render/rejogada.
const EVENTS_SESSION_KEY = "usebusao_404_events_v1"; // gitleaks:allow (chave de sessionStorage)

function jaEnviado(chave) {
    try {
        const raw = sessionStorage.getItem(EVENTS_SESSION_KEY);
        const enviados = raw ? JSON.parse(raw) : [];
        if (!Array.isArray(enviados) || !enviados.includes(chave)) {
            const novos = Array.isArray(enviados) ? enviados : [];
            novos.push(chave);
            sessionStorage.setItem(EVENTS_SESSION_KEY, JSON.stringify(novos));
            return false;
        }
        return true;
    } catch (e) {
        return false; // em caso de erro, prefere enviar a perder o evento
    }
}

function enviarEvento(tipo, finalId) {
    const chave = finalId ? `${tipo}:${finalId}` : tipo;
    if (jaEnviado(chave)) return;

    const corpo = JSON.stringify(finalId ? { tipo, final_id: finalId } : { tipo });
    try {
        if (navigator.sendBeacon) {
            const blob = new Blob([corpo], { type: "application/json" });
            navigator.sendBeacon("/api/404/evento", blob);
            return;
        }
    } catch (e) { /* cai no fetch abaixo */ }
    try {
        fetch("/api/404/evento", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: corpo,
            keepalive: true,
        }).catch(() => {});
    } catch (e) { /* falha silenciosa: telemetria nao pode quebrar o jogo */ }
}

// Mantém o terminal rolado até o fim para a resposta/escolhas ficarem sempre
// visíveis dentro do painel de altura fixa (sem empurrar a página no mobile).
function keepBottom() {
    const body = document.querySelector('.terminal-body');
    if (body) body.scrollTop = body.scrollHeight;
}

function typeWriter(text, callback) {
    outputDiv.innerHTML = '';
    choicesDiv.innerHTML = ''; // Hide choices while typing
    keepBottom();

    let i = 0;
    const speed = 20; // Typing speed in ms (faster is better for UX)

    function type() {
        if (i < text.length) {
            outputDiv.innerHTML += text.charAt(i);
            i++;
            keepBottom();
            setTimeout(type, speed);
        } else {
            // Add cursor at the end
            outputDiv.innerHTML += '<span class="cursor"></span>';
            if (callback) callback();
        }
    }

    type();
}

function renderScene(sceneId) {
    const scene = gameData[sceneId];
    if (!scene) return;
    // Sair da cena inicial = a pessoa interagiu de fato com o jogo.
    if (sceneId !== "start") {
        enviarEvento("jogo_inicio");
    }
    markEndingIfNeeded(sceneId);

    typeWriter(scene.text, () => {
        // Render choices after typing finishes
        const choicesHtml = scene.choices.map(choice => {
            if (choice.action === 'home') {
                 return `<button onclick="window.location.href='/'" class="choice-btn">> ${choice.text}</button>`;
            }
            return `<button onclick="renderScene('${choice.next}')" class="choice-btn">> ${choice.text}</button>`;
        }).join('');

        choicesDiv.innerHTML = choicesHtml;
        keepBottom();
    });
}

// Start game (revela o terminal só quando há JS — bots não chegam aqui)
document.addEventListener('DOMContentLoaded', () => {
    const terminal = document.getElementById('terminal');
    if (terminal) {
        terminal.style.display = 'block';
        // No mobile, traz o jogo para o topo da viewport (tira a caixa de aviso
        // da frente) para o painel de altura fixa caber inteiro na tela.
        if (window.matchMedia('(max-width: 600px)').matches) {
            terminal.scrollIntoView({ block: 'start' });
        }
    }
    enviarEvento("view");
    updateEndingCounter();
    renderScene('start');
});
