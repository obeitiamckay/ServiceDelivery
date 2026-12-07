import { useEffect, useState } from "react";
import { ArrowRight, CheckCircle2, GitBranch, Plus, Sparkles, Trash2 } from "lucide-react";
import { apiFetch } from "../../lib/api";

interface TicketStatusItem {
  id: string;
  code: string;
  name: string;
  color: string;
  clock_behavior: "running" | "paused" | "stopped" | "excluded";
  tracks_metric: string;
  followup_trigger_minutes: number | null;
  auto_close_minutes: number | null;
  require_end_user_close: boolean;
  is_terminal: boolean;
  is_initial?: boolean;
  is_reopen_status?: boolean;
  sort_order: number;
}

interface TransitionItem {
  id: string;
  from_status_code: string;
  to_status_code: string;
  label: string;
  allowed_role_codes: string[];
  required_fields: string[];
  is_active: boolean;
  sort_order: number;
}

interface LifecycleConfigEditorProps {
  catalogId: string;
  token: string;
  onChanged?: () => void;
}

const REQUIRED_FIELD_OPTIONS = [
  { key: "root_cause", label: "Causa raíz" },
  { key: "solution", label: "Solución aplicada" },
  { key: "cancel_reason", label: "Motivo de cancelación" },
  { key: "hold_reason", label: "Motivo de espera" },
  { key: "estimated_resume_at", label: "Fecha estimada de reanudación" },
  { key: "reopen_reason", label: "Motivo de reapertura" },
];

const ROLE_OPTIONS = [
  { code: "admin_global", label: "Admin Global" },
  { code: "supervisor", label: "Supervisor" },
  { code: "technician", label: "Técnico" },
  { code: "end_user", label: "Usuario Final" },
];

const CLOCK_LABELS: Record<string, string> = {
  running: "Corriendo SLA",
  paused: "SLA en Pausa",
  stopped: "Detenido",
  excluded: "Excluido de KPIs",
};

export function LifecycleConfigEditor({
  catalogId,
  token,
  onChanged,
}: LifecycleConfigEditorProps) {
  const [statuses, setStatuses] = useState<TicketStatusItem[]>([]);
  const [transitions, setTransitions] = useState<TransitionItem[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Create status form
  const [stCode, setStCode] = useState("");
  const [stName, setStName] = useState("");
  const [stColor, setStColor] = useState("#7C3AED");
  const [stClock, setStClock] = useState<"running" | "paused" | "stopped" | "excluded">("running");

  // Create transition form
  const [fromCode, setFromCode] = useState("");
  const [toCode, setToCode] = useState("");
  const [trLabel, setTrLabel] = useState("");
  const [trRoles, setTrRoles] = useState<string[]>(["admin_global", "supervisor", "technician"]);
  const [trReqFields, setTrReqFields] = useState<string[]>([]);

  const loadAll = async () => {
    if (!catalogId) return;
    try {
      const [stRows, trRows] = await Promise.all([
        apiFetch<TicketStatusItem[]>(`/api/v1/catalogs/${catalogId}/statuses`, token),
        apiFetch<TransitionItem[]>(`/api/v1/catalogs/${catalogId}/transitions`, token),
      ]);
      setStatuses(stRows);
      setTransitions(trRows);
      if (stRows.length >= 2 && !fromCode) {
        setFromCode(stRows[0].code);
        setToCode(stRows[1].code);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando ciclo de vida");
    }
  };

  useEffect(() => {
    loadAll();
  }, [catalogId, token]);

  const applyItilDefaults = async () => {
    setError(null);
    setMsg(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/statuses/apply-itil`, token, {
        method: "POST",
      });
      await apiFetch(`/api/v1/catalogs/${catalogId}/transitions/apply-itil-defaults`, token, {
        method: "POST",
      });
      await loadAll();
      setMsg("Estados ITIL (incluyendo Reabierto) y grafo de transiciones cargados.");
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error aplicando defaults ITIL");
    }
  };

  const handleAddStatus = async () => {
    if (!stCode.trim() || !stName.trim()) return;
    setError(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/statuses`, token, {
        method: "POST",
        body: JSON.stringify({
          code: stCode.trim().toLowerCase().replace(/[^a-z0-9_]/g, "_"),
          name: stName.trim(),
          color: stColor,
          clock_behavior: stClock,
          sort_order: statuses.length + 1,
        }),
      });
      setStCode("");
      setStName("");
      await loadAll();
      setMsg("Estado agregado al ciclo de vida.");
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo crear el estado");
    }
  };

  const handleUpdateStatus = async (st: TicketStatusItem, patch: Partial<TicketStatusItem>) => {
    setError(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/statuses/${st.id}`, token, {
        method: "PATCH",
        body: JSON.stringify(patch),
      });
      await loadAll();
      setMsg(`Estado '${st.name}' actualizado.`);
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error actualizando estado");
    }
  };

  const handleDeleteStatus = async (st: TicketStatusItem) => {
    setError(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/statuses/${st.id}`, token, {
        method: "DELETE",
      });
      await loadAll();
      setMsg(`Estado '${st.name}' eliminado.`);
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error eliminando estado");
    }
  };

  const handleAddTransition = async () => {
    if (!fromCode || !toCode || !trLabel.trim()) return;
    setError(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/transitions`, token, {
        method: "POST",
        body: JSON.stringify({
          from_status_code: fromCode,
          to_status_code: toCode,
          label: trLabel.trim(),
          allowed_role_codes: trRoles,
          required_fields: trReqFields,
          sort_order: transitions.length + 1,
        }),
      });
      setTrLabel("");
      setTrReqFields([]);
      await loadAll();
      setMsg("Transición agregada al grafo.");
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error creando transición");
    }
  };

  const handleToggleTransitionField = async (tr: TransitionItem, fieldKey: string) => {
    const has = tr.required_fields.includes(fieldKey);
    const next = has
      ? tr.required_fields.filter((f) => f !== fieldKey)
      : [...tr.required_fields, fieldKey];
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/transitions/${tr.id}`, token, {
        method: "PATCH",
        body: JSON.stringify({ required_fields: next }),
      });
      await loadAll();
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error actualizando transición");
    }
  };

  const handleDeleteTransition = async (tr: TransitionItem) => {
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/transitions/${tr.id}`, token, {
        method: "DELETE",
      });
      await loadAll();
      setMsg(`Transición '${tr.from_status_code} → ${tr.to_status_code}' eliminada.`);
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error eliminando transición");
    }
  };

  const statusMap = new Map(statuses.map((s) => [s.code, s]));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <GitBranch className="h-5 w-5 text-violet-600" />
          <h3 className="text-base font-semibold text-slate-900">
            Ciclo de Vida del Ticket y Grafo de Transiciones
          </h3>
        </div>
        <button
          type="button"
          onClick={applyItilDefaults}
          className="flex cursor-pointer items-center gap-1.5 rounded-full border border-violet-200 bg-violet-50 px-4 py-1.5 text-xs font-semibold text-violet-800 hover:bg-violet-100"
        >
          <Sparkles className="h-3.5 w-3.5" /> Precargar flujo ITIL por defecto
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

      {/* Visual flow preview */}
      {statuses.length > 0 && (
        <div className="rounded-2xl border border-slate-200 bg-[#FAFAFC] p-4">
          <p className="mb-3 text-xs font-semibold text-slate-700">
            Vista visual del flujo ({statuses.length} estados · {transitions.length} transiciones)
          </p>
          <div className="flex flex-wrap items-center gap-2">
            {statuses.map((st) => {
              const outgoing = transitions.filter((t) => t.from_status_code === st.code);
              return (
                <div
                  key={st.id}
                  className="rounded-xl border border-slate-200 bg-white p-2.5 shadow-2xs"
                >
                  <div className="flex items-center gap-2">
                    <span
                      className="h-2.5 w-2.5 rounded-full"
                      style={{ backgroundColor: st.color }}
                    />
                    <span className="text-xs font-semibold text-slate-900">{st.name}</span>
                    {st.is_initial && (
                      <span className="rounded bg-violet-100 px-1.5 py-0.5 text-[9px] font-semibold text-violet-700">
                        INICIAL
                      </span>
                    )}
                    {st.is_reopen_status && (
                      <span className="rounded bg-rose-100 px-1.5 py-0.5 text-[9px] font-semibold text-rose-700">
                        REAPERTURA
                      </span>
                    )}
                    {st.is_terminal && (
                      <span className="rounded bg-slate-200 px-1.5 py-0.5 text-[9px] font-semibold text-slate-700">
                        FINAL
                      </span>
                    )}
                  </div>
                  <p className="mt-1 text-[10px] text-slate-500">
                    {CLOCK_LABELS[st.clock_behavior] || st.clock_behavior}
                  </p>
                  {outgoing.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1 border-t border-slate-100 pt-1.5">
                      {outgoing.map((t) => (
                        <span
                          key={t.id}
                          className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 text-[10px] text-slate-700"
                        >
                          <ArrowRight className="h-2.5 w-2.5 text-violet-600" />
                          {statusMap.get(t.to_status_code)?.name ?? t.to_status_code}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Statuses table + creation */}
      <div className="rounded-2xl border border-slate-200 p-4">
        <h4 className="mb-3 text-xs font-semibold text-slate-800">Catálogo de Estados</h4>
        <div className="mb-3 grid gap-2 md:grid-cols-5">
          <input
            value={stCode}
            onChange={(e) => setStCode(e.target.value)}
            placeholder="código (ej. en_revision)"
            className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs font-mono"
          />
          <input
            value={stName}
            onChange={(e) => setStName(e.target.value)}
            placeholder="Nombre visible"
            className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
          />
          <select
            value={stClock}
            onChange={(e) =>
              setStClock(e.target.value as "running" | "paused" | "stopped" | "excluded")
            }
            className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
          >
            <option value="running">Reloj corriendo (SLA activo)</option>
            <option value="paused">Reloj en pausa (espera)</option>
            <option value="stopped">Reloj detenido</option>
            <option value="excluded">Excluido de métricas</option>
          </select>
          <div className="flex items-center gap-2">
            <input
              type="color"
              value={stColor}
              onChange={(e) => setStColor(e.target.value)}
              className="h-8 w-10 cursor-pointer rounded border border-slate-200"
            />
            <span className="text-[11px] font-mono text-slate-500">{stColor}</span>
          </div>
          <button
            type="button"
            onClick={handleAddStatus}
            className="flex cursor-pointer items-center justify-center gap-1 rounded-xl bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800"
          >
            <Plus className="h-3.5 w-3.5" /> Agregar estado
          </button>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-slate-100 text-[11px] text-slate-500">
                <th className="py-2 pr-3">Estado</th>
                <th className="py-2 pr-3">Comportamiento SLA</th>
                <th className="py-2 pr-3">Flags</th>
                <th className="py-2 pr-3">Auto-cierre (min)</th>
                <th className="py-2 text-right">Acciones</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {statuses.map((st) => (
                <tr key={st.id}>
                  <td className="py-2 pr-3">
                    <div className="flex items-center gap-2">
                      <span
                        className="h-3 w-3 rounded-full"
                        style={{ backgroundColor: st.color }}
                      />
                      <div>
                        <p className="font-semibold text-slate-900">{st.name}</p>
                        <p className="font-mono text-[10px] text-slate-400">{st.code}</p>
                      </div>
                    </div>
                  </td>
                  <td className="py-2 pr-3">
                    <select
                      value={st.clock_behavior}
                      onChange={(e) =>
                        handleUpdateStatus(st, {
                          clock_behavior: e.target.value as TicketStatusItem["clock_behavior"],
                        })
                      }
                      className="rounded-lg border border-slate-200 bg-white px-2 py-1 text-xs"
                    >
                      <option value="running">Corriendo</option>
                      <option value="paused">En pausa</option>
                      <option value="stopped">Detenido</option>
                      <option value="excluded">Excluido</option>
                    </select>
                  </td>
                  <td className="py-2 pr-3">
                    <div className="flex flex-wrap gap-2 text-[11px]">
                      <label className="flex cursor-pointer items-center gap-1">
                        <input
                          type="checkbox"
                          checked={Boolean(st.is_initial)}
                          onChange={(e) => handleUpdateStatus(st, { is_initial: e.target.checked })}
                        />
                        Inicial
                      </label>
                      <label className="flex cursor-pointer items-center gap-1">
                        <input
                          type="checkbox"
                          checked={Boolean(st.is_reopen_status)}
                          onChange={(e) =>
                            handleUpdateStatus(st, { is_reopen_status: e.target.checked })
                          }
                        />
                        Reapertura
                      </label>
                      <label className="flex cursor-pointer items-center gap-1">
                        <input
                          type="checkbox"
                          checked={st.is_terminal}
                          onChange={(e) =>
                            handleUpdateStatus(st, { is_terminal: e.target.checked })
                          }
                        />
                        Terminal
                      </label>
                    </div>
                  </td>
                  <td className="py-2 pr-3">
                    <input
                      type="number"
                      min={1}
                      value={st.auto_close_minutes ?? ""}
                      placeholder="—"
                      onBlur={(e) =>
                        handleUpdateStatus(st, {
                          auto_close_minutes: e.target.value ? Number(e.target.value) : null,
                        })
                      }
                      onChange={(e) => {
                        const val = e.target.value ? Number(e.target.value) : null;
                        setStatuses((prev) =>
                          prev.map((x) => (x.id === st.id ? { ...x, auto_close_minutes: val } : x))
                        );
                      }}
                      className="w-24 rounded-lg border border-slate-200 px-2 py-1 text-xs"
                    />
                  </td>
                  <td className="py-2 text-right">
                    <button
                      type="button"
                      onClick={() => handleDeleteStatus(st)}
                      className="cursor-pointer rounded-lg p-1 text-slate-400 hover:bg-red-50 hover:text-red-600"
                      title="Eliminar estado"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Transitions editor */}
      <div className="rounded-2xl border border-slate-200 p-4">
        <h4 className="mb-3 text-xs font-semibold text-slate-800">
          Transiciones Permitidas (Origen → Destino, Roles y Campos Obligatorios)
        </h4>

        <div className="mb-4 space-y-2 rounded-xl border border-slate-100 bg-slate-50 p-3">
          <div className="grid gap-2 md:grid-cols-4">
            <select
              value={fromCode}
              onChange={(e) => setFromCode(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
            >
              <option value="">Origen...</option>
              {statuses.map((s) => (
                <option key={s.code} value={s.code}>
                  {s.name} ({s.code})
                </option>
              ))}
            </select>
            <select
              value={toCode}
              onChange={(e) => setToCode(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
            >
              <option value="">Destino...</option>
              {statuses.map((s) => (
                <option key={s.code} value={s.code}>
                  {s.name} ({s.code})
                </option>
              ))}
            </select>
            <input
              value={trLabel}
              onChange={(e) => setTrLabel(e.target.value)}
              placeholder="Acción (ej. Resolver ticket)"
              className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
            />
            <button
              type="button"
              onClick={handleAddTransition}
              className="flex cursor-pointer items-center justify-center gap-1 rounded-xl bg-violet-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-violet-700"
            >
              <Plus className="h-3.5 w-3.5" /> Agregar transición
            </button>
          </div>
          <div className="flex flex-wrap items-center gap-3 text-[11px] text-slate-600">
            <span className="font-semibold">Roles:</span>
            {ROLE_OPTIONS.map((r) => (
              <label key={r.code} className="flex cursor-pointer items-center gap-1">
                <input
                  type="checkbox"
                  checked={trRoles.includes(r.code)}
                  onChange={(e) =>
                    setTrRoles((prev) =>
                      e.target.checked ? [...prev, r.code] : prev.filter((x) => x !== r.code)
                    )
                  }
                />
                {r.label}
              </label>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-3 text-[11px] text-slate-600">
            <span className="font-semibold">Campos obligatorios:</span>
            {REQUIRED_FIELD_OPTIONS.map((f) => (
              <label key={f.key} className="flex cursor-pointer items-center gap-1">
                <input
                  type="checkbox"
                  checked={trReqFields.includes(f.key)}
                  onChange={(e) =>
                    setTrReqFields((prev) =>
                      e.target.checked ? [...prev, f.key] : prev.filter((x) => x !== f.key)
                    )
                  }
                />
                {f.label}
              </label>
            ))}
          </div>
        </div>

        <div className="space-y-2">
          {transitions.map((tr) => (
            <div
              key={tr.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs"
            >
              <div className="flex items-center gap-2">
                <span className="rounded-lg bg-slate-100 px-2 py-0.5 font-medium text-slate-800">
                  {statusMap.get(tr.from_status_code)?.name ?? tr.from_status_code}
                </span>
                <ArrowRight className="h-3.5 w-3.5 text-violet-600" />
                <span className="rounded-lg bg-violet-50 px-2 py-0.5 font-medium text-violet-900">
                  {statusMap.get(tr.to_status_code)?.name ?? tr.to_status_code}
                </span>
                <span className="font-semibold text-slate-700">“{tr.label}”</span>
                <span className="text-[11px] text-slate-400">
                  Roles: {tr.allowed_role_codes.length ? tr.allowed_role_codes.join(", ") : "Todos"}
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                {REQUIRED_FIELD_OPTIONS.map((f) => {
                  const active = tr.required_fields.includes(f.key);
                  return (
                    <button
                      key={f.key}
                      type="button"
                      onClick={() => handleToggleTransitionField(tr, f.key)}
                      className={`cursor-pointer rounded-full px-2 py-0.5 text-[10px] font-medium transition ${
                        active
                          ? "bg-orange-100 text-orange-800 ring-1 ring-orange-300"
                          : "bg-slate-50 text-slate-400 hover:bg-slate-100"
                      }`}
                    >
                      {f.label}
                    </button>
                  );
                })}
                <button
                  type="button"
                  onClick={() => handleDeleteTransition(tr)}
                  className="ml-1 cursor-pointer rounded-lg p-1 text-slate-400 hover:bg-red-50 hover:text-red-600"
                  title="Eliminar transición"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          ))}
          {transitions.length === 0 && (
            <p className="text-xs text-slate-400">
              No hay transiciones definidas. Usa “Precargar flujo ITIL por defecto” para empezar.
            </p>
          )}
        </div>
      </div>
    </div>
  );
}
