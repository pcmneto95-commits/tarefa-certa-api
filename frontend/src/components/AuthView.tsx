import { type FormEvent, useState } from "react";
import { ApiError, api } from "../services/api";

interface AuthViewProps {
  onAuthenticated: () => Promise<void>;
  sessionNotice?: string | null;
}

type Mode = "login" | "register";

export function AuthView({ onAuthenticated, sessionNotice }: AuthViewProps) {
  const [mode, setMode] = useState<Mode>("login");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [info, setInfo] = useState<string | null>(null);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setInfo(null);
    setSubmitting(true);

    try {
      if (mode === "register") {
        await api.register({
          name: name.trim(),
          email: email.trim(),
          password,
        });
        setInfo("Conta criada com sucesso! Fazendo login…");
      }
      await api.login({ email: email.trim(), password });
      setPassword("");
      await onAuthenticated();
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err);
      } else {
        setError(
          new ApiError({
            status: 0,
            title: "Erro inesperado",
            detail: "Não foi possível concluir a autenticação.",
          }),
        );
      }
    } finally {
      setSubmitting(false);
    }
  }

  function switchMode(nextMode: Mode) {
    setMode(nextMode);
    setError(null);
    setInfo(null);
  }

  return (
    <main className="auth-shell">
      <section className="auth-card" aria-labelledby="auth-heading">
        <div className="brand-row">
          <div className="brand-mark" aria-hidden="true">
            TC
          </div>
          <div>
            <h1 id="auth-heading" className="brand-title">
              TarefaCerta
            </h1>
            <p className="brand-subtitle">
              Tarefas idempotentes, controle otimista e trilhas de estudo
            </p>
          </div>
        </div>

        {sessionNotice && (
          <div className="alert alert-warning" role="status">
            {sessionNotice}
          </div>
        )}

        <div className="tab-switch" role="tablist" aria-label="Acesso">
          <button
            type="button"
            role="tab"
            aria-selected={mode === "login"}
            className={`tab-btn ${mode === "login" ? "active" : ""}`}
            onClick={() => switchMode("login")}
          >
            Entrar
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === "register"}
            className={`tab-btn ${mode === "register" ? "active" : ""}`}
            onClick={() => switchMode("register")}
          >
            Criar conta
          </button>
        </div>

        <form onSubmit={handleSubmit} className="stack-form">
          {mode === "register" && (
            <label className="field">
              <span>Nome</span>
              <input
                type="text"
                required
                minLength={2}
                maxLength={120}
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Seu nome completo"
                autoComplete="name"
              />
            </label>
          )}

          <label className="field">
            <span>E-mail</span>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="voce@exemplo.com"
              autoComplete="email"
            />
          </label>

          <label className="field">
            <span>Senha</span>
            <input
              type="password"
              required
              minLength={mode === "register" ? 8 : 1}
              maxLength={128}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={
                mode === "register" ? "Mínimo de 8 caracteres" : "Sua senha"
              }
              autoComplete={
                mode === "register" ? "new-password" : "current-password"
              }
            />
          </label>

          {info && (
            <div className="alert alert-info" role="status">
              {info}
            </div>
          )}

          {error && (
            <div className="alert alert-error" role="alert">
              <strong>{error.title}</strong>
              <span>{error.detail}</span>
              {error.requestId && (
                <small className="muted">request_id: {error.requestId}</small>
              )}
            </div>
          )}

          <button type="submit" className="btn btn-primary" disabled={submitting}>
            {submitting
              ? "Aguarde…"
              : mode === "login"
                ? "Entrar na plataforma"
                : "Cadastrar e entrar"}
          </button>
        </form>

        <p className="privacy-note">
          Seus tokens de sessão ficam apenas em <code>sessionStorage</code> desta
          aba e nunca são exibidos em URLs ou logs.
        </p>
      </section>
    </main>
  );
}
