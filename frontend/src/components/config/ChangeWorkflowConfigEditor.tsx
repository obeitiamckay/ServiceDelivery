import { useEffect, useState } from "react";
import { CheckCircle2, Save, ShieldCheck } from "lucide-react";
import { apiFetch } from "../../lib/api";

export interface ChangeTypeConfigItem {
  id: string;
  change_type: "estandar" | "normal" | "emergencia";
  display_name: string;
  description: string | null;
  requires_evaluation: boolean;
  requires_approval: boolean;
  min_approvals_required: number;
  approver_user_ids: string[];
  approver_role_codes: string[];
  min_lead_time_hours: number;
  require_change_window: boolean;
  allow_conflict_override: boolean;
  requires_post_impl_review: boolean;
  default_duration_minutes: number;
}

interface UserOption {
  id: string;
  upn: string;
  display_name: string;
}

interface RoleOption {
  id: string;
  code: string;
  name: string;
}

interface ChangeWorkflowConfigEditorProps {
  catalogId: string;
  token: string;
  onSaved?: () => void;
}

export function ChangeWorkflowConfigEditor({
  catalogId,
  token,
  onSaved,
}: ChangeWorkflowConfigEditorProps) {
  const [configs, setConfigs] = useState<ChangeTypeConfigItem[]>([]);
  const [users, setUsers] = useState<UserOption[]>([]);
  const [roles, setRoles] = useState<RoleOption[]>([]);
  const [savingType, setSavingType] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadAll = async () => {
    if (!catalogId) return;
    try {
      const [cfgs, uRows, rRows] = await Promise.all([
        apiFetch<ChangeTypeConfigItem[]>(
          `/api/v1/catalogs/${catalogId}/change-type-configs`,
          token
        ),
        apiFetch<UserOption[]>("/api/v1/rbac/users", token).catch(() => []),
        apiFetch<RoleOption[]>("/api/v1/rbac/roles", token).catch(() => []),
      ]);
      setConfigs(cfgs);
      setUsers(uRows);
      setRoles(rRows);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando flujos de cambio");
    }
  };

  useEffect(() => {
    loadAll();
  }, [catalogId, token]);

  const patchLocal = (changeType: string, patch: Partial<ChangeTypeConfigItem>) => {
    setConfigs((prev) =>
      prev.map((c) => (c.change_type === changeType ? { ...c, ...patch } : c))
    );
  };

  const toggleListValue = (
    cfg: ChangeTypeConfigItem,
    field: "approver_user_ids" | "approver_role_codes",
    val: string
  ) => {
    const current = cfg[field] || [];
    const next = current.includes(val) ? current.filter((x) => x !== val) : [...current, val];
    patchLocal(cfg.change_type, { [field]: next });
  };

  const handleSave = async (cfg: ChangeTypeConfigItem) => {
    setSavingType(cfg.change_type);
    setError(null);
    setMsg(null);
    try {
      await apiFetch(
        `/api/v1/catalogs/${catalogId}/change-type-configs/${cfg.change_type}`,
        token,
        {
          method: "PUT",
          body: JSON.stringify({
            display_name: cfg.display_name,
            description: cfg.description,
            requires_evaluation: cfg.requires_evaluation,
            requires_approval: cfg.requires_approval,
            min_approvals_required: cfg.min_approvals_required,
            approver_user_ids: cfg.approver_user_ids,
            approver_role_codes: cfg.approver_role_codes,
            min_lead_time_hours: cfg.min_lead_time_hours,
            require_change_window: cfg.require_change_window,
            allow_conflict_override: cfg.allow_conflict_override,
            requires_post_impl_review: cfg.requires_post_impl_review,
            default_duration_minutes: cfg.default_duration_minutes,
          }),
        }
      );
      setMsg(`Flujo '${cfg.display_name}' guardado correctamente.`);
      onSaved?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error guardando configuración de cambio");
    } finally {
      setSavingType(null);
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex items-center gap-2">
        <ShieldCheck className="h-5 w-5 text-violet-600" />
        <div>
          <h3 className="text-base font-semibold text-slate-900">
            Flujos de Cambio y Reglas CAB por Tipo
          </h3>
          <p className="text-xs text-slate-500">
            Define qué etapas, aprobadores CAB, tiempos de antelación y validaciones de ventana
            aplican a cada tipo de cambio (Estándar, Normal y Emergencia).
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

      <div className="space-y-4">
        {configs.map((cfg) => (
          <div
            key={cfg.change_type}
            className="space-y-3 rounded-2xl border border-slate-200 bg-slate-50/40 p-4"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="rounded-full bg-violet-100 px-2.5 py-0.5 text-[11px] font-bold uppercase text-violet-800">
                  {cfg.change_type}
                </span>
                <input
                  value={cfg.display_name}
                  onChange={(e) => patchLocal(cfg.change_type, { display_name: e.target.value })}
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-900"
                />
              </div>
              <button
                type="button"
                disabled={savingType === cfg.change_type}
                onClick={() => handleSave(cfg)}
                className="gradient-primary inline-flex cursor-pointer items-center gap-1.5 rounded-full px-4 py-1.5 text-xs font-semibold text-white disabled:opacity-50"
              >
                <Save className="h-3.5 w-3.5" />
                {savingType === cfg.change_type ? "Guardando..." : "Guardar flujo"}
              </button>
            </div>

            <div className="grid gap-3 md:grid-cols-3 text-xs">
              <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2">
                <input
                  type="checkbox"
                  checked={cfg.requires_evaluation}
                  onChange={(e) =>
                    patchLocal(cfg.change_type, { requires_evaluation: e.target.checked })
                  }
                />
                <span>Requiere evaluación riesgo/impacto</span>
              </label>
              <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2">
                <input
                  type="checkbox"
                  checked={cfg.requires_approval}
                  onChange={(e) =>
                    patchLocal(cfg.change_type, { requires_approval: e.target.checked })
                  }
                />
                <span>Requiere aprobación CAB</span>
              </label>
              <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2">
                <input
                  type="checkbox"
                  checked={cfg.requires_post_impl_review}
                  onChange={(e) =>
                    patchLocal(cfg.change_type, { requires_post_impl_review: e.target.checked })
                  }
                />
                <span>Exigir revisión post-implementación (PIR)</span>
              </label>
              <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2">
                <input
                  type="checkbox"
                  checked={cfg.require_change_window}
                  onChange={(e) =>
                    patchLocal(cfg.change_type, { require_change_window: e.target.checked })
                  }
                />
                <span>Exigir ventana de mantenimiento</span>
              </label>
              <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2">
                <input
                  type="checkbox"
                  checked={cfg.allow_conflict_override}
                  onChange={(e) =>
                    patchLocal(cfg.change_type, { allow_conflict_override: e.target.checked })
                  }
                />
                <span>Permitir anular conflictos (emergencia)</span>
              </label>
            </div>

            <div className="grid gap-3 md:grid-cols-3 text-xs">
              <div>
                <label className="mb-1 block text-[11px] font-medium text-slate-600">
                  Mínimo de aprobaciones CAB
                </label>
                <input
                  type="number"
                  min={0}
                  max={20}
                  value={cfg.min_approvals_required}
                  onChange={(e) =>
                    patchLocal(cfg.change_type, {
                      min_approvals_required: Number(e.target.value) || 0,
                    })
                  }
                  className="w-full rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] font-medium text-slate-600">
                  Antelación mínima (horas)
                </label>
                <input
                  type="number"
                  min={0}
                  max={720}
                  value={cfg.min_lead_time_hours}
                  onChange={(e) =>
                    patchLocal(cfg.change_type, {
                      min_lead_time_hours: Number(e.target.value) || 0,
                    })
                  }
                  className="w-full rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] font-medium text-slate-600">
                  Duración estimada por defecto (min)
                </label>
                <input
                  type="number"
                  min={15}
                  max={10080}
                  value={cfg.default_duration_minutes}
                  onChange={(e) =>
                    patchLocal(cfg.change_type, {
                      default_duration_minutes: Number(e.target.value) || 60,
                    })
                  }
                  className="w-full rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
                />
              </div>
            </div>

            {cfg.requires_approval && (
              <div className="grid gap-3 md:grid-cols-2">
                <div>
                  <p className="mb-1 text-[11px] font-medium text-slate-600">
                    Roles autorizados a aprobar (CAB)
                  </p>
                  <div className="flex flex-wrap gap-1.5">
                    {roles.map((r) => {
                      const active = cfg.approver_role_codes.includes(r.code);
                      return (
                        <button
                          key={r.id}
                          type="button"
                          onClick={() => toggleListValue(cfg, "approver_role_codes", r.code)}
                          className={`cursor-pointer rounded-full px-2.5 py-0.5 text-[10px] font-semibold transition ${
                            active
                              ? "bg-violet-600 text-white"
                              : "border border-slate-200 bg-white text-slate-600"
                          }`}
                        >
                          {active ? "✓ " : "+ "}
                          {r.name}
                        </button>
                      );
                    })}
                  </div>
                </div>
                <div>
                  <p className="mb-1 text-[11px] font-medium text-slate-600">
                    Aprobadores CAB específicos (usuarios)
                  </p>
                  <div className="flex flex-wrap gap-1.5">
                    {users.map((u) => {
                      const active = cfg.approver_user_ids.includes(u.id);
                      return (
                        <button
                          key={u.id}
                          type="button"
                          onClick={() => toggleListValue(cfg, "approver_user_ids", u.id)}
                          className={`cursor-pointer rounded-full px-2.5 py-0.5 text-[10px] font-semibold transition ${
                            active
                              ? "bg-emerald-600 text-white"
                              : "border border-slate-200 bg-white text-slate-600"
                          }`}
                        >
                          {active ? "✓ " : "+ "}
                          {u.display_name}
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
