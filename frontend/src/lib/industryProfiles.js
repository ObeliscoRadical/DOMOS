/**
 * DOMOS Industry Profile Definitions & Helpers for Frontend.
 */

export const AVAILABLE_INDUSTRIES = [
  {
    id: 'eletricidade',
    name: 'Eletricidade',
    icon: 'Zap',
    badgeColor: 'yellow',
    badgeClass: 'bg-yellow-400/10 border-yellow-400/30 text-yellow-400',
    description: 'Quadros, circuitos, tomadas, iluminação, disjuntores, DPS e carregadores VE.',
    keywords: ['quadro', 'disjuntor', 'cabo', 'diferencial', 'wallbox', 'certiel'],
  },
  {
    id: 'ited',
    name: 'Telecomunicações / ITED',
    icon: 'Network',
    badgeColor: 'blue',
    badgeClass: 'bg-blue-500/10 border-blue-500/30 text-blue-400',
    description: 'Bastidores, fibra ótica, cablagem estruturada Cat6, patch panels e redes.',
    keywords: ['bastidor', 'fibra', 'keystone', 'patch panel', 'anacom', 'fluke'],
  },
  {
    id: 'cctv',
    name: 'CCTV / Videovigilância',
    icon: 'Video',
    badgeColor: 'purple',
    badgeClass: 'bg-purple-500/10 border-purple-500/30 text-purple-400',
    description: 'Câmaras IP/HD, NVRs, discos para vigilância, PoE e controlo de acessos.',
    keywords: ['câmara', 'nvr', 'dvr', 'gravação', 'disco', 'poe'],
  },
  {
    id: 'avac',
    name: 'AVAC / Climatização',
    icon: 'Flame',
    badgeColor: 'cyan',
    badgeClass: 'bg-cyan-500/10 border-cyan-500/30 text-cyan-400',
    description: 'Splits, multisplits, VRF, bombas de calor, ventilação, gases e manutenção.',
    keywords: ['split', 'ar condicionado', 'gás r32', 'bomba de calor', 'filtros'],
  },
  {
    id: 'canalizacao',
    name: 'Canalização',
    icon: 'Droplet',
    badgeColor: 'blue',
    badgeClass: 'bg-sky-500/10 border-sky-500/30 text-sky-400',
    description: 'Redes de água, esgoto, multicamada, bombas, termoacumuladores e fugas.',
    keywords: ['termoacumulador', 'fuga', 'tubo', 'esgoto', 'válvula', 'desentupimento'],
  },
  {
    id: 'solar',
    name: 'Solar / Fotovoltaico',
    icon: 'Sun',
    badgeColor: 'yellow',
    badgeClass: 'bg-amber-500/10 border-amber-500/30 text-amber-400',
    description: 'Painéis solares, inversores, baterias, strings, UPAC e monitorização.',
    keywords: ['painel solar', 'inversor', 'bateria', 'upac', 'dgeg', 'mc4'],
  },
  {
    id: 'manutencao',
    name: 'Manutenção Técnica',
    icon: 'Wrench',
    badgeColor: 'green',
    badgeClass: 'bg-emerald-500/10 border-emerald-500/30 text-emerald-400',
    description: 'Gestão de ativos multitécnicos, contratos com SLA e rondas preventivas.',
    keywords: ['ativo', 'contrato', 'sla', 'preventiva', 'corretiva', 'ordem de trabalho'],
  },
  {
    id: 'pintura',
    name: 'Pintura / Remodelação',
    icon: 'Paintbrush',
    badgeColor: 'zinc',
    badgeClass: 'bg-pink-500/10 border-pink-500/30 text-pink-300',
    description: 'Pintura de interiores e fachadas, estuques, revestimentos e pequenas remodelações.',
    keywords: ['pintura', 'tinta', 'estuque', 'fachada', 'primário', 'massa'],
  },
  {
    id: 'outra',
    name: 'Outra / Serviços Gerais',
    icon: 'Layers',
    badgeColor: 'zinc',
    badgeClass: 'bg-zinc-700/20 border-zinc-700/40 text-zinc-300',
    description: 'Serviços técnicos polivalentes, remodelação e pequenas empreitadas.',
    keywords: ['serviço', 'instalação', 'reparação', 'obra'],
  },
];

export const getIndustryInfo = (id) => {
  return AVAILABLE_INDUSTRIES.find(i => i.id === id) || {
    id,
    name: id,
    icon: 'Layers',
    badgeColor: 'zinc',
    badgeClass: 'bg-zinc-800 text-zinc-300',
    description: '',
    keywords: [],
  };
};
