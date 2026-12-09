import { useEffect, useState } from "react";
import {
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  CheckCircle2,
  Clock,
  Database,
  Flag,
  Globe,
  History,
  Lock,
  PauseCircle,
  Plus,
  RotateCcw,
  Sparkles,
  Upload,
  Users,
} from "lucide-react";
import { apiFetch } from "../lib/api";
import { TicketProductivityPanel } from "./TicketProductivityPanel";

interface SlaFlag {
  percent: number;
  flag: "green" | "yellow" | "orange" | "red";
  label: string;
  is_paused?: boolean;
  paused_since?: string | null;
  paused_total_seconds?: number;
  target_minutes?: number;
  elapsed_working_seconds?: number;
}

interface RequiredFieldSpec {
  key: string;
  label: string;
  type: string;
}

interface AvailableTransition {
  id: string | null;
  from_status_code: string;
  to_status_code: string;
  to_status_name: string;
  to_status_color: string;
  to_clock_behavior: string;
  label: string;
  required_fields: RequiredFieldSpec[];
}

interface TransitionLogItem {
  id: string;
  from_status_code: string;
  to_status_code: string;
  transition_label: string | null;
  actor_name: string;
  actor_upn: string | null;
  captured_fields: Record<string, string>;
  sla_was_paused: boolean;
  elapsed_working_seconds: number;
  occurred_at: string;
}

interface DualSlaStatus {
  policy: {
    id: string | null;
    name: string;
    calendar_mode: string;
    warning_threshold_pct: number;
  };
  response: {
    target_minutes: number;
    elapsed_seconds: number;
    percent: number;
    status: string;
    flag: "green" | "yellow" | "orange" | "red";
    label: string;
    first_response_at: string | null;
    breached: boolean;
  };
  resolution: {
    target_minutes: number;
    elapsed_seconds: number;
    percent: number;
    status: string;
    flag: "green" | "yellow" | "orange" | "red";
    label: string;
    breached: boolean;
    is_paused: boolean;
  };
}

interface EscalationLogItem {
  id: string;
  escalation_type: string;
  trigger_source: string;
  from_level: string | null;
  to_level: string | null;
  actor_name: string;
  reason: string | null;
  occurred_at: string;
}

interface TicketItem {
  id: string;
  ticket_number: string;
  ticket_type: "incidente" | "solicitud";
  title: string;
  description: string;
  status_code: string;
  priority_code: string;
  impact?: "alto" | "medio" | "bajo" | null;
  urgency?: "critica" | "moderada" | "nula" | null;
  category_id?: string | null;
  assignee_id?: string | null;
  assignee_name?: string | null;
  assignment_method?: string | null;
  support_group_id?: string | null;
  support_group_name?: string | null;
  support_level?: string;
  escalation_count?: number;
  client_ip: string | null;
  device_name: string | null;
  time_to_assign_seconds: number;
  active_handling_seconds: number;
  wait_user_seconds: number;
  wait_vendor_seconds: number;
  sla_paused_at?: string | null;
  sla_paused_total_seconds?: number;
  root_cause?: string | null;
  solution?: string | null;
  cancel_reason?: string | null;
  hold_reason?: string | null;
  estimated_resume_at?: string | null;
  reopen_count?: number;
  last_reopen_reason?: string | null;
  sla_flag: SlaFlag;
  sla_status?: DualSlaStatus;
}

interface TicketDetail extends TicketItem {
  can_view_internal_notes?: boolean;
  comments?: Array<{
    id: string;
    author_id: string;
    author_name?: string;
    body: string;
    is_internal: boolean;
    created_at: string;
  }>;
  available_transitions?: AvailableTransition[];
  transition_history?: TransitionLogItem[];
  escalation_history?: EscalationLogItem[];
  linked_assets?: Array<{
    id: string;
    asset_tag: string;
    name: string;
    asset_type_code: string;
    status: string;
  }>;
}

interface QueueSummaryGroup {
  id: string;
  code: string;
  name: string;
  support_level: string;
  assignment_mode: "manual" | "round_robin" | "least_loaded";
  open_count: number;
  unassigned_count: number;
  breached_count: number;
  member_count: number;
  members: Array<{
    user_id: string;
    upn: string;
    display_name: string;
    is_lead: boolean;
    is_active: boolean;
    open_tickets: number;
  }>;
}

interface QueueSummaryResponse {
  total_open_count: number;
  unassigned_group_open_count: number;
  my_open_count: number;
  queues: QueueSummaryGroup[];
}

const ASSIGNMENT_METHOD_LABELS: Record<string, string> = {
  manual: "Manual",
  round_robin: "Round-Robin",
  least_loaded: "Menor carga",
  rule_direct: "Regla directa",
};

const FLAG_STYLES: Record<SlaFlag["flag"], string> = {
  green: "bg-emerald-50 text-emerald-700 border-emerald-200",
  yellow: "bg-amber-50 text-amber-700 border-amber-200",
  orange: "bg-orange-50 text-orange-700 border-orange-200",
  red: "bg-red-50 text-red-700 border-red-200",
};

const PRIORITY_STYLES: Record<string, string> = {
  critica: "bg-red-100 text-red-800",
  alta: "bg-orange-100 text-orange-800",
  media: "bg-violet-100 text-violet-800",
  baja: "bg-slate-100 text-slate-700",
};

const FIELD_LABELS: Record<string, string> = {
  root_cause: "Causa raíz",
  solution: "Solución",
  cancel_reason: "Motivo cancelación",
  hold_reason: "Motivo espera",
  estimated_resume_at: "Reanudación estimada",
  reopen_reason: "Motivo reapertura",
  assignee_id: "Agente asignado",
};

export function TicketBoard({ catalogId, token = "" }: { catalogId: string; token?: string }) {
  const [tickets, setTickets] = useState<TicketItem[]>([]);
  const [selected, setSelected] = useState<TicketItem | null>(null);
  const [showCreate, setShowCreate] = useState(false);

  const [categories, setCategories] = useState<
    Array<{ id: string; name: string; parent_id: string | null }>
  >([]);
  const [users, setUsers] = useState<Array<{ id: string; upn: string; display_name: string }>>([]);
  const [statuses, setStatuses] = useState<Array<{ code: string; name: string; color?: string }>>([]);
  const [comments, setComments] = useState<
    Array<{
      id: string;
      author_id: string;
      author_name?: string;
      body: string;
      is_internal: boolean;
      created_at: string;
    }>
  >([]);
  const [cannedResponses, setCannedResponses] = useState<
    Array<{ id: string; title: string; shortcut: string | null; body: string; is_internal_default: boolean }>
  >([]);
  const [ticketTemplates, setTicketTemplates] = useState<
    Array<{
      id: string;
      name: string;
      ticket_type: "incidente" | "solicitud";
      default_title: string;
      default_description: string;
      default_category_id: string | null;
      default_support_group_id: string | null;
      default_tasks: Array<{ title: string }>;
    }>
  >([]);
  const [selectedTemplateId, setSelectedTemplateId] = useState("");
  const [kbSuggestions, setKbSuggestions] = useState<
    Array<{ id: string; article_number: string; title: string; summary: string }>
  >([]);
  const [linkedAssets, setLinkedAssets] = useState<
    Array<{ id: string; asset_tag: string; name: string; status: string }>
  >([]);
  const [availableTransitions, setAvailableTransitions] = useState<AvailableTransition[]>([]);
  const [transitionHistory, setTransitionHistory] = useState<TransitionLogItem[]>([]);
  const [escalationHistory, setEscalationHistory] = useState<EscalationLogItem[]>([]);
  const [groups, setGroups] = useState<
    Array<{ id: string; name: string; support_level: string; assignment_mode?: string }>
  >([]);
  const [queueSummary, setQueueSummary] = useState<QueueSummaryResponse | null>(null);
  const [activeQueueFilter, setActiveQueueFilter] = useState<string>("all"); // 'all' | 'mine' | 'unassigned' | groupId
  const [onlyOpenFilter, setOnlyOpenFilter] = useState(false);

  // Manual escalation state (Phase 2)
  const [showEscalate, setShowEscalate] = useState(false);
  const [escType, setEscType] = useState<"functional" | "hierarchical">("functional");
  const [escGroupId, setEscGroupId] = useState("");
  const [escLevel, setEscLevel] = useState<"L1" | "L2" | "L3">("L2");
  const [escSupervisorId, setEscSupervisorId] = useState("");
  const [escReason, setEscReason] = useState("");

  // Active transition form modal/drawer
  const [pendingTransition, setPendingTransition] = useState<AvailableTransition | null>(null);
  const [transitionValues, setTransitionValues] = useState<Record<string, string>>({});
  const [transitionError, setTransitionError] = useState<string | null>(null);
  const [transitionBusy, setTransitionBusy] = useState(false);

  const [assigneeId, setAssigneeId] = useState("");
  const [assignGroupId, setAssignGroupId] = useState("");
  const [commentBody, setCommentBody] = useState("");
  const [commentInternal, setCommentInternal] = useState(false);

  const [triageCategoryId, setTriageCategoryId] = useState("");
  const [triageImpact, setTriageImpact] = useState<"alto" | "medio" | "bajo">("medio");
  const [triageUrgency, setTriageUrgency] = useState<"critica" | "moderada" | "nula">("moderada");
  const [triageMsg, setTriageMsg] = useState<string | null>(null);

  // Create ticket form
  const [ticketType, setTicketType] = useState<"incidente" | "solicitud">("incidente");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [createCategoryId, setCreateCategoryId] = useState("");
  const [createGroupId, setCreateGroupId] = useState("");
  const [file, setFile] = useState<File | null>(null);

  const statusNameMap = new Map(statuses.map((s) => [s.code, s.name]));

  const loadTicketDetail = (ticketId: string) => {
    apiFetch<TicketDetail>(`/api/v1/tickets/${ticketId}`, token)
      .then((detail) => {
        setSelected(detail);
        setAssigneeId(detail.assignee_id ?? "");
        setAssignGroupId(detail.support_group_id ?? "");
        setComments(detail.comments ?? []);
        setAvailableTransitions(detail.available_transitions ?? []);
        setTransitionHistory(detail.transition_history ?? []);
        setEscalationHistory(detail.escalation_history ?? []);
        setLinkedAssets(detail.linked_assets ?? []);
      })
      .catch(() => null);
  };

  const loadQueues = () => {
    apiFetch<QueueSummaryResponse>(`/api/v1/catalogs/${catalogId}/queues`, token)
      .then(setQueueSummary)
      .catch(() => null);
  };

  const loadTickets = (queueFilter = activeQueueFilter, onlyOpen = onlyOpenFilter) => {
    const params = new URLSearchParams();
    if (queueFilter === "mine") {
      params.set("assignee_id", "me");
    } else if (queueFilter === "unassigned") {
      params.set("support_group_id", "unassigned");
    } else if (queueFilter !== "all") {
      params.set("support_group_id", queueFilter);
    }
    if (onlyOpen) {
      params.set("only_open", "true");
    }
    const qs = params.toString();
    const url = `/api/v1/catalogs/${catalogId}/tickets${qs ? `?${qs}` : ""}`;
    apiFetch<TicketItem[]>(url, token)
      .then((rows) => {
        setTickets(rows);
        if (selected) {
          const updated = rows.find((r) => r.id === selected.id);
          if (updated) {
            setSelected(updated);
          } else {
            setSelected(rows[0] ?? null);
          }
        } else if (rows.length > 0) {
          setSelected(rows[0]);
        }
      })
      .catch(() => null);
    loadQueues();
  };

  useEffect(() => {
    loadTickets(activeQueueFilter, onlyOpenFilter);
  }, [catalogId, token, activeQueueFilter, onlyOpenFilter]);

  useEffect(() => {
    apiFetch<Array<{ id: string; name: string; parent_id: string | null }>>(
      `/api/v1/catalogs/${catalogId}/categories`,
      token
    )
      .then(setCategories)
      .catch(() => null);
    apiFetch<Array<{ code: string; name: string; color?: string }>>(
      `/api/v1/catalogs/${catalogId}/statuses`,
      token
    )
      .then(setStatuses)
      .catch(() => null);
    apiFetch<Array<{ id: string; upn: string; display_name: string }>>("/api/v1/rbac/users", token)
      .then(setUsers)
      .catch(() => null);
    apiFetch<Array<{ id: string; name: string; support_level: string; assignment_mode?: string }>>(
      `/api/v1/catalogs/${catalogId}/groups`,
      token
    )
      .then(setGroups)
      .catch(() => null);
    apiFetch<
      Array<{
        id: string;
        title: string;
        shortcut: string | null;
        body: string;
        is_internal_default: boolean;
      }>
    >(`/api/v1/catalogs/${catalogId}/canned-responses`, token)
      .then(setCannedResponses)
      .catch(() => null);
    apiFetch<
      Array<{
        id: string;
        name: string;
        ticket_type: "incidente" | "solicitud";
        default_title: string;
        default_description: string;
        default_category_id: string | null;
        default_support_group_id: string | null;
        default_tasks: Array<{ title: string }>;
      }>
    >(`/api/v1/catalogs/${catalogId}/ticket-templates`, token)
      .then(setTicketTemplates)
      .catch(() => null);
  }, [catalogId, token]);

  useEffect(() => {
    if (selected) {
      setTriageCategoryId(selected.category_id ?? "");
      setTriageImpact(selected.impact ?? "medio");
      setTriageUrgency(selected.urgency ?? "moderada");
      setTriageMsg(null);
      setPendingTransition(null);
      setTransitionValues({});
      setTransitionError(null);
      loadTicketDetail(selected.id);
    }
  }, [selected?.id]);

  useEffect(() => {
    if (!showCreate || (title.trim().length < 3 && !createCategoryId)) {
      setKbSuggestions([]);
      return;
    }
    const timer = window.setTimeout(() => {
      const params = new URLSearchParams();
      if (title.trim()) params.set("q", title.trim());
      if (createCategoryId) params.set("category_id", createCategoryId);
      params.set("limit", "3");
      apiFetch<Array<{ id: string; article_number: string; title: string; summary: string }>>(
        `/api/v1/catalogs/${catalogId}/kb/suggest?${params.toString()}`,
        token
      )
        .then(setKbSuggestions)
        .catch(() => setKbSuggestions([]));
    }, 300);
    return () => window.clearTimeout(timer);
  }, [showCreate, title, createCategoryId, catalogId, token]);

  const handleCreateKbFromTicket = async () => {
    if (!selected) return;
    try {
      const art = await apiFetch<{ article_number: string; title: string }>(
        `/api/v1/tickets/${selected.id}/create-kb-article`,
        token,
        { method: "POST", body: JSON.stringify({ visibility: "public" }) }
      );
      setTriageMsg(`Artículo KB creado: ${art.article_number} (${art.title}).`);
    } catch (e) {
      setTriageMsg(e instanceof Error ? e.message : "No se pudo crear el artículo KB");
    }
  };

  const handleCreate = async () => {
    if (!title.trim() || !description.trim()) return;
    try {
      const created = selectedTemplateId
        ? await apiFetch<TicketItem>(
            `/api/v1/catalogs/${catalogId}/tickets/from-template/${selectedTemplateId}`,
            token,
            {
              method: "POST",
              body: JSON.stringify({
                title: title.trim(),
                description: description.trim(),
              }),
            }
          )
        : await apiFetch<TicketItem>(`/api/v1/catalogs/${catalogId}/tickets`, token, {
            method: "POST",
            body: JSON.stringify({
              ticket_type: ticketType,
              title: title.trim(),
              description: description.trim(),
              category_id: createCategoryId || null,
              support_group_id: createGroupId || null,
            }),
          });
      if (file) {
        const form = new FormData();
        form.append("file", file);
        await apiFetch(`/api/v1/tickets/${created.id}/attachments`, token, {
          method: "POST",
          body: form,
        });
      }
      setTitle("");
      setDescription("");
      setCreateCategoryId("");
      setCreateGroupId("");
      setSelectedTemplateId("");
      setFile(null);
      setShowCreate(false);
      loadTickets();
    } catch (e) {
      setTriageMsg(e instanceof Error ? e.message : "Error creando ticket");
    }
  };

  const handleResolution = async (action: "approve_close" | "reject_not_resolved") => {
    if (!selected) return;
    setTransitionError(null);
    let comment: string | null = null;
    if (action === "reject_not_resolved") {
      const reason = window.prompt("Indica el motivo por el cual el ticket no quedó resuelto:");
      if (!reason || !reason.trim()) return;
      comment = reason.trim();
    }
    try {
      await apiFetch(`/api/v1/tickets/${selected.id}/resolution-action`, token, {
        method: "POST",
        body: JSON.stringify({ action, comment }),
      });
      loadTickets();
      loadTicketDetail(selected.id);
    } catch (e) {
      setTransitionError(e instanceof Error ? e.message : "No se pudo ejecutar la acción");
    }
  };

  const handleAssign = async () => {
    if (!selected || (!assigneeId && !assignGroupId)) return;
    try {
      await apiFetch(`/api/v1/tickets/${selected.id}/assign`, token, {
        method: "POST",
        body: JSON.stringify({
          assignee_id: assigneeId || null,
          support_group_id: assignGroupId || null,
        }),
      });
      setTriageMsg("Asignación manual aplicada correctamente.");
      loadTickets();
      loadTicketDetail(selected.id);
    } catch (e) {
      setTriageMsg(e instanceof Error ? e.message : "Error al asignar ticket");
    }
  };

  const handleAutoAssign = async () => {
    if (!selected) return;
    try {
      const res = await apiFetch<
        TicketItem & {
          auto_assign_result?: {
            assigned: boolean;
            assignee_name?: string | null;
            support_group_name?: string | null;
            assignment_method?: string | null;
          };
        }
      >(`/api/v1/tickets/${selected.id}/auto-assign`, token, {
        method: "POST",
        body: JSON.stringify({
          support_group_id: assignGroupId || null,
        }),
      });
      const r = res.auto_assign_result;
      if (r?.assigned) {
        const mLabel = r.assignment_method
          ? ASSIGNMENT_METHOD_LABELS[r.assignment_method] ?? r.assignment_method
          : "automático";
        setTriageMsg(
          `Auto-asignado (${mLabel})${r.support_group_name ? ` · Cola: ${r.support_group_name}` : ""}${
            r.assignee_name ? ` · Agente: ${r.assignee_name}` : ""
          }.`
        );
      } else {
        setTriageMsg(
          "Ninguna regla o estrategia automática asignó agente (verifica reglas o miembros de la cola)."
        );
      }
      loadTickets();
      loadTicketDetail(selected.id);
    } catch (e) {
      setTriageMsg(e instanceof Error ? e.message : "Error en asignación automática");
    }
  };

  const handleManualEscalate = async () => {
    if (!selected || !escReason.trim()) {
      setTransitionError("Indica el motivo del escalamiento.");
      return;
    }
    setTransitionError(null);
    try {
      await apiFetch(`/api/v1/tickets/${selected.id}/escalate`, token, {
        method: "POST",
        body: JSON.stringify({
          escalation_type: escType,
          target_group_id: escType === "functional" && escGroupId ? escGroupId : null,
          target_support_level: escLevel,
          target_supervisor_id:
            escType === "hierarchical" && escSupervisorId ? escSupervisorId : null,
          reason: escReason.trim(),
        }),
      });
      setEscReason("");
      setShowEscalate(false);
      setTriageMsg("Ticket escalado correctamente.");
      loadTickets();
      loadTicketDetail(selected.id);
    } catch (e) {
      setTransitionError(e instanceof Error ? e.message : "Error escalando ticket");
    }
  };

  const executeTransition = async (tr: AvailableTransition, values: Record<string, string>) => {
    if (!selected) return;
    setTransitionBusy(true);
    setTransitionError(null);
    try {
      const body: Record<string, unknown> = { status_code: tr.to_status_code };
      const extraFields: Record<string, string> = {};
      for (const f of tr.required_fields) {
        const raw = (values[f.key] || "").trim();
        if (!raw) {
          setTransitionError(`El campo '${f.label}' es obligatorio.`);
          setTransitionBusy(false);
          return;
        }
        if (f.key === "estimated_resume_at") {
          body[f.key] = new Date(raw).toISOString();
        } else if (
          ["root_cause", "solution", "cancel_reason", "hold_reason", "reopen_reason"].includes(f.key)
        ) {
          body[f.key] = raw;
        } else {
          extraFields[f.key] = raw;
        }
      }
      if (Object.keys(extraFields).length > 0) {
        body.fields = extraFields;
      }

      await apiFetch<TicketItem>(`/api/v1/tickets/${selected.id}/transition`, token, {
        method: "POST",
        body: JSON.stringify(body),
      });
      setPendingTransition(null);
      setTransitionValues({});
      setTriageMsg(`Transición aplicada: ${tr.label} (${tr.to_status_name}).`);
      loadTickets();
      loadTicketDetail(selected.id);
    } catch (e) {
      setTransitionError(e instanceof Error ? e.message : "Transición no permitida.");
    } finally {
      setTransitionBusy(false);
    }
  };

  const handleTransitionClick = (tr: AvailableTransition) => {
    setTransitionError(null);
    if (tr.required_fields.length > 0) {
      setPendingTransition(tr);
      setTransitionValues({});
    } else {
      executeTransition(tr, {});
    }
  };

  const handleAddComment = async () => {
    if (!selected || !commentBody.trim()) return;
    try {
      await apiFetch(`/api/v1/tickets/${selected.id}/comments`, token, {
        method: "POST",
        body: JSON.stringify({ body: commentBody.trim(), is_internal: commentInternal }),
      });
      setCommentBody("");
      loadTicketDetail(selected.id);
    } catch (e) {
      setTransitionError(e instanceof Error ? e.message : "No se pudo agregar el comentario");
    }
  };

  const handleTriageUpdate = async () => {
    if (!selected) return;
    setTriageMsg(null);
    try {
      const updated = await apiFetch<TicketItem>(`/api/v1/tickets/${selected.id}/triage`, token, {
        method: "PATCH",
        body: JSON.stringify({
          category_id: triageCategoryId || null,
          impact: triageImpact,
          urgency: triageUrgency,
        }),
      });
      setSelected(updated);
      setTickets((prev) => prev.map((t) => (t.id === updated.id ? updated : t)));
      setTriageMsg(
        `Triage actualizado: Prioridad ${updated.priority_code.toUpperCase()} · SLA ${
          updated.sla_flag.target_minutes ?? "-"
        } min.`
      );
    } catch (e) {
      setTriageMsg(e instanceof Error ? e.message : "Error actualizando triage");
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold text-slate-900">Cola de Tickets y Ciclo de Vida</h2>
        <div className="flex items-center gap-3">
          <label className="flex cursor-pointer items-center gap-1.5 text-xs text-slate-600">
            <input
              type="checkbox"
              checked={onlyOpenFilter}
              onChange={(e) => setOnlyOpenFilter(e.target.checked)}
            />
            Solo abiertos
          </label>
          <button
            type="button"
            onClick={() => setShowCreate(!showCreate)}
            className="gradient-primary inline-flex cursor-pointer items-center gap-2 rounded-full px-5 py-2.5 text-sm font-semibold text-white"
          >
            <Plus className="h-4 w-4" />
            Nuevo Ticket
          </button>
        </div>
      </div>

      {/* Queue Views Bar (Phase 3) */}
      {queueSummary && (
        <div className="space-y-2 rounded-2xl border border-slate-200 bg-white p-3 shadow-2xs">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wide text-slate-400">
              <Users className="h-3.5 w-3.5" /> Colas:
            </span>
            <button
              type="button"
              onClick={() => setActiveQueueFilter("all")}
              className={`cursor-pointer rounded-full px-3 py-1 text-xs font-semibold transition ${
                activeQueueFilter === "all"
                  ? "bg-slate-900 text-white"
                  : "border border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
              }`}
            >
              Todas ({queueSummary.total_open_count})
            </button>
            <button
              type="button"
              onClick={() => setActiveQueueFilter("mine")}
              className={`cursor-pointer rounded-full px-3 py-1 text-xs font-semibold transition ${
                activeQueueFilter === "mine"
                  ? "bg-violet-600 text-white"
                  : "border border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
              }`}
            >
              Mis tickets ({queueSummary.my_open_count})
            </button>
            <button
              type="button"
              onClick={() => setActiveQueueFilter("unassigned")}
              className={`cursor-pointer rounded-full px-3 py-1 text-xs font-semibold transition ${
                activeQueueFilter === "unassigned"
                  ? "bg-amber-600 text-white"
                  : "border border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
              }`}
            >
              Sin grupo ({queueSummary.unassigned_group_open_count})
            </button>
            {queueSummary.queues.map((q) => (
              <button
                key={q.id}
                type="button"
                onClick={() => setActiveQueueFilter(q.id)}
                className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold transition ${
                  activeQueueFilter === q.id
                    ? "bg-violet-700 text-white"
                    : "border border-slate-200 bg-white text-slate-700 hover:border-violet-300"
                }`}
              >
                <span className="text-[10px] opacity-80">{q.support_level}</span>
                <span>{q.name}</span>
                <span
                  className={`rounded-full px-1.5 py-0.2 text-[10px] ${
                    activeQueueFilter === q.id
                      ? "bg-white/20 text-white"
                      : "bg-slate-100 text-slate-700"
                  }`}
                >
                  {q.open_count}
                </span>
                {q.unassigned_count > 0 && (
                  <span className="rounded-full bg-amber-100 px-1.5 text-[10px] text-amber-800">
                    {q.unassigned_count} s/a
                  </span>
                )}
              </button>
            ))}
          </div>

          {(() => {
            const activeQ = queueSummary.queues.find((q) => q.id === activeQueueFilter);
            if (!activeQ) return null;
            return (
              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2 text-[11px] text-slate-600">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold text-slate-800">{activeQ.name}</span>
                  <span className="rounded-full bg-violet-50 px-2 py-0.5 text-[10px] font-semibold text-violet-800">
                    Estrategia:{" "}
                    {ASSIGNMENT_METHOD_LABELS[activeQ.assignment_mode] ?? activeQ.assignment_mode}
                  </span>
                  {activeQ.breached_count > 0 && (
                    <span className="rounded-full bg-red-50 px-2 py-0.5 text-[10px] font-semibold text-red-700">
                      {activeQ.breached_count} SLA vencidos
                    </span>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-[10px] text-slate-400">Carga agentes:</span>
                  {activeQ.members.length === 0 ? (
                    <span className="text-[10px] italic text-slate-400">Sin miembros</span>
                  ) : (
                    activeQ.members.map((m) => (
                      <span
                        key={m.user_id}
                        className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[10px] text-slate-700"
                      >
                        {m.display_name}: <strong>{m.open_tickets}</strong>
                      </span>
                    ))
                  )}
                </div>
              </div>
            );
          })()}
        </div>
      )}

      {showCreate && (
        <div className="space-y-4 rounded-3xl border border-slate-200 bg-white p-6 shadow-xs">
          {ticketTemplates.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 rounded-xl bg-violet-50/60 p-2.5 text-xs">
              <span className="font-semibold text-violet-900">Usar plantilla:</span>
              <select
                value={selectedTemplateId}
                onChange={(e) => {
                  const id = e.target.value;
                  setSelectedTemplateId(id);
                  const tpl = ticketTemplates.find((x) => x.id === id);
                  if (tpl) {
                    setTicketType(tpl.ticket_type);
                    setTitle(tpl.default_title);
                    setDescription(tpl.default_description);
                    setCreateCategoryId(tpl.default_category_id ?? "");
                    setCreateGroupId(tpl.default_support_group_id ?? "");
                  }
                }}
                className="flex-1 rounded-xl border border-violet-200 bg-white px-3 py-1.5 text-xs"
              >
                <option value="">Ninguna (ticket en blanco)</option>
                {ticketTemplates.map((tpl) => (
                  <option key={tpl.id} value={tpl.id}>
                    {tpl.name} ({tpl.default_tasks.length} tareas)
                  </option>
                ))}
              </select>
            </div>
          )}
          <div className="flex gap-2">
            {(["incidente", "solicitud"] as const).map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => setTicketType(t)}
                className={`cursor-pointer rounded-full px-4 py-1.5 text-xs font-semibold ${
                  ticketType === t
                    ? "gradient-primary text-white"
                    : "border border-slate-200 text-slate-600"
                }`}
              >
                {t === "incidente" ? "Incidente (INC)" : "Solicitud (SOL)"}
              </button>
            ))}
          </div>
          <input
            type="text"
            placeholder="¿Cuál es el problema o solicitud?"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            className="w-full rounded-xl border border-slate-200 px-4 py-2.5 text-sm"
          />
          {kbSuggestions.length > 0 && (
            <div className="space-y-1.5 rounded-2xl border border-sky-200 bg-sky-50/70 p-3 text-xs">
              <p className="inline-flex items-center gap-1.5 font-semibold text-sky-900">
                <BookOpen className="h-3.5 w-3.5" /> Artículos sugeridos de la Base de Conocimiento:
              </p>
              {kbSuggestions.map((art) => (
                <div key={art.id} className="rounded-xl bg-white px-3 py-2 ring-1 ring-sky-100">
                  <span className="font-mono text-[10px] font-bold text-violet-700">
                    {art.article_number}
                  </span>{" "}
                  <strong className="text-slate-900">{art.title}</strong>
                  <p className="mt-0.5 text-[11px] text-slate-500">{art.summary}</p>
                </div>
              ))}
            </div>
          )}
          <textarea
            rows={3}
            placeholder="Describe brevemente lo sucedido..."
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            className="w-full rounded-xl border border-slate-200 px-4 py-2.5 text-sm"
          />
          <div className="grid gap-3 md:grid-cols-2">
            <select
              value={createCategoryId}
              onChange={(e) => setCreateCategoryId(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs"
            >
              <option value="">Categoría (opcional — activa reglas de asignación)</option>
              {categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.parent_id ? `↳ ${c.name}` : c.name}
                </option>
              ))}
            </select>
            <select
              value={createGroupId}
              onChange={(e) => setCreateGroupId(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs"
            >
              <option value="">Cola / Grupo (opcional — automático según reglas)</option>
              {groups.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.name} ({g.support_level})
                </option>
              ))}
            </select>
          </div>
          <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-dashed border-slate-300 px-4 py-3 text-xs text-slate-600">
            <Upload className="h-4 w-4 text-violet-600" />
            <span>{file ? file.name : "Adjuntar imagen o video de evidencia (opcional)"}</span>
            <input
              type="file"
              accept="image/*,video/*"
              className="hidden"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            />
          </label>
          <button
            type="button"
            onClick={handleCreate}
            className="gradient-primary cursor-pointer rounded-full px-6 py-2.5 text-sm font-semibold text-white"
          >
            Enviar Ticket
          </button>
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-5">
        <div className="space-y-2 lg:col-span-3">
          {tickets.map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setSelected(t)}
              className={`flex w-full cursor-pointer items-center justify-between rounded-2xl border p-4 text-left transition ${
                selected?.id === t.id
                  ? "border-violet-500 bg-violet-50/20"
                  : "border-slate-200 bg-white hover:border-slate-300"
              }`}
            >
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-xs font-semibold text-violet-700">
                    {t.ticket_number}
                  </span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${
                      PRIORITY_STYLES[t.priority_code] ?? "bg-slate-100 text-slate-700"
                    }`}
                  >
                    {t.priority_code}
                  </span>
                  <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-600">
                    {statusNameMap.get(t.status_code) ?? t.status_code}
                  </span>
                  {(t.reopen_count ?? 0) > 0 && (
                    <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-semibold text-rose-700">
                      Reabierto ×{t.reopen_count}
                    </span>
                  )}
                </div>
                <p className="mt-1 text-sm font-medium text-slate-900">{t.title}</p>
                <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[10px] text-slate-500">
                  {t.support_group_name && (
                    <span className="rounded bg-indigo-50 px-1.5 py-0.5 font-semibold text-indigo-700">
                      {t.support_level ?? "L1"} · {t.support_group_name}
                    </span>
                  )}
                  <span>
                    Agente: <strong className="text-slate-700">{t.assignee_name ?? "Sin asignar"}</strong>
                  </span>
                  {t.assignment_method && t.assignment_method !== "manual" && (
                    <span className="rounded bg-emerald-50 px-1.5 py-0.5 font-semibold text-emerald-700">
                      {ASSIGNMENT_METHOD_LABELS[t.assignment_method] ?? t.assignment_method}
                    </span>
                  )}
                </div>
              </div>
              {t.sla_flag.is_paused ? (
                <span className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2.5 py-1 text-[11px] font-semibold text-amber-800">
                  <PauseCircle className="h-3.5 w-3.5" />
                  SLA en pausa ({t.sla_flag.percent}%)
                </span>
              ) : (
                <span
                  className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-semibold ${
                    FLAG_STYLES[t.sla_flag.flag]
                  }`}
                >
                  <Flag className="h-3 w-3" />
                  {t.sla_flag.label} ({t.sla_flag.percent}%)
                </span>
              )}
            </button>
          ))}
        </div>

        {selected && (
          <div className="space-y-4 rounded-3xl border border-slate-200 bg-white p-5 lg:col-span-2">
            <div>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="font-mono text-xs font-semibold text-violet-700">
                  {selected.ticket_number}
                </p>
                <div className="flex items-center gap-1.5">
                  <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-semibold text-slate-800">
                    {statusNameMap.get(selected.status_code) ?? selected.status_code}
                  </span>
                  {(selected.reopen_count ?? 0) > 0 && (
                    <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-bold text-rose-800">
                      Reabierto ×{selected.reopen_count}
                    </span>
                  )}
                </div>
              </div>
              <h3 className="mt-1 text-base font-semibold text-slate-900">{selected.title}</h3>
              <p className="mt-1.5 text-xs text-slate-600">{selected.description}</p>
            </div>

            {/* Real SLA Pause alert */}
            {selected.sla_flag.is_paused && (
              <div className="rounded-2xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
                <div className="flex items-center gap-1.5 font-semibold">
                  <PauseCircle className="h-4 w-4 text-amber-600" />
                  <span>Reloj de SLA en Pausa Real</span>
                </div>
                {selected.hold_reason && (
                  <p className="mt-1">
                    <strong>Motivo:</strong> {selected.hold_reason}
                  </p>
                )}
                {selected.estimated_resume_at && (
                  <p className="mt-0.5">
                    <strong>Reanudación estimada:</strong>{" "}
                    {new Date(selected.estimated_resume_at).toLocaleString("es-PA")}
                  </p>
                )}
              </div>
            )}

            {/* Captured resolution / cancel / reopen summary */}
            {(selected.root_cause ||
              selected.solution ||
              selected.cancel_reason ||
              selected.last_reopen_reason) && (
              <div className="space-y-1 rounded-2xl border border-slate-200 bg-slate-50/70 p-3 text-xs text-slate-700">
                {selected.root_cause && (
                  <p>
                    <strong>Causa raíz:</strong> {selected.root_cause}
                  </p>
                )}
                {selected.solution && (
                  <p>
                    <strong>Solución:</strong> {selected.solution}
                  </p>
                )}
                {selected.cancel_reason && (
                  <p>
                    <strong>Motivo cancelación:</strong> {selected.cancel_reason}
                  </p>
                )}
                {selected.last_reopen_reason && (
                  <p>
                    <strong>Último motivo de reapertura:</strong> {selected.last_reopen_reason}
                  </p>
                )}
              </div>
            )}

            {/* Dual SLA Compliance (Response vs Resolution) & Support Level (Phase 2) */}
            {selected.sla_status && (
              <div className="space-y-2 rounded-2xl border border-slate-200 bg-[#FAFAFC] p-3 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-1.5">
                  <span className="font-semibold text-slate-800">
                    {selected.sla_status.policy.name}
                  </span>
                  <div className="flex items-center gap-1.5">
                    <span className="rounded-full bg-violet-100 px-2 py-0.5 text-[10px] font-bold text-violet-800">
                      {selected.support_level || "L1"}
                      {selected.support_group_name ? ` · ${selected.support_group_name}` : ""}
                    </span>
                    <span className="rounded-full bg-slate-200 px-2 py-0.5 text-[10px] font-semibold text-slate-700">
                      {selected.sla_status.policy.calendar_mode === "24x7"
                        ? "24×7"
                        : "Horario laboral"}
                    </span>
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div className="rounded-xl border border-slate-200 bg-white p-2.5">
                    <p className="text-[10px] font-semibold uppercase text-slate-400">
                      SLA Respuesta
                    </p>
                    <p className="mt-0.5 text-xs font-bold text-slate-900">
                      {selected.sla_status.response.label} ({selected.sla_status.response.percent}%)
                    </p>
                    <p className="text-[10px] text-slate-500">
                      Meta: {selected.sla_status.response.target_minutes} min
                    </p>
                  </div>
                  <div className="rounded-xl border border-slate-200 bg-white p-2.5">
                    <p className="text-[10px] font-semibold uppercase text-slate-400">
                      SLA Resolución
                    </p>
                    <p className="mt-0.5 text-xs font-bold text-slate-900">
                      {selected.sla_status.resolution.label} ({selected.sla_status.resolution.percent}%)
                    </p>
                    <p className="text-[10px] text-slate-500">
                      Meta: {selected.sla_status.resolution.target_minutes} min
                    </p>
                  </div>
                </div>
              </div>
            )}

            {/* Lifecycle timing */}
            <div className="space-y-1.5 rounded-2xl bg-slate-50 p-3 text-xs text-slate-600">
              <div className="flex items-center gap-1.5 font-medium text-slate-800">
                <Clock className="h-3.5 w-3.5 text-violet-600" />
                <span>Cronometraje del Ciclo de Vida</span>
              </div>
              <p>
                Equipo: {selected.device_name ?? "N/D"} · IP: {selected.client_ip ?? "N/D"}
              </p>
              <p>
                Impacto: <span className="font-medium capitalize">{selected.impact ?? "medio"}</span>{" "}
                · Urgencia:{" "}
                <span className="font-medium capitalize">{selected.urgency ?? "moderada"}</span> ·
                SLA Objetivo:{" "}
                <span className="font-medium">{selected.sla_flag.target_minutes ?? "-"} min</span>
              </p>
              <p>
                Asignación: {selected.time_to_assign_seconds}s · Atención:{" "}
                {selected.active_handling_seconds}s
              </p>
              <p>
                Espera Usuario: {selected.wait_user_seconds}s · Proveedor:{" "}
                {selected.wait_vendor_seconds}s · Pausa SLA:{" "}
                {selected.sla_paused_total_seconds ?? 0}s
              </p>
            </div>

            {/* Guided Allowed Transitions (Phase 1) */}
            <div className="space-y-2.5 rounded-2xl border border-slate-200 p-3.5 text-xs">
              <p className="font-semibold text-slate-900">Transiciones Permitidas</p>
              {transitionError && (
                <div className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-[11px] text-red-700">
                  {transitionError}
                </div>
              )}
              {availableTransitions.length === 0 ? (
                <p className="text-[11px] text-slate-400">
                  No hay transiciones disponibles desde este estado para tu rol actual.
                </p>
              ) : (
                <div className="flex flex-wrap gap-1.5">
                  {availableTransitions.map((tr) => (
                    <button
                      key={`${tr.from_status_code}-${tr.to_status_code}`}
                      type="button"
                      disabled={transitionBusy}
                      onClick={() => handleTransitionClick(tr)}
                      className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full border px-3 py-1.5 text-[11px] font-semibold transition ${
                        pendingTransition?.to_status_code === tr.to_status_code
                          ? "border-violet-500 bg-violet-50 text-violet-900"
                          : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                      }`}
                    >
                      <span
                        className="h-2 w-2 rounded-full"
                        style={{ backgroundColor: tr.to_status_color || "#7C3AED" }}
                      />
                      {tr.label}
                    </button>
                  ))}
                </div>
              )}

              {/* Required fields prompt for chosen transition */}
              {pendingTransition && (
                <div className="space-y-2.5 rounded-xl border border-violet-200 bg-violet-50/40 p-3">
                  <p className="font-semibold text-violet-950">
                    {pendingTransition.label} → {pendingTransition.to_status_name}
                  </p>
                  {pendingTransition.required_fields.map((field) => (
                    <div key={field.key}>
                      <label className="mb-1 block text-[11px] font-medium text-slate-700">
                        {field.label} *
                      </label>
                      {field.type === "datetime" ? (
                        <input
                          type="datetime-local"
                          value={transitionValues[field.key] ?? ""}
                          onChange={(e) =>
                            setTransitionValues((prev) => ({
                              ...prev,
                              [field.key]: e.target.value,
                            }))
                          }
                          className="w-full rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
                        />
                      ) : (
                        <textarea
                          rows={2}
                          value={transitionValues[field.key] ?? ""}
                          onChange={(e) =>
                            setTransitionValues((prev) => ({
                              ...prev,
                              [field.key]: e.target.value,
                            }))
                          }
                          placeholder={`Ingresa ${field.label.toLowerCase()}...`}
                          className="w-full rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
                        />
                      )}
                    </div>
                  ))}
                  <div className="flex justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => {
                        setPendingTransition(null);
                        setTransitionError(null);
                      }}
                      className="cursor-pointer rounded-full border border-slate-200 bg-white px-3.5 py-1 text-[11px] font-semibold text-slate-600"
                    >
                      Cancelar
                    </button>
                    <button
                      type="button"
                      disabled={transitionBusy}
                      onClick={() => executeTransition(pendingTransition, transitionValues)}
                      className="gradient-primary cursor-pointer rounded-full px-4 py-1 text-[11px] font-semibold text-white disabled:opacity-50"
                    >
                      {transitionBusy ? "Aplicando..." : "Confirmar transición"}
                    </button>
                  </div>
                </div>
              )}

              {/* Queue & Engineer assignment (Manual + Auto-assign Phase 3) */}
              <div className="space-y-2 border-t border-slate-100 pt-2.5">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-semibold text-slate-600">
                    Cola y Asignación
                  </span>
                  {selected.assignment_method && (
                    <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-600">
                      Método:{" "}
                      {ASSIGNMENT_METHOD_LABELS[selected.assignment_method] ??
                        selected.assignment_method}
                    </span>
                  )}
                </div>
                <div className="grid gap-2 sm:grid-cols-2">
                  <select
                    value={assignGroupId}
                    onChange={(e) => setAssignGroupId(e.target.value)}
                    className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
                  >
                    <option value="">Sin cola / grupo</option>
                    {groups.map((g) => (
                      <option key={g.id} value={g.id}>
                        {g.support_level} · {g.name}
                      </option>
                    ))}
                  </select>
                  <select
                    value={assigneeId}
                    onChange={(e) => setAssigneeId(e.target.value)}
                    className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
                  >
                    <option value="">Sin ingeniero asignado</option>
                    {users.map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.display_name} ({u.upn})
                      </option>
                    ))}
                  </select>
                </div>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={handleAssign}
                    className="cursor-pointer rounded-full border border-slate-200 px-3.5 py-1.5 font-semibold text-slate-700 hover:bg-slate-50"
                  >
                    Asignar manualmente
                  </button>
                  <button
                    type="button"
                    onClick={handleAutoAssign}
                    className="inline-flex cursor-pointer items-center gap-1 rounded-full border border-violet-200 bg-violet-50 px-3.5 py-1.5 font-semibold text-violet-800 hover:bg-violet-100"
                  >
                    <Sparkles className="h-3.5 w-3.5" />
                    Auto-asignar
                  </button>
                </div>
              </div>

              {/* Manual L1/L2/L3 Escalation (Phase 2) */}
              <div className="border-t border-slate-100 pt-2.5">
                <button
                  type="button"
                  onClick={() => setShowEscalate(!showEscalate)}
                  className="inline-flex cursor-pointer items-center gap-1.5 text-[11px] font-semibold text-violet-700 hover:underline"
                >
                  <ArrowUpRight className="h-3.5 w-3.5" />
                  Escalar Ticket (L1/L2/L3 o Supervisor)
                  {(selected.escalation_count ?? 0) > 0
                    ? ` · Escalado ×${selected.escalation_count}`
                    : ""}
                </button>
                {showEscalate && (
                  <div className="mt-2 space-y-2 rounded-xl border border-violet-100 bg-violet-50/40 p-3">
                    <div className="grid grid-cols-2 gap-2">
                      <select
                        value={escType}
                        onChange={(e) =>
                          setEscType(e.target.value as "functional" | "hierarchical")
                        }
                        className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
                      >
                        <option value="functional">Funcional (a grupo)</option>
                        <option value="hierarchical">Jerárquico (supervisor)</option>
                      </select>
                      <select
                        value={escLevel}
                        onChange={(e) => setEscLevel(e.target.value as "L1" | "L2" | "L3")}
                        className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
                      >
                        <option value="L1">Nivel L1</option>
                        <option value="L2">Nivel L2</option>
                        <option value="L3">Nivel L3</option>
                      </select>
                    </div>
                    {escType === "functional" ? (
                      <select
                        value={escGroupId}
                        onChange={(e) => setEscGroupId(e.target.value)}
                        className="w-full rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
                      >
                        <option value="">Selecciona grupo destino...</option>
                        {groups.map((g) => (
                          <option key={g.id} value={g.id}>
                            {g.name} ({g.support_level})
                          </option>
                        ))}
                      </select>
                    ) : (
                      <select
                        value={escSupervisorId}
                        onChange={(e) => setEscSupervisorId(e.target.value)}
                        className="w-full rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
                      >
                        <option value="">Supervisor asignado del grupo/catálogo</option>
                        {users.map((u) => (
                          <option key={u.id} value={u.id}>
                            {u.display_name} ({u.upn})
                          </option>
                        ))}
                      </select>
                    )}
                    <textarea
                      rows={2}
                      value={escReason}
                      onChange={(e) => setEscReason(e.target.value)}
                      placeholder="Motivo del escalamiento..."
                      className="w-full rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
                    />
                    <div className="flex justify-end gap-2">
                      <button
                        type="button"
                        onClick={() => setShowEscalate(false)}
                        className="cursor-pointer rounded-full border border-slate-200 bg-white px-3 py-1 text-[11px] font-semibold text-slate-600"
                      >
                        Cancelar
                      </button>
                      <button
                        type="button"
                        onClick={handleManualEscalate}
                        className="gradient-primary cursor-pointer rounded-full px-4 py-1 text-[11px] font-semibold text-white"
                      >
                        Confirmar escalamiento
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </div>

            {/* Triage */}
            <div className="space-y-2.5 rounded-2xl border border-slate-200 p-3.5 text-xs">
              <p className="font-semibold text-slate-900">
                Triage del Ingeniero · Impacto × Urgencia → SLA
              </p>
              <select
                value={triageCategoryId}
                onChange={(e) => setTriageCategoryId(e.target.value)}
                className="w-full rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
              >
                <option value="">Sin categoría / subcategoría</option>
                {categories.map((c) => {
                  const parent = c.parent_id
                    ? categories.find((p) => p.id === c.parent_id)?.name
                    : null;
                  return (
                    <option key={c.id} value={c.id}>
                      {parent ? `${parent} › ${c.name}` : c.name}
                    </option>
                  );
                })}
              </select>
              <div className="grid grid-cols-2 gap-2">
                <select
                  value={triageImpact}
                  onChange={(e) => setTriageImpact(e.target.value as "alto" | "medio" | "bajo")}
                  className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
                >
                  <option value="alto">Impacto: Alto</option>
                  <option value="medio">Impacto: Medio</option>
                  <option value="bajo">Impacto: Bajo</option>
                </select>
                <select
                  value={triageUrgency}
                  onChange={(e) =>
                    setTriageUrgency(e.target.value as "critica" | "moderada" | "nula")
                  }
                  className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
                >
                  <option value="critica">Urgencia: Crítica</option>
                  <option value="moderada">Urgencia: Moderada</option>
                  <option value="nula">Urgencia: Nula</option>
                </select>
              </div>
              <button
                type="button"
                onClick={handleTriageUpdate}
                className="gradient-primary w-full cursor-pointer rounded-full px-4 py-2 text-xs font-semibold text-white"
              >
                Actualizar Triage y SLA
              </button>
              {triageMsg && <p className="text-[11px] font-medium text-emerald-700">{triageMsg}</p>}
            </div>

            {/* Escalation History (Phase 2) */}
            {escalationHistory.length > 0 && (
              <div className="space-y-2 rounded-2xl border border-slate-200 p-3.5 text-xs">
                <div className="flex items-center gap-1.5 font-semibold text-slate-900">
                  <ArrowUpRight className="h-3.5 w-3.5 text-violet-600" />
                  <span>Historial de Escalamientos ({escalationHistory.length})</span>
                </div>
                <div className="space-y-1.5">
                  {escalationHistory.map((e) => (
                    <div
                      key={e.id}
                      className="rounded-xl border border-violet-100 bg-violet-50/40 p-2 text-[11px]"
                    >
                      <div className="flex items-center justify-between">
                        <span className="font-semibold text-violet-950">
                          {e.escalation_type === "functional" ? "Funcional" : "Jerárquico"} (
                          {e.from_level || "L1"} → {e.to_level || "L2"})
                        </span>
                        <span className="text-[10px] text-slate-400">
                          {new Date(e.occurred_at).toLocaleString("es-PA")}
                        </span>
                      </div>
                      <p className="text-[10px] text-slate-600">
                        Por <strong>{e.actor_name}</strong> · {e.reason || e.trigger_source}
                      </p>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Transition Audit Log (Phase 1) */}
            {transitionHistory.length > 0 && (
              <div className="space-y-2 rounded-2xl border border-slate-200 p-3.5 text-xs">
                <div className="flex items-center gap-1.5 font-semibold text-slate-900">
                  <History className="h-3.5 w-3.5 text-violet-600" />
                  <span>Auditoría de Transiciones ({transitionHistory.length})</span>
                </div>
                <div className="max-h-44 space-y-2 overflow-y-auto">
                  {transitionHistory.map((ev) => (
                    <div
                      key={ev.id}
                      className="rounded-xl border border-slate-100 bg-slate-50/80 p-2.5 text-[11px]"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-1">
                        <span className="inline-flex items-center gap-1 font-semibold text-slate-800">
                          {statusNameMap.get(ev.from_status_code) ?? ev.from_status_code}
                          <ArrowRight className="h-3 w-3 text-violet-600" />
                          {statusNameMap.get(ev.to_status_code) ?? ev.to_status_code}
                        </span>
                        <span className="text-[10px] text-slate-400">
                          {new Date(ev.occurred_at).toLocaleString("es-PA")}
                        </span>
                      </div>
                      <p className="mt-0.5 text-[10px] text-slate-500">
                        Por <strong>{ev.actor_name}</strong>
                        {ev.sla_was_paused ? " · Estuvo en pausa SLA" : ""}
                      </p>
                      {Object.keys(ev.captured_fields || {}).length > 0 && (
                        <div className="mt-1 space-y-0.5 border-t border-slate-200/70 pt-1 text-[10px] text-slate-600">
                          {Object.entries(ev.captured_fields).map(([k, v]) => (
                            <p key={k}>
                              <strong>{FIELD_LABELS[k] || k}:</strong> {String(v)}
                            </p>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Phase 6: Auto-linked CMDB CIs & Create KB Article from resolved ticket */}
            {(linkedAssets.length > 0 ||
              selected.status_code === "resuelto" ||
              selected.status_code === "cerrado") && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-slate-200 bg-slate-50/60 p-3 text-xs">
                <div className="flex flex-wrap items-center gap-1.5">
                  <Database className="h-3.5 w-3.5 text-indigo-600" />
                  <span className="font-semibold text-slate-700">CIs CMDB:</span>
                  {linkedAssets.length === 0 ? (
                    <span className="text-[11px] text-slate-400">Ninguno vinculado</span>
                  ) : (
                    linkedAssets.map((a) => (
                      <span
                        key={a.id}
                        className="rounded-full bg-indigo-50 px-2 py-0.5 font-mono text-[10px] font-semibold text-indigo-800"
                      >
                        {a.asset_tag} · {a.name}
                      </span>
                    ))
                  )}
                </div>
                {(selected.status_code === "resuelto" || selected.status_code === "cerrado") && (
                  <button
                    type="button"
                    onClick={handleCreateKbFromTicket}
                    className="inline-flex cursor-pointer items-center gap-1 rounded-full border border-sky-200 bg-sky-50 px-3 py-1 text-[11px] font-semibold text-sky-800 hover:bg-sky-100"
                  >
                    <BookOpen className="h-3 w-3" /> Crear artículo KB
                  </button>
                )}
              </div>
            )}

            {/* Phase 5: Tasks, Worklog, Relations/Merge & CSAT */}
            <TicketProductivityPanel
              ticketId={selected.id}
              token={token}
              allTickets={tickets}
              users={users}
              onTicketMutated={() => {
                loadTickets();
                loadTicketDetail(selected.id);
              }}
            />

            {/* Comentarios Públicos vs Notas Internas Privadas (Phase 5) */}
            <div className="space-y-2.5 rounded-2xl border border-slate-200 p-3.5 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="font-semibold text-slate-900">
                  Conversación y Notas Internas ({comments.length})
                </p>
                {cannedResponses.length > 0 && (
                  <select
                    defaultValue=""
                    onChange={(e) => {
                      const found = cannedResponses.find((c) => c.id === e.target.value);
                      if (found) {
                        setCommentBody((prev) => (prev ? `${prev}\n${found.body}` : found.body));
                        setCommentInternal(found.is_internal_default);
                      }
                      e.target.value = "";
                    }}
                    className="rounded-full border border-violet-200 bg-violet-50 px-2.5 py-1 text-[10px] font-semibold text-violet-800"
                  >
                    <option value="">+ Respuesta predefinida...</option>
                    {cannedResponses.map((cr) => (
                      <option key={cr.id} value={cr.id}>
                        {cr.shortcut ? `[${cr.shortcut}] ` : ""}
                        {cr.title}
                      </option>
                    ))}
                  </select>
                )}
              </div>
              {comments.length > 0 && (
                <div className="max-h-48 space-y-2 overflow-y-auto">
                  {comments.map((c) => (
                    <div
                      key={c.id}
                      className={`rounded-xl px-3 py-2 text-[11px] ${
                        c.is_internal
                          ? "border-2 border-amber-300 bg-amber-50/90 text-amber-950"
                          : "border border-sky-100 bg-sky-50/40 text-slate-800"
                      }`}
                    >
                      <div className="mb-1 flex items-center justify-between text-[10px]">
                        <span
                          className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-bold ${
                            c.is_internal
                              ? "bg-amber-200/80 text-amber-900"
                              : "bg-sky-100 text-sky-800"
                          }`}
                        >
                          {c.is_internal ? (
                            <>
                              <Lock className="h-2.5 w-2.5" /> Nota interna privada
                            </>
                          ) : (
                            <>
                              <Globe className="h-2.5 w-2.5" /> Respuesta pública
                            </>
                          )}
                        </span>
                        <span className="text-slate-400">
                          {c.author_name ? `${c.author_name} · ` : ""}
                          {new Date(c.created_at).toLocaleString("es-PA")}
                        </span>
                      </div>
                      <p className="whitespace-pre-wrap">{c.body}</p>
                    </div>
                  ))}
                </div>
              )}
              <textarea
                rows={2}
                placeholder={
                  commentInternal
                    ? "Escribe una nota interna privada (invisible para el usuario final)..."
                    : "Escribe una respuesta pública visible para el solicitante..."
                }
                value={commentBody}
                onChange={(e) => setCommentBody(e.target.value)}
                className={`w-full rounded-xl border px-3 py-1.5 text-xs ${
                  commentInternal
                    ? "border-amber-300 bg-amber-50/40"
                    : "border-slate-200 bg-white"
                }`}
              />
              <div className="flex items-center justify-between">
                <label className="flex cursor-pointer items-center gap-1.5 text-[11px] font-medium text-slate-700">
                  <input
                    type="checkbox"
                    checked={commentInternal}
                    onChange={(e) => setCommentInternal(e.target.checked)}
                  />
                  <Lock className="h-3 w-3 text-amber-600" />
                  Nota interna privada (solo agentes)
                </label>
                <button
                  type="button"
                  onClick={handleAddComment}
                  className={`cursor-pointer rounded-full px-3.5 py-1 text-[11px] font-semibold ${
                    commentInternal
                      ? "bg-amber-600 text-white hover:bg-amber-700"
                      : "bg-slate-900 text-white hover:bg-slate-800"
                  }`}
                >
                  {commentInternal ? "Guardar nota interna" : "Enviar respuesta pública"}
                </button>
              </div>
            </div>

            {selected.status_code === "resuelto" && (
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => handleResolution("approve_close")}
                  className="gradient-primary inline-flex flex-1 cursor-pointer items-center justify-center gap-1.5 rounded-full px-4 py-2 text-xs font-semibold text-white"
                >
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  Aprobar y Cerrar
                </button>
                <button
                  type="button"
                  onClick={() => handleResolution("reject_not_resolved")}
                  className="inline-flex flex-1 cursor-pointer items-center justify-center gap-1.5 rounded-full border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-700"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  No Resuelto
                </button>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
