# Demonstração Complete: avaliação dos 8 módulos de IA (evidência por módulo)

**Estado honesto:** nada foi chamado ao vivo (sem chaves de IA, sem rede para fornecedores, sem custos). Todos os testes usam um
fornecedor FALSO; provam autorização, limites, isolamento e falhas claras, não a qualidade de respostas reais. Nenhum modelo/fornecedor
foi alterado e nada foi ativado em produção (continua desligado por omissão; ver `DEMONSTRACAO_24H.md`).

## Tetos aplicados só às demonstrações (`demo_ai.py`, `ai_limits.py`, `emergentintegrations/llm/chat.py`)
| Teto | Valor | Como |
|---|---|---|
| Entrada JSON | 32 KB | middleware guarda o Content-Length; gate recusa 413; sem Content-Length ⇒ 411 (falha fechada) |
| Ficheiro | 1 MiB | idem (multipart) |
| Saída por chamada | 4096 tokens | `max_output_tokens` / `max_completion_tokens` só quando a ContextVar da demo está definida |
| Duração por chamada | 60 s, sem retries (OpenAI) | `http_options.timeout` / `timeout` |
| Chamadas ao fornecedor por autorização | 1 a 3 (ver tabela) | contador no mesmo pedido; excedente ⇒ erro |
| Chamadas por demo / custo por demo / global diário | `DEMO_AI_*` (tetos do código: 30 / 1,00 € / 200) | reserva atómica **do pior caso** antes da chamada |
O custo reservado é o **pior caso conservador** (entrada máxima × tarifa + 4096 tokens de saída × tarifa, por chamada permitida), não a
média; o painel Operação e IA continua a mostrar o perfil «estimado» típico. Os pressupostos (100 000 tokens de entrada para ficheiros,
20 000 para texto) são conservadores mas **não medidos**.

## Por módulo
| Módulo | Modelo declarado | Tarifa? | Chamadas/autorização | Reserva (pior caso) | Estado na demo | Falha quando indisponível | Isolamento | Testado (falso) | NÃO testado ao vivo |
|---|---|---|---|---|---|---|---|---|---|
| Contabilista IA | gemini-3.1-pro-preview | sim | 1 | ~0,04 € | **funciona** | 500 «IA indisponível: <erro≤200>» (claro, mas expõe texto técnico) | prompt só leva o nome da empresa | autorização, tetos, 413/411, falha do fornecedor | resposta real, tokens/custo reais |
| Despesas IA | gemini (extração) + gpt-4o-mini (categorizar em lotes) | sim | até 3 | ~0,14 € | **funciona** | extração devolve `{"error"}` dentro de 200; categorização falha em silêncio (log) | histórico/sugestões via `db` com tenant (teste: nada de outra empresa chega ao prompt) | idem | extração/categorização reais |
| Faturas IA | gemini | sim | 1 | ~0,13 € | **funciona** | `extracted` pode trazer erro dentro de 200 | tenant | idem | OCR real |
| Orçamentos IA | gpt-5.2 | **sim** (1,75 $ / 14 $ por 1M) | 1 | ~0,09 € | **funciona** | JSON ilegível ⇒ 200 com preço 0 e «Erro ao interpretar resposta» (parece resultado) | só atividade da empresa | autorização, reserva, teto de entrada | resposta real |
| CFO IA | gpt-5.4 | **sim** (2,50 $ / 15 $ por 1M) | 1 (stream) | ~0,29 € (contexto até 100 000 tokens) | **funciona** (exige extrato carregado) | erro do fornecedor sobe como 5xx | `_collect_context(db)` por tenant; exige extrato carregado (demo começa vazia) | reserva do pior caso; 400 claro sem extrato | resposta real |
| Análise bancária IA | gemini (PDF) + gpt-4o-mini (lotes) | sim | até 3 | ~0,14 € | **funciona** | categorização com IA falhada ⇒ «outro» em silêncio (parece categorização) | tenant | idem | PDF real |
| Importação de propostas IA | gemini | sim | 1 | ~0,13 € | **funciona** | erro claro (PDF >25 MB 413 já existente) | tenant | idem | PDF real |
| Faturas→stock IA | gemini | sim | 1 | ~0,13 € | **funciona** | 422 claro se não extrair itens (verificado com resposta falsa vazia) | tenant | idem | fatura real |

## Tarifas acrescentadas (tarifa-2026-12-v2)
`gpt-5.2`: 1,75 $ entrada / 14,00 $ saída por 1M tokens; `gpt-5.4`: 2,50 $ / 15,00 $ (tarifa padrão, entrada ≤272 000 tokens; sem batch/flex/priority).
Fontes: páginas oficiais da OpenAI (developers.openai.com: modelos `gpt-5.2`, `gpt-5.4` e «Pricing»), **lidas através de pesquisa; as páginas não
foram abertas diretamente (host não permitido) e a conversão USD→EUR é a fixa 0,92 do código**. Confirmar no painel de faturação antes de ligar.
Limites conservadores adicionais: teto de 300 000 caracteres de texto enviado por chamada (≈100 000 tokens, protege o contexto do CFO) e
4096 tokens de saída (inclui raciocínio). Orçamentos IA: reserva ~0,09 €; CFO IA: ~0,29 € (até 3 análises numa demo de 1 €).

## Impedimentos (módulo, causa, solução)
- **Orçamentos IA e CFO IA:** deixaram de ser impedimento (tarifas oficiais acrescentadas, ver acima). Continuam por validar ao vivo.
- **Custo nunca medido:** a camada `LlmChat` do repositório não devolve tokens; o custo é sempre estimado (limite superior), nunca medido.
  Solução: devolver `usage` dos SDKs e chamar `attach_measured_tokens` (já existe) — alteração global, não feita.
- **«Complete com resultados reais» vazio no início:** a demo começa sem dados; CFO e análises dependem de extratos/despesas. Os fluxos
  manuais (CSV/Excel/OFX, orçamentos, clientes, agenda, serviços, propostas, PDF) funcionam na empresa isolada; dados fictícios de arranque
  não foram criados.

## Fora da demo (achados, NÃO alterados por serem comportamento global)
Sem limite de tamanho em `despesas/faturas/stock` (só propostas 25 MB e banco 10 MB); `price-lookup` devolve 200 com zeros se o JSON for
ilegível; categorização bancária/despesas com falha de IA cai em «outro» sem avisar; `contabilista` expõe até 200 caracteres do erro.

## Fluxos completos (empresa isolada, API + browser)
`test_demo_complete_experience.py`: orçamento (cálculo manual e guardado), propostas, link de assinatura, agenda, pedido de serviço, tudo só
na empresa da demo e sem ver dados de outra empresa. Browser (`preview/e2e/demo-completa.js`): PDF da proposta válido (`%PDF`), 7 módulos
autorizados com fornecedor falso (CFO exige extrato; o teto de 1 € trava a chamada seguinte com 429), 413 acima de 1 MB, tutorial de adesão.
