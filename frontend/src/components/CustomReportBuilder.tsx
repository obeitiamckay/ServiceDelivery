import { useEffect, useState } from "react";
import {
  Bookmark,
  CalendarClock,
  CheckCircle2,
  Download,
  Filter,
  Grid,
  Play,
  Save,
  SlidersHorizontal,
  Table2,
  Trash2,
  X,
} from "lucide-react";

interface DimensionDef {
  key: string;
  label: string;
}

interface MetricDef {
  key: string;
  label: string;
  unit: string;
}

interface CustomReportMeta {
  dimensions: DimensionDef[];
  metrics: MetricDef[];
  filter_options: {
    departments: string[];
    managers: string[];
    devices: string[];
    assignees: Array<{ id: string; name: string }>;
    support_groups: Array<{ id: string; name: string }>;
    categories: Array<{ id: string; name: string; parent_id: string | null }>;
    statuses: Array<{ code: string; name: string }>;
    priorities: Array<{ code: string; name: string }>;
    ticket_types: Array<{ code: string; name: string }>;
  };
}

interface CustomReportTemplate {
  id: string;
  name: string;
  description: string | null;
  dimension_1: string;
  dimension_2: string | null;
  metrics: string[];
  filters: Record<string, string>;
}

interface CustomReportResult {
  dimension_1: string;
  dimension_1_label: string;
  dimension_2: string | null;
  dimension_2_label: string | null;
  metric_defs: MetricDef[];
  working_days: number;
  daily_work_hours: number;
  available_hours: number;
  timezone: string;
  ticket_count: number;
  totals: Record<string, number | null>;
  rows: Array<{
    dim1_label: string;
    dim2_label: string | null;
    metrics: Record<string, number | null>;
  }>;
  pivot: {
    primary_metric: string;
    primary_metric_label: string;
    columns: string[];
    rows: Array<{
      row_label: string;
      cells: Record<string, number | null>;
      row_total: number | null;
    }>;
  } | null;
}

export function CustomReportBuilder({
  catalogId,
  token,
  onScheduledCreated,
}: {
  catalogId: string;
  token?: string;
  onScheduledCreated?: () => void;
}) {
  const [meta, setMeta] = useState<CustomReportMeta | null>(null);
  const [templates, setTemplates] = useState<CustomReportTemplate[]>([]);
  const [selectedTplId, setSelectedTplId] = useState("");

  // Builder state
  const [title, setTitle] = useState("Reporte a Medida");
  const [dim1, setDim1] = useState("department");
  const [dim2, setDim2] = useState("");
  const [selectedMetrics, setSelectedMetrics] = useState<string[]>([
    "total",
    "open",
    "resolved",
    "workload_pct",
    "sla_response_pct",
    "sla_resolution_pct",
    "mttr_hours",
  ]);
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [showFilters, setShowFilters] = useState(true);
  const [viewMode, setViewMode] = useState<"table" | "pivot">("table");

  // Run / export state
  const [result, setResult] = useState<CustomReportResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [exporting, setExporting] = useState<"xlsx" | "pdf" | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  // Save template modal
  const [showSaveModal, setShowSaveModal] = useState(false);
  const [tplName, setTplName] = useState("");
  const [tplDesc, setTplDesc] = useState("");

  // Schedule email modal
  const [showSchedModal, setShowSchedModal] = useState(false);
  const [schedName, setSchedName] = useState("");
  const [schedFreq, setSchedFreq] = useState<"daily" | "weekly" | "monthly">("weekly");
  const [schedFormat, setSchedFormat] = useState<"pdf" | "xlsx">("xlsx");
  const [schedRecipients, setSchedRecipients] = useState("");

  const hdr: Record<string, string> = {
    "Content-Type": "application/json",
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  };

  const loadMetadataAndTemplates = async () => {
    if (!catalogId) return;
    try {
      const [mRes, tRes] = await Promise.all([
        fetch(`/api/v1/catalogs/${catalogId}/custom-reports/metadata`, { headers: hdr }),
        fetch(`/api/v1/catalogs/${catalogId}/custom-reports/templates`, { headers: hdr }),
      ]);
      if (mRes.ok) setMeta(await mRes.json());
      if (tRes.ok) setTemplates(await tRes.json());
    } catch {
      // ignore
    }
  };

  const cleanFilters = (): Record<string, string> => {
    const out: Record<string, string> = {};
    for (const [k, v] of Object.entries(filters)) {
      if (v && v.trim()) out[k] = v.trim();
    }
    return out;
  };

  const runReport = async (override?: {
    dimension_1?: string;
    dimension_2?: string | null;
    metrics?: string[];
    filters?: Record<string, string>;
  }) => {
    if (!catalogId) return;
    setLoading(true);
    setErr(null);
    const body = {
      title,
      dimension_1: override?.dimension_1 ?? dim1,
      dimension_2: (override?.dimension_2 !== undefined ? override.dimension_2 : dim2) || null,
      metrics: override?.metrics ?? selectedMetrics,
      filters: override?.filters ?? cleanFilters(),
    };
    try {
      const res = await fetch(`/api/v1/catalogs/${catalogId}/custom-reports/run`, {
        method: "POST",
        headers: hdr,
        body: JSON.stringify(body),
      });
      if (!res.ok) {
        const j = await res.json().catch(() => ({}));
        throw new Error(j.detail || "No se pudo ejecutar el reporte");
      }
      const data: CustomReportResult = await res.json();
      setResult(data);
      if (data.pivot && !override) {
        setViewMode("pivot");
      } else if (!data.pivot) {
        setViewMode("table");
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Error ejecutando reporte");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadMetadataAndTemplates();
    runReport();
  }, [catalogId, token]);

  const toggleMetric = (key: string) => {
    setSelectedMetrics((prev) => {
      if (prev.includes(key)) {
        if (prev.length === 1) return prev;
        return prev.filter((m) => m !== key);
      }
      return [...prev, key];
    });
  };

  const handleLoadTemplate = (tplId: string) => {
    setSelectedTplId(tplId);
    const tpl = templates.find((t) => t.id === tplId);
    if (!tpl) return;
    setTitle(tpl.name);
    setDim1(tpl.dimension_1);
    setDim2(tpl.dimension_2 || "");
    setSelectedMetrics(tpl.metrics.length > 0 ? tpl.metrics : ["total", "open", "resolved"]);
    setFilters(tpl.filters || {});
    runReport({
      dimension_1: tpl.dimension_1,
      dimension_2: tpl.dimension_2,
      metrics: tpl.metrics,
      filters: tpl.filters || {},
    });
  };

  const handleSaveTemplate = async () => {
    if (!tplName.trim()) return;
    setErr(null);
    setMsg(null);
    const payload = {
      name: tplName.trim(),
      description: tplDesc.trim() || null,
      dimension_1: dim1,
      dimension_2: dim2 || null,
      metrics: selectedMetrics,
      filters: cleanFilters(),
    };
    const res = await fetch(`/api/v1/catalogs/${catalogId}/custom-reports/templates`, {
      method: "POST",
      headers: hdr,
      body: JSON.stringify(payload),
    });
    if (res.ok) {
      const created: CustomReportTemplate = await res.json();
      setTitle(created.name);
      setSelectedTplId(created.id);
      setShowSaveModal(false);
      setTplName("");
      setTplDesc("");
      setMsg(`Plantilla "${created.name}" guardada correctamente.`);
      loadMetadataAndTemplates();
    } else {
      setErr("No se pudo guardar la plantilla.");
    }
  };

  const handleDeleteTemplate = async () => {
    if (!selectedTplId) return;
    const res = await fetch(
      `/api/v1/catalogs/${catalogId}/custom-reports/templates/${selectedTplId}`,
      { method: "DELETE", headers: hdr }
    );
    if (res.ok) {
      setSelectedTplId("");
      setMsg("Plantilla eliminada.");
      loadMetadataAndTemplates();
    }
  };

  const handleExport = async (fmt: "xlsx" | "pdf") => {
    setExporting(fmt);
    setErr(null);
    try {
      const res = await fetch(`/api/v1/catalogs/${catalogId}/custom-reports/export.${fmt}`, {
        method: "POST",
        headers: hdr,
        body: JSON.stringify({
          title,
          dimension_1: dim1,
          dimension_2: dim2 || null,
          metrics: selectedMetrics,
          filters: cleanFilters(),
        }),
      });
      if (!res.ok) throw new Error("Error generando archivo");
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `reporte_a_medida.${fmt}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Error exportando");
    } finally {
      setExporting(null);
    }
  };

  const handleCreateSchedule = async () => {
    const emails = schedRecipients
      .split(/[,;\s]+/)
      .map((e) => e.trim())
      .filter((e) => e.includes("@"));
    if (!schedName.trim() || emails.length === 0) {
      setErr("Indica un nombre y al menos un correo destinatario válido.");
      return;
    }
    setErr(null);
    const res = await fetch(`/api/v1/catalogs/${catalogId}/scheduled-reports`, {
      method: "POST",
      headers: hdr,
      body: JSON.stringify({
        name: schedName.trim(),
        frequency: schedFreq,
        export_format: schedFormat,
        recipients: emails,
        filters: cleanFilters(),
        custom_template_id: selectedTplId || null,
        report_config: {
          dimension_1: dim1,
          dimension_2: dim2 || null,
          metrics: selectedMetrics,
          filters: cleanFilters(),
        },
      }),
    });
    if (res.ok) {
      setShowSchedModal(false);
      setSchedName("");
      setSchedRecipients("");
      setMsg("Envío programado por correo creado con los mismos filtros y dimensiones.");
      onScheduledCreated?.();
    } else {
      setErr("No se pudo programar el envío.");
    }
  };

  const formatMetric = (val: number | null | undefined, unit: string) => {
    if (val === null || val === undefined) return "—";
    return `${val}${unit}`;
  };

  return (
    <div className="space-y-4">
      {/* Templates & Actions Header */}
      <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <SlidersHorizontal className="h-5 w-5 text-violet-600" />
            <div>
              <h3 className="text-sm font-bold text-slate-900">
                Generador de Reportes a Medida (Cruce 1D / 2D + Datos AD)
              </h3>
              <p className="text-[11px] text-slate-500">
                Cruza tickets por Departamento, Manager, Agente, Cola, Categoría, Equipo/PC o fecha
                y exporta a Excel/PDF o prográmalo por correo.
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="flex items-center gap-1.5">
              <Bookmark className="h-3.5 w-3.5 text-slate-400" />
              <select
                value={selectedTplId}
                onChange={(e) => handleLoadTemplate(e.target.value)}
                className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
              >
                <option value="">Plantillas guardadas ({templates.length})</option>
                {templates.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name}
                  </option>
                ))}
              </select>
              {selectedTplId && (
                <button
                  type="button"
                  title="Eliminar plantilla seleccionada"
                  onClick={handleDeleteTemplate}
                  className="cursor-pointer rounded-lg p-1.5 text-slate-400 hover:bg-red-50 hover:text-red-600"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              )}
            </div>

            <button
              type="button"
              onClick={() => {
                setTplName(title);
                setShowSaveModal(true);
              }}
              className="inline-flex cursor-pointer items-center gap-1 rounded-full border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              <Save className="h-3.5 w-3.5" /> Guardar plantilla
            </button>
            <button
              type="button"
              onClick={() => {
                setSchedName(title);
                setShowSchedModal(true);
              }}
              className="inline-flex cursor-pointer items-center gap-1 rounded-full border border-violet-200 bg-violet-50 px-3 py-1.5 text-xs font-semibold text-violet-700 hover:bg-violet-100"
            >
              <CalendarClock className="h-3.5 w-3.5" /> Programar correo
            </button>
          </div>
        </div>

        {err && (
          <div className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
            {err}
          </div>
        )}
        {msg && (
          <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
            <CheckCircle2 className="h-4 w-4" /> {msg}
          </div>
        )}

        {/* Dimensions & Metrics Config */}
        <div className="grid gap-3 border-t border-slate-100 pt-3 md:grid-cols-3">
          <div>
            <label className="mb-1 block text-[11px] font-semibold text-slate-600">
              Agrupar por (Dimensión 1)
            </label>
            <select
              value={dim1}
              onChange={(e) => setDim1(e.target.value)}
              className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium"
            >
              {(meta?.dimensions || []).map((d) => (
                <option key={d.key} value={d.key}>
                  {d.label}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="mb-1 block text-[11px] font-semibold text-slate-600">
              Cruzar con (Dimensión 2 - opcional)
            </label>
            <select
              value={dim2}
              onChange={(e) => setDim2(e.target.value)}
              className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs"
            >
              <option value="">Sin cruce (solo 1 dimensión)</option>
              {(meta?.dimensions || [])
                .filter((d) => d.key !== dim1)
                .map((d) => (
                  <option key={d.key} value={d.key}>
                    {d.label}
                  </option>
                ))}
            </select>
          </div>

          <div className="flex items-end gap-2">
            <button
              type="button"
              disabled={loading}
              onClick={() => runReport()}
              className="gradient-primary inline-flex flex-1 cursor-pointer items-center justify-center gap-1.5 rounded-xl px-4 py-2 text-xs font-semibold text-white disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" />
              {loading ? "Calculando..." : "Ejecutar Reporte"}
            </button>
            <button
              type="button"
              onClick={() => setShowFilters((v) => !v)}
              className="inline-flex cursor-pointer items-center gap-1 rounded-xl border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-50"
            >
              <Filter className="h-3.5 w-3.5" /> Filtros
            </button>
          </div>
        </div>

        {/* Metrics Pills */}
        <div>
          <p className="mb-1.5 text-[11px] font-semibold text-slate-600">
            Métricas visibles (la primera seleccionada se usa como valor principal en el cruce 2D):
          </p>
          <div className="flex flex-wrap gap-1.5">
            {(meta?.metrics || []).map((m) => {
              const active = selectedMetrics.includes(m.key);
              return (
                <button
                  key={m.key}
                  type="button"
                  onClick={() => toggleMetric(m.key)}
                  className={`cursor-pointer rounded-full px-3 py-1 text-[11px] font-semibold transition ${
                    active
                      ? "bg-violet-600 text-white"
                      : "border border-slate-200 bg-slate-50 text-slate-600 hover:border-violet-300"
                  }`}
                >
                  {m.label}
                </button>
              );
            })}
          </div>
        </div>

        {/* Collapsible Filters */}
        {showFilters && (
          <div className="grid gap-2 rounded-xl border border-slate-100 bg-[#FAFAFC] p-3 text-xs sm:grid-cols-2 lg:grid-cols-5">
            <input
              type="date"
              value={filters.date_from || ""}
              onChange={(e) => setFilters((p) => ({ ...p, date_from: e.target.value }))}
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
              title="Fecha desde (hora local)"
            />
            <input
              type="date"
              value={filters.date_to || ""}
              onChange={(e) => setFilters((p) => ({ ...p, date_to: e.target.value }))}
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
              title="Fecha hasta (hora local)"
            />
            <select
              value={filters.department || ""}
              onChange={(e) => setFilters((p) => ({ ...p, department: e.target.value }))}
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
            >
              <option value="">Departamento: Todos</option>
              {(meta?.filter_options.departments || []).map((d) => (
                <option key={d} value={d}>
                  {d}
                </option>
              ))}
            </select>
            <select
              value={filters.manager || ""}
              onChange={(e) => setFilters((p) => ({ ...p, manager: e.target.value }))}
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
            >
              <option value="">Manager: Todos</option>
              {(meta?.filter_options.managers || []).map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
            <select
              value={filters.support_group_id || ""}
              onChange={(e) => setFilters((p) => ({ ...p, support_group_id: e.target.value }))}
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
            >
              <option value="">Cola: Todas</option>
              {(meta?.filter_options.support_groups || []).map((g) => (
                <option key={g.id} value={g.id}>
                  {g.name}
                </option>
              ))}
            </select>
            <select
              value={filters.assignee_id || ""}
              onChange={(e) => setFilters((p) => ({ ...p, assignee_id: e.target.value }))}
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
            >
              <option value="">Agente: Todos</option>
              {(meta?.filter_options.assignees || []).map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
            </select>
            <select
              value={filters.category_id || ""}
              onChange={(e) => setFilters((p) => ({ ...p, category_id: e.target.value }))}
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
            >
              <option value="">Categoría: Todas</option>
              {(meta?.filter_options.categories || []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.parent_id ? `↳ ${c.name}` : c.name}
                </option>
              ))}
            </select>
            <select
              value={filters.ticket_type || ""}
              onChange={(e) => setFilters((p) => ({ ...p, ticket_type: e.target.value }))}
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
            >
              <option value="">Tipo: INC + SOL</option>
              <option value="incidente">Solo Incidentes (INC)</option>
              <option value="solicitud">Solo Solicitudes (SOL)</option>
            </select>
            <select
              value={filters.priority_code || ""}
              onChange={(e) => setFilters((p) => ({ ...p, priority_code: e.target.value }))}
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
            >
              <option value="">Prioridad: Todas</option>
              {(meta?.filter_options.priorities || []).map((p) => (
                <option key={p.code} value={p.code}>
                  {p.name}
                </option>
              ))}
            </select>
            <div className="flex gap-1.5">
              <input
                value={filters.device_name || ""}
                onChange={(e) => setFilters((p) => ({ ...p, device_name: e.target.value }))}
                placeholder="Equipo / PC..."
                className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
              />
              {Object.values(filters).some(Boolean) && (
                <button
                  type="button"
                  onClick={() => setFilters({})}
                  title="Limpiar filtros"
                  className="cursor-pointer rounded-lg border border-slate-200 bg-white px-2 text-slate-500 hover:text-red-600"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          </div>
        )}
      </div>

      {/* Results Panel */}
      {result && (
        <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="font-bold text-slate-900">
                {result.dimension_1_label}
                {result.dimension_2_label ? ` × ${result.dimension_2_label}` : ""}
              </span>
              <span className="rounded-full bg-violet-50 px-2.5 py-0.5 text-[11px] font-semibold text-violet-700">
                {result.ticket_count} tickets · {result.working_days} día(s) ×{" "}
                {result.daily_work_hours} h = {result.available_hours} h ({result.timezone})
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {result.pivot && (
                <div className="inline-flex rounded-full border border-slate-200 bg-slate-50 p-0.5 text-[11px]">
                  <button
                    type="button"
                    onClick={() => setViewMode("pivot")}
                    className={`inline-flex cursor-pointer items-center gap-1 rounded-full px-2.5 py-1 font-semibold ${
                      viewMode === "pivot" ? "bg-white text-violet-700 shadow-2xs" : "text-slate-600"
                    }`}
                  >
                    <Grid className="h-3 w-3" /> Matriz 2D
                  </button>
                  <button
                    type="button"
                    onClick={() => setViewMode("table")}
                    className={`inline-flex cursor-pointer items-center gap-1 rounded-full px-2.5 py-1 font-semibold ${
                      viewMode === "table" ? "bg-white text-violet-700 shadow-2xs" : "text-slate-600"
                    }`}
                  >
                    <Table2 className="h-3 w-3" /> Tabla plana
                  </button>
                </div>
              )}

              <button
                type="button"
                disabled={exporting !== null}
                onClick={() => handleExport("xlsx")}
                className="inline-flex cursor-pointer items-center gap-1 rounded-full border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                <Download className="h-3.5 w-3.5" />
                {exporting === "xlsx" ? "..." : "Excel"}
              </button>
              <button
                type="button"
                disabled={exporting !== null}
                onClick={() => handleExport("pdf")}
                className="gradient-primary inline-flex cursor-pointer items-center gap-1 rounded-full px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50"
              >
                <Download className="h-3.5 w-3.5" />
                {exporting === "pdf" ? "..." : "PDF"}
              </button>
            </div>
          </div>

          {/* Pivot 2D Matrix View */}
          {result.pivot && viewMode === "pivot" ? (
            <div className="overflow-x-auto rounded-xl border border-slate-200">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 text-[11px] font-semibold text-slate-600">
                  <tr>
                    <th className="px-3 py-2.5">
                      {result.dimension_1_label} \ {result.dimension_2_label} (
                      {result.pivot.primary_metric_label})
                    </th>
                    {result.pivot.columns.map((c) => (
                      <th key={c} className="px-3 py-2.5 text-right">
                        {c}
                      </th>
                    ))}
                    <th className="bg-violet-50/70 px-3 py-2.5 text-right font-bold text-violet-900">
                      Total
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {result.pivot.rows.map((pr) => (
                    <tr key={pr.row_label} className="hover:bg-slate-50/60">
                      <td className="px-3 py-2 font-semibold text-slate-800">{pr.row_label}</td>
                      {result.pivot!.columns.map((c) => (
                        <td key={c} className="px-3 py-2 text-right font-mono text-slate-700">
                          {pr.cells[c] === null || pr.cells[c] === undefined ? "—" : pr.cells[c]}
                        </td>
                      ))}
                      <td className="bg-violet-50/40 px-3 py-2 text-right font-mono font-bold text-violet-900">
                        {pr.row_total ?? "—"}
                      </td>
                    </tr>
                  ))}
                  {result.pivot.rows.length === 0 && (
                    <tr>
                      <td
                        colSpan={result.pivot.columns.length + 2}
                        className="px-4 py-8 text-center text-slate-400"
                      >
                        Sin datos para los filtros seleccionados.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          ) : (
            /* Flat Grouped Table View */
            <div className="overflow-x-auto rounded-xl border border-slate-200">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 text-[11px] font-semibold text-slate-600">
                  <tr>
                    <th className="px-3 py-2.5">{result.dimension_1_label}</th>
                    {result.dimension_2_label && (
                      <th className="px-3 py-2.5">{result.dimension_2_label}</th>
                    )}
                    {result.metric_defs.map((m) => (
                      <th key={m.key} className="px-3 py-2.5 text-right">
                        {m.label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {result.rows.map((r, idx) => (
                    <tr key={`${r.dim1_label}-${r.dim2_label || ""}-${idx}`} className="hover:bg-slate-50/60">
                      <td className="px-3 py-2 font-semibold text-slate-800">{r.dim1_label}</td>
                      {result.dimension_2_label && (
                        <td className="px-3 py-2 text-slate-700">{r.dim2_label}</td>
                      )}
                      {result.metric_defs.map((m) => (
                        <td key={m.key} className="px-3 py-2 text-right font-mono text-slate-700">
                          {formatMetric(r.metrics[m.key], m.unit)}
                        </td>
                      ))}
                    </tr>
                  ))}
                  {result.rows.length === 0 && (
                    <tr>
                      <td
                        colSpan={result.metric_defs.length + (result.dimension_2_label ? 2 : 1)}
                        className="px-4 py-8 text-center text-slate-400"
                      >
                        Sin tickets que coincidan con los filtros actuales.
                      </td>
                    </tr>
                  )}
                </tbody>
                {result.rows.length > 0 && (
                  <tfoot className="border-t-2 border-slate-200 bg-slate-50 font-bold text-slate-900">
                    <tr>
                      <td className="px-3 py-2.5">TOTAL GENERAL</td>
                      {result.dimension_2_label && <td className="px-3 py-2.5" />}
                      {result.metric_defs.map((m) => (
                        <td key={m.key} className="px-3 py-2.5 text-right font-mono">
                          {formatMetric(result.totals[m.key], m.unit)}
                        </td>
                      ))}
                    </tr>
                  </tfoot>
                )}
              </table>
            </div>
          )}
        </div>
      )}

      {/* Save Template Modal */}
      {showSaveModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-xs">
          <div className="w-full max-w-md space-y-3 rounded-3xl border border-slate-200 bg-white p-6 shadow-xl text-xs">
            <h4 className="text-sm font-bold text-slate-900">Guardar Plantilla de Reporte</h4>
            <input
              value={tplName}
              onChange={(e) => setTplName(e.target.value)}
              placeholder="Ej. Incidentes por Departamento y Prioridad"
              className="w-full rounded-xl border border-slate-200 px-3 py-2"
            />
            <textarea
              rows={2}
              value={tplDesc}
              onChange={(e) => setTplDesc(e.target.value)}
              placeholder="Descripción opcional..."
              className="w-full rounded-xl border border-slate-200 px-3 py-2"
            />
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowSaveModal(false)}
                className="cursor-pointer rounded-full border border-slate-200 px-4 py-1.5 font-semibold text-slate-600"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={handleSaveTemplate}
                className="gradient-primary cursor-pointer rounded-full px-5 py-1.5 font-semibold text-white"
              >
                Guardar
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Schedule Custom Report Modal */}
      {showSchedModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-xs">
          <div className="w-full max-w-md space-y-3 rounded-3xl border border-slate-200 bg-white p-6 shadow-xl text-xs">
            <h4 className="text-sm font-bold text-slate-900">
              Programar Envío de este Reporte a Medida
            </h4>
            <p className="text-[11px] text-slate-500">
              Se enviará automáticamente usando las dimensiones, métricas y filtros configurados
              actualmente.
            </p>
            <input
              value={schedName}
              onChange={(e) => setSchedName(e.target.value)}
              placeholder="Nombre del envío programado"
              className="w-full rounded-xl border border-slate-200 px-3 py-2"
            />
            <div className="grid grid-cols-2 gap-2">
              <select
                value={schedFreq}
                onChange={(e) => setSchedFreq(e.target.value as "daily" | "weekly" | "monthly")}
                className="rounded-xl border border-slate-200 bg-white px-3 py-2"
              >
                <option value="daily">Diario</option>
                <option value="weekly">Semanal</option>
                <option value="monthly">Mensual</option>
              </select>
              <select
                value={schedFormat}
                onChange={(e) => setSchedFormat(e.target.value as "pdf" | "xlsx")}
                className="rounded-xl border border-slate-200 bg-white px-3 py-2"
              >
                <option value="xlsx">Excel (.xlsx)</option>
                <option value="pdf">PDF (.pdf)</option>
              </select>
            </div>
            <input
              value={schedRecipients}
              onChange={(e) => setSchedRecipients(e.target.value)}
              placeholder="Destinatarios separados por coma (ej. gerencia@mayszl.com)"
              className="w-full rounded-xl border border-slate-200 px-3 py-2"
            />
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowSchedModal(false)}
                className="cursor-pointer rounded-full border border-slate-200 px-4 py-1.5 font-semibold text-slate-600"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={handleCreateSchedule}
                className="gradient-primary cursor-pointer rounded-full px-5 py-1.5 font-semibold text-white"
              >
                Programar envío
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
