import { useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowUpDown,
  BarChart3,
  BookOpen,
  CalendarClock,
  CheckCircle2,
  Clock,
  Download,
  Gauge,
  GitBranch,
  Info,
  Layers,
  Mail,
  Play,
  Server,
  SlidersHorizontal,
  Star,
  Trash2,
  TrendingUp,
  Users,
  Wrench,
} from "lucide-react";
import { CustomReportBuilder } from "./CustomReportBuilder";

interface AnalyticsData {
  summary: {
    total_tickets: number;
    open_backlog: number;
    overdue_backlog: number;
    resolved_tickets: number;
    sla_compliance_pct: number;
    response_sla_compliance_pct: number;
    avg_time_to_assign_minutes: number;
    avg_active_handling_minutes: number;
    avg_resolution_minutes: number;
    avg_first_response_minutes: number;
    avg_wait_user_minutes: number;
    avg_wait_vendor_minutes: number;
    first_contact_resolution_pct: number;
    reopen_rate_pct: number;
    total_reopens: number;
    escalation_count: number;
    escalation_rate_pct: number;
    daily_work_hours: number;
    working_days: number;
    available_hours_per_agent: number;
    total_work_time_hours: number;
    total_workload_hours: number;
    avg_utilization_pct: number;
    avg_workload_pct: number;
    effectiveness_pct: number;
    total_worklog_minutes: number;
    csat_avg: number | null;
    csat_satisfaction_pct: number | null;
  };
  formulas: {
    daily_work_hours: number;
    working_days: number;
    work_time: string;
    utilization: string;
    workload: string;
    effectiveness: string;
  };
  csat: {
    scale_max: number;
    responses_count: number;
    avg_score: number | null;
    satisfaction_pct: number | null;
    distribution: Record<string, number>;
  };
  sla_flags_breakdown: {
    green: number;
    yellow: number;
    orange: number;
    red: number;
  };
  backlog_aging: {
    lt_24h: number;
    d1_3: number;
    d4_7: number;
    gt_7d: number;
  };
  by_type: {
    incidente: number;
    solicitud: number;
  };
  by_priority: Array<{
    priority_code: string;
    total_tickets: number;
    open_tickets: number;
    resolved_tickets: number;
    sla_compliance_pct: number;
  }>;
  by_category: Array<{
    category_id: string | null;
    category_name: string;
    total_tickets: number;
    open_tickets: number;
    resolved_tickets: number;
    sla_compliance_pct: number;
    avg_resolution_minutes: number;
  }>;
  by_group: Array<{
    group_id: string | null;
    group_name: string;
    support_level: string;
    total_tickets: number;
    open_workload: number;
    resolved: number;
    work_time_hours: number;
    workload_hours: number;
    workload_pct: number;
    utilization_pct: number;
    effectiveness_pct: number;
    sla_compliance_pct: number;
  }>;
  by_technician: Array<{
    technician_id: string;
    display_name: string;
    assigned_total: number;
    open_workload: number;
    closed_or_resolved: number;
    active_hours: number;
    work_time_hours: number;
    workload_hours: number;
    workload_pct: number;
    utilization_pct: number;
    effectiveness_pct: number;
    avg_time_to_assign_minutes: number;
    worklog_minutes: number;
    csat_avg: number | null;
    sla_compliance_pct: number;
    response_sla_compliance_pct: number;
  }>;
  escalations: {
    total: number;
    by_level: Record<string, number>;
    by_type: Record<string, number>;
  };
  daily_series: Array<{
    date: string;
    created: number;
    resolved: number;
    work_time_hours: number;
    workload_hours: number;
    utilization_pct: number;
    workload_pct: number;
    effectiveness_pct: number;
  }>;
  itsm_modules: {
    problems: {
      total: number;
      active: number;
      known_errors: number;
      resolved: number;
      closed: number;
      linked_incidents: number;
    };
    changes: {
      total: number;
      by_type: { estandar: number; normal: number; emergencia: number };
      success_rate_pct: number | null;
      evaluated_pir_count: number;
      emergency_rate_pct: number;
      cab_rejected_count: number;
    };
    kb: {
      published_articles: number;
      total_views: number;
      total_helpful: number;
      helpful_rate_pct: number | null;
      top_articles: Array<{
        id: string;
        article_number: string;
        title: string;
        visibility: string;
        view_count: number;
        helpful_count: number;
      }>;
    };
    cmdb: {
      total_assets: number;
      total_licenses: number;
      expiring_licenses_30d: number;
      expired_licenses: number;
      top_incident_assets: Array<{
        id: string;
        asset_tag: string;
        name: string;
        criticality: string;
        ticket_count: number;
      }>;
    };
  };
}

interface ScheduledReportItem {
  id: string;
  name: string;
  frequency: "daily" | "weekly" | "monthly";
  export_format: "pdf" | "xlsx";
  recipients: string[];
  is_active: boolean;
  last_sent_at: string | null;
}

interface FilterOption {
  id: string;
  name: string;
}

type DashboardTab = "operacion" | "equipos" | "modulos" | "medida" | "programados";
type TechSortKey =
  | "display_name"
  | "assigned_total"
  | "open_workload"
  | "closed_or_resolved"
  | "work_time_hours"
  | "workload_pct"
  | "utilization_pct"
  | "effectiveness_pct"
  | "sla_compliance_pct";

function isoDay(d: Date): string {
  const yyyy = d.getFullYear();
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  return `${yyyy}-${mm}-${dd}`;
}

const PRIORITY_LABELS: Record<string, string> = {
  critica: "Crítica",
  alta: "Alta",
  media: "Media",
  baja: "Baja",
};

const FREQ_LABELS: Record<string, string> = {
  daily: "Diario",
  weekly: "Semanal",
  monthly: "Mensual",
};

export function AnalyticsDashboard({
  catalogId,
  token,
}: {
  catalogId: string;
  token?: string;
}) {
  const [data, setData] = useState<AnalyticsData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<DashboardTab>("operacion");
  const [showFormulas, setShowFormulas] = useState(false);

  // Filters
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [groupId, setGroupId] = useState("");
  const [assigneeId, setAssigneeId] = useState("");
  const [categoryId, setCategoryId] = useState("");
  const [ticketType, setTicketType] = useState("");

  // Dropdown options
  const [groups, setGroups] = useState<FilterOption[]>([]);
  const [agents, setAgents] = useState<FilterOption[]>([]);
  const [categories, setCategories] = useState<FilterOption[]>([]);

  // Technician table sort
  const [techSortKey, setTechSortKey] = useState<TechSortKey>("assigned_total");
  const [techSortAsc, setTechSortAsc] = useState(false);

  // Export state
  const [exporting, setExporting] = useState<"xlsx" | "pdf" | null>(null);

  // Scheduled reports state
  const [scheduledReports, setScheduledReports] = useState<ScheduledReportItem[]>([]);
  const [repName, setRepName] = useState("Reporte Ejecutivo de KPIs");
  const [repFreq, setRepFreq] = useState<"daily" | "weekly" | "monthly">("weekly");
  const [repFormat, setRepFormat] = useState<"pdf" | "xlsx">("pdf");
  const [repRecipients, setRepRecipients] = useState("");
  const [schedMsg, setSchedMsg] = useState<string | null>(null);

  const authHeaders: Record<string, string> = token
    ? { Authorization: `Bearer ${token}` }
    : {};

  const buildQuery = () => {
    const params = new URLSearchParams();
    if (dateFrom) params.set("date_from", dateFrom);
    if (dateTo) params.set("date_to", dateTo);
    if (groupId) params.set("support_group_id", groupId);
    if (assigneeId) params.set("assignee_id", assigneeId);
    if (categoryId) params.set("category_id", categoryId);
    if (ticketType) params.set("ticket_type", ticketType);
    const q = params.toString();
    return q ? `?${q}` : "";
  };

  // Load filter options
  useEffect(() => {
    if (!catalogId) return;
    fetch(`/api/v1/catalogs/${catalogId}/groups`, { headers: authHeaders })
      .then((r) => (r.ok ? r.json() : []))
      .then((rows: Array<{ id: string; name: string }>) =>
        setGroups(rows.map((g) => ({ id: g.id, name: g.name })))
      )
      .catch(() => setGroups([]));

    fetch("/api/v1/rbac/users", { headers: authHeaders })
      .then((r) => (r.ok ? r.json() : []))
      .then((rows: Array<{ id: string; display_name: string }>) =>
        setAgents(rows.map((u) => ({ id: u.id, name: u.display_name })))
      )
      .catch(() => setAgents([]));

    fetch(`/api/v1/catalogs/${catalogId}/categories`, { headers: authHeaders })
      .then((r) => (r.ok ? r.json() : []))
      .then((rows: Array<{ id: string; name: string }>) =>
        setCategories(rows.map((c) => ({ id: c.id, name: c.name })))
      )
      .catch(() => setCategories([]));
  }, [catalogId, token]);

  // Load analytics data
  useEffect(() => {
    if (!catalogId) return;
    setLoading(true);
    setError(null);
    fetch(`/api/v1/catalogs/${catalogId}/analytics${buildQuery()}`, {
      headers: authHeaders,
    })
      .then(async (r) => {
        if (!r.ok) {
          const text = await r.text();
          throw new Error(text || "Error al cargar analítica");
        }
        return r.json();
      })
      .then((payload: AnalyticsData) => setData(payload))
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false));
  }, [catalogId, dateFrom, dateTo, groupId, assigneeId, categoryId, ticketType, token]);

  const loadScheduledReports = () => {
    if (!catalogId) return;
    fetch(`/api/v1/catalogs/${catalogId}/scheduled-reports`, { headers: authHeaders })
      .then((r) => (r.ok ? r.json() : []))
      .then(setScheduledReports)
      .catch(() => setScheduledReports([]));
  };

  useEffect(() => {
    loadScheduledReports();
  }, [catalogId, token]);

  const applyDatePreset = (preset: "today" | "7d" | "30d" | "month" | "all") => {
    const now = new Date();
    if (preset === "all") {
      setDateFrom("");
      setDateTo("");
      return;
    }
    if (preset === "today") {
      const today = isoDay(now);
      setDateFrom(today);
      setDateTo(today);
      return;
    }
    if (preset === "7d") {
      const from = new Date(now);
      from.setDate(now.getDate() - 6);
      setDateFrom(isoDay(from));
      setDateTo(isoDay(now));
      return;
    }
    if (preset === "30d") {
      const from = new Date(now);
      from.setDate(now.getDate() - 29);
      setDateFrom(isoDay(from));
      setDateTo(isoDay(now));
      return;
    }
    const firstOfMonth = new Date(now.getFullYear(), now.getMonth(), 1);
    setDateFrom(isoDay(firstOfMonth));
    setDateTo(isoDay(now));
  };

  const downloadExport = async (format: "xlsx" | "pdf") => {
    setExporting(format);
    try {
      const res = await fetch(
        `/api/v1/catalogs/${catalogId}/analytics/export.${format}${buildQuery()}`,
        { headers: authHeaders }
      );
      if (!res.ok) throw new Error("No se pudo generar el archivo de exportación");
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = format === "xlsx" ? "reporte_kpis.xlsx" : "reporte_kpis.pdf";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error exportando reporte");
    } finally {
      setExporting(null);
    }
  };

  const scheduleReport = async () => {
    const list = repRecipients
      .split(/[,;\s]+/)
      .map((e) => e.trim())
      .filter(Boolean);
    if (!repName.trim() || list.length === 0) return;
    setSchedMsg(null);
    const res = await fetch(`/api/v1/catalogs/${catalogId}/scheduled-reports`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...authHeaders,
      },
      body: JSON.stringify({
        name: repName.trim(),
        frequency: repFreq,
        export_format: repFormat,
        recipients: list,
      }),
    });
    if (res.ok) {
      setRepRecipients("");
      setSchedMsg("Reporte programado guardado correctamente.");
      loadScheduledReports();
    }
  };

  const toggleReportActive = async (rep: ScheduledReportItem) => {
    const res = await fetch(`/api/v1/catalogs/${catalogId}/scheduled-reports/${rep.id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json", ...authHeaders },
      body: JSON.stringify({ is_active: !rep.is_active }),
    });
    if (res.ok) loadScheduledReports();
  };

  const runReportNow = async (rep: ScheduledReportItem) => {
    const res = await fetch(`/api/v1/catalogs/${catalogId}/scheduled-reports/${rep.id}/run`, {
      method: "POST",
      headers: authHeaders,
    });
    if (res.ok) {
      setSchedMsg(`Reporte "${rep.name}" puesto en cola de envío por correo.`);
      loadScheduledReports();
    }
  };

  const deleteReport = async (rep: ScheduledReportItem) => {
    const res = await fetch(`/api/v1/catalogs/${catalogId}/scheduled-reports/${rep.id}`, {
      method: "DELETE",
      headers: authHeaders,
    });
    if (res.ok) loadScheduledReports();
  };

  const sortedTechnicians = useMemo(() => {
    if (!data) return [];
    const list = [...data.by_technician];
    list.sort((a, b) => {
      const av = a[techSortKey];
      const bv = b[techSortKey];
      if (typeof av === "string" && typeof bv === "string") {
        return techSortAsc ? av.localeCompare(bv) : bv.localeCompare(av);
      }
      return techSortAsc ? Number(av) - Number(bv) : Number(bv) - Number(av);
    });
    return list;
  }, [data, techSortKey, techSortAsc]);

  const toggleSort = (key: TechSortKey) => {
    if (techSortKey === key) {
      setTechSortAsc((v) => !v);
    } else {
      setTechSortKey(key);
      setTechSortAsc(false);
    }
  };

  if (loading && !data) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
        Cargando analítica ejecutiva...
      </div>
    );
  }

  if (error && !data) {
    return (
      <div className="rounded-2xl border border-red-200 bg-red-50 p-6 text-sm text-red-700">
        {error}
      </div>
    );
  }

  if (!data) return null;
  const s = data.summary;
  const f = data.formulas;
  const flagMax = Math.max(1, ...Object.values(data.sla_flags_breakdown));
  const agingMax = Math.max(1, ...Object.values(data.backlog_aging));
  const dailyMax = Math.max(
    1,
    ...data.daily_series.map((d) => Math.max(d.created, d.resolved))
  );

  return (
    <div className="space-y-5">
      {/* Global Filter & Export Bar */}
      <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <BarChart3 className="h-5 w-5 text-violet-600" />
            <h2 className="text-base font-bold text-slate-900">
              Dashboard Ejecutivo de KPIs y Reportes
            </h2>
            <span className="rounded-full bg-violet-50 px-2.5 py-0.5 text-[11px] font-semibold text-violet-700">
              Base: {s.daily_work_hours} h/día × {s.working_days} día(s) = {s.available_hours_per_agent} h
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setShowFormulas((v) => !v)}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-violet-200 bg-violet-50 px-3.5 py-1.5 text-xs font-semibold text-violet-700 hover:bg-violet-100"
            >
              <Info className="h-3.5 w-3.5" />
              {showFormulas ? "Ocultar fórmulas" : "Ver fórmulas KPI"}
            </button>
            <button
              type="button"
              disabled={exporting !== null}
              onClick={() => downloadExport("xlsx")}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-slate-200 bg-white px-4 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              <Download className="h-3.5 w-3.5" />
              {exporting === "xlsx" ? "Generando..." : "Exportar Excel"}
            </button>
            <button
              type="button"
              disabled={exporting !== null}
              onClick={() => downloadExport("pdf")}
              className="gradient-primary inline-flex cursor-pointer items-center gap-1.5 rounded-full px-4 py-1.5 text-xs font-semibold text-white disabled:opacity-50"
            >
              <Download className="h-3.5 w-3.5" />
              {exporting === "pdf" ? "Generando..." : "Exportar PDF"}
            </button>
          </div>
        </div>

        {/* Presets & Filters */}
        <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3 text-xs">
          <div className="flex items-center gap-1">
            {[
              { id: "today" as const, label: "Hoy" },
              { id: "7d" as const, label: "7 días" },
              { id: "30d" as const, label: "30 días" },
              { id: "month" as const, label: "Este mes" },
              { id: "all" as const, label: "Todo" },
            ].map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => applyDatePreset(p.id)}
                className="cursor-pointer rounded-lg border border-slate-200 px-2.5 py-1 font-medium text-slate-600 hover:border-violet-300 hover:bg-violet-50 hover:text-violet-700"
              >
                {p.label}
              </button>
            ))}
          </div>

          <input
            type="date"
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
            className="rounded-xl border border-slate-200 px-2.5 py-1.5"
            aria-label="Fecha desde"
          />
          <span className="text-slate-400">a</span>
          <input
            type="date"
            value={dateTo}
            onChange={(e) => setDateTo(e.target.value)}
            className="rounded-xl border border-slate-200 px-2.5 py-1.5"
            aria-label="Fecha hasta"
          />

          <select
            value={groupId}
            onChange={(e) => setGroupId(e.target.value)}
            className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5"
          >
            <option value="">Todas las colas</option>
            {groups.map((g) => (
              <option key={g.id} value={g.id}>
                {g.name}
              </option>
            ))}
          </select>

          <select
            value={assigneeId}
            onChange={(e) => setAssigneeId(e.target.value)}
            className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5"
          >
            <option value="">Todos los agentes</option>
            {agents.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name}
              </option>
            ))}
          </select>

          <select
            value={categoryId}
            onChange={(e) => setCategoryId(e.target.value)}
            className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5"
          >
            <option value="">Todas las categorías</option>
            {categories.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>

          <select
            value={ticketType}
            onChange={(e) => setTicketType(e.target.value)}
            className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5"
          >
            <option value="">INC + SOL</option>
            <option value="incidente">Solo Incidentes (INC)</option>
            <option value="solicitud">Solo Solicitudes (SOL)</option>
          </select>
        </div>

        {showFormulas && (
          <div className="rounded-xl border border-violet-200 bg-violet-50/70 p-3 text-xs text-slate-700">
            <p className="mb-1.5 font-semibold text-violet-900">
              Fórmulas Operativas Aplicadas (editable la jornada base en Administración → Horario Laboral):
            </p>
            <ul className="grid gap-1 sm:grid-cols-2">
              <li>• <strong>Tiempo de Trabajo:</strong> {f.work_time}</li>
              <li>• <strong>Utilización (%):</strong> {f.utilization}</li>
              <li>• <strong>Carga de Trabajo (%):</strong> {f.workload}</li>
              <li>• <strong>Efectividad / Productividad (%):</strong> {f.effectiveness}</li>
            </ul>
          </div>
        )}

        {error && (
          <div className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
            {error}
          </div>
        )}
      </div>

      {/* Section Tabs */}
      <div className="flex flex-wrap gap-2">
        {[
          { id: "operacion" as const, label: "Operación y SLA", icon: Activity },
          { id: "equipos" as const, label: "Equipos y Agentes", icon: Users },
          { id: "modulos" as const, label: "Problemas, Cambios, KB y CMDB", icon: Layers },
          { id: "medida" as const, label: "Reportes a Medida", icon: SlidersHorizontal },
          {
            id: "programados" as const,
            label: `Reportes Programados (${scheduledReports.length})`,
            icon: CalendarClock,
          },
        ].map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full px-4 py-2 text-xs font-semibold transition ${
                active
                  ? "gradient-primary text-white shadow-sm"
                  : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {tab.label}
            </button>
          );
        })}
      </div>

      {/* TAB: REPORTES A MEDIDA (Bloque 2) */}
      {activeTab === "medida" && (
        <CustomReportBuilder
          catalogId={catalogId}
          token={token}
          onScheduledCreated={loadScheduledReports}
        />
      )}

      {/* TAB 1: OPERACIÓN Y SLA */}
      {activeTab === "operacion" && (
        <div className="space-y-5">
          {/* Primary Hero KPI Cards (User's Core Formulas + Dual SLA + CSAT) */}
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div
              className="rounded-2xl border border-violet-200 bg-gradient-to-br from-violet-50 to-white p-5"
              title={f.workload}
            >
              <div className="flex items-center justify-between">
                <p className="text-xs font-semibold text-violet-700">Carga de Trabajo</p>
                <Gauge className="h-4 w-4 text-violet-600" />
              </div>
              <p className="mt-2 text-2xl font-bold text-slate-900">{s.avg_workload_pct}%</p>
              <p className="mt-1 text-[11px] text-slate-500">
                {s.total_workload_hours} h netas SLA − asignación · base {s.available_hours_per_agent} h
              </p>
            </div>

            <div
              className="rounded-2xl border border-blue-200 bg-gradient-to-br from-blue-50 to-white p-5"
              title={f.utilization}
            >
              <div className="flex items-center justify-between">
                <p className="text-xs font-semibold text-blue-700">Utilización</p>
                <Clock className="h-4 w-4 text-blue-600" />
              </div>
              <p className="mt-2 text-2xl font-bold text-slate-900">{s.avg_utilization_pct}%</p>
              <p className="mt-1 text-[11px] text-slate-500">
                Tiempo trabajo: {s.total_work_time_hours} h (active_handling)
              </p>
            </div>

            <div
              className="rounded-2xl border border-emerald-200 bg-gradient-to-br from-emerald-50 to-white p-5"
              title={f.effectiveness}
            >
              <div className="flex items-center justify-between">
                <p className="text-xs font-semibold text-emerald-700">Efectividad / Productividad</p>
                <TrendingUp className="h-4 w-4 text-emerald-600" />
              </div>
              <p className="mt-2 text-2xl font-bold text-slate-900">{s.effectiveness_pct}%</p>
              <p className="mt-1 text-[11px] text-slate-500">
                Carga de trabajo ÷ tiempo activo × 100
              </p>
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-5">
              <div className="flex items-center justify-between">
                <p className="text-xs font-semibold text-slate-600">Cumplimiento SLA Dual</p>
                <CheckCircle2 className="h-4 w-4 text-emerald-600" />
              </div>
              <p className="mt-2 text-2xl font-bold text-slate-900">{s.sla_compliance_pct}%</p>
              <p className="mt-1 text-[11px] text-slate-500">
                Resolución · Respuesta 1ª atención: <strong>{s.response_sla_compliance_pct}%</strong>
              </p>
            </div>
          </div>

          {/* Secondary Operational Strip */}
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-6">
            {[
              {
                label: "Total Tickets",
                value: `${s.total_tickets}`,
                sub: `INC ${data.by_type.incidente} · SOL ${data.by_type.solicitud}`,
              },
              {
                label: "Backlog Abierto",
                value: `${s.open_backlog}`,
                sub: `${s.overdue_backlog} vencido(s)`,
              },
              {
                label: "T. Asignación / Trabajo",
                value: `${s.avg_time_to_assign_minutes}m / ${s.avg_active_handling_minutes}m`,
                sub: `Resol. efectiva: ${s.avg_resolution_minutes} min`,
              },
              {
                label: "Sin Reapertura (FCR)",
                value: `${s.first_contact_resolution_pct}%`,
                sub: `Reaperturas: ${s.total_reopens} (${s.reopen_rate_pct}%)`,
              },
              {
                label: "Escalamientos",
                value: `${s.escalation_count}`,
                sub: `Tasa: ${s.escalation_rate_pct}%`,
              },
              {
                label: "Satisfacción CSAT",
                value:
                  data.csat.avg_score !== null
                    ? `${data.csat.avg_score}/${data.csat.scale_max}`
                    : "N/D",
                sub:
                  data.csat.responses_count > 0
                    ? `${data.csat.satisfaction_pct ?? 0}% (${data.csat.responses_count} enc.)`
                    : "Sin encuestas",
              },
            ].map((item) => (
              <div
                key={item.label}
                className="rounded-2xl border border-slate-200 bg-white p-4"
              >
                <p className="text-[11px] font-medium text-slate-500">{item.label}</p>
                <p className="mt-1 text-lg font-bold text-slate-900">{item.value}</p>
                <p className="mt-0.5 text-[11px] text-slate-400">{item.sub}</p>
              </div>
            ))}
          </div>

          {/* Trend Chart + SLA Semáforo & Aging */}
          <div className="grid gap-5 lg:grid-cols-2">
            {/* Daily Trend: Created vs Resolved */}
            <div className="rounded-2xl border border-slate-200 bg-white p-5">
              <div className="mb-3 flex items-center justify-between">
                <p className="text-sm font-semibold text-slate-900">
                  Tendencia Diaria: Creados vs. Resueltos
                </p>
                <span className="text-[11px] text-slate-500">
                  Pausas prom: Usuario {s.avg_wait_user_minutes}m · Prov {s.avg_wait_vendor_minutes}m
                </span>
              </div>
              {data.daily_series.length === 0 ? (
                <p className="py-6 text-center text-xs text-slate-400">
                  Sin tickets en el periodo seleccionado.
                </p>
              ) : (
                <div className="space-y-2.5 max-h-64 overflow-y-auto pr-1">
                  {data.daily_series.map((d) => (
                    <div key={d.date} className="space-y-1 text-xs">
                      <div className="flex items-center justify-between text-[11px]">
                        <span className="font-mono font-medium text-slate-700">{d.date}</span>
                        <span className="text-slate-500">
                          Creados <strong>{d.created}</strong> · Resueltos{" "}
                          <strong>{d.resolved}</strong> · Carga {d.workload_pct}% · Util{" "}
                          {d.utilization_pct}% · Efect {d.effectiveness_pct}%
                        </span>
                      </div>
                      <div className="flex gap-1.5">
                        <div className="h-2 flex-1 overflow-hidden rounded-full bg-slate-100">
                          <div
                            className="h-full rounded-full bg-violet-500"
                            style={{ width: `${Math.round((d.created / dailyMax) * 100)}%` }}
                          />
                        </div>
                        <div className="h-2 flex-1 overflow-hidden rounded-full bg-slate-100">
                          <div
                            className="h-full rounded-full bg-emerald-500"
                            style={{ width: `${Math.round((d.resolved / dailyMax) * 100)}%` }}
                          />
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* SLA Semáforo + Backlog Aging */}
            <div className="space-y-5">
              <div className="rounded-2xl border border-slate-200 bg-white p-5">
                <p className="mb-3 text-sm font-semibold text-slate-900">
                  Semáforo SLA (Tickets activos y resueltos)
                </p>
                <div className="space-y-2.5">
                  {[
                    { key: "green", label: "Verde (<50%)", color: "bg-emerald-500" },
                    { key: "yellow", label: "Amarillo (50-74%)", color: "bg-amber-400" },
                    { key: "orange", label: "Naranja (75-99%)", color: "bg-orange-500" },
                    { key: "red", label: "Rojo (Vencido)", color: "bg-red-500" },
                  ].map((b) => {
                    const val =
                      data.sla_flags_breakdown[b.key as keyof typeof data.sla_flags_breakdown];
                    const widthPct = Math.round((val / flagMax) * 100);
                    return (
                      <div key={b.key} className="flex items-center gap-3 text-xs">
                        <span className="w-32 font-medium text-slate-600">{b.label}</span>
                        <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-slate-100">
                          <div
                            className={`h-full rounded-full ${b.color}`}
                            style={{ width: `${widthPct}%` }}
                          />
                        </div>
                        <span className="w-8 text-right font-semibold text-slate-900">{val}</span>
                      </div>
                    );
                  })}
                </div>
              </div>

              <div className="rounded-2xl border border-slate-200 bg-white p-5">
                <p className="mb-3 text-sm font-semibold text-slate-900">
                  Antigüedad del Backlog Abierto (Aging)
                </p>
                <div className="space-y-2">
                  {[
                    { key: "lt_24h", label: "Menos de 24 h", color: "bg-sky-500" },
                    { key: "d1_3", label: "1 a 3 días", color: "bg-amber-400" },
                    { key: "d4_7", label: "4 a 7 días", color: "bg-orange-500" },
                    { key: "gt_7d", label: "Más de 7 días", color: "bg-rose-600" },
                  ].map((row) => {
                    const val =
                      data.backlog_aging[row.key as keyof typeof data.backlog_aging];
                    return (
                      <div key={row.key} className="flex items-center gap-3 text-xs">
                        <span className="w-32 font-medium text-slate-600">{row.label}</span>
                        <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-slate-100">
                          <div
                            className={`h-full rounded-full ${row.color}`}
                            style={{ width: `${Math.round((val / agingMax) * 100)}%` }}
                          />
                        </div>
                        <span className="w-8 text-right font-semibold text-slate-900">{val}</span>
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          </div>

          {/* Categories + Priority + CSAT */}
          <div className="grid gap-5 lg:grid-cols-3">
            {/* Top Categories */}
            <div className="rounded-2xl border border-slate-200 bg-white p-5">
              <p className="mb-3 text-sm font-semibold text-slate-900">Top Categorías</p>
              {data.by_category.length === 0 ? (
                <p className="text-xs text-slate-400">Sin datos por categoría.</p>
              ) : (
                <div className="space-y-2.5">
                  {data.by_category.slice(0, 7).map((c) => {
                    const maxCat = Math.max(1, data.by_category[0]?.total_tickets ?? 1);
                    return (
                      <div key={c.category_name} className="space-y-1 text-xs">
                        <div className="flex items-center justify-between">
                          <span className="truncate font-medium text-slate-700">
                            {c.category_name}
                          </span>
                          <span className="text-[11px] text-slate-500">
                            {c.total_tickets} ({c.sla_compliance_pct}% SLA)
                          </span>
                        </div>
                        <div className="h-2 overflow-hidden rounded-full bg-slate-100">
                          <div
                            className="h-full rounded-full bg-violet-500"
                            style={{ width: `${Math.round((c.total_tickets / maxCat) * 100)}%` }}
                          />
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            {/* By Priority */}
            <div className="rounded-2xl border border-slate-200 bg-white p-5">
              <p className="mb-3 text-sm font-semibold text-slate-900">Por Prioridad</p>
              {data.by_priority.length === 0 ? (
                <p className="text-xs text-slate-400">Sin datos por prioridad.</p>
              ) : (
                <div className="space-y-2">
                  {data.by_priority.map((p) => (
                    <div
                      key={p.priority_code}
                      className="flex items-center justify-between rounded-xl border border-slate-100 bg-slate-50 px-3 py-2 text-xs"
                    >
                      <span className="font-semibold text-slate-800">
                        {PRIORITY_LABELS[p.priority_code] || p.priority_code}
                      </span>
                      <span className="text-slate-600">
                        Total <strong>{p.total_tickets}</strong> · Abiertos {p.open_tickets} · SLA{" "}
                        <strong>{p.sla_compliance_pct}%</strong>
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* CSAT Distribution */}
            <div className="rounded-2xl border border-slate-200 bg-white p-5">
              <div className="mb-3 flex items-center justify-between">
                <span className="inline-flex items-center gap-1.5 text-sm font-semibold text-slate-900">
                  <Star className="h-4 w-4 text-amber-500" />
                  CSAT (1–{data.csat.scale_max})
                </span>
                <span className="text-[11px] text-slate-500">
                  Worklog: {s.total_worklog_minutes} min
                </span>
              </div>
              {data.csat.responses_count === 0 ? (
                <p className="text-xs text-slate-400">
                  Aún no se han recibido encuestas en este periodo.
                </p>
              ) : (
                <div className="space-y-2">
                  {Object.entries(data.csat.distribution).map(([scoreKey, count]) => {
                    const maxC = Math.max(1, ...Object.values(data.csat.distribution));
                    return (
                      <div key={scoreKey} className="flex items-center gap-2 text-xs">
                        <span className="w-12 font-medium text-slate-600">{scoreKey} ★</span>
                        <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-slate-100">
                          <div
                            className="h-full rounded-full bg-amber-400"
                            style={{ width: `${Math.round((count / maxC) * 100)}%` }}
                          />
                        </div>
                        <span className="w-7 text-right font-semibold text-slate-900">{count}</span>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* TAB 2: EQUIPOS Y AGENTES */}
      {activeTab === "equipos" && (
        <div className="space-y-5">
          {/* Technician Performance Table */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-semibold text-slate-900">
                  Desempeño por Agente (Carga, Utilización, Efectividad y SLA)
                </h3>
                <p className="text-[11px] text-slate-500">
                  Base del periodo: {s.available_hours_per_agent} h ({s.working_days} día(s) ×{" "}
                  {s.daily_work_hours} h/día). Haz clic en las columnas para ordenar.
                </p>
              </div>
            </div>

            {sortedTechnicians.length === 0 ? (
              <p className="py-6 text-center text-xs text-slate-400">
                No hay tickets asignados a técnicos en este periodo.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[920px] text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 bg-slate-50 text-[11px] font-semibold text-slate-600">
                      {[
                        { key: "display_name" as const, label: "Agente" },
                        { key: "assigned_total" as const, label: "Asig." },
                        { key: "open_workload" as const, label: "Abiertos" },
                        { key: "closed_or_resolved" as const, label: "Resueltos" },
                        { key: "work_time_hours" as const, label: "T. Trabajo (h)" },
                        { key: "workload_pct" as const, label: "Carga (%)" },
                        { key: "utilization_pct" as const, label: "Utilización (%)" },
                        { key: "effectiveness_pct" as const, label: "Efectividad (%)" },
                        { key: "sla_compliance_pct" as const, label: "SLA Resol (%)" },
                      ].map((col) => (
                        <th key={col.key} className="px-3 py-2.5">
                          <button
                            type="button"
                            onClick={() => toggleSort(col.key)}
                            className="inline-flex cursor-pointer items-center gap-1 hover:text-violet-700"
                          >
                            {col.label}
                            <ArrowUpDown className="h-3 w-3 opacity-60" />
                          </button>
                        </th>
                      ))}
                      <th className="px-3 py-2.5">SLA Resp</th>
                      <th className="px-3 py-2.5">Worklog</th>
                      <th className="px-3 py-2.5">CSAT</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {sortedTechnicians.map((t) => (
                      <tr key={t.technician_id} className="hover:bg-slate-50/70">
                        <td className="px-3 py-2.5 font-semibold text-slate-900">
                          {t.display_name}
                        </td>
                        <td className="px-3 py-2.5">{t.assigned_total}</td>
                        <td className="px-3 py-2.5">{t.open_workload}</td>
                        <td className="px-3 py-2.5">{t.closed_or_resolved}</td>
                        <td className="px-3 py-2.5 font-mono">
                          {t.work_time_hours} h
                          <span className="block text-[10px] text-slate-400">
                            Carga: {t.workload_hours} h
                          </span>
                        </td>
                        <td className="px-3 py-2.5">
                          <span
                            className={`rounded-full px-2 py-0.5 font-semibold ${
                              t.workload_pct > 100
                                ? "bg-rose-100 text-rose-700"
                                : "bg-violet-100 text-violet-700"
                            }`}
                          >
                            {t.workload_pct}%
                          </span>
                        </td>
                        <td className="px-3 py-2.5">
                          <span
                            className={`rounded-full px-2 py-0.5 font-semibold ${
                              t.utilization_pct > 100
                                ? "bg-amber-100 text-amber-800"
                                : "bg-blue-100 text-blue-700"
                            }`}
                          >
                            {t.utilization_pct}%
                          </span>
                        </td>
                        <td className="px-3 py-2.5">
                          <span
                            className={`rounded-full px-2 py-0.5 font-semibold ${
                              t.effectiveness_pct >= 100
                                ? "bg-emerald-100 text-emerald-700"
                                : "bg-slate-100 text-slate-700"
                            }`}
                          >
                            {t.effectiveness_pct}%
                          </span>
                        </td>
                        <td className="px-3 py-2.5 font-semibold text-slate-800">
                          {t.sla_compliance_pct}%
                        </td>
                        <td className="px-3 py-2.5 text-slate-600">
                          {t.response_sla_compliance_pct}%
                        </td>
                        <td className="px-3 py-2.5 text-slate-600">{t.worklog_minutes} m</td>
                        <td className="px-3 py-2.5 text-slate-600">
                          {t.csat_avg !== null ? `${t.csat_avg} ★` : "-"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Support Groups / Queues Table */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5">
            <h3 className="mb-3 text-sm font-semibold text-slate-900">
              Rendimiento por Cola / Grupo de Soporte
            </h3>
            {data.by_group.length === 0 ? (
              <p className="text-xs text-slate-400">Sin datos por grupo en este periodo.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[700px] text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 bg-slate-50 text-[11px] font-semibold text-slate-600">
                      <th className="px-3 py-2">Cola / Grupo</th>
                      <th className="px-3 py-2">Nivel</th>
                      <th className="px-3 py-2">Total</th>
                      <th className="px-3 py-2">Abiertos</th>
                      <th className="px-3 py-2">Resueltos</th>
                      <th className="px-3 py-2">T. Trabajo (h)</th>
                      <th className="px-3 py-2">Carga (%)</th>
                      <th className="px-3 py-2">Utilización (%)</th>
                      <th className="px-3 py-2">Efectividad (%)</th>
                      <th className="px-3 py-2">SLA (%)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {data.by_group.map((g) => (
                      <tr key={g.group_id || "none"} className="hover:bg-slate-50/70">
                        <td className="px-3 py-2 font-semibold text-slate-900">{g.group_name}</td>
                        <td className="px-3 py-2">{g.support_level}</td>
                        <td className="px-3 py-2">{g.total_tickets}</td>
                        <td className="px-3 py-2">{g.open_workload}</td>
                        <td className="px-3 py-2">{g.resolved}</td>
                        <td className="px-3 py-2 font-mono">{g.work_time_hours} h</td>
                        <td className="px-3 py-2 font-semibold text-violet-700">
                          {g.workload_pct}%
                        </td>
                        <td className="px-3 py-2 font-semibold text-blue-700">
                          {g.utilization_pct}%
                        </td>
                        <td className="px-3 py-2 font-semibold text-emerald-700">
                          {g.effectiveness_pct}%
                        </td>
                        <td className="px-3 py-2 font-semibold text-slate-800">
                          {g.sla_compliance_pct}%
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 3: PROBLEMAS, CAMBIOS, KB Y CMDB */}
      {activeTab === "modulos" && (
        <div className="grid gap-5 lg:grid-cols-2">
          {/* Problems */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5">
            <div className="mb-3 flex items-center gap-2">
              <Wrench className="h-4 w-4 text-violet-600" />
              <h3 className="text-sm font-semibold text-slate-900">Gestión de Problemas (PRB / KE)</h3>
            </div>
            <div className="grid grid-cols-3 gap-3 text-center">
              <div className="rounded-xl bg-slate-50 p-3">
                <p className="text-[11px] text-slate-500">Activos</p>
                <p className="text-xl font-bold text-slate-900">{data.itsm_modules.problems.active}</p>
              </div>
              <div className="rounded-xl bg-amber-50 p-3">
                <p className="text-[11px] text-amber-700">Errores Conocidos</p>
                <p className="text-xl font-bold text-amber-900">
                  {data.itsm_modules.problems.known_errors}
                </p>
              </div>
              <div className="rounded-xl bg-emerald-50 p-3">
                <p className="text-[11px] text-emerald-700">Incidentes Vinc.</p>
                <p className="text-xl font-bold text-emerald-900">
                  {data.itsm_modules.problems.linked_incidents}
                </p>
              </div>
            </div>
            <p className="mt-3 text-xs text-slate-500">
              Total registrados: <strong>{data.itsm_modules.problems.total}</strong> · Resueltos:{" "}
              {data.itsm_modules.problems.resolved} · Cerrados: {data.itsm_modules.problems.closed}
            </p>
          </div>

          {/* Changes */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5">
            <div className="mb-3 flex items-center gap-2">
              <GitBranch className="h-4 w-4 text-blue-600" />
              <h3 className="text-sm font-semibold text-slate-900">Gestión de Cambios (CHG / CAB)</h3>
            </div>
            <div className="grid grid-cols-3 gap-3 text-center">
              <div className="rounded-xl bg-emerald-50 p-3">
                <p className="text-[11px] text-emerald-700">Tasa de Éxito PIR</p>
                <p className="text-xl font-bold text-emerald-900">
                  {data.itsm_modules.changes.success_rate_pct !== null
                    ? `${data.itsm_modules.changes.success_rate_pct}%`
                    : "N/D"}
                </p>
              </div>
              <div className="rounded-xl bg-orange-50 p-3">
                <p className="text-[11px] text-orange-700">% Emergencia</p>
                <p className="text-xl font-bold text-orange-900">
                  {data.itsm_modules.changes.emergency_rate_pct}%
                </p>
              </div>
              <div className="rounded-xl bg-rose-50 p-3">
                <p className="text-[11px] text-rose-700">Rechazados CAB</p>
                <p className="text-xl font-bold text-rose-900">
                  {data.itsm_modules.changes.cab_rejected_count}
                </p>
              </div>
            </div>
            <p className="mt-3 text-xs text-slate-500">
              Total: <strong>{data.itsm_modules.changes.total}</strong> · Estándar:{" "}
              {data.itsm_modules.changes.by_type.estandar} · Normal:{" "}
              {data.itsm_modules.changes.by_type.normal} · Emergencia:{" "}
              {data.itsm_modules.changes.by_type.emergencia}
            </p>
          </div>

          {/* Knowledge Base */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5">
            <div className="mb-3 flex items-center justify-between">
              <span className="inline-flex items-center gap-2 text-sm font-semibold text-slate-900">
                <BookOpen className="h-4 w-4 text-violet-600" />
                Base de Conocimiento (KB)
              </span>
              <span className="text-xs text-slate-500">
                {data.itsm_modules.kb.published_articles} publicados · {data.itsm_modules.kb.total_views}{" "}
                vistas · {data.itsm_modules.kb.total_helpful} útiles
              </span>
            </div>
            {data.itsm_modules.kb.top_articles.length === 0 ? (
              <p className="text-xs text-slate-400">Sin artículos publicados todavía.</p>
            ) : (
              <div className="space-y-2">
                {data.itsm_modules.kb.top_articles.map((a) => (
                  <div
                    key={a.id}
                    className="flex items-center justify-between rounded-xl border border-slate-100 bg-slate-50 px-3 py-2 text-xs"
                  >
                    <span className="truncate font-medium text-slate-800">
                      <span className="mr-1.5 font-mono text-violet-700">{a.article_number}</span>
                      {a.title}
                    </span>
                    <span className="shrink-0 text-[11px] text-slate-500">
                      {a.view_count} vistas · {a.helpful_count} útiles
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* CMDB & Licenses */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5">
            <div className="mb-3 flex items-center justify-between">
              <span className="inline-flex items-center gap-2 text-sm font-semibold text-slate-900">
                <Server className="h-4 w-4 text-slate-700" />
                Salud de CMDB y Licencias
              </span>
              <span className="text-xs text-slate-500">
                {data.itsm_modules.cmdb.total_assets} CIs · {data.itsm_modules.cmdb.total_licenses}{" "}
                licencias
              </span>
            </div>
            <div className="mb-3 grid grid-cols-2 gap-3 text-xs">
              <div className="flex items-center gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3">
                <AlertTriangle className="h-4 w-4 text-amber-600" />
                <div>
                  <p className="text-[11px] text-amber-800">Licencias por vencer (30d)</p>
                  <p className="text-base font-bold text-amber-900">
                    {data.itsm_modules.cmdb.expiring_licenses_30d}
                  </p>
                </div>
              </div>
              <div className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3">
                <AlertTriangle className="h-4 w-4 text-rose-600" />
                <div>
                  <p className="text-[11px] text-rose-800">Licencias vencidas</p>
                  <p className="text-base font-bold text-rose-900">
                    {data.itsm_modules.cmdb.expired_licenses}
                  </p>
                </div>
              </div>
            </div>
            <p className="mb-1.5 text-[11px] font-semibold text-slate-600">
              CIs con mayor recurrencia de tickets
            </p>
            {data.itsm_modules.cmdb.top_incident_assets.length === 0 ? (
              <p className="text-xs text-slate-400">Sin activos vinculados a tickets aún.</p>
            ) : (
              <div className="space-y-1.5">
                {data.itsm_modules.cmdb.top_incident_assets.map((ci) => (
                  <div
                    key={ci.id}
                    className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-1.5 text-xs"
                  >
                    <span className="font-medium text-slate-800">
                      <span className="mr-1.5 font-mono text-slate-500">{ci.asset_tag}</span>
                      {ci.name}
                    </span>
                    <span className="font-semibold text-slate-700">{ci.ticket_count} ticket(s)</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 4: REPORTES PROGRAMADOS */}
      {activeTab === "programados" && (
        <div className="space-y-5">
          <div className="rounded-2xl border border-slate-200 bg-white p-5">
            <div className="mb-3 flex items-center gap-2">
              <Mail className="h-4 w-4 text-violet-600" />
              <h3 className="text-sm font-semibold text-slate-900">
                Crear Envío Automático de Reporte por Correo
              </h3>
            </div>
            <div className="grid gap-3 md:grid-cols-4">
              <input
                type="text"
                value={repName}
                onChange={(e) => setRepName(e.target.value)}
                placeholder="Nombre del reporte"
                className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
              />
              <select
                value={repFreq}
                onChange={(e) => setRepFreq(e.target.value as "daily" | "weekly" | "monthly")}
                className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs"
              >
                <option value="daily">Diario</option>
                <option value="weekly">Semanal</option>
                <option value="monthly">Mensual</option>
              </select>
              <select
                value={repFormat}
                onChange={(e) => setRepFormat(e.target.value as "pdf" | "xlsx")}
                className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs"
              >
                <option value="pdf">PDF Ejecutivo</option>
                <option value="xlsx">Excel Multi-hoja (.xlsx)</option>
              </select>
              <input
                type="text"
                value={repRecipients}
                onChange={(e) => setRepRecipients(e.target.value)}
                placeholder="Destinatarios separados por coma"
                className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
              />
            </div>
            <div className="mt-3 flex items-center gap-3">
              <button
                type="button"
                onClick={scheduleReport}
                className="gradient-primary cursor-pointer rounded-full px-5 py-2 text-xs font-semibold text-white"
              >
                Guardar Programación
              </button>
              {schedMsg && <span className="text-xs font-medium text-emerald-700">{schedMsg}</span>}
            </div>
          </div>

          <div className="rounded-2xl border border-slate-200 bg-white p-5">
            <h3 className="mb-3 text-sm font-semibold text-slate-900">
              Reportes Programados Configurados ({scheduledReports.length})
            </h3>
            {scheduledReports.length === 0 ? (
              <p className="text-xs text-slate-400">
                No hay reportes programados todavía para este catálogo.
              </p>
            ) : (
              <div className="space-y-2.5">
                {scheduledReports.map((rep) => (
                  <div
                    key={rep.id}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50/70 px-4 py-3 text-xs"
                  >
                    <div>
                      <p className="font-semibold text-slate-900">
                        {rep.name}{" "}
                        <span className="ml-1 rounded-full bg-violet-100 px-2 py-0.5 text-[10px] text-violet-700">
                          {FREQ_LABELS[rep.frequency] || rep.frequency} ·{" "}
                          {rep.export_format.toUpperCase()}
                        </span>
                      </p>
                      <p className="mt-0.5 text-[11px] text-slate-500">
                        Para: {rep.recipients.join(", ")} · Último envío:{" "}
                        {rep.last_sent_at
                          ? new Date(rep.last_sent_at).toLocaleString("es-PA")
                          : "Nunca"}
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => toggleReportActive(rep)}
                        className={`cursor-pointer rounded-full px-3 py-1 text-[11px] font-semibold ${
                          rep.is_active
                            ? "bg-emerald-100 text-emerald-800"
                            : "bg-slate-200 text-slate-600"
                        }`}
                      >
                        {rep.is_active ? "Activo" : "Pausado"}
                      </button>
                      <button
                        type="button"
                        onClick={() => runReportNow(rep)}
                        title="Ejecutar envío ahora"
                        className="inline-flex cursor-pointer items-center gap-1 rounded-full border border-violet-200 bg-white px-3 py-1 text-[11px] font-semibold text-violet-700 hover:bg-violet-50"
                      >
                        <Play className="h-3 w-3" /> Enviar ahora
                      </button>
                      <button
                        type="button"
                        onClick={() => deleteReport(rep)}
                        title="Eliminar reporte programado"
                        className="cursor-pointer rounded-full p-1.5 text-slate-400 hover:bg-red-50 hover:text-red-600"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
