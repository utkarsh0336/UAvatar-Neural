# UAvatar — Database Design (UI Platform)

**Status:** Approved architecture; implementation not started  
**Deployment:** Local Windows 11 first  
**Database:** PostgreSQL  
**Repository:** `AI-Avatar/web/`  
**Scope:** Website accounts, sessions, saved conversations, preferences, and audit metadata. The existing Nancy Python bridge and Unreal runtime remain independent.

## 1. Finalized decisions

| ID | Decision | Finalized choice |
|---|---|---|
| DB-01 | Database | PostgreSQL |
| DB-02 | Registration | Public |
| DB-03 | Authentication | Email/password, Google OIDC, Microsoft OIDC |
| DB-04 | Saving conversations | Only when the user explicitly selects Save |
| DB-05 | Deletion | Permanent removal from active storage; backups governed by documented expiry and restore procedures |
| DB-06 | Reopening saved conversations | Resume with bounded prior context |
| DB-07 | Concurrent users | Isolated sessions; actual live-video capacity is hardware-dependent |
| DB-08 | Audio/video recordings | Not stored by default |
| DB-09 | Deployment | Local first |
| DB-10 | Source code | Existing repository under `web/` |

## 2. Database boundaries

```mermaid
flowchart TD
    UI[React UAvatar Website] --> API[Authenticated Web API]
    API --> AUTH[Authentication Service]
    API --> SESS[Conversation Session Manager]
    AUTH --> DB[(PostgreSQL)]
    SESS --> DB
    SESS <--> MEM[Ephemeral Per-Session Memory]
    SESS --> BRIDGE[Existing Python Nancy Bridge]
    BRIDGE <--> UE[Existing Unreal MetaHuman]
```

Only the web backend accesses PostgreSQL. Live media and unsaved transcripts are not persisted in the database.

## 3. Entity relationships

```mermaid
erDiagram
    USERS ||--o{ AUTH_IDENTITIES : has
    USERS ||--o{ AUTH_SESSIONS : owns
    USERS ||--o{ EMAIL_TOKENS : requests
    USERS ||--o| USER_PREFERENCES : configures
    USERS ||--o{ CONVERSATIONS : saves
    USERS ||--o{ AVATAR_SESSIONS : starts
    USERS ||--o{ AUDIT_LOGS : generates
    CONVERSATIONS ||--o{ MESSAGES : contains
    CONVERSATIONS ||--o{ CONVERSATION_RESUMES : resumed_by
    AVATAR_SESSIONS ||--o{ CONVERSATION_RESUMES : links
    AVATAR_SESSIONS ||--o{ SESSION_EVENTS : emits

    USERS {
        uuid id PK
        text email UK
        text display_name
        text status
        timestamptz created_at
        timestamptz updated_at
    }
    AUTH_IDENTITIES {
        uuid id PK
        uuid user_id FK
        text provider
        text provider_subject
        text password_hash
        timestamptz created_at
    }
    AUTH_SESSIONS {
        uuid id PK
        uuid user_id FK
        text token_hash UK
        timestamptz expires_at
        timestamptz revoked_at
    }
    EMAIL_TOKENS {
        uuid id PK
        uuid user_id FK
        text purpose
        text token_hash UK
        timestamptz expires_at
        timestamptz used_at
    }
    USER_PREFERENCES {
        uuid user_id PK,FK
        text language
        boolean captions_enabled
        boolean reduced_motion
    }
    CONVERSATIONS {
        uuid id PK
        uuid user_id FK
        text title
        bigint version
        timestamptz saved_at
        timestamptz updated_at
    }
    MESSAGES {
        uuid id PK
        uuid conversation_id FK
        integer sequence_number
        text role
        text content
        text language
        timestamptz created_at
    }
    AVATAR_SESSIONS {
        uuid id PK
        uuid user_id FK
        text avatar_id
        text status
        timestamptz started_at
        timestamptz ended_at
    }
    CONVERSATION_RESUMES {
        uuid id PK
        uuid conversation_id FK
        uuid avatar_session_id FK
        timestamptz resumed_at
    }
    SESSION_EVENTS {
        uuid id PK
        uuid avatar_session_id FK
        text event_type
        timestamptz created_at
    }
    AUDIT_LOGS {
        uuid id PK
        uuid user_id FK
        text event_type
        timestamptz created_at
    }
```

**11 tables** are proposed. Authentication recovery and operational events are included as supporting tables.

## 4. Table rules and indexes

| Table | Required constraints / indexes |
|---|---|
| `users` | Unique normalized email; allowed account status; timestamps |
| `auth_identities` | Unique `(provider, provider_subject)`; provider in `password`, `google`, `microsoft`; password hash only for password identity; securely verify account linking |
| `auth_sessions` | Unique token hash; index `(user_id, expires_at)`; revocation and expiry enforced |
| `email_tokens` | Unique token hash; index `(user_id, purpose, expires_at)`; one-time use and expiration |
| `user_preferences` | `user_id` PK/FK; validated language and settings |
| `conversations` | Index `(user_id, updated_at DESC)`; positive `version` for optimistic locking |
| `messages` | Unique `(conversation_id, sequence_number)`; nonempty content; validated role |
| `avatar_sessions` | Index `(user_id, status)`; valid lifecycle states |
| `conversation_resumes` | Index `(conversation_id, resumed_at DESC)`; ownership checked through related entities |
| `session_events` | Index `(avatar_session_id, created_at DESC)`; no sensitive payloads |
| `audit_logs` | Index `(user_id, created_at DESC)`; user reference nullable for anonymous login failures |

Use UUID primary keys, `TIMESTAMPTZ`, foreign keys, transactional writes, and explicit deletion behavior. On conversation deletion, cascade to `messages` and `conversation_resumes` after invalidating active resume contexts. Do not cascade unrelated security audit records containing only minimal metadata.

## 5. Authentication and identity

```mermaid
flowchart TD
    START[Open UAvatar] --> CHOICE{Sign-in method}
    CHOICE -->|Email| REGISTER[Register or Sign In]
    REGISTER --> VERIFY[Email Verification / Password Check]
    CHOICE -->|Google| GOOGLE[Google OIDC]
    CHOICE -->|Microsoft| MS[Microsoft OIDC]
    VERIFY --> ACCOUNT[Validated UAvatar User]
    GOOGLE --> ACCOUNT
    MS --> ACCOUNT
    ACCOUNT --> SESSION[Create Server-Managed Session]
    SESSION --> DASH[Dashboard]
```

Use Argon2id for password hashes, OIDC authorization code + PKCE, verified provider subjects, rate limiting, and HttpOnly/Secure/SameSite cookies. Link identities only after proof of ownership; matching email alone is insufficient. Google/Microsoft login requires internet even when the AI runs locally.

## 6. Explicit save and resume

```mermaid
sequenceDiagram
    actor User
    participant UI as React Website
    participant API as Web Backend
    participant DB as PostgreSQL
    participant AI as Nancy Bridge
    User->>UI: Start conversation
    UI->>API: Create isolated live session
    API->>AI: Start conversation context
    AI-->>UI: Replies and captions
    Note over API,AI: Unsaved transcript remains ephemeral
    User->>UI: Save conversation
    UI->>API: Explicit save request
    API->>DB: Transactionally save transcript
    DB-->>UI: Saved conversation ID
    User->>UI: Reopen saved conversation
    UI->>API: Resume request
    API->>DB: Verify ownership and load history
    API->>AI: Restore bounded recent context
    AI-->>UI: Resume conversation
    Note over UI,DB: New turns persist only on another explicit Save
```

Resume only the bounded context the local CPU LLM can process efficiently; test any summarization of older turns. A saved transcript is not automatically a permanent AI memory.

## 7. Isolation and authorization

```mermaid
flowchart LR
    A[User A] --> SA[Session A]
    B[User B] --> SB[Session B]
    SA --> CA[Private Context A]
    SB --> CB[Private Context B]
    SA --> OA[Owned Conversations A]
    SB --> OB[Owned Conversations B]
    SA --> CAP[Avatar Capacity Scheduler]
    SB --> CAP
```

Every read, save, resume, rename, and delete checks the authenticated owner. The runtime must isolate transcripts, microphone streams, AI context, and Unreal stream assignments. PostgreSQL row-level security can add defense in depth if request-scoped identity is safely configured. Concurrent logins do **not** guarantee concurrent live MetaHuman renders on the RTX 3050.

## 8. Permanent deletion

```mermaid
flowchart TD
    DEL[Delete saved conversation] --> AUTH[Authenticate and check owner]
    AUTH --> OK{Authorized?}
    OK -->|No| REJECT[Reject]
    OK -->|Yes| INVALIDATE[Invalidate active resume context]
    INVALIDATE --> TX[Delete messages, resume links and conversation in transaction]
    TX --> CONFIRM[Confirm active-storage deletion]
```

Never include conversation text in audit logs. Define backup retention and restore-time deletion reconciliation so removed conversations are not inadvertently resurrected.

## 9. Data classification

| Data | Location |
|---|---|
| User identities and account settings | PostgreSQL |
| Saved transcripts and metadata | PostgreSQL |
| Authentication sessions (hashed tokens) | PostgreSQL |
| Unsaved transcript and active LLM context | Ephemeral per-session memory |
| Live audio and WebRTC video | Runtime streaming buffers |
| MetaHuman assets | Existing Unreal project |
| AI model weights | Existing local model storage |
| Audit event metadata | PostgreSQL, without speech or medical content |

## 10. Security and operations

- Backend-only database credentials; parameterized queries and least-privilege roles.
- TLS for deployed network connections; appropriate local development exceptions only.
- CSRF protection, session expiry, revocation, and login/registration rate limits.
- No raw speech/video persistence by default; disable sensitive speech logging for real use.
- Encrypted, access-controlled backups with a documented retention and deletion policy.
- Transactional migrations and rollback planning; database monitoring without sensitive content.
- Preserve Nancy's existing medical-safety checks and emergency behavior.

## 11. Implementation structure (proposed)

```text
AI-Avatar/
├── docs/
│   ├── PRD_UI.md
│   ├── System_Design_UI.md
│   └── Database_Design_UI.md
├── tools/bridge/             # Existing Nancy runtime
├── unreal/                   # Existing MetaHuman
└── web/
    ├── frontend/
    └── backend/
        ├── auth/
        ├── conversations/
        ├── sessions/
        ├── database/
        │   ├── models/
        │   ├── migrations/
        │   └── repositories/
        └── tests/
```

**Suggested tooling:** SQLAlchemy 2.x + Alembic, subject to repository dependency audit.

## 12. Remaining implementation decisions

| Topic | Proposed default / validation |
|---|---|
| Temporary unsaved session expiry | Configurable TTL; delete on expiry |
| Saved conversation resume | Restore bounded recent turns; benchmark summaries |
| Account recovery | Expiring, one-use verification/reset tokens |
| Simultaneous edits | Optimistic version checks |
| Avatar concurrency | Measure GPU worker capacity before setting limits |
| Database backup | Encrypted local backup and deletion-aware restore |
| Public registration abuse | Verification, throttling, and abuse controls |
| Data retention compliance | Review for actual deployment jurisdiction and healthcare data |

**Implementation status:** Design only. No migrations, tables, or application code have been created by this document.
