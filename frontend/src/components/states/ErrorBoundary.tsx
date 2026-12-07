import { Component, type ErrorInfo, type ReactNode } from 'react';
import { reportClientError } from '../../lib/errorReporter';
import { Button } from '../ui/Button';
import { Icon } from '../ui/Icon';
import { Card } from '../ui/primitives';

interface ErrorBoundaryProps {
  children: ReactNode;
  resetKey?: string;
}

interface ErrorBoundaryState {
  hasError: boolean;
}

/** Prevents uncaught React render errors from unmounting the app into a blank screen. */
export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { hasError: false };

  static getDerivedStateFromError(): ErrorBoundaryState {
    return { hasError: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Parsense ErrorBoundary caught render error:', error, info.componentStack);
    reportClientError(error, {
      kind: 'react_error_boundary',
      componentStack: info.componentStack ?? '',
    });
  }

  componentDidUpdate(prevProps: ErrorBoundaryProps) {
    if (this.state.hasError && prevProps.resetKey !== this.props.resetKey) {
      this.setState({ hasError: false });
    }
  }

  private handleReload = () => {
    window.location.reload();
  };

  private handleGoHome = () => {
    this.setState({ hasError: false });
    if (window.location.pathname !== '/') {
      window.location.assign('/');
    }
  };

  render() {
    if (!this.state.hasError) {
      return this.props.children;
    }

    return (
      <div className="ps-error">
        <Card>
          <div className="stack" style={{ alignItems: 'center', textAlign: 'center', gap: 12 }}>
            <div className="ps-conn__ico" style={{ background: 'var(--warn)', color: 'var(--on-warn)' }} aria-hidden="true">
              <Icon name="alert" size="lg" />
            </div>
            <h1 style={{ fontSize: 18 }}>خطای غیرمنتظره در نمایش صفحه</h1>
            <p className="ps-hint" style={{ maxWidth: 400, lineHeight: 1.7 }}>
              در پردازش اطلاعات این بخش مشکلی پیش آمد. می‌توانید صفحه را دوباره بارگذاری کنید یا به داشبورد برگردید.
            </p>
            <div className="ps-error__actions">
              <Button variant="primary" size="sm" onClick={this.handleReload}>
                <Icon name="refresh" size="sm" />
                بارگذاری مجدد صفحه
              </Button>
              <Button variant="line" size="sm" onClick={this.handleGoHome}>
                <Icon name="home" size="sm" />
                بازگشت به داشبورد
              </Button>
            </div>
          </div>
        </Card>
      </div>
    );
  }
}
