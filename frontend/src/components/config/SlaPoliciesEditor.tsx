import { useEffect, useState } from "react";
import { CheckCircle2, Plus, ShieldCheck, Sparkles, Trash2 } from "lucide-react";
import { apiFetch } from "../../lib/api";

interface PriorityTarget {
  response_minutes: number;
  resolution_minutes: number;
}

interface SlaPolicyItem {
  id: string;
  name: string;
  description: string | null;
  calendar_mode: "business_hours" | "24x7";
  is_default: boolean;
  apply_order: number;
  warning_threshold_pct: number;
  targets_by_priority: Record<string, PriorityTarget>;
  is_active: boolean;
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

export function SlaPoliciesEditor({ catalogId, token, onChanged }: SlaPoliciesEditorProps) {
  const [policies, setPolicies] = useState<SlaPolicyItem[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [calendarMode, setCalendarMode] = useState<"business_hours" | "24x7">("business_hours");
  const [warningPct, setWarningPct] = useState(75);
  const [isDefault, setIsDefault] = useState(false);
  const [targets, setTargets] = useState<Record<string, PriorityTarget>>(DEFAULT_TARGETS);

  const loadPolicies = async () => {
    if (!catalogId) return;
    try {
      const rows = await apiFetch<SlaPolicyItem[]>(
        `/api/v1/catalogs/${catalogId}/sla-policies`,
        token
      );
      setPolicies(rows);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando políticas SLA");
    }
  };

  useEffect(() => {
    loadPolicies();
  }, [catalogId, token]);

  const applyDefaults = async () => {
    setError(null);
    setMsg(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/sla-policies/apply-defaults`, token, {
        method: "POST",
      });
      await loadPolicies();
      setMsg("Políticas SLA iniciales (Horario Laboral y 24×7) aplicadas.");
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error aplicando políticas iniciales");
    }
  };

  const handleCreate = async () => {
    if (!name.trim()) return;
    setError(null);
    setMsg(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/sla-policies`, token, {
        method: "POST",
        body: JSON.stringify({
          name: name.trim(),
          description: description.trim() || null,
          calendar_mode: calendarMode,
          is_default: isDefault || policies.length === 0,
          warning_threshold_pct: warningPct,
          targets_by_priority: targets,
        }),
      });
      setName("");
      setDescription("");
      setIsDefault(false);
      await loadPolicies();
      setMsg("Política SLA creada correctamente.");
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error creando política SLA");
    }
  };

  const handleUpdate = async (pol: SlaPolicyItem, patch: Partial<SlaPolicyItem>) => {
    setError(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/sla-policies/${pol.id}`, token, {
        method: "PATCH",
        body: JSON.stringify(patch),
      });
      await loadPolicies();
      setMsg(`Política '${pol.name}' actualizada.`);
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error actualizando política SLA");
    }
  };

  const handleDelete = async (pol: SlaPolicyItem) => {
    setError(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/sla-policies/${pol.id}`, token, {
        method: "DELETE",
      });
      await loadPolicies();
      setMsg(`Política '${pol.name}' eliminada.`);
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error eliminando política SLA");
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <ShieldCheck className="h-5 w-5 text-violet-600" />
          <h3 className="text-base font-semibold text-slate-900">
            Políticas SLA (Respuesta y Resolución por Prioridad)
          </h3>
        </div>
        <button
          type="button"
          onClick={applyDefaults}
          className="flex cursor-pointer items-center gap-1.5 rounded-full border border-violet-200 bg-violet-50 px-4 py-1.5 text-xs font-semibold text-violet-800 hover:bg-violet-100"
        >
          <Sparkles className="h-3.5 w-3.5" /> Cargar políticas SLA recomendadas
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

      {/* Existing policies */}
      <div className="space-y-3">
        {policies.map((pol) => (
          <div key={pol.id} className="rounded-2xl border border-slate-200 bg-white p-4">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="flex items-center gap-2">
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
                </div>
                {pol.description && <p className="text-xs text-slate-500">{pol.description}</p>}
              </div>
              <div className="flex items-center gap-2">
                <select
                  value={pol.calendar_mode}
                  onChange={(e) =>
                    handleUpdate(pol, {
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
                    onClick={() => handleUpdate(pol, { is_default: true })}
                    className="cursor-pointer rounded-lg border border-slate-200 px-2.5 py-1 text-[11px] font-medium text-slate-600 hover:bg-slate-50"
                  >
                    Hacer default
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => handleDelete(pol)}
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
                            handleUpdate(pol, {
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
                            const val = Math.max(1, Number(e.target.value) || t.resolution_minutes);
                            handleUpdate(pol, {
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
        ))}
        {policies.length === 0 && (
          <p className="text-xs text-slate-400">
            No hay políticas SLA configuradas. Puedes cargar las recomendadas o crear una abajo.
          </p>
        )}
      </div>

      {/* Create policy form */}
      <div className="rounded-2xl border border-slate-200 bg-[#FAFAFC] p-4">
        <h4 className="mb-3 text-xs font-semibold text-slate-800">Nueva Política SLA</h4>
        <div className="grid gap-3 md:grid-cols-4">
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Nombre (ej. SLA Servicios VIP)"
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
          <input
            type="number"
            min={10}
            max={99}
            value={warningPct}
            onChange={(e) => setWarningPct(Number(e.target.value) || 75)}
            className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs"
            placeholder="Alerta (%)"
            title="Porcentaje de advertencia"
          />
          <input
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Descripción breve (opcional)"
            className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs md:col-span-3"
          />
          <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-700">
            <input
              type="checkbox"
              checked={isDefault}
              onChange={(e) => setIsDefault(e.target.checked)}
            />
            Política predeterminada
          </label>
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
            onClick={handleCreate}
            className="flex cursor-pointer items-center gap-1.5 rounded-full bg-slate-900 px-5 py-2 text-xs font-semibold text-white hover:bg-slate-800"
          >
            <Plus className="h-3.5 w-3.5" /> Crear política SLA
          </button>
        </div>
      </div>
    </div>
  );
}
