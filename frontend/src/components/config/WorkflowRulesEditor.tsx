import { useEffect, useState } from "react";
import { CheckCircle2, Plus, Trash2, Zap } from "lucide-react";
import { apiFetch } from "../../lib/api";

interface WorkflowRuleItem {
  id: string;
  name: string;
  description: string | null;
  trigger_event: "on_create" | "on_update";
  conditions: Record<string, unknown>;
  actions: Record<string, unknown>;
  is_active: boolean;
  stop_on_match: boolean;
  sort_order: number;
}

export function WorkflowRulesEditor({
  catalogId,
  token,
  onChanged,
}: {
  catalogId: string;
  token: string;
  onChanged?: () => void;
}) {
  const [rules, setRules] = useState<WorkflowRuleItem[]>([]);
  const [categories, setCategories] = useState<Array<{ id: string; name: string }>>([]);
  const [groups, setGroups] = useState<Array<{ id: string; name: string }>>([]);
  const [users, setUsers] = useState<Array<{ id: string; display_name: string }>>([]);
  const [statuses, setStatuses] = useState<Array<{ code: string; name: string }>>([]);

  // Rule builder form
  const [name, setName] = useState("");
  const [trigger, setTrigger] = useState<"on_create" | "on_update">("on_create");
  const [sortOrder, setSortOrder] = useState("10");
  const [stopOnMatch, setStopOnMatch] = useState(false);

  // Conditions (IF)
  const [condType, setCondType] = useState("");
  const [condCategoryId, setCondCategoryId] = useState("");
  const [condPriority, setCondPriority] = useState("");
  const [condTitle, setCondTitle] = useState("");
  const [condLocation, setCondLocation] = useState("");
  const [condVip, setCondVip] = useState(false);

  // Actions (THEN)
  const [actGroupId, setActGroupId] = useState("");
  const [actAutoAssign, setActAutoAssign] = useState(true);
  const [actUserId, setActUserId] = useState("");
  const [actPriority, setActPriority] = useState("");
  const [actStatus, setActStatus] = useState("");
  const [actEmails, setActEmails] = useState("");
  const [actNote, setActNote] = useState("");
  const [actTags, setActTags] = useState("");

  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadAll = async () => {
    if (!catalogId) return;
    try {
      const [rRows, cRows, gRows, uRows, sRows] = await Promise.all([
        apiFetch<WorkflowRuleItem[]>(`/api/v1/catalogs/${catalogId}/rules`, token),
        apiFetch<Array<{ id: string; name: string }>>(
          `/api/v1/catalogs/${catalogId}/categories`,
          token
        ).catch(() => []),
        apiFetch<Array<{ id: string; name: string }>>(
          `/api/v1/catalogs/${catalogId}/groups`,
          token
        ).catch(() => []),
        apiFetch<Array<{ id: string; display_name: string }>>("/api/v1/rbac/users", token).catch(
          () => []
        ),
        apiFetch<Array<{ code: string; name: string }>>(
          `/api/v1/catalogs/${catalogId}/statuses`,
          token
        ).catch(() => []),
      ]);
      setRules(rRows);
      setCategories(cRows);
      setGroups(gRows);
      setUsers(uRows);
      setStatuses(sRows);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando reglas de workflow");
    }
  };

  useEffect(() => {
    loadAll();
  }, [catalogId, token]);

  const handleCreate = async () => {
    if (!name.trim()) {
      setError("Indica un nombre para la regla de workflow.");
      return;
    }
    const conditions: Record<string, unknown> = {};
    if (condType) conditions.ticket_type = condType;
    if (condCategoryId) conditions.category_id = condCategoryId;
    if (condPriority) conditions.priority_code = condPriority;
    if (condTitle.trim()) conditions.title_contains = condTitle.trim();
    if (condLocation.trim()) conditions.requester_location = condLocation.trim();
    if (condVip) conditions.requester_vip = true;

    const actions: Record<string, unknown> = {};
    if (actGroupId) {
      actions.assign_to_group_id = actGroupId;
      actions.auto_assign_in_group = actAutoAssign;
    }
    if (actUserId) actions.assign_to_user_id = actUserId;
    if (actPriority) actions.set_priority = actPriority;
    if (actStatus) actions.set_status = actStatus;
    const emailList = actEmails
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    if (emailList.length > 0) actions.notify_emails = emailList;
    if (actNote.trim()) actions.add_internal_note = actNote.trim();
    const tagList = actTags
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    if (tagList.length > 0) actions.add_tags = tagList;

    if (Object.keys(actions).length === 0) {
      setError("Define al menos una acción (asignar, cambiar estado/prioridad, notificar o nota).");
      return;
    }

    setError(null);
    setMsg(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/rules`, token, {
        method: "POST",
        body: JSON.stringify({
          name: name.trim(),
          trigger_event: trigger,
          sort_order: Number(sortOrder) || 0,
          stop_on_match: stopOnMatch,
          conditions,
          actions,
        }),
      });
      setName("");
      setCondCategoryId("");
      setCondPriority("");
      setCondTitle("");
      setCondLocation("");
      setCondVip(false);
      setActGroupId("");
      setActUserId("");
      setActPriority("");
      setActStatus("");
      setActEmails("");
      setActNote("");
      setActTags("");
      await loadAll();
      setMsg("Regla de workflow creada correctamente.");
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error creando regla de workflow");
    }
  };

  const handleToggleActive = async (rule: WorkflowRuleItem) => {
    await apiFetch(`/api/v1/catalogs/${catalogId}/rules/${rule.id}`, token, {
      method: "PATCH",
      body: JSON.stringify({ is_active: !rule.is_active }),
    });
    await loadAll();
    onChanged?.();
  };

  const handleDelete = async (ruleId: string) => {
    await apiFetch(`/api/v1/catalogs/${catalogId}/rules/${ruleId}`, token, {
      method: "DELETE",
    });
    await loadAll();
    onChanged?.();
  };

  return (
    <div className="space-y-5">
      <div className="flex items-center gap-2">
        <Zap className="h-5 w-5 text-violet-600" />
        <div>
          <h3 className="text-base font-semibold text-slate-900">
            Motor de Reglas de Workflow (Sin Código)
          </h3>
          <p className="text-xs text-slate-500">
            Automatiza acciones por condiciones (SI categoría = X y prioridad = Y → ENTONCES
            asignar, cambiar estado, notificar o agregar nota).
          </p>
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

      {/* No-code builder */}
      <div className="space-y-3 rounded-2xl border border-slate-200 bg-slate-50/50 p-4 text-xs">
        <div className="grid gap-2 md:grid-cols-4">
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Nombre de regla (ej. Críticos Redes -> Escalar y Notificar)"
            className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 md:col-span-2"
          />
          <select
            value={trigger}
            onChange={(e) => setTrigger(e.target.value as "on_create" | "on_update")}
            className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5"
          >
            <option value="on_create">Evento: Al crear ticket</option>
            <option value="on_update">Evento: Al actualizar / triage</option>
          </select>
          <input
            type="number"
            value={sortOrder}
            onChange={(e) => setSortOrder(e.target.value)}
            placeholder="Orden (10)"
            className="rounded-xl border border-slate-200 bg-white px-3 py-1.5"
          />
        </div>

        <div className="space-y-2 rounded-xl border border-indigo-100 bg-white p-3">
          <p className="text-[11px] font-bold uppercase text-indigo-700">
            SI se cumplen todas estas condiciones:
          </p>
          <div className="grid gap-2 md:grid-cols-3">
            <select
              value={condType}
              onChange={(e) => setCondType(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5"
            >
              <option value="">Tipo: cualquiera</option>
              <option value="incidente">Incidente</option>
              <option value="solicitud">Solicitud</option>
            </select>
            <select
              value={condCategoryId}
              onChange={(e) => setCondCategoryId(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5"
            >
              <option value="">Categoría: cualquiera</option>
              {categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
            <select
              value={condPriority}
              onChange={(e) => setCondPriority(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5"
            >
              <option value="">Prioridad: cualquiera</option>
              <option value="critica">Crítica</option>
              <option value="alta">Alta</option>
              <option value="media">Media</option>
              <option value="baja">Baja</option>
            </select>
            <input
              value={condTitle}
              onChange={(e) => setCondTitle(e.target.value)}
              placeholder="Título contiene texto (ej. SAP, VPN)"
              className="rounded-xl border border-slate-200 px-3 py-1.5"
            />
            <input
              value={condLocation}
              onChange={(e) => setCondLocation(e.target.value)}
              placeholder="Sitio/Ubicación del solicitante"
              className="rounded-xl border border-slate-200 px-3 py-1.5"
            />
            <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-slate-200 px-3 py-1.5">
              <input
                type="checkbox"
                checked={condVip}
                onChange={(e) => setCondVip(e.target.checked)}
              />
              <span>Solo solicitantes VIP</span>
            </label>
          </div>
        </div>

        <div className="space-y-2 rounded-xl border border-emerald-100 bg-white p-3">
          <p className="text-[11px] font-bold uppercase text-emerald-700">
            ENTONCES ejecutar estas acciones:
          </p>
          <div className="grid gap-2 md:grid-cols-2">
            <select
              value={actGroupId}
              onChange={(e) => setActGroupId(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5"
            >
              <option value="">Asignar a cola/grupo (opcional)</option>
              {groups.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.name}
                </option>
              ))}
            </select>
            <select
              value={actUserId}
              onChange={(e) => setActUserId(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5"
            >
              <option value="">Asignar a agente directo (opcional)</option>
              {users.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.display_name}
                </option>
              ))}
            </select>
            <select
              value={actPriority}
              onChange={(e) => setActPriority(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5"
            >
              <option value="">Cambiar prioridad (opcional)</option>
              <option value="critica">Prioridad → Crítica</option>
              <option value="alta">Prioridad → Alta</option>
              <option value="media">Prioridad → Media</option>
              <option value="baja">Prioridad → Baja</option>
            </select>
            <select
              value={actStatus}
              onChange={(e) => setActStatus(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5"
            >
              <option value="">Cambiar estado (opcional)</option>
              {statuses.map((s) => (
                <option key={s.code} value={s.code}>
                  Estado → {s.name}
                </option>
              ))}
            </select>
            <input
              value={actEmails}
              onChange={(e) => setActEmails(e.target.value)}
              placeholder="Notificar correos (separados por coma)"
              className="rounded-xl border border-slate-200 px-3 py-1.5"
            />
            <input
              value={actTags}
              onChange={(e) => setActTags(e.target.value)}
              placeholder="Agregar etiquetas (coma: critico, erp)"
              className="rounded-xl border border-slate-200 px-3 py-1.5"
            />
          </div>
          <input
            value={actNote}
            onChange={(e) => setActNote(e.target.value)}
            placeholder="Agregar nota interna automática (usa {ticket_number}, {priority})..."
            className="w-full rounded-xl border border-slate-200 px-3 py-1.5"
          />
          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <div className="flex flex-wrap gap-4 text-[11px] text-slate-600">
              {actGroupId && (
                <label className="flex cursor-pointer items-center gap-1.5">
                  <input
                    type="checkbox"
                    checked={actAutoAssign}
                    onChange={(e) => setActAutoAssign(e.target.checked)}
                  />
                  Auto-asignar agente según estrategia de la cola
                </label>
              )}
              <label className="flex cursor-pointer items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={stopOnMatch}
                  onChange={(e) => setStopOnMatch(e.target.checked)}
                />
                Detener reglas posteriores si coincide
              </label>
            </div>
            <button
              type="button"
              onClick={handleCreate}
              className="gradient-primary inline-flex cursor-pointer items-center gap-1 rounded-full px-5 py-1.5 text-xs font-semibold text-white"
            >
              <Plus className="h-3.5 w-3.5" /> Crear Regla de Workflow
            </button>
          </div>
        </div>
      </div>

      {/* Rules list */}
      <div className="space-y-2">
        {rules.length === 0 ? (
          <p className="text-xs text-slate-400">No hay reglas de workflow configuradas.</p>
        ) : (
          rules.map((r) => (
            <div
              key={r.id}
              className={`flex flex-wrap items-center justify-between gap-2 rounded-xl border p-3 text-xs ${
                r.is_active ? "border-slate-200 bg-white" : "border-slate-100 bg-slate-50 opacity-60"
              }`}
            >
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <span className="rounded bg-slate-900 px-1.5 py-0.5 font-mono text-[10px] font-bold text-white">
                    #{r.sort_order}
                  </span>
                  <span className="font-semibold text-slate-900">{r.name}</span>
                  <span className="rounded-full bg-violet-50 px-2 py-0.5 text-[10px] font-semibold text-violet-700">
                    {r.trigger_event === "on_create" ? "Al crear" : "Al actualizar"}
                  </span>
                </div>
                <p className="text-[10px] text-slate-500">
                  <strong>SI:</strong> {JSON.stringify(r.conditions)} · <strong>ENTONCES:</strong>{" "}
                  {JSON.stringify(r.actions)}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => handleToggleActive(r)}
                  className={`cursor-pointer rounded-full px-2.5 py-0.5 text-[10px] font-semibold ${
                    r.is_active
                      ? "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200"
                      : "bg-slate-100 text-slate-500"
                  }`}
                >
                  {r.is_active ? "Activa" : "Inactiva"}
                </button>
                <button
                  type="button"
                  onClick={() => handleDelete(r.id)}
                  className="cursor-pointer text-slate-400 hover:text-red-600"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
