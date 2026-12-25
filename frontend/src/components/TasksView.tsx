import { type FormEvent, useCallback, useEffect, useState } from "react";
import { ApiError, api, generateIdempotencyKey } from "../services/api";
import type { TaskPriority, TaskResponse, TaskStatus } from "../types/api";

const STATUS_LABELS: Record<TaskStatus, string> = {
  pendente: "Pendente",
  em_andamento: "Em andamento",
  concluida: "Concluída",
};

const PRIORITY_LABELS: Record<TaskPriority, string> = {
  baixa: "Baixa",
  media: "Média",
  alta: "Alta",
};

export function TasksView() {
  const [tasks, setTasks] = useState<TaskResponse[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(1);
  const [loading, setLoading] = useState(false);

  // Filtros
  const [filterStatus, setFilterStatus] = useState<TaskStatus | "">("");
  const [filterPriority, setFilterPriority] = useState<TaskPriority | "">("");
  const [search, setSearch] = useState("");
  const [includeDeleted, setIncludeDeleted] = useState(false);

  // Formulário de criação (idempotente)
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [priority, setPriority] = useState<TaskPriority>("media");
  const [idempotencyKey, setIdempotencyKey] = useState<string>(() =>
    generateIdempotencyKey(),
  );
  const [creating, setCreating] = useState(false);
  const [createFeedback, setCreateFeedback] = useState<{
    kind: "success" | "replayed" | "error";
    text: string;
    detail?: string;
  } | null>(null);

  // Edição com Optimistic Locking
  const [editing, setEditing] = useState<TaskResponse | null>(null);
  const [editTitle, setEditTitle] = useState("");
  const [editDescription, setEditDescription] = useState("");
  const [editStatus, setEditStatus] = useState<TaskStatus>("pendente");
  const [editPriority, setEditPriority] = useState<TaskPriority>("media");
  const [savingEdit, setSavingEdit] = useState(false);
  const [conflictError, setConflictError] = useState<string | null>(null);

  // Erro geral da lista
  const [listError, setListError] = useState<ApiError | null>(null);
  const [listNotice, setListNotice] = useState<string | null>(null);

  const loadTasks = useCallback(async () => {
    setLoading(true);
    setListError(null);
    try {
      const data = await api.listTasks({
        status: filterStatus,
        priority: filterPriority,
        search,
        includeDeleted,
        page,
        size: 10,
      });
      setTasks(data.items);
      setTotal(data.total);
      setPages(Math.max(1, data.pages));
    } catch (err) {
      setListError(
        err instanceof ApiError
          ? err
          : new ApiError({
              status: 0,
              title: "Erro ao carregar tarefas",
              detail: "Tente novamente em instantes.",
            }),
      );
    } finally {
      setLoading(false);
    }
  }, [filterStatus, filterPriority, search, includeDeleted, page]);

  useEffect(() => {
    void loadTasks();
  }, [loadTasks]);

  async function handleCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setCreating(true);
    setCreateFeedback(null);

    try {
      const result = await api.createTask(
        {
          title: title.trim(),
          description: description.trim() || null,
          priority,
        },
        idempotencyKey,
      );

      if (result.replayed) {
        setCreateFeedback({
          kind: "replayed",
          text: `Replay idempotente detectado (X-Idempotent-Replayed: true). Tarefa "${result.data.title}" (v${result.data.version}) retornada sem duplicar.`,
        });
      } else {
        setCreateFeedback({
          kind: "success",
          text: `Tarefa "${result.data.title}" criada com sucesso (v${result.data.version}).`,
        });
      }
      await loadTasks();
    } catch (err) {
      if (err instanceof ApiError) {
        setCreateFeedback({
          kind: "error",
          text: `${err.status}: ${err.title}`,
          detail: err.detail,
        });
      } else {
        setCreateFeedback({
          kind: "error",
          text: "Não foi possível criar a tarefa.",
        });
      }
    } finally {
      setCreating(false);
    }
  }

  function resetCreateFormWithNewKey() {
    setTitle("");
    setDescription("");
    setPriority("media");
    setIdempotencyKey(generateIdempotencyKey());
    setCreateFeedback(null);
  }

  function startEditing(task: TaskResponse) {
    setEditing(task);
    setEditTitle(task.title);
    setEditDescription(task.description ?? "");
    setEditStatus(task.status);
    setEditPriority(task.priority);
    setConflictError(null);
  }

  async function reloadEditingTask() {
    if (!editing) return;
    setConflictError(null);
    try {
      const fresh = await api.getTask(editing.id);
      setEditing(fresh);
      setEditTitle(fresh.title);
      setEditDescription(fresh.description ?? "");
      setEditStatus(fresh.status);
      setEditPriority(fresh.priority);
      await loadTasks();
    } catch (err) {
      setConflictError(
        err instanceof ApiError
          ? `${err.title}: ${err.detail}`
          : "Falha ao recarregar a tarefa.",
      );
    }
  }

  async function handleSaveEdit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editing) return;
    setSavingEdit(true);
    setConflictError(null);

    try {
      await api.updateTask(editing.id, {
        version: editing.version,
        title: editTitle.trim(),
        description: editDescription.trim() || null,
        status: editStatus,
        priority: editPriority,
      });
      setEditing(null);
      setListNotice("Tarefa atualizada com sucesso.");
      await loadTasks();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setConflictError(
          `Conflito 409: ${err.detail} Clique em "Recarregar tarefa" para obter a versão atual.`,
        );
      } else if (err instanceof ApiError) {
        setConflictError(`${err.status} — ${err.title}: ${err.detail}`);
      } else {
        setConflictError("Erro ao salvar alterações.");
      }
    } finally {
      setSavingEdit(false);
    }
  }

  async function handleDelete(task: TaskResponse) {
    setListError(null);
    setListNotice(null);
    try {
      await api.deleteTask(task.id);
      // DELETE também incrementa version (ex.: v1 -> v2). Recarregamos do servidor
      // para que o restore envie sempre a version mais recente.
      if (editing?.id === task.id) {
        setEditing(null);
      }
      setListNotice(
        `Tarefa "${task.title}" movida para a lixeira (a versão foi incrementada pelo servidor).`,
      );
      await loadTasks();
    } catch (err) {
      setListError(
        err instanceof ApiError
          ? err
          : new ApiError({
              status: 0,
              title: "Erro ao remover tarefa",
              detail: "Tente novamente.",
            }),
      );
    }
  }

  async function handleRestore(task: TaskResponse) {
    setListError(null);
    setListNotice(null);
    try {
      // Sempre envia a version mais recente retornada pelo back-end após o DELETE.
      const restored = await api.restoreTask(task.id, task.version);
      setListNotice(
        `Tarefa "${restored.title}" restaurada com sucesso (agora v${restored.version}).`,
      );
      await loadTasks();
    } catch (err) {
      setListError(
        err instanceof ApiError
          ? err
          : new ApiError({
              status: 0,
              title: "Erro ao restaurar tarefa",
              detail: "Recarregue a lista e tente novamente.",
            }),
      );
    }
  }

  return (
    <div className="panel-grid">
      <section className="card" aria-labelledby="create-task-heading">
        <h2 id="create-task-heading">Nova tarefa (com Idempotency-Key)</h2>
        <p className="card-subtitle">
          A chave abaixo é enviada no cabeçalho <code>Idempotency-Key</code>. Em
          retentativas da mesma submissão, ela evita duplicação; se o payload
          mudar na mesma chave, a API responde <code>422</code>.
        </p>

        <form onSubmit={handleCreate} className="stack-form">
          <label className="field">
            <span>Título</span>
            <input
              type="text"
              required
              maxLength={200}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Ex.: Revisar migrações Alembic"
            />
          </label>

          <label className="field">
            <span>Descrição (opcional)</span>
            <textarea
              rows={3}
              maxLength={5000}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Detalhes da tarefa"
            />
          </label>

          <div className="row-2">
            <label className="field">
              <span>Prioridade</span>
              <select
                value={priority}
                onChange={(e) => setPriority(e.target.value as TaskPriority)}
              >
                <option value="baixa">Baixa</option>
                <option value="media">Média</option>
                <option value="alta">Alta</option>
              </select>
            </label>

            <div className="field">
              <span>Idempotency-Key ativa</span>
              <input
                type="text"
                readOnly
                value={idempotencyKey}
                className="mono-input"
                aria-label="Idempotency-Key ativa"
              />
            </div>
          </div>

          {createFeedback && (
            <div
              className={`alert ${
                createFeedback.kind === "error"
                  ? "alert-error"
                  : createFeedback.kind === "replayed"
                    ? "alert-warning"
                    : "alert-success"
              }`}
              role="status"
            >
              <strong>{createFeedback.text}</strong>
              {createFeedback.detail && <span>{createFeedback.detail}</span>}
            </div>
          )}

          <div className="actions-row">
            <button type="submit" className="btn btn-primary" disabled={creating}>
              {creating ? "Enviando…" : "Criar / Reenviar tarefa"}
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={resetCreateFormWithNewKey}
              disabled={creating}
            >
              Limpar e gerar nova chave
            </button>
          </div>
        </form>
      </section>

      <section className="card" aria-labelledby="list-tasks-heading">
        <div className="card-header">
          <div>
            <h2 id="list-tasks-heading">Suas tarefas ({total})</h2>
            <p className="card-subtitle">
              Edições usam <code>version</code> (Optimistic Locking) para evitar
              sobrescrita silenciosa.
            </p>
          </div>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => void loadTasks()}
            disabled={loading}
          >
            {loading ? "Atualizando…" : "Atualizar"}
          </button>
        </div>

        <div className="filters-bar">
          <input
            type="search"
            value={search}
            onChange={(e) => {
              setPage(1);
              setSearch(e.target.value);
            }}
            placeholder="Buscar por título ou descrição…"
            aria-label="Buscar tarefas"
          />
          <select
            value={filterStatus}
            onChange={(e) => {
              setPage(1);
              setFilterStatus(e.target.value as TaskStatus | "");
            }}
            aria-label="Filtrar por status"
          >
            <option value="">Todos os status</option>
            <option value="pendente">Pendente</option>
            <option value="em_andamento">Em andamento</option>
            <option value="concluida">Concluída</option>
          </select>
          <select
            value={filterPriority}
            onChange={(e) => {
              setPage(1);
              setFilterPriority(e.target.value as TaskPriority | "");
            }}
            aria-label="Filtrar por prioridade"
          >
            <option value="">Todas as prioridades</option>
            <option value="baixa">Baixa</option>
            <option value="media">Média</option>
            <option value="alta">Alta</option>
          </select>
          <label className="checkbox-inline">
            <input
              type="checkbox"
              checked={includeDeleted}
              onChange={(e) => {
                setPage(1);
                setIncludeDeleted(e.target.checked);
              }}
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

        {editing && (
          <form onSubmit={handleSaveEdit} className="edit-box">
            <div className="edit-box-header">
              <strong>
                Editando: {editing.title} (versão {editing.version})
              </strong>
              <button
                type="button"
                className="btn-link"
                onClick={() => setEditing(null)}
              >
                Cancelar
              </button>
            </div>

            {conflictError && (
              <div className="alert alert-warning" role="alert">
                <span>{conflictError}</span>
                <div className="actions-row">
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => void reloadEditingTask()}
                  >
                    Recarregar tarefa
                  </button>
                </div>
              </div>
            )}

            <label className="field">
              <span>Título</span>
              <input
                type="text"
                required
                maxLength={200}
                value={editTitle}
                onChange={(e) => setEditTitle(e.target.value)}
              />
            </label>

            <label className="field">
              <span>Descrição</span>
              <textarea
                rows={2}
                maxLength={5000}
                value={editDescription}
                onChange={(e) => setEditDescription(e.target.value)}
              />
            </label>

            <div className="row-2">
              <label className="field">
                <span>Status</span>
                <select
                  value={editStatus}
                  onChange={(e) => setEditStatus(e.target.value as TaskStatus)}
                >
                  <option value="pendente">Pendente</option>
                  <option value="em_andamento">Em andamento</option>
                  <option value="concluida">Concluída</option>
                </select>
              </label>

              <label className="field">
                <span>Prioridade</span>
                <select
                  value={editPriority}
                  onChange={(e) =>
                    setEditPriority(e.target.value as TaskPriority)
                  }
                >
                  <option value="baixa">Baixa</option>
                  <option value="media">Média</option>
                  <option value="alta">Alta</option>
                </select>
              </label>
            </div>

            <div className="actions-row">
              <button
                type="submit"
                className="btn btn-primary"
                disabled={savingEdit}
              >
                {savingEdit ? "Salvando…" : `Salvar (v${editing.version})`}
              </button>
            </div>
          </form>
        )}

        {tasks.length === 0 && !loading ? (
          <p className="empty-state">Nenhuma tarefa encontrada com os filtros atuais.</p>
        ) : (
          <ul className="item-list">
            {tasks.map((task) => {
              const isDeleted = Boolean(task.deleted_at);
              return (
                <li
                  key={task.id}
                  className={`list-item ${isDeleted ? "deleted-item" : ""}`}
                >
                  <div className="item-main">
                    <div className="item-title-row">
                      <strong>{task.title}</strong>
                      <span className={`badge status-${task.status}`}>
                        {STATUS_LABELS[task.status]}
                      </span>
                      <span className={`badge priority-${task.priority}`}>
                        {PRIORITY_LABELS[task.priority]}
                      </span>
                      <span className="badge badge-neutral">v{task.version}</span>
                      {isDeleted && (
                        <span className="badge badge-deleted">Na lixeira</span>
                      )}
                    </div>
                    {task.description && (
                      <p className="item-desc">{task.description}</p>
                    )}
                  </div>

                  <div className="item-actions">
                    {!isDeleted ? (
                      <>
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          onClick={() => startEditing(task)}
                        >
                          Editar
                        </button>
                        <button
                          type="button"
                          className="btn btn-danger btn-sm"
                          onClick={() => void handleDelete(task)}
                        >
                          Remover
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        onClick={() => void handleRestore(task)}
                      >
                        Restaurar (v{task.version})
                      </button>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}

        <div className="pagination">
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={page <= 1}
            onClick={() => setPage((p) => Math.max(1, p - 1))}
          >
            Anterior
          </button>
          <span>
            Página {page} de {pages}
          </span>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={page >= pages}
            onClick={() => setPage((p) => Math.min(pages, p + 1))}
          >
            Próxima
          </button>
        </div>
      </section>
    </div>
  );
}
