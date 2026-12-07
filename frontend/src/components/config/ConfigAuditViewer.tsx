import { useEffect, useState } from "react";
import { History, RefreshCw } from "lucide-react";
import { apiFetch } from "../../lib/api";

interface AuditLogEntry {
  id: string;
  section: string;
  entity_type: string;
  entity_id: string | null;
  action: string;
  actor_name: string;
  actor_upn: string | null;
  before_value: Record<string, unknown> | null;
  after_value: Record<string, unknown> | null;
  summary: string | null;
  created_at: string;
}

interface ConfigAuditViewerProps {
  token: string;
}

const SECTION_LABELS: Record<string, string> = {
  "": "Todas las secciones",
  organization: "Organización",
  schedule: "Horario laboral",
  lifecycle: "Ciclo de vida y transiciones",
  priority_matrix: "Prioridades y matriz",
  sla_policies: "Políticas SLA",
  groups_agents: "Grupos y agentes",
  categories_catalog: "Categorías y catálogo",
  email: "Correo y plantillas",
  directory: "Directorio AD/LDAP",
  roles: "Roles y permisos",
  wizard: "Asistente inicial",
};

export function ConfigAuditViewer({ token }: ConfigAuditViewerProps) {
  const [logs, setLogs] = useState<AuditLogEntry[]>([]);
  const [section, setSection] = useState("");
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const loadLogs = async (sec: string) => {
    setLoading(true);
    try {
      const qs = sec ? `?section=${encodeURIComponent(sec)}&limit=100` : "?limit=100";
      const rows = await apiFetch<AuditLogEntry[]>(`/api/v1/config/audit-logs${qs}`, token);
      setLogs(rows);
    } catch {
      setLogs([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadLogs(section);
  }, [section, token]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <History className="h-5 w-5 text-violet-600" />
          <h3 className="text-base font-semibold text-slate-900">
            Bitácora de Cambios de Configuración
          </h3>
        </div>
        <div className="flex items-center gap-2">
          <select
            value={section}
            onChange={(e) => setSection(e.target.value)}
            className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
          >
            {Object.entries(SECTION_LABELS).map(([k, label]) => (
              <option key={k} value={k}>
                {label}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={() => loadLogs(section)}
            className="flex cursor-pointer items-center gap-1 rounded-xl border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> Actualizar
          </button>
        </div>
      </div>

      <div className="overflow-hidden rounded-2xl border border-slate-200">
        {logs.length === 0 ? (
          <p className="p-6 text-center text-xs text-slate-400">
            No hay registros de cambios de configuración en esta sección.
          </p>
        ) : (
          <div className="divide-y divide-slate-100">
            {logs.map((entry) => {
              const isOpen = expandedId === entry.id;
              return (
                <div key={entry.id} className="bg-white px-4 py-3 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded-full bg-violet-50 px-2 py-0.5 text-[10px] font-semibold text-violet-800">
                        {SECTION_LABELS[entry.section] || entry.section}
                      </span>
                      <span className="rounded-full bg-slate-100 px-2 py-0.5 font-mono text-[10px] text-slate-600">
                        {entry.action}
                      </span>
                      <span className="font-medium text-slate-900">
                        {entry.summary || `${entry.entity_type} (${entry.action})`}
                      </span>
                    </div>
                    <div className="flex items-center gap-3 text-[11px] text-slate-500">
                      <span>
                        <strong>{entry.actor_name}</strong>
                        {entry.actor_upn ? ` (${entry.actor_upn})` : ""}
                      </span>
                      <span>{new Date(entry.created_at).toLocaleString("es-PA")}</span>
                      {(entry.before_value || entry.after_value) && (
                        <button
                          type="button"
                          onClick={() => setExpandedId(isOpen ? null : entry.id)}
                          className="cursor-pointer font-semibold text-violet-700 hover:underline"
                        >
                          {isOpen ? "Ocultar detalle" : "Ver cambio"}
                        </button>
                      )}
                    </div>
                  </div>
                  {isOpen && (
                    <div className="mt-3 grid gap-3 md:grid-cols-2">
                      <div className="rounded-xl bg-slate-50 p-2.5">
                        <p className="mb-1 text-[10px] font-semibold uppercase text-slate-500">
                          Antes
                        </p>
                        <pre className="max-h-48 overflow-auto font-mono text-[10px] text-slate-700">
                          {entry.before_value ? JSON.stringify(entry.before_value, null, 2) : "—"}
                        </pre>
                      </div>
                      <div className="rounded-xl bg-emerald-50/50 p-2.5">
                        <p className="mb-1 text-[10px] font-semibold uppercase text-emerald-700">
                          Después
                        </p>
                        <pre className="max-h-48 overflow-auto font-mono text-[10px] text-slate-700">
                          {entry.after_value ? JSON.stringify(entry.after_value, null, 2) : "—"}
                        </pre>
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
