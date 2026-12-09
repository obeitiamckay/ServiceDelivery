import { useEffect, useState } from "react";
import { ArrowUpRight, CheckCircle2, Plus, ShieldCheck, Sparkles, Trash2 } from "lucide-react";
import { apiFetch } from "../../lib/api";

interface PriorityTarget {
  response_minutes: number;
  resolution_minutes: number;
}

interface MatchConditions {
  vip_only?: boolean;
  category_ids?: string[];
  service_item_ids?: string[];
  locations?: string[];
  departments?: string[];
}

interface SlaPolicyItem {
  id: string;
  name: string;
  description: string | null;
  calendar_mode: "business_hours" | "24x7";
  is_default: boolean;
  apply_order: number;
  warning_threshold_pct: number;
  match_conditions: MatchConditions;
  targets_by_priority: Record<string, PriorityTarget>;
  is_active: boolean;
}

interface EscalationRuleItem {
  id: string;
  name: string;
  trigger_type: string;
  trigger_status_code: string | null;
  trigger_minutes: number | null;
  trigger_pct: number | null;
  match_priority_codes: string[];
  match_support_levels: string[];
  escalation_type: "functional" | "hierarchical";
  target_group_id: string | null;
  target_support_level: string | null;
  target_supervisor_id: string | null;
  is_active: boolean;
}

interface SimpleOption {
  id: string;
  name: string;
  support_level?: string;
}

interface SimpleUser {
  id: string;
  display_name: string;
  upn: string;
}

interface SlaPoliciesEditorProps {
  catalogId: string;
  token: string;
  onChanged?: () => void;
}

const DEFAULT_TARGETS: Record<string, PriorityTarget> = {
  critica: { response_minutes: 15, resolution_minutes: 120 },
  alta: { response_minutes: 30, resolution_minutes: 240 },
  media: { response_minutes: 60, resolution_minutes: 480 },
  baja: { response_minutes: 120, resolution_minutes: 1440 },
};

const PRIO_KEYS = [
  { key: "critica", label: "Crítica" },
  { key: "alta", label: "Alta" },
  { key: "media", label: "Media" },
  { key: "baja", label: "Baja" },
];

const TRIGGER_LABELS: Record<string, string> = {
  sla_response_warning: "Advertencia SLA de Respuesta",
  sla_response_breach: "Vencimiento SLA de Respuesta",
  sla_resolution_warning: "Advertencia SLA de Resolución",
  sla_resolution_breach: "Vencimiento SLA de Resolución",
  time_in_status: "Tiempo excedido en estado",
};

export function SlaPoliciesEditor({ catalogId, token, onChanged }: SlaPoliciesEditorProps) {
  const [policies, setPolicies] = useState<SlaPolicyItem[]>([]);
  const [rules, setRules] = useState<EscalationRuleItem[]>([]);
  const [categories, setCategories] = useState<SimpleOption[]>([]);
  const [services, setServices] = useState<SimpleOption[]>([]);
  const [groups, setGroups] = useState<SimpleOption[]>([]);
  const [users, setUsers] = useState<SimpleUser[]>([]);

  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Policy form
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [calendarMode, setCalendarMode] = useState<"business_hours" | "24x7">("business_hours");
  const [applyOrder, setApplyOrder] = useState(50);
  const [warningPct, setWarningPct] = useState(75);
  const [isDefault, setIsDefault] = useState(false);
  const [vipOnly, setVipOnly] = useState(false);
  const [matchCategoryId, setMatchCategoryId] = useState("");
  const [matchServiceId, setMatchServiceId] = useState("");
  const [matchLocations, setMatchLocations] = useState("");
  const [targets, setTargets] = useState<Record<string, PriorityTarget>>(DEFAULT_TARGETS);

  // Escalation rule form
  const [ruleName, setRuleName] = useState("");
  const [ruleTrigger, setRuleTrigger] = useState("sla_resolution_warning");
  const [ruleStatusCode, setRuleStatusCode] = useState("nuevo");
  const [ruleMinutes, setRuleMinutes] = useState(60);
  const [ruleType, setRuleType] = useState<"functional" | "hierarchical">("functional");
  const [ruleTargetGroupId, setRuleTargetGroupId] = useState("");
  const [ruleTargetLevel, setRuleTargetLevel] = useState<"L1" | "L2" | "L3">("L2");
  const [ruleTargetSupervisorId, setRuleTargetSupervisorId] = useState("");

  const loadAll = async () => {
    if (!catalogId) return;
    try {
      const [polRows, ruleRows, catRows, svcRows, grpRows, usrRows] = await Promise.all([
        apiFetch<SlaPolicyItem[]>(`/api/v1/catalogs/${catalogId}/sla-policies`, token),
        apiFetch<EscalationRuleItem[]>(`/api/v1/catalogs/${catalogId}/escalation-rules`, token),
        apiFetch<SimpleOption[]>(`/api/v1/catalogs/${catalogId}/categories`, token),
        apiFetch<SimpleOption[]>(`/api/v1/catalogs/${catalogId}/items`, token),
        apiFetch<SimpleOption[]>(`/api/v1/catalogs/${catalogId}/groups`, token),
        apiFetch<SimpleUser[]>("/api/v1/rbac/users", token),
      ]);
      setPolicies(polRows);
      setRules(ruleRows);
      setCategories(catRows);
      setServices(svcRows);
      setGroups(grpRows);
      setUsers(usrRows);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando políticas SLA y escalamientos");
    }
  };

  useEffect(() => {
    loadAll();
  }, [catalogId, token]);

  const applyDefaults = async () => {
    setError(null);
    setMsg(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/sla-policies/apply-defaults`, token, {
        method: "POST",
      });
      await apiFetch(`/api/v1/catalogs/${catalogId}/escalation-rules/apply-defaults`, token, {
        method: "POST",
      });
      await loadAll();
      setMsg("Políticas SLA y reglas de escalamiento L1/L2/L3 recomendadas aplicadas.");
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error aplicando defaults");
    }
  };

  const handleCreatePolicy = async () => {
    if (!name.trim()) return;
    setError(null);
    setMsg(null);
    const matchConditions: MatchConditions = {};
    if (vipOnly) matchConditions.vip_only = true;
    if (matchCategoryId) matchConditions.category_ids = [matchCategoryId];
    if (matchServiceId) matchConditions.service_item_ids = [matchServiceId];
    const locs = matchLocations
      .split(",")
      .map((x) => x.trim())
      .filter(Boolean);
    if (locs.length > 0) matchConditions.locations = locs;

    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/sla-policies`, token, {
        method: "POST",
        body: JSON.stringify({
          name: name.trim(),
          description: description.trim() || null,
          calendar_mode: calendarMode,
          apply_order: applyOrder,
          is_default: isDefault || policies.length === 0,
          warning_threshold_pct: warningPct,
          match_conditions: matchConditions,
          targets_by_priority: targets,
        }),
      });
      setName("");
      setDescription("");
      setIsDefault(false);
      setVipOnly(false);
      setMatchCategoryId("");
      setMatchServiceId("");
      setMatchLocations("");
      await loadAll();
      setMsg("Política SLA creada correctamente.");
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error creando política SLA");
    }
  };

  const handleUpdatePolicy = async (pol: SlaPolicyItem, patch: Partial<SlaPolicyItem>) => {
    setError(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/sla-policies/${pol.id}`, token, {
        method: "PATCH",
        body: JSON.stringify(patch),
      });
      await loadAll();
      setMsg(`Política '${pol.name}' actualizada.`);
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error actualizando política SLA");
    }
  };

  const handleDeletePolicy = async (pol: SlaPolicyItem) => {
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/sla-policies/${pol.id}`, token, {
        method: "DELETE",
      });
      await loadAll();
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error eliminando política SLA");
    }
  };

  const handleCreateRule = async () => {
    if (!ruleName.trim()) return;
    setError(null);
    setMsg(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/escalation-rules`, token, {
        method: "POST",
        body: JSON.stringify({
          name: ruleName.trim(),
          trigger_type: ruleTrigger,
          trigger_status_code: ruleTrigger === "time_in_status" ? ruleStatusCode : null,
          trigger_minutes: ruleTrigger === "time_in_status" ? ruleMinutes : null,
          escalation_type: ruleType,
          target_group_id: ruleType === "functional" && ruleTargetGroupId ? ruleTargetGroupId : null,
          target_support_level: ruleTargetLevel,
          target_supervisor_id:
            ruleType === "hierarchical" && ruleTargetSupervisorId ? ruleTargetSupervisorId : null,
        }),
      });
      setRuleName("");
      await loadAll();
      setMsg("Regla de escalamiento creada.");
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error creando regla de escalamiento");
    }
  };

  const handleDeleteRule = async (ruleId: string) => {
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/escalation-rules/${ruleId}`, token, {
        method: "DELETE",
      });
      await loadAll();
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error eliminando regla");
    }
  };

  const catName = new Map(categories.map((c) => [c.id, c.name]));
  const svcName = new Map(services.map((s) => [s.id, s.name]));
  const grpName = new Map(groups.map((g) => [g.id, g.name]));
  const usrName = new Map(users.map((u) => [u.id, u.display_name]));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <ShieldCheck className="h-5 w-5 text-violet-600" />
          <h3 className="text-base font-semibold text-slate-900">
            Políticas SLA Múltiples y Reglas de Escalamiento L1/L2/L3
          </h3>
        </div>
        <button
          type="button"
          onClick={applyDefaults}
          className="flex cursor-pointer items-center gap-1.5 rounded-full border border-violet-200 bg-violet-50 px-4 py-1.5 text-xs font-semibold text-violet-800 hover:bg-violet-100"
        >
          <Sparkles className="h-3.5 w-3.5" /> Cargar SLA y escalamientos recomendados
        </button>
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

      {/* Existing SLA Policies */}
      <div className="space-y-3">
        {policies.map((pol) => {
          const mc = pol.match_conditions || {};
          return (
            <div key={pol.id} className="rounded-2xl border border-slate-200 bg-white p-4">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] font-bold text-slate-600">
                      #{pol.apply_order}
                    </span>
                    <span className="text-sm font-semibold text-slate-900">{pol.name}</span>
                    {pol.is_default && (
                      <span className="rounded-full bg-violet-100 px-2 py-0.5 text-[10px] font-semibold text-violet-800">
                        Predeterminada
                      </span>
                    )}
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                        pol.calendar_mode === "24x7"
                          ? "bg-orange-100 text-orange-800"
                          : "bg-slate-100 text-slate-700"
                      }`}
                    >
                      {pol.calendar_mode === "24x7" ? "24×7" : "Horario laboral"}
                    </span>
                    <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[10px] text-amber-800">
                      Alerta {pol.warning_threshold_pct}%
                    </span>
                    {mc.vip_only && (
                      <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-bold text-rose-800">
                        Solo VIP
                      </span>
                    )}
                    {(mc.category_ids || []).map((cid) => (
                      <span
                        key={cid}
                        className="rounded-full bg-blue-50 px-2 py-0.5 text-[10px] text-blue-800"
                      >
                        Cat: {catName.get(cid) || cid}
                      </span>
                    ))}
                    {(mc.service_item_ids || []).map((sid) => (
                      <span
                        key={sid}
                        className="rounded-full bg-indigo-50 px-2 py-0.5 text-[10px] text-indigo-800"
                      >
                        Serv: {svcName.get(sid) || sid}
                      </span>
                    ))}
                    {(mc.locations || []).length > 0 && (
                      <span className="rounded-full bg-teal-50 px-2 py-0.5 text-[10px] text-teal-800">
                        Sitios: {(mc.locations || []).join(", ")}
                      </span>
                    )}
                  </div>
                  {pol.description && <p className="mt-0.5 text-xs text-slate-500">{pol.description}</p>}
                </div>
                <div className="flex items-center gap-2">
                  <select
                    value={pol.calendar_mode}
                    onChange={(e) =>
                      handleUpdatePolicy(pol, {
                        calendar_mode: e.target.value as "business_hours" | "24x7",
                      })
                    }
                    className="rounded-lg border border-slate-200 bg-white px-2 py-1 text-xs"
                  >
                    <option value="business_hours">Horario laboral</option>
                    <option value="24x7">24×7</option>
                  </select>
                  {!pol.is_default && (
                    <button
                      type="button"
                      onClick={() => handleUpdatePolicy(pol, { is_default: true })}
                      className="cursor-pointer rounded-lg border border-slate-200 px-2.5 py-1 text-[11px] font-medium text-slate-600 hover:bg-slate-50"
                    >
                      Hacer default
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => handleDeletePolicy(pol)}
                    className="cursor-pointer rounded-lg p-1 text-slate-400 hover:bg-red-50 hover:text-red-600"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>

              <div className="grid gap-2 md:grid-cols-4">
                {PRIO_KEYS.map(({ key, label }) => {
                  const t = pol.targets_by_priority?.[key] || DEFAULT_TARGETS[key];
                  return (
                    <div key={key} className="rounded-xl border border-slate-100 bg-slate-50 p-2.5">
                      <p className="mb-1.5 text-[11px] font-semibold text-slate-700">{label}</p>
                      <div className="grid grid-cols-2 gap-1.5 text-[10px] text-slate-500">
                        <label>
                          Resp (min)
                          <input
                            type="number"
                            min={1}
                            defaultValue={t.response_minutes}
                            onBlur={(e) => {
                              const val = Math.max(1, Number(e.target.value) || t.response_minutes);
                              handleUpdatePolicy(pol, {
                                targets_by_priority: {
                                  ...pol.targets_by_priority,
                                  [key]: { ...t, response_minutes: val },
                                },
                              });
                            }}
                            className="mt-0.5 w-full rounded border border-slate-200 bg-white px-1.5 py-0.5 text-xs text-slate-900"
                          />
                        </label>
                        <label>
                          Resol (min)
                          <input
                            type="number"
                            min={1}
                            defaultValue={t.resolution_minutes}
                            onBlur={(e) => {
                              const val = Math.max(
                                1,
                                Number(e.target.value) || t.resolution_minutes
                              );
                              handleUpdatePolicy(pol, {
                                targets_by_priority: {
                                  ...pol.targets_by_priority,
                                  [key]: { ...t, resolution_minutes: val },
                                },
                              });
                            }}
                            className="mt-0.5 w-full rounded border border-slate-200 bg-white px-1.5 py-0.5 text-xs text-slate-900"
                          />
                        </label>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          );
        })}
      </div>

      {/* Create SLA Policy */}
      <div className="rounded-2xl border border-slate-200 bg-[#FAFAFC] p-4">
        <h4 className="mb-3 text-xs font-semibold text-slate-800">
          Nueva Política SLA (con alcance por servicio, categoría, sitio o VIP)
        </h4>
        <div className="grid gap-2.5 md:grid-cols-4">
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Nombre (ej. SLA Sede Central VIP)"
            className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs md:col-span-2"
          />
          <select
            value={calendarMode}
            onChange={(e) => setCalendarMode(e.target.value as "business_hours" | "24x7")}
            className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs"
          >
            <option value="business_hours">Horario laboral</option>
            <option value="24x7">Continuo 24×7</option>
          </select>
          <div className="flex gap-1.5">
            <input
              type="number"
              min={1}
              max={999}
              value={applyOrder}
              onChange={(e) => setApplyOrder(Number(e.target.value) || 50)}
              className="w-1/2 rounded-xl border border-slate-200 bg-white px-2.5 py-2 text-xs"
              title="Orden de prioridad (menor = se evalúa primero)"
              placeholder="Orden"
            />
            <input
              type="number"
              min={10}
              max={99}
              value={warningPct}
              onChange={(e) => setWarningPct(Number(e.target.value) || 75)}
              className="w-1/2 rounded-xl border border-slate-200 bg-white px-2.5 py-2 text-xs"
              title="% de advertencia antes de vencer"
              placeholder="Alerta %"
            />
          </div>

          <select
            value={matchServiceId}
            onChange={(e) => setMatchServiceId(e.target.value)}
            className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs"
          >
            <option value="">Cualquier servicio</option>
            {services.map((s) => (
              <option key={s.id} value={s.id}>
                Servicio: {s.name}
              </option>
            ))}
          </select>
          <select
            value={matchCategoryId}
            onChange={(e) => setMatchCategoryId(e.target.value)}
            className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs"
          >
            <option value="">Cualquier categoría</option>
            {categories.map((c) => (
              <option key={c.id} value={c.id}>
                Categoría: {c.name}
              </option>
            ))}
          </select>
          <input
            value={matchLocations}
            onChange={(e) => setMatchLocations(e.target.value)}
            placeholder="Sitios/clientes (ej. Zona Libre, Panamá)"
            className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs"
          />
          <div className="flex items-center gap-3 px-1 text-xs text-slate-700">
            <label className="flex cursor-pointer items-center gap-1.5">
              <input
                type="checkbox"
                checked={vipOnly}
                onChange={(e) => setVipOnly(e.target.checked)}
              />
              Solo VIP
            </label>
            <label className="flex cursor-pointer items-center gap-1.5">
              <input
                type="checkbox"
                checked={isDefault}
                onChange={(e) => setIsDefault(e.target.checked)}
              />
              Default
            </label>
          </div>
          <input
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Descripción breve (opcional)"
            className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs md:col-span-4"
          />
        </div>

        <div className="mt-3 grid gap-2 md:grid-cols-4">
          {PRIO_KEYS.map(({ key, label }) => {
            const t = targets[key] || DEFAULT_TARGETS[key];
            return (
              <div key={key} className="rounded-xl border border-slate-200 bg-white p-2.5">
                <p className="mb-1 text-[11px] font-semibold text-slate-700">{label}</p>
                <div className="grid grid-cols-2 gap-1.5 text-[10px] text-slate-500">
                  <label>
                    Resp (m)
                    <input
                      type="number"
                      min={1}
                      value={t.response_minutes}
                      onChange={(e) =>
                        setTargets((prev) => ({
                          ...prev,
                          [key]: { ...t, response_minutes: Math.max(1, Number(e.target.value) || 15) },
                        }))
                      }
                      className="mt-0.5 w-full rounded border border-slate-200 px-1.5 py-0.5 text-xs"
                    />
                  </label>
                  <label>
                    Resol (m)
                    <input
                      type="number"
                      min={1}
                      value={t.resolution_minutes}
                      onChange={(e) =>
                        setTargets((prev) => ({
                          ...prev,
                          [key]: {
                            ...t,
                            resolution_minutes: Math.max(1, Number(e.target.value) || 60),
                          },
                        }))
                      }
                      className="mt-0.5 w-full rounded border border-slate-200 px-1.5 py-0.5 text-xs"
                    />
                  </label>
                </div>
              </div>
            );
          })}
        </div>

        <div className="mt-3 flex justify-end">
          <button
            type="button"
            onClick={handleCreatePolicy}
            className="flex cursor-pointer items-center gap-1.5 rounded-full bg-slate-900 px-5 py-2 text-xs font-semibold text-white hover:bg-slate-800"
          >
            <Plus className="h-3.5 w-3.5" /> Crear política SLA
          </button>
        </div>
      </div>

      {/* Escalation Rules (L1/L2/L3 Functional & Hierarchical) */}
      <div className="rounded-2xl border border-slate-200 p-4">
        <div className="mb-3 flex items-center gap-2">
          <ArrowUpRight className="h-4 w-4 text-violet-600" />
          <h4 className="text-xs font-semibold text-slate-800">
            Reglas de Escalamiento Automático (Funcional L1/L2/L3 y Jerárquico a Supervisor)
          </h4>
        </div>

        <div className="mb-4 grid gap-2 rounded-xl border border-slate-100 bg-slate-50 p-3 md:grid-cols-3">
          <input
            value={ruleName}
            onChange={(e) => setRuleName(e.target.value)}
            placeholder="Nombre de regla (ej. Escalar L1→L2 si vence SLA)"
            className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs md:col-span-2"
          />
          <select
            value={ruleTrigger}
            onChange={(e) => setRuleTrigger(e.target.value)}
            className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
          >
            {Object.entries(TRIGGER_LABELS).map(([k, lbl]) => (
              <option key={k} value={k}>
                {lbl}
              </option>
            ))}
          </select>

          {ruleTrigger === "time_in_status" && (
            <>
              <input
                value={ruleStatusCode}
                onChange={(e) => setRuleStatusCode(e.target.value)}
                placeholder="Estado (ej. nuevo)"
                className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
              />
              <input
                type="number"
                min={1}
                value={ruleMinutes}
                onChange={(e) => setRuleMinutes(Number(e.target.value) || 60)}
                placeholder="Minutos en estado"
                className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
              />
            </>
          )}

          <select
            value={ruleType}
            onChange={(e) => setRuleType(e.target.value as "functional" | "hierarchical")}
            className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
          >
            <option value="functional">Funcional (escalar a grupo L2/L3)</option>
            <option value="hierarchical">Jerárquico (notificar supervisor)</option>
          </select>

          {ruleType === "functional" ? (
            <select
              value={ruleTargetGroupId}
              onChange={(e) => setRuleTargetGroupId(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
            >
              <option value="">Grupo destino...</option>
              {groups.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.name} ({g.support_level || "L2"})
                </option>
              ))}
            </select>
          ) : (
            <select
              value={ruleTargetSupervisorId}
              onChange={(e) => setRuleTargetSupervisorId(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
            >
              <option value="">Supervisor del grupo / catálogo</option>
              {users.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.display_name} ({u.upn})
                </option>
              ))}
            </select>
          )}

          <div className="flex gap-2">
            <select
              value={ruleTargetLevel}
              onChange={(e) => setRuleTargetLevel(e.target.value as "L1" | "L2" | "L3")}
              className="w-24 rounded-xl border border-slate-200 bg-white px-2 py-1.5 text-xs"
            >
              <option value="L1">L1</option>
              <option value="L2">L2</option>
              <option value="L3">L3</option>
            </select>
            <button
              type="button"
              onClick={handleCreateRule}
              className="flex flex-1 cursor-pointer items-center justify-center gap-1 rounded-xl bg-violet-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-violet-700"
            >
              <Plus className="h-3.5 w-3.5" /> Agregar regla
            </button>
          </div>
        </div>

        <div className="space-y-2">
          {rules.map((r) => (
            <div
              key={r.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs"
            >
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                      r.escalation_type === "functional"
                        ? "bg-blue-100 text-blue-800"
                        : "bg-purple-100 text-purple-800"
                    }`}
                  >
                    {r.escalation_type === "functional" ? "Funcional" : "Jerárquico"}
                  </span>
                  <span className="font-semibold text-slate-900">{r.name}</span>
                </div>
                <p className="mt-0.5 text-[11px] text-slate-500">
                  Disparador: {TRIGGER_LABELS[r.trigger_type] || r.trigger_type}
                  {r.trigger_type === "time_in_status" && r.trigger_minutes
                    ? ` (${r.trigger_status_code || "cualquiera"} > ${r.trigger_minutes} min)`
                    : ""}
                  {r.target_group_id ? ` · Grupo: ${grpName.get(r.target_group_id) || r.target_group_id}` : ""}
                  {r.target_supervisor_id
                    ? ` · Supervisor: ${usrName.get(r.target_supervisor_id) || r.target_supervisor_id}`
                    : ""}
                  {r.target_support_level ? ` · Nivel ${r.target_support_level}` : ""}
                </p>
              </div>
              <button
                type="button"
                onClick={() => handleDeleteRule(r.id)}
                className="cursor-pointer rounded p-1 text-slate-400 hover:bg-red-50 hover:text-red-600"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
          {rules.length === 0 && (
            <p className="text-xs text-slate-400">
              No hay reglas de escalamiento registradas todavía.
            </p>
          )}
        </div>
      </div>
    </div>
  );
}
