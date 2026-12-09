import { useEffect, useState } from "react";
import {
  AlertOctagon,
  Calendar,
  CheckCircle2,
  Database,
  Link2,
  Plus,
  Save,
  ShieldAlert,
  ThumbsDown,
  ThumbsUp,
  Trash2,
  Unlink,
} from "lucide-react";
import { apiFetch } from "../lib/api";
import {
  ChangeTypeConfigItem,
  ChangeWorkflowConfigEditor,
} from "./config/ChangeWorkflowConfigEditor";

interface ChangeTransitionOption {
  to_status: string;
  to_status_label: string;
  label: string;
  required_fields: string[];
}

interface ChangeApprovalItem {
  id: string;
  approver_id: string;
  approver_name: string;
  approver_upn: string;
  status: string;
  comment: string | null;
  decided_at: string | null;
}

interface ConflictSummary {
  has_conflicts: boolean;
  asset_conflicts: Array<{
    change_id: string;
    change_number: string;
    change_title: string;
    asset_tag: string;
    asset_name: string;
  }>;
  blackout_conflicts: Array<{ window_id: string; name: string }>;
  outside_maintenance_window: boolean;
}

interface ChangeItem {
  id: string;
  change_number: string;
  title: string;
  description: string | null;
  change_type: "estandar" | "normal" | "emergencia";
  change_type_label: string;
  implementation_plan: string;
  rollback_plan: string;
  risk_level: "bajo" | "medio" | "alto" | "critico" | null;
  impact_level: "bajo" | "medio" | "alto" | null;
  risk_assessment: string | null;
  status: string;
  status_label: string;
  scheduled_start: string | null;
  scheduled_end: string | null;
  rejection_reason: string | null;
  post_impl_review: string | null;
  post_impl_result: "exitoso" | "exitoso_con_incidencias" | "revertido" | "fallido" | null;
  linked_ticket_count: number;
  linked_asset_count: number;
  workflow_config?: ChangeTypeConfigItem;
  available_transitions?: ChangeTransitionOption[];
  approvals?: ChangeApprovalItem[];
  conflicts?: ConflictSummary | null;
  linked_tickets?: Array<{ id: string; ticket_number: string; title: string; status_code: string }>;
  linked_assets?: Array<{ id: string; asset_tag: string; name: string; asset_type_code: string }>;
}

interface ChangeWindowItem {
  id: string;
  name: string;
  window_type: "maintenance" | "blackout";
  start_at: string;
  end_at: string;
  description: string | null;
}

interface CalendarResponse {
  windows: ChangeWindowItem[];
  scheduled_changes: Array<{
    id: string;
    change_number: string;
    title: string;
    change_type: string;
    status: string;
    status_label: string;
    scheduled_start: string;
    scheduled_end: string;
    assets: Array<{ id: string; asset_tag: string; name: string }>;
    has_conflicts: boolean;
    conflicts: ConflictSummary;
  }>;
}

const TYPE_STYLES: Record<string, string> = {
  estandar: "bg-sky-100 text-sky-800",
  normal: "bg-violet-100 text-violet-800",
  emergencia: "bg-rose-100 text-rose-800",
};

const STATUS_STYLES: Record<string, string> = {
  borrador: "bg-slate-100 text-slate-700",
  evaluacion: "bg-amber-100 text-amber-800",
  aprobacion: "bg-indigo-100 text-indigo-800",
  aprobado: "bg-emerald-100 text-emerald-800",
  aprobado_cab: "bg-emerald-100 text-emerald-800",
  programado: "bg-cyan-100 text-cyan-800",
  implementacion: "bg-violet-100 text-violet-800",
  revision_post: "bg-orange-100 text-orange-800",
  cerrado: "bg-slate-200 text-slate-600",
  rechazado: "bg-red-100 text-red-800",
};

function toLocalDatetimeInput(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(
    d.getHours()
  )}:${pad(d.getMinutes())}`;
}

export function ChangesBoard({ catalogId, token }: { catalogId: string; token: string }) {
  const [tab, setTab] = useState<"list" | "calendar" | "config">("list");
  const [changes, setChanges] = useState<ChangeItem[]>([]);
  const [selected, setSelected] = useState<ChangeItem | null>(null);
  const [typeFilter, setTypeFilter] = useState("all");
  const [showCreate, setShowCreate] = useState(false);

  const [tickets, setTickets] = useState<Array<{ id: string; ticket_number: string; title: string }>>(
    []
  );
  const [assets, setAssets] = useState<Array<{ id: string; asset_tag: string; name: string }>>([]);
  const [calendar, setCalendar] = useState<CalendarResponse | null>(null);

  // Create form
  const [newTitle, setNewTitle] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [newType, setNewType] = useState<"estandar" | "normal" | "emergencia">("normal");
  const [newImpl, setNewImpl] = useState("");
  const [newRollback, setNewRollback] = useState("");

  // Detail editable fields
  const [editRisk, setEditRisk] = useState<"bajo" | "medio" | "alto" | "critico">("medio");
  const [editImpact, setEditImpact] = useState<"bajo" | "medio" | "alto">("medio");
  const [editAssessment, setEditAssessment] = useState("");
  const [editStart, setEditStart] = useState("");
  const [editEnd, setEditEnd] = useState("");
  const [editPir, setEditPir] = useState("");
  const [editPirResult, setEditPirResult] = useState<
    "exitoso" | "exitoso_con_incidencias" | "revertido" | "fallido"
  >("exitoso");
  const [overrideConflicts, setOverrideConflicts] = useState(false);
  const [cabComment, setCabComment] = useState("");

  const [linkTicketId, setLinkTicketId] = useState("");
  const [linkAssetId, setLinkAssetId] = useState("");

  // New calendar window form
  const [wName, setWName] = useState("");
  const [wType, setWType] = useState<"maintenance" | "blackout">("maintenance");
  const [wStart, setWStart] = useState("");
  const [wEnd, setWEnd] = useState("");

  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadDetail = async (id: string) => {
    try {
      const d = await apiFetch<ChangeItem>(`/api/v1/changes/${id}`, token);
      setSelected(d);
      setEditRisk(d.risk_level ?? "medio");
      setEditImpact(d.impact_level ?? "medio");
      setEditAssessment(d.risk_assessment ?? "");
      setEditStart(toLocalDatetimeInput(d.scheduled_start));
      setEditEnd(toLocalDatetimeInput(d.scheduled_end));
      setEditPir(d.post_impl_review ?? "");
      setEditPirResult(d.post_impl_result ?? "exitoso");
      setOverrideConflicts(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando cambio");
    }
  };

  const loadChanges = async (tf = typeFilter) => {
    try {
      const qs = tf !== "all" ? `?change_type=${tf}` : "";
      const rows = await apiFetch<ChangeItem[]>(
        `/api/v1/catalogs/${catalogId}/changes${qs}`,
        token
      );
      setChanges(rows);
      if (selected) {
        const still = rows.find((r) => r.id === selected.id);
        if (still) loadDetail(still.id);
        else setSelected(rows[0] ?? null);
      } else if (rows.length > 0) {
        loadDetail(rows[0].id);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando cambios");
    }
  };

  const loadCalendar = async () => {
    try {
      const cal = await apiFetch<CalendarResponse>(
        `/api/v1/catalogs/${catalogId}/changes/calendar`,
        token
      );
      setCalendar(cal);
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    loadChanges(typeFilter);
    loadCalendar();
  }, [catalogId, token, typeFilter]);

  useEffect(() => {
    apiFetch<Array<{ id: string; ticket_number: string; title: string }>>(
      `/api/v1/catalogs/${catalogId}/tickets`,
      token
    )
      .then(setTickets)
      .catch(() => null);
    apiFetch<Array<{ id: string; asset_tag: string; name: string }>>(
      `/api/v1/catalogs/${catalogId}/cmdb/assets`,
      token
    )
      .then(setAssets)
      .catch(() => null);
  }, [catalogId, token]);

  const handleCreateChange = async () => {
    if (!newTitle.trim() || !newImpl.trim() || !newRollback.trim()) {
      setError("Completa título, plan de implementación y plan de reversión.");
      return;
    }
    setError(null);
    setMsg(null);
    try {
      const created = await apiFetch<ChangeItem>(
        `/api/v1/catalogs/${catalogId}/changes`,
        token,
        {
          method: "POST",
          body: JSON.stringify({
            title: newTitle.trim(),
            description: newDesc.trim() || null,
            change_type: newType,
            implementation_plan: newImpl.trim(),
            rollback_plan: newRollback.trim(),
          }),
        }
      );
      setNewTitle("");
      setNewDesc("");
      setNewImpl("");
      setNewRollback("");
      setShowCreate(false);
      setMsg(`Cambio ${created.change_number} creado en Borrador.`);
      await loadChanges();
      await loadDetail(created.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error creando cambio");
    }
  };

  const handleSaveDetail = async () => {
    if (!selected) return;
    setError(null);
    setMsg(null);
    try {
      const updated = await apiFetch<ChangeItem>(`/api/v1/changes/${selected.id}`, token, {
        method: "PATCH",
        body: JSON.stringify({
          risk_level: editRisk,
          impact_level: editImpact,
          risk_assessment: editAssessment.trim() || null,
          scheduled_start: editStart ? new Date(editStart).toISOString() : null,
          scheduled_end: editEnd ? new Date(editEnd).toISOString() : null,
          post_impl_review: editPir.trim() || null,
          post_impl_result: editPir ? editPirResult : null,
        }),
      });
      setSelected(updated);
      setMsg("Datos del cambio guardados.");
      loadChanges();
      loadCalendar();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error guardando cambio");
    }
  };

  const handleTransition = async (tr: ChangeTransitionOption) => {
    if (!selected) return;
    setError(null);
    setMsg(null);
    try {
      const updated = await apiFetch<ChangeItem>(
        `/api/v1/changes/${selected.id}/transition`,
        token,
        {
          method: "POST",
          body: JSON.stringify({
            status: tr.to_status,
            risk_level: editRisk,
            impact_level: editImpact,
            risk_assessment: editAssessment.trim() || null,
            scheduled_start: editStart ? new Date(editStart).toISOString() : null,
            scheduled_end: editEnd ? new Date(editEnd).toISOString() : null,
            post_impl_review: editPir.trim() || null,
            post_impl_result: editPirResult,
            override_conflicts: overrideConflicts,
          }),
        }
      );
      setSelected(updated);
      setMsg(`Cambio movido a '${updated.status_label}'.`);
      loadChanges();
      loadCalendar();
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo avanzar el cambio");
    }
  };

  const handleCabDecision = async (decision: "approved" | "rejected") => {
    if (!selected) return;
    if (decision === "rejected" && !cabComment.trim()) {
      setError("Indica un motivo obligatorio para rechazar el cambio.");
      return;
    }
    setError(null);
    setMsg(null);
    try {
      const updated = await apiFetch<ChangeItem>(
        `/api/v1/changes/${selected.id}/decision`,
        token,
        {
          method: "POST",
          body: JSON.stringify({ decision, comment: cabComment.trim() || null }),
        }
      );
      setSelected(updated);
      setCabComment("");
      setMsg(
        decision === "approved"
          ? `Aprobación CAB registrada (estado actual: ${updated.status_label}).`
          : "Cambio rechazado con motivo registrado."
      );
      loadChanges();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error registrando decisión CAB");
    }
  };

  const handleLinkTicket = async () => {
    if (!selected || !linkTicketId) return;
    try {
      const updated = await apiFetch<ChangeItem>(
        `/api/v1/changes/${selected.id}/tickets/${linkTicketId}`,
        token,
        { method: "POST" }
      );
      setSelected(updated);
      setLinkTicketId("");
      loadChanges();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error vinculando ticket");
    }
  };

  const handleUnlinkTicket = async (tid: string) => {
    if (!selected) return;
    const updated = await apiFetch<ChangeItem>(
      `/api/v1/changes/${selected.id}/tickets/${tid}`,
      token,
      { method: "DELETE" }
    );
    setSelected(updated);
    loadChanges();
  };

  const handleLinkAsset = async () => {
    if (!selected || !linkAssetId) return;
    try {
      const updated = await apiFetch<ChangeItem>(
        `/api/v1/changes/${selected.id}/assets/${linkAssetId}`,
        token,
        { method: "POST" }
      );
      setSelected(updated);
      setLinkAssetId("");
      loadChanges();
      loadCalendar();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error vinculando activo CMDB");
    }
  };

  const handleUnlinkAsset = async (aid: string) => {
    if (!selected) return;
    const updated = await apiFetch<ChangeItem>(
      `/api/v1/changes/${selected.id}/assets/${aid}`,
      token,
      { method: "DELETE" }
    );
    setSelected(updated);
    loadChanges();
    loadCalendar();
  };

  const handleCreateWindow = async () => {
    if (!wName.trim() || !wStart || !wEnd) {
      setError("Completa nombre, inicio y fin de la ventana de cambios.");
      return;
    }
    setError(null);
    setMsg(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/change-windows`, token, {
        method: "POST",
        body: JSON.stringify({
          name: wName.trim(),
          window_type: wType,
          start_at: new Date(wStart).toISOString(),
          end_at: new Date(wEnd).toISOString(),
        }),
      });
      setWName("");
      setWStart("");
      setWEnd("");
      setMsg("Ventana de cambios creada.");
      loadCalendar();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error creando ventana");
    }
  };

  const handleDeleteWindow = async (wid: string) => {
    await apiFetch(`/api/v1/catalogs/${catalogId}/change-windows/${wid}`, token, {
      method: "DELETE",
    });
    loadCalendar();
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">
            Gestión de Cambios (CAB), Calendario y Conflictos CMDB
          </h2>
          <p className="text-xs text-slate-500">
            Flujos configurables por tipo (Estándar / Normal / Emergencia), aprobaciones CAB,
            ventanas y detección de conflictos por activo.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {(
            [
              ["list", "Lista y Flujo"],
              ["calendar", "Calendario y Ventanas"],
              ["config", "Flujos por Tipo (CAB)"],
            ] as const
          ).map(([k, lbl]) => (
            <button
              key={k}
              type="button"
              onClick={() => setTab(k)}
              className={`cursor-pointer rounded-full px-3.5 py-1.5 text-xs font-semibold transition ${
                tab === k
                  ? "bg-slate-900 text-white"
                  : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
              }`}
            >
              {lbl}
            </button>
          ))}
          {tab === "list" && (
            <button
              type="button"
              onClick={() => setShowCreate(!showCreate)}
              className="gradient-primary inline-flex cursor-pointer items-center gap-1.5 rounded-full px-4 py-1.5 text-xs font-semibold text-white"
            >
              <Plus className="h-3.5 w-3.5" /> Nuevo Cambio
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-xs text-red-700">
          {error}
        </div>
      )}
      {msg && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-800">
          <CheckCircle2 className="h-4 w-4" /> {msg}
        </div>
      )}

      {tab === "config" && (
        <div className="rounded-2xl border border-slate-200 bg-white p-5">
          <ChangeWorkflowConfigEditor
            catalogId={catalogId}
            token={token}
            onSaved={() => {
              loadChanges();
              loadCalendar();
            }}
          />
        </div>
      )}

      {tab === "calendar" && (
        <div className="space-y-5">
          {/* Create Change Window */}
          <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4">
            <div className="flex items-center gap-2">
              <Calendar className="h-4 w-4 text-violet-600" />
              <h3 className="text-xs font-semibold text-slate-800">
                Ventanas de Mantenimiento y Congelamiento (Blackout)
              </h3>
            </div>
            <div className="grid gap-2 md:grid-cols-5">
              <input
                value={wName}
                onChange={(e) => setWName(e.target.value)}
                placeholder="Nombre (ej. Ventana Sábado Nocturna)"
                className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs md:col-span-2"
              />
              <select
                value={wType}
                onChange={(e) => setWType(e.target.value as "maintenance" | "blackout")}
                className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
              >
                <option value="maintenance">Ventana de Mantenimiento (Permitida)</option>
                <option value="blackout">Ventana de Congelamiento (Bloqueada)</option>
              </select>
              <input
                type="datetime-local"
                value={wStart}
                onChange={(e) => setWStart(e.target.value)}
                className="rounded-xl border border-slate-200 px-2.5 py-1.5 text-xs"
              />
              <input
                type="datetime-local"
                value={wEnd}
                onChange={(e) => setWEnd(e.target.value)}
                className="rounded-xl border border-slate-200 px-2.5 py-1.5 text-xs"
              />
            </div>
            <div className="flex justify-end">
              <button
                type="button"
                onClick={handleCreateWindow}
                className="gradient-primary cursor-pointer rounded-full px-4 py-1.5 text-xs font-semibold text-white"
              >
                Agregar ventana
              </button>
            </div>

            <div className="grid gap-2 md:grid-cols-2">
              {(calendar?.windows ?? []).map((w) => (
                <div
                  key={w.id}
                  className={`flex items-center justify-between rounded-xl border px-3 py-2 text-xs ${
                    w.window_type === "blackout"
                      ? "border-red-200 bg-red-50/60"
                      : "border-emerald-200 bg-emerald-50/50"
                  }`}
                >
                  <div>
                    <span className="font-semibold text-slate-900">{w.name}</span>
                    <span className="ml-2 rounded-full bg-white px-2 py-0.5 text-[10px] font-bold">
                      {w.window_type === "blackout" ? "Congelamiento" : "Mantenimiento"}
                    </span>
                    <p className="text-[10px] text-slate-600">
                      {new Date(w.start_at).toLocaleString()} →{" "}
                      {new Date(w.end_at).toLocaleString()}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => handleDeleteWindow(w.id)}
                    className="cursor-pointer text-slate-400 hover:text-red-600"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
            </div>
          </div>

          {/* Scheduled changes */}
          <div className="space-y-2 rounded-2xl border border-slate-200 bg-white p-4">
            <h3 className="text-xs font-semibold text-slate-800">
              Cambios Programados en Calendario ({calendar?.scheduled_changes.length ?? 0})
            </h3>
            {(calendar?.scheduled_changes ?? []).length === 0 ? (
              <p className="text-xs text-slate-400">No hay cambios programados todavía.</p>
            ) : (
              <div className="space-y-2">
                {(calendar?.scheduled_changes ?? []).map((sc) => (
                  <div
                    key={sc.id}
                    className={`rounded-xl border p-3 text-xs ${
                      sc.has_conflicts
                        ? "border-red-300 bg-red-50/40"
                        : "border-slate-200 bg-slate-50/40"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span className="font-mono font-bold text-violet-700">
                          {sc.change_number}
                        </span>
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${
                            TYPE_STYLES[sc.change_type] ?? "bg-slate-100"
                          }`}
                        >
                          {sc.change_type}
                        </span>
                        <span className="font-semibold text-slate-900">{sc.title}</span>
                      </div>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                          STATUS_STYLES[sc.status] ?? "bg-slate-100"
                        }`}
                      >
                        {sc.status_label}
                      </span>
                    </div>
                    <p className="mt-1 text-[11px] text-slate-600">
                      Ventana: {new Date(sc.scheduled_start).toLocaleString()} →{" "}
                      {new Date(sc.scheduled_end).toLocaleString()}
                    </p>
                    {sc.assets.length > 0 && (
                      <div className="mt-1.5 flex flex-wrap gap-1">
                        {sc.assets.map((a) => (
                          <span
                            key={a.id}
                            className="rounded bg-white px-2 py-0.5 text-[10px] text-slate-700 ring-1 ring-slate-200"
                          >
                            CI: {a.asset_tag} ({a.name})
                          </span>
                        ))}
                      </div>
                    )}
                    {sc.has_conflicts && (
                      <div className="mt-2 flex items-center gap-1.5 text-[11px] font-semibold text-red-700">
                        <AlertOctagon className="h-3.5 w-3.5" />
                        Conflicto detectado:{" "}
                        {sc.conflicts.asset_conflicts
                          .map((c) => `${c.change_number} en ${c.asset_tag}`)
                          .join(", ") || "ventana bloqueada/no autorizada"}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {tab === "list" && (
        <>
          <div className="flex flex-wrap gap-1.5">
            {[
              { code: "all", label: "Todos los tipos" },
              { code: "estandar", label: "Estándar" },
              { code: "normal", label: "Normal" },
              { code: "emergencia", label: "Emergencia" },
            ].map((f) => (
              <button
                key={f.code}
                type="button"
                onClick={() => setTypeFilter(f.code)}
                className={`cursor-pointer rounded-full px-3 py-1 text-xs font-semibold ${
                  typeFilter === f.code
                    ? "bg-violet-600 text-white"
                    : "border border-slate-200 bg-white text-slate-600"
                }`}
              >
                {f.label}
              </button>
            ))}
          </div>

          {showCreate && (
            <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
              <h3 className="text-xs font-semibold text-slate-800">
                Crear Solicitud de Cambio (RFC)
              </h3>
              <div className="grid gap-2 md:grid-cols-3">
                <input
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  placeholder="Título del cambio"
                  className="rounded-xl border border-slate-200 px-3 py-2 text-xs md:col-span-2"
                />
                <select
                  value={newType}
                  onChange={(e) =>
                    setNewType(e.target.value as "estandar" | "normal" | "emergencia")
                  }
                  className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs"
                >
                  <option value="estandar">Estándar (pre-aprobado)</option>
                  <option value="normal">Normal (requiere CAB)</option>
                  <option value="emergencia">Emergencia (ECAB rápido)</option>
                </select>
              </div>
              <textarea
                rows={2}
                value={newDesc}
                onChange={(e) => setNewDesc(e.target.value)}
                placeholder="Descripción y justificación del cambio..."
                className="w-full rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
              />
              <div className="grid gap-2 md:grid-cols-2">
                <textarea
                  rows={2}
                  value={newImpl}
                  onChange={(e) => setNewImpl(e.target.value)}
                  placeholder="Plan de implementación *"
                  className="w-full rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
                />
                <textarea
                  rows={2}
                  value={newRollback}
                  onChange={(e) => setNewRollback(e.target.value)}
                  placeholder="Plan de reversión / rollback *"
                  className="w-full rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
                />
              </div>
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowCreate(false)}
                  className="cursor-pointer rounded-full border border-slate-200 px-4 py-1.5 text-xs font-semibold text-slate-600"
                >
                  Cancelar
                </button>
                <button
                  type="button"
                  onClick={handleCreateChange}
                  className="gradient-primary cursor-pointer rounded-full px-5 py-1.5 text-xs font-semibold text-white"
                >
                  Crear Cambio
                </button>
              </div>
            </div>
          )}

          <div className="grid gap-5 lg:grid-cols-5">
            <div className="space-y-2 lg:col-span-2">
              {changes.length === 0 ? (
                <div className="rounded-2xl border border-slate-200 bg-white p-6 text-center text-xs text-slate-400">
                  No hay cambios registrados.
                </div>
              ) : (
                changes.map((c) => (
                  <button
                    key={c.id}
                    type="button"
                    onClick={() => loadDetail(c.id)}
                    className={`w-full cursor-pointer rounded-2xl border p-3.5 text-left transition ${
                      selected?.id === c.id
                        ? "border-violet-500 bg-violet-50/30"
                        : "border-slate-200 bg-white hover:border-slate-300"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5">
                        <span className="font-mono text-xs font-bold text-violet-700">
                          {c.change_number}
                        </span>
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${
                            TYPE_STYLES[c.change_type] ?? "bg-slate-100"
                          }`}
                        >
                          {c.change_type}
                        </span>
                      </div>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                          STATUS_STYLES[c.status] ?? "bg-slate-100"
                        }`}
                      >
                        {c.status_label}
                      </span>
                    </div>
                    <p className="mt-1 text-xs font-semibold text-slate-900">{c.title}</p>
                    <p className="mt-1 text-[10px] text-slate-500">
                      Tickets: {c.linked_ticket_count} · Activos CMDB: {c.linked_asset_count}
                    </p>
                  </button>
                ))
              )}
            </div>

            <div className="lg:col-span-3">
              {!selected ? (
                <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-xs text-slate-400">
                  Selecciona un cambio para ver su flujo, evaluarlo, aprobarlo en CAB o
                  programarlo.
                </div>
              ) : (
                <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-xs font-bold text-violet-700">
                        {selected.change_number}
                      </span>
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold uppercase ${
                          TYPE_STYLES[selected.change_type] ?? "bg-slate-100"
                        }`}
                      >
                        {selected.change_type_label}
                      </span>
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold ${
                          STATUS_STYLES[selected.status] ?? "bg-slate-100"
                        }`}
                      >
                        {selected.status_label}
                      </span>
                    </div>
                    <h3 className="mt-1 text-sm font-bold text-slate-900">{selected.title}</h3>
                    <div className="mt-2 grid gap-2 rounded-xl bg-slate-50 p-3 text-[11px] text-slate-700 md:grid-cols-2">
                      <div>
                        <p className="font-semibold text-slate-800">Plan de implementación</p>
                        <p>{selected.implementation_plan}</p>
                      </div>
                      <div>
                        <p className="font-semibold text-slate-800">Plan de reversión</p>
                        <p>{selected.rollback_plan}</p>
                      </div>
                    </div>
                  </div>

                  {selected.rejection_reason && (
                    <div className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">
                      <strong>Rechazado por CAB:</strong> {selected.rejection_reason}
                    </div>
                  )}

                  {/* Evaluation + Schedule + PIR fields */}
                  <div className="space-y-2.5 rounded-xl border border-slate-200 p-3 text-xs">
                    <div className="grid gap-2 md:grid-cols-2">
                      <div>
                        <label className="mb-1 block text-[11px] font-medium text-slate-600">
                          Nivel de riesgo
                        </label>
                        <select
                          value={editRisk}
                          onChange={(e) =>
                            setEditRisk(e.target.value as "bajo" | "medio" | "alto" | "critico")
                          }
                          className="w-full rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
                        >
                          <option value="bajo">Bajo</option>
                          <option value="medio">Medio</option>
                          <option value="alto">Alto</option>
                          <option value="critico">Crítico</option>
                        </select>
                      </div>
                      <div>
                        <label className="mb-1 block text-[11px] font-medium text-slate-600">
                          Nivel de impacto
                        </label>
                        <select
                          value={editImpact}
                          onChange={(e) =>
                            setEditImpact(e.target.value as "bajo" | "medio" | "alto")
                          }
                          className="w-full rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
                        >
                          <option value="bajo">Bajo</option>
                          <option value="medio">Medio</option>
                          <option value="alto">Alto</option>
                        </select>
                      </div>
                    </div>
                    <textarea
                      rows={2}
                      value={editAssessment}
                      onChange={(e) => setEditAssessment(e.target.value)}
                      placeholder="Evaluación de riesgo e impacto (obligatoria para pasar a CAB)..."
                      className="w-full rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
                    />
                    <div className="grid gap-2 md:grid-cols-2">
                      <div>
                        <label className="mb-1 block text-[11px] font-medium text-slate-600">
                          Inicio programado
                        </label>
                        <input
                          type="datetime-local"
                          value={editStart}
                          onChange={(e) => setEditStart(e.target.value)}
                          className="w-full rounded-xl border border-slate-200 px-2.5 py-1.5 text-xs"
                        />
                      </div>
                      <div>
                        <label className="mb-1 block text-[11px] font-medium text-slate-600">
                          Fin programado
                        </label>
                        <input
                          type="datetime-local"
                          value={editEnd}
                          onChange={(e) => setEditEnd(e.target.value)}
                          className="w-full rounded-xl border border-slate-200 px-2.5 py-1.5 text-xs"
                        />
                      </div>
                    </div>

                    {(selected.status === "revision_post" ||
                      selected.status === "implementacion" ||
                      selected.post_impl_review) && (
                      <div className="space-y-2 border-t border-slate-100 pt-2">
                        <div className="flex items-center justify-between">
                          <label className="text-[11px] font-semibold text-slate-700">
                            Revisión post-implementación (PIR)
                          </label>
                          <select
                            value={editPirResult}
                            onChange={(e) =>
                              setEditPirResult(
                                e.target.value as
                                  | "exitoso"
                                  | "exitoso_con_incidencias"
                                  | "revertido"
                                  | "fallido"
                              )
                            }
                            className="rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px]"
                          >
                            <option value="exitoso">Exitoso</option>
                            <option value="exitoso_con_incidencias">Exitoso con incidencias</option>
                            <option value="revertido">Revertido</option>
                            <option value="fallido">Fallido</option>
                          </select>
                        </div>
                        <textarea
                          rows={2}
                          value={editPir}
                          onChange={(e) => setEditPir(e.target.value)}
                          placeholder="Conclusiones y lecciones aprendidas post-implementación..."
                          className="w-full rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
                        />
                      </div>
                    )}

                    <div className="flex justify-end">
                      <button
                        type="button"
                        onClick={handleSaveDetail}
                        className="inline-flex cursor-pointer items-center gap-1 rounded-full border border-slate-200 px-3.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                      >
                        <Save className="h-3.5 w-3.5" /> Guardar cambios
                      </button>
                    </div>
                  </div>

                  {/* Conflict alert */}
                  {selected.conflicts?.has_conflicts && (
                    <div className="space-y-1.5 rounded-xl border border-red-200 bg-red-50 p-3 text-xs text-red-800">
                      <div className="flex items-center gap-1.5 font-semibold">
                        <ShieldAlert className="h-4 w-4" /> Conflicto de calendario / CMDB detectado
                      </div>
                      {selected.conflicts.asset_conflicts.map((c, idx) => (
                        <p key={idx} className="text-[11px]">
                          • Activo <strong>{c.asset_tag}</strong> ({c.asset_name}) coincide con{" "}
                          <strong>{c.change_number}</strong> ({c.change_title}).
                        </p>
                      ))}
                      {selected.conflicts.blackout_conflicts.map((b) => (
                        <p key={b.window_id} className="text-[11px]">
                          • Ventana de congelamiento activa: <strong>{b.name}</strong>.
                        </p>
                      ))}
                      {selected.conflicts.outside_maintenance_window && (
                        <p className="text-[11px]">
                          • El horario está fuera de las ventanas de mantenimiento autorizadas.
                        </p>
                      )}
                    </div>
                  )}

                  {/* CAB Decision panel */}
                  {selected.status === "aprobacion" && (
                    <div className="space-y-2 rounded-xl border border-indigo-200 bg-indigo-50/50 p-3 text-xs">
                      <p className="font-semibold text-indigo-950">
                        Decisión del CAB ({selected.approvals?.filter((a) => a.status === "approved").length ?? 0}
                        /{selected.workflow_config?.min_approvals_required ?? 1} aprobaciones)
                      </p>
                      <input
                        value={cabComment}
                        onChange={(e) => setCabComment(e.target.value)}
                        placeholder="Comentario de aprobación o motivo obligatorio de rechazo..."
                        className="w-full rounded-xl border border-indigo-200 bg-white px-3 py-1.5 text-xs"
                      />
                      <div className="flex gap-2">
                        <button
                          type="button"
                          onClick={() => handleCabDecision("approved")}
                          className="inline-flex cursor-pointer items-center gap-1 rounded-full bg-emerald-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
                        >
                          <ThumbsUp className="h-3.5 w-3.5" /> Aprobar (CAB)
                        </button>
                        <button
                          type="button"
                          onClick={() => handleCabDecision("rejected")}
                          className="inline-flex cursor-pointer items-center gap-1 rounded-full bg-red-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-red-700"
                        >
                          <ThumbsDown className="h-3.5 w-3.5" /> Rechazar con motivo
                        </button>
                      </div>
                    </div>
                  )}

                  {/* Transitions */}
                  <div className="space-y-2 rounded-xl border border-violet-100 bg-violet-50/40 p-3">
                    <p className="text-[11px] font-semibold text-violet-900">
                      Siguientes etapas ({selected.change_type_label})
                    </p>
                    {selected.workflow_config?.allow_conflict_override &&
                      (selected.available_transitions ?? []).some(
                        (t) => t.to_status === "programado"
                      ) && (
                        <label className="flex cursor-pointer items-center gap-2 text-[11px] text-rose-800">
                          <input
                            type="checkbox"
                            checked={overrideConflicts}
                            onChange={(e) => setOverrideConflicts(e.target.checked)}
                          />
                          Autorizar anulación de conflictos por cambio de emergencia
                        </label>
                      )}
                    <div className="flex flex-wrap gap-2">
                      {(selected.available_transitions ?? []).map((tr) => (
                        <button
                          key={tr.to_status}
                          type="button"
                          onClick={() => handleTransition(tr)}
                          className="gradient-primary cursor-pointer rounded-full px-4 py-1.5 text-xs font-semibold text-white"
                        >
                          {tr.label}
                        </button>
                      ))}
                    </div>
                  </div>

                  {/* Links: Tickets & CMDB Assets */}
                  <div className="grid gap-4 border-t border-slate-100 pt-3 md:grid-cols-2">
                    <div className="space-y-2">
                      <span className="inline-flex items-center gap-1 text-xs font-semibold text-slate-800">
                        <Link2 className="h-3.5 w-3.5 text-violet-600" />
                        Tickets vinculados ({selected.linked_tickets?.length ?? 0})
                      </span>
                      <div className="flex gap-1.5">
                        <select
                          value={linkTicketId}
                          onChange={(e) => setLinkTicketId(e.target.value)}
                          className="flex-1 rounded-xl border border-slate-200 bg-white px-2 py-1 text-[11px]"
                        >
                          <option value="">Vincular ticket...</option>
                          {tickets.map((t) => (
                            <option key={t.id} value={t.id}>
                              {t.ticket_number} — {t.title}
                            </option>
                          ))}
                        </select>
                        <button
                          type="button"
                          onClick={handleLinkTicket}
                          className="cursor-pointer rounded-full border border-slate-200 px-2.5 py-1 text-[11px] font-semibold"
                        >
                          +
                        </button>
                      </div>
                      {(selected.linked_tickets ?? []).map((t) => (
                        <div
                          key={t.id}
                          className="flex items-center justify-between rounded-lg bg-slate-50 px-2.5 py-1 text-[11px]"
                        >
                          <span>
                            <strong className="font-mono text-violet-700">{t.ticket_number}</strong>{" "}
                            {t.title}
                          </span>
                          <button
                            type="button"
                            onClick={() => handleUnlinkTicket(t.id)}
                            className="cursor-pointer text-slate-400 hover:text-red-600"
                          >
                            <Unlink className="h-3 w-3" />
                          </button>
                        </div>
                      ))}
                    </div>

                    <div className="space-y-2">
                      <span className="inline-flex items-center gap-1 text-xs font-semibold text-slate-800">
                        <Database className="h-3.5 w-3.5 text-violet-600" />
                        Activos CMDB afectados ({selected.linked_assets?.length ?? 0})
                      </span>
                      <div className="flex gap-1.5">
                        <select
                          value={linkAssetId}
                          onChange={(e) => setLinkAssetId(e.target.value)}
                          className="flex-1 rounded-xl border border-slate-200 bg-white px-2 py-1 text-[11px]"
                        >
                          <option value="">Vincular activo CMDB...</option>
                          {assets.map((a) => (
                            <option key={a.id} value={a.id}>
                              {a.asset_tag} — {a.name}
                            </option>
                          ))}
                        </select>
                        <button
                          type="button"
                          onClick={handleLinkAsset}
                          className="cursor-pointer rounded-full border border-slate-200 px-2.5 py-1 text-[11px] font-semibold"
                        >
                          +
                        </button>
                      </div>
                      {(selected.linked_assets ?? []).map((a) => (
                        <div
                          key={a.id}
                          className="flex items-center justify-between rounded-lg bg-slate-50 px-2.5 py-1 text-[11px]"
                        >
                          <span>
                            <strong className="font-mono text-indigo-700">{a.asset_tag}</strong>{" "}
                            {a.name}
                          </span>
                          <button
                            type="button"
                            onClick={() => handleUnlinkAsset(a.id)}
                            className="cursor-pointer text-slate-400 hover:text-red-600"
                          >
                            <Unlink className="h-3 w-3" />
                          </button>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
