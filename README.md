# Monitor de leilões e penhoras — Paredes de Coura

Avisa por email quando aparece um novo leilão, venda ou negócio particular de
bens penhorados no concelho de **Paredes de Coura**. Objetivo: apanhar casas e
terrenos antes que passem despercebidos.

Avisa de **novidades** e também de **alterações** aos leilões que já conhece —
subida do lance, adiamento da data, corte no valor base.

Quatro fontes, um só email:

| Fonte                                                                                  | O que cobre                                       | Ficheiro             |
| -------------------------------------------------------------------------------------- | ------------------------------------------------- | -------------------- |
| [pesquisabenspenhorados.com](https://www.pesquisabenspenhorados.com/leiloes-vendas-financas/) | vendas das Finanças (agrega o Portal das Finanças) | `fonte_financas.py`  |
| [e-leiloes.pt](https://www.e-leiloes.pt/)                                                | execuções judiciais (OSAE) — é onde estão os imóveis | `fonte_eleiloes.py`  |
| [Leilosoc](https://leilosoc.com/pt/category/5-imovel/)                                   | leiloeira privada (execuções, insolvências, banca) | `fonte_leilosoc.py`  |
| [Citius](https://www.citius.mj.pt/portal/consultas/consultasvenda.aspx)                  | registo oficial das vendas judiciais | `fonte_citius.py`    |

Cada fonte tem o seu espaço no `seen.json`, para os IDs não colidirem.

## A página

Além do email, o bot gera uma página com tudo o que já apareceu — um cartão por
leilão, com resumo, valores, prazo, link para o anúncio e para o mapa. Os que
fecham passam para o arquivo, no fundo.

**https://ori-coura.github.io/leiloes-coura-bot/**

O `gerar_pagina.py` não vai à internet: lê só o `seen.json` que o `monitor.py`
gravou. Por isso o estado guarda o item completo e não apenas o ID — os valores
(sobretudo o lance atual) mudam de dia para dia.

## Fonte 1 — pesquisabenspenhorados.com

**O site foi reconstruído de raiz em outubro de 2026** e o scraping antigo deixou
de funcionar (o workflow falhou todos os dias de 10 a 13/10 com "Não encontrei o
bloco de concelhos"). Saiu o ASP.NET e entraram URLs limpos; o endereço antigo
redireciona para `/distrito/<distrito>`.

Acabou o truque do "link vs texto simples" e o `municipalityId`. Agora há um URL
por concelho, o que é bem mais sólido:

```
/distrito/viana-do-castelo/paredes-de-coura
```

Sem anúncios, a página diz "Nenhum anúncio corresponde a estes filtros". Os
cartões são `ul.listings li.listing`, a paginação é `?pagina=N` com 20 por página,
e cada anúncio tem página própria em `/anuncio/<origem>/<referência>` com os
factos em `dl.detail-facts` e o link para a fonte em `a.detail-origin`.

**O agregador passou a incluir também o e-leiloes.pt**, que o GitHub Actions não
alcança por bloqueio de IP — por aqui esses anúncios chegam na mesma ao CI. Os de
origem `eleiloes` levam `duplica_de`, e o monitor descarta-os quando a fonte
direta também correu (no Mac), ficando a versão rica. A recolha é feita toda antes
do processamento, senão o descarte dependia da ordem das fontes e nunca disparava.

## Fonte 2 — e-leiloes.pt

SPA em Vue com uma API JSON pública, sem autenticação:

```
GET /api/EventosMapa/?tableParams={"first":0,"rows":12,"filters":{}}
GET /api/Eventos/<referencia>/
```

O primeiro devolve **todos os eventos do país numa só resposta** (3175 em julho de
2026) e filtra-se `moradaConcelho` localmente. O `/api/Eventos/?tableParams=…`
existe mas pagina a 12 e ignora os filtros no formato óbvio, por isso não se usa.

Atenção: aqui o concelho escreve-se "Paredes **de** Coura" (minúsculo), ao
contrário do agregador das Finanças. A comparação é feita sem acentos nem
maiúsculas, por isso tanto faz.

Por omissão avisa de **tudo** o que houver no concelho — não só imóveis. O volume
é baixíssimo (2 eventos em julho de 2026) e mais vale ver a mais do que perder uma
casa por estar mal classificada. Para restringir a imóveis, põe
`SO_IMOVEIS = True` em `fonte_eleiloes.py`.

Estado verificado em 26/07/2026: nas Finanças, Paredes de Coura sem registos; no
e-leiloes.pt, uma garagem (`LO1493402026`) e uma quota de sociedade
(`NP1227312026`). Nenhuma casa nem terreno.

## Fonte 3 — Leilosoc

Site em Next.js: os lotes vêm dentro do `<script id="__NEXT_DATA__">` de cada
página de categoria, em `props.pageProps.lots`. Sem API nem autenticação.

```
GET /pt/category/5-imovel/?page=N
```

Filtra-se pelo campo `addressLocation`. Só se segue a categoria **Imóveis**
(80 lotes, 7 páginas em julho de 2026); as outras nove categorias multiplicariam
os pedidos por dez sem servir o objetivo. Para as incluir, acrescenta os slugs a
`CATEGORIAS` em `fonte_leilosoc.py`.

## Alterações

Além de leilões novos, o bot compara cada leilão com a versão guardada e avisa
quando muda algum destes campos: valor base, data de fecho, lance atual, valor
mínimo, licitação inicial, modalidade. O resto (descrição reformatada, morada
corrigida) é ignorado para não gerar ruído — a lista está em `CAMPOS_VIGIADOS`,
em `monitor.py`.

## Fontes que ficaram de fora, e porquê

- **Citius / Publicidade da insolvência** (`ConsultasCire.aspx`) — anúncios de
  processos, sem localização nem preço no texto. Diferente de `consultasvenda.aspx`,
  que é a fonte 4 e essa vale muito.
- **Citius / Processos declarativos** (`ConsultaVendaAnuncios.aspx`) — os anúncios
  de venda em insolvência (art.º 164.º CIRE) trazem a localização apenas dentro dos
  documentos anexos, não no texto pesquisável. Ficaria caro e frágil.
- **Portal das Finanças direto** — não expõe listagem própria acessível; o
  agregador `pesquisabenspenhorados.com` já o cobre.
- **Conservatória do Registo Predial** — penhoras registadas não são vendas.

## Fonte 4 — Citius

Registo oficial das vendas em processos executivos. Cobre modalidades que o
e-leiloes não mostra: **venda por negociação particular, carta fechada,
adjudicação**. Foi assim que se encontrou (05/08/2026) um terreno em Formariz,
Paredes de Coura, com valor base de 17 000 €, vendido por negociação particular
— nunca teria aparecido nas outras três fontes.

Três armadilhas, todas custaram tempo:

1. Sem marcar **"Ignorar Datas"** (`chkDatas=on`) a pesquisa devolve sempre 0,
   qualquer que seja o intervalo.
2. A listagem **trunca a descrição** e o concelho costuma ficar do lado cortado
   ("Freguesia de Ch..." era Melgaço). Tem de se abrir o detalhe de cada registo
   em `ConsultasVenda.aspx/GetHtmlDetails`, com `{"htmlId": N}` — o parâmetro
   chama-se `htmlId`, não `id`.
3. O filtro é por **tribunal**, que é onde corre o processo e não onde está o
   bem. O terreno de Formariz estava no Juízo Central Cível de Viana do Castelo,
   não no tribunal de Paredes de Coura (esse não tem registo nenhum). Por isso
   varrem-se os dez tribunais da comarca e procura-se o concelho no texto.

Varre-se só a comarca de Viana do Castelo e só o estado "Em venda": 95 registos,
contra 3655 em venda no país. Varrer o país todo todos os dias seria abusar de um
site do Estado.

Cuidado com falsos positivos: há um executado a morar em **"Coura de Seixas"**
(Caminha), cujos móveis apareciam em nove registos. Por isso o filtro exige
"Paredes de Coura" ou uma freguesia distintiva do concelho — e ficam
deliberadamente de fora nomes comuns noutros lados (Ferreira, Parada, Cunha,
Castanheira, Linhares, Resende).

## Varrimento histórico (05/08/2026)

Varreram-se os 214 tribunais do país e abriram-se os 5651 registos, um a um,
com a descrição completa, à procura de Paredes de Coura em qualquer estado
(em venda, vendido, anulado, suspenso). Resultado: **um único imóvel** — o
terreno de Formariz, já vendido.

Fica de fora o histórico do e-leiloes.pt: o endpoint `EventosResultados` exige
login (`userNotLogged`).

## Onde cada fonte corre — e porquê

O **e-leiloes.pt filtra a porta 443 a IPs estrangeiros e de datacenter**. Do
GitHub Actions o DNS resolve (`83.240.188.181`) mas o TCP nunca abre; do Mac, com
IP português, funciona. Diagnosticado a 26/07/2026, com Leilosoc como controlo.

Por isso:

| Fonte      | GitHub Actions | Mac local |
| ---------- | -------------- | --------- |
| Finanças   | sim            | sim       |
| Leilosoc   | sim            | sim       |
| Citius     | **não**, desde 16/12/2026 | sim |
| e-leiloes  | **não**        | sim       |

As duas que não correm no GitHub estão em `SALTAR_FONTES=eleiloes,citius`, no
workflow. O Citius corria bem a partir do GitHub até 15/12/2026; a partir de
16/12 falhou **as 11 execuções seguintes sem exceção**, ora com 500 ora com
ConnectTimeout, enquanto do Mac continuava a responder 200 em 0,15 s. Um site
em baixo não escolhe a quem responde: o que mudou foi o site passar a recusar
os IPs de datacenter do GitHub, tal como o e-leiloes sempre fez.

Uma fonte em baixo não cala as outras: cada uma é tentada em separado e as boas
produzem aviso na mesma. A página mostra quando cada fonte foi verificada pela
última vez, para não confundires "não há nada" com "não foi visto".

O processo só sai com código 2 — e só então o GitHub manda o email de "Run
failed" — quando a **mesma fonte falha 3 dias seguidos** (`FALHAS_ATE_AVISAR`
em `monitor.py`). Estes sites do Estado vão abaixo sozinhos de vez em quando:
o citius.mj.pt responde 500 durante umas horas e depois volta. Avisar à
primeira enchia a caixa de correio de avisos que não queriam dizer nada, e com
o tempo deixava de se olhar para eles. A contagem fica em `seen.json`, por
fonte, em `falhas_seguidas`, e volta a zero assim que a fonte responde.

**Cuidado com esta contagem quando uma fonte só corre num dos lados.** O
`seen.json` é partilhado entre o GitHub e o Mac, por isso o contador é um só.
Entre 16 e 26/12 o Citius falhava sempre no GitHub e corria no Mac: o Mac punha
o contador a zero, o GitHub subia-o a 3, e saía um email dia sim dia não. Isso
é o que se corrige pondo a fonte no `SALTAR_FONTES` do lado onde não chega —
assim só um dos lados lhe mexe no contador.

Rede de segurança recomendada para o e-leiloes: criar conta no site e configurar
lá um alerta para Paredes de Coura. É push, é grátis, e não pode ser bloqueado
por IP.

## Configuração

### 1. Password de aplicação do Gmail

Com verificação em dois passos ativa na conta Google, cria uma password de
aplicação em <https://myaccount.google.com/apppasswords>. São 16 caracteres.
Não é a password normal do Gmail.

### 2. Secrets no GitHub

Em **Settings → Secrets and variables → Actions → New repository secret**:

| Secret       | Valor                                    |
| ------------ | ---------------------------------------- |
| `EMAIL_USER` | o teu endereço Gmail (remetente)         |
| `EMAIL_PASS` | a password de aplicação de 16 caracteres |
| `EMAIL_TO`   | o endereço que recebe os avisos          |

### 3. Testar o email

Como Paredes de Coura passa meses sem nada, uma execução normal não envia email
e não prova que os secrets estão certos. Para testar: **Actions → Run workflow →
marcar "Enviar só um email de teste"**. O log mostra o comprimento de cada secret
antes de tentar — a password de aplicação tem de dar **16**. Se der outro número,
foi mal copiada.

Erros já apanhados aqui: password colada com um carácter a mais (17), e o mito de
que o Gmail aceita a password com os espaços dos blocos — não aceita, mas o código
tira-os agora.

### 4. Correr

O workflow corre sozinho uma vez por dia (07:00 UTC). Para testar à mão:
**Actions → Monitor leilões Paredes de Coura → Run workflow**.

## Correr localmente

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python monitor.py --dry-run
```

Opções:

| Opção              | O que faz                                                            |
| ------------------ | -------------------------------------------------------------------- |
| `--dry-run`        | mostra o email que enviaria, sem enviar nem gravar `seen.json`        |
| `--init`           | marca tudo o que existe agora como visto, sem enviar email            |
| `--fonte <nome>`   | corre só `financas` ou só `eleiloes`                                  |
| `--url <URL>`      | testa o parser das Finanças contra a listagem de outro concelho       |

Para reconstruir a página a partir do estado já guardado:

```bash
.venv/bin/python gerar_pagina.py
```

Para enviar mesmo a partir do computador:

```bash
EMAIL_USER=... EMAIL_PASS=... EMAIL_TO=... .venv/bin/python monitor.py
```

## Automático no Mac (as três fontes)

O GitHub Actions cobre Finanças e Leilosoc. Para o e-leiloes.pt entrar também,
o `correr.sh` corre localmente as três, gera a página e publica. É chamado pelo
launchd todos os dias às 09:15 — se o Mac estiver desligado a essa hora, corre
assim que acordar.

```
~/Library/LaunchAgents/pt.coura.leiloes.plist
```

Comandos úteis:

```bash
./correr.sh                                              # correr à mão
tail -20 correr.log                                      # ver o que fez
launchctl list | grep leiloes                            # confirmar que está ativo
launchctl unload ~/Library/LaunchAgents/pt.coura.leiloes.plist   # desligar
```

Os segredos do email ficam em `.env`, na raiz do projeto, fora do git:

```
EMAIL_USER=...
EMAIL_TO=...
EMAIL_PASS=<password de aplicação, 16 caracteres>
```

Sem `EMAIL_PASS` preenchida, as execuções locais atualizam a página na mesma mas
rebentam quando houver algo para enviar.

## Se alguma fonte mudar

O script sai com código 2 e a mensagem `ERRO DE SCRAPING: …` quando a estrutura
deixa de bater certo: bloco de concelhos não encontrado, concelho ausente da lista,
o site anuncia N registos mas não se extrai nenhum, o link leva a outro concelho,
ou o `EventosMapa` passa a paginar (detetado por vir menos de 20 concelhos
distintos). Nesse caso o workflow falha e o GitHub avisa por email — é sinal de
rever o código, não de que não há leilões.

## Alternativa sem código

O e-leiloes.pt tem alertas nativos por email para utilizadores registados. Não
dispensa este bot (não cobre as Finanças), mas serve de rede de segurança.

## Fora do âmbito

- penhoras registadas na Conservatória do Registo Predial
