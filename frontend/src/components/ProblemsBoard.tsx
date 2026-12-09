import { useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Link2,
  Plus,
  Save,
  Sparkles,
  Unlink,
} from "lucide-react";
import { apiFetch } from "../lib/api";

interface ProblemTransitionOption {
  to_status: string;
  to_status_label: string;
  label: string;
  required_fields: Array<{ key: string; label: string }>;
}

interface LinkedTicketSummary {
  id: string;
  ticket_number: string;
  title: string;
  status_code: string;
  priority_code: string;
}

interface ProblemItem {
  id: string;
  problem_number: string;
  title: string;
  description: string | null;
  priority_code: string;
  impact: string | null;
  root_cause: string | null;
  workaround: string | null;
  known_error_code: string | null;
  solution: string | null;
  status: string;
  status_label: string;
  assignee_id: string | null;
  assignee_name: string | null;
  support_group_id: string | null;
  support_group_name: string | null;
  linked_incident_count: number;
  created_at: string;
  available_transitions?: ProblemTransitionOption[];
  linked_tickets?: LinkedTicketSummary[];
}

const STEPS = [
  { code: "registrado", label: "Registrado" },
  { code: "investigando", label: "Investigando" },
  { code: "causa_raiz_conocida", label: "Causa raíz conocida" },
  { code: "resuelto", label: "Resuelto" },
  { code: "cerrado", label: "Cerrado" },
];

const STATUS_BADGES: Record<string, string> = {
  registrado: "bg-slate-100 text-slate-700",
  investigando: "bg-amber-100 text-amber-800",
  causa_raiz_conocida: "bg-indigo-100 text-indigo-800",
  resuelto: "bg-emerald-100 text-emerald-800",
  cerrado: "bg-slate-200 text-slate-600",
};

export function ProblemsBoard({ catalogId, token }: { catalogId: string; token: string }) {
  const [problems, setProblems] = useState<ProblemItem[]>([]);
  const [selected, setSelected] = useState<ProblemItem | null>(null);
  const [statusFilter, setStatusFilter] = useState("all");
  const [showCreate, setShowCreate] = useState(false);

  const [tickets, setTickets] = useState<LinkedTicketSummary[]>([]);
  const [users, setUsers] = useState<Array<{ id: string; display_name: string }>>([]);
  const [groups, setGroups] = useState<Array<{ id: string; name: string }>>([]);

  // Create form
  const [newTitle, setNewTitle] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [newPrio, setNewPrio] = useState("media");
  const [newImpact, setNewImpact] = useState<"alto" | "medio" | "bajo">("medio");
  const [newGroupId, setNewGroupId] = useState("");
  const [newAssigneeId, setNewAssigneeId] = useState("");

  // Detail editable fields
  const [editRootCause, setEditRootCause] = useState("");
  const [editWorkaround, setEditWorkaround] = useState("");
  const [editSolution, setEditSolution] = useState("");
  const [linkTicketId, setLinkTicketId] = useState("");
  const [resolveLinkedOnFinish, setResolveLinkedOnFinish] = useState(true);

  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadDetail = async (id: string) => {
    try {
      const detail = await apiFetch<ProblemItem>(`/api/v1/problems/${id}`, token);
      setSelected(detail);
      setEditRootCause(detail.root_cause ?? "");
      setEditWorkaround(detail.workaround ?? "");
      setEditSolution(detail.solution ?? "");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando detalle del problema");
    }
  };

  const loadList = async (filter = statusFilter) => {
    try {
      const qs = filter !== "all" ? `?status_filter=${filter}` : "";
      const rows = await apiFetch<ProblemItem[]>(
        `/api/v1/catalogs/${catalogId}/problems${qs}`,
        token
      );
      setProblems(rows);
      if (selected) {
        const still = rows.find((r) => r.id === selected.id);
        if (still) {
          loadDetail(still.id);
        } else {
          setSelected(rows[0] ?? null);
        }
      } else if (rows.length > 0) {
        loadDetail(rows[0].id);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando problemas");
    }
  };

  useEffect(() => {
    loadList(statusFilter);
  }, [catalogId, token, statusFilter]);

  useEffect(() => {
    apiFetch<LinkedTicketSummary[]>(`/api/v1/catalogs/${catalogId}/tickets`, token)
      .then(setTickets)
      .catch(() => null);
    apiFetch<Array<{ id: string; display_name: string }>>("/api/v1/rbac/users", token)
      .then(setUsers)
      .catch(() => null);
    apiFetch<Array<{ id: string; name: string }>>(`/api/v1/catalogs/${catalogId}/groups`, token)
      .then(setGroups)
      .catch(() => null);
  }, [catalogId, token]);

  const handleCreate = async () => {
    if (!newTitle.trim()) return;
    setError(null);
    setMsg(null);
    try {
      const created = await apiFetch<ProblemItem>(
        `/api/v1/catalogs/${catalogId}/problems`,
        token,
        {
          method: "POST",
          body: JSON.stringify({
            title: newTitle.trim(),
            description: newDesc.trim() || null,
            priority_code: newPrio,
            impact: newImpact,
            support_group_id: newGroupId || null,
            assignee_id: newAssigneeId || null,
          }),
        }
      );
      setNewTitle("");
      setNewDesc("");
      setShowCreate(false);
      setMsg(`Problema ${created.problem_number} registrado.`);
      await loadList();
      await loadDetail(created.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error creando problema");
    }
  };

  const handleSaveFields = async () => {
    if (!selected) return;
    setError(null);
    setMsg(null);
    try {
      const updated = await apiFetch<ProblemItem>(`/api/v1/problems/${selected.id}`, token, {
        method: "PATCH",
        body: JSON.stringify({
          root_cause: editRootCause.trim() || null,
          workaround: editWorkaround.trim() || null,
          solution: editSolution.trim() || null,
        }),
      });
      setSelected(updated);
      setMsg("Análisis del problema guardado.");
      loadList();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error guardando problema");
    }
  };

  const handleTransition = async (tr: ProblemTransitionOption) => {
    if (!selected) return;
    setError(null);
    setMsg(null);
    try {
      const res = await apiFetch<
        ProblemItem & {
          bulk_resolution?: { resolved_count: number; resolved_tickets: string[] };
        }
      >(`/api/v1/problems/${selected.id}/transition`, token, {
        method: "POST",
        body: JSON.stringify({
          status: tr.to_status,
          root_cause: editRootCause.trim() || null,
          workaround: editWorkaround.trim() || null,
          solution: editSolution.trim() || null,
          resolve_linked_incidents: tr.to_status === "resuelto" && resolveLinkedOnFinish,
        }),
      });
      setSelected(res);
      if (res.bulk_resolution) {
        setMsg(
          `Problema movido a '${res.status_label}'. Se resolvieron en masa ${res.bulk_resolution.resolved_count} incidente(s) vinculado(s).`
        );
      } else {
        setMsg(`Estado actualizado a '${res.status_label}'.`);
      }
      loadList();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Transición no permitida");
    }
  };

  const handleLinkTicket = async () => {
    if (!selected || !linkTicketId) return;
    setError(null);
    try {
      const updated = await apiFetch<ProblemItem>(
        `/api/v1/problems/${selected.id}/tickets/${linkTicketId}`,
        token,
        { method: "POST" }
      );
      setSelected(updated);
      setLinkTicketId("");
      setMsg("Incidente vinculado al problema.");
      loadList();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error vinculando incidente");
    }
  };

  const handleUnlinkTicket = async (tid: string) => {
    if (!selected) return;
    setError(null);
    try {
      const updated = await apiFetch<ProblemItem>(
        `/api/v1/problems/${selected.id}/tickets/${tid}`,
        token,
        { method: "DELETE" }
      );
      setSelected(updated);
      loadList();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error desvinculando incidente");
    }
  };

  const handleBulkResolve = async () => {
    if (!selected) return;
    setError(null);
    setMsg(null);
    try {
      const res = await apiFetch<{
        resolved_count: number;
        resolved_tickets: string[];
        skipped_count: number;
      }>(`/api/v1/problems/${selected.id}/resolve-incidents`, token, {
        method: "POST",
        body: JSON.stringify({
          solution_override: editSolution.trim() || null,
          root_cause_override: editRootCause.trim() || null,
        }),
      });
      setMsg(
        `Resolución masiva completada: ${res.resolved_count} incidente(s) resuelto(s) (${res.skipped_count} omitido(s)).`
      );
      loadDetail(selected.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error resolviendo incidentes en masa");
    }
  };

  const openLinkedCount = (selected?.linked_tickets ?? []).filter(
    (t) => !["resuelto", "cerrado", "cancelado"].includes(t.status_code)
  ).length;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">
            Gestión de Problemas y Errores Conocidos
          </h2>
          <p className="text-xs text-slate-500">
            Ciclo ITIL completo: Registrado → Investigando → Causa raíz conocida → Resuelto →
            Cerrado.
          </p>
        </div>
        <button
          type="button"
          onClick={() => setShowCreate(!showCreate)}
          className="gradient-primary inline-flex cursor-pointer items-center gap-2 rounded-full px-5 py-2 text-xs font-semibold text-white"
        >
          <Plus className="h-4 w-4" /> Nuevo Problema
        </button>
      </div>

      {/* Filter pills */}
      <div className="flex flex-wrap gap-1.5">
        {[{ code: "all", label: "Todos" }, ...STEPS].map((s) => (
          <button
            key={s.code}
            type="button"
            onClick={() => setStatusFilter(s.code)}
            className={`cursor-pointer rounded-full px-3 py-1 text-xs font-semibold transition ${
              statusFilter === s.code
                ? "bg-slate-900 text-white"
                : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
            }`}
          >
            {s.label}
          </button>
        ))}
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

      {showCreate && (
        <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
          <h3 className="text-xs font-semibold text-slate-800">Registrar Nuevo Problema</h3>
          <input
            value={newTitle}
            onChange={(e) => setNewTitle(e.target.value)}
            placeholder="Título del problema (ej. Caídas intermitentes en VPN corporativa)"
            className="w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
          />
          <textarea
            rows={2}
            value={newDesc}
            onChange={(e) => setNewDesc(e.target.value)}
            placeholder="Síntomas observados y alcance..."
            className="w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
          />
          <div className="grid gap-2 md:grid-cols-4">
            <select
              value={newPrio}
              onChange={(e) => setNewPrio(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="critica">Prioridad: Crítica</option>
              <option value="alta">Prioridad: Alta</option>
              <option value="media">Prioridad: Media</option>
              <option value="baja">Prioridad: Baja</option>
            </select>
            <select
              value={newImpact}
              onChange={(e) => setNewImpact(e.target.value as "alto" | "medio" | "bajo")}
              className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="alto">Impacto: Alto</option>
              <option value="medio">Impacto: Medio</option>
              <option value="bajo">Impacto: Bajo</option>
            </select>
            <select
              value={newGroupId}
              onChange={(e) => setNewGroupId(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="">Grupo responsable (opcional)</option>
              {groups.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.name}
                </option>
              ))}
            </select>
            <select
              value={newAssigneeId}
              onChange={(e) => setNewAssigneeId(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="">Agente responsable (opcional)</option>
              {users.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.display_name}
                </option>
              ))}
            </select>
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
              onClick={handleCreate}
              className="gradient-primary cursor-pointer rounded-full px-5 py-1.5 text-xs font-semibold text-white"
            >
              Registrar Problema
            </button>
          </div>
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-5">
        {/* Left list */}
        <div className="space-y-2 lg:col-span-2">
          {problems.length === 0 ? (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 text-center text-xs text-slate-400">
              No hay problemas en esta vista.
            </div>
          ) : (
            problems.map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => loadDetail(p.id)}
                className={`w-full cursor-pointer rounded-2xl border p-3.5 text-left transition ${
                  selected?.id === p.id
                    ? "border-violet-500 bg-violet-50/30"
                    : "border-slate-200 bg-white hover:border-slate-300"
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <span className="font-mono text-xs font-bold text-violet-700">
                      {p.problem_number}
                    </span>
                    {p.known_error_code && (
                      <span className="rounded bg-indigo-100 px-1.5 py-0.5 font-mono text-[10px] font-bold text-indigo-800">
                        {p.known_error_code}
                      </span>
                    )}
                  </div>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                      STATUS_BADGES[p.status] ?? "bg-slate-100 text-slate-700"
                    }`}
                  >
                    {p.status_label}
                  </span>
                </div>
                <p className="mt-1 text-xs font-semibold text-slate-900">{p.title}</p>
                <div className="mt-1.5 flex items-center gap-2 text-[10px] text-slate-500">
                  <span>Incidentes vinculados: {p.linked_incident_count}</span>
                  {p.assignee_name && <span>· {p.assignee_name}</span>}
                </div>
              </button>
            ))
          )}
        </div>

        {/* Right detail */}
        <div className="lg:col-span-3">
          {!selected ? (
            <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-xs text-slate-400">
              Selecciona un problema para gestionar su ciclo de vida y resolver incidentes
              vinculados.
            </div>
          ) : (
            <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-xs font-bold text-violet-700">
                      {selected.problem_number}
                    </span>
                    {selected.known_error_code && (
                      <span className="rounded bg-indigo-100 px-2 py-0.5 font-mono text-[10px] font-bold text-indigo-800">
                        Error conocido: {selected.known_error_code}
                      </span>
                    )}
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold ${
                        STATUS_BADGES[selected.status] ?? "bg-slate-100"
                      }`}
                    >
                      {selected.status_label}
                    </span>
                  </div>
                  <h3 className="mt-1 text-sm font-bold text-slate-900">{selected.title}</h3>
                  {selected.description && (
                    <p className="mt-1 text-xs text-slate-600">{selected.description}</p>
                  )}
                </div>
              </div>

              {/* Stepper */}
              <div className="flex flex-wrap items-center gap-1.5 rounded-xl bg-slate-50 p-2.5 text-[10px]">
                {STEPS.map((st, idx) => {
                  const activeIdx = STEPS.findIndex((x) => x.code === selected.status);
                  const done = idx < activeIdx;
                  const current = idx === activeIdx;
                  return (
                    <span
                      key={st.code}
                      className={`rounded-full px-2.5 py-1 font-semibold ${
                        current
                          ? "bg-violet-600 text-white"
                          : done
                          ? "bg-emerald-100 text-emerald-800"
                          : "bg-white text-slate-400 ring-1 ring-slate-200"
                      }`}
                    >
                      {idx + 1}. {st.label}
                    </span>
                  );
                })}
              </div>

              {/* Analysis fields */}
              <div className="space-y-2.5">
                <div>
                  <label className="mb-1 block text-[11px] font-semibold text-slate-700">
                    Causa raíz
                  </label>
                  <textarea
                    rows={2}
                    value={editRootCause}
                    onChange={(e) => setEditRootCause(e.target.value)}
                    placeholder="Describe el origen técnico del problema..."
                    className="w-full rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11px] font-semibold text-slate-700">
                    Workaround (solución temporal documentada)
                  </label>
                  <textarea
                    rows={2}
                    value={editWorkaround}
                    onChange={(e) => setEditWorkaround(e.target.value)}
                    placeholder="Pasos temporales para mitigar el impacto mientras se resuelve..."
                    className="w-full rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11px] font-semibold text-slate-700">
                    Solución permanente
                  </label>
                  <textarea
                    rows={2}
                    value={editSolution}
                    onChange={(e) => setEditSolution(e.target.value)}
                    placeholder="Acción definitiva aplicada para erradicar la causa raíz..."
                    className="w-full rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
                  />
                </div>
                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={handleSaveFields}
                    className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-slate-200 px-3.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                  >
                    <Save className="h-3.5 w-3.5" /> Guardar análisis
                  </button>
                </div>
              </div>

              {/* Lifecycle actions */}
              <div className="space-y-2 rounded-xl border border-violet-100 bg-violet-50/40 p-3">
                <p className="text-[11px] font-semibold text-violet-900">Avanzar ciclo de vida</p>
                {openLinkedCount > 0 &&
                  (selected.available_transitions ?? []).some((t) => t.to_status === "resuelto") && (
                    <label className="flex cursor-pointer items-center gap-2 text-xs text-violet-900">
                      <input
                        type="checkbox"
                        checked={resolveLinkedOnFinish}
                        onChange={(e) => setResolveLinkedOnFinish(e.target.checked)}
                      />
                      <span>
                        Al resolver el problema, resolver automáticamente en masa los{" "}
                        <strong>{openLinkedCount}</strong> incidente(s) vinculado(s) abiertos
                      </span>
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

              {/* Linked incidents */}
              <div className="space-y-2 border-t border-slate-100 pt-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-800">
                    <Link2 className="h-3.5 w-3.5 text-violet-600" />
                    Incidentes vinculados ({selected.linked_tickets?.length ?? 0})
                  </span>
                  {openLinkedCount > 0 && (
                    <button
                      type="button"
                      onClick={handleBulkResolve}
                      className="inline-flex cursor-pointer items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-100"
                    >
                      <Sparkles className="h-3 w-3" /> Resolver {openLinkedCount} en masa
                    </button>
                  )}
                </div>

                <div className="flex gap-2">
                  <select
                    value={linkTicketId}
                    onChange={(e) => setLinkTicketId(e.target.value)}
                    className="flex-1 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
                  >
                    <option value="">Seleccionar incidente para vincular...</option>
                    {tickets
                      .filter(
                        (t) => !(selected.linked_tickets ?? []).some((lt) => lt.id === t.id)
                      )
                      .map((t) => (
                        <option key={t.id} value={t.id}>
                          {t.ticket_number} — {t.title} ({t.status_code})
                        </option>
                      ))}
                  </select>
                  <button
                    type="button"
                    onClick={handleLinkTicket}
                    className="cursor-pointer rounded-full border border-slate-200 px-3.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                  >
                    Vincular
                  </button>
                </div>

                {(selected.linked_tickets ?? []).length === 0 ? (
                  <p className="text-[11px] text-slate-400">Sin incidentes vinculados.</p>
                ) : (
                  <div className="space-y-1.5">
                    {(selected.linked_tickets ?? []).map((t) => (
                      <div
                        key={t.id}
                        className="flex items-center justify-between rounded-xl border border-slate-100 bg-slate-50/70 px-3 py-1.5 text-xs"
                      >
                        <div className="flex items-center gap-2">
                          <AlertTriangle className="h-3.5 w-3.5 text-amber-500" />
                          <span className="font-mono font-semibold text-violet-700">
                            {t.ticket_number}
                          </span>
                          <span className="text-slate-700">{t.title}</span>
                          <span className="rounded-full bg-white px-2 py-0.5 text-[10px] text-slate-600 ring-1 ring-slate-200">
                            {t.status_code}
                          </span>
                        </div>
                        <button
                          type="button"
                          onClick={() => handleUnlinkTicket(t.id)}
                          className="cursor-pointer text-slate-400 hover:text-red-600"
                          title="Desvincular incidente"
                        >
                          <Unlink className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
