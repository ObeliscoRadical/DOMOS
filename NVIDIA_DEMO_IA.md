# IA real das demonstrações com NVIDIA (Nemotron 3 Ultra) — modo explícito, desligado por omissão

Estado: **código na branch de revisão, não publicado.** QA interno do Diego (iMac, a746f81) confirmou respostas NVIDIA reais em 7 módulos com PDFs de texto fictícios. **Âmbito: só avaliação interna** — os termos oficiais «Trial» da NVIDIA só permitem avaliação interna: **não ligar em produção nem a clientes/prospects**. Nenhum segredo foi pedido ou lido nesta sessão; `main`, Render, faturação e contas não foram tocados.

## O que é
Um modo opcional da IA real das demonstrações (`backend/nvidia_demo.py`). Só atua em demos criadas com `ai_real: true` e **nunca** nos fluxos pagos
(a marca `provider="nvidia"` só existe na ContextVar de demonstração; clientes normais seguem o caminho OpenAI/Gemini inalterado).
Quando ativo numa demo: **zero chamadas a OpenAI/Gemini e sem fallback**. Qualquer falha NVIDIA é um erro claro; configuração incompleta ⇒ IA real das demos **desligada** (503), nunca recai noutro fornecedor.
Regras da demo inalteradas: 24 h, expiração rígida, sem checkout, sem Telegram/e-mail/push, tetos de entrada (32 KB JSON / 1 MiB ficheiro), 300 000 caracteres por chamada, 4096 tokens de saída, 60 s, nº de chamadas por autorização, reserva atómica por demo (≤ 30 chamadas, ≤ 1 €) e global diária (≤ 200).

## Fonte oficial usada (lida em 2026-12-17, só a página pedida)
`https://build.nvidia.com/nvidia/nemotron-3-ultra-550b-a55b/apireference` (especificação OpenAPI incluída na página):
- `POST https://integrate.api.nvidia.com/v1/chat/completions`, `Authorization: Bearer <chave>` (esquema «Token»).
- Modelo: `nvidia/nemotron-3-ultra-550b-a55b` (valor por omissão no código).
- Pedido (`additionalProperties: false`): `model`, `messages` (roles `system|context|user|assistant`, `content` **string**), `temperature`, `top_p`, `max_tokens`, `seed`, `stream`, `stop`, `chat_template_kwargs` (nos exemplos oficiais).
- **Entrada: apenas Texto** (`inputModalities: ["Text"]`); contexto 1 048 576 tokens; «structured output» = falso (os módulos já pedem JSON no prompt e validam).
- Raciocínio **ligado por omissão** e conta para `max_tokens` ⇒ o código envia `chat_template_kwargs: {"enable_thinking": false}` (exemplo oficial) para não gastar o teto de 4096 a «pensar».
- Resposta: `choices[0].message.content`, `finish_reason` ∈ `stop|length`, `usage.{prompt,completion,total}_tokens`. Erros 422/500 (e 202 pendente ⇒ tratado como erro, sem sondagem).
- Termos: «serviço de teste (trial)» regido pelos *NVIDIA API Trial Terms of Service* + licença OpenMDW-1.1 do modelo. **Não abri esses PDFs** — ver bloqueios.
- A página **não publica tarifa em €/$ por token nem limites de pedidos** ⇒ não inventei nenhuma.

## Custo e quota (comprovável)
`NVIDIA_DEMO_COST_BASIS` obrigatório:
- `trial_credits` (por omissão recomendado enquanto não houver tarifa): o teto é o **nº de chamadas** (`DEMO_AI_MAX_CALLS_PER_DEMO`) + quota da conta NVIDIA; o custo em € fica **«desconhecido»** no painel (nunca somado como 0).
- `tariff`: exige `NVIDIA_DEMO_USD_PER_1M_INPUT` e `NVIDIA_DEMO_USD_PER_1M_OUTPUT` (tarifa **verificada por ti**; câmbio fixo 0,92). Aí o teto de 1 € por demo é aplicado com reserva do pior caso (20 000 tokens de entrada «texto» / 100 000 «ficheiro» + 4096 de saída por chamada previstas do módulo).

## Matriz dos 8 módulos (nome, formato, tratamento no modo NVIDIA)
| # | Módulo (chave) | Formato de entrada | O que o Ultra recebe | Chamadas máx. | Estado (testado com fornecedor falso) |
|---|---|---|---|---|---|
| 1 | Contabilista IA (`contabilista_ia`) | texto (chat) | texto | 1 | ✅ **primeiro a testar** — caminho mínimo, sem ficheiros |
| 2 | Despesas IA (`despesas_ia`) | PDF/JPG/PNG de fatura → JSON; categorização em lotes (texto) | texto extraído do PDF localmente | 1–3 | ✅ PDF com texto · ✅ imagem JPG/PNG por OCR local |
| 3 | Faturas IA (`faturas_ia`) | PDF/JPG/PNG → JSON | texto extraído do PDF | 1 | ✅ PDF com texto · ✅ imagem JPG/PNG por OCR local |
| 4 | Orçamentos IA (`orcamentos_ia`) | texto (pesquisa de preço, JSON) | texto | 1 | ✅ |
| 5 | CFO Virtual IA (`cfo_ia`) | texto montado no servidor com os dados da demo (exige extrato carregado, senão 400 antes de qualquer chamada) | texto (resposta única, sem streaming) | 1 | ✅ |
| 6 | Análise Bancária IA (`analise_bancaria_ia`) | CSV/Excel/OFX (sem IA) ou PDF; categorização em lotes (texto) | texto extraído do PDF | 1–3 | ✅ PDF com texto (processamento em segundo plano) · ✅ PDF digitalizado (≤ 3 páginas) por OCR local |
| 7 | Importação de Propostas IA (`importacao_propostas_ia`) | PDF | texto extraído do PDF | 1 | ✅ PDF com texto · ✅ digitalizado (≤ 3 páginas) por OCR local |
| 8 | Importação de Faturas/Stock IA (`importacao_faturas_stock_ia`) | PDF/JPG/PNG → JSON | texto extraído do PDF | 1 | ✅ PDF com texto · ✅ imagem JPG/PNG por OCR local |

Ficheiros: PDF com camada de texto → texto local (`pypdf`, ≤ 30 páginas). Imagens JPG/PNG e PDF digitalizado → **OCR local limitado** (secção abaixo). **Nunca** se envia binário, base64 nem imagem ao Ultra, só texto (marcado «obtido por OCR local, pode conter erros de leitura»). Modelo multimodal NVIDIA: não avaliado nem necessário.

## OCR local seguro (`backend/ocr_local.py`)
- **Dependências:** binário `tesseract` com dados `por` e `eng` (pacotes Debian `tesseract-ocr tesseract-ocr-por tesseract-ocr-eng`, instalados no `backend/Dockerfile`), `pypdfium2==5.15.2` (rasterização de PDF, roda sem bibliotecas de sistema) e Pillow (já existia). Livres, sem serviços pagos nem rede.
- **Processo separado:** o ficheiro é lido por um *worker* (`python -I ocr_local.py --worker …`) com limites do sistema: memória 1,5 GB (`RLIMIT_AS`), CPU 60 s, ficheiros criados ≤ 64 MB, sem core dumps; tempo total 70 s (25 s por página no tesseract); grupo de processos próprio morto por inteiro ao exceder o tempo; ambiente mínimo (sem `NVIDIA_API_KEY`, Mongo, JWT…).
- **Validação:** assinatura do ficheiro (não extensão/MIME): só `%PDF-`, PNG, JPEG; tamanho ≤ 5 MB (as demos já limitam a 1 MiB); pixéis lidos do cabeçalho **antes** de decodificar (≤ 12 MP, bombas de descompressão recusadas); PDF cifrado ou corrompido recusado; **máx. 3 páginas** (acima recusa em vez de truncar); página PDF > 2000 pt recusada; imagens reorientadas (EXIF) e reduzidas a ≤ 2400 px.
- **Temporários:** um diretório `0700` por pedido, apagado sempre (sucesso, erro, tempo ou memória). **Um OCR de cada vez** (os outros esperam ≤ 8 s e recebem «ocupado»), para proteger instâncias pequenas.
- **Mensagens claras:** «O OCR de imagens/PDF digitalizado não está instalado neste servidor», «PDF digitalizado com N páginas: o máximo é 3», «Imagem demasiado grande (máx. 12 megapíxeis)», «PDF protegido por palavra-passe», «excedeu o tempo limite», «limites de memória», «texto legível» (imagem em branco/desfocada). Sem caminhos nem conteúdo nas mensagens.
- **Compatibilidade Render:** o `backend/Dockerfile` (usado pelo blueprint `render.yaml`) passa a instalar o tesseract; **um serviço Render com runtime Python nativo (não Docker) não tem `apt`**: aí o OCR fica indisponível e os módulos respondem «OCR não instalado» (PDF com texto continua a funcionar). Não verifiquei qual é o runtime do serviço existente. A imagem Docker **não foi construída aqui** (sem daemon/`deb.debian.org` nesta sessão); o equivalente foi validado em Ubuntu 24.04 (tesseract 5.3.4, por+eng) com os testes.
- **Custo de recursos:** +~60 MB de imagem (tesseract+dados) e ~100–600 ms por página; ≤ 3 páginas por documento.

## Passos de configuração (sem valores no chat; ficam no Render/ambiente)
1. Deploy do SHA desta branch (quando decidires promover).
2. Variáveis do serviço: `DEMO_AI_ENABLED=true`, `DEMO_AI_COST_AUTHORIZATION=<referência>`, `DEMO_AI_MAX_CALLS_PER_DEMO=15`, `DEMO_AI_MAX_COST_EUR_PER_DEMO=1.00`, `DEMO_AI_GLOBAL_DAILY_CALLS=20`,
   `DEMO_AI_PROVIDER=nvidia`, `NVIDIA_API_KEY=<segredo — só no cofre/Render>`, `NVIDIA_DEMO_COST_BASIS=trial_credits` (ou `tariff` + as duas tarifas). `NVIDIA_DEMO_MODEL` é opcional.
3. Reiniciar; em Super Admin → Demos, a lista de demos (`GET /api/superadmin/demos`, campo `ai`) mostra `provider: nvidia` e se está pronto, sem segredos.
4. Criar **uma** demo nova com «IA real» (o opt-in só se escolhe à criação; não há botão para ligar numa demo existente).
5. Smoke test, um módulo de cada vez: começar por **Contabilista IA** (texto). Depois Orçamentos; depois PDFs com texto (não digitalizados) nos restantes; CFO exige extrato.
6. No fim: `DEMO_AI_ENABLED=false` (ou remover `DEMO_AI_PROVIDER`).

## Logs e segredos
`logging` só regista módulo, estado HTTP, duração e contagens de tokens; nunca a chave, cabeçalhos, corpo de pedido/resposta nem texto de documentos. Erros mostrados ao utilizador são frases fixas (sem corpo do fornecedor). Testes verificam que a chave de teste não aparece em respostas nem em logs.

## Bloqueios e riscos abertos
1. **Termos «Trial»**: a página rege o serviço pelos *NVIDIA API Trial Terms of Service* (não lidos por mim). Confirma que o uso em demonstrações a potenciais clientes é permitido antes de ligar.
2. **Sem tarifa nem limites de taxa publicados** na página ⇒ custo fica «desconhecido»; o teto efetivo é o nº de chamadas + quota da conta.
3. **OCR**: depende do `tesseract` instalado (Dockerfile). Em runtime Python nativo no Render não há `apt`; confirmar o tipo de serviço antes de promover. A qualidade do OCR em fotos reais (sombras, inclinação, manuscritos) não foi medida — só texto impresso nítido fictício.
4. **Qualidade** do Ultra em JSON/valores já foi confirmada pelo teu QA interno para 7 módulos (PDFs de texto); falta confirmar o CFO e as imagens/PDFs digitalizados com OCR.
5. `NVIDIA_API_KEY` presente ≠ chave válida: erro 401/403 devolve «A NVIDIA recusou as credenciais…».
