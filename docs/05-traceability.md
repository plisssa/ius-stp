# 5. Матрица трассируемости

Матрица показывает, как каждое ключевое требование связано с правилом исходного процесса, элементом модели процесса, будущим элементом архитектуры и задачами.

Полная цепочка: **требование (EARS) → правило исходного процесса (BR) → элемент модели процесса (BPMN) → компонент архитектуры → требование спецификации (FR) → задачи**.

## 5.1. Будущие элементы архитектуры

Компоненты выделены по ответственности, в стиле C4 (уровень контейнеров). Как они будут развёрнуты и на каких технологиях — решается на этапе архитектуры; модули кода добавляются в матрицу после реализации (задача T085).

| ID | Компонент | Ответственность |
|---|---|---|
| C-PORTAL | Портал клиента (веб) | Создание заявок, переписка, обратная связь, возобновление |
| C-DESK | Рабочее место инженера и руководителя (веб) | Очередь, карточка заявки, назначение, эскалация, экран утверждения предложений ассистента |
| C-TICKET | Сервис заявок | Номера, статусы, исполнитель, переписка, правила закрытия и возобновления |
| C-SLA | Контроль сроков | Сроки первого ответа, проверка по расписанию, производственный календарь |
| C-NOTIFY | Уведомления | Письма и сообщения в Slack по событиям |
| C-BUS | Передача событий | Доставка событий между компонентами с гарантией доставки (R7) |
| C-REF | Справочники | Организации и нормативы SLA, инженеры (уровень, компетенции), типы, приоритеты, инсталляции |
| C-REPORT | Отчёты | Отчёты ФТ-27…29, расчёт KPI |
| C-AUDIT | Журнал аудита | Неизменяемая история изменений и решений |
| C-AGENT | ИИ-ассистент | Предложения А1–А4, ограничения, журнал вызовов инструментов |
| MCP-TICKETS, MCP-KB, MCP-STAFF | Серверы инструментов ассистента | Доступ ассистента к заявкам, базе знаний, данным об инженерах (разрешённый список — `docs/04` §4.1 и `plan.md`) |

## 5.2. EARS → процесс → архитектура → задачи

| EARS | Бизнес-правило | Элемент BPMN | Компонент | Требование spec | Задачи (tasks.md) | Принцип |
|---|---|---|---|---|---|---|
| EARS-01 | BR-02 | T_Register | C-TICKET | FR-002 | T022, T023 | P3 |
| EARS-02 | BR-01, BR-03, BR-04 | T_Submit, T_Register | C-PORTAL, C-TICKET | FR-001, FR-003, FR-004 | T019–T021, T024–T026 | P3 |
| EARS-03 | BR-07, BR-08 | T_StartSLA | C-SLA, C-REF | FR-005–FR-007 | T030, T034–T036, T042 | P4 |
| EARS-04 | BR-11 | ICE_Warn, T_Warn | C-SLA, C-NOTIFY | FR-008 | T031, T037, T040 | P4 |
| EARS-05 | BR-10 | ICE_Breach, T_Breach, EE_Breach | C-SLA, C-NOTIFY, C-AUDIT | FR-009 | T031, T032, T037, T040 | P4, P6 |
| EARS-06 | BR-05, BR-09, BR-16, BR-18 | T_RecordResponse, ITE_FirstResp, ICE_FirstResp1/2 | C-TICKET, C-SLA, C-BUS | FR-010 | T033, T038, T039 | P4 |
| EARS-07 | BR-12 | T_Notify | C-NOTIFY, C-BUS | FR-011 | T020, T027–T029 | P3 |
| EARS-08 | BR-06, BR-13 | T_HeadAssign | C-DESK, C-TICKET, C-AUDIT | FR-012, FR-013 | T044, T046, T050–T052 | P6 |
| EARS-09 | BR-15 | T_Escalate | C-DESK, C-TICKET, C-REF | FR-015 | T044, T047, T051 | P6 |
| EARS-10 | BR-19 | BT_3days, GW_CloseNoReply, T_CloseDecision | C-TICKET, C-SLA | FR-018 | T053, T058 | P4 |
| EARS-11 | BR-20 | EBG_Reopen, ICE_Reopen, ICE_2weeks | C-PORTAL, C-TICKET | FR-020 | T054, T057, T059, T060 | P3 |
| EARS-12 | BR-21 | T_ClientReview, GW_Solved | C-PORTAL, C-TICKET | FR-017 | T055, T057, T059 | P3 |
| EARS-13 | BR-17 | GW_Extended, T_RemoteDiag | C-DESK, C-REF | FR-016 | T045, T049 | P5 |
| EARS-14 | целевой процесс (1.7) | T_AIProposal | C-AGENT, MCP-TICKETS, MCP-KB, MCP-STAFF, C-DESK | FR-023, FR-024, FR-027 | T068, T070–T079 | P2, P5, P6 |
| EARS-15 | целевой процесс (1.7) | T_AIProposal (деградация) | C-AGENT, C-TICKET, C-SLA | FR-026 | T068, T077, T080 | P4 |

Требования spec вне EARS: FR-014 (приоритет и инсталляция) → T048; FR-019 (закрытие «решено») → T055, T057; FR-021 (отчёты) → T061–T066; FR-022 (история) → T010; FR-025 (недоверенные данные) → T067, T077.

## 5.3. Покрытие бизнес-правил

Проверка обратного направления: каждое правило исходного процесса закрыто хотя бы одним требованием.

| BR | EARS | ФТ |
|---|---|---|
| BR-01 | EARS-02 | ФТ-01, ФТ-02 |
| BR-02 | EARS-01 | ФТ-03 |
| BR-03, BR-04 | EARS-02 | ФТ-03 |
| BR-05 | EARS-06 | ФТ-08 |
| BR-06 | EARS-08, EARS-09 | ФТ-09 |
| BR-07, BR-08 | EARS-03 | ФТ-17, ФТ-18 |
| BR-09 | EARS-06 | ФТ-21 |
| BR-10 | EARS-05 | ФТ-20 |
| BR-11 | EARS-04 | ФТ-19 |
| BR-12 | EARS-07 | ФТ-22, ФТ-23 |
| BR-13 | EARS-08 | ФТ-07, ФТ-09, ФТ-16 |
| BR-14 | — | ФТ-10, ФТ-11 |
| BR-15 | EARS-09 | ФТ-13 |
| BR-16 | EARS-06 | ФТ-12 |
| BR-17 | EARS-13 | ФТ-14 |
| BR-18 | EARS-06 | — |
| BR-19 | EARS-10 | ФТ-15 |
| BR-20 | EARS-11 | ФТ-06 |
| BR-21 | EARS-12 | ФТ-04, ФТ-05 |
| BR-22 | — | ФТ-05, ФТ-15 |
| BR-23 | — | ФТ-27, ФТ-28, ФТ-29 |

BR-14, BR-22 и BR-23 покрыты функциональными требованиями (ФТ); отдельных требований EARS для них нет, так как в EARS вынесены 15 ключевых требований (— 10–15).

## 5.4. Модули кода демонстрационного сервиса (этап архитектуры, задача T085)

Реализация выполнена на этапе архитектуры в папке `service/` (описание — `service/README.md`, схема модулей — `service/modules.png`). Все 15 требований EARS реализованы в сервисе, включая назначение и эскалацию (EARS-08, EARS-09), расширенную поддержку (EARS-13) и рекомендацию исполнителя через MCP-STAFF.

| Компонент | Модуль и функции | Проверка |
|---|---|---|
| C-PORTAL | `web/app.js` (портал клиента); `app.py`: `register`, `client_action` | verify_team.py, verify.py |
| C-DESK | `web/app.js` (очередь, карточка заявки, решения, раздел «ИИ-ассистент»); `app.py`: `decide`, `set_type`, `reply`, `close`, `assign` (назначение и эскалация), `remote_consent`, `save_ai_settings` | verify.py, verify_team.py |
| C-TICKET | `app.py`: `register`, `next_number`, `engineer_answer`, `close`, `client_action` | verify.py |
| C-SLA | `app.py`: `deadline`, `working_days_between`, `sla_tick`, `sla_worker`; `sla.json` | verify.py |
| C-NOTIFY | `app.py`: `notify`, `notify_engineers_email` (журнал писем и Slack) | verify.py, verify_team.py |
| C-BUS | `app.py`: `tx` — уведомление записывается в той же транзакции, что и изменение заявки | verify_shared.py |
| C-REF | `sla.json` (договоры SLA, расширенная поддержка), `data.json` (статьи базы знаний, справочник инженеров) | verify.py |
| C-REPORT | `app.py`: `reports` | verify.py, verify_team.py |
| C-AUDIT | `app.py`: `audit`; таблица `audit` | verify.py |
| C-AGENT | `app.py`: `classify`, `suggest`, `recommend`, `auto_assist`, `invoke`, `read_tool`, `ai_report`, `ai_watch`; `classifier.py`, `priority.py`, `ml/model.json` | verify.py, verify_shared.py, eval/eval_a1.py, eval/eval_a2.py, eval/eval_a4.py |
| MCP-TICKETS, MCP-KB, MCP-STAFF | `mcp_stdio.py` (tickets.get, tickets.search_similar, kb.search, staff.get_candidates, staff.get_history_with_org; маскирование данных), `read-only.sb`, `server/mcp_service.py`; манифест `tools.json` | verify.py, verify_shared.py |

## 5.5. Изменения этапа оценки (SDD-backfill)

Требования FR-028–FR-033 и критерии SC-010, SC-011 добавлены в спецификацию после реализации; задачи T087–T094 — в `tasks.md` (Phase 10).

| Требование | Источник | Модуль | Задача | Проверка |
|---|---|---|---|---|
| FR-028 | ИИ-04, EARS-14 | `app.py`: `suggest`, `after_client` | T087 | verify.py |
| FR-029 | ИИ-09, НФТ-09 | `mcp_stdio.py`: `mask` | T088 | verify.py |
| FR-030 | ИИ-10, ИИ-12, НФТ-13 | `app.py`: `ai_report`, `ai_watch` | T089 | verify.py |
| FR-031 | НФТ-01, НФТ-13, ИИ-11 | `observe.py`; `app.py`: `Handler.timed`, `/metrics`, `/api/health`, `/api/observe` | T091 | verify.py, load_test.py |
| FR-032 | ИИ-08, ИИ-10, P4 | `app.py`: `drift`, `template`, `ai_watch`; `observe.py`: `psi` | T092 | verify.py |
| FR-033 | BR-12, ФТ-22 | `app.py`: `register`, `engineer_answer`; `web/app.js` | T090 | verify_team.py |
| SC-010 | НФТ-01, НФТ-03, НФТ-05 | `app.py`: `INDEXES`, `reports`, `next_number`, `QUEUE_LIMIT` | T093, T094 | evaluation/slo/load_test.py |
| SC-011 | ИИ-10 | `app.py`: `ai_watch` | T092 | verify.py |
