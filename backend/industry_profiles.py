"""
DOMOS Industry Profile Engine.
Define presets técnicos por setor de atividade e regras de unificação
para empresas mono e multisserviços.
"""
from typing import List, Dict, Any, Optional
from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException

INDUSTRY_PROFILES: Dict[str, Dict[str, Any]] = {
    "eletricidade": {
        "id": "eletricidade",
        "name": "Eletricidade",
        "icon": "Zap",
        "description": "Instalações elétricas residenciais, comerciais e industriais, quadros, iluminação e carregadores VE.",
        "badge_color": "yellow",
        "terms": {
            "asset_singular": "Quadro / Instalação",
            "asset_plural": "Quadros & Circuitos",
            "service_singular": "Intervenção Elétrica",
            "service_plural": "Intervenções Elétricas",
            "technician_title": "Eletricista",
            "inspection_term": "Certificação Elétrica / CERTIEL",
            "preventive_title": "Manutenção Preventiva de Quadros",
        },
        "categories": [
            {
                "id": "quadros_protecoes",
                "name": "Quadros & Proteções",
                "items": [
                    {"name": "Disjuntor Magnetotérmico 1P+N 10A / 16A / 20A / 32A", "unit": "un"},
                    {"name": "Interruptor Diferencial 2P 40A 30mA", "unit": "un"},
                    {"name": "Interruptor Diferencial 4P 63A 30mA", "unit": "un"},
                    {"name": "Descarregador de Sobretensões (DPS) Tipo 2", "unit": "un"},
                    {"name": "Quadro Elétrico DIN saliente / encastrar", "unit": "un"},
                    {"name": "Barramento de cobre neutro / terra", "unit": "un"},
                    {"name": "Contactor modular 20A / 25A", "unit": "un"},
                ],
            },
            {
                "id": "cabos_condutores",
                "name": "Cabos & Condutores",
                "items": [
                    {"name": "Cabo H07V-U / H07V-R (1.5mm, 2.5mm, 4mm, 6mm)", "unit": "m"},
                    {"name": "Cabo H07RN-F de borracha para exterior", "unit": "m"},
                    {"name": "Cabo VAV / XV 3G1.5, 3G2.5, 5G4, 5G6", "unit": "m"},
                    {"name": "Tubo corrugado anelado / VD", "unit": "m"},
                    {"name": "Calha técnica saliente com tampa", "unit": "m"},
                ],
            },
            {
                "id": "aparelhagem_iluminacao",
                "name": "Aparelhagem & Iluminação",
                "items": [
                    {"name": "Tomada 2P+T Schuko 16A", "unit": "un"},
                    {"name": "Interruptor simples / comutador de escada / inversor", "unit": "un"},
                    {"name": "Projetor LED exterior IP65", "unit": "un"},
                    {"name": "Downlight LED encastrar 18W / 24W", "unit": "un"},
                    {"name": "Fita LED 24V com driver e perfil alumínio", "unit": "m"},
                    {"name": "Sensor de movimento e presença PIR 360º", "unit": "un"},
                ],
            },
            {
                "id": "mobilidade_ve",
                "name": "Mobilidade Elétrica (VE)",
                "items": [
                    {"name": "Carregador Wallbox monofásico 7.4kW / trifásico 22kW", "unit": "un"},
                    {"name": "Cabo de carregamento Tipo 2", "unit": "un"},
                    {"name": "Proteção dedicada VE (Diferencial Tipo A-EV)", "unit": "un"},
                ],
            },
        ],
        "service_types": [
            {"value": "instalacao_eletrica", "label": "Instalação Elétrica", "color": "blue"},
            {"value": "avaria_curto_circuito", "label": "Avaria / Curto-Circuito", "color": "red"},
            {"value": "montagem_quadro", "label": "Montagem de Quadro Elétrico", "color": "yellow"},
            {"value": "certificacao_certiel", "label": "Certificação / Termo de Responsabilidade", "color": "cyan"},
            {"value": "posto_carregamento_ve", "label": "Instalação Carregador VE", "color": "green"},
            {"value": "preventiva_termografia", "label": "Manutenção Preventiva / Termografia", "color": "purple"},
        ],
        "labor_types": [
            {"type": "eletricista_oficial", "description": "Eletricista Oficial de 1ª", "cost_hour": 16.0, "sell_hour": 32.0},
            {"type": "eletricista_ajudante", "description": "Ajudante de Eletricista", "cost_hour": 10.0, "sell_hour": 20.0},
            {"type": "tecnico_responsavel", "description": "Técnico Responsável de Instalações", "cost_hour": 25.0, "sell_hour": 55.0},
        ],
        "productivity_items": [
            {"item": "Instalação de Tomada / Interruptor", "unit": "un", "time_min": 15, "difficulty": "baixa", "technician": "eletricista", "loss_pct": 5},
            {"item": "Passagem de cabo em tubagem existente", "unit": "m", "time_min": 3, "difficulty": "baixa", "technician": "eletricista", "loss_pct": 5},
            {"item": "Montagem e ligação de Quadro Elétrico 24 módulos", "unit": "un", "time_min": 180, "difficulty": "alta", "technician": "eletricista", "loss_pct": 5},
            {"item": "Instalação de Wallbox VE", "unit": "un", "time_min": 120, "difficulty": "media", "technician": "eletricista", "loss_pct": 5},
        ],
        "preventive_checklists": [
            "Reaperto de todos os bornes e barramentos do quadro elétrico",
            "Teste de disparo do botão de teste de todos os interruptores diferenciais",
            "Medição do valor da resistência de terra com telurómetro (Ω)",
            "Inspeção termográfica para deteção de pontos quentes em disjuntores",
            "Verificação do estado do descarregador de sobretensões (DPS)",
        ],
        "ai_rules": "Setor Elétrico PT: Utilize normas RTIEBT / DGEG, mencione disjuntores adequados às secções de cabo (1.5mm->10A/16A, 2.5mm->16A/20A, 4mm->25A, 6mm->32A), considere custos de deslocação em Portugal e coeficientes de perda de 5-10% em cabos.",
    },

    "ited": {
        "id": "ited",
        "name": "Telecomunicações / ITED",
        "icon": "Network",
        "description": "Infraestruturas de telecomunicações em edifícios (ITED/ITUR), bastidores, fibra ótica e redes estruturadas.",
        "badge_color": "blue",
        "terms": {
            "asset_singular": "Bastidor / ATI",
            "asset_plural": "Bastidores & ATI/ATE",
            "service_singular": "Intervenção ITED / Rede",
            "service_plural": "Intervenções ITED / Redes",
            "technician_title": "Técnico ITED / Redes",
            "inspection_term": "Certificação ITED / Ensaio Fluke",
            "preventive_title": "Auditoria e Certificação de Rede",
        },
        "categories": [
            {
                "id": "cablagem_estruturada",
                "name": "Cablagem Estruturada & Redes",
                "items": [
                    {"name": "Cabo UTP Cat6 / Cat6A LSZH", "unit": "m"},
                    {"name": "Cabo FTP / S-FTP blindado para exterior", "unit": "m"},
                    {"name": "Tomada RJ45 Cat6 fêmea (Keystone)", "unit": "un"},
                    {"name": "Patch Panel 24 portas Cat6 / Cat6A 1U", "unit": "un"},
                    {"name": "Patch Cord RJ45 Cat6 0.5m / 1m / 2m / 5m", "unit": "un"},
                    {"name": "Guia de cabos horizontal 1U", "unit": "un"},
                ],
            },
            {
                "id": "fibra_optica_ited",
                "name": "Fibra Ótica & ITED",
                "items": [
                    {"name": "Cabo Fibra Óptica Monomodo 9/125 OS2 (2/4/8/12 fibras)", "unit": "m"},
                    {"name": "Pigtail SC/APC / LC/APC", "unit": "un"},
                    {"name": "Painel de Distribuição Óptica (ODF) 1U", "unit": "un"},
                    {"name": "Acopladores ópticos SC/APC simplex / duplex", "unit": "un"},
                    {"name": "Quadro ATI / ATE ITED certificado", "unit": "un"},
                    {"name": "Repartidor de Par de Cobre (RC-PC) / Coaxial (RC-CC)", "unit": "un"},
                ],
            },
            {
                "id": "bastidores_ativos",
                "name": "Bastidores & Equipamento Ativo",
                "items": [
                    {"name": "Bastidor Rack 19'' de parede 6U / 9U / 12U", "unit": "un"},
                    {"name": "Bastidor Rack 19'' de chão 24U / 42U", "unit": "un"},
                    {"name": "Régua de alimentação PDU 8 tomadas para rack", "unit": "un"},
                    {"name": "Switch Gigabit Gerível 24/48 portas PoE+", "unit": "un"},
                    {"name": "Access Point Wi-Fi 6 empresarial", "unit": "un"},
                    {"name": "Router / Firewall de Borda", "unit": "un"},
                ],
            },
        ],
        "service_types": [
            {"value": "cablagem_estruturada", "label": "Cablagem Estruturada Cat6/Cat6A", "color": "blue"},
            {"value": "fusao_fibra", "label": "Fusão e Conectorização de Fibra Óptica", "color": "cyan"},
            {"value": "montagem_bastidor", "label": "Montagem e Organização de Bastidor", "color": "purple"},
            {"value": "certificacao_ited", "label": "Certificação ITED / Relatório de Ensaios", "color": "green"},
            {"value": "instalacao_wifi", "label": "Instalação de Rede Wi-Fi Empresarial", "color": "yellow"},
            {"value": "avaria_rede", "label": "Resolução de Avarias de Rede / Link Down", "color": "red"},
        ],
        "labor_types": [
            {"type": "tecnico_ited", "description": "Técnico Instalador ITED/ITUR", "cost_hour": 18.0, "sell_hour": 38.0},
            {"type": "especialista_fibra", "description": "Especialista em Fusão de Fibra Óptica", "cost_hour": 22.0, "sell_hour": 48.0},
            {"type": "engenheiro_telecom", "description": "Engenheiro / Projetista ITED", "cost_hour": 30.0, "sell_hour": 65.0},
        ],
        "productivity_items": [
            {"item": "Crimpagem / Terminação de tomada RJ45 Keystone", "unit": "un", "time_min": 10, "difficulty": "baixa", "technician": "tecnico_ited", "loss_pct": 5},
            {"item": "Fusão de fibra óptica e acondicionamento em cassete", "unit": "un", "time_min": 25, "difficulty": "alta", "technician": "especialista_fibra", "loss_pct": 10},
            {"item": "Montagem e patch cord de bastidor 12U completo", "unit": "un", "time_min": 240, "difficulty": "alta", "technician": "tecnico_ited", "loss_pct": 5},
            {"item": "Ensaio e certificação com Fluke por ponto de rede", "unit": "un", "time_min": 8, "difficulty": "media", "technician": "tecnico_ited", "loss_pct": 0},
        ],
        "preventive_checklists": [
            "Inspeção visual e organização de patch cords no bastidor",
            "Verificação dos LEDs de estado e portas de switches e routers",
            "Limpeza de pó dos filtros de ventilação do bastidor",
            "Teste de atenuação de enlaces de fibra óptica crítica",
            "Auditoria de portas PoE ativas e temperaturas dos equipamentos",
        ],
        "ai_rules": "Setor ITED/Telecom PT: Aplique o Manual ITED (4ª edição) da ANACOM, regras de atenuação óptica máxima em dB, distinção de classes de cablagem Cat6/Cat6A e categorias de ATI/ATE.",
    },

    "cctv": {
        "id": "cctv",
        "name": "CCTV / Videovigilância",
        "icon": "Video",
        "description": "Sistemas de videovigilância IP/HD, câmaras, gravadores NVR/DVR, controlo de acessos e segurança eletrónica.",
        "badge_color": "purple",
        "terms": {
            "asset_singular": "Câmara / Gravador",
            "asset_plural": "Câmaras & NVRs",
            "service_singular": "Intervenção CCTV",
            "service_plural": "Intervenções CCTV",
            "technician_title": "Técnico de Segurança / CCTV",
            "inspection_term": "Auditoria de Cobertura e Gravação",
            "preventive_title": "Manutenção Preventiva de CCTV",
        },
        "categories": [
            {
                "id": "camaras_cctv",
                "name": "Câmaras de Segurança",
                "items": [
                    {"name": "Câmara IP Dome 4MP / 8MP 4K IR exterior IP67", "unit": "un"},
                    {"name": "Câmara IP Bullet 4MP / 8MP Darkfighter/ColorVu", "unit": "un"},
                    {"name": "Câmara PTZ motorizada com zoom óptico 25x", "unit": "un"},
                    {"name": "Câmara com IA e reconhecimento de matrículas (LPR)", "unit": "un"},
                    {"name": "Caixa de junção estanque para câmara", "unit": "un"},
                ],
            },
            {
                "id": "gravadores_armazenamento",
                "name": "Gravadores & Armazenamento",
                "items": [
                    {"name": "NVR IP 4 canais / 8 canais PoE integrado", "unit": "un"},
                    {"name": "NVR IP 16 canais / 32 canais 4K 2x RJ45", "unit": "un"},
                    {"name": "Disco Rígido Especial Vigilância 2TB / 4TB / 8TB (WD Purple / Seagate Skyhawk)", "unit": "un"},
                    {"name": "Switch PoE dedicado para câmaras 4+2 / 8+2 portas", "unit": "un"},
                    {"name": "Fonte de alimentação ininterrupta (UPS) para CCTV", "unit": "un"},
                ],
            },
            {
                "id": "cabos_acessorios_cctv",
                "name": "Cabos & Acessórios de Instalação",
                "items": [
                    {"name": "Cabo UTP Cat6 100% cobre exterior", "unit": "m"},
                    {"name": "Baluns de vídeo passivos HD", "unit": "par"},
                    {"name": "Conetores RJ45 blindados com proteção", "unit": "un"},
                    {"name": "Placa de aviso legal 'Zona Vigiada por CCTV' (Lei 34/2013)", "unit": "un"},
                ],
            },
        ],
        "service_types": [
            {"value": "instalacao_cctv", "label": "Instalação de Sistema CCTV Novo", "color": "blue"},
            {"value": "ajuste_cameras", "label": "Ajuste de Ângulo, Foco e Visão Noturna", "color": "yellow"},
            {"value": "avaria_sem_imagem", "label": "Avaria: Câmara sem Imagem / Offline", "color": "red"},
            {"value": "substituicao_disco", "label": "Substituição / Expansão de Disco NVR", "color": "purple"},
            {"value": "configuracao_app", "label": "Configuração de App Móvel e Acesso Remoto", "color": "green"},
            {"value": "preventiva_cctv", "label": "Manutenção Preventiva e Limpeza de Ópticas", "color": "cyan"},
        ],
        "labor_types": [
            {"type": "tecnico_cctv", "description": "Técnico de Videovigilância e Segurança", "cost_hour": 17.0, "sell_hour": 36.0},
            {"type": "programador_seguranca", "description": "Técnico de Configuração de Redes & VMS", "cost_hour": 22.0, "sell_hour": 46.0},
        ],
        "productivity_items": [
            {"item": "Instalação e afinação de câmara IP exterior", "unit": "un", "time_min": 75, "difficulty": "media", "technician": "tecnico_cctv", "loss_pct": 5},
            {"item": "Configuração inicial de NVR e gravação por eventos IA", "unit": "un", "time_min": 90, "difficulty": "media", "technician": "tecnico_cctv", "loss_pct": 0},
            {"item": "Configuração de acesso remoto seguro e app no smartphone", "unit": "un", "time_min": 30, "difficulty": "baixa", "technician": "tecnico_cctv", "loss_pct": 0},
        ],
        "preventive_checklists": [
            "Limpeza das lentes e cúpulas de todas as câmaras",
            "Verificação do estado SMART dos discos rígidos de gravação",
            "Confirmação de que o histórico de gravação cumpre o prazo legal (máx 30 dias - CNPD)",
            "Teste de visualização noturna e alcance dos iluminadores de infravermelho",
            "Verificação do relógio e sincronização NTP do gravador",
        ],
        "ai_rules": "Setor CCTV PT: Lembre-se das regras legais em Portugal (Lei 34/2013, CNPD - limite de 30 dias de gravação, placas de aviso obrigatórias), cálculo de largura de banda e dias de armazenamento por TB.",
    },

    "avac": {
        "id": "avac",
        "name": "AVAC / Climatização",
        "icon": "Flame",
        "description": "Ar condicionado, bombas de calor, ventilação mecânica, tratamento de ar e refrigeração.",
        "badge_color": "cyan",
        "terms": {
            "asset_singular": "Equipamento AVAC",
            "asset_plural": "Unidades & Máquinas AVAC",
            "service_singular": "Intervenção AVAC",
            "service_plural": "Intervenções AVAC",
            "technician_title": "Técnico de Climatização / Gases Fluorados",
            "inspection_term": "Certificação de Gases / Ensaio de Pressão",
            "preventive_title": "Manutenção Preventiva & Higienização",
        },
        "categories": [
            {
                "id": "equipamentos_ar_condicionado",
                "name": "Equipamentos de Climatização",
                "items": [
                    {"name": "Mono-Split Mural Inverter 9000 BTU / 12000 BTU / 18000 BTU / 24000 BTU", "unit": "un"},
                    {"name": "Multi-Split Unidade Exterior 2x1 / 3x1 / 4x1", "unit": "un"},
                    {"name": "Unidade Interior Conduta com plenum", "unit": "un"},
                    {"name": "Bomba de Calor AQS (Águas Quentes Sanitárias) 200L / 300L", "unit": "un"},
                    {"name": "Unidade de Ventilação com Recuperação de Calor (VMC)", "unit": "un"},
                ],
            },
            {
                "id": "gases_tubagens_avac",
                "name": "Gases, Tubagens & Isolamento",
                "items": [
                    {"name": "Gás Refrigerante R32 / R410A / R134a", "unit": "kg"},
                    {"name": "Tubo de cobre isolado para refrigeração 1/4'' + 3/8''", "unit": "m"},
                    {"name": "Tubo de cobre isolado para refrigeração 1/4'' + 1/2''", "unit": "m"},
                    {"name": "Tubo de drenagem de condensados reforçado 16mm/20mm", "unit": "m"},
                    {"name": "Bomba de condensados mini para split", "unit": "un"},
                    {"name": "Calha de acabamento para tubagem AVAC", "unit": "m"},
                ],
            },
            {
                "id": "consumiveis_manutencao_avac",
                "name": "Filtros & Consumíveis de Limpeza",
                "items": [
                    {"name": "Spray higienizante e desinfetante antibacteriano", "unit": "un"},
                    {"name": "Suporte de parede com amortecedores silent blocks", "unit": "par"},
                    {"name": "Filtro G4 / F7 para unidade de tratamento de ar", "unit": "un"},
                ],
            },
        ],
        "service_types": [
            {"value": "instalacao_split", "label": "Instalação de Ar Condicionado (Split / Multi)", "color": "blue"},
            {"value": "limpeza_higienizacao", "label": "Higienização e Limpeza de Filtros/Permutador", "color": "green"},
            {"value": "recarga_gas", "label": "Deteção de Fuga e Carga de Gás Refrigerante", "color": "yellow"},
            {"value": "avaria_nao_arrefece", "label": "Avaria: Não Arrefece / Não Aquece", "color": "red"},
            {"value": "fuga_condensados", "label": "Avaria: Fuga de Água nos Condensados", "color": "purple"},
            {"value": "preventiva_anual_avac", "label": "Manutenção Preventiva Periódica AVAC", "color": "cyan"},
        ],
        "labor_types": [
            {"type": "tecnico_avac", "description": "Técnico Certificado de Gases Fluorados (TIM II/III)", "cost_hour": 18.5, "sell_hour": 38.0},
            {"type": "ajudante_avac", "description": "Ajudante de Climatização", "cost_hour": 10.0, "sell_hour": 20.0},
        ],
        "productivity_items": [
            {"item": "Instalação completa de Mono-Split (unidade int + ext até 4m)", "unit": "un", "time_min": 210, "difficulty": "alta", "technician": "tecnico_avac", "loss_pct": 5},
            {"item": "Higienização profunda, limpeza de turbina e filtros", "unit": "un", "time_min": 45, "difficulty": "baixa", "technician": "tecnico_avac", "loss_pct": 0},
            {"item": "Ensaio de azoto, vácuo e teste de estanquidade", "unit": "un", "time_min": 60, "difficulty": "media", "technician": "tecnico_avac", "loss_pct": 0},
        ],
        "preventive_checklists": [
            "Limpeza e desinfeção química de filtros e permutadores",
            "Verificação e desobstrução da linha de esgoto de condensados",
            "Medição de pressões de funcionamento e temperaturas de saída (Delta T)",
            "Inspeção visual de apoios antivibráticos da unidade exterior",
            "Registo de ensaios no livro de manutenção de gases fluorados",
        ],
        "ai_rules": "Setor AVAC PT: Considere os tipos de gás R32 e R410A, obrigatoriedade de vácuo a <500 microns, cálculo de potência térmica (BTU/kW por m2: média 600-800 BTU/m2 em habitação) e certificação APA/Gases Fluorados.",
    },

    "canalizacao": {
        "id": "canalizacao",
        "name": "Canalização",
        "icon": "Droplet",
        "description": "Redes de água fria/quente, esgotos, louças sanitárias, bombas de pressão e desentupimentos.",
        "badge_color": "blue",
        "terms": {
            "asset_singular": "Instalação Hidráulica",
            "asset_plural": "Instalações & Equipamentos Hidráulicos",
            "service_singular": "Intervenção de Canalização",
            "service_plural": "Intervenções de Canalização",
            "technician_title": "Canalizador / Picheleiro",
            "inspection_term": "Teste de Estanqueidade e Pressão",
            "preventive_title": "Inspeção e Desobstrução Preventiva",
        },
        "categories": [
            {
                "id": "tubagens_acessorios_agua",
                "name": "Tubagens & Acessórios de Água",
                "items": [
                    {"name": "Tubo Multicamada PEX-AL-PEX 16mm / 20mm / 25mm / 32mm", "unit": "m"},
                    {"name": "Tubo PPR termofusão 20mm / 25mm / 32mm", "unit": "m"},
                    {"name": "Acessórios de prensar multicamada (tês, cotovelos, uniões)", "unit": "un"},
                    {"name": "Válvula de esfera de corte geral 1/2'', 3/4'', 1''", "unit": "un"},
                    {"name": "Redutor de pressão regulável com manómetro", "unit": "un"},
                ],
            },
            {
                "id": "esgotos_evacuacao",
                "name": "Redes de Esgoto & Drenagem",
                "items": [
                    {"name": "Tubo PVC esgoto colado / junta elástica 32, 40, 50, 90, 110, 125mm", "unit": "m"},
                    {"name": "Sifão de pavimento / caixa de visita", "unit": "un"},
                    {"name": "Válvula anti-retorno para esgotos", "unit": "un"},
                    {"name": "Cola PVC para alta pressão", "unit": "un"},
                ],
            },
            {
                "id": "equipamentos_sanitarios",
                "name": "Equipamentos & Termoacumuladores",
                "items": [
                    {"name": "Termoacumulador elétrico 50L / 80L / 100L / 150L", "unit": "un"},
                    {"name": "Bomba de pressurização de água sanitária", "unit": "un"},
                    {"name": "Mecanismo completo de autoclismo", "unit": "un"},
                    {"name": "Torneira monocomando para lavatório / lava-loiça / duche", "unit": "un"},
                ],
            },
        ],
        "service_types": [
            {"value": "reparacao_fuga_agua", "label": "Reparação de Fuga de Água Urgente", "color": "red"},
            {"value": "desentupimento", "label": "Desentupimento Mecânico / Alta Pressão", "color": "orange"},
            {"value": "substituicao_termoacumulador", "label": "Substituição de Termoacumulador", "color": "blue"},
            {"value": "instalacao_rede_agua", "label": "Instalação Nova de Rede de Água/Esgoto", "color": "green"},
            {"value": "troca_torneiras_loucas", "label": "Montagem de Torneiras e Louças Sanitárias", "color": "purple"},
            {"value": "preventiva_hidraulica", "label": "Inspeção Preventiva de Válvulas e Pressão", "color": "cyan"},
        ],
        "labor_types": [
            {"type": "canalizador_oficial", "description": "Canalizador Oficial de 1ª", "cost_hour": 16.5, "sell_hour": 34.0},
            {"type": "ajudante_canalizador", "description": "Ajudante de Canalizador", "cost_hour": 10.0, "sell_hour": 20.0},
        ],
        "productivity_items": [
            {"item": "Substituição e ligação de Termoacumulador até 100L", "unit": "un", "time_min": 120, "difficulty": "media", "technician": "canalizador", "loss_pct": 5},
            {"item": "Deteção e reparação pontual de fuga em tubo multicamada", "unit": "un", "time_min": 90, "difficulty": "media", "technician": "canalizador", "loss_pct": 5},
            {"item": "Desentupimento de ramal de esgoto com máquina espiral", "unit": "un", "time_min": 60, "difficulty": "media", "technician": "canalizador", "loss_pct": 0},
            {"item": "Instalação de torneira misturadora", "unit": "un", "time_min": 40, "difficulty": "baixa", "technician": "canalizador", "loss_pct": 5},
        ],
        "preventive_checklists": [
            "Teste de manobra de todas as válvulas de corte de segurança",
            "Verificação de pressão estática e dinâmica da rede (máx 3.5 bar recomendado)",
            "Inspeção visual do ânodo de magnésio e válvula de segurança do termoacumulador",
            "Limpeza de arejadores de torneiras e ralos de sifões",
            "Inspeção de juntas flexíveis (bichas) de água quente e fria",
        ],
        "ai_rules": "Setor Canalização PT: Recomende pressão de rede entre 2 e 3.5 bar, reduções de pressão acima de 4 bar, diâmetros adequados para ramais (16mm lavatórios, 20mm chuveiros/geral) e normas de esgoto por gravidade (pendente mínima 1.5-2%).",
    },

    "solar": {
        "id": "solar",
        "name": "Solar / Fotovoltaico",
        "icon": "Sun",
        "description": "Painéis solares fotovoltaicos, inversores, baterias, autoconsumo (UPAC) e sistemas off-grid.",
        "badge_color": "yellow",
        "terms": {
            "asset_singular": "Sistema Solar / UPAC",
            "asset_plural": "Sistemas Fotovoltaicos",
            "service_singular": "Intervenção Solar",
            "service_plural": "Intervenções Fotovoltaicas",
            "technician_title": "Técnico Instalador Solar",
            "inspection_term": "Comissionamento DGEG & Rendimento",
            "preventive_title": "Manutenção Preventiva & Limpeza Solar",
        },
        "categories": [
            {
                "id": "modulos_inversores_solar",
                "name": "Módulos & Inversores",
                "items": [
                    {"name": "Painel Solar Monocristalino Tier 1 450W / 550W / 600W", "unit": "un"},
                    {"name": "Inversor Híbrido Monofásico 3kW / 5kW / 6kW", "unit": "un"},
                    {"name": "Inversor Trifásico 6kW / 10kW / 15kW / 20kW", "unit": "un"},
                    {"name": "Micro-inversor 800W / 1600W", "unit": "un"},
                    {"name": "Otimizador de potência solar", "unit": "un"},
                ],
            },
            {
                "id": "baterias_armazenamento_solar",
                "name": "Baterias & Acumulação",
                "items": [
                    {"name": "Módulo de Bateria Lítio LiFePO4 5kWh / 10kWh", "unit": "un"},
                    {"name": "BMS (Battery Management System)", "unit": "un"},
                    {"name": "Smart Power Meter / Medidor de Energia bidirecional", "unit": "un"},
                    {"name": "Dispositivo de Backup automático para falha de rede", "unit": "un"},
                ],
            },
            {
                "id": "estruturas_protecoes_dc",
                "name": "Estruturas, Cablagem & Proteções DC",
                "items": [
                    {"name": "Estrutura de fixação alumínio para telhado inclinado / plano", "unit": "un"},
                    {"name": "Cabo Solar 4mm² / 6mm² resistente a UV", "unit": "m"},
                    {"name": "Conetores MC4 macho / fêmea", "unit": "par"},
                    {"name": "Quadro de Proteção DC (DPS DC 1000V + Seccionador)", "unit": "un"},
                    {"name": "Quadro de Proteção AC dedicado para inversor", "unit": "un"},
                ],
            },
        ],
        "service_types": [
            {"value": "instalacao_upac", "label": "Instalação Sistema Autoconsumo (UPAC)", "color": "blue"},
            {"value": "instalacao_baterias", "label": "Adição de Sistema de Baterias / Backup", "color": "green"},
            {"value": "limpeza_paineis", "label": "Limpeza e Descontaminação de Módulos", "color": "yellow"},
            {"value": "avaria_inversor", "label": "Avaria: Inversor com Erro / Sem Produção", "color": "red"},
            {"value": "comissionamento_dgeg", "label": "Comissionamento, Registo DGEG e Monitorização", "color": "purple"},
            {"value": "preventiva_termografia_solar", "label": "Manutenção Preventiva & Termografia de Strings", "color": "cyan"},
        ],
        "labor_types": [
            {"type": "instalador_solar", "description": "Técnico Instalador Fotovoltaico", "cost_hour": 18.0, "sell_hour": 38.0},
            {"type": "engenheiro_energia", "description": "Engenheiro Eletrotécnico / Projetista UPAC", "cost_hour": 28.0, "sell_hour": 60.0},
        ],
        "productivity_items": [
            {"item": "Montagem mecânica de estrutura e painel solar em telhado", "unit": "un", "time_min": 45, "difficulty": "media", "technician": "instalador_solar", "loss_pct": 5},
            {"item": "Instalação e ligação elétrica de inversor e quadros AC/DC", "unit": "un", "time_min": 150, "difficulty": "alta", "technician": "instalador_solar", "loss_pct": 5},
            {"item": "Configuração de monitorização online e medidor de energia", "unit": "un", "time_min": 45, "difficulty": "baixa", "technician": "instalador_solar", "loss_pct": 0},
        ],
        "preventive_checklists": [
            "Inspeção visual e aperto mecânico de grampos dos módulos e estruturas",
            "Limpeza da superfície vidrada dos painéis com água desmineralizada",
            "Termografia aérea ou manual para deteção de hot-spots em células",
            "Verificação de tensões Voc e correntes Isc por string",
            "Atualização de firmware e diagnóstico de histórico de alarmes do inversor",
        ],
        "ai_rules": "Setor Solar PT: Siga as regras do Decreto-Lei 15/2022 para UPAC em Portugal, limite de 30kW para registo simplificado DGEG, dimensionamento considerando radiação média de Portugal (1500-1800 kWh/kWp/ano) e cálculo de autoconsumo.",
    },

    "manutencao": {
        "id": "manutencao",
        "name": "Manutenção Técnica",
        "icon": "Wrench",
        "description": "Gestão de ativos multitécnicos, contratos de manutenção preventiva/corretiva e controlo de SLA.",
        "badge_color": "green",
        "terms": {
            "asset_singular": "Ativo / Instalação Técnica",
            "asset_plural": "Ativos & Equipamentos",
            "service_singular": "Ordem de Trabalho",
            "service_plural": "Ordens de Trabalho",
            "technician_title": "Técnico Polivalente",
            "inspection_term": "Auditoria Técnica & SLA",
            "preventive_title": "Gama de Manutenção Preventiva",
        },
        "categories": [
            {
                "id": "consumiveis_manutencao_geral",
                "name": "Consumíveis & Manutenção Geral",
                "items": [
                    {"name": "Lâmpadas e balastros LED universais", "unit": "un"},
                    {"name": "Spray lubrificante multiusos WD-40 / silicone", "unit": "un"},
                    {"name": "Fixações, buchas e parafusos de aço inox", "unit": "cx"},
                    {"name": "Pilhas e baterias para equipamentos de emergência", "unit": "un"},
                ],
            },
            {
                "id": "pecas_desgaste_ativos",
                "name": "Peças de Substituição Rápida",
                "items": [
                    {"name": "Bloco de iluminação de emergência permanente 60lm / 100lm", "unit": "un"},
                    {"name": "Fechadura e mola recuperadora de porta corta-fogo", "unit": "un"},
                    {"name": "Filtros de reposição e correias de transmissão", "unit": "un"},
                ],
            },
        ],
        "service_types": [
            {"value": "preventiva_programada", "label": "Manutenção Preventiva Programada (SLA)", "color": "green"},
            {"value": "corretiva_urgente", "label": "Intervenção Corretiva Urgente (Avaria)", "color": "red"},
            {"value": "auditoria_inspecao", "label": "Auditoria Técnica e Verificação de Estado", "color": "purple"},
            {"value": "pequena_reparacao", "label": "Pequena Reparação / Melhoria de Instalação", "color": "blue"},
            {"value": "acompanhamento_vistorias", "label": "Acompanhamento de Vistorias Oficiais", "color": "cyan"},
        ],
        "labor_types": [
            {"type": "tecnico_polivalente", "description": "Técnico de Manutenção Polivalente", "cost_hour": 15.5, "sell_hour": 32.0},
            {"type": "supervisor_manutencao", "description": "Supervisor de Contratos / Facilities", "cost_hour": 22.0, "sell_hour": 48.0},
        ],
        "productivity_items": [
            {"item": "Ronda técnica e checklist preventiva em edifício", "unit": "un", "time_min": 120, "difficulty": "media", "technician": "tecnico_polivalente", "loss_pct": 0},
            {"item": "Substituição de bloco de iluminação de emergência", "unit": "un", "time_min": 30, "difficulty": "baixa", "technician": "tecnico_polivalente", "loss_pct": 5},
        ],
        "preventive_checklists": [
            "Teste de autonomia de blocos de iluminação de emergência",
            "Verificação de grupos hidropressores e pressões de corte/arranque",
            "Inspeção e teste de arranque de gerador de emergência",
            "Verificação de portas corta-fogo e barras antipânico",
            "Registo de consumos de energia, água e gás para deteção de anomalias",
        ],
        "ai_rules": "Setor Manutenção Técnica PT: Foco em cumprimento de SLA, distinção entre ações preventivas e corretivas, gestão de tempos de resposta e relatório técnico detalhado com fotografias antes/depois.",
    },

    "pintura": {
        "id": "pintura",
        "name": "Pintura / Remodelação",
        "icon": "Paintbrush",
        "description": "Pintura de interiores e fachadas, estuques, revestimentos e pequenas remodelações.",
        "badge_color": "zinc",
        "exclusive_catalog": True,   # não mistura o catálogo elétrico no orçamento
        "terms": {
            "asset_singular": "Divisão / Fachada",
            "asset_plural": "Divisões & Fachadas",
            "service_singular": "Trabalho de Pintura",
            "service_plural": "Trabalhos de Pintura",
            "technician_title": "Pintor",
            "inspection_term": "Vistoria / Auto de Receção",
            "preventive_title": "Manutenção de Pinturas",
        },
        "categories": [
            {"id": "tintas_primarios", "name": "Tintas & Primários", "kind": "material", "items": [
                {"name": "Tinta plástica interior (balde 15L)", "unit": "un"},
                {"name": "Tinta para fachada / exterior (balde 15L)", "unit": "un"},
                {"name": "Primário / isolante", "unit": "un"},
                {"name": "Esmalte para madeira e metal", "unit": "un"},
            ]},
            {"id": "preparacao_acessorios", "name": "Preparação & Acessórios", "kind": "material", "items": [
                {"name": "Massa de reparação / estuque", "unit": "kg"},
                {"name": "Fita de pintor", "unit": "un"},
                {"name": "Rolos, trinchas e tabuleiros", "unit": "un"},
                {"name": "Lixa e consumíveis", "unit": "un"},
            ]},
            {"id": "mao_obra_pintura", "name": "Mão de Obra – Pintura", "kind": "mao_de_obra", "items": [
                {"name": "Pintura de paredes e tetos (2 demãos)", "unit": "m²"},
                {"name": "Pintura de fachada", "unit": "m²"},
                {"name": "Preparação de superfícies", "unit": "m²"},
                {"name": "Montagem de andaimes / acessos", "unit": "dia"},
            ]},
        ],
        "service_types": [
            {"value": "pintura_interior", "label": "Pintura Interior", "color": "blue"},
            {"value": "pintura_exterior", "label": "Pintura Exterior / Fachada", "color": "orange"},
            {"value": "reparacao_superficies", "label": "Reparação de Superfícies", "color": "green"},
            {"value": "visita_diagnostico", "label": "Visita / Medições", "color": "purple"},
        ],
        "labor_types": [
            {"type": "pintor", "description": "Pintor", "cost_hour": 10.0, "sell_hour": 20.0},
        ],
        "productivity_items": [],
        "preventive_checklists": [
            "Inspeção visual de fissuras, humidade e descasque",
            "Retoques e limpeza do local",
        ],
        "ai_rules": "Pintura e remodelação: orce áreas (m²), demãos, preparação de superfícies e mão de obra separadamente do material.",
    },
    "outra": {
        "id": "outra",
        "name": "Outra / Serviços Gerais",
        "icon": "Layers",
        "description": "Serviços técnicos gerais, construção e pequenas empreitadas.",
        "badge_color": "zinc",
        "terms": {
            "asset_singular": "Equipamento / Instalação",
            "asset_plural": "Equipamentos & Instalações",
            "service_singular": "Ordem de Serviço",
            "service_plural": "Ordens de Serviço",
            "technician_title": "Técnico Especialista",
            "inspection_term": "Relatório Técnico",
            "preventive_title": "Manutenção Preventiva",
        },
        "categories": [],
        "service_types": [
            {"value": "instalacao_geral", "label": "Instalação Geral", "color": "blue"},
            {"value": "reparacao_geral", "label": "Reparação / Assistência", "color": "orange"},
            {"value": "manutencao_geral", "label": "Manutenção", "color": "green"},
            {"value": "visita_diagnostico", "label": "Visita de Diagnóstico", "color": "purple"},
        ],
        "labor_types": [
            {"type": "tecnico_geral", "description": "Técnico Especialista", "cost_hour": 15.0, "sell_hour": 30.0},
        ],
        "productivity_items": [],
        "preventive_checklists": [
            "Inspeção visual geral do equipamento",
            "Limpeza e verificação de pontos de fixação",
            "Teste de funcionamento e entrega técnica ao cliente",
        ],
        "ai_rules": "Serviços Técnicos Gerais: Aplique as melhores práticas de orçamentação e engenharia em Portugal.",
    },
}


class UpdateActivitiesInput(BaseModel):
    activities: List[str]


def resolve_industry_profile(activities: Optional[List[str]]) -> Dict[str, Any]:
    """
    Resolve e combina sem duplicação os perfis dos setores selecionados.
    Se activities estiver vazio, usa fallback seguro para ['eletricidade'].
    """
    valid_keys = [a.lower().strip() for a in (activities or []) if a and a.lower().strip() in INDUSTRY_PROFILES]
    if not valid_keys:
        valid_keys = ["eletricidade"]

    selected_profiles = [INDUSTRY_PROFILES[k] for k in valid_keys]
    is_multi = len(valid_keys) > 1

    # Termos base: se for multi, adota tom agregador
    if is_multi:
        primary_name = " + ".join([p["name"] for p in selected_profiles])
        terms = {
            "asset_singular": "Ativo / Equipamento",
            "asset_plural": "Ativos & Equipamentos",
            "service_singular": "Intervenção Técnica",
            "service_plural": "Intervenções Técnicas",
            "technician_title": "Técnico Especialista",
            "inspection_term": "Certificação / Auditoria Técnica",
            "preventive_title": "Manutenção Preventiva Multitécnica",
        }
    else:
        primary_name = selected_profiles[0]["name"]
        terms = dict(selected_profiles[0]["terms"])

    # Categorias combinadas sem duplicação
    merged_categories: List[Dict[str, Any]] = []
    seen_cat_ids = set()
    for prof in selected_profiles:
        for cat in prof.get("categories", []):
            if cat["id"] not in seen_cat_ids:
                seen_cat_ids.add(cat["id"])
                merged_categories.append(dict(cat))

    # Tipos de serviço combinados sem duplicação
    merged_service_types: List[Dict[str, Any]] = []
    seen_st_values = set()
    for prof in selected_profiles:
        for st in prof.get("service_types", []):
            if st["value"] not in seen_st_values:
                seen_st_values.add(st["value"])
                merged_service_types.append(dict(st))

    # Mão de obra combinada
    merged_labor: List[Dict[str, Any]] = []
    seen_labor = set()
    for prof in selected_profiles:
        for lb in prof.get("labor_types", []):
            if lb["type"] not in seen_labor:
                seen_labor.add(lb["type"])
                merged_labor.append(dict(lb))

    # Produtividade combinada
    merged_productivity: List[Dict[str, Any]] = []
    seen_prod = set()
    for prof in selected_profiles:
        for pr in prof.get("productivity_items", []):
            if pr["item"] not in seen_prod:
                seen_prod.add(pr["item"])
                merged_productivity.append(dict(pr))

    # Checklists preventivas combinadas
    merged_checklists: List[str] = []
    seen_chk = set()
    for prof in selected_profiles:
        for chk in prof.get("preventive_checklists", []):
            if chk not in seen_chk:
                seen_chk.add(chk)
                merged_checklists.append(chk)

    # Regras IA combinadas
    ai_rules = "\n".join([f"[{p['name']}]: {p.get('ai_rules', '')}" for p in selected_profiles if p.get("ai_rules")])

    return {
        "activities": valid_keys,
        "is_multi_service": is_multi,
        "display_name": primary_name,
        "active_profiles": [
            {"id": p["id"], "name": p["name"], "icon": p["icon"], "badge_color": p["badge_color"], "description": p["description"]}
            for p in selected_profiles
        ],
        "terms": terms,
        "categories": merged_categories,
        "service_types": merged_service_types,
        "labor_types": merged_labor,
        "productivity_items": merged_productivity,
        "preventive_checklists": merged_checklists,
        "ai_rules": ai_rules,
    }


def create_industry_profiles_router(db, get_current_user, raw_db):
    router = APIRouter(prefix="/api/industry-profiles", tags=["industry-profiles"])

    @router.get("/available")
    async def list_available_profiles():
        """Lista todos os setores pré-configurados do DOMOS."""
        return [
            {
                "id": k,
                "name": v["name"],
                "icon": v["icon"],
                "badge_color": v["badge_color"],
                "description": v["description"],
            }
            for k, v in INDUSTRY_PROFILES.items()
        ]

    @router.get("/current")
    async def get_current_industry_profile(user=Depends(get_current_user)):
        """Devolve o perfil resolvido para a empresa ativa."""
        company_id = user.get("company_id")
        company = await raw_db.companies.find_one({"id": company_id}, {"_id": 0}) if company_id else None
        activities = (company or {}).get("activities") or ["eletricidade"]
        return resolve_industry_profile(activities)

    @router.put("/current")
    async def update_current_industry_profile(input: UpdateActivitiesInput, user=Depends(get_current_user)):
        """Atualiza a lista de atividades da empresa ativa."""
        company_id = user.get("company_id")
        if not company_id:
            raise HTTPException(status_code=400, detail="Empresa não identificada no contexto")

        clean_activities = [a.lower().strip() for a in input.activities if a and a.lower().strip() in INDUSTRY_PROFILES]
        if not clean_activities:
            clean_activities = ["eletricidade"]

        await raw_db.companies.update_one(
            {"id": company_id},
            {"$set": {"activities": clean_activities}}
        )

        # Sincroniza também nas system_settings para conveniência
        await db.system_settings.update_one(
            {},
            {"$set": {"activities": clean_activities}},
            upsert=True
        )

        return resolve_industry_profile(clean_activities)

    return router
