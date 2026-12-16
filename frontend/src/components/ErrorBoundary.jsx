import React from 'react';

/**
 * Rede de segurança: um erro de renderização numa página nunca deve deixar a aplicação TODA em branco
 * (foi o que aconteceu com o Dashboard). Mostra uma mensagem e permite recarregar.
 * `resetKey` (ex.: o caminho atual) repõe o estado ao navegar para outra página.
 */
export default class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null, key: props.resetKey };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  static getDerivedStateFromProps(props, state) {
    if (props.resetKey !== state.key) return { error: null, key: props.resetKey };
    return null;
  }

  componentDidCatch(error, info) {
    // eslint-disable-next-line no-console
    console.error('Erro de renderização:', error, info?.componentStack);
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div data-testid="error-boundary" className="mx-auto max-w-lg p-10 text-center text-zinc-200">
        <h2 className="text-xl font-bold">Ocorreu um erro ao mostrar esta página</h2>
        <p className="mt-3 text-sm text-zinc-400">Os seus dados estão seguros. Recarregue a página ou volte ao início.</p>
        <div className="mt-6 flex justify-center gap-3">
          <button data-testid="error-reload" onClick={() => window.location.reload()} className="rounded-xl bg-yellow-400 px-4 py-2 font-bold text-zinc-950">Recarregar</button>
          <a data-testid="error-home" href="/" className="rounded-xl border border-zinc-600 px-4 py-2">Início</a>
        </div>
      </div>
    );
  }
}
