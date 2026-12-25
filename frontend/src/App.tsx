import { useCallback, useEffect, useState } from "react";
import { AuthView } from "./components/AuthView";
import { TasksView } from "./components/TasksView";
import { TrilhasView } from "./components/TrilhasView";
import {
  api,
  clearTokens,
  hasStoredSession,
  setUnauthorizedHandler,
} from "./services/api";
import type { UserResponse } from "./types/api";

type ActiveTab = "tasks" | "trilhas";

export default function App() {
  const [user, setUser] = useState<UserResponse | null>(null);
  const [booting, setBooting] = useState(true);
  const [activeTab, setActiveTab] = useState<ActiveTab>("tasks");
  const [sessionNotice, setSessionNotice] = useState<string | null>(null);

  const loadCurrentUser = useCallback(async () => {
    try {
      const me = await api.me();
      setUser(me);
      setSessionNotice(null);
    } catch {
      clearTokens();
      setUser(null);
    }
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setUser(null);
      setSessionNotice("Sua sessão expirou. Faça login novamente.");
    });

    async function bootstrap() {
      if (hasStoredSession()) {
        await loadCurrentUser();
      }
      setBooting(false);
    }
    void bootstrap();

    return () => setUnauthorizedHandler(null);
  }, [loadCurrentUser]);

  async function handleLogout() {
    await api.logout();
    setUser(null);
    setSessionNotice("Sessão encerrada com segurança.");
  }

  if (booting) {
    return (
      <main className="auth-shell">
        <p className="muted">Verificando sessão…</p>
      </main>
    );
  }

  if (!user) {
    return (
      <AuthView
        onAuthenticated={loadCurrentUser}
        sessionNotice={sessionNotice}
      />
    );
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-left">
          <div className="brand-mark brand-mark-sm" aria-hidden="true">
            TC
          </div>
          <span className="topbar-title">TarefaCerta</span>

          <nav className="topbar-nav" aria-label="Navegação principal">
            <button
              type="button"
              className={`nav-btn ${activeTab === "tasks" ? "active" : ""}`}
              onClick={() => setActiveTab("tasks")}
            >
              Tarefas
            </button>
            <button
              type="button"
              className={`nav-btn ${activeTab === "trilhas" ? "active" : ""}`}
              onClick={() => setActiveTab("trilhas")}
            >
              Trilhas
            </button>
          </nav>
        </div>

        <div className="topbar-right">
          <div className="user-pill" title={user.email}>
            <strong>{user.name}</strong>
            <span>{user.email}</span>
          </div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => void handleLogout()}
          >
            Sair
          </button>
        </div>
      </header>

      <main className="workspace">
        {activeTab === "tasks" ? <TasksView /> : <TrilhasView />}
      </main>
    </div>
  );
}
