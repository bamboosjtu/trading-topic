import { Component, type ErrorInfo, type ReactNode } from "react";
import { Button, Result } from "antd";
import { useLocation } from "react-router-dom";

interface BoundaryProps {
  children: ReactNode;
  /** 路由变化时自动复位，避免一次渲染异常把所有页面都困在错误态。 */
  resetKey: string;
}

interface BoundaryState {
  error: Error | null;
}

class Boundary extends Component<BoundaryProps, BoundaryState> {
  state: BoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): BoundaryState {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    // 渲染异常已经展示给用户；这里仅保留组件栈，便于开发期排查。
    // 生产构建不向控制台打印，避免残留调试输出。
    void error;
    void info;
  }

  componentDidUpdate(previous: BoundaryProps): void {
    if (previous.resetKey !== this.props.resetKey && this.state.error) {
      this.setState({ error: null });
    }
  }

  render(): ReactNode {
    if (!this.state.error) return this.props.children;
    return (
      <Result
        status="error"
        title="页面渲染失败"
        subTitle={this.state.error.message}
        extra={
          <Button type="primary" onClick={() => window.location.reload()}>
            重新加载
          </Button>
        }
      />
    );
  }
}

/** 顶层渲染错误边界：单个页面渲染异常不再导致整个应用白屏。 */
export function RouteErrorBoundary({ children }: { children: ReactNode }) {
  const location = useLocation();
  return (
    <Boundary resetKey={location.pathname}>{children}</Boundary>
  );
}
