# IA real das demonstrações com NVIDIA (Nemotron 3 Ultra) — modo explícito, desligado por omissão

Estado: **código na branch de revisão, testado só com fornecedor falso. Nenhuma chamada ao vivo foi feita, nenhum segredo foi pedido ou lido, `main`, Render, vendas e Stripe não foram tocados.**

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
| 2 | Despesas IA (`despesas_ia`) | PDF/JPG/PNG de fatura → JSON; categorização em lotes (texto) | texto extraído do PDF localmente | 1–3 | ✅ PDF com texto · ❌ imagem sem OCR local (recusada) |
| 3 | Faturas IA (`faturas_ia`) | PDF/JPG/PNG → JSON | texto extraído do PDF | 1 | ✅ PDF com texto · ❌ imagem sem OCR local |
| 4 | Orçamentos IA (`orcamentos_ia`) | texto (pesquisa de preço, JSON) | texto | 1 | ✅ |
| 5 | CFO Virtual IA (`cfo_ia`) | texto montado no servidor com os dados da demo (exige extrato carregado, senão 400 antes de qualquer chamada) | texto (resposta única, sem streaming) | 1 | ✅ |
| 6 | Análise Bancária IA (`analise_bancaria_ia`) | CSV/Excel/OFX (sem IA) ou PDF; categorização em lotes (texto) | texto extraído do PDF | 1–3 | ✅ PDF com texto (processamento em segundo plano) · ❌ PDF digitalizado |
| 7 | Importação de Propostas IA (`importacao_propostas_ia`) | PDF | texto extraído do PDF | 1 | ✅ PDF com texto · ❌ digitalizado |
| 8 | Importação de Faturas/Stock IA (`importacao_faturas_stock_ia`) | PDF/JPG/PNG → JSON | texto extraído do PDF | 1 | ✅ PDF com texto · ❌ imagem sem OCR local |

Ficheiros: PDF → texto local (`pypdf`, ≤ 30 páginas; < 40 caracteres ⇒ «digitalizado», recusado). Imagem → OCR local **só se existir o binário `tesseract`** no servidor (`por+eng`); caso contrário recusada **antes** de qualquer pedido (falha fechada). PDFs digitalizados não têm OCR (exigiria rasterizar). **Nunca** se envia binário, base64 nem imagem ao Ultra. Alternativa «modelo multimodal NVIDIA oficialmente compatível»: **não avaliada** (só foi aprovada a leitura da página do Ultra).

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
3. **OCR**: imagens (e PDFs digitalizados) só funcionam com OCR local; este servidor de testes não tem `tesseract`. No Render isso exige instalar o binário (fora do âmbito desta sessão). Até lá, os módulos 2, 3 e 8 funcionam só com PDF com texto.
4. **Qualidade** do Ultra a extrair JSON/valores de faturas portuguesas **não foi medida** (sem chamadas ao vivo): só provado o encaixe técnico com respostas falsas.
5. `NVIDIA_API_KEY` presente ≠ chave válida: erro 401/403 devolve «A NVIDIA recusou as credenciais…».
