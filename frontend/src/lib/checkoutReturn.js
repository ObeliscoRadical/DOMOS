// Regresso do Stripe Checkout. O Stripe volta para a RAIZ (/?checkout=success|cancel), que existe sempre num host
// estático sem fallback; o router trata o resto no cliente. A query NUNCA é prova de pagamento: serve só para
// escolher o destino; quem confirma é o servidor (webhook assinado + /billing/*).
import { safeSessionGetText, safeSessionRemove, safeSessionSetText } from './browserStorage';

const KEY = 'domus_checkout_return';
const MAX_AGE_MS = 2 * 60 * 60 * 1000;

export function checkoutReturnTarget(search) {
  const v = new URLSearchParams(search || '').get('checkout');
  return v === 'success' || v === 'cancel' ? `/planos?checkout=${v}` : null;
}

// Sessão expirada no regresso: guarda só o destino (nunca o resultado) para depois do login.
export function rememberCheckoutReturn(target) {
  safeSessionSetText(KEY, JSON.stringify({ target, ts: Date.now() }));
}

export function takeCheckoutReturn() {
  const raw = safeSessionGetText(KEY, null);
  safeSessionRemove(KEY);
  if (!raw) return null;
  try {
    const { target, ts } = JSON.parse(raw);
    if (Date.now() - ts > MAX_AGE_MS) return null;
    return target === '/planos?checkout=success' || target === '/planos?checkout=cancel' ? target : null;
  } catch {
    return null;
  }
}
