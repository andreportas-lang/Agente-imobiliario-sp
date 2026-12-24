# Agente Imobiliário (Streamlit + grafo de execução)

App em Python que funciona como um corretor virtual. O usuário informa **bairro, valor e tamanho** do imóvel (e, opcionalmente, quartos, vagas, pet etc.). O agente busca anúncios em portais (QuintoAndar, Loft, Viva Real, Tamaras, ZAP, Imovelweb, Chaves na Mão, OLX, Pilar Homes, Thura e outros que encontrar na web) e devolve as **3 opções mais aderentes**, com link direto para o anúncio.

O provedor de IA pode ser **OpenAI** ou **Claude (Anthropic)**, escolhido na barra lateral.

---

## 1. Arquivos

| Arquivo | Função |
|---|---|
| `app.py` | Interface Streamlit (barra lateral, conversa, abas e janela de pagamento) |
| `agente/config.py` | Constantes: sites, modelos, preços, tolerâncias |
| `agente/busca/` | `web.py` (buscadores e leitura de anúncios), `coleta.py` (coletores diretos, API glue, Apify), `filtros.py` (preço, área, tipo, descarte), `grafo.py` (nós do grafo) |
| `agente/pagamento.py` | Cálculos de à vista, financiamento SAC/Price, consórcio, CET e comparativo. Sem Streamlit |
| `agente/reforma.py` | Reforma, sem Streamlit: lê descrição/fotos/idade do anúncio, classifica o estado do imóvel e monta os pacotes leve, médio e completo com custo por m² e prazo |
| `agente/proximidade.py` | Locais de referência: distância do anúncio até eles (coordenada do portal ou OpenStreetMap) e pontos no ranking |
| `agente/titulos.py` | Nome dos imóveis sem códigos nem texto interno da página, e leitura do endereço |
| `agente/sugestoes.py` | Perguntas para refinar a próxima busca |
| `agente/persistencia.py` | Carrinho, conversa, histórico de buscas e custos em banco (SQLite ou Postgres/Supabase) |
| `agente/seguranca.py`, `agente/ui/acesso.py` | Defesas: bloqueio de endereços internos, links seguros, segredos fora das mensagens de erro, CSV sem fórmulas e senha de acesso |
| `agente/llm.py`, `agente/motor.py`, `agente/infra.py`, `agente/eficiencia.py` | Chamadas de IA, motor do grafo, cache/secrets e cálculo de custo por consulta |
| `agente/ui/` | HTML dos cards, CSS e formatação |
| `tests/` | Testes (`pip install -r requirements-dev.txt && pytest`) |
| `requirements.txt` | Dependências (`streamlit`, `openai`, `anthropic`, `requests`, `ddgs`, `curl_cffi`). O `curl_cffi` é opcional: faz as requisições com "impressão digital" de navegador, o que ajuda a verificar anúncios em sites que bloqueiam robôs |
| `agente.db` | Criado automaticamente (SQLite) quando não há `DATABASE_URL`. Na primeira execução importa `cart.json` e `usage_log.json` da versão antiga, se existirem |

## 2. Como rodar

```
pip install -r requirements.txt
streamlit run app.py
```

**Senha de acesso** (recomendada em qualquer app publicado): sem ela, quem tiver o link usa suas chaves de IA e vê seu carrinho, conversa e histórico. Use uma senha longa, que não seja usada em outro lugar.

```
APP_PASSWORD = "uma-senha-longa"
```

**Chaves de API** (Streamlit Community Cloud > Settings > Secrets, ou `.streamlit/secrets.toml` local):

```
OPENAI_API_KEY = "sk-..."
ANTHROPIC_API_KEY = "sk-ant-..."
```

**Opcionais, para uma busca mais estável** (o DuckDuckGo costuma bloquear servidores de nuvem):

```
TAVILY_API_KEY = "tvly-..."   # Tavily: créditos mensais gratuitos (1 por busca básica)
SEARXNG_URL = "https://..."   # sua instância SearXNG (gratuita se hospedada por você; ative o formato json)
APIFY_TOKEN = "apify_api_..." # Apify: lê ZAP/Viva Real/QuintoAndar com proxies residenciais (pago por anúncio)
SERPER_API_KEY = "..."   # resultados do Google via Serper.dev (há créditos gratuitos; confira o plano)
BRAVE_API_KEY = "..."    # Brave Search API (confira o plano)
DDG_PROXY = "http://usuario:senha@host:porta"   # proxy para o DuckDuckGo, se o IP do servidor estiver bloqueado
```

**Banco de dados** (carrinho, conversa, histórico de buscas e custos):

```
DATABASE_URL = "postgresql://usuario:senha@host:5432/postgres"  # Postgres/Supabase: os dados sobrevivem a reinícios
DB_PATH = "/caminho/agente.db"                                   # opcional: onde fica o SQLite (padrão: agente.db)
```

Sem `DATABASE_URL`, usa SQLite local. **No Streamlit Community Cloud o disco é apagado quando o app reinicia**, então lá use Postgres (no Supabase: Project Settings > Database > Connection string, modo pooler). A conexão com banco remoto exige TLS (`sslmode=require`), a menos que a URL defina outro `sslmode`, e as tabelas do app ficam com RLS ligado, para que a API REST do Supabase não as exponha.

Se não houver secrets, o app tenta variáveis de ambiente com os mesmos nomes. Espaços e aspas coladas por engano são removidos.

---

## 3. Como o agente funciona (grafo)

**Ordem das fontes (da mais eficiente para a mais cara):**
1. **Coletores diretos:** o app lê a **página de busca do próprio portal** (QuintoAndar, Loft, Chaves na Mão, e qualquer outro site cuja URL de busca você cadastrar) e a API interna "glue" de ZAP e Viva Real. Cada consulta traz dezenas de anúncios atuais, já com preço e área, sem depender de buscador. Com 8 ou mais anúncios dentro dos critérios, o app **pula o buscador e o fallback pago**.
2. **Apify** (opcional, `APIFY_TOKEN`): para portais que bloqueiam servidores de nuvem (ZAP e Viva Real usam Cloudflare). Você escolhe um ator da Apify Store e cadastra na barra lateral.
3. **Buscadores** (só para os sites que os coletores não cobriram): Serper, Tavily, SearXNG, Brave e DuckDuckGo, nessa ordem no modo Automático.
4. **Busca nativa da IA:** último recurso, paga por busca.

O fluxo é um **grafo de nós**: cada nó faz uma tarefa e uma função de roteamento decide o próximo. Só alguns nós usam IA; o resto é código puro, o que reduz custo e tempo.

```
extract ──► collect (coletores diretos) ──► (8+ anúncios bons?) ──► rank ...
   │                                   └─ não ─► queries ──► search ──► ...
   │
extract ──► (conversa) ──► answer ──► FIM
   │
   ├─► (faltam dados) ──► ask ──► FIM
   │
   └─► queries ──► search ──► (sem resultados?) ──► native ─┐
                      │                                      │
                      └──────────────────────────────────────┴─► rank ─► enrich ─► select
                                                                                   │
                         ┌─ menos de 3 e 1ª tentativa ─► queries (busca relaxada)  │
                         ├─ ainda menos de 3 e fallback ligado ─► native (1x)      │
                         └─ caso contrário ─► compose ─► FIM  ◄────────────────────┘
```

Qualquer erro em um nó desvia para o nó `fail`, que mostra uma mensagem amigável; o erro completo aparece na aba **Debug**.

### Nós

| Nó | O que faz | Usa IA? |
|---|---|---|
| `extract` | Entende a mensagem e extrai bairro, cidade, valor máximo, finalidade (alugar/comprar), **tipo do imóvel**, área, quartos, vagas e extras. Classifica a intenção: nova busca ou conversa sobre as opções atuais. Se a IA falhar, usa regex para valor e área | Sim (curta) |
| `ask` | Se faltar bairro, valor ou tamanho, pergunta ao usuário | Não |
| `answer` | Responde dúvidas sobre as opções já mostradas, sem nova busca | Sim |
| `collect` | **Coletores diretos:** lê a página de busca de cada portal marcado (ou a API glue de ZAP/Viva Real, ou um ator Apify), em paralelo, com cache de 1 h. Extrai os anúncios de dados JSON-LD, do estado Next.js da página ou, se não houver, dos links de anúncio e do texto ao redor. Anúncios vindos daqui já contam como "no ar" e com preço atual, então não precisam ser reabertos | Não |
| `queries` | Monta as buscas (só para os sites que os coletores não cobriram com 3+ anúncios) por site (`site:dominio/imovel ...`) mais uma busca aberta na web. Na 1ª tentativa é estrita (inclui tamanho); na 2ª é relaxada (sem tamanho) | Não |
| `search` | Executa as buscas no DuckDuckGo (2 simultâneas, com pequeno intervalo entre elas), com timeout, troca de backend e cache. Com mais de 4 sites, agrupa as buscas em lotes de 3 sites (operador OR) para fazer menos requisições. Um **disjuntor** interrompe as buscas após 2 timeouts seguidos, **pausa o DuckDuckGo por 10 minutos** nas consultas seguintes (sem perder tempo com timeouts) e aciona a busca nativa da IA. O resultado da busca nativa fica em cache por 30 minutos, para não pagar duas vezes pela mesma busca. Cada site tem **variantes** de busca, da mais específica para a mais simples; se uma vier vazia, tenta a próxima | Não |
| `native` | **Fallback**: usa a busca web nativa do provedor (OpenAI ou Claude) para achar anúncios. Roda no máximo 1 vez por pedido | Sim (com busca paga) |
| `rank` | Descarta o que não é anúncio específico, aplica filtros e pontua os candidatos. Mantém até 10 | Não |
| `enrich` | Abre **todas** as páginas dos candidatos (em paralelo) para confirmar que o anúncio está no ar e ler o preço, a área e o título **atuais**. Reaplica os filtros com os dados novos | Não |
| `select` | Uma chamada de IA que escolhe as 3 melhores entre os candidatos e escreve motivo e alertas | Sim |
| `compose` | Monta a resposta final do chat | Não |
| `fail` | Mensagem de erro amigável | Não |

---

## 4. Regras de qualidade dos resultados

- **Link exato:** só passam URLs de um imóvel específico (ex.: `/imovel/123...`). Páginas de busca ou listagem são descartadas. O link exibido vem sempre do anúncio real encontrado, nunca da IA.
- **Área:** mínimo = área pedida − 10 m² (constante `AREA_TOL_DOWN`). Não há limite superior.
- **Valor:** máximo = valor pedido + 10% (constante `PRICE_TOL`).
- **Tipo de imóvel:** reconhece apartamento, casa, casa de vila, sobrado, casa de condomínio, cobertura, studio/kitnet e terreno. A busca usa o tipo pedido (sem tipo, busca "imóvel"). Anúncios de tipo diferente são descartados (ex.: apartamento numa busca por casa de vila). Se o anúncio indicar só "casa" (sem confirmar vila/sobrado/condomínio) ou não indicar o tipo, ele é mantido com um aviso no card.
- **Cidade:** a cidade pedida precisa aparecer na URL, no título ou na descrição do anúncio. Senão é descartado como "cidade não confirmada".
- **Anúncio fora do ar:** o app abre cada candidato e descarta o que deu 404/410, o que responde "200 OK" com mensagem de *página não encontrada/anúncio expirado/indisponível* e o que redireciona para uma página de busca ou home (comum em ZAP e Viva Real). Anúncios confirmados no ar recebem o selo ✅ e passam na frente no ranking. **Por padrão, anúncios que não puderam ser verificados (site bloqueou a checagem) ficam de fora** e a resposta informa quantos foram omitidos; a opção **Mostrar anúncios não verificados** na barra lateral os inclui, com aviso no card. Instalar o `curl_cffi` aumenta a chance de a verificação passar em sites que bloqueiam robôs.
- **Preço atual:** o preço lido na página do anúncio tem prioridade sobre o do resultado de busca (que pode estar desatualizado). Ordem de confiança na página: dados estruturados (JSON-LD) > título/descrição > valor mais repetido nos dados JSON > corpo. Se o valor da busca diferir mais de 3% do da página, o card avisa ("a busca indicava R$ X; usei o valor atual da página"), e os filtros de valor são reaplicados com o preço corrigido. Preço que só veio da busca recebe um aviso de que pode estar desatualizado.
- **Preço plausível:** ignora condomínio e IPTU ao extrair o valor; ignora valores incoerentes com a finalidade (ex.: preço de venda numa busca de aluguel).
- **Sem valor ou área:** o card mostra "Não informado" ou "Não confirmada" e um aviso. A resposta do chat informa quantas opções vieram sem valor.
- **Finalidade:** se o usuário não disser, é inferida pelo valor (até R$ 20 mil = aluguel; acima = compra) e isso é avisado na resposta.
- **Sem repetição:** uma nova busca não traz imóveis que já estão no carrinho nem os que você descartou (botão *🚫 Descartar* no card); a resposta informa quantos ficaram de fora. A comparação usa o código do anúncio no portal, então vale mesmo se o preço ou o link mudar, e entre ZAP e Viva Real, que usam o mesmo código. O mesmo imóvel anunciado em outros portais tem outro código e ainda pode aparecer.
- Todos os descartes, com o motivo, aparecem em **Debug > Descartados**.

### Locais de referência e perguntas de refinamento

- Escreva no chat os lugares perto dos quais quer ficar ("perto do metrô Faria Lima e do Parque Ibirapuera", até 3). Cada anúncio ganha pontos pela distância em linha reta (até 500 m +4, 1 km +3, 2 km +2, 3,5 km +1) ou por citar o lugar no texto (+3).
- A coordenada vem do portal quando existe (ZAP, Viva Real, Chaves na Mão). Nos demais, a rua do anúncio é localizada no OpenStreetMap (Nominatim), que recebe o nome da referência, a rua, o bairro e a cidade. Limites: 1 consulta por segundo, 25 ruas e 30 s por busca, com cache de 24 h.
- Depois dos resultados, o app sugere até 3 perguntas (reforma, idade do prédio, referências, vagas, quartos). As respostas por botão refazem a busca e mudam o ranking.

## 5. Otimização de custo e velocidade

- Poucas chamadas de IA no caminho normal: `extract` e `select` (2 chamadas), com modelo barato.
- Buscas e leitura de páginas em paralelo.
- **Cache em memória** (1 hora) de buscas e páginas lidas; buscas vazias não são guardadas.
- Pergunta com dados faltando e resposta final não usam IA.
- A busca nativa (paga por busca) só entra como fallback.

---

## 6. Interface

**Barra lateral**
- Provedor (OpenAI ou Claude) e **lista de seleção de modelos** (OpenAI: `gpt-4o-mini`, `gpt-4.1-mini`, `gpt-4.1`, `gpt-4o`; Claude: `claude-haiku-5-5`, `claude-sonnet-5-5`, `claude-opus-5-5`, `claude-haiku-4-5`), com o preço por 1M de tokens ao lado. A opção *Outro (digitar ID)* aceita qualquer modelo. Padrões: `gpt-4o-mini` e `claude-haiku-5-5`.
- Cidade padrão e seleção de sites (por padrão vêm marcados os 5 primeiros; Pilar Homes e Thura estão disponíveis na lista). O bloco **🌐 Domínios dos sites** permite editar o endereço de Tamaras, Pilar Homes e Thura.
- Liga/desliga do fallback de busca nativa.
- **🏗️ Coletores diretos (portais):** liga/desliga, UF padrão, API glue de ZAP/Viva Real (experimental), tabela de **modelos de URL de busca** por site (editável; dá para incluir Tamaras, Pilar Homes e Thura colando a URL de uma busca e trocando bairro/cidade pelos placeholders `{bairro_slug}`, `{cidade_slug}`, `{uf}`, `{aluguel_venda}` etc.) e tabela de **atores Apify** por site. O **Diagnóstico de busca** ganhou o botão *Testar coletores diretos*, e o Debug ganhou a aba **Coletores**.
- **Motor de busca:** *Automático* (usa primeiro os motores com chave, depois o DuckDuckGo), DuckDuckGo, Serper (Google), Brave Search ou **IA (busca nativa)**, que pula o DuckDuckGo e usa a busca da própria IA (paga por busca). Quando o DuckDuckGo está pausado, a barra lateral avisa e oferece reativá-lo.
- **Mostrar anúncios não verificados** (desligado por padrão).
- **🔎 Diagnóstico de busca:** escolhe o backend do DuckDuckGo e o botão *Testar buscas agora* testa cada backend e cada motor com chave (status, resultados, tempo, erro), além da conexão com `html.duckduckgo.com` (200 = ok; 403 = bloqueio) e a versão da `ddgs`.
- **Nova conversa**.
- **💰 Custos e saldo:** preços por 1M de tokens (editáveis), cotação US$→R$ e saldo atual informado.
- **🔑 Diagnóstico das chaves:** mostra de onde vem cada chave (secrets ou variável de ambiente), tamanho e os 4 últimos caracteres; o botão *Testar chaves* valida cada uma.

**Esquerda:** conversa, com altura fixa e scroll próprio.

**Direita (abas: Resultado, Carrinho, Debug e Eficiência; mesma altura da conversa, com scroll):**
- **🏘️ Resultado** (padrão): até 3 cards com posição, site de origem, valor abreviado (ex.: R$ 1,1MM, R$ 850 mil), área, quartos, barra de aderência, motivo, alertas e botão "Abrir anúncio". *🚫 Descartar* tira o imóvel do resultado e das próximas buscas (fica gravado no banco); a lista *Descartados*, no fim da aba, permite restaurar.
- **🐞 Debug:** erros; trace do grafo com tempo por nó; chamadas de IA (prompt enviado, tokens, motivo da parada, resposta); buscas e erros; candidatos; descartados com motivo; estado.
- **🛒 Carrinho:** cada card tem a opção *Guardar no carrinho*. O carrinho compara os imóveis salvos em tabela (preço, área, R$/m², quartos, aderência, link), destaca menor preço, maior área e menor R$/m², tem gráfico de R$/m², permite remover itens e exporta CSV. **Ao clicar em uma linha da tabela, abre a janela de avaliação de pagamento** (veja a seção 6.1). É salvo no banco (veja *Banco de dados* na seção 2).
- **🕘 Histórico:** buscas concluídas, com as 3 opções de cada uma; *Reabrir no Resultado* mostra de novo os cards. A conversa também fica gravada e volta ao abrir o app; *Nova conversa* apaga só a conversa.
- **⚡ Eficiência:**
  - *Última consulta:* custo (US$ e R$), tempo total, tempo de busca, tokens, buscas nativas, cache e gráfico de tempo por etapa.
  - *Acumulado do provedor:* consultas, gasto, custo e tempo médios, gráfico por consulta.
  - *Saldo disponível:* saldo estimado, saldo informado e consultas restantes pelo custo médio.
  - *Limite de uso da API:* requisições e tokens restantes, lidos dos headers da última chamada.

### 6.1 Avaliação de pagamento (janela aberta pelo carrinho)

Vale para imóveis **à venda**. Para aluguel, a janela mostra só o aluguel mensal e o de 12 meses.

Entradas: valor do imóvel (editável, útil para simular negociação ou quando o anúncio não traz preço) e valor da entrada. Premissas editáveis: prazo do financiamento (5 a 35 anos), **amortização extra anual fixa** (R$/ano, paga no 12º mês de cada ano sobre o saldo devedor, com efeito *reduzir prazo* ou *reduzir parcela*; vale só para o financiamento e mostra prazo final e economia em relação ao financiamento sem amortização), prazo do consórcio, mês estimado de contemplação, % financiado (padrão 80%), ITBI + escritura/registro (padrão 4,5%), desconto à vista, seguros, tarifa de avaliação, taxa mensal do contrato, TR estimada, seguro do consórcio e reajuste anual do consórcio (INCC/IPCA).

Cenários calculados e comparados:
- **À vista:** valor com desconto + custos de aquisição; mostra quanto falta em relação à entrada informada.
- **Financiamento** por banco (Caixa, Banco do Brasil, Santander, Itaú, Bradesco), em **SAC** e **Price**: 1ª e última parcela, total pago, custo extra sobre o valor do imóvel, **CET a.a.** e renda mínima (parcela ≤ 30% da renda). Se a entrada for menor que o mínimo exigido (100% − % financiado), ela é ajustada e isso é avisado.
- **Consórcio** por administradora (Caixa, Porto Seguro, Ademicon, Itaú, Sicredi): crédito = valor do imóvel − entrada; parcela = (crédito + taxa de administração + fundo de reserva) / prazo + seguro. O CET considera a contemplação no mês informado e o reajuste anual. A posse do imóvel só ocorre após a contemplação, que **não é garantida** (lance ou sorteio).

A janela destaca o menor custo total, a menor parcela inicial e o menor CET, e mostra tabela e gráfico do total pago.

**Taxas de referência** (editáveis na própria janela): financiamento com taxas mínimas nominais a.a. + TR, segundo reportagens de out/2026 (Exame/MySide: Bradesco 15%, Itaú 12,95%, Santander 12,49%) e de jun/2026 (Caixa 10,26%, Banco do Brasil 11,60%; os dois podem ter reajustado depois). Consórcio: taxas de administração médias divulgadas pelo Serasa (17% a 20%) e fundo de reserva típico de 2%. O botão **Atualizar taxas via web (IA)** pesquisa valores atuais com a busca nativa do provedor (custo de ~US$ 0,01 por busca + tokens, registrado na aba Eficiência).

Limites: valores em moeda de hoje, sem reajustes futuros; as taxas reais dependem de renda, score, relacionamento e entrada; é uma simulação, não substitui a proposta oficial nem aconselhamento financeiro.

### 6.2 Reforma (dentro da janela de pagamento)

A seção **🔨 Reforma** estima o estado do imóvel e o custo de deixá-lo pronto:
- **Estado** em 4 níveis (novo/reformado, bom, regular, precisa de reforma). Por padrão vem de uma heurística grátis (palavras do anúncio, como "reformado" ou "precisa de reforma", e idade do prédio). **Ler descrição e fotos do anúncio** abre a página e extrai descrição, fotos e ano de construção. **Classificar com IA** envia descrição e até 4 fotos ao provedor escolhido (fotos exigem modelo com visão; se as fotos falharem, a análise é só pelo texto; custo registrado na aba Eficiência).
- **Pacotes** com R$/m² (referência e faixa), total e prazo: leve (R$ 250–650/m², pintura e reparos), médio (R$ 700–1.600/m², pisos, banheiro e cozinha parciais) e completo (R$ 1.500–3.800/m², elétrica e hidráulica novas). Ajuste por padrão de acabamento (econômico ×0,8, médio ×1, alto ×1,5). O pacote sugerido segue o estado.
- O pacote escolhido entra no **total pago** de todas as opções como pagamento à vista com recursos próprios, e o prazo da obra aparece na coluna Posse.

- **Somar à carta do consórcio** (opcional): a carta sobe pelo valor da obra e a reforma passa a pagar taxa de administração, fundo de reserva e seguro. A obra só começa depois da contemplação, que não é garantida. À vista e financiamento seguem pagando a reforma com dinheiro próprio.

- **Financiar a reforma** (opcional, nas linhas de financiamento): o financiamento imobiliário comum só cobre a compra, então a obra vira um empréstimo à parte (Price), com taxa, prazo e % financiado editáveis (padrão: 18% a.a., 10 anos, 80% da obra; o resto sai do bolso). A parcela dele soma à 1ª parcela e à renda mínima; o CET do financiamento não inclui esse empréstimo. À vista e consórcio não mudam.

Suposições: custos de São Paulo capital em 2026, mão de obra + material, sem projeto nem móveis planejados (guias Lar Pontual, out/2026, e meutudo, jan/2026); prazos com uma equipe. Ajuste as tabelas `PACOTES` e `PADRAO` em `agente/reforma.py`.

### Sobre o saldo
OpenAI e Anthropic, até onde sei, não informam o saldo financeiro por chave de API. O app desconta o custo de cada consulta do saldo que você digitar. É uma **estimativa** (só considera consultas feitas por este app). O saldo real fica no console de cobrança do provedor.

### Como o custo é calculado
`tokens de entrada × preço de entrada + tokens de saída × preço de saída` (por 1M de tokens) `+ US$ 0,01 por busca nativa`. Para modelos "mini" da OpenAI, soma-se uma estimativa de 8.000 tokens de entrada por busca nativa. Os preços ficam na constante `PRICES` e podem ser ajustados na barra lateral.

---

## 7. Configurações no código (`agente/config.py`)

| Constante | Significado |
|---|---|
| `SITES` | Portais disponíveis e seus domínios (Tamaras = `maramores.com.br`, Pilar Homes = `pilarhomes.com.br`; o domínio da Thura não foi verificado) |
| `MODEL_OPTIONS` | Modelos exibidos na lista de seleção de cada provedor |
| `DEFAULT_MODELS` | Modelo padrão de cada provedor |
| `AREA_TOL_DOWN` | Tolerância de área abaixo do pedido (10 m²) |
| `PRICE_TOL` | Tolerância de valor acima do pedido (10%) |
| `LISTING_RE` e `SITE_PATH` | Padrões de URL que identificam um anúncio específico, por site |
| `PRICES` | Preços de modelos (US$ por 1M de tokens) |
| `SEARCH_FEE` | Taxa por busca nativa (US$ 0,01) |
| `CACHE_TTL` | Tempo do cache (3600 s) |
| `H` (em `app.py`) | Altura dos painéis (560 px) |

---

## 8. Limitações conhecidas

- Muitos portais carregam preço e detalhes via JavaScript; o app lê apenas o HTML, então alguns anúncios ficam sem valor (sinalizado no card).
- O DuckDuckGo pode atrasar ou bloquear IPs de nuvem; nesse caso entra o fallback de busca nativa.
- **Coletores diretos:** os modelos de URL e a leitura das páginas foram testados com páginas simuladas, não contra os portais reais. Portais mudam o layout e alguns bloqueiam IPs de nuvem (ZAP e Viva Real usam Cloudflare). Use *Testar coletores diretos* para ver o que funciona no seu servidor e ajuste os modelos de URL se precisar. Ler páginas de portais pode contrariar os termos de uso deles: use para consulta pessoal.
- A confirmação de cidade usa URL, título e descrição; anúncios legítimos sem a cidade nesses campos podem ser descartados.
- Os dados vêm de busca pública: **confirme preço e disponibilidade no anúncio**.
- Sem `DATABASE_URL`, os dados ficam em SQLite local e somem quando o app reinicia no Streamlit Cloud.
- `APP_PASSWORD` é uma senha única, não um login por pessoa: carrinho, conversa, histórico e custos são **compartilhados entre todos que entram no app** (as tabelas já têm a coluna `usuario` para quando houver login).
- No consórcio contemplado depois de cerca de 1/3 do prazo não existe uma taxa (CET) que represente o custo; o comparativo mostra "—".
- A busca web nativa da Claude precisa estar habilitada no Console da Anthropic.

## 9. Solução de problemas

| Sintoma | O que fazer |
|---|---|
| Erro 401 | Chave recusada. Use *Diagnóstico das chaves* > *Testar chaves*; confira se a chave é do projeto certo e se há variável de ambiente antiga no Codespaces |
| Resposta vazia da IA | O modelo gastou os tokens "pensando". Veja a aba Debug > LLM (motivo da parada) e aumente `max_tokens` ou troque o modelo |
| `DDGSException: No results found` | Significa busca vazia (não é falha de rede). O app tenta variantes mais simples da busca e, se nada vier, aciona o fallback de busca nativa. Veja Debug > Descartados e a aba Buscas |
| Erro persistente de busca (timeout no DuckDuckGo) | Abra **🔎 Diagnóstico de busca > Testar buscas agora**. Se algum backend funcionar (ex.: `bing`), escolha-o. Se a conexão com `html.duckduckgo.com` mostrar 403/timeout, o IP do servidor está bloqueado: configure `SERPER_API_KEY` ou `BRAVE_API_KEY` (ou `DDG_PROXY`) ou ligue o fallback de busca nativa da IA |
| `TimeoutException` / "Todas as buscas falharam" | O DuckDuckGo está limitando ou bloqueando o servidor (comum em nuvem; piora com muitos sites marcados). O app não derruba mais o fluxo: usa o fallback de busca nativa e, sem ele, avisa na resposta. Marque menos sites, mantenha o fallback ligado e tente de novo em alguns minutos |
| Timeout no DuckDuckGo | Reduza o número de sites, atualize `pip install -U ddgs` ou mantenha o fallback de busca nativa ligado |
| Poucos resultados | Veja Debug > Descartados para entender os filtros; amplie valor, bairro ou tamanho |
| Preços ou modelo sem custo | Informe os preços em *Custos e saldo* |
