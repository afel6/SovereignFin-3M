import { Component, type ReactNode } from 'react';

interface Props { name: string; children: ReactNode }

/** Keeps one broken tab from blanking the page; shows a one-line notice and never the error text. */
export class TabBoundary extends Component<Props, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true };
  }

  render(): ReactNode {
    if (this.state.failed) {
      return <p role="alert" className="note">The {this.props.name} tab could not be drawn. Reload the page to try again.</p>;
    }
    return this.props.children;
  }
}
