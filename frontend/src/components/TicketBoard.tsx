import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  CheckCircle2,
  Clock,
  Columns2,
  Database,
  Download,
  Flag,
  Globe,
  History,
  Image as ImageIcon,
  ListChecks,
  Lock,
  MessageSquare,
  PanelLeftClose,
  PanelLeftOpen,
  Paperclip,
  PauseCircle,
  Plus,
  RotateCcw,
  Search,
  SlidersHorizontal,
  Sparkles,
  Table2,
  Upload,
  Users,
  X,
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

interface RequesterInfo {
  id: string;
  display_name: string;
  upn: string;
  email: string | null;
  department: string | null;
  location: string | null;
  ip_phone: string | null;
  manager_name: string | null;
  device_name: string | null;
  device_ip: string | null;
  is_vip?: boolean;
}

interface TicketLiveKpis {
  computed_at: string;
  daily_work_hours: number;
  clock_behavior: string;
  active_metric: string;
  is_ticking_now: boolean;
  within_working_hours: boolean;
  sla_target_minutes: number;
  time_to_assign_seconds: number;
  active_handling_seconds: number;
  wait_user_seconds: number;
  wait_vendor_seconds: number;
  work_time_hours: number;
  workload_seconds: number;
  workload_hours: number;
  utilization_pct: number;
  workload_pct: number;
  effectiveness_pct: number | null;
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
  requester_info?: RequesterInfo | null;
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
  sla_policy_id?: string | null;
  sla_policy_name?: string | null;
  sla_calendar_mode?: "business_hours" | "24x7";
  sla_warning_pct?: number;
  sla_response_target_minutes?: number;
  root_cause?: string | null;
  solution?: string | null;
  cancel_reason?: string | null;
  hold_reason?: string | null;
  estimated_resume_at?: string | null;
  reopen_count?: number;
  last_reopen_reason?: string | null;
  sla_flag: SlaFlag;
  sla_status?: DualSlaStatus;
  live_kpis?: TicketLiveKpis;
}

interface TimelineEventItem {
  id: string;
  event_type: string;
  event_label?: string;
  detail?: string;
  actor_name: string | null;
  elapsed_calendar_seconds: number;
  elapsed_working_seconds: number;
  occurred_at: string;
}

interface TicketMilestones {
  created_at: string;
  assigned_at: string | null;
  work_started_at: string | null;
  first_response_at: string | null;
  resolved_at: string | null;
  closed_at: string | null;
  last_state_changed_at: string | null;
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
  timeline?: TimelineEventItem[];
  milestones?: TicketMilestones;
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

interface SearchableAgent {
  id: string;
  upn: string;
  display_name: string;
  department?: string | null;
  in_selected_group?: boolean;
}

type DetailTab = "conversation" | "details" | "tasks" | "cmdb" | "history";

function formatDurationHms(totalSeconds: number): string {
  const s = Math.max(0, Math.floor(totalSeconds));
  const hrs = Math.floor(s / 3600);
  const mins = Math.floor((s % 3600) / 60);
  const secs = s % 60;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${hrs}h ${pad(mins)}m ${pad(secs)}s`;
}

export function TicketBoard({
  catalogId,
  token = "",
  initialTicketId = null,
  onTicketFocused,
}: {
  catalogId: string;
  token?: string;
  initialTicketId?: string | null;
  onTicketFocused?: () => void;
}) {
  const [tickets, setTickets] = useState<TicketItem[]>([]);
  const [selected, setSelected] = useState<TicketItem | null>(null);
  const [showCreate, setShowCreate] = useState(false);

  // Bloque 1 UX controls: split vs table view, collapsible ~32% left list, quick filters & 5 tabs
  const [viewMode, setViewMode] = useState<"split" | "table">("split");
  const [listCollapsed, setListCollapsed] = useState(false);
  const [listSearch, setListSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [priorityFilter, setPriorityFilter] = useState("");
  const [detailTab, setDetailTab] = useState<DetailTab>("conversation");

  // Searchable agent picker (only authorized agents/supervisors, queue members first)
  const [agentQuery, setAgentQuery] = useState("");
  const [agentResults, setAgentResults] = useState<SearchableAgent[]>([]);
  const [agentPickerOpen, setAgentPickerOpen] = useState(false);

  const [categories, setCategories] = useState<
    Array<{ id: string; name: string; parent_id: string | null }>
  >([]);
  const [users, setUsers] = useState<SearchableAgent[]>([]);
  const [statuses, setStatuses] = useState<Array<{ code: string; name: string; color?: string }>>([]);
  const [comments, setComments] = useState<
    Array<{
      id: string;
      author_id: string;
      author_name?: string;
      body: string;
      is_internal: boolean;
      created_at: string;
      attachments?: Array<{
        id: string;
        media_id: string;
        filename: string;
        mime_type: string;
        size_bytes: number;
        download_url: string;
      }>;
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
  const [timelineEvents, setTimelineEvents] = useState<TimelineEventItem[]>([]);
  const [milestones, setMilestones] = useState<TicketMilestones | null>(null);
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
  const [liveTickSec, setLiveTickSec] = useState(0);

  // Active transition form modal/drawer
  const [pendingTransition, setPendingTransition] = useState<AvailableTransition | null>(null);
  const [transitionValues, setTransitionValues] = useState<Record<string, string>>({});
  const [transitionError, setTransitionError] = useState<string | null>(null);
  const [transitionBusy, setTransitionBusy] = useState(false);

  const [assigneeId, setAssigneeId] = useState("");
  const [assignGroupId, setAssignGroupId] = useState("");
  const [commentBody, setCommentBody] = useState("");
  const [commentInternal, setCommentInternal] = useState(false);
  const [commentFiles, setCommentFiles] = useState<Array<{ file: File; previewUrl: string | null }>>([]);
  const [commentDragging, setCommentDragging] = useState(false);
  const [commentUploading, setCommentUploading] = useState(false);
  const [lightboxImage, setLightboxImage] = useState<{ url: string; filename: string } | null>(null);
  const commentFileInputRef = useRef<HTMLInputElement | null>(null);

  const [triageCategoryId, setTriageCategoryId] = useState("");
  const [triageImpact, setTriageImpact] = useState<"alto" | "medio" | "bajo">("medio");
  const [triageUrgency, setTriageUrgency] = useState<"critica" | "moderada" | "nula">("moderada");
  const [triageMsg, setTriageMsg] = useState<string | null>(null);

  // Manual SLA configuration on ticket
  const [slaPolicies, setSlaPolicies] = useState<
    Array<{
      id: string;
      name: string;
      calendar_mode: "business_hours" | "24x7";
      warning_threshold_pct: number;
      is_default: boolean;
      is_active: boolean;
      targets_by_priority: Record<
        string,
        { response_minutes: number; resolution_minutes: number }
      >;
    }>
  >([]);
  const [manualSlaPolicyId, setManualSlaPolicyId] = useState("");
  const [manualSlaRespMin, setManualSlaRespMin] = useState<number>(60);
  const [manualSlaResMin, setManualSlaResMin] = useState<number>(480);
  const [manualSlaCalMode, setManualSlaCalMode] = useState<"business_hours" | "24x7">(
    "business_hours"
  );
  const [manualSlaWarnPct, setManualSlaWarnPct] = useState<number>(75);
  const [manualSlaReason, setManualSlaReason] = useState("");
  const [manualSlaBusy, setManualSlaBusy] = useState(false);
  const [manualSlaMsg, setManualSlaMsg] = useState<string | null>(null);
  const [manualSlaErr, setManualSlaErr] = useState<string | null>(null);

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
        setTimelineEvents(detail.timeline ?? []);
        setMilestones(detail.milestones ?? null);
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
        if (initialTicketId) {
          const target = rows.find((r) => r.id === initialTicketId);
          if (target) {
            setSelected(target);
            onTicketFocused?.();
            return;
          }
        }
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
    apiFetch<{ items: SearchableAgent[] }>(
      `/api/v1/rbac/users/search?only_agents=true&catalog_id=${catalogId}&limit=50`,
      token
    )
      .then((res) => {
        const list = res.items || [];
        setUsers(list);
        setAgentResults(list);
      })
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
    apiFetch<
      Array<{
        id: string;
        name: string;
        calendar_mode: "business_hours" | "24x7";
        warning_threshold_pct: number;
        is_default: boolean;
        is_active: boolean;
        targets_by_priority: Record<
          string,
          { response_minutes: number; resolution_minutes: number }
        >;
      }>
    >(`/api/v1/catalogs/${catalogId}/sla-policies`, token)
      .then((rows) => setSlaPolicies((rows || []).filter((p) => p.is_active !== false)))
      .catch(() => null);
  }, [catalogId, token]);

  useEffect(() => {
    if (!catalogId) return;
    const timer = window.setTimeout(() => {
      const params = new URLSearchParams({
        only_agents: "true",
        catalog_id: catalogId,
        limit: "30",
      });
      if (agentQuery.trim()) params.set("q", agentQuery.trim());
      if (assignGroupId) params.set("support_group_id", assignGroupId);
      apiFetch<{ items: SearchableAgent[] }>(`/api/v1/rbac/users/search?${params.toString()}`, token)
        .then((res) => setAgentResults(res.items || []))
        .catch(() => null);
    }, 180);
    return () => window.clearTimeout(timer);
  }, [agentQuery, assignGroupId, catalogId, token]);

  useEffect(() => {
    if (initialTicketId && tickets.length > 0) {
      const found = tickets.find((t) => t.id === initialTicketId);
      if (found) {
        setSelected(found);
        setViewMode("split");
        onTicketFocused?.();
      }
    }
  }, [initialTicketId, tickets]);

  useEffect(() => {
    setLiveTickSec(0);
    if (!selected?.live_kpis?.is_ticking_now) return;
    const id = window.setInterval(() => {
      setLiveTickSec((prev) => prev + 1);
    }, 1000);
    return () => window.clearInterval(id);
  }, [selected?.id, selected?.live_kpis?.computed_at, selected?.live_kpis?.is_ticking_now]);

  const filteredTickets = useMemo(() => {
    const q = listSearch.trim().toLowerCase();
    return tickets.filter((t) => {
      if (statusFilter && t.status_code !== statusFilter) return false;
      if (priorityFilter && t.priority_code !== priorityFilter) return false;
      if (!q) return true;
      return (
        t.ticket_number.toLowerCase().includes(q) ||
        t.title.toLowerCase().includes(q) ||
        (t.assignee_name || "").toLowerCase().includes(q) ||
        (t.support_group_name || "").toLowerCase().includes(q)
      );
    });
  }, [tickets, listSearch, statusFilter, priorityFilter]);

  useEffect(() => {
    if (selected) {
      setManualSlaPolicyId(selected.sla_policy_id ?? selected.sla_status?.policy?.id ?? "");
      setManualSlaRespMin(
        selected.sla_response_target_minutes ??
          selected.sla_status?.response?.target_minutes ??
          60
      );
      setManualSlaResMin(
        selected.sla_status?.resolution?.target_minutes ??
          selected.sla_flag?.target_minutes ??
          480
      );
      setManualSlaCalMode(
        (selected.sla_calendar_mode ??
          selected.sla_status?.policy?.calendar_mode ??
          "business_hours") as "business_hours" | "24x7"
      );
      setManualSlaWarnPct(
        selected.sla_warning_pct ?? selected.sla_status?.policy?.warning_threshold_pct ?? 75
      );
    }
  }, [
    selected?.id,
    selected?.sla_policy_id,
    selected?.sla_response_target_minutes,
    selected?.sla_flag?.target_minutes,
    selected?.sla_calendar_mode,
    selected?.sla_warning_pct,
  ]);

  useEffect(() => {
    if (selected) {
      setTriageCategoryId(selected.category_id ?? "");
      setTriageImpact(selected.impact ?? "medio");
      setTriageUrgency(selected.urgency ?? "moderada");
      setTriageMsg(null);
      setManualSlaReason("");
      setManualSlaMsg(null);
      setManualSlaErr(null);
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

  const addFilesToComment = (rawFiles: FileList | File[]) => {
    const incoming = Array.from(rawFiles);
    if (incoming.length === 0) return;
    const prepared = incoming.map((orig) => {
      let f = orig;
      if (!f.name || f.name === "image.png" || f.name === "blob") {
        const ext = (f.type.split("/")[1] || "png").replace("jpeg", "jpg");
        const stamp = new Date().toISOString().replace(/[-:T.Z]/g, "").slice(0, 14);
        f = new File([orig], `captura_${stamp}_${Math.floor(Math.random() * 1000)}.${ext}`, {
          type: orig.type || "image/png",
        });
      }
      const previewUrl = f.type.startsWith("image/") ? URL.createObjectURL(f) : null;
      return { file: f, previewUrl };
    });
    setCommentFiles((prev) => [...prev, ...prepared]);
  };

  const removeCommentFile = (idx: number) => {
    setCommentFiles((prev) => {
      const target = prev[idx];
      if (target?.previewUrl) URL.revokeObjectURL(target.previewUrl);
      return prev.filter((_, i) => i !== idx);
    });
  };

  const handleCommentPaste = (e: React.ClipboardEvent) => {
    const items = e.clipboardData?.items;
    if (!items) return;
    const pastedFiles: File[] = [];
    for (let i = 0; i < items.length; i++) {
      const it = items[i];
      if (it.kind === "file") {
        const f = it.getAsFile();
        if (f) pastedFiles.push(f);
      }
    }
    if (pastedFiles.length > 0) {
      e.preventDefault();
      addFilesToComment(pastedFiles);
    }
  };

  const handleCommentDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setCommentDragging(false);
    if (e.dataTransfer?.files?.length) {
      addFilesToComment(e.dataTransfer.files);
    }
  };

  const handleAddComment = async () => {
    if (!selected || (!commentBody.trim() && commentFiles.length === 0) || commentUploading) return;
    setCommentUploading(true);
    setTransitionError(null);
    try {
      const created = await apiFetch<{ id: string }>(
        `/api/v1/tickets/${selected.id}/comments`,
        token,
        {
          method: "POST",
          body: JSON.stringify({
            body: commentBody.trim() || "Evidencia adjunta",
            is_internal: commentInternal,
          }),
        }
      );
      if (commentFiles.length > 0) {
        for (const item of commentFiles) {
          const fd = new FormData();
          fd.append("file", item.file);
          fd.append("comment_id", created.id);
          fd.append("is_internal", commentInternal ? "true" : "false");
          const resp = await fetch(`/api/v1/tickets/${selected.id}/attachments`, {
            method: "POST",
            headers: { Authorization: `Bearer ${token}` },
            body: fd,
          });
          if (!resp.ok) {
            const errJson = await resp.json().catch(() => ({}));
            throw new Error(
              errJson.detail || `Error subiendo adjunto '${item.file.name}'`
            );
          }
        }
      }
      commentFiles.forEach((item) => {
        if (item.previewUrl) URL.revokeObjectURL(item.previewUrl);
      });
      setCommentFiles([]);
      setCommentBody("");
      if (commentFileInputRef.current) commentFileInputRef.current.value = "";
      loadTicketDetail(selected.id);
    } catch (e) {
      setTransitionError(e instanceof Error ? e.message : "No se pudo agregar el comentario");
    } finally {
      setCommentUploading(false);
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
      loadTicketDetail(updated.id);
    } catch (e) {
      setTriageMsg(e instanceof Error ? e.message : "Error actualizando triage");
    }
  };

  const handleSelectManualSlaPolicy = (policyId: string) => {
    setManualSlaPolicyId(policyId);
    const pol = slaPolicies.find((p) => p.id === policyId);
    if (!pol || !selected) return;
    setManualSlaCalMode(pol.calendar_mode);
    setManualSlaWarnPct(pol.warning_threshold_pct || 75);
    const target = pol.targets_by_priority?.[selected.priority_code];
    if (target) {
      setManualSlaRespMin(target.response_minutes);
      setManualSlaResMin(target.resolution_minutes);
    }
  };

  const handleManualSlaSave = async () => {
    if (!selected) return;
    setManualSlaBusy(true);
    setManualSlaMsg(null);
    setManualSlaErr(null);
    try {
      const updated = await apiFetch<TicketItem>(`/api/v1/tickets/${selected.id}/sla`, token, {
        method: "PATCH",
        body: JSON.stringify({
          sla_policy_id: manualSlaPolicyId || null,
          sla_response_target_minutes: Math.max(1, Number(manualSlaRespMin) || 60),
          sla_target_minutes: Math.max(1, Number(manualSlaResMin) || 480),
          sla_calendar_mode: manualSlaCalMode,
          sla_warning_pct: Math.min(99, Math.max(10, Number(manualSlaWarnPct) || 75)),
          reason: manualSlaReason.trim() || null,
        }),
      });
      setSelected(updated);
      setTickets((prev) => prev.map((t) => (t.id === updated.id ? updated : t)));
      setManualSlaReason("");
      setManualSlaMsg(
        `SLA actualizado: ${updated.sla_policy_name || "Personalizado"} · Resp ${
          updated.sla_response_target_minutes ?? manualSlaRespMin
        } min / Resol ${updated.sla_flag.target_minutes ?? manualSlaResMin} min.`
      );
      loadTicketDetail(updated.id);
    } catch (e) {
      setManualSlaErr(e instanceof Error ? e.message : "No se pudo actualizar el SLA del ticket");
    } finally {
      setManualSlaBusy(false);
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <h2 className="text-lg font-semibold text-slate-900">Cola de Tickets y Ciclo de Vida</h2>
          <div className="inline-flex rounded-full border border-slate-200 bg-slate-50 p-0.5 text-[11px] font-semibold">
            <button
              type="button"
              onClick={() => setViewMode("split")}
              className={`inline-flex cursor-pointer items-center gap-1 rounded-full px-3 py-1 transition ${
                viewMode === "split" ? "bg-white text-slate-900 shadow-2xs" : "text-slate-500"
              }`}
            >
              <Columns2 className="h-3.5 w-3.5" /> Dividida
            </button>
            <button
              type="button"
              onClick={() => setViewMode("table")}
              className={`inline-flex cursor-pointer items-center gap-1 rounded-full px-3 py-1 transition ${
                viewMode === "table" ? "bg-white text-slate-900 shadow-2xs" : "text-slate-500"
              }`}
            >
              <Table2 className="h-3.5 w-3.5" /> Tabla completa
            </button>
          </div>
          {viewMode === "split" && (
            <button
              type="button"
              onClick={() => setListCollapsed((v) => !v)}
              title={listCollapsed ? "Mostrar lista de tickets" : "Ocultar lista de tickets"}
              className="inline-flex cursor-pointer items-center gap-1 rounded-full border border-slate-200 bg-white px-3 py-1 text-[11px] font-medium text-slate-600 hover:bg-slate-50"
            >
              {listCollapsed ? (
                <>
                  <PanelLeftOpen className="h-3.5 w-3.5" /> Mostrar lista ({filteredTickets.length})
                </>
              ) : (
                <>
                  <PanelLeftClose className="h-3.5 w-3.5" /> Colapsar lista
                </>
              )}
            </button>
          )}
        </div>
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
            className="gradient-primary inline-flex cursor-pointer items-center gap-2 rounded-full px-4 py-2 text-xs font-semibold text-white"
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

      {/* FULL TABLE VIEW */}
      {viewMode === "table" ? (
        <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4">
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex flex-1 items-center gap-2 rounded-xl border border-slate-200 px-3 py-1.5">
              <Search className="h-3.5 w-3.5 text-slate-400" />
              <input
                value={listSearch}
                onChange={(e) => setListSearch(e.target.value)}
                placeholder="Buscar por número, título, cola o agente..."
                className="w-full text-xs outline-none"
              />
            </div>
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
            >
              <option value="">Todos los estados</option>
              {statuses.map((st) => (
                <option key={st.code} value={st.code}>
                  {st.name}
                </option>
              ))}
            </select>
            <select
              value={priorityFilter}
              onChange={(e) => setPriorityFilter(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
            >
              <option value="">Todas las prioridades</option>
              <option value="critica">Crítica</option>
              <option value="alta">Alta</option>
              <option value="media">Media</option>
              <option value="baja">Baja</option>
            </select>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[780px] text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-[11px] font-semibold text-slate-600">
                  <th className="px-3 py-2">Ticket</th>
                  <th className="px-3 py-2">Asunto</th>
                  <th className="px-3 py-2">Estado</th>
                  <th className="px-3 py-2">Prioridad</th>
                  <th className="px-3 py-2">Cola</th>
                  <th className="px-3 py-2">Agente</th>
                  <th className="px-3 py-2 text-right">SLA</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filteredTickets.map((t) => (
                  <tr
                    key={t.id}
                    onClick={() => {
                      setSelected(t);
                      setViewMode("split");
                    }}
                    className="cursor-pointer hover:bg-violet-50/40"
                  >
                    <td className="px-3 py-2.5 font-mono font-semibold text-violet-700">
                      {t.ticket_number}
                    </td>
                    <td className="max-w-[300px] truncate px-3 py-2.5 font-medium text-slate-900">
                      {t.title}
                    </td>
                    <td className="px-3 py-2.5">
                      <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-700">
                        {statusNameMap.get(t.status_code) ?? t.status_code}
                      </span>
                    </td>
                    <td className="px-3 py-2.5">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${
                          PRIORITY_STYLES[t.priority_code] ?? "bg-slate-100 text-slate-700"
                        }`}
                      >
                        {t.priority_code}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 text-slate-600">{t.support_group_name ?? "-"}</td>
                    <td className="px-3 py-2.5 text-slate-700">
                      {t.assignee_name ?? "Sin asignar"}
                    </td>
                    <td className="px-3 py-2.5 text-right">
                      <span
                        className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                          t.sla_flag.is_paused
                            ? "border-amber-300 bg-amber-50 text-amber-800"
                            : FLAG_STYLES[t.sla_flag.flag]
                        }`}
                      >
                        {t.sla_flag.is_paused ? "Pausa" : t.sla_flag.label} ({t.sla_flag.percent}%)
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        /* SPLIT MASTER-DETAIL VIEW (~32% compact collapsible list + ~68% wide detail) */
        <div className="flex flex-col gap-5 lg:flex-row lg:items-start">
          {!listCollapsed && (
            <div className="w-full shrink-0 space-y-2.5 lg:w-[32%] lg:min-w-[300px] lg:max-w-[390px]">
              {/* Compact search + quick filters */}
              <div className="space-y-2 rounded-2xl border border-slate-200 bg-white p-2.5">
                <div className="flex items-center gap-1.5 rounded-xl border border-slate-200 px-2.5 py-1.5">
                  <Search className="h-3.5 w-3.5 text-slate-400" />
                  <input
                    value={listSearch}
                    onChange={(e) => setListSearch(e.target.value)}
                    placeholder="Buscar ticket, título o agente..."
                    className="w-full text-xs outline-none"
                  />
                </div>
                <div className="grid grid-cols-2 gap-1.5">
                  <select
                    value={statusFilter}
                    onChange={(e) => setStatusFilter(e.target.value)}
                    className="rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px]"
                  >
                    <option value="">Estado: todos</option>
                    {statuses.map((st) => (
                      <option key={st.code} value={st.code}>
                        {st.name}
                      </option>
                    ))}
                  </select>
                  <select
                    value={priorityFilter}
                    onChange={(e) => setPriorityFilter(e.target.value)}
                    className="rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px]"
                  >
                    <option value="">Prioridad: todas</option>
                    <option value="critica">Crítica</option>
                    <option value="alta">Alta</option>
                    <option value="media">Media</option>
                    <option value="baja">Baja</option>
                  </select>
                </div>
              </div>

              {/* Compact ticket cards */}
              <div className="max-h-[72vh] space-y-2 overflow-y-auto pr-0.5">
                {filteredTickets.length === 0 ? (
                  <div className="rounded-2xl border border-dashed border-slate-200 bg-white p-6 text-center text-xs text-slate-400">
                    Sin tickets que coincidan con el filtro.
                  </div>
                ) : (
                  filteredTickets.map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => setSelected(t)}
                      className={`w-full cursor-pointer rounded-2xl border p-3 text-left transition ${
                        selected?.id === t.id
                          ? "border-violet-500 bg-violet-50/30 ring-1 ring-violet-200"
                          : "border-slate-200 bg-white hover:border-slate-300"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-1.5">
                        <div className="flex flex-wrap items-center gap-1">
                          <span className="font-mono text-[11px] font-bold text-violet-700">
                            {t.ticket_number}
                          </span>
                          <span
                            className={`rounded-full px-1.5 py-0.5 text-[9px] font-bold uppercase ${
                              PRIORITY_STYLES[t.priority_code] ?? "bg-slate-100 text-slate-700"
                            }`}
                          >
                            {t.priority_code}
                          </span>
                        </div>
                        <span
                          className={`inline-flex items-center gap-0.5 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                            t.sla_flag.is_paused
                              ? "border-amber-300 bg-amber-50 text-amber-800"
                              : FLAG_STYLES[t.sla_flag.flag]
                          }`}
                        >
                          <Flag className="h-2.5 w-2.5" />
                          {t.sla_flag.percent}%
                        </span>
                      </div>
                      <p className="mt-1 line-clamp-2 text-xs font-semibold text-slate-900">
                        {t.title}
                      </p>
                      <div className="mt-1.5 flex flex-wrap items-center justify-between gap-1 text-[10px] text-slate-500">
                        <span className="rounded-full bg-slate-100 px-2 py-0.5 font-medium text-slate-700">
                          {statusNameMap.get(t.status_code) ?? t.status_code}
                        </span>
                        <span className="truncate">
                          {t.assignee_name ?? "Sin asignar"}
                        </span>
                      </div>
                    </button>
                  ))
                )}
              </div>
            </div>
          )}

          {selected && (
            <div className="min-w-0 flex-1 space-y-4 rounded-3xl border border-slate-200 bg-white p-6 shadow-2xs">
              {/* Ticket Header */}
              <div className="border-b border-slate-100 pb-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs font-bold text-violet-700">
                      {selected.ticket_number}
                    </span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${
                        PRIORITY_STYLES[selected.priority_code] ?? "bg-slate-100 text-slate-700"
                      }`}
                    >
                      {selected.priority_code}
                    </span>
                    <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-semibold text-slate-800">
                      {statusNameMap.get(selected.status_code) ?? selected.status_code}
                    </span>
                    {(selected.reopen_count ?? 0) > 0 && (
                      <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-bold text-rose-800">
                        Reabierto ×{selected.reopen_count}
                      </span>
                    )}
                  </div>
                  <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
                    {selected.support_group_name && (
                      <span className="rounded-full bg-indigo-50 px-2.5 py-0.5 font-semibold text-indigo-700">
                        {selected.support_level || "L1"} · {selected.support_group_name}
                      </span>
                    )}
                    <span>
                      Agente:{" "}
                      <strong className="text-slate-800">
                        {selected.assignee_name ?? "Sin asignar"}
                      </strong>
                    </span>
                  </div>
                </div>
                <h3 className="mt-2 text-lg font-bold text-slate-900">{selected.title}</h3>
                <p className="mt-1.5 whitespace-pre-wrap text-xs leading-relaxed text-slate-600">
                  {selected.description}
                </p>

                {/* Compact Dual SLA Bar */}
                {selected.sla_status && (
                  <div className="mt-3 grid gap-2 sm:grid-cols-3">
                    <div className="rounded-xl border border-slate-200 bg-[#FAFAFC] px-3 py-2 text-xs">
                      <p className="text-[10px] font-semibold uppercase text-slate-400">
                        Política SLA
                      </p>
                      <p className="truncate font-semibold text-slate-800">
                        {selected.sla_status.policy.name}
                      </p>
                      <p className="text-[10px] text-slate-500">
                        {selected.sla_status.policy.calendar_mode === "24x7"
                          ? "Reloj 24×7"
                          : "Horario laboral"}
                      </p>
                    </div>
                    <div className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs">
                      <p className="text-[10px] font-semibold uppercase text-slate-400">
                        SLA Respuesta
                      </p>
                      <p className="font-bold text-slate-900">
                        {selected.sla_status.response.label} ({selected.sla_status.response.percent}%)
                      </p>
                      <p className="text-[10px] text-slate-500">
                        Meta: {selected.sla_status.response.target_minutes} min
                      </p>
                    </div>
                    <div className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs">
                      <p className="text-[10px] font-semibold uppercase text-slate-400">
                        SLA Resolución
                      </p>
                      <p className="font-bold text-slate-900">
                        {selected.sla_status.resolution.label} (
                        {selected.sla_status.resolution.percent}%)
                      </p>
                      <p className="text-[10px] text-slate-500">
                        Meta: {selected.sla_status.resolution.target_minutes} min
                      </p>
                    </div>
                  </div>
                )}

                {/* Live Per-Ticket KPI Bar (Simplified & Always Visible) */}
                {selected.live_kpis && (() => {
                  const lk = selected.live_kpis;
                  const add = lk.is_ticking_now ? liveTickSec : 0;
                  const assignSec =
                    lk.time_to_assign_seconds + (lk.active_metric === "time_to_assign" ? add : 0);
                  const activeSec =
                    lk.active_handling_seconds + (lk.active_metric === "active_handling" ? add : 0);
                  const waitUserSec =
                    lk.wait_user_seconds + (lk.active_metric === "wait_user" ? add : 0);
                  const waitVendorSec =
                    lk.wait_vendor_seconds + (lk.active_metric === "wait_vendor" ? add : 0);
                  const daySec = Math.max(1, (lk.daily_work_hours || 7.5) * 3600);
                  const slaSec = Math.max(0, (lk.sla_target_minutes || 0) * 60);
                  const loadSec = Math.max(0, slaSec - assignSec);
                  const utilPct = ((activeSec / daySec) * 100).toFixed(1);
                  const loadHours = (loadSec / 3600).toFixed(2);
                  const loadPct = ((loadSec / daySec) * 100).toFixed(1);
                  const effPct =
                    activeSec > 0 ? ((loadSec / activeSec) * 100).toFixed(1) : null;

                  const clockLabel =
                    lk.clock_behavior === "stopped" || lk.clock_behavior === "excluded"
                      ? "■ Reloj detenido"
                      : lk.clock_behavior === "paused"
                        ? lk.active_metric === "wait_vendor"
                          ? "⏸ Pausa SLA · Espera Proveedor"
                          : "⏸ Pausa SLA · Espera Usuario"
                        : !lk.within_working_hours
                          ? "◷ Fuera de horario laboral"
                          : lk.active_metric === "time_to_assign"
                            ? "● Midiendo: Tiempo de Asignación"
                            : lk.active_metric === "active_handling"
                              ? "● Midiendo: Tiempo de Trabajo Activo"
                              : "● Reloj activo";

                  const clockBadgeClass =
                    lk.clock_behavior === "paused"
                      ? "bg-amber-100 text-amber-900"
                      : lk.is_ticking_now && lk.active_metric === "active_handling"
                        ? "bg-emerald-100 text-emerald-800"
                        : lk.is_ticking_now && lk.active_metric === "time_to_assign"
                          ? "bg-sky-100 text-sky-800"
                          : "bg-slate-100 text-slate-600";

                  return (
                    <div className="mt-3 rounded-2xl border border-violet-100 bg-violet-50/40 p-3">
                      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5 text-[11px] font-bold text-slate-800">
                          <Clock className="h-3.5 w-3.5 text-violet-600" />
                          <span>KPIs en Vivo del Ticket</span>
                          <span className="font-normal text-slate-500">
                            (Base {lk.daily_work_hours} h/día)
                          </span>
                        </div>
                        <span
                          className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[10px] font-bold ${clockBadgeClass}`}
                        >
                          {clockLabel}
                        </span>
                      </div>

                      <div className="grid gap-2 sm:grid-cols-5">
                        <div className="rounded-xl border border-white/80 bg-white px-2.5 py-1.5">
                          <p className="text-[10px] font-semibold uppercase text-slate-400">
                            T. Asignación
                          </p>
                          <p className="font-mono text-xs font-bold text-slate-900">
                            {formatDurationHms(assignSec)}
                          </p>
                        </div>
                        <div className="rounded-xl border border-white/80 bg-white px-2.5 py-1.5">
                          <p className="text-[10px] font-semibold uppercase text-slate-400">
                            T. Trabajo
                          </p>
                          <p className="font-mono text-xs font-bold text-emerald-700">
                            {formatDurationHms(activeSec)}
                          </p>
                        </div>
                        <div className="rounded-xl border border-white/80 bg-white px-2.5 py-1.5">
                          <p className="text-[10px] font-semibold uppercase text-slate-400">
                            Utilización
                          </p>
                          <p className="font-mono text-xs font-bold text-blue-700">
                            {utilPct}%
                          </p>
                        </div>
                        <div className="rounded-xl border border-white/80 bg-white px-2.5 py-1.5">
                          <p className="text-[10px] font-semibold uppercase text-slate-400">
                            Carga Neta
                          </p>
                          <p className="font-mono text-xs font-bold text-violet-700">
                            {loadPct}%{" "}
                            <span className="font-normal text-[10px] text-slate-500">
                              ({loadHours}h)
                            </span>
                          </p>
                        </div>
                        <div className="rounded-xl border border-white/80 bg-white px-2.5 py-1.5">
                          <p className="text-[10px] font-semibold uppercase text-slate-400">
                            Efectividad
                          </p>
                          <p className="font-mono text-xs font-bold text-slate-900">
                            {effPct !== null ? `${effPct}%` : "—"}
                          </p>
                        </div>
                      </div>

                      {(waitUserSec > 0 || waitVendorSec > 0) && (
                        <div className="mt-2 flex flex-wrap gap-3 text-[10px] text-amber-800">
                          {waitUserSec > 0 && (
                            <span>
                              Espera Usuario: <strong className="font-mono">{formatDurationHms(waitUserSec)}</strong>
                            </span>
                          )}
                          {waitVendorSec > 0 && (
                            <span>
                              Espera Proveedor: <strong className="font-mono">{formatDurationHms(waitVendorSec)}</strong>
                            </span>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })()}

                {selected.sla_flag.is_paused && (
                  <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                    <span className="inline-flex items-center gap-1.5 font-semibold">
                      <PauseCircle className="h-3.5 w-3.5 text-amber-600" />
                      Reloj de SLA en Pausa Real
                    </span>
                    {selected.hold_reason && <span> · Motivo: {selected.hold_reason}</span>}
                  </div>
                )}
              </div>

              {/* 5 Clean Internal Detail Tabs */}
              <div className="flex flex-wrap gap-1.5 border-b border-slate-100 pb-3">
                {[
                  {
                    id: "conversation" as const,
                    label: `Conversación y Notas (${comments.length})`,
                    icon: MessageSquare,
                  },
                  { id: "details" as const, label: "Detalles y Triage", icon: SlidersHorizontal },
                  { id: "tasks" as const, label: "Tareas y Worklog", icon: ListChecks },
                  {
                    id: "cmdb" as const,
                    label: `CMDB y Vínculos (${linkedAssets.length})`,
                    icon: Database,
                  },
                  {
                    id: "history" as const,
                    label: `Historial (${timelineEvents.length || transitionHistory.length + escalationHistory.length})`,
                    icon: History,
                  },
                ].map((tab) => {
                  const Icon = tab.icon;
                  const active = detailTab === tab.id;
                  return (
                    <button
                      key={tab.id}
                      type="button"
                      onClick={() => setDetailTab(tab.id)}
                      className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-semibold transition ${
                        active
                          ? "gradient-primary text-white shadow-2xs"
                          : "border border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100"
                      }`}
                    >
                      <Icon className="h-3.5 w-3.5" />
                      {tab.label}
                    </button>
                  );
                })}
              </div>

              {/* TAB 2: DETALLES Y TRIAGE */}
              {detailTab === "details" && (
                <div className="space-y-4">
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
                          <strong>Último motivo de reapertura:</strong>{" "}
                          {selected.last_reopen_reason}
                        </p>
                      )}
                    </div>
                  )}

                  {/* Lifecycle timing */}
                  <div className="space-y-1.5 rounded-2xl bg-slate-50 p-3.5 text-xs text-slate-600">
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
                Asignación:{" "}
                <strong className="font-mono">
                  {formatDurationHms(
                    selected.live_kpis?.time_to_assign_seconds ?? selected.time_to_assign_seconds
                  )}
                </strong>{" "}
                · Trabajo Activo:{" "}
                <strong className="font-mono">
                  {formatDurationHms(
                    selected.live_kpis?.active_handling_seconds ?? selected.active_handling_seconds
                  )}
                </strong>
              </p>
              <p>
                Espera Usuario:{" "}
                <strong className="font-mono">
                  {formatDurationHms(
                    selected.live_kpis?.wait_user_seconds ?? selected.wait_user_seconds
                  )}
                </strong>{" "}
                · Proveedor:{" "}
                <strong className="font-mono">
                  {formatDurationHms(
                    selected.live_kpis?.wait_vendor_seconds ?? selected.wait_vendor_seconds
                  )}
                </strong>{" "}
                · Pausa SLA:{" "}
                <strong className="font-mono">
                  {formatDurationHms(selected.sla_paused_total_seconds ?? 0)}
                </strong>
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

                  {/* Searchable Agent Picker (only authorized agents/supervisors, queue members first) */}
                  <div className="relative">
                    <div className="flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-2.5 py-1.5">
                      <Search className="h-3.5 w-3.5 text-slate-400" />
                      <input
                        value={
                          agentPickerOpen
                            ? agentQuery
                            : agentResults.find((u) => u.id === assigneeId)?.display_name ||
                              users.find((u) => u.id === assigneeId)?.display_name ||
                              ""
                        }
                        onFocus={() => setAgentPickerOpen(true)}
                        onChange={(e) => {
                          setAgentQuery(e.target.value);
                          setAgentPickerOpen(true);
                        }}
                        placeholder="Buscar agente / supervisor..."
                        className="w-full text-xs outline-none"
                      />
                      {assigneeId && (
                        <button
                          type="button"
                          onClick={() => {
                            setAssigneeId("");
                            setAgentQuery("");
                          }}
                          className="cursor-pointer text-[10px] text-slate-400 hover:text-rose-600"
                        >
                          ×
                        </button>
                      )}
                    </div>
                    {agentPickerOpen && (
                      <div className="absolute z-30 mt-1 max-h-48 w-full overflow-y-auto rounded-xl border border-slate-200 bg-white p-1 shadow-lg">
                        <button
                          type="button"
                          onClick={() => {
                            setAssigneeId("");
                            setAgentQuery("");
                            setAgentPickerOpen(false);
                          }}
                          className="w-full cursor-pointer rounded-lg px-2.5 py-1.5 text-left text-[11px] text-slate-500 hover:bg-slate-50"
                        >
                          Sin ingeniero asignado
                        </button>
                        {agentResults.length === 0 ? (
                          <p className="px-2.5 py-2 text-[11px] text-slate-400">
                            Sin agentes autorizados encontrados.
                          </p>
                        ) : (
                          agentResults.map((u) => (
                            <button
                              key={u.id}
                              type="button"
                              onClick={() => {
                                setAssigneeId(u.id);
                                setAgentQuery("");
                                setAgentPickerOpen(false);
                              }}
                              className={`flex w-full cursor-pointer items-center justify-between rounded-lg px-2.5 py-1.5 text-left text-[11px] hover:bg-violet-50 ${
                                assigneeId === u.id ? "bg-violet-50 font-semibold text-violet-900" : ""
                              }`}
                            >
                              <span className="truncate">
                                {u.display_name}
                                <span className="ml-1 text-[10px] text-slate-400">({u.upn})</span>
                              </span>
                              {u.in_selected_group && (
                                <span className="ml-1.5 shrink-0 rounded-full bg-indigo-100 px-1.5 py-0.5 text-[9px] font-bold text-indigo-800">
                                  En cola
                                </span>
                              )}
                            </button>
                          ))
                        )}
                      </div>
                    )}
                  </div>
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

            {/* Requester AD Profile Card (Bloque 2) */}
            {selected.requester_info && (
              <div className="rounded-2xl border border-slate-200 bg-[#FAFAFC] p-3.5 text-xs">
                <div className="mb-2 flex items-center justify-between">
                  <p className="font-semibold text-slate-900">
                    Datos del Solicitante (Directorio AD)
                  </p>
                  {selected.requester_info.is_vip && (
                    <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-bold text-amber-800">
                      Usuario VIP
                    </span>
                  )}
                </div>
                <div className="grid gap-x-4 gap-y-1.5 text-[11px] sm:grid-cols-2 lg:grid-cols-3">
                  <div>
                    <span className="text-slate-400">Nombre: </span>
                    <strong className="text-slate-800">{selected.requester_info.display_name}</strong>
                  </div>
                  <div>
                    <span className="text-slate-400">Correo: </span>
                    <span className="text-slate-700">{selected.requester_info.email || "—"}</span>
                  </div>
                  <div>
                    <span className="text-slate-400">Departamento: </span>
                    <span className="text-slate-700">{selected.requester_info.department || "—"}</span>
                  </div>
                  <div>
                    <span className="text-slate-400">Oficina: </span>
                    <span className="text-slate-700">{selected.requester_info.location || "—"}</span>
                  </div>
                  <div>
                    <span className="text-slate-400">Teléfono IP: </span>
                    <span className="text-slate-700">{selected.requester_info.ip_phone || "—"}</span>
                  </div>
                  <div>
                    <span className="text-slate-400">Manager: </span>
                    <span className="text-slate-700">{selected.requester_info.manager_name || "—"}</span>
                  </div>
                  <div>
                    <span className="text-slate-400">Equipo / PC: </span>
                    <span className="font-mono text-slate-700">
                      {selected.requester_info.device_name || selected.device_name || "—"}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-400">Dirección IP: </span>
                    <span className="font-mono text-slate-700">
                      {selected.requester_info.device_ip || selected.client_ip || "—"}
                    </span>
                  </div>
                </div>
              </div>
            )}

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

            {/* Manual SLA Configuration per Ticket */}
            <div className="space-y-2.5 rounded-2xl border border-violet-200 bg-violet-50/30 p-3.5 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="font-semibold text-violet-950">
                  Configuración Manual de SLA del Ticket
                </p>
                <span className="rounded-full bg-white px-2.5 py-0.5 text-[10px] font-semibold text-violet-800 border border-violet-200">
                  Actual: {selected.sla_policy_name || selected.sla_status?.policy?.name || "Por Prioridad"} (
                  {manualSlaCalMode === "24x7" ? "24×7" : "Horario laboral"})
                </span>
              </div>
              <div className="grid gap-2 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-[10px] font-semibold uppercase text-slate-500">
                    Política SLA
                  </label>
                  <select
                    value={manualSlaPolicyId}
                    onChange={(e) => handleSelectManualSlaPolicy(e.target.value)}
                    className="w-full rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
                  >
                    <option value="">Mantener / Personalizado</option>
                    {slaPolicies.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name} ({p.calendar_mode === "24x7" ? "24×7" : "Laboral"})
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-[10px] font-semibold uppercase text-slate-500">
                    Calendario SLA
                  </label>
                  <select
                    value={manualSlaCalMode}
                    onChange={(e) =>
                      setManualSlaCalMode(e.target.value as "business_hours" | "24x7")
                    }
                    className="w-full rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
                  >
                    <option value="business_hours">Horario laboral (7.5 h/día)</option>
                    <option value="24x7">24×7 continuo</option>
                  </select>
                </div>
              </div>
              <div className="grid gap-2 sm:grid-cols-3">
                <div>
                  <label className="mb-1 block text-[10px] font-semibold uppercase text-slate-500">
                    SLA Respuesta (min) · {(manualSlaRespMin / 60).toFixed(1)} h
                  </label>
                  <input
                    type="number"
                    min={1}
                    value={manualSlaRespMin}
                    onChange={(e) => setManualSlaRespMin(Math.max(1, Number(e.target.value) || 1))}
                    className="w-full rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[10px] font-semibold uppercase text-slate-500">
                    SLA Resolución (min) · {(manualSlaResMin / 60).toFixed(1)} h
                  </label>
                  <input
                    type="number"
                    min={1}
                    value={manualSlaResMin}
                    onChange={(e) => setManualSlaResMin(Math.max(1, Number(e.target.value) || 1))}
                    className="w-full rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[10px] font-semibold uppercase text-slate-500">
                    Alerta naranja (%)
                  </label>
                  <input
                    type="number"
                    min={10}
                    max={99}
                    value={manualSlaWarnPct}
                    onChange={(e) =>
                      setManualSlaWarnPct(Math.min(99, Math.max(10, Number(e.target.value) || 75)))
                    }
                    className="w-full rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
                  />
                </div>
              </div>
              <input
                value={manualSlaReason}
                onChange={(e) => setManualSlaReason(e.target.value)}
                placeholder="Motivo del ajuste manual de SLA (opcional, queda en el historial)"
                className="w-full rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
              />
              <button
                type="button"
                disabled={manualSlaBusy}
                onClick={handleManualSlaSave}
                className="w-full cursor-pointer rounded-full bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
              >
                {manualSlaBusy ? "Guardando SLA..." : "Aplicar SLA al Ticket"}
              </button>
              {manualSlaMsg && (
                <p className="text-[11px] font-medium text-emerald-700">{manualSlaMsg}</p>
              )}
              {manualSlaErr && (
                <p className="text-[11px] font-medium text-red-600">{manualSlaErr}</p>
              )}
            </div>
                </div>
              )}

              {/* TAB 5: HISTORIAL */}
              {detailTab === "history" && (
                <div className="space-y-4">
                  {/* Key Lifecycle Milestones to corroborate KPI timers */}
                  {milestones && (
                    <div className="rounded-2xl border border-violet-200 bg-violet-50/40 p-3.5 text-xs">
                      <div className="mb-2 flex items-center gap-1.5 font-semibold text-violet-950">
                        <Clock className="h-3.5 w-3.5 text-violet-600" />
                        <span>Hitos Clave del Ticket (Hora Panamá · Corroboración de KPIs)</span>
                      </div>
                      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                        {[
                          { label: "1. Creado", val: milestones.created_at },
                          { label: "2. Asignado / Atendido", val: milestones.assigned_at },
                          { label: "3. Inicio de Trabajo (En Progreso)", val: milestones.work_started_at },
                          { label: "4. Primera Respuesta", val: milestones.first_response_at },
                          { label: "5. Resuelto", val: milestones.resolved_at },
                          { label: "6. Cerrado", val: milestones.closed_at },
                        ].map((m) => (
                          <div
                            key={m.label}
                            className="rounded-xl border border-white/80 bg-white px-3 py-2"
                          >
                            <p className="text-[10px] font-semibold uppercase text-slate-400">
                              {m.label}
                            </p>
                            <p className="mt-0.5 font-mono text-[11px] font-bold text-slate-800">
                              {m.val
                                ? new Date(m.val).toLocaleString("es-PA", {
                                    timeZone: "America/Panama",
                                    day: "2-digit",
                                    month: "2-digit",
                                    year: "numeric",
                                    hour: "2-digit",
                                    minute: "2-digit",
                                    second: "2-digit",
                                  })
                                : "Pendiente"}
                            </p>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Full Chronological Event Log (Creation, Assignment, Work Start, Triage, Comments, Attachments, Transitions) */}
                  <div className="space-y-2 rounded-2xl border border-slate-200 p-3.5 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5 font-semibold text-slate-900">
                        <History className="h-3.5 w-3.5 text-violet-600" />
                        <span>Bitácora Cronológica Completa ({timelineEvents.length})</span>
                      </div>
                      <span className="text-[10px] text-slate-400">
                        Incluye tiempo laboral acumulado por etapa
                      </span>
                    </div>
                    {timelineEvents.length === 0 ? (
                      <p className="py-4 text-center text-[11px] text-slate-400">
                        Sin eventos registrados todavía.
                      </p>
                    ) : (
                      <div className="max-h-96 space-y-2 overflow-y-auto pr-1">
                        {timelineEvents.map((ev) => {
                          const badgeColor =
                            ev.event_type === "ticket.created"
                              ? "bg-sky-100 text-sky-800"
                              : ev.event_type.includes("assign")
                                ? "bg-indigo-100 text-indigo-800"
                                : ev.event_type === "ticket.status_changed"
                                  ? "bg-emerald-100 text-emerald-800"
                                  : ev.event_type === "ticket.escalated"
                                    ? "bg-rose-100 text-rose-800"
                                    : ev.event_type === "ticket.triaged"
                                      ? "bg-amber-100 text-amber-800"
                                      : "bg-slate-100 text-slate-700";
                          return (
                            <div
                              key={ev.id}
                              className="rounded-xl border border-slate-100 bg-slate-50/80 p-2.5 text-[11px]"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-1.5">
                                <span
                                  className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${badgeColor}`}
                                >
                                  {ev.event_label || ev.event_type}
                                </span>
                                <span className="font-mono text-[10px] font-semibold text-slate-500">
                                  {new Date(ev.occurred_at).toLocaleString("es-PA", {
                                    timeZone: "America/Panama",
                                    day: "2-digit",
                                    month: "2-digit",
                                    year: "numeric",
                                    hour: "2-digit",
                                    minute: "2-digit",
                                    second: "2-digit",
                                  })}
                                </span>
                              </div>
                              {ev.detail && (
                                <p className="mt-1 font-medium text-slate-800">{ev.detail}</p>
                              )}
                              <div className="mt-1 flex flex-wrap items-center justify-between gap-2 text-[10px] text-slate-500">
                                <span>
                                  Por <strong>{ev.actor_name || "Sistema"}</strong>
                                </span>
                                {(ev.elapsed_working_seconds > 0 ||
                                  ev.elapsed_calendar_seconds > 0) && (
                                  <span className="rounded-full bg-white px-2 py-0.5 font-mono text-[10px] font-semibold text-violet-800">
                                    +{formatDurationHms(ev.elapsed_working_seconds)} laboral ·{" "}
                                    {formatDurationHms(ev.elapsed_calendar_seconds)} calendario
                                  </span>
                                )}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}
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
                </div>
              )}

              {/* TAB 4: CMDB Y VÍNCULOS */}
              {detailTab === "cmdb" && (
                <div className="space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-slate-200 bg-slate-50/60 p-3.5 text-xs">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Database className="h-3.5 w-3.5 text-indigo-600" />
                      <span className="font-semibold text-slate-700">CIs CMDB vinculados:</span>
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
                  <TicketProductivityPanel
                    catalogId={catalogId}
                    ticketId={selected.id}
                    token={token}
                    allTickets={tickets}
                    users={users}
                    initialSubTab="links"
                    onSelectTicket={(tid) => {
                      const found = tickets.find((t) => t.id === tid);
                      if (found) setSelected(found);
                      loadTicketDetail(tid);
                    }}
                    onTicketMutated={() => {
                      loadTickets();
                      loadTicketDetail(selected.id);
                    }}
                  />
                </div>
              )}

              {/* TAB 3: TAREAS Y WORKLOG */}
              {detailTab === "tasks" && (
                <TicketProductivityPanel
                  catalogId={catalogId}
                  ticketId={selected.id}
                  token={token}
                  allTickets={tickets}
                  users={users}
                  initialSubTab="tasks"
                  onTicketMutated={() => {
                    loadTickets();
                    loadTicketDetail(selected.id);
                  }}
                />
              )}

              {/* TAB 1: CONVERSACIÓN Y NOTAS */}
              {detailTab === "conversation" && (
                <div className="space-y-4">
                  {/* Comentarios Públicos vs Notas Internas Privadas (Phase 5) */}
                  <div className="space-y-2.5 rounded-2xl border border-slate-200 p-4 text-xs">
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
                <div className="max-h-96 space-y-2.5 overflow-y-auto pr-1">
                  {comments.map((c) => (
                    <div
                      key={c.id}
                      className={`rounded-xl px-3 py-2.5 text-[11px] ${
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
                      {c.attachments && c.attachments.length > 0 && (
                        <div className="mt-2 flex flex-wrap gap-2">
                          {c.attachments.map((att) =>
                            att.mime_type.startsWith("image/") ? (
                              <button
                                key={att.id}
                                type="button"
                                onClick={() =>
                                  setLightboxImage({
                                    url: att.download_url,
                                    filename: att.filename,
                                  })
                                }
                                className="group relative cursor-pointer overflow-hidden rounded-lg border border-slate-200 bg-white shadow-2xs transition hover:ring-2 hover:ring-violet-400"
                                title={`Ampliar ${att.filename}`}
                              >
                                <img
                                  src={att.download_url}
                                  alt={att.filename}
                                  className="h-20 w-28 object-cover"
                                />
                                <span className="block max-w-[112px] truncate px-1.5 py-0.5 text-[9px] text-slate-500">
                                  {att.filename}
                                </span>
                              </button>
                            ) : (
                              <a
                                key={att.id}
                                href={att.download_url}
                                target="_blank"
                                rel="noreferrer"
                                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[10px] font-medium text-indigo-700 hover:bg-indigo-50"
                              >
                                <Paperclip className="h-3 w-3" />
                                <span className="max-w-[160px] truncate">{att.filename}</span>
                              </a>
                            )
                          )}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}

              {/* Composer with Clipboard Paste (Ctrl+V), Drag & Drop, and File Picker */}
              <div
                onDragOver={(e) => {
                  e.preventDefault();
                  setCommentDragging(true);
                }}
                onDragLeave={() => setCommentDragging(false)}
                onDrop={handleCommentDrop}
                onPaste={handleCommentPaste}
                className={`space-y-2 rounded-xl border p-2 transition ${
                  commentDragging
                    ? "border-2 border-dashed border-violet-500 bg-violet-50/60"
                    : commentInternal
                    ? "border-amber-300 bg-amber-50/40"
                    : "border-slate-200 bg-white"
                }`}
              >
                <textarea
                  rows={2}
                  placeholder={
                    commentInternal
                      ? "Escribe una nota interna privada... (Puedes pegar capturas con Ctrl+V o arrastrar imágenes aquí)"
                      : "Escribe una respuesta pública... (Puedes pegar capturas con Ctrl+V o arrastrar imágenes aquí)"
                  }
                  value={commentBody}
                  onChange={(e) => setCommentBody(e.target.value)}
                  className="w-full resize-y bg-transparent px-1.5 py-1 text-xs focus:outline-none"
                />

                {commentFiles.length > 0 && (
                  <div className="flex flex-wrap gap-2 border-t border-slate-100 pt-2">
                    {commentFiles.map((item, idx) => (
                      <div
                        key={`${item.file.name}-${idx}`}
                        className="relative flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white p-1 pr-6 shadow-2xs"
                      >
                        {item.previewUrl ? (
                          <img
                            src={item.previewUrl}
                            alt={item.file.name}
                            className="h-12 w-16 rounded object-cover"
                          />
                        ) : (
                          <div className="flex h-12 w-12 items-center justify-center rounded bg-slate-100 text-slate-500">
                            <Paperclip className="h-4 w-4" />
                          </div>
                        )}
                        <div className="max-w-[120px] text-[10px]">
                          <p className="truncate font-semibold text-slate-800">{item.file.name}</p>
                          <p className="text-slate-400">
                            {(item.file.size / 1024).toFixed(0)} KB
                          </p>
                        </div>
                        <button
                          type="button"
                          onClick={() => removeCommentFile(idx)}
                          className="absolute right-1 top-1 cursor-pointer rounded-full bg-slate-100 p-0.5 text-slate-500 hover:bg-red-100 hover:text-red-600"
                          title="Quitar archivo"
                        >
                          <X className="h-3 w-3" />
                        </button>
                      </div>
                    ))}
                  </div>
                )}

                <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-1.5">
                  <div className="flex flex-wrap items-center gap-3">
                    <label className="flex cursor-pointer items-center gap-1.5 text-[11px] font-medium text-slate-700">
                      <input
                        type="checkbox"
                        checked={commentInternal}
                        onChange={(e) => setCommentInternal(e.target.checked)}
                      />
                      <Lock className="h-3 w-3 text-amber-600" />
                      Nota interna privada (solo agentes)
                    </label>
                    <label className="inline-flex cursor-pointer items-center gap-1 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-100">
                      <ImageIcon className="h-3.5 w-3.5 text-violet-600" />
                      <span>Adjuntar imagen / archivo</span>
                      <input
                        ref={commentFileInputRef}
                        type="file"
                        multiple
                        accept="image/*,.pdf,.docx,.xlsx,.csv,.txt"
                        className="hidden"
                        onChange={(e) => {
                          if (e.target.files?.length) addFilesToComment(e.target.files);
                          e.target.value = "";
                        }}
                      />
                    </label>
                    <span className="hidden text-[10px] text-slate-400 sm:inline">
                      Tip: pega capturas directo con Ctrl+V o arrastra aquí
                    </span>
                  </div>
                  <button
                    type="button"
                    disabled={commentUploading || (!commentBody.trim() && commentFiles.length === 0)}
                    onClick={handleAddComment}
                    className={`cursor-pointer rounded-full px-3.5 py-1 text-[11px] font-semibold disabled:opacity-50 ${
                      commentInternal
                        ? "bg-amber-600 text-white hover:bg-amber-700"
                        : "bg-slate-900 text-white hover:bg-slate-800"
                    }`}
                  >
                    {commentUploading
                      ? "Subiendo..."
                      : commentInternal
                      ? `Guardar nota interna${commentFiles.length ? ` (${commentFiles.length})` : ""}`
                      : `Enviar respuesta pública${commentFiles.length ? ` (${commentFiles.length})` : ""}`}
                  </button>
                </div>
              </div>

              {/* Lightbox Modal for full-size image inspection */}
              {lightboxImage && (
                <div
                  onClick={() => setLightboxImage(null)}
                  className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/80 p-4 backdrop-blur-xs"
                >
                  <div
                    onClick={(e) => e.stopPropagation()}
                    className="max-h-[90vh] max-w-4xl space-y-2 rounded-2xl bg-white p-3 shadow-2xl"
                  >
                    <div className="flex items-center justify-between gap-4 border-b border-slate-100 pb-2">
                      <span className="truncate text-xs font-semibold text-slate-800">
                        {lightboxImage.filename}
                      </span>
                      <div className="flex items-center gap-2">
                        <a
                          href={lightboxImage.url}
                          download={lightboxImage.filename}
                          className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-3 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-200"
                        >
                          <Download className="h-3 w-3" /> Descargar
                        </a>
                        <button
                          type="button"
                          onClick={() => setLightboxImage(null)}
                          className="cursor-pointer rounded-full p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                        >
                          <X className="h-4 w-4" />
                        </button>
                      </div>
                    </div>
                    <img
                      src={lightboxImage.url}
                      alt={lightboxImage.filename}
                      className="max-h-[76vh] w-auto rounded-lg object-contain"
                    />
                  </div>
                </div>
              )}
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
          )}
        </div>
      )}
    </div>
  );
}
