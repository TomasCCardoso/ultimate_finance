# Event study: medir o efeito de notícias no preço

> Este documento explica a teoria usada em `backend/app/services/event_study.py`.
> A conclusão prática é deliberadamente conservadora: **um retorno anormal
> coincidente com uma notícia não prova que a notícia causou esse retorno.**

## 1. Retornos

Para cada sessão de bolsa \(t\), o retorno simples da ação \(i\) é

\[
R_{i,t} = \frac{P_{i,t}}{P_{i,t-1}} - 1
\]

e o retorno do índice de mercado \(m\) é definido da mesma forma. Usamos preços
diários de fecho ajustados (`auto_adjust=True` no yfinance), de modo que splits
e dividendos não criem saltos artificiais.

## 2. Modelo de mercado

O modelo de mercado assume que o retorno da ação tem uma componente sistemática,
explicada pelo mercado, e uma componente idiossincrática:

\[
R_{i,t} = \alpha_i + \beta_i R_{m,t} + \varepsilon_{i,t}
\]

com \(E[\varepsilon_{i,t}] = 0\) e \(Var(\varepsilon_{i,t}) = \sigma_i^2\). O
\(\beta_i\) mede a sensibilidade da ação ao índice; o \(\alpha_i\) capta o
retorno médio não explicado pelo mercado.

O modelo é estimado por mínimos quadrados ordinários (OLS) numa **janela de
estimação anterior ao evento**:

\[
[\text{evento} - 131,\ \text{evento} - 11]\ \text{sessões}
\]

Na implementação usamos 120 sessões de retornos, terminando 11 sessões antes do
evento. A janela termina antes do evento para que o choque que queremos medir
não contamine a estimativa de \(\alpha\) e \(\beta\).

Com \(n\) observações da janela de estimação:

\[
\hat{\beta}_i =
\frac{\sum_t (R_{m,t}-\bar{R}_m)(R_{i,t}-\bar{R}_i)}
     {\sum_t (R_{m,t}-\bar{R}_m)^2},
\qquad
\hat{\alpha}_i = \bar{R}_i - \hat{\beta}_i \bar{R}_m.
\]

## 3. Retorno anormal

Para cada dia \(t\) da janela do evento, o retorno anormal é o resíduo do modelo
estimado:

\[
AR_{i,t} = R_{i,t} - \left(\hat{\alpha}_i + \hat{\beta}_i R_{m,t}\right).
\]

O retorno anormal acumulado (CAR) numa janela \([0, +k]\) é

\[
CAR_i(0,k) = \sum_{t=0}^{k} AR_{i,t}.
\]

Neste projeto calculamos duas janelas:

- \([0, +1]\): reação imediata (o dia do evento e a sessão seguinte).
- \([0, +5]\): uma semana de sessões, para captar uma reação mais lenta.

Se o evento ocorrer num dia sem sessão (por exemplo, fim de semana), usamos a
primeira sessão de negociação seguinte. Se não existirem sessões suficientes
para completar a janela, o evento é descartado.

### Exemplo numérico

Suponha que a estimação produziu \(\hat{\alpha}=0.0002\) e
\(\hat{\beta}=1.15\). No dia do evento, a ação subiu 2,0% e o mercado subiu 0,5%:

\[
AR_0 = 0.020 - (0.0002 + 1.15 \times 0.005) = 0.01405 \approx +1.41\%.
\]

No dia seguinte, a ação subiu 0,8% e o mercado caiu 0,2%:

\[
AR_1 = 0.008 - (0.0002 + 1.15 \times (-0.002)) = 0.01010 \approx +1.01\%.
\]

Assim,

\[
CAR(0,+1) = 0.01405 + 0.01010 = 0.02415 \approx +2.42\%.
\]

Este valor é uma medida **condicional ao modelo de mercado**, não uma prova de
causalidade. O modelo pode estar mal especificado, o beta pode mudar e outros
fatores podem explicar o movimento.

## 4. Agregação por categoria

Para uma categoria \(c\) com \(n_c\) eventos, calculamos a média dos CAR:

\[
\overline{CAR}_c = \frac{1}{n_c}\sum_{i=1}^{n_c} CAR_i.
\]

A incerteza é estimada com o erro-padrão entre eventos:

\[
s_c = \sqrt{\frac{1}{n_c-1}\sum_{i=1}^{n_c}(CAR_i-\overline{CAR}_c)^2},
\qquad
t_c = \frac{\overline{CAR}_c}{s_c/\sqrt{n_c}}.
\]

Sob normalidade e independência dos eventos, \(t_c\) segue aproximadamente uma
distribuição \(t\) com \(n_c-1\) graus de liberdade. Marcamos um resultado como
“significativo” quando \(|t_c| \ge 1.96\) e \(n_c \ge 3\), mas esta etiqueta é
apenas indicativa: com amostras pequenas, o teste tem pouca potência e os
pressupostos raramente se verificam.

## 5. Mapeamento no código

| Conceito | Implementação |
|---|---|
| Retornos diários | `compute_car` → `pct_change()` |
| Janela de estimação | `estimation_days=120`, `gap_days=11` |
| Modelo de mercado | `statsmodels.OLS` com constante |
| AR e CAR | `abnormal = stock - (alpha + beta * market)` e soma |
| Agregação | `impact_by_category` |
| t-stat | `_summary` |
| Endpoint | `GET /api/analysis/{ticker}/impact` |
| Testes | `tests/test_event_study.py` com dados sintéticos |

O endpoint usa o S&P 500 (`^GSPC`) por omissão. Para semicondutores, um índice
setorial como `SOXX` pode ser mais adequado; o parâmetro `benchmark` permite
mudar, mas é preciso garantir que o yfinance devolve histórico suficiente.

## 6. Limitações

1. **Amostra pequena.** Uma categoria pode ter três ou quatro eventos. A média
   é instável e o t-stat é apenas descritivo.
2. **Eventos sobrepostos.** Notícias próximas partilham janelas de preço. Os
   CAR não são independentes, pelo que o erro-padrão entre eventos subestima a
   incerteza.
3. **Correlação não é causalidade.** Um CAR positivo após uma notícia positiva
   pode ser coincidência, antecipação ou reação a outra informação.
4. **Informação já refletida no preço.** Rumores, cobertura anterior e
   expectativas podem mover o preço antes da publicação. A janela começa no dia
   do evento, mas a “surpresa” não é observável.
5. **Modelo de mercado.** O beta estimado é uma média histórica. Mudanças de
   regime, resultados e choques setoriais violam o modelo.
6. **Qualidade dos dados.** yfinance pode ter atrasos, falhas e ajustes
   retroativos; a geolocalização pode ser aproximada; a deduplicação pode juntar
   ou separar notícias de forma imperfeita.
7. **Sentimento imperfeito.** O FinBERT (ou o fallback lexical) classifica
   texto, não o impacto financeiro real. Ironia, contexto e negações longas
   podem enganar o modelo.

## 7. Como interpretar no UI

A tabela mostra, por categoria:

- `N`: número de eventos com janela completa;
- média do CAR em \([0,+1]\) e \([0,+5]\);
- `t`: estatística cross-sectional;
- `sig.`: \(|t| \ge 1.96\) com pelo menos 3 eventos.

Uma célula “— ” significa dados insuficientes, não ausência de efeito.

## 8. Referências clássicas

- Fama, Fisher, Jensen & Roll (1969), *The Adjustment of Stock Prices to New Information*.
- MacKinlay (1997), *Event Studies in Economics and Finance*.
- Brown & Warner (1985), *Using Daily Stock Returns: The Case of Event Studies*.

Estas referências descrevem a metodologia; a implementação deste projeto é uma
versão simplificada para fins educativos.
