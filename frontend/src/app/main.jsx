import React, { Component, useEffect } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AppShell, HomeRedirect, RequireAuth } from "./app-shell";
import { AuthProvider } from "./auth";
import { LoginPage } from "../pages/login";
import { RegisterPage } from "../pages/register";
import { UiProvider } from "../shared/ui";
import "../styles.css";
import "../skin.css";

class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { error: "" };
  }

  static getDerivedStateFromError(error) {
    return { error: error?.message || String(error) };
  }

  render() {
    if (this.state.error) {
      return (
        <div className="auth-page">
          <div
            className="auth-card"
            style={{
              width: "min(420px, calc(100vw - 32px))",
              margin: "auto",
              padding: 28,
              borderRadius: 18,
              border: "1px solid var(--line)",
              background: "#fff",
            }}
          >
            <div className="auth-card-kicker">青椒智能脱敏 · 知乎黑客松 S3</div>
            <h1>页面出错</h1>
            <p className="auth-error">{this.state.error}</p>
            <button
              type="button"
              className="primary-action auth-submit"
              onClick={() => window.location.assign("/redact")}
            >
              返回工作台
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

function App() {
  useEffect(() => {
    document.documentElement.dataset.theme = "work";
  }, []);

  return (
    <ErrorBoundary>
      <UiProvider>
        <AuthProvider>
          <BrowserRouter>
            <Routes>
              <Route path="/login" element={<LoginPage />} />
              <Route path="/register" element={<RegisterPage />} />
              <Route
                path="/"
                element={
                  <RequireAuth>
                    <AppShell />
                  </RequireAuth>
                }
              >
                <Route index element={<Navigate to="/redact" replace />} />
                <Route path="redact" element={null} />
                <Route path="zhihu-audit" element={null} />
                <Route path="zhihu-pitfalls" element={null} />
                <Route path="zhihu-post" element={null} />
                <Route path="chat" element={null} />
                <Route path="mcp-hub" element={null} />
                <Route path="settings" element={null} />
              </Route>
              <Route path="*" element={<HomeRedirect />} />
            </Routes>
          </BrowserRouter>
        </AuthProvider>
      </UiProvider>
    </ErrorBoundary>
  );
}

createRoot(document.getElementById("root")).render(<App />);
