import { useEffect, useState } from "react";
import { BarChart3, Download, Mail } from "lucide-react";

interface AnalyticsData {
  summary: {
    total_tickets: number;
    sla_compliance_pct: number;
    avg_time_to_assign_minutes: number;
    avg_active_handling_minutes: number;
    first_contact_resolution_pct: number;
    avg_utilization_pct: number;
  };
  sla_flags_breakdown: {
    green: number;
    yellow: number;
    orange: number;
    red: number;
  };
  by_technician: Array<{
    technician_id: string;
    display_name: string;
    assigned_total: number;
    open_workload: number;
    closed_or_resolved: number;
    active_hours: number;
    utilization_pct: number;
    sla_compliance_pct: number;
  }>;
}

export function AnalyticsDashboard({
  catalogId,
  token,
}: {
  catalogId: string;
  token?: string;
}) {
  const [data, setData] = useState<AnalyticsData | null>(null);
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [recipientEmail, setRecipientEmail] = useState("");
  const [schedMsg, setSchedMsg] = useState<string | null>(null);

  const buildQuery = () => {
    const params = new URLSearchParams();
    if (dateFrom) params.set("date_from", `${dateFrom}T00:00:00Z`);
    if (dateTo) params.set("date_to", `${dateTo}T23:59:59Z`);
    const q = params.toString();
    return q ? `?${q}` : "";
  };

  useEffect(() => {
    fetch(`/api/v1/catalogs/${catalogId}/analytics${buildQuery()}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
      .then((r) => (r.ok ? r.json() : null))
      .then(setData);
  }, [catalogId, dateFrom, dateTo, token]);

  const scheduleReport = async () => {
    if (!recipientEmail.trim()) return;
    const res = await fetch(`/api/v1/catalogs/${catalogId}/scheduled-reports`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({
        name: "Reporte Semanal de KPIs",
        frequency: "weekly",
        export_format: "pdf",
        recipients: [recipientEmail.trim()],
      }),
    });
    if (res.ok) {
      setRecipientEmail("");
      setSchedMsg("Reporte programado por correo guardado.");
    }
  };

  if (!data) return null;
  const s = data.summary;
  const flagMax = Math.max(1, ...Object.values(data.sla_flags_breakdown));

  return (
    <div className="space-y-6">
      {/* Filter & Export Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <BarChart3 className="h-4 w-4 text-violet-600" />
          <span className="font-semibold text-slate-700">Rango:</span>
          <input
            type="date"
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
            className="rounded-xl border border-slate-200 px-3 py-1.5"
          />
          <span className="text-slate-400">a</span>
          <input
            type="date"
            value={dateTo}
            onChange={(e) => setDateTo(e.target.value)}
            className="rounded-xl border border-slate-200 px-3 py-1.5"
          />
        </div>
        <div className="flex gap-2">
          <a
            href={`/api/v1/catalogs/${catalogId}/analytics/export.xlsx${buildQuery()}`}
            className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <Download className="h-3.5 w-3.5" />
            Exportar Excel
          </a>
          <a
            href={`/api/v1/catalogs/${catalogId}/analytics/export.pdf${buildQuery()}`}
            className="gradient-primary inline-flex items-center gap-1.5 rounded-full px-4 py-2 text-xs font-semibold text-white"
          >
            <Download className="h-3.5 w-3.5" />
            Exportar PDF
          </a>
        </div>
      </div>

      {/* Numeric KPI Cards */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {[
          { label: "Cumplimiento SLA", value: `${s.sla_compliance_pct}%` },
          { label: "Utilización Técnicos", value: `${s.avg_utilization_pct}%` },
          { label: "Eficiencia (Asignación)", value: `${s.avg_time_to_assign_minutes} min` },
          { label: "Resolución Sin Reapertura", value: `${s.first_contact_resolution_pct}%` },
        ].map((k) => (
          <div key={k.label} className="rounded-2xl border border-slate-200 bg-white p-5">
            <p className="text-xs font-medium text-slate-500">{k.label}</p>
            <p className="mt-2 text-2xl font-bold text-slate-900">{k.value}</p>
          </div>
        ))}
      </div>

      {/* Visual Chart: SLA Semáforo */}
      <div className="rounded-2xl border border-slate-200 bg-white p-5">
        <p className="mb-4 text-sm font-semibold text-slate-900">
          Distribución Semáforo SLA (Tickets activos y resueltos)
        </p>
        <div className="space-y-3">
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
                <span className="w-36 font-medium text-slate-600">{b.label}</span>
                <div className="h-3 flex-1 overflow-hidden rounded-full bg-slate-100">
                  <div className={`h-full rounded-full ${b.color}`} style={{ width: `${widthPct}%` }} />
                </div>
                <span className="w-8 text-right font-semibold text-slate-900">{val}</span>
              </div>
            );
          })}
        </div>
      </div>

      {/* Schedule Email Report */}
      <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-slate-200 bg-[#FAFAFC] p-4">
        <Mail className="h-4 w-4 text-violet-600" />
        <input
          type="email"
          placeholder="Correo destino para reporte semanal automático..."
          value={recipientEmail}
          onChange={(e) => setRecipientEmail(e.target.value)}
          className="flex-1 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs"
        />
        <button
          type="button"
          onClick={scheduleReport}
          className="gradient-primary rounded-full px-5 py-2 text-xs font-semibold text-white"
        >
          Programar Envío
        </button>
        {schedMsg && <span className="text-xs font-medium text-emerald-700">{schedMsg}</span>}
      </div>
    </div>
  );
}
