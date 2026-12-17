# Modo NVIDIA interno (teste do operador)

Objetivo: o Diego testar **a sua própria conta** com todas as chamadas de IA a irem para a NVIDIA (Nemotron Ultra), sem clientes. Os termos «Trial»
da NVIDIA só permitem avaliação interna: **não ligar para clientes**. Se o teste correr bem, a produção para clientes exige uma chave comercial própria.

## Garantias
- **Desligado por omissão** e **só para uma lista de contas** (`NVIDIA_INTERNAL_COMPANY_IDS` e/ou `NVIDIA_INTERNAL_EMAILS`). Sem lista, sem chave ou com valores inválidos ⇒ desligado (nunca há «todos»).
- **Troca só o fornecedor.** O servidor continua a decidir o acesso (plano/módulos): a conta precisa do **Complete** para os 8 módulos de IA (ativa-o no painel Super Admin).
- **Todos os módulos** passam pelo mesmo ponto (`emergentintegrations/llm/chat.py`): CFO, contabilista, despesas, faturas, análise bancária, importação de propostas, importação de faturas/stock, verificação de preços/orçamentos. Sem retorno a OpenAI/Gemini: se a NVIDIA falhar, há erro claro.
- Só **texto**: PDF → texto local; imagens/PDF digitalizado → OCR local limitado (`tesseract` na imagem Docker). Demonstrações e contas fora da lista nunca entram.
- Tetos: saída 4096 tokens (máx. 8192), 90 s (máx. 120), 8 chamadas por pedido (máx. 20), 200 chamadas/dia por empresa (máx. 1000; contador por processo).
- Custo: créditos da conta NVIDIA ⇒ **desconhecido** na telemetria (nunca somado como zero). A chave só existe no ambiente do serviço; nunca em código, logs, respostas ou base de dados.

## Como ligar (tu, no Render — serviço do backend → Environment)
```
NVIDIA_INTERNAL_ENABLED=true
NVIDIA_API_KEY=<a tua chave, colada por ti no Render>
NVIDIA_INTERNAL_EMAILS=d.oliveira1986@gmail.com        # e/ou NVIDIA_INTERNAL_COMPANY_IDS=<id da empresa>
NVIDIA_INTERNAL_MODEL=nvidia/nemotron-3-ultra-550b-a55b # opcional; usa o identificador EXATO do catálogo NVIDIA
```
Depois: painel Super Admin → ativar Start e Complete na empresa dessa conta; entrar com a conta e usar os módulos. Para desligar: `NVIDIA_INTERNAL_ENABLED=false`.

## Não coberto
- Fluxos que não passam por um pedido autenticado (p.ex. bots Telegram) continuam no fornecedor normal.
- O identificador exato do modelo («520B»?) não foi verificado: confirma-o no catálogo; o padrão é o da referência oficial lida (`nvidia/nemotron-3-ultra-550b-a55b`).
- Testado só com fornecedor simulado (`httpx.MockTransport`); nenhuma chamada real à NVIDIA foi feita nesta sessão.
