# Correções do QA «Pinturas Horizonte» (branch de revisão)

Origem: teste manual numa empresa de pintura fictícia (prévia local, Stripe/IA falsos). Cada item abaixo foi reproduzido antes de corrigir.

| # | Problema comprovado | Correção |
|---|---|---|
| 1 | Móvel: «Novo Orçamento», «Nova Despesa» e formulários cortados (overflow 169/493/59 px) | Cabeçalhos das páginas Orçamentos, Despesas e Propostas empilham em ecrã pequeno; botões com `flex-wrap`; linha de itens do orçamento com grelha responsiva; diálogos sem corte horizontal |
| 2 | PDF de proposta com «DOMOS / Instalações & Serviços» em vez da empresa; checklist com WhatsApp/Instagram/site de terceiros | `/api/proposal-settings` devolve os dados reais da empresa ativa (`company_info`, contactos próprios); sem fallbacks para contactos de terceiros nos PDFs de proposta, checklist e pedido a fornecedor |
| 3 | Texto fixo «serviços elétricos e de telecomunicações» e «Deslocação incluída na Grande Lisboa» | Texto da proposta por atividade (elétrica/ITED mantém o texto histórico; as outras ficam neutras); a condição regional só é predefinida na empresa-base; subtítulo «Instalações & Serviços» mantido para empresas elétricas |
| 4 | Unidade sempre «UN» (m² perdido) | A unidade vem do catálogo (ou escreve-se no novo campo «Unidade»), é gravada na linha e mostrada na proposta (`120 m²`) e na checklist |
| 5 | Mão de obra listada como material na checklist | Novo campo `kind` por linha (`material` \| `mao_de_obra`; inferido pela categoria «Mão de Obra…» quando vazio); a checklist só lista material |
| 6 | «Painel Master (SaaS)» no menu de empresas normais | Só aparece a Super Admin |
| 7 | Aviso «+ evento Google Calendar» sem integração | O aviso só menciona o Google Calendar se o servidor devolveu um evento |
| 8 | Sem atividade «Pintura» no registo; catálogo/categorias elétricos | Atividade «Pintura / Remodelação» (perfil mínimo com 3 categorias: tintas & primários, preparação & acessórios, mão de obra); perfis «exclusivos» não misturam o catálogo elétrico; elétrica inalterada |

Fora de âmbito (como pedido): módulos novos de clientes/tarefas, âmbito do «Ponto GPS» (continua com cadeado), Legenda de Quadro/Máscara DIN (ferramentas elétricas, já ocultas para empresas sem a atividade elétrica; os seus PDFs mantêm a marca histórica).
Testes: `backend/tests/test_domus_plans_local.py::test_painting_company_gets_neutral_catalog_texts_and_real_company_data`, `preview/e2e/acceptance-profiles.js`.
