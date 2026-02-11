# UseBusao — Redesign System v2.0
## Neobrutalismo Profissional

---

## 1. Paleta de Cores

```
PRIMARIA     #FF6B9D   Pink         Navbar, botoes primarios, accents, links ativos
SECUNDARIA   #FFE156   Yellow       Hero, badges de rota, highlights, section labels
TERCIARIA    #9B5DE5   Purple       Notas de horario, accents pontuais
ACCENT       #4ECDC4   Cyan         Banner de lancamento

NEUTROS
Black        #1A1A1A   Textos, bordas, sombras
White        #FAFAFA   Background principal
Cream        #FFF8E7   Background alternativo (observacoes)
Gray-100     #F5F5F5   Backgrounds sutis
Gray-200     #E8E8E8   Dividers
Gray-500     #6B7280   Textos secundarios

SEMANTICOS
Success      #10B981   Adicoes, confirmacoes
Danger       #EF4444   Remocoes, erros, alertas
Info         #3B82F6   Informacoes
```

### Regras de Uso
- Pink sempre com texto branco
- Yellow sempre com texto preto
- Maximo 3 cores por secao
- Sombras sempre em `--brutal-black`
- Links do breadcrumb: underline pink

---

## 2. Tipografia

```
DISPLAY    Space Grotesk 700    Headers, section labels, badges, hero
BODY       Inter 800            Botoes, nav items
BODY       Inter 600            Card titles, labels
BODY       Inter 400            Corpo de texto, descricoes
```

### Escala
```
Hero h1:    clamp(2.2rem, 8vw, 4rem)    Space Grotesk 700
h2:         1.1rem                       Space Grotesk 700 (section-label)
h3:         1rem                         Space Grotesk 700
Body:       1rem                         Inter 400
Small:      0.85rem                      Inter 600
Badge:      0.75rem                      Space Grotesk 700
```

---

## 3. Espacamento & Estrutura

```
--border-width:    3px
--shadow-offset:   5px
--radius-sm:       4px     Badges, tags
--radius-md:       8px     Cards, botoes, inputs
--radius-lg:       12px    Containers grandes
```

### Sistema de Sombras
```
Padrao:     5px 5px 0 0 var(--brutal-black)
Hover:      7px 7px 0 0 var(--brutal-black) + translate(-2px,-2px)
Active:     0px 0px + translate(2px,2px)
Colorida:   5px 5px 0 0 var(--brutal-pink)
```

---

## 4. Componentes

### 4.1 Navbar
```
┌─────────────────────────────────────────────┐
│ ██████████████████████████████  PINK bg     │
│ ┌────────────┐                 ┌──────────┐ │
│ │ 🚌 USEBUSAO│  (yellow sticker)│ Buscar.. │ │
│ └────────────┘                 └──────────┘ │
└─────────────────────────────────────────────┘
  3px borda preta no bottom
```

### 4.2 Hero Search
```
┌─────────────────────────────────────────────┐
│ ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  YELLOW bg   │
│ ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  dot pattern │
│         QUAL SEU                             │
│         ┌──────────────┐                     │
│         │   DESTINO?   │  (pink rotated)     │
│         └──────────────┘                     │
│                                              │
│    ┌─────────────────────────┬──────┐        │
│    │ 🔍  DIGITE A LINHA...   │  IR  │        │
│    └─────────────────────────┴──────┘        │
│          6px sombra preta     pink btn       │
│                                              │
│    [São João] [Santa Cruz] [Tiradentes]      │
│     city-tag stickers                        │
└─────────────────────────────────────────────┘
```

### 4.3 Cards (Rota)
```
┌─── 4px pink accent bar ────────────────────┐
│                                             │
│   ┌─────┐                                   │
│   │ 103 │  Nome da Rota                     │
│   └─────┘  badge-route-number (yellow)      │
│                                             │
│   INTERMUNICIPAL  (badge black)             │
│                                             │
└─────────────────────────────────────────────┘
 ████  5px black shadow
```

### 4.4 Section Labels
```
┌───────────────────────┐
│ ⭐ MEUS FAVORITOS     │  .section-label--yellow
└───────────────────────┘
 ███  5px shadow

┌───────────────────────┐
│ 📈 ROTAS POPULARES    │  .section-label--pink (white text)
└───────────────────────┘

┌───────────────────────┐
│ 🏢 BUSQUE POR VIAÇÃO  │  .section-label--white
└───────────────────────┘
```

### 4.5 Direction Switch (Rota Page)
```
┌────────────────────────────────────────────┐
│  📍 CENTRO → BAIRRO    │  ← BAIRRO 📍     │
│     pink active         │  white inactive   │
└────────────────────────────────────────────┘
 ███████  5px shadow
```

### 4.6 Schedule Table
```
┌─── PINK HEADER: CENTRO → BAIRRO ──────────┐
│ ┌──────────┬──────────┬──────────────────┐ │
│ │  SEG-SEX │  SÁBADO  │  DOM/FERIADO     │ │
│ ├──────────┼──────────┼──────────────────┤ │
│ │ ┌──────┐ │ ┌──────┐ │ ┌──────┐         │ │
│ │ │ 06:30│ │ │ 07:00│ │ │ 08:00│         │ │
│ │ └──────┘ │ └──────┘ │ └──────┘         │ │
│ │ ┌──────┐ │ ┌──────┐ │ ┌──────┐         │ │
│ │ │ 07:15│ │ │ 08:30│ │ │ 10:00│         │ │
│ │ └──────┘ │ └──────┘ │ └──────┘         │ │
│ └──────────┴──────────┴──────────────────┘ │
│ 25 uteis | 12 sabado | 8 dom              │
└────────────────────────────────────────────┘
```

### 4.7 Bottom Nav (Mobile)
```
┌── 3px borda preta no topo ─────────────────┐
│                                             │
│    🏠        ⭐         🏢                  │
│   Início   Favoritos   Empresas             │
│                                             │
│   ═══ pink indicator (ativo)                │
│            white bg                         │
└─────────────────────────────────────────────┘
   3 itens (removido "Busca")
```

### 4.8 Error Pages
```
404:
         ┌──────────────────┐
         │       404        │  pink bg, rotated -2deg
         └──────────────────┘
         Esse ônibus não para aqui!

500:
         ┌──────────────────┐
         │       500        │  yellow bg, rotated 1.5deg
         └──────────────────┘
         Opa, o motor engasgou!
```

---

## 5. Animacoes

| Elemento | Animacao | Duracao | Trigger |
|----------|----------|---------|---------|
| Banner bus | slideIn da esquerda | 0.8s | page load |
| Secoes home | fadeSlideUp | 0.5s | scroll (IntersectionObserver) |
| Cards | rotate(-0.5deg) + shadow grow | 0.2s | hover |
| Cards active | rotate(0) + shadow shrink | 0.05s | click |
| Botao hero IR | scale bounce | 0.3s | hover |
| Horario urgente | pulse yellow bg | 2s loop | automatico (<=15min) |
| Bottom nav icon | bounceY | 0.3s | active state |
| Skeleton loader | shimmer gradient | 1.5s loop | loading |

### Principios
- Nada bloqueia UX
- `prefers-reduced-motion` respeitado
- Max 0.5s transicoes, 0.8s entradas
- Easing: `cubic-bezier(0.25, 0.46, 0.45, 0.94)`

---

## 6. Paginas

### Home `/`
1. Navbar (pink bg + yellow sticker brand)
2. Banner (cyan bg + bus ASCII animado)
3. Hero search (yellow bg + dot pattern + pink highlight)
4. Favoritos (section-label yellow, cards com accent pink)
5. Rotas Populares (section-label pink, cards com accent)
6. Empresas (section-label white, cards)
7. Mudancas Recentes (section-label yellow, list items)
8. Comunidade/Legal (brutal-box)
9. Footer (black bg + pink stripe top)
10. Bottom nav mobile (3 itens)

### Rota `/rota/{id}`
1. Breadcrumb (minimal, underline pink)
2. Route header (badge-route-number + journey-strip)
3. Observacoes (obs-box cream bg)
4. Direction switch (pink/yellow)
5. Schedule table (horarios-header + horarios-table)
6. Related routes (carousel horizontal)
7. Schema.org JSON-LD

### Empresa `/empresa/{slug}`
1. Breadcrumb
2. Company header (yellow highlight no nome)
3. Filter input
4. Route list (route-list-item com badge-route-number)

### Todas as Rotas `/rotas`
1. Breadcrumb
2. Section label + badge count
3. Route list (route-list-item)
4. Pagination (pink active)

### Busca `/busca`
**REMOVIDA** — redirect 301 para `/`
Busca agora é inline no hero (sugestoes JS + resultados expandidos)

---

## 7. Arquivos Modificados

| Arquivo | Mudanca |
|---------|---------|
| `app/templates/base.html` | Design system completo, navbar, footer, bottom nav, favoritos JS, animacoes |
| `app/static/css/style.css` | Schedule table, direction switch, carousel, observations, route list |
| `app/templates/index.html` | Hero, sections, cards, inline search |
| `app/templates/rota.html` | Route header, journey strip, obs-box, schedule table, related routes |
| `app/templates/empresa.html` | Company header, filter, route list |
| `app/templates/todas_rotas.html` | Section label, route list, pagination |
| `app/templates/errors/404.html` | Pink sticker 404, copy divertido |
| `app/templates/errors/500.html` | Yellow sticker 500, copy divertido |
| `app/routers/pages.py` | Redirect /busca → / (301) |
| `app/templates/busca.html` | DELETADO |
| `app/static/manifest.json` | theme_color: #FF6B9D |
