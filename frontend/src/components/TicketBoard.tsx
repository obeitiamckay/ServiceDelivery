import { useEffect, useState } from "react";
import { CheckCircle2, Clock, Flag, Plus, RotateCcw, Upload } from "lucide-react";

interface SlaFlag {
  percent: number;
  flag: "green" | "yellow" | "orange" | "red";
  label: string;
  target_minutes?: number;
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
  client_ip: string | null;
  device_name: string | null;
  time_to_assign_seconds: number;
  active_handling_seconds: number;
  wait_user_seconds: number;
  wait_vendor_seconds: number;
  sla_flag: SlaFlag;
}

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

export function TicketBoard({ catalogId, token }: { catalogId: string; token?: string }) {
  const [tickets, setTickets] = useState<TicketItem[]>([]);
  const [selected, setSelected] = useState<TicketItem | null>(null);
  const [showCreate, setShowCreate] = useState(false);

  // Engineer triage, assignment, status & comments state
  const [categories, setCategories] = useState<
    Array<{ id: string; name: string; parent_id: string | null }>
  >([]);
  const [users, setUsers] = useState<Array<{ id: string; upn: string; display_name: string }>>([]);
  const [statuses, setStatuses] = useState<Array<{ code: string; name: string }>>([]);
  const [comments, setComments] = useState<
    Array<{ id: string; author_id: string; body: string; is_internal: boolean; created_at: string }>
  >([]);
  const [assigneeId, setAssigneeId] = useState("");
  const [nextStatusCode, setNextStatusCode] = useState("");
  const [commentBody, setCommentBody] = useState("");
  const [commentInternal, setCommentInternal] = useState(false);

  const [triageCategoryId, setTriageCategoryId] = useState("");
  const [triageImpact, setTriageImpact] = useState<"alto" | "medio" | "bajo">("medio");
  const [triageUrgency, setTriageUrgency] = useState<"critica" | "moderada" | "nula">("moderada");
  const [triageMsg, setTriageMsg] = useState<string | null>(null);

  // 4-field simple form
  const [ticketType, setTicketType] = useState<"incidente" | "solicitud">("incidente");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [file, setFile] = useState<File | null>(null);

  const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};

  const loadTicketDetail = (ticketId: string) => {
    fetch(`/api/v1/tickets/${ticketId}`, { headers })
      .then((r) => (r.ok ? r.json() : null))
      .then((detail) => {
        if (detail) {
          setAssigneeId(detail.assignee_id ?? "");
          setNextStatusCode(detail.status_code ?? "");
          setComments(detail.comments ?? []);
        }
      });
  };

  const loadTickets = () => {
    fetch(`/api/v1/catalogs/${catalogId}/tickets`, { headers })
      .then((r) => (r.ok ? r.json() : []))
      .then((rows: TicketItem[]) => {
        setTickets(rows);
        if (selected) {
          const updated = rows.find((r) => r.id === selected.id);
          if (updated) setSelected(updated);
        } else if (rows.length > 0) {
          setSelected(rows[0]);
        }
      });
  };

  useEffect(() => {
    loadTickets();
    fetch(`/api/v1/catalogs/${catalogId}/categories`, { headers })
      .then((r) => (r.ok ? r.json() : []))
      .then(setCategories);
    fetch(`/api/v1/catalogs/${catalogId}/statuses`, { headers })
      .then((r) => (r.ok ? r.json() : []))
      .then(setStatuses);
    fetch("/api/v1/rbac/users", { headers })
      .then((r) => (r.ok ? r.json() : []))
      .then(setUsers);
  }, [catalogId]);

  useEffect(() => {
    if (selected) {
      setTriageCategoryId(selected.category_id ?? "");
      setTriageImpact(selected.impact ?? "medio");
      setTriageUrgency(selected.urgency ?? "moderada");
      setNextStatusCode(selected.status_code);
      setTriageMsg(null);
      loadTicketDetail(selected.id);
    }
  }, [selected?.id]);

  const handleCreate = async () => {
    if (!title.trim() || !description.trim()) return;
    const res = await fetch(`/api/v1/catalogs/${catalogId}/tickets`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...headers },
      body: JSON.stringify({
        ticket_type: ticketType,
        title: title.trim(),
        description: description.trim(),
      }),
    });
    if (!res.ok) return;
    const created: TicketItem = await res.json();
    if (file) {
      const form = new FormData();
      form.append("file", file);
      await fetch(`/api/v1/tickets/${created.id}/attachments`, {
        method: "POST",
        headers,
        body: form,
      });
    }
    setTitle("");
    setDescription("");
    setFile(null);
    setShowCreate(false);
    loadTickets();
  };

  const handleResolution = async (action: "approve_close" | "reject_not_resolved") => {
    if (!selected) return;
    await fetch(`/api/v1/tickets/${selected.id}/resolution-action`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...headers },
      body: JSON.stringify({ action }),
    });
    loadTickets();
  };

  const handleAssign = async () => {
    if (!selected || !assigneeId) return;
    const res = await fetch(`/api/v1/tickets/${selected.id}/assign`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...headers },
      body: JSON.stringify({ assignee_id: assigneeId }),
    });
    if (res.ok) {
      setTriageMsg("Ticket asignado al ingeniero.");
      loadTickets();
      loadTicketDetail(selected.id);
    }
  };

  const handleStatusTransition = async () => {
    if (!selected || !nextStatusCode) return;
    const res = await fetch(`/api/v1/tickets/${selected.id}/transition`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...headers },
      body: JSON.stringify({ status_code: nextStatusCode }),
    });
    if (res.ok) {
      setTriageMsg(`Estado actualizado a: ${nextStatusCode}`);
      loadTickets();
      loadTicketDetail(selected.id);
    } else {
      const err = await res.json().catch(() => null);
      setTriageMsg(err?.detail ?? "No se pudo cambiar el estado.");
    }
  };

  const handleAddComment = async () => {
    if (!selected || !commentBody.trim()) return;
    const res = await fetch(`/api/v1/tickets/${selected.id}/comments`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...headers },
      body: JSON.stringify({ body: commentBody.trim(), is_internal: commentInternal }),
    });
    if (res.ok) {
      setCommentBody("");
      loadTicketDetail(selected.id);
    }
  };

  const handleTriageUpdate = async () => {
    if (!selected) return;
    setTriageMsg(null);
    const res = await fetch(`/api/v1/tickets/${selected.id}/triage`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json", ...headers },
      body: JSON.stringify({
        category_id: triageCategoryId || null,
        impact: triageImpact,
        urgency: triageUrgency,
      }),
    });
    if (res.ok) {
      const updated: TicketItem = await res.json();
      setSelected(updated);
      setTickets((prev) => prev.map((t) => (t.id === updated.id ? updated : t)));
      setTriageMsg(
        `Triage actualizado: Prioridad ${updated.priority_code.toUpperCase()} · SLA ${
          updated.sla_flag.target_minutes ?? "-"
        } min.`
      );
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold text-slate-900">Cola de Tickets y Cronometraje</h2>
        <button
          type="button"
          onClick={() => setShowCreate(!showCreate)}
          className="gradient-primary inline-flex cursor-pointer items-center gap-2 rounded-full px-5 py-2.5 text-sm font-semibold text-white"
        >
          <Plus className="h-4 w-4" />
          Nuevo Ticket (4 campos)
        </button>
      </div>

      {showCreate && (
        <div className="rounded-3xl border border-slate-200 bg-white p-6 shadow-xs space-y-4">
          <div className="flex gap-2">
            {(["incidente", "solicitud"] as const).map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => setTicketType(t)}
                className={`rounded-full px-4 py-1.5 text-xs font-semibold ${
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
          <textarea
            rows={3}
            placeholder="Describe brevemente lo sucedido..."
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            className="w-full rounded-xl border border-slate-200 px-4 py-2.5 text-sm"
          />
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
            className="gradient-primary rounded-full px-6 py-2.5 text-sm font-semibold text-white"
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
              className={`flex w-full items-center justify-between rounded-2xl border p-4 text-left transition ${
                selected?.id === t.id
                  ? "border-violet-500 bg-violet-50/20"
                  : "border-slate-200 bg-white hover:border-slate-300"
              }`}
            >
              <div>
                <div className="flex items-center gap-2">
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
                    {t.status_code}
                  </span>
                </div>
                <p className="mt-1 text-sm font-medium text-slate-900">{t.title}</p>
              </div>
              <span
                className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-semibold ${
                  FLAG_STYLES[t.sla_flag.flag]
                }`}
              >
                <Flag className="h-3 w-3" />
                {t.sla_flag.label} ({t.sla_flag.percent}%)
              </span>
            </button>
          ))}
        </div>

        {selected && (
          <div className="rounded-3xl border border-slate-200 bg-white p-5 lg:col-span-2">
            <p className="font-mono text-xs font-semibold text-violet-700">
              {selected.ticket_number}
            </p>
            <h3 className="mt-1 text-base font-semibold text-slate-900">{selected.title}</h3>
            <p className="mt-2 text-xs text-slate-600">{selected.description}</p>

            <div className="mt-4 space-y-1.5 rounded-2xl bg-slate-50 p-3 text-xs text-slate-600">
              <div className="flex items-center gap-1.5 font-medium text-slate-800">
                <Clock className="h-3.5 w-3.5 text-violet-600" />
                <span>Cronometraje del Ciclo de Vida</span>
              </div>
              <p>Equipo: {selected.device_name ?? "N/D"} · IP: {selected.client_ip ?? "N/D"}</p>
              <p>
                Impacto: <span className="font-medium capitalize">{selected.impact ?? "medio"}</span> ·
                Urgencia: <span className="font-medium capitalize">{selected.urgency ?? "moderada"}</span> ·
                SLA Objetivo: <span className="font-medium">{selected.sla_flag.target_minutes ?? "-"} min</span>
              </p>
              <p>Asignación: {selected.time_to_assign_seconds}s · Atención: {selected.active_handling_seconds}s</p>
              <p>Espera Usuario: {selected.wait_user_seconds}s · Proveedor: {selected.wait_vendor_seconds}s</p>
            </div>

            <div className="mt-4 space-y-2.5 rounded-2xl border border-slate-200 p-3.5 text-xs">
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
                className="gradient-primary w-full rounded-full px-4 py-2 text-xs font-semibold text-white"
              >
                Actualizar Triage y SLA
              </button>
              {triageMsg && <p className="text-[11px] font-medium text-emerald-700">{triageMsg}</p>}
            </div>

            {/* Asignación de Ingeniero y Cambio de Estado */}
            <div className="mt-4 space-y-2.5 rounded-2xl border border-slate-200 p-3.5 text-xs">
              <p className="font-semibold text-slate-900">Gestión del Ticket</p>
              <div className="flex gap-2">
                <select
                  value={assigneeId}
                  onChange={(e) => setAssigneeId(e.target.value)}
                  className="flex-1 rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
                >
                  <option value="">Sin ingeniero asignado</option>
                  {users.map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.display_name} ({u.upn})
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={handleAssign}
                  className="rounded-full border border-slate-200 px-3.5 py-1.5 font-semibold text-slate-700 hover:bg-slate-50"
                >
                  Asignar
                </button>
              </div>
              <div className="flex gap-2">
                <select
                  value={nextStatusCode}
                  onChange={(e) => setNextStatusCode(e.target.value)}
                  className="flex-1 rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
                >
                  {statuses.map((s) => (
                    <option key={s.code} value={s.code}>
                      Estado: {s.name}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={handleStatusTransition}
                  className="rounded-full border border-slate-200 px-3.5 py-1.5 font-semibold text-slate-700 hover:bg-slate-50"
                >
                  Cambiar Estado
                </button>
              </div>
            </div>

            {/* Comentarios y Notas */}
            <div className="mt-4 space-y-2.5 rounded-2xl border border-slate-200 p-3.5 text-xs">
              <p className="font-semibold text-slate-900">
                Seguimiento y Notas ({comments.length})
              </p>
              {comments.length > 0 && (
                <div className="max-h-36 space-y-1.5 overflow-y-auto">
                  {comments.map((c) => (
                    <div
                      key={c.id}
                      className={`rounded-xl px-3 py-2 text-[11px] ${
                        c.is_internal
                          ? "border border-amber-200 bg-amber-50 text-amber-900"
                          : "bg-slate-50 text-slate-700"
                      }`}
                    >
                      <span className="font-semibold">
                        {c.is_internal ? "[Nota interna] " : ""}
                      </span>
                      {c.body}
                    </div>
                  ))}
                </div>
              )}
              <textarea
                rows={2}
                placeholder="Escribe una actualización para el usuario o nota interna..."
                value={commentBody}
                onChange={(e) => setCommentBody(e.target.value)}
                className="w-full rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
              />
              <div className="flex items-center justify-between">
                <label className="flex items-center gap-1.5 text-[11px] text-slate-600">
                  <input
                    type="checkbox"
                    checked={commentInternal}
                    onChange={(e) => setCommentInternal(e.target.checked)}
                  />
                  Nota interna (solo técnicos)
                </label>
                <button
                  type="button"
                  onClick={handleAddComment}
                  className="rounded-full border border-slate-200 px-3.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-50"
                >
                  Agregar Nota
                </button>
              </div>
            </div>

            {selected.status_code === "resuelto" && (
              <div className="mt-4 flex gap-2">
                <button
                  type="button"
                  onClick={() => handleResolution("approve_close")}
                  className="gradient-primary inline-flex flex-1 items-center justify-center gap-1.5 rounded-full px-4 py-2 text-xs font-semibold text-white"
                >
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  Aprobar y Cerrar
                </button>
                <button
                  type="button"
                  onClick={() => handleResolution("reject_not_resolved")}
                  className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-full border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-700"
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
