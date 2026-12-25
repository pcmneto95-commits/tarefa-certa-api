import { type FormEvent, useCallback, useEffect, useState } from "react";
import { ApiError, api, generateIdempotencyKey } from "../services/api";
import type { TrilhaAnalysisResponse, TrilhaResponse } from "../types/api";

export function TrilhasView() {
  const [trilhas, setTrilhas] = useState<TrilhaResponse[]>([]);
  const [total, setTotal] = useState(0);
  const [includeDeleted, setIncludeDeleted] = useState(false);
  const [loading, setLoading] = useState(false);
  const [listError, setListError] = useState<ApiError | null>(null);
  const [listNotice, setListNotice] = useState<string | null>(null);

  // Análise (IA / fallback offline)
  const [objective, setObjective] = useState("");
  const [syllabus, setSyllabus] = useState("");
  const [imageFile, setImageFile] = useState<File | null>(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [analyzeError, setAnalyzeError] = useState<ApiError | null>(null);
  const [analysis, setAnalysis] = useState<TrilhaAnalysisResponse | null>(null);

  // Salvar rascunho como trilha (idempotente)
  const [saveTitle, setSaveTitle] = useState("");
  const [saveKey, setSaveKey] = useState(() => generateIdempotencyKey());
  const [saving, setSaving] = useState(false);
  const [saveFeedback, setSaveFeedback] = useState<string | null>(null);

  const loadTrilhas = useCallback(async () => {
    setLoading(true);
    setListError(null);
    try {
      const data = await api.listTrilhas({ includeDeleted, page: 1, size: 20 });
      setTrilhas(data.items);
      setTotal(data.total);
    } catch (err) {
      setListError(
        err instanceof ApiError
          ? err
          : new ApiError({
              status: 0,
              title: "Erro ao carregar trilhas",
              detail: "Tente novamente.",
            }),
      );
    } finally {
      setLoading(false);
    }
  }, [includeDeleted]);

  useEffect(() => {
    void loadTrilhas();
  }, [loadTrilhas]);

  async function handleAnalyze(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setAnalyzing(true);
    setAnalyzeError(null);
    setSaveFeedback(null);

    try {
      const result = await api.analyzeTrilha({
        objective: objective.trim(),
        syllabus,
        image: imageFile,
      });
      setAnalysis(result);
      setSaveTitle(objective.trim().slice(0, 80));
      setSaveKey(generateIdempotencyKey());
    } catch (err) {
      setAnalyzeError(
        err instanceof ApiError
          ? err
          : new ApiError({
              status: 0,
              title: "Erro ao analisar ementa",
              detail: "Tente novamente.",
            }),
      );
    } finally {
      setAnalyzing(false);
    }
  }

  async function handleSaveAnalysis() {
    if (!analysis) return;
    setSaving(true);
    setSaveFeedback(null);
    setAnalyzeError(null);

    try {
      const result = await api.createTrilha(
        {
          title: saveTitle.trim() || objective.trim().slice(0, 80),
          objective: objective.trim(),
          syllabus,
          focus_items: analysis.focus_items,
          skip_items: analysis.skip_items,
          relevance_score: analysis.relevance_score,
        },
        saveKey,
      );
      setSaveFeedback(
        result.replayed
          ? `Replay idempotente: trilha "${result.data.title}" já estava salva (v${result.data.version}).`
          : `Trilha "${result.data.title}" salva com sucesso (v${result.data.version}).`,
      );
      await loadTrilhas();
    } catch (err) {
      setAnalyzeError(
        err instanceof ApiError
          ? err
          : new ApiError({
              status: 0,
              title: "Erro ao salvar trilha",
              detail: "Tente novamente.",
            }),
      );
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete(trilha: TrilhaResponse) {
    setListError(null);
    setListNotice(null);
    try {
      await api.deleteTrilha(trilha.id);
      setListNotice(`Trilha "${trilha.title}" movida para a lixeira.`);
      await loadTrilhas();
    } catch (err) {
      setListError(
        err instanceof ApiError
          ? err
          : new ApiError({
              status: 0,
              title: "Erro ao remover trilha",
              detail: "Tente novamente.",
            }),
      );
    }
  }

  async function handleRestore(trilha: TrilhaResponse) {
    setListError(null);
    setListNotice(null);
    try {
      const restored = await api.restoreTrilha(trilha.id, trilha.version);
      setListNotice(
        `Trilha "${restored.title}" restaurada (v${restored.version}).`,
      );
      await loadTrilhas();
    } catch (err) {
      setListError(
        err instanceof ApiError
          ? err
          : new ApiError({
              status: 0,
              title: "Erro ao restaurar trilha",
              detail: "Tente novamente.",
            }),
      );
    }
  }

  return (
    <div className="panel-grid">
      <section className="card" aria-labelledby="analyze-heading">
        <h2 id="analyze-heading">Analisar objetivo e ementa</h2>
        <p className="card-subtitle">
          Envie uma imagem opcional (PNG, JPEG ou WebP — processada apenas em
          memória, nunca gravada) e/ou o texto da ementa.
        </p>

        <form onSubmit={handleAnalyze} className="stack-form">
          <label className="field">
            <span>Objetivo de estudo</span>
            <input
              type="text"
              required
              maxLength={1000}
              value={objective}
              onChange={(e) => setObjective(e.target.value)}
              placeholder="Ex.: Dominar FastAPI e SQLAlchemy Async"
            />
          </label>

          <label className="field">
            <span>Texto da ementa</span>
            <textarea
              rows={4}
              maxLength={20000}
              value={syllabus}
              onChange={(e) => setSyllabus(e.target.value)}
              placeholder="1. Rotas REST&#10;2. Autenticação JWT&#10;3. SQLAlchemy Async"
            />
          </label>

          <label className="field">
            <span>Print / imagem (opcional)</span>
            <input
              type="file"
              accept="image/png,image/jpeg,image/webp"
              onChange={(e) => setImageFile(e.target.files?.[0] ?? null)}
            />
          </label>

          {analyzeError && (
            <div className="alert alert-error" role="alert">
              <strong>
                {analyzeError.status}: {analyzeError.title}
              </strong>
              <span>{analyzeError.detail}</span>
            </div>
          )}

          <button type="submit" className="btn btn-primary" disabled={analyzing}>
            {analyzing ? "Analisando…" : "Analisar com IA"}
          </button>
        </form>

        {analysis && (
          <div className="analysis-result">
            <div className="analysis-header">
              <strong>Rascunho sugerido</strong>
              <span className="badge badge-neutral">
                Relevância: {analysis.relevance_score}/100
              </span>
              <span
                className={`badge ${
                  analysis.ai_source === "fallback"
                    ? "badge-fallback"
                    : "status-concluida"
                }`}
              >
                origem: {analysis.ai_source}
              </span>
            </div>

            {analysis.ai_source === "fallback" && (
              <div className="alert alert-info" role="status">
                <strong>Modo offline ativo (fallback local):</strong> a análise
                foi gerada localmente sem chamada externa ao Gemini (ex.: chave{" "}
                <code>GEMINI_API_KEY</code> ausente ou serviço indisponível). O
                rascunho pode ser revisado e salvo normalmente.
              </div>
            )}

            {analysis.summary && <p className="item-desc">{analysis.summary}</p>}

            <div className="row-2">
              <div>
                <h3 className="mini-heading">Focar em</h3>
                <ul className="compact-list">
                  {analysis.focus_items.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </div>
              <div>
                <h3 className="mini-heading">Pode pular / depois</h3>
                {analysis.skip_items.length === 0 ? (
                  <p className="muted">Nenhum item sugerido para pular.</p>
                ) : (
                  <ul className="compact-list">
                    {analysis.skip_items.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                )}
              </div>
            </div>

            <div className="save-row">
              <input
                type="text"
                value={saveTitle}
                onChange={(e) => setSaveTitle(e.target.value)}
                placeholder="Título da trilha"
                aria-label="Título para salvar a trilha"
              />
              <button
                type="button"
                className="btn btn-primary"
                disabled={saving}
                onClick={() => void handleSaveAnalysis()}
              >
                {saving ? "Salvando…" : "Salvar trilha"}
              </button>
            </div>
            {saveFeedback && (
              <div className="alert alert-success" role="status">
                {saveFeedback}
              </div>
            )}
          </div>
        )}
      </section>

      <section className="card" aria-labelledby="list-trilhas-heading">
        <div className="card-header">
          <div>
            <h2 id="list-trilhas-heading">Suas trilhas ({total})</h2>
            <p className="card-subtitle">
              Listagem isolada por usuário com suporte a soft delete e restore.
            </p>
          </div>
          <label className="checkbox-inline">
            <input
              type="checkbox"
              checked={includeDeleted}
              onChange={(e) => setIncludeDeleted(e.target.checked)}
            />
            <span>Mostrar lixeira</span>
          </label>
        </div>

        {listNotice && (
          <div className="alert alert-info" role="status">
            {listNotice}
          </div>
        )}

        {listError && (
          <div className="alert alert-error" role="alert">
            <strong>
              {listError.status}: {listError.title}
            </strong>
            <span>{listError.detail}</span>
          </div>
        )}

        {trilhas.length === 0 && !loading ? (
          <p className="empty-state">
            Nenhuma trilha cadastrada ainda. Faça uma análise ao lado para começar.
          </p>
        ) : (
          <ul className="item-list">
            {trilhas.map((trilha) => {
              const isDeleted = Boolean(trilha.deleted_at);
              return (
                <li
                  key={trilha.id}
                  className={`list-item ${isDeleted ? "deleted-item" : ""}`}
                >
                  <div className="item-main">
                    <div className="item-title-row">
                      <strong>{trilha.title}</strong>
                      <span className="badge badge-neutral">
                        {trilha.relevance_score}/100
                      </span>
                      <span
                        className={`badge ${
                          trilha.ai_source === "fallback"
                            ? "badge-fallback"
                            : "badge-neutral"
                        }`}
                      >
                        {trilha.ai_source}
                      </span>
                      <span className="badge badge-neutral">v{trilha.version}</span>
                      {isDeleted && (
                        <span className="badge badge-deleted">Na lixeira</span>
                      )}
                    </div>
                    <p className="item-desc">{trilha.objective}</p>
                    {trilha.focus_items.length > 0 && (
                      <p className="muted">
                        Foco: {trilha.focus_items.slice(0, 4).join(" · ")}
                      </p>
                    )}
                  </div>

                  <div className="item-actions">
                    {!isDeleted ? (
                      <button
                        type="button"
                        className="btn btn-danger btn-sm"
                        onClick={() => void handleDelete(trilha)}
                      >
                        Remover
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        onClick={() => void handleRestore(trilha)}
                      >
                        Restaurar (v{trilha.version})
                      </button>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </div>
  );
}
