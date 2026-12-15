import { useEffect, useState } from "react";
import {
  CheckSquare,
  Clock,
  GitMerge,
  Link2,
  Plus,
  Star,
  Trash2,
} from "lucide-react";
import { apiFetch } from "../lib/api";

interface TaskItem {
  id: string;
  title: string;
  status: "pendiente" | "en_progreso" | "completada" | "cancelada";
  assignee_id: string | null;
  assignee_name: string | null;
}

interface WorklogBundle {
  total_minutes: number;
  by_agent: Array<{ agent_id: string; agent_name: string; total_minutes: number }>;
  entries: Array<{
    id: string;
    agent_name: string;
    minutes_spent: number;
    description: string;
    is_billable: boolean;
    worked_at: string;
  }>;
}

interface RelationsBundle {
  parent: { id: string; ticket_number: string; title: string; status_code: string } | null;
  merged_into: { id: string; ticket_number: string; title: string; status_code: string } | null;
  children: Array<{ id: string; ticket_number: string; title: string; status_code: string }>;
  relations: Array<{
    id: string;
    relation_type: string;
    display_label?: string;
    direction?: "outgoing" | "incoming";
    notes?: string | null;
    ticket_id: string;
    ticket_number: string;
    title: string;
    status_code: string;
    priority_code?: string;
    support_group_name?: string | null;
  }>;
}

const RELATION_TYPE_OPTIONS: Array<{
  value: "depends_on" | "blocks" | "caused_by" | "duplicate_of" | "related";
  label: string;
  badgeClass: string;
}> = [
  {
    value: "depends_on",
    label: "Depende de (otra área / departamento)",
    badgeClass: "bg-amber-100 text-amber-900",
  },
  {
    value: "blocks",
    label: "Bloquea a (requerido por otro ticket)",
    badgeClass: "bg-orange-100 text-orange-900",
  },
  {
    value: "caused_by",
    label: "Causado por",
    badgeClass: "bg-red-100 text-red-800",
  },
  {
    value: "duplicate_of",
    label: "Duplicado de (solo referencia)",
    badgeClass: "bg-rose-100 text-rose-800",
  },
  {
    value: "related",
    label: "Relacionado con",
    badgeClass: "bg-indigo-100 text-indigo-800",
  },
];

function relationBadgeClass(relType: string): string {
  const found = RELATION_TYPE_OPTIONS.find((o) => o.value === relType);
  return found ? found.badgeClass : "bg-slate-100 text-slate-700";
}

interface CsatInfo {
  config: {
    enabled: boolean;
    scale_max: number;
    question_text: string;
    comment_prompt: string;
  };
  eligible: boolean;
  response: {
    id: string;
    score: number;
    scale_max: number;
    comment: string | null;
    submitted_at: string;
  } | null;
}

interface TicketProductivityPanelProps {
  ticketId: string;
  token: string;
  allTickets: Array<{
    id: string;
    ticket_number: string;
    title: string;
    support_group_name?: string | null;
  }>;
  users: Array<{ id: string; display_name: string }>;
  initialSubTab?: "tasks" | "worklog" | "links" | "csat";
  onSelectTicket?: (ticketId: string) => void;
  onTicketMutated: () => void;
}

export function TicketProductivityPanel({
  ticketId,
  token,
  allTickets,
  users,
  initialSubTab,
  onSelectTicket,
  onTicketMutated,
}: TicketProductivityPanelProps) {
  const [subTab, setSubTab] = useState<"tasks" | "worklog" | "links" | "csat">(
    initialSubTab ?? "tasks"
  );

  useEffect(() => {
    if (initialSubTab) setSubTab(initialSubTab);
  }, [initialSubTab]);
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [worklogs, setWorklogs] = useState<WorklogBundle | null>(null);
  const [rels, setRels] = useState<RelationsBundle | null>(null);
  const [csat, setCsat] = useState<CsatInfo | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  // Task form
  const [newTaskTitle, setNewTaskTitle] = useState("");
  const [newTaskAssignee, setNewTaskAssignee] = useState("");

  // Worklog form
  const [wlMinutes, setWlMinutes] = useState("30");
  const [wlDesc, setWlDesc] = useState("");
  const [wlBillable, setWlBillable] = useState(false);

  // Relations & merge
  const [parentPick, setParentPick] = useState("");
  const [relPick, setRelPick] = useState("");
  const [relType, setRelType] = useState<
    "depends_on" | "blocks" | "caused_by" | "duplicate_of" | "related"
  >("depends_on");
  const [relNotes, setRelNotes] = useState("");
  const [mergeTargetId, setMergeTargetId] = useState("");
  const [mergeReason, setMergeReason] = useState("");

  // CSAT
  const [csatScore, setCsatScore] = useState<number>(0);
  const [csatComment, setCsatComment] = useState("");

  const loadAll = async () => {
    try {
      const [tRows, wlData, relData, csatData] = await Promise.all([
        apiFetch<TaskItem[]>(`/api/v1/tickets/${ticketId}/tasks`, token),
        apiFetch<WorklogBundle>(`/api/v1/tickets/${ticketId}/worklogs`, token),
        apiFetch<RelationsBundle>(`/api/v1/tickets/${ticketId}/relations`, token),
        apiFetch<CsatInfo>(`/api/v1/tickets/${ticketId}/csat`, token),
      ]);
      setTasks(tRows);
      setWorklogs(wlData);
      setRels(relData);
      setParentPick(relData.parent?.id ?? "");
      setCsat(csatData);
    } catch {
      // ignore background load error
    }
  };

  useEffect(() => {
    setNotice(null);
    setErr(null);
    loadAll();
  }, [ticketId, token]);

  const handleAddTask = async () => {
    if (!newTaskTitle.trim()) return;
    setErr(null);
    try {
      await apiFetch(`/api/v1/tickets/${ticketId}/tasks`, token, {
        method: "POST",
        body: JSON.stringify({
          title: newTaskTitle.trim(),
          assignee_id: newTaskAssignee || null,
        }),
      });
      setNewTaskTitle("");
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Error creando tarea");
    }
  };

  const handleToggleTask = async (task: TaskItem) => {
    const nextStatus = task.status === "completada" ? "pendiente" : "completada";
    await apiFetch(`/api/v1/tickets/${ticketId}/tasks/${task.id}`, token, {
      method: "PATCH",
      body: JSON.stringify({ status: nextStatus }),
    });
    await loadAll();
  };

  const handleDeleteTask = async (id: string) => {
    await apiFetch(`/api/v1/tickets/${ticketId}/tasks/${id}`, token, { method: "DELETE" });
    await loadAll();
  };

  const handleAddWorklog = async () => {
    const mins = Number(wlMinutes);
    if (!mins || mins < 1 || !wlDesc.trim()) return;
    setErr(null);
    try {
      await apiFetch(`/api/v1/tickets/${ticketId}/worklogs`, token, {
        method: "POST",
        body: JSON.stringify({
          minutes_spent: mins,
          description: wlDesc.trim(),
          is_billable: wlBillable,
        }),
      });
      setWlDesc("");
      setNotice(`Registrados ${mins} minutos de trabajo.`);
      await loadAll();
      onTicketMutated();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Error registrando tiempo");
    }
  };

  const handleDeleteWorklog = async (id: string) => {
    await apiFetch(`/api/v1/tickets/${ticketId}/worklogs/${id}`, token, { method: "DELETE" });
    await loadAll();
    onTicketMutated();
  };

  const handleSetParent = async () => {
    setErr(null);
    try {
      await apiFetch(`/api/v1/tickets/${ticketId}/parent`, token, {
        method: "PATCH",
        body: JSON.stringify({ parent_ticket_id: parentPick || null }),
      });
      setNotice("Relación padre/hijo actualizada.");
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Error asignando ticket padre");
    }
  };

  const handleAddRelation = async () => {
    if (!relPick) return;
    setErr(null);
    setNotice(null);
    try {
      await apiFetch(`/api/v1/tickets/${ticketId}/relations`, token, {
        method: "POST",
        body: JSON.stringify({
          target_ticket_id: relPick,
          relation_type: relType,
          notes: relNotes.trim() || null,
        }),
      });
      setRelPick("");
      setRelNotes("");
      setNotice("Vínculo entre tickets registrado.");
      await loadAll();
      onTicketMutated();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Error vinculando ticket");
    }
  };

  const handleDeleteRelation = async (relationId: string) => {
    setErr(null);
    try {
      await apiFetch(`/api/v1/tickets/${ticketId}/relations/${relationId}`, token, {
        method: "DELETE",
      });
      setNotice("Vínculo eliminado.");
      await loadAll();
      onTicketMutated();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Error eliminando vínculo");
    }
  };

  const handleMerge = async () => {
    if (!mergeTargetId || !mergeReason.trim()) {
      setErr("Selecciona el ticket principal e indica el motivo de fusión.");
      return;
    }
    setErr(null);
    try {
      await apiFetch(`/api/v1/tickets/${ticketId}/merge`, token, {
        method: "POST",
        body: JSON.stringify({
          target_ticket_id: mergeTargetId,
          reason: mergeReason.trim(),
        }),
      });
      setMergeReason("");
      setMergeTargetId("");
      setNotice("Ticket fusionado y cerrado como duplicado.");
      await loadAll();
      onTicketMutated();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Error fusionando duplicado");
    }
  };

  const handleSubmitCsat = async () => {
    if (!csatScore) return;
    setErr(null);
    try {
      await apiFetch(`/api/v1/tickets/${ticketId}/csat`, token, {
        method: "POST",
        body: JSON.stringify({ score: csatScore, comment: csatComment.trim() || null }),
      });
      setNotice("¡Gracias! Tu evaluación de satisfacción fue registrada.");
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Error enviando encuesta CSAT");
    }
  };

  const openTasksCount = tasks.filter(
    (t) => t.status === "pendiente" || t.status === "en_progreso"
  ).length;
  const otherTickets = allTickets.filter((t) => t.id !== ticketId);

  return (
    <div className="space-y-2.5 rounded-2xl border border-slate-200 bg-slate-50/40 p-3 text-xs">
      <div className="flex flex-wrap gap-1.5 border-b border-slate-200 pb-2">
        <button
          type="button"
          onClick={() => setSubTab("tasks")}
          className={`inline-flex cursor-pointer items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-semibold ${
            subTab === "tasks" ? "bg-slate-900 text-white" : "bg-white text-slate-600 ring-1 ring-slate-200"
          }`}
        >
          <CheckSquare className="h-3 w-3" /> Tareas ({openTasksCount}/{tasks.length})
        </button>
        <button
          type="button"
          onClick={() => setSubTab("worklog")}
          className={`inline-flex cursor-pointer items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-semibold ${
            subTab === "worklog"
              ? "bg-slate-900 text-white"
              : "bg-white text-slate-600 ring-1 ring-slate-200"
          }`}
        >
          <Clock className="h-3 w-3" /> Tiempo ({worklogs?.total_minutes ?? 0}m)
        </button>
        <button
          type="button"
          onClick={() => setSubTab("links")}
          className={`inline-flex cursor-pointer items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-semibold ${
            subTab === "links" ? "bg-slate-900 text-white" : "bg-white text-slate-600 ring-1 ring-slate-200"
          }`}
        >
          <Link2 className="h-3 w-3" /> Relaciones / Fusión
        </button>
        <button
          type="button"
          onClick={() => setSubTab("csat")}
          className={`inline-flex cursor-pointer items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-semibold ${
            subTab === "csat" ? "bg-slate-900 text-white" : "bg-white text-slate-600 ring-1 ring-slate-200"
          }`}
        >
          <Star className="h-3 w-3" /> CSAT {csat?.response ? `(${csat.response.score}/${csat.response.scale_max})` : ""}
        </button>
      </div>

      {err && <p className="rounded-lg bg-red-50 px-2.5 py-1.5 text-[11px] text-red-700">{err}</p>}
      {notice && (
        <p className="rounded-lg bg-emerald-50 px-2.5 py-1.5 text-[11px] text-emerald-800">
          {notice}
        </p>
      )}

      {/* TASKS TAB */}
      {subTab === "tasks" && (
        <div className="space-y-2">
          <div className="flex gap-1.5">
            <input
              value={newTaskTitle}
              onChange={(e) => setNewTaskTitle(e.target.value)}
              placeholder="Nueva tarea (ej. Validar respaldos)..."
              className="flex-1 rounded-xl border border-slate-200 bg-white px-2.5 py-1 text-xs"
            />
            <select
              value={newTaskAssignee}
              onChange={(e) => setNewTaskAssignee(e.target.value)}
              className="w-32 rounded-xl border border-slate-200 bg-white px-2 py-1 text-[11px]"
            >
              <option value="">Responsable...</option>
              {users.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.display_name}
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={handleAddTask}
              className="inline-flex cursor-pointer items-center gap-1 rounded-full bg-violet-600 px-3 py-1 text-[11px] font-semibold text-white"
            >
              <Plus className="h-3 w-3" />
            </button>
          </div>
          {tasks.length === 0 ? (
            <p className="text-[11px] text-slate-400">Sin subtareas registradas.</p>
          ) : (
            <div className="space-y-1">
              {tasks.map((t) => (
                <div
                  key={t.id}
                  className="flex items-center justify-between rounded-xl border border-slate-200 bg-white px-2.5 py-1.5"
                >
                  <label className="flex cursor-pointer items-center gap-2">
                    <input
                      type="checkbox"
                      checked={t.status === "completada"}
                      onChange={() => handleToggleTask(t)}
                    />
                    <span
                      className={
                        t.status === "completada" ? "text-slate-400 line-through" : "text-slate-800"
                      }
                    >
                      {t.title}
                    </span>
                    {t.assignee_name && (
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-500">
                        {t.assignee_name}
                      </span>
                    )}
                  </label>
                  <button
                    type="button"
                    onClick={() => handleDeleteTask(t.id)}
                    className="cursor-pointer text-slate-400 hover:text-red-600"
                  >
                    <Trash2 className="h-3 w-3" />
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* WORKLOG TAB */}
      {subTab === "worklog" && (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between rounded-xl bg-white px-3 py-2 ring-1 ring-slate-200">
            <span className="font-semibold text-slate-800">
              Total registrado: {worklogs?.total_minutes ?? 0} min (
              {((worklogs?.total_minutes ?? 0) / 60).toFixed(2)} h)
            </span>
            <div className="flex flex-wrap gap-1.5">
              {(worklogs?.by_agent ?? []).map((a) => (
                <span
                  key={a.agent_id}
                  className="rounded-full bg-violet-50 px-2 py-0.5 text-[10px] font-semibold text-violet-800"
                >
                  {a.agent_name}: {a.total_minutes}m
                </span>
              ))}
            </div>
          </div>
          <div className="flex flex-wrap gap-1.5">
            <input
              type="number"
              min={1}
              value={wlMinutes}
              onChange={(e) => setWlMinutes(e.target.value)}
              className="w-20 rounded-xl border border-slate-200 bg-white px-2.5 py-1 text-xs"
              placeholder="Min"
            />
            <input
              value={wlDesc}
              onChange={(e) => setWlDesc(e.target.value)}
              placeholder="Actividad realizada..."
              className="flex-1 rounded-xl border border-slate-200 bg-white px-2.5 py-1 text-xs"
            />
            <label className="flex cursor-pointer items-center gap-1 text-[11px] text-slate-600">
              <input
                type="checkbox"
                checked={wlBillable}
                onChange={(e) => setWlBillable(e.target.checked)}
              />
              Facturable
            </label>
            <button
              type="button"
              onClick={handleAddWorklog}
              className="cursor-pointer rounded-full bg-violet-600 px-3 py-1 text-[11px] font-semibold text-white"
            >
              Registrar
            </button>
          </div>
          <div className="space-y-1">
            {(worklogs?.entries ?? []).map((e) => (
              <div
                key={e.id}
                className="flex items-center justify-between rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-[11px]"
              >
                <div>
                  <span className="font-semibold text-violet-700">{e.minutes_spent} min</span> ·{" "}
                  <span className="font-medium text-slate-800">{e.agent_name}</span>:{" "}
                  <span className="text-slate-600">{e.description}</span>
                </div>
                <button
                  type="button"
                  onClick={() => handleDeleteWorklog(e.id)}
                  className="cursor-pointer text-slate-400 hover:text-red-600"
                >
                  <Trash2 className="h-3 w-3" />
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* RELATIONS & MERGE TAB */}
      {subTab === "links" && (
        <div className="space-y-2.5">
          {rels?.merged_into && (
            <div className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] font-semibold text-amber-900">
              Este ticket fue fusionado como duplicado en{" "}
              <span className="font-mono">{rels.merged_into.ticket_number}</span> (
              {rels.merged_into.title}).
            </div>
          )}

          {/* Parent */}
          <div className="flex items-center gap-1.5">
            <select
              value={parentPick}
              onChange={(e) => setParentPick(e.target.value)}
              className="flex-1 rounded-xl border border-slate-200 bg-white px-2.5 py-1 text-[11px]"
            >
              <option value="">Ticket padre: ninguno</option>
              {otherTickets.map((t) => (
                <option key={t.id} value={t.id}>
                  Padre: {t.ticket_number} — {t.title}
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={handleSetParent}
              className="cursor-pointer rounded-full border border-slate-200 bg-white px-3 py-1 text-[11px] font-semibold text-slate-700"
            >
              Guardar padre
            </button>
          </div>

          {(rels?.children ?? []).length > 0 && (
            <div className="rounded-xl bg-white p-2 ring-1 ring-slate-200">
              <p className="mb-1 text-[10px] font-semibold uppercase text-slate-400">
                Tickets hijos ({rels?.children.length})
              </p>
              {rels?.children.map((c) => (
                <p key={c.id} className="text-[11px] text-slate-700">
                  ↳ <strong className="font-mono text-violet-700">{c.ticket_number}</strong>{" "}
                  {c.title} ({c.status_code})
                </p>
              ))}
            </div>
          )}

          {/* Typed Ticket Links (Dependency, Area, Cause, Duplicate, Related) */}
          <div className="space-y-2 rounded-xl border border-slate-200 bg-white p-3">
            <p className="text-[11px] font-semibold text-slate-800">
              Vincular con otro ticket (Dependencia entre áreas, Causa, Duplicado o Relación)
            </p>
            <div className="grid gap-1.5 sm:grid-cols-2">
              <select
                value={relType}
                onChange={(e) =>
                  setRelType(
                    e.target.value as
                      | "depends_on"
                      | "blocks"
                      | "caused_by"
                      | "duplicate_of"
                      | "related"
                  )
                }
                className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-[11px] font-medium text-slate-800"
              >
                {RELATION_TYPE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
              <select
                value={relPick}
                onChange={(e) => setRelPick(e.target.value)}
                className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-[11px]"
              >
                <option value="">Seleccionar ticket destino...</option>
                {otherTickets.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.ticket_number} — {t.title}
                    {t.support_group_name ? ` [${t.support_group_name}]` : ""}
                  </option>
                ))}
              </select>
            </div>
            <div className="flex gap-1.5">
              <input
                value={relNotes}
                onChange={(e) => setRelNotes(e.target.value)}
                placeholder="Motivo o detalle del vínculo (ej. Esperando que Redes habilite el punto en Bodega)..."
                className="flex-1 rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-[11px]"
              />
              <button
                type="button"
                disabled={!relPick}
                onClick={handleAddRelation}
                className="cursor-pointer rounded-full bg-slate-900 px-3.5 py-1.5 text-[11px] font-semibold text-white hover:bg-slate-800 disabled:opacity-40"
              >
                Vincular
              </button>
            </div>

            {(rels?.relations ?? []).length > 0 && (
              <div className="space-y-1.5 pt-1">
                {(rels?.relations ?? []).map((r) => (
                  <div
                    key={r.id}
                    className="flex items-start justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2 text-[11px]"
                  >
                    <div className="min-w-0 space-y-0.5">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${relationBadgeClass(
                            r.relation_type
                          )}`}
                        >
                          {r.display_label || r.relation_type}
                        </span>
                        <button
                          type="button"
                          onClick={() => onSelectTicket?.(r.ticket_id)}
                          className="cursor-pointer font-mono font-bold text-violet-700 hover:underline"
                        >
                          {r.ticket_number}
                        </button>
                        <span className="truncate font-medium text-slate-800">{r.title}</span>
                      </div>
                      <div className="flex flex-wrap items-center gap-2 text-[10px] text-slate-500">
                        {r.support_group_name && (
                          <span className="rounded bg-white px-1.5 py-0.5 font-medium text-slate-700 ring-1 ring-slate-200">
                            Área/Cola: {r.support_group_name}
                          </span>
                        )}
                        <span className="uppercase">Estado: {r.status_code}</span>
                      </div>
                      {r.notes && (
                        <p className="text-[11px] italic text-slate-600">
                          Motivo: {r.notes}
                        </p>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={() => handleDeleteRelation(r.id)}
                      className="shrink-0 cursor-pointer rounded p-1 text-slate-400 hover:bg-red-50 hover:text-red-600"
                      title="Eliminar vínculo"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Merge Duplicate */}
          {!rels?.merged_into && (
            <div className="space-y-1.5 rounded-xl border border-rose-200 bg-rose-50/40 p-2.5">
              <p className="inline-flex items-center gap-1 text-[11px] font-semibold text-rose-900">
                <GitMerge className="h-3.5 w-3.5" /> Fusionar este ticket como duplicado
              </p>
              <select
                value={mergeTargetId}
                onChange={(e) => setMergeTargetId(e.target.value)}
                className="w-full rounded-xl border border-rose-200 bg-white px-2.5 py-1 text-[11px]"
              >
                <option value="">Ticket principal destino...</option>
                {otherTickets.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.ticket_number} — {t.title}
                  </option>
                ))}
              </select>
              <div className="flex gap-1.5">
                <input
                  value={mergeReason}
                  onChange={(e) => setMergeReason(e.target.value)}
                  placeholder="Motivo de fusión..."
                  className="flex-1 rounded-xl border border-rose-200 bg-white px-2.5 py-1 text-[11px]"
                />
                <button
                  type="button"
                  onClick={handleMerge}
                  className="cursor-pointer rounded-full bg-rose-600 px-3 py-1 text-[11px] font-semibold text-white"
                >
                  Fusionar y cerrar
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {/* CSAT TAB */}
      {subTab === "csat" && csat && (
        <div className="space-y-2 rounded-xl bg-white p-3 ring-1 ring-slate-200">
          {!csat.config.enabled ? (
            <p className="text-[11px] text-slate-400">
              La encuesta CSAT está deshabilitada para este catálogo.
            </p>
          ) : csat.response ? (
            <div className="space-y-1">
              <p className="font-semibold text-emerald-800">
                Calificación recibida: {csat.response.score} / {csat.response.scale_max} ★
              </p>
              {csat.response.comment && (
                <p className="text-[11px] text-slate-600">&ldquo;{csat.response.comment}&rdquo;</p>
              )}
            </div>
          ) : !csat.eligible ? (
            <p className="text-[11px] text-slate-500">
              La encuesta de satisfacción estará disponible cuando el ticket pase a{" "}
              <strong>Resuelto</strong> o <strong>Cerrado</strong>.
            </p>
          ) : (
            <div className="space-y-2">
              <p className="font-semibold text-slate-800">{csat.config.question_text}</p>
              <div className="flex flex-wrap gap-1.5">
                {Array.from({ length: csat.config.scale_max }, (_, idx) => idx + 1).map((n) => (
                  <button
                    key={n}
                    type="button"
                    onClick={() => setCsatScore(n)}
                    className={`h-8 w-8 cursor-pointer rounded-full text-xs font-bold transition ${
                      csatScore === n
                        ? "bg-amber-500 text-white"
                        : "border border-slate-200 bg-slate-50 text-slate-700 hover:bg-amber-50"
                    }`}
                  >
                    {n}
                  </button>
                ))}
              </div>
              <input
                value={csatComment}
                onChange={(e) => setCsatComment(e.target.value)}
                placeholder={csat.config.comment_prompt}
                className="w-full rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
              />
              <button
                type="button"
                disabled={!csatScore}
                onClick={handleSubmitCsat}
                className="gradient-primary cursor-pointer rounded-full px-4 py-1.5 text-xs font-semibold text-white disabled:opacity-40"
              >
                Enviar calificación
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
