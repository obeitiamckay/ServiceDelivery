import { useEffect, useState } from "react";
import {
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  FastForward,
  Rocket,
  Sparkles,
} from "lucide-react";
import { apiFetch } from "../lib/api";
import { OrganizationConfigEditor } from "./config/OrganizationConfigEditor";
import { ScheduleConfigEditor } from "./config/ScheduleConfigEditor";
import { LifecycleConfigEditor } from "./config/LifecycleConfigEditor";
import { PriorityMatrixEditor } from "./config/PriorityMatrixEditor";
import { SlaPoliciesEditor } from "./config/SlaPoliciesEditor";
import { GroupsAgentsEditor } from "./config/GroupsAgentsEditor";
import { CategoriesCatalogEditor } from "./config/CategoriesCatalogEditor";
import { EmailConfigEditor } from "./config/EmailConfigEditor";
import { DirectoryConfigEditor } from "./config/DirectoryConfigEditor";

interface WizardStepMeta {
  step: number;
  key: string;
  title: string;
  skippable: boolean;
}

interface WizardSummary {
  organization: {
    organization_name: string;
    timezone: string;
    language_mode: string;
    date_format: string;
    currency: string;
    base_url: string;
  };
  catalog: { id: string; name: string; department_code: string } | null;
  schedule: { configured: boolean; timezone: string; enabled_days: number; holidays_count: number };
  lifecycle: { statuses_count: number; transitions_count: number };
  priorities: { priorities_count: number; matrix_cells_count: number };
  sla_policies: { count: number; has_24x7: boolean; names: string[] };
  groups_agents: { groups_count: number; users_count: number };
  categories_catalog: { categories_count: number; services_count: number };
  email: { channels_count: number; templates_count: number };
  directory: { domains_count: number };
  sample_data_loaded: boolean;
}

interface WizardStateResponse {
  status: string;
  current_step: number;
  completed_steps: number[];
  skipped_steps: number[];
  active_catalog_id: string | null;
  steps: WizardStepMeta[];
  summary: WizardSummary;
}

interface SetupWizardProps {
  token: string;
  onActivated: () => void;
  onPause?: () => void;
}

const DEFAULT_STEPS: WizardStepMeta[] = [
  { step: 1, key: "organization", title: "Organización", skippable: false },
  { step: 2, key: "schedule", title: "Horario laboral", skippable: true },
  { step: 3, key: "lifecycle", title: "Ciclo de vida", skippable: true },
  { step: 4, key: "priorities", title: "Prioridades", skippable: true },
  { step: 5, key: "sla_policies", title: "Políticas SLA", skippable: true },
  { step: 6, key: "groups_agents", title: "Grupos y agentes", skippable: true },
  { step: 7, key: "categories_catalog", title: "Categorías y catálogo", skippable: true },
  { step: 8, key: "email", title: "Correo y plantillas", skippable: true },
  { step: 9, key: "directory", title: "Directorio AD/LDAP", skippable: true },
  { step: 10, key: "summary", title: "Resumen final", skippable: false },
];

export function SetupWizard({ token, onActivated, onPause }: SetupWizardProps) {
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [step, setStep] = useState(1);
  const [completedSteps, setCompletedSteps] = useState<number[]>([]);
  const [skippedSteps, setSkippedSteps] = useState<number[]>([]);
  const [catalogId, setCatalogId] = useState<string>("");
  const [steps, setSteps] = useState<WizardStepMeta[]>(DEFAULT_STEPS);
  const [summary, setSummary] = useState<WizardSummary | null>(null);
  const [loadSampleData, setLoadSampleData] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const syncFromResponse = (res: WizardStateResponse) => {
    setStep(res.current_step || 1);
    setCompletedSteps(res.completed_steps || []);
    setSkippedSteps(res.skipped_steps || []);
    setCatalogId(res.active_catalog_id || res.summary?.catalog?.id || "");
    if (res.steps?.length) setSteps(res.steps);
    setSummary(res.summary || null);
  };

  const refreshWizardState = async () => {
    const res = await apiFetch<WizardStateResponse>("/api/v1/setup-wizard/state", token);
    syncFromResponse(res);
    return res;
  };

  useEffect(() => {
    setLoading(true);
    refreshWizardState()
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false));
  }, [token]);

  const ensureCatalogReady = async (): Promise<string> => {
    if (catalogId) return catalogId;
    const cat = await apiFetch<{ id: string }>("/api/v1/setup-wizard/ensure-catalog", token, {
      method: "POST",
      body: JSON.stringify({
        name: "Mesa de Servicio TI",
        slug: "ti-soporte",
        department_code: "TI",
      }),
    });
    setCatalogId(cat.id);
    return cat.id;
  };

  const handleApplyAllItilDefaults = async () => {
    setBusy(true);
    setError(null);
    setBanner(null);
    try {
      const cid = await ensureCatalogReady();
      await apiFetch(`/api/v1/setup-wizard/apply-itil-defaults?catalog_id=${cid}`, token, {
        method: "POST",
      });
      await refreshWizardState();
      setBanner(
        "Valores ITIL recomendados cargados (horario, 8 estados, grafo de transiciones, matriz 3×3, políticas SLA, grupos y plantillas). Puedes ajustar cada paso a tu medida."
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando defaults ITIL");
    } finally {
      setBusy(false);
    }
  };

  const advanceStep = async (action: "complete" | "skip", targetStep?: number) => {
    setBusy(true);
    setError(null);
    try {
      if (step === 1 && !catalogId) {
        await ensureCatalogReady();
      }
      const next = targetStep ?? Math.min(10, step + 1);
      const res = await apiFetch<WizardStateResponse>(`/api/v1/setup-wizard/step/${step}`, token, {
        method: "PUT",
        body: JSON.stringify({ action, next_step: next }),
      });
      syncFromResponse(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error guardando avance del asistente");
    } finally {
      setBusy(false);
    }
  };

  const jumpToStep = async (target: number) => {
    if (target > 1 && !catalogId) {
      await ensureCatalogReady();
    }
    setStep(target);
    apiFetch<WizardStateResponse>(`/api/v1/setup-wizard/step/${step}`, token, {
      method: "PUT",
      body: JSON.stringify({ action: "draft", next_step: target }),
    })
      .then(syncFromResponse)
      .catch(() => null);
  };

  const handleComplete = async () => {
    setBusy(true);
    setError(null);
    try {
      await apiFetch("/api/v1/setup-wizard/complete", token, {
        method: "POST",
        body: JSON.stringify({
          load_sample_data: loadSampleData,
          apply_missing_defaults: true,
        }),
      });
      onActivated();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error finalizando configuración inicial");
    } finally {
      setBusy(false);
    }
  };

  if (loading) {
    return (
      <div className="rounded-3xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
        Cargando asistente de configuración inicial...
      </div>
    );
  }

  const currentMeta = steps.find((s) => s.step === step) || DEFAULT_STEPS[0];
  const progressPct = Math.round(((completedSteps.length + skippedSteps.length) / 10) * 100);

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      {/* Header & progress bar */}
      <div className="rounded-3xl border border-slate-200 bg-white p-6 shadow-2xs">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wide text-violet-700">
              Asistente de Configuración Inicial · Paso {step} de 10
            </p>
            <h2 className="mt-1 text-xl font-bold text-slate-900">{currentMeta.title}</h2>
            <p className="mt-1 text-xs text-slate-500">
              Todo tu progreso se guarda automáticamente. Puedes saltar pasos opcionales o reanudar
              más tarde, y editar cualquier sección luego desde el Centro de Administración.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={handleApplyAllItilDefaults}
              className="flex cursor-pointer items-center gap-1.5 rounded-full border border-violet-200 bg-violet-50 px-4 py-2 text-xs font-semibold text-violet-800 hover:bg-violet-100 disabled:opacity-50"
            >
              <Sparkles className="h-3.5 w-3.5" /> Precargar defaults ITIL
            </button>
            {onPause && (
              <button
                type="button"
                onClick={onPause}
                className="cursor-pointer rounded-full border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-50"
              >
                Continuar después
              </button>
            )}
          </div>
        </div>

        {/* Progress bar */}
        <div className="mt-4">
          <div className="mb-1.5 flex items-center justify-between text-[11px] text-slate-500">
            <span>
              Progreso: {completedSteps.length} completados · {skippedSteps.length} omitidos
            </span>
            <span className="font-semibold text-violet-700">{Math.min(100, progressPct)}%</span>
          </div>
          <div className="h-2 overflow-hidden rounded-full bg-slate-100">
            <div
              className="gradient-primary h-full transition-all duration-300"
              style={{ width: `${Math.max(10, (step / 10) * 100)}%` }}
            />
          </div>
        </div>

        {/* Clickable 10-step pills */}
        <div className="mt-4 grid grid-cols-2 gap-1.5 sm:grid-cols-5 lg:grid-cols-10">
          {steps.map((s) => {
            const isDone = completedSteps.includes(s.step);
            const isSkipped = skippedSteps.includes(s.step);
            const isCurrent = step === s.step;
            return (
              <button
                key={s.step}
                type="button"
                onClick={() => jumpToStep(s.step)}
                className={`cursor-pointer rounded-xl border px-2 py-2 text-left transition ${
                  isCurrent
                    ? "border-violet-500 bg-violet-50 text-violet-950 shadow-2xs"
                    : isDone
                    ? "border-emerald-200 bg-emerald-50/70 text-emerald-900"
                    : isSkipped
                    ? "border-amber-200 bg-amber-50/60 text-amber-900"
                    : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                }`}
              >
                <div className="flex items-center justify-between text-[10px] font-bold">
                  <span>{s.step}</span>
                  {isDone && <CheckCircle2 className="h-3 w-3 text-emerald-600" />}
                  {isSkipped && !isDone && <span className="text-[9px] text-amber-700">Saltado</span>}
                </div>
                <p className="mt-0.5 truncate text-[10px] font-medium">{s.title}</p>
              </button>
            );
          })}
        </div>
      </div>

      {error && (
        <div className="rounded-2xl border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-700">
          {error}
        </div>
      )}
      {banner && (
        <div className="rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-800">
          {banner}
        </div>
      )}

      {/* Active Step Body */}
      <div className="rounded-3xl border border-slate-200 bg-white p-6 shadow-2xs">
        {step === 1 && (
          <OrganizationConfigEditor
            token={token}
            showCatalogInit
            onSaved={(_s, ensuredId) => {
              if (ensuredId) setCatalogId(ensuredId);
              refreshWizardState().catch(() => null);
            }}
          />
        )}

        {step === 2 && catalogId && (
          <ScheduleConfigEditor
            catalogId={catalogId}
            token={token}
            onSaved={() => {
              refreshWizardState().catch(() => null);
            }}
          />
        )}

        {step === 3 && catalogId && (
          <LifecycleConfigEditor
            catalogId={catalogId}
            token={token}
            onChanged={() => {
              refreshWizardState().catch(() => null);
            }}
          />
        )}

        {step === 4 && catalogId && (
          <PriorityMatrixEditor
            catalogId={catalogId}
            token={token}
            onSaved={() => {
              refreshWizardState().catch(() => null);
            }}
          />
        )}

        {step === 5 && catalogId && (
          <SlaPoliciesEditor
            catalogId={catalogId}
            token={token}
            onChanged={() => {
              refreshWizardState().catch(() => null);
            }}
          />
        )}

        {step === 6 && catalogId && (
          <GroupsAgentsEditor
            catalogId={catalogId}
            token={token}
            onChanged={() => {
              refreshWizardState().catch(() => null);
            }}
          />
        )}

        {step === 7 && catalogId && (
          <CategoriesCatalogEditor
            catalogId={catalogId}
            token={token}
            onChanged={() => {
              refreshWizardState().catch(() => null);
            }}
          />
        )}

        {step === 8 && (
          <EmailConfigEditor
            catalogId={catalogId}
            token={token}
            onChanged={() => {
              refreshWizardState().catch(() => null);
            }}
          />
        )}

        {step === 9 && (
          <DirectoryConfigEditor
            token={token}
            onChanged={() => {
              refreshWizardState().catch(() => null);
            }}
          />
        )}

        {step === 10 && summary && (
          <div className="space-y-6">
            <div>
              <h3 className="text-base font-semibold text-slate-900">
                Resumen final de configuración
              </h3>
              <p className="mt-1 text-xs text-slate-500">
                Revisa lo que se aplicará. Si saltaste algún paso esencial (estados, transiciones,
                horario o SLA), se aplicarán automáticamente los valores ITIL por defecto para que
                la plataforma inicie lista para operar.
              </p>
            </div>

            <div className="grid gap-3 md:grid-cols-3">
              <div className="rounded-2xl border border-slate-200 p-4 text-xs">
                <p className="font-semibold text-slate-800">1. Organización</p>
                <p className="mt-1 text-slate-600">{summary.organization.organization_name}</p>
                <p className="text-[11px] text-slate-400">
                  {summary.organization.timezone} · {summary.organization.date_format} ·{" "}
                  {summary.organization.currency}
                </p>
                <p className="truncate text-[11px] text-slate-400">
                  URL: {summary.organization.base_url}
                </p>
              </div>

              <div className="rounded-2xl border border-slate-200 p-4 text-xs">
                <p className="font-semibold text-slate-800">2. Horario Laboral</p>
                <p className="mt-1 text-slate-600">
                  {summary.schedule.configured
                    ? `${summary.schedule.enabled_days} días hábiles · ${summary.schedule.holidays_count} feriados`
                    : "Se aplicará L–V 08:00–17:00 por defecto"}
                </p>
                <p className="text-[11px] text-slate-400">{summary.schedule.timezone}</p>
              </div>

              <div className="rounded-2xl border border-slate-200 p-4 text-xs">
                <p className="font-semibold text-slate-800">3. Ciclo de Vida</p>
                <p className="mt-1 text-slate-600">
                  {summary.lifecycle.statuses_count} estados · {summary.lifecycle.transitions_count}{" "}
                  transiciones
                </p>
              </div>

              <div className="rounded-2xl border border-slate-200 p-4 text-xs">
                <p className="font-semibold text-slate-800">4. Matriz de Prioridades</p>
                <p className="mt-1 text-slate-600">
                  {summary.priorities.priorities_count} prioridades ·{" "}
                  {summary.priorities.matrix_cells_count} celdas Impacto×Urgencia
                </p>
              </div>

              <div className="rounded-2xl border border-slate-200 p-4 text-xs">
                <p className="font-semibold text-slate-800">5. Políticas SLA</p>
                <p className="mt-1 text-slate-600">
                  {summary.sla_policies.count} políticas{" "}
                  {summary.sla_policies.has_24x7 ? "(incluye 24×7)" : ""}
                </p>
              </div>

              <div className="rounded-2xl border border-slate-200 p-4 text-xs">
                <p className="font-semibold text-slate-800">6. Grupos y Agentes</p>
                <p className="mt-1 text-slate-600">
                  {summary.groups_agents.groups_count} grupos · {summary.groups_agents.users_count}{" "}
                  usuarios/agentes
                </p>
              </div>

              <div className="rounded-2xl border border-slate-200 p-4 text-xs">
                <p className="font-semibold text-slate-800">7. Categorías y Catálogo</p>
                <p className="mt-1 text-slate-600">
                  {summary.categories_catalog.categories_count} categorías ·{" "}
                  {summary.categories_catalog.services_count} servicios
                </p>
              </div>

              <div className="rounded-2xl border border-slate-200 p-4 text-xs">
                <p className="font-semibold text-slate-800">8. Correo y Plantillas</p>
                <p className="mt-1 text-slate-600">
                  {summary.email.channels_count} canales SMTP/IMAP · {summary.email.templates_count}{" "}
                  plantillas
                </p>
              </div>

              <div className="rounded-2xl border border-slate-200 p-4 text-xs">
                <p className="font-semibold text-slate-800">9. Directorio AD/LDAP</p>
                <p className="mt-1 text-slate-600">
                  {summary.directory.domains_count > 0
                    ? `${summary.directory.domains_count} dominio(s) conectado(s)`
                    : "Modo local (configurable luego)"}
                </p>
              </div>
            </div>

            <label className="flex cursor-pointer items-start gap-3 rounded-2xl border border-violet-200 bg-violet-50/50 p-4">
              <input
                type="checkbox"
                checked={loadSampleData}
                disabled={summary.sample_data_loaded}
                onChange={(e) => setLoadSampleData(e.target.checked)}
                className="mt-0.5"
              />
              <div className="text-xs">
                <p className="font-semibold text-violet-950">
                  {summary.sample_data_loaded
                    ? "Datos de ejemplo ya cargados"
                    : "Cargar datos de ejemplo para explorar la plataforma"}
                </p>
                <p className="mt-0.5 text-slate-600">
                  Crea agentes de demostración, categorías/subcategorías, 3 servicios del catálogo y
                  2 tickets iniciales para probar el flujo completo de inmediato.
                </p>
              </div>
            </label>
          </div>
        )}
      </div>

      {/* Footer navigation */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white px-5 py-3.5">
        <button
          type="button"
          disabled={step <= 1 || busy}
          onClick={() => jumpToStep(step - 1)}
          className="flex cursor-pointer items-center gap-1.5 rounded-full border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-40"
        >
          <ChevronLeft className="h-4 w-4" /> Anterior
        </button>

        <div className="flex items-center gap-2">
          {currentMeta.skippable && step < 10 && (
            <button
              type="button"
              disabled={busy}
              onClick={() => advanceStep("skip")}
              className="flex cursor-pointer items-center gap-1.5 rounded-full border border-amber-200 bg-amber-50 px-4 py-2 text-xs font-semibold text-amber-800 hover:bg-amber-100 disabled:opacity-50"
            >
              <FastForward className="h-3.5 w-3.5" /> Saltar paso
            </button>
          )}

          {step < 10 ? (
            <button
              type="button"
              disabled={busy}
              onClick={() => advanceStep("complete")}
              className="gradient-primary flex cursor-pointer items-center gap-1.5 rounded-full px-6 py-2 text-xs font-semibold text-white shadow-sm disabled:opacity-50"
            >
              Siguiente <ChevronRight className="h-4 w-4" />
            </button>
          ) : (
            <button
              type="button"
              disabled={busy}
              onClick={handleComplete}
              className="gradient-primary flex cursor-pointer items-center gap-2 rounded-full px-7 py-2.5 text-xs font-semibold text-white shadow-md disabled:opacity-50"
            >
              <Rocket className="h-4 w-4" />
              {busy ? "Aplicando configuración..." : "Aplicar y comenzar"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
