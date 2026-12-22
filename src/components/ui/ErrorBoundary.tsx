import { Component, type ReactNode } from "react";
import { ErrorState } from "./States";

/**
 * Impede que uma falha de renderização (ou de carregamento de módulo) apague a janela inteira.
 * Mostra uma mensagem amigável, sem rastro técnico; `resetKey` (a tela atual) limpa o erro ao navegar.
 */
export class ErrorBoundary extends Component<{ children: ReactNode; resetKey?: string }, { failed: boolean; key?: string }> {
  override state: { failed: boolean; key?: string } = { failed: false, key: this.props.resetKey };

  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true };
  }

  static getDerivedStateFromProps(props: { resetKey?: string }, state: { failed: boolean; key?: string }) {
    return props.resetKey !== state.key ? { failed: false, key: props.resetKey } : null;
  }

  override render() {
    if (!this.state.failed) return this.props.children;
    return (
      <ErrorState
        error={{ code: "render_failed", message: "Não foi possível exibir esta tela. Seus dados não foram afetados." }}
        onRetry={() => this.setState({ failed: false })}
      />
    );
  }
}
