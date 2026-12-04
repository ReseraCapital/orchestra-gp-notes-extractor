import { Component, type ErrorInfo, type ReactNode } from "react";

interface Props {
  children: ReactNode;
  fallback?: ReactNode;
}
interface State {
  error: Error | null;
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("[ErrorBoundary]", error, info.componentStack);
  }

  render() {
    if (this.state.error) {
      return (
        this.props.fallback ?? (
          <div className="card border-red-200 bg-red-50 p-4">
            <div className="text-sm font-semibold text-red-800">Something went wrong</div>
            <pre className="mt-2 max-h-40 overflow-auto text-xs text-red-700 whitespace-pre-wrap">
              {this.state.error.message}
            </pre>
            <button
              className="btn btn-sm mt-3"
              onClick={() => this.setState({ error: null })}
            >
              Try again
            </button>
          </div>
        )
      );
    }
    return this.props.children;
  }
}
