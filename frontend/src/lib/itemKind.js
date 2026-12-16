// Tipo de linha do orçamento: material físico vs. mão de obra/serviço, e formatação de unidades.
const LABOUR_RE = /^\s*(m[aã]o[\s-]*de[\s-]*obra|trabalhos?\s+burocr)/i;

export const inferItemKind = (item) => (LABOUR_RE.test(item?.category || '') ? 'mao_de_obra' : 'material');

export const isLabourItem = (item) => (item?.kind ? item.kind === 'mao_de_obra' : inferItemKind(item) === 'mao_de_obra');

// Mantém a unidade escolhida (m², m, kg, dia…) em vez de forçar «UN».
export const formatUnit = (unit) => {
  const u = (unit || '').toString().trim();
  if (!u) return 'un';
  return /^(un|unid|unidade|unidades)$/i.test(u) ? 'UN' : u;
};
