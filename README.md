# ÓRBITA — Globo 3D de Notícias e Investimentos

Aplicação web que cruza **notícias geolocalizadas** com a **cadeia de abastecimento** de empresas de semicondutores e telecomunicações. Um globo 3D interativo mostra sedes, fábricas, fornecedores, locais de montagem e mercados; um painel lateral mostra preços, sentimento, notícias, impacto histórico e empresas relacionadas.

Empresas iniciais: **NVDA** e **AAPL**. Catálogo de sugestões: TSM, ASML, QCOM, AVGO, AMD, ERIC, NOK, MU e ARM. Podes adicionar qualquer uma ao globo com um clique.

> **Aviso:** esta é uma ferramenta informativa e educativa. Não constitui aconselhamento financeiro. Sentimento, relevância e event study não são previsões de preço. Preços e notícias podem estar atrasados.

---

## Funcionalidades

- **Globo 3D** com textura noturna, atmosfera, rotação automática (pausa ao interagir), pontos fixos por tipo de local e arcos animados entre a sede e a cadeia.
- **Notícias** do GDELT (gratuito) e Finnhub (opcional), geolocalizadas por cidade, país ou sede da empresa, com deduplicação por URL e títulos semelhantes. As recolhas GDELT são serializadas de ponta a ponta, com throttle, cooldown persistido por empresa após 429 (respeitando `Retry-After`) e rotação da ordem a cada recolha. Quando uma empresa está em cooldown, o painel mantém as notícias já guardadas e identifica-as como dados em cache.
- **Sentimento** por FinBERT quando instalado; caso contrário, fallback lexical leve, sem bloquear a aplicação.
- **Relevância** explicável (0–1): menção à empresa, proximidade à cadeia, categoria e frescura. A explicação aparece no painel.
- **Preços diários** via yfinance, guardados incrementalmente em SQLite, com atualização automática a cada 60 s enquanto o separador está visível.
- **Event study** por categoria, com CAR em \([0,+1]\) e \([0,+5]\) dias, t-stat e limitações visíveis.
- **Descoberta** de empresas relacionadas por fornecedor/cliente/concorrente/parceiro, regiões comuns, correlação local e sentimento recente.
- **Seed automático** na primeira execução, sem chaves obrigatórias.

---

## Arquitetura

```mermaid
flowchart LR
  B[Browser<br/>HTML/CSS/JS + globe.gl] -->|REST /api| A[FastAPI]
  A --> DB[(SQLite<br/>SQLAlchemy)]
  A --> G[GDELT DOC 2.0]
  A --> F[Finnhub<br/>opcional]
  A --> Y[yfinance]
  A --> NLP[FinBERT<br/>ou léxico]
  A --> ES[Event study<br/>pandas + statsmodels]
  SCH[APScheduler] -->|15 min| G
  SCH -->|15 min| F
  SCH -->|60 min| Y
  A -->|StaticFiles| B
```

O backend serve o frontend estático no mesmo `http://127.0.0.1:8000`, portanto não há CORS nem servidor Node no fluxo normal. Em Docker, o nginx serve os ficheiros e faz proxy de `/api` para o backend.

### Stack

| Camada | Tecnologia |
|---|---|
| Backend | Python 3.11+ (testado em 3.13), FastAPI, SQLAlchemy 2, SQLite |
| Frontend | HTML, CSS e JavaScript ES modules; globe.gl 2.46 (three.js) via CDN |
| Notícias | GDELT DOC 2.0; Finnhub Company News |
| Preços | yfinance (diário) |
| NLP | FinBERT `ProsusAI/finbert` via `transformers` (opcional) + fallback lexical |
| Análise | pandas, numpy, statsmodels |
| Agendamento | APScheduler |

---

## Estrutura

```text
ultimate_finance/
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── db.py
│   │   ├── models.py
│   │   ├── schemas.py
│   │   ├── seed.py
│   │   ├── data_loader.py
│   │   ├── data/companies.json
│   │   ├── routers/
│   │   │   ├── companies.py
│   │   │   ├── events.py
│   │   │   ├── prices.py
│   │   │   └── analysis.py
│   │   └── services/
│   │       ├── articles.py
│   │       ├── discovery.py
│   │       ├── event_study.py
│   │       ├── finnhub.py
│   │       ├── gdelt.py
│   │       ├── geocoding.py
│   │       ├── ingest.py
│   │       ├── prices.py
│   │       ├── relevance.py
│   │       └── sentiment.py
│   ├── tests/
│   ├── requirements.txt
│   ├── requirements-dev.txt
│   ├── requirements-ml.txt
│   ├── .env.example
│   └── Dockerfile
├── frontend/
│   ├── index.html
│   ├── css/style.css
│   └── js/{globe,api,panel,filters}.js
├── docs/event_study.md
├── docker/nginx.conf
├── docker-compose.yml
└── README.md
```

---

## Instalação local

### 1. Dependências

Requer **Python 3.11+**. Não é preciso Node.

No Windows (PowerShell):

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

Em macOS/Linux ou Git Bash:

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
```

O `.env` é opcional para arrancar: todos os valores têm defaults. Nunca faças commit do `.env` real.

### 2. Arrancar

```bash
cd backend
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Abre **<http://127.0.0.1:8000>**. Na primeira execução a base de dados é criada e as empresas NVDA/AAPL são carregadas automaticamente.

Também podes semear manualmente (idempotente):

```bash
cd backend
python -m app.seed
```

O agendador começa por omissão: a primeira recolha de notícias ocorre ~20 s após o arranque e a de preços ~60 s. O botão **Atualizar notícias** força uma recolha imediata. A primeira chamada ao yfinance pode demorar alguns segundos.

### 3. Testes

```bash
cd backend
python -m pytest -q
```

Cobertura atual: frontend servido, endpoints de empresas/locais/relações/eventos, relevância, categorização, geocodificação, sentimento lexical, serialização/cooldown/rotação GDELT, feed com dados antigos e event study com dados sintéticos (32 testes).

---

## Configuração

Todas as variáveis estão documentadas em [`backend/.env.example`](backend/.env.example).

| Variável | Default | Descrição |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./globo_invest.db` | SQLAlchemy URL; troca para PostgreSQL mais tarde |
| `FINNHUB_API_KEY` | vazio | Chave gratuita da Finnhub; sem ela usa-se apenas GDELT |
| `GDELT_TIMESPAN` | `7d` | Janela de cada consulta GDELT (`1d`, `7d`, `30d`, …) |
| `GDELT_MAX_RECORDS` | `100` | Máximo de artigos por consulta (1–250) |
| `GDELT_MIN_INTERVAL_SECONDS` | `5.5` | Intervalo mínimo entre pedidos GDELT |
| `FINNHUB_DAYS_BACK` | `7` | Janela de company news da Finnhub |
| `ENABLE_SCHEDULER` | `true` | Liga/desliga jobs periódicos |
| `NEWS_REFRESH_MINUTES` | `15` | Frequência da recolha de notícias |
| `PRICES_REFRESH_MINUTES` | `60` | Frequência da atualização de preços em background |
| `SENTIMENT_BACKEND` | `auto` | `auto`, `finbert` ou `lexicon` |
| `FINBERT_MODEL` | `ProsusAI/finbert` | Modelo Hugging Face |
| `RELEVANCE_WEIGHT_*` | 0.40/0.25/0.20/0.15 | Pesos de menção/localização/categoria/frescura |
| `BENCHMARK_TICKER` | `^GSPC` | Índice do modelo de mercado (podes usar `SOXX`) |
| `CORS_ORIGINS` | localhost:8000 e :5500 | Origens permitidas, separadas por vírgulas |
| `FRONTEND_DIR` | `../frontend` | Pasta servida por `StaticFiles` |

### Finnhub (opcional)

1. Cria conta gratuita em <https://finnhub.io/register>.
2. Copia a **API key** do dashboard.
3. Em `backend/.env`: `FINNHUB_API_KEY=a_tua_chave`.
4. Reinicia o servidor.

Sem chave, a aplicação continua a funcionar com GDELT. As notícias da Finnhub sem coordenadas caem na sede da empresa e ficam marcadas como localização inferida.

### FinBERT (opcional)

O núcleo não instala PyTorch (é pesado). Para usar FinBERT:

```bash
cd backend
pip install -r requirements-ml.txt
# .env: SENTIMENT_BACKEND=auto ou finbert
```

Na primeira classificação o modelo é descarregado do Hugging Face (~440 MB em disco). Em CPU, ocupa aproximadamente **450–600 MB de RAM** e demora **~10–50 ms por título** depois do warm-up (a primeira chamada inclui o carregamento). Sem `torch`/`transformers`, o fallback lexical é usado automaticamente e o campo `engine` interno indica `lexicon`.

---

## Utilização

- **Chips** no topo: `Todas` ou uma empresa. Por omissão abre NVDA.
- **Filtros** no canto inferior esquerdo: categoria e janela (24 h, 7 dias, 30 dias). Aplicam-se ao globo e à lista de notícias.
- **Globo:** arrasta para rodar, usa scroll para zoom, clica num rótulo (local fixo) ou num ponto (notícia) para voar até lá e abrir o detalhe. Em ecrãs até 860 px, tocar num ponto ou notícia abre automaticamente o painel e faz scroll até à seleção.
- **Legenda:** cor por tipo de local e por sentimento; o tamanho/altitude do ponto cresce com a relevância.
- **Painel:** preço + mini-gráfico, sentimento médio 24 h/7 d, evento selecionado, notícias, impacto por categoria e sugestões.
- **Atualizar notícias:** dispara uma recolha em background; os pontos novos podem demorar alguns segundos. O feed também atualiza sozinho a cada 5 min e os preços a cada 60 s (só com o separador visível).
- **Adicionar sugestão:** o botão cria a empresa, as localizações do catálogo e as relações; a recolha de notícias começa no ciclo seguinte (ou com o botão de atualização).

### API

Documentação interativa em **<http://127.0.0.1:8000/docs>**.

| Método | Rota | Descrição |
|---|---|---|
| GET | `/api/health` | Estado, contagens e configuração |
| GET | `/api/companies` | Empresas acompanhadas |
| GET | `/api/companies/{ticker}` | Empresa + localizações |
| GET | `/api/companies/{ticker}/locations` | Só localizações |
| GET | `/api/companies/{ticker}/sentiment` | Sentimento médio 24 h/7 d |
| GET | `/api/companies/{ticker}/related` | Grafo + co-localizações + correlação |
| GET | `/api/companies/{ticker}/suggestions` | Sugestões ranqueadas |
| POST | `/api/companies` | Adicionar empresa (catálogo ou payload) |
| GET | `/api/events?ticker=&from=&to=&category=&limit=` | Notícias filtradas |
| GET | `/api/events/{id}` | Detalhe de um evento |
| POST | `/api/events/refresh?ticker=` | Recolha manual em background |
| GET | `/api/prices/{ticker}?range=1m\|3m\|6m\|1y` | Histórico diário |
| GET | `/api/prices/{ticker}/latest` | Última cotação + variação |
| GET | `/api/analysis/{ticker}/impact?min_relevance=0.4` | Event study por categoria |

Adicionar uma empresa do catálogo via API:

```bash
curl -X POST http://127.0.0.1:8000/api/companies \
  -H "Content-Type: application/json" \
  -d '{"ticker":"TSM","use_catalog":true}'
```

Adicionar uma empresa personalizada:

```bash
curl -X POST http://127.0.0.1:8000/api/companies \
  -H "Content-Type: application/json" \
  -d '{
    "ticker":"ALAB",
    "name":"Astera Labs",
    "sector":"Semicondutores / Conectividade",
    "hq_lat":37.37,
    "hq_lon":-121.96,
    "hq_country":"United States",
    "use_catalog":false,
    "locations":[
      {"name":"Sede","kind":"headquarters","lat":37.37,"lon":-121.96,"country":"United States","description":"Sede."}
    ]
  }'
```

---

## Como adicionar ou alterar empresas

As empresas vivas estão em `backend/app/data/companies.json`:

- `companies`: empresas acompanhadas no seed (NVDA, AAPL).
- `catalog`: nós do grafo ainda não acompanhados; aparecem como sugestões e podem ser adicionados com um clique.
- `relations`: arestas dirigidas. `{"from":"NVDA","to":"TSM","type":"supplier"}` significa **a TSM é fornecedora da NVDA**.

Para adicionar uma empresa ao seed, copia a estrutura de uma entrada e inclui pelo menos:

```json
{
  "ticker": "XYZ",
  "name": "Empresa XYZ",
  "sector": "Semicondutores",
  "hq_lat": 0.0,
  "hq_lon": 0.0,
  "hq_country": "País",
  "description": "Porque importa.",
  "keywords": ["Empresa XYZ", "XYZ"],
  "aliases": ["XYZ"],
  "locations": [
    {
      "name": "Sede",
      "kind": "headquarters",
      "lat": 0.0,
      "lon": 0.0,
      "country": "País",
      "description": "Descrição."
    }
  ]
}
```

Depois corre `python -m app.seed`. O seed é idempotente: atualiza dados e reconstrói localizações/relações, preservando notícias e preços já guardados.

Tipos de local válidos: `headquarters`, `fab`, `supplier`, `assembly`, `market`, `datacenter`.
Tipos de relação: `supplier`, `customer`, `competitor`, `partner`, `same_sector`.

---

## Event study

O endpoint calcula, para cada evento com relevância suficiente:

1. modelo de mercado \(R_i = \alpha + \beta R_m + \varepsilon\) em 120 sessões, terminando 11 sessões antes do evento;
2. retorno anormal \(AR = R_i - (\hat\alpha + \hat\beta R_m)\);
3. CAR em \([0,+1]\) e \([0,+5]\);
4. média, mediana e t-stat cross-sectional por categoria.

A derivação, exemplo numérico e limitações estão em [`docs/event_study.md`](docs/event_study.md). O UI mostra um aviso permanente de que **correlação não é causalidade** e de que a amostra é pequena.

---

## Docker

```bash
docker compose up --build
```

- Frontend + proxy: <http://localhost:8080>
- API: por trás do nginx em `/api`; documentação em <http://localhost:8080/docs>.
- Banco SQLite persistido no volume `globo_data`.
- Para Finnhub, define `FINNHUB_API_KEY` no ambiente antes do `docker compose up` (ou num `.env` na raiz, que não deve ser commitado).
- A imagem usa o fallback lexical. Para FinBERT no Docker seria necessário instalar `requirements-ml.txt` na imagem (aumenta bastante o tamanho).

Parar: `docker compose down`. Apagar também os dados: `docker compose down -v` (destrutivo, remove o volume).

---

## Decisões e limitações

- **Sem autenticação.** A app foi pensada para correr localmente. Não a exponhas publicamente sem auth, rate limiting e HTTPS; os endpoints `POST` permitem criar empresas e disparar recolhas.
- **yfinance** é adequado a um protótipo, não a trading. As cotações têm atraso, podem falhar e o `latest` pode ser o último fecho. O UI avisa.
- **GDELT** não devolve coordenadas do evento; devolve o país da publicação. A geocodificação usa cidades/países conhecidos e, em último recurso, a sede, marcando `location_inferred=true`. Isto é uma aproximação.
- **Deduplicação** usa URL normalizada e similaridade de títulos (≥0,90). Uma notícia é associada a uma única empresa; notícias que mencionam várias empresas não são replicadas.
- **Categorização** é baseada em palavras-chave, explicável mas limitada. Ironia, negações e contexto longo podem falhar.
- **Relevância** é uma heurística, não um modelo treinado. Os pesos são configuráveis por ambiente.
- **Event study** tem amostra pequena, eventos sobrepostos e pressupostos fortes; não prova causalidade. Além disso, uma notícia acabada de recolher ainda não tem as sessões futuras necessárias para \([0,+1]\) e \([0,+5]\); o painel explica isso em vez de inventar valores. Os dados acumulam-se ao longo dos dias.
- **Correlação de 12 meses** só é calculada para empresas com preços locais. Para sugestões ainda não adicionadas aparece `—`; após adicionar e recolher preços, passa a estar disponível.
- **SQLite** chega para uso individual. Para vários utilizadores, migra para PostgreSQL e adiciona migrações (Alembic).
- **FinBERT** é opcional. O fallback lexical é mais rápido e previsível, mas menos preciso.
- **CDN:** globe.gl e as texturas vêm da unpkg; é necessária ligação à Internet. As notícias/preços também requerem rede.
- **Rate limit GDELT:** se o serviço responder 429, o cooldown fica guardado por empresa durante `Retry-After` (entre 20 s e 15 min), sobrevive a reinícios do servidor e as empresas seguintes são saltadas nesse ciclo. A ordem de recolha alterna a cada ciclo (empresas novas primeiro, depois a tentativa mais recente), para uma empresa com limite não bloquear sempre a outra. Isto evita uma tempestade de retries, mas não contorna um bloqueio do IP partilhado; nesse caso o painel continua a mostrar os eventos já guardados, com a data da última recolha bem-sucedida.

---

## Roadmap priorizado

1. **Alertas** por email/Telegram para eventos com relevância e sentimento acima de um limiar.
2. **Portfolio real** com pesos, custo médio, P&L e exposição geográfica.
3. **Mais fontes** (RSS de fabricantes, SEC filings, comunicados oficiais) e melhor NER/geocodificação.
4. **PostgreSQL + Alembic + autenticação**, para uso multiusitário.
5. **Mais cobertura** de tickers e índices setoriais (SOXX) para o event study.
6. **Backtesting** do event study com janelas alternativas e controlo de sobreposição.
7. **WebSockets/SSE** para substituir polling, com alertas em tempo real.
8. **Versão mobile** dedicada (hoje o painel é responsivo, mas o globo pesa).
9. **Cache distribuído** e circuit breaker para APIs externas.
10. **testes end-to-end** do globo e dos fluxos do painel.

---

## Checklist do projeto

- [x] Fase 1 — Backend FastAPI, SQLAlchemy, seed NVDA/AAPL
- [x] Fase 2 — Globo 3D com localizações, cores, arcos e painel
- [x] Fase 3 — Preços yfinance, histórico, mini-gráfico e refresh 60 s
- [x] Fase 4 — GDELT + Finnhub, geocodificação, dedupe, scheduler, filtros
- [x] Fase 5 — FinBERT com fallback, relevância explicável e sentimento agregado
- [x] Fase 6 — Event study, endpoint, tabela e limitações
- [x] Fase 7 — Grafo, correlações locais, sugestões e adicionar empresa
- [x] Fase 8 — Testes, Docker, documentação e roadmap

---

## Aviso final

Este projeto é uma ferramenta de informação e aprendizagem. Não constitui aconselhamento financeiro. Os resultados — incluindo sentimento, relevância e análise de impacto — não devem ser a única base para decisões de investimento. Confirma sempre os dados nas fontes originais.
