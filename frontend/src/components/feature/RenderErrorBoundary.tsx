import { Component, type ErrorInfo, type ReactNode } from 'react';

type Props = { children: ReactNode; scope: 'users' | 'app' };
type State = { failed: boolean; attempt: number };

/** Keep an authorized shell visible when its page content fails to render. */
export class RenderErrorBoundary extends Component<Props, State> {
  state: State = { failed: false, attempt: 0 };

  static getDerivedStateFromError(): Partial<State> {
    return { failed: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error(`${this.props.scope} failed to render`, error, info.componentStack);
  }

  render() {
    if (!this.state.failed) return <div key={this.state.attempt} className="contents">{this.props.children}</div>;

    if (this.props.scope === 'users') return <section role="alert" className="m-3 rounded-xl border border-red-200 bg-white p-6 md:m-6">
      <h1 className="text-lg font-semibold text-foreground-900">Users could not be displayed</h1>
      <p className="mt-2 text-sm text-foreground-600">The page encountered an unexpected error. Your navigation remains available.</p>
      <button type="button" className="mt-4 rounded-lg bg-primary-700 px-4 py-2 text-sm font-semibold text-white" onClick={() => this.setState(state => ({ failed: false, attempt: state.attempt + 1 }))}>Try again</button>
    </section>;

    return <main role="alert" className="app-startup">
      <div className="app-startup-content">
        <img src="/assets/document-branding/kbc-logo.png" alt="Kent Business College" width="252" height="116" className="mx-auto mb-5 h-auto w-[252px] max-w-full" />
        <h1 className="text-lg font-semibold">The application could not be displayed</h1>
        <p className="app-startup-message mt-2">Please reload to check your session and try again.</p>
        <button type="button" className="mt-5 rounded-lg bg-primary-700 px-4 py-2 text-sm font-semibold text-white" onClick={() => window.location.reload()}>Reload application</button>
      </div>
    </main>;
  }
}
