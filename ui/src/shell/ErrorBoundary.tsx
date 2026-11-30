// Per-screen error boundary: a crash in one screen never blanks the app (the command bar, STOP ALL and the safety
// banners stay usable), and the operator gets a clear next step.
import { RotateCcw } from "lucide-react";
import { Component, type ErrorInfo, type ReactNode } from "react";

import { Button } from "../design-system/Button";
import { Illustration } from "../design-system/Illustration";

interface Props {
  children: ReactNode;
  /** Changing the key (e.g. the screen) resets the boundary. */
  resetKey: string;
  onHome: () => void;
}

interface State {
  error: Error | null;
  key: string;
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null, key: this.props.resetKey };

  static getDerivedStateFromError(error: Error): Partial<State> {
    return { error };
  }

  static getDerivedStateFromProps(props: Props, state: State): Partial<State> | null {
    return props.resetKey !== state.key ? { error: null, key: props.resetKey } : null;
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error("Screen crashed", error, info.componentStack);
  }

  render(): ReactNode {
    if (!this.state.error) return this.props.children;
    return (
      <div role="alert" className="flex h-full flex-col items-center justify-center gap-2 p-6 text-center">
        <Illustration kind="error" />
        <h2 className="text-heading font-semibold">This screen stopped working</h2>
        <p className="max-w-md text-sm text-muted">
          The rest of the station keeps running: STOP ALL, alarms and the AGVs are not affected. Reload the screen, or go
          back to the fleet. If it happens again, export the logs from Diagnostics for support.
        </p>
        <p className="font-mono text-xs text-subtle">{this.state.error.message}</p>
        <div className="mt-2 flex gap-2">
          <Button variant="primary" onClick={() => this.setState({ error: null })}>
            <RotateCcw className="h-4 w-4" aria-hidden /> Reload screen
          </Button>
          <Button onClick={this.props.onHome}>Back to the fleet</Button>
        </div>
      </div>
    );
  }
}
