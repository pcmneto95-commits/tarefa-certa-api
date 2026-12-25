# TarefaCerta API — Gestão de Tarefas e Trilhas de Estudo

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.165%2B-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?style=for-the-badge&logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![SQLAlchemy 2.0](https://img.shields.io/badge/SQLAlchemy-2.0_Async-D71F00?style=for-the-badge)](https://www.sqlalchemy.org/)
<br>
[![Ruff](https://img.shields.io/badge/Ruff-Lint_%26_Format-D7FF64?style=for-the-badge&logo=ruff&logoColor=white)](https://docs.astral.sh/ruff/)
[![Pyright Strict](https://img.shields.io/badge/Typecheck-Pyright_Strict-007ACC?style=for-the-badge)](https://microsoft.github.io/pyright/)
[![RFC 7807](https://img.shields.io/badge/Errors-RFC_7807-C05621?style=for-the-badge)](https://datatracker.ietf.org/doc/html/rfc7807)

> [!IMPORTANT]
> **Aviso de Segurança:** Este repositório inclui apenas o modelo `.env.example` e **não** contém credenciais reais. Configure suas próprias variáveis de ambiente localmente antes de executar a API.

---

## Visão Geral

API REST assíncrona para gerenciamento de tarefas com foco em **segurança, consistência transacional, resiliência a retentativas e observabilidade**. Construída com **Python 3.12**, **FastAPI**, **SQLAlchemy 2.0 (async)**, **PostgreSQL 16** e **Arquitetura Limpa em Camadas**.

---

## Decisões Arquiteturais

- **Idempotência com TTL (`Idempotency-Key`)**: O endpoint `POST /api/v1/tasks` persiste, na mesma transação da criação da tarefa, o hash SHA-256 do payload canônico, o status/corpo da resposta e o `expires_at` (`IDEMPOTENCY_TTL_HOURS`). Retentativas dentro do TTL com o mesmo payload retornam a resposta armazenada com `X-Idempotent-Replayed: true`; payloads divergentes na mesma chave retornam `422 Unprocessable Entity` (RFC 7807); chaves expiradas são reprocessadas normalmente.
- **Optimistic Locking (`version`)**: Atualizações (`PATCH /api/v1/tasks/{id}` e `PATCH /api/v1/tasks/{id}/status`) exigem a `version` atual do recurso e executam `UPDATE ... WHERE id = :id AND version = :expected_version`, incrementando a versão atomicamente. Conflitos concorrentes retornam `409 Conflict` sem sobrescrita silenciosa.
- **Soft Delete & Restore**: A remoção (`DELETE /api/v1/tasks/{id}`) preenche `deleted_at` e preserva integridade histórica. Os repositórios isolam consultas por `owner_id` e filtram `deleted_at IS NULL` por padrão, permitindo recuperação controlada via `POST /api/v1/tasks/{id}/restore`.
- **Erros Padronizados pela RFC 7807 (`application/problem+json`)**: Todas as falhas de domínio, validação, rate limiting (`slowapi`), HTTP e exceções inesperadas retornam `type`, `title`, `status`, `detail`, `instance` e `request_id` para rastreabilidade ponta a ponta.
- **Segurança & Observabilidade**: Hash de senhas com **Argon2** (`pwdlib`), JWT com separação explícita entre `access` e `refresh` tokens, Rate Limiting no `/login`, headers de segurança (`X-Content-Type-Options`, `X-Frame-Options`), correlação via `X-Request-ID`, medição de latência (`X-Process-Time`) e logs estruturados em JSON via `structlog`.

---

## Diagramas de Arquitetura

### 1. Arquitetura em Camadas

```mermaid
flowchart LR
    Client["Cliente HTTP (Web / Mobile / cURL)"] --> MW["Middlewares (CORS, Request-ID, X-Process-Time, Security Headers)"]
    MW --> Routers["FastAPI Routers (api/v1: auth, tasks, health)"]
    Routers --> Deps["Dependencies (get_current_user, get_db_session, Idempotency-Key)"]
    Deps --> Services["Services (Regras de Negócio, Optimistic Lock, Idempotência)"]
    Services --> Repos["Repositories (Isolamento por owner_id, Soft Delete)"]
    Repos --> DB[("PostgreSQL 16 (asyncpg / SQLAlchemy 2.0)")]
```

### 2. Modelo Entidade-Relacionamento (ER)

```mermaid
erDiagram
    USERS ||--o{ TASKS : "possui (owner_id)"
    USERS ||--o{ IDEMPOTENCY_RECORDS : "possui (owner_id)"

    USERS {
        uuid id PK
        string name
        string email UK "index ix_users_email"
        string hashed_password
        boolean is_active
        timestamptz created_at
        timestamptz updated_at
    }

    TASKS {
        uuid id PK
        uuid owner_id FK "index ix_tasks_owner_id"
        string title
        text description
        enum status "pendente | em_andamento | concluida"
        enum priority "baixa | media | alta"
        timestamptz due_date
        integer version "Optimistic Locking"
        timestamptz deleted_at "Soft Delete nullable"
        timestamptz created_at
        timestamptz updated_at
    }

    IDEMPOTENCY_RECORDS {
        uuid id PK
        string key "UK com owner_id"
        uuid owner_id FK "uq_idempotency_owner_key"
        string request_hash "SHA-256"
        integer response_status
        json response_body
        timestamptz created_at
        timestamptz expires_at
    }
```

> **Índices compostos em `tasks`:** `ix_tasks_owner_status (owner_id, status)` e `ix_tasks_owner_due_date (owner_id, due_date)`.

### 3. Fluxograma de Idempotência e Concorrência

```mermaid
flowchart TD
    Start(["POST /api/v1/tasks"]) --> HasKey{"Cabeçalho Idempotency-Key presente?"}
    HasKey -- "Não" --> CreateDirect["Cria tarefa no PostgreSQL e retorna 201"]
    HasKey -- "Sim" --> Hash["Calcula SHA-256 do payload"]
    Hash --> Lookup["Busca registro por owner_id + key"]
    Lookup --> Exists{"Registro existe?"}
    Exists -- "Não" --> TxCreate["Transação única: cria tarefa + salva IdempotencyRecord com expires_at"]
    Exists -- "Sim" --> Expired{"expires_at menor ou igual a now?"}
    Expired -- "Sim" --> Replace["Remove registro expirado e cria nova tarefa + novo registro na transação"]
    Expired -- "Não" --> SameHash{"request_hash idêntico?"}
    SameHash -- "Sim" --> Replay["Retorna resposta salva + X-Idempotent-Replayed: true"]
    SameHash -- "Não" --> Conflict422["Retorna 422 Unprocessable Entity (RFC 7807)"]

    PatchStart(["PATCH /api/v1/tasks/{id}"]) --> LoadTask["Busca tarefa ativa do owner_id"]
    LoadTask --> Found{"Encontrada?"}
    Found -- "Não" --> NotFound404["Retorna 404 Not Found"]
    Found -- "Sim" --> CheckVer{"UPDATE ... WHERE version == payload.version"}
    CheckVer -- "0 linhas afetadas" --> Conflict409["Retorna 409 Conflict (Optimistic Locking)"]
    CheckVer -- "1 linha afetada" --> Ok200["Incrementa version + 1 e retorna 200 OK"]
```

---

## Estrutura do Projeto

```text
├── alembic/                  # Migrações assíncronas do PostgreSQL
├── src/tarefa_certa_api/
│   ├── api/v1/               # Dependências e rotas (health, auth, tasks)
│   ├── core/                 # Config, segurança Argon2/JWT, DB, RFC 7807, logs, rate limit
│   ├── models/               # Modelos SQLAlchemy 2.0 tipados
│   ├── repositories/         # Camada de persistência isolada por owner_id
│   ├── schemas/              # Contratos Pydantic v2 (entrada/saída/paginação)
│   ├── services/             # Regras de negócio, idempotência e versionamento
│   └── main.py               # App FastAPI e middlewares
├── tests/
│   ├── unit/                 # Testes unitários isolados
│   └── integration/          # Testes ponta a ponta da API
├── Dockerfile                # Multi-stage enxuto com uv e usuário não-root
├── docker-compose.yml        # Orquestração API + PostgreSQL 16
└── Makefile                  # Atalhos de desenvolvimento e qualidade
```

---

## Execução Rápida

### 1. Via `uv` e `Makefile`

```bash
cp .env.example .env
make install
make migrate
make run
```

Comandos disponíveis no `Makefile`:

- `make install` — instala dependências de produção e desenvolvimento com `uv sync --dev`
- `make run` — inicia o servidor Uvicorn com reload em `http://localhost:8000`
- `make lint` — executa `uv run ruff check .`
- `make format` — formata o código com `uv run ruff format .`
- `make typecheck` — valida tipagem estrita com `uv run pyright`
- `make test` — executa a suíte de testes sem cobertura
- `make cov` — executa `pytest` com relatório de cobertura
- `make migrate` — aplica migrações pendentes (`alembic upgrade head`)
- `make docker-up` / `make docker-down` — sobe ou derruba `api` + `db` no Docker Compose

### 2. Via Docker Compose

```bash
make docker-up
```

A API ficará disponível em `http://localhost:8000` e a documentação interativa (Swagger UI) em `http://localhost:8000/docs`.

### 3. Subida Local sem Docker (Windows / PowerShell + PostgreSQL 17)

1. Garanta que o serviço do PostgreSQL local esteja ativo na porta `5432` com os bancos `tarefa_certa` (desenvolvimento) e `tarefa_certa_test` (testes descartáveis).
2. Copie o modelo de variáveis e ajuste `DATABASE_URL` e `SECRET_KEY` (mínimo 32 caracteres; nunca versione `.env`):

```powershell
Copy-Item .env.example .env
uv sync --dev
uv run alembic upgrade head
uv run uvicorn tarefa_certa_api.main:app --reload --host 127.0.0.1 --port 8000
```

> **Observações para PostgreSQL 17 no Windows:**
> - O `pg_hba.conf` padrão usa `scram-sha-256` em `127.0.0.1/32` e `::1/128`. Se `asyncpg` falhar na autenticação, confirme se a senha em `DATABASE_URL` coincide com a do usuário `postgres`.
> - Os testes de migração (`tests/integration/test_migrations.py`) executam `DROP SCHEMA public CASCADE`. **Nunca** aponte `TEST_DATABASE_URL` para `tarefa_certa`; use exclusivamente o banco descartável `tarefa_certa_test` e limpe a variável ao final da sessão:
>
> ```powershell
> $env:TEST_DATABASE_URL = "postgresql+asyncpg://postgres:<SUA_SENHA>@127.0.0.1:5432/tarefa_certa_test"
> uv run pytest
> Remove-Item Env:TEST_DATABASE_URL
> ```

---

## Rotas de Trilhas e Fallback Offline (IA)

Além de `auth`, `tasks` e `logs` (auditoria), a API expõe o módulo `/api/v1/trilhas`:

- `POST /api/v1/trilhas/analyze-image` — recebe `multipart/form-data` com `objective` (obrigatório), `syllabus` (texto da ementa) e `image` (opcional: PNG/JPEG/WebP, processada **exclusivamente em memória**, nunca gravada em disco). Exige ao menos `image` ou `syllabus`. Devolve um rascunho sem persistir.
- `POST /api/v1/trilhas` — cria uma trilha com suporte a `Idempotency-Key` (mesma semântica transacional e replay com `X-Idempotent-Replayed: true`).
- `GET /api/v1/trilhas` e `GET /api/v1/trilhas/{trilha_id}` — listagem paginada e detalhe isolados por `owner_id` (suporta `include_deleted=true`).
- `PATCH /api/v1/trilhas/{trilha_id}` — atualização parcial com Optimistic Locking (`version`).
- `DELETE /api/v1/trilhas/{trilha_id}` (`204`) e `POST /api/v1/trilhas/{trilha_id}/restore` — soft delete e restauração exigindo a `version` atual (o `DELETE` também incrementa `version`).

**Modo Offline / Fallback Local:** quando `GEMINI_API_KEY` está vazia (ou em caso de erro/timeout/resposta inválida do Gemini), a análise usa automaticamente o motor local offline e retorna `ai_source: "fallback"` (em vez de `"gemini"`).

---

## Contrato de Autenticação & CORS (Front-end)

- **Register (`POST /api/v1/auth/register`)**: recebe `{ name, email, password }`, retorna `201` com `UserResponse` (sem hash de senha ou tokens).
- **Login (`POST /api/v1/auth/login`)**: recebe `{ email, password }`, retorna `200` com `TokenPair` (`access_token`, `refresh_token`, `token_type: "bearer"`, `expires_in`).
- **Me (`GET /api/v1/auth/me`)**: exige `Authorization: Bearer <access_token>`, retorna `200` com `UserResponse`.
- **Refresh (`POST /api/v1/auth/refresh`)**: recebe `{ refresh_token }`, revoga o token atual e devolve novo `TokenPair` (rotação).
- **Logout (`POST /api/v1/auth/logout`)**: recebe `{ refresh_token }`, revoga a sessão e retorna `204 No Content`.
- **CORS padrão (`CORS_ORIGINS`)**: `["http://localhost:3000", "http://localhost:5173"]` (adicione `http://127.0.0.1:5173` no `.env` se acessar o front-end via IP em vez de `localhost`). Cabeçalhos expostos: `X-Request-ID`, `X-Process-Time`, `X-Idempotent-Replayed`.

---

## Exemplos com `curl`

### Healthchecks

```bash
curl -s http://localhost:8000/health/live
curl -s http://localhost:8000/health/ready
```

### Registro e Login

```bash
curl -s -X POST http://localhost:8000/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{"name":"Ana Silva","email":"ana@exemplo.com","password":"SenhaForte123!"}'

TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"ana@exemplo.com","password":"SenhaForte123!"}' | python -c "import sys,json; print(json.load(sys.stdin)['access_token'])")
```

### Criar tarefa com Idempotency-Key

```bash
curl -i -X POST http://localhost:8000/api/v1/tasks \
  -H "Authorization: Bearer $TOKEN" \
  -H "Idempotency-Key: task-create-001" \
  -H "Content-Type: application/json" \
  -d '{"title":"Preparar release","description":"Validar migrations","priority":"alta"}'
```

### Listar tarefas com filtros e paginação

```bash
curl -s "http://localhost:8000/api/v1/tasks?status=pendente&priority=alta&search=release&page=1&size=10" \
  -H "Authorization: Bearer $TOKEN"
```

### Atualizar com Optimistic Locking (`version`)

```bash
curl -s -X PATCH http://localhost:8000/api/v1/tasks/<TASK_ID> \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"version":1,"status":"em_andamento","title":"Preparar release v1.0"}'
```

### Soft Delete e Restore

```bash
curl -i -X DELETE http://localhost:8000/api/v1/tasks/<TASK_ID> \
  -H "Authorization: Bearer $TOKEN"

curl -s -X POST http://localhost:8000/api/v1/tasks/<TASK_ID>/restore \
  -H "Authorization: Bearer $TOKEN"
```
