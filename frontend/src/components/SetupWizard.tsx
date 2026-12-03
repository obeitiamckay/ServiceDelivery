import { useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock,
  Layers,
  Network,
  ShieldCheck,
  Sparkles,
} from "lucide-react";

interface SetupWizardProps {
  onActivated: () => void;
}

interface WizardChecklist {
  catalog_id: string;
  wizard_completed: boolean;
  current_step: number;
  completed_steps: number[];
  ldap_mode: string;
  checks: {
    catalog_created: boolean;
    schedule_configured: boolean;
    statuses_configured: boolean;
    priorities_configured: boolean;
    categories_count: number;
    ldap_ready: boolean;
  };
  ready_to_activate: boolean;
  missing_items: string[];
}

const STEPS = [
  { num: 1, title: "Empresa e Idioma" },
  { num: 2, title: "Catálogo" },
  { num: 3, title: "Horarios y Feriados" },
  { num: 4, title: "Estados y Campos AD" },
  { num: 5, title: "Active Directory" },
  { num: 6, title: "Activación" },
];

const DAYS = [
  { key: "mon", label: "Lunes" },
  { key: "tue", label: "Martes" },
  { key: "wed", label: "Miércoles" },
  { key: "thu", label: "Jueves" },
  { key: "fri", label: "Viernes" },
  { key: "sat", label: "Sábado" },
  { key: "sun", label: "Domingo" },
];

export function SetupWizard({ onActivated }: SetupWizardProps) {
  const [step, setStep] = useState(1);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  // Paso 1
  const [orgName, setOrgName] = useState("Mi Empresa");
  const [languageMode, setLanguageMode] = useState<"es_only" | "bilingual">("es_only");

  // Paso 2
  const [catalogId, setCatalogId] = useState<string | null>(null);
  const [catalogName, setCatalogName] = useState("");
  const [catalogSlug, setCatalogSlug] = useState("");
  const [departmentCode, setDepartmentCode] = useState("");

  // Paso 3
  const [timezone, setTimezone] = useState("America/Mexico_City");
  const [weeklyHours, setWeeklyHours] = useState<
    Record<string, { enabled: boolean; start: string; end: string }>
  >({
    mon: { enabled: true, start: "08:00", end: "17:00" },
    tue: { enabled: true, start: "08:00", end: "17:00" },
    wed: { enabled: true, start: "08:00", end: "17:00" },
    thu: { enabled: true, start: "08:00", end: "17:00" },
    fri: { enabled: true, start: "08:00", end: "17:00" },
    sat: { enabled: false, start: "09:00", end: "13:00" },
    sun: { enabled: false, start: "09:00", end: "13:00" },
  });
  const [holidayDate, setHolidayDate] = useState("");
  const [holidayName, setHolidayName] = useState("");
  const [holidays, setHolidays] = useState<Array<{ date: string; name: string }>>([]);

  // Paso 4
  const [statusesLoaded, setStatusesLoaded] = useState(false);
  const [adFieldsLoaded, setAdFieldsLoaded] = useState(false);
  const [customAdKey, setCustomAdKey] = useState("");
  const [customAdLabel, setCustomAdLabel] = useState("");
  const [customAdAttr, setCustomAdAttr] = useState("");

  // Paso 5
  const [ldapHost, setLdapHost] = useState("");
  const [ldapBaseDn, setLdapBaseDn] = useState("");
  const [ldapMode, setLdapMode] = useState<"pending" | "tested" | "deferred_local">("pending");

  // Paso 6
  const [checklist, setChecklist] = useState<WizardChecklist | null>(null);

  useEffect(() => {
    if (step === 6 && catalogId) {
      fetch(`/api/v1/catalogs/${catalogId}/wizard`)
        .then((r) => (r.ok ? r.json() : null))
        .then(setChecklist)
        .catch(() => null);
    }
  }, [step, catalogId]);

  const handleNext = async () => {
    setError(null);
    setSaving(true);
    try {
      if (step === 1) {
        if (orgName.trim().length < 2) {
          setError("Ingresa el nombre de la organización (mínimo 2 caracteres).");
          return;
        }
        const res = await fetch("/api/v1/system/settings", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            organization_name: orgName.trim(),
            language_mode: languageMode,
            default_language: "es",
          }),
        });
        if (!res.ok) throw new Error("No se pudo guardar la configuración global.");
        setStep(2);
      } else if (step === 2) {
        if (!catalogId) {
          if (catalogName.trim().length < 2 || !departmentCode.trim()) {
            setError("Debes ingresar el nombre del catálogo y el código de departamento.");
            return;
          }
          const slug =
            catalogSlug.trim() ||
            catalogName
              .toLowerCase()
              .replace(/[^a-z0-9]+/g, "-")
              .replace(/^-|-$/g, "");
          const res = await fetch("/api/v1/catalogs", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              name: catalogName.trim(),
              slug,
              department_code: departmentCode.trim(),
            }),
          });
          if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            throw new Error(err.detail || "No se pudo crear el catálogo.");
          }
          const created = await res.json();
          setCatalogId(created.id);
        }
        setStep(3);
      } else if (step === 3 && catalogId) {
        const anyEnabled = Object.values(weeklyHours).some((d) => d.enabled);
        if (!anyEnabled) {
          setError("Debes habilitar al menos un día laboral.");
          return;
        }
        const res = await fetch(`/api/v1/catalogs/${catalogId}/schedule`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ timezone, weekly_hours: weeklyHours, holidays }),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.detail || "Horario inválido.");
        }
        setStep(4);
      } else if (step === 4 && catalogId) {
        if (!statusesLoaded) {
          setError("Carga la plantilla de estados y prioridades antes de continuar.");
          return;
        }
        setStep(5);
      } else if (step === 5 && catalogId) {
        if (ldapMode === "pending") {
          setError("Selecciona 'Modo local de pruebas' o configura Active Directory.");
          return;
        }
        await fetch(`/api/v1/catalogs/${catalogId}/wizard`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            current_step: 6,
            completed_steps: [1, 2, 3, 4, 5],
            ldap_mode: ldapMode,
            ldap_config: { host: ldapHost, base_dn: ldapBaseDn },
          }),
        });
        setStep(6);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Ocurrió un error inesperado.");
    } finally {
      setSaving(false);
    }
  };

  const loadRecommendedStep4 = async () => {
    if (!catalogId) return;
    setSaving(true);
    setError(null);
    try {
      await fetch(`/api/v1/catalogs/${catalogId}/statuses/apply-recommended`, {
        method: "POST",
      });
      await fetch(`/api/v1/catalogs/${catalogId}/priorities/apply-recommended`, {
        method: "POST",
      });
      await fetch(`/api/v1/catalogs/${catalogId}/fields/apply-recommended-ad`, {
        method: "POST",
      });
      setStatusesLoaded(true);
      setAdFieldsLoaded(true);
    } finally {
      setSaving(false);
    }
  };

  const addCustomAdField = async () => {
    if (!catalogId || !customAdKey || !customAdLabel || !customAdAttr) return;
    setError(null);
    const res = await fetch(`/api/v1/catalogs/${catalogId}/fields`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        field_key: customAdKey,
        label: customAdLabel,
        field_type: "ad_attribute",
        ad_attribute_name: customAdAttr,
      }),
    });
    if (!res.ok) {
      setError("No se pudo agregar el campo AD (usa minúsculas y guiones bajos en la clave).");
      return;
    }
    setCustomAdKey("");
    setCustomAdLabel("");
    setCustomAdAttr("");
  };

  const handleActivate = async () => {
    if (!catalogId) return;
    setSaving(true);
    setError(null);
    try {
      const res = await fetch(`/api/v1/catalogs/${catalogId}/wizard/activate`, {
        method: "POST",
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail?.message || "Faltan requisitos para activar.");
      }
      onActivated();
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo activar el catálogo.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="mx-auto max-w-4xl rounded-3xl border border-slate-200 bg-white p-8 shadow-sm">
      <div className="mb-6 flex items-center justify-between">
        <div>
          <span className="gradient-primary-text text-xs font-semibold uppercase tracking-wider">
            Asistente Guiado · Paso {step} de 6
          </span>
          <h2 className="mt-1 text-2xl font-semibold text-slate-900">
            Configuración de Catálogo de Servicio
          </h2>
        </div>
        <Sparkles className="h-6 w-6 text-violet-600" />
      </div>

      {/* Progress Bar */}
      <div className="mb-8 grid grid-cols-6 gap-2">
        {STEPS.map((s) => (
          <div key={s.num} className="space-y-1.5">
            <div
              className={`h-2 rounded-full transition-all ${
                s.num <= step ? "gradient-primary" : "bg-slate-100"
              }`}
            />
            <p
              className={`text-[11px] font-medium ${
                s.num === step ? "text-slate-900" : "text-slate-400"
              }`}
            >
              {s.num}. {s.title}
            </p>
          </div>
        ))}
      </div>

      {error && (
        <div className="mb-6 flex items-center gap-2.5 rounded-2xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Step Content */}
      {step === 1 && (
        <div className="space-y-5">
          <div>
            <label className="mb-1.5 block text-sm font-medium text-slate-700">
              Nombre de la Organización
            </label>
            <input
              type="text"
              value={orgName}
              onChange={(e) => setOrgName(e.target.value)}
              className="w-full rounded-xl border border-slate-200 px-4 py-2.5 text-sm focus:border-violet-500 focus:outline-none"
              placeholder="Ej. Corporativo Acme"
            />
          </div>
          <div>
            <label className="mb-1.5 block text-sm font-medium text-slate-700">
              Modo de Idioma de la Herramienta
            </label>
            <div className="grid gap-3 sm:grid-cols-2">
              <button
                type="button"
                onClick={() => setLanguageMode("es_only")}
                className={`rounded-2xl border p-4 text-left transition ${
                  languageMode === "es_only"
                    ? "border-violet-600 bg-violet-50/40"
                    : "border-slate-200 hover:border-slate-300"
                }`}
              >
                <p className="font-semibold text-slate-900">Solo Español (Recomendado)</p>
                <p className="mt-1 text-xs text-slate-500">
                  Cero mantenimiento de traducciones. Interfaz 100% en español.
                </p>
              </button>
              <button
                type="button"
                onClick={() => setLanguageMode("bilingual")}
                className={`rounded-2xl border p-4 text-left transition ${
                  languageMode === "bilingual"
                    ? "border-violet-600 bg-violet-50/40"
                    : "border-slate-200 hover:border-slate-300"
                }`}
              >
                <p className="font-semibold text-slate-900">Bilingüe (Español / Inglés)</p>
                <p className="mt-1 text-xs text-slate-500">
                  Permite al usuario elegir idioma desde su perfil.
                </p>
              </button>
            </div>
          </div>
        </div>
      )}

      {step === 2 && (
        <div className="space-y-4">
          <div className="flex items-center gap-2 text-sm text-slate-600">
            <Layers className="h-4 w-4 text-violet-600" />
            <span>Crea el catálogo departamental desde cero (máximo 5 catálogos).</span>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1.5 block text-sm font-medium text-slate-700">
                Nombre del Catálogo / Área
              </label>
              <input
                type="text"
                value={catalogName}
                onChange={(e) => setCatalogName(e.target.value)}
                disabled={Boolean(catalogId)}
                className="w-full rounded-xl border border-slate-200 px-4 py-2.5 text-sm"
                placeholder="Ej. Mesa de Ayuda TI"
              />
            </div>
            <div>
              <label className="mb-1.5 block text-sm font-medium text-slate-700">
                Código de Departamento
              </label>
              <input
                type="text"
                value={departmentCode}
                onChange={(e) => setDepartmentCode(e.target.value)}
                disabled={Boolean(catalogId)}
                className="w-full rounded-xl border border-slate-200 px-4 py-2.5 text-sm"
                placeholder="Ej. TI-CORP"
              />
            </div>
          </div>
          <div>
            <label className="mb-1.5 block text-sm font-medium text-slate-700">
              Identificador URL (Slug opcional)
            </label>
            <input
              type="text"
              value={catalogSlug}
              onChange={(e) => setCatalogSlug(e.target.value)}
              disabled={Boolean(catalogId)}
              className="w-full rounded-xl border border-slate-200 px-4 py-2.5 text-sm"
              placeholder="ej. mesa-ti"
            />
          </div>
        </div>
      )}

      {step === 3 && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm text-slate-600">
              <Clock className="h-4 w-4 text-violet-600" />
              <span>Define el horario laboral por día y los feriados del catálogo.</span>
            </div>
            <input
              type="text"
              value={timezone}
              onChange={(e) => setTimezone(e.target.value)}
              className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
            />
          </div>
          <div className="space-y-2 rounded-2xl border border-slate-200 p-4">
            {DAYS.map((d) => {
              const cfg = weeklyHours[d.key];
              return (
                <div key={d.key} className="flex items-center justify-between gap-4 text-sm">
                  <label className="flex w-32 items-center gap-2 font-medium text-slate-700">
                    <input
                      type="checkbox"
                      checked={cfg.enabled}
                      onChange={(e) =>
                        setWeeklyHours({
                          ...weeklyHours,
                          [d.key]: { ...cfg, enabled: e.target.checked },
                        })
                      }
                    />
                    {d.label}
                  </label>
                  <div className="flex items-center gap-2">
                    <input
                      type="time"
                      disabled={!cfg.enabled}
                      value={cfg.start}
                      onChange={(e) =>
                        setWeeklyHours({
                          ...weeklyHours,
                          [d.key]: { ...cfg, start: e.target.value },
                        })
                      }
                      className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs disabled:opacity-40"
                    />
                    <span className="text-slate-400">a</span>
                    <input
                      type="time"
                      disabled={!cfg.enabled}
                      value={cfg.end}
                      onChange={(e) =>
                        setWeeklyHours({
                          ...weeklyHours,
                          [d.key]: { ...cfg, end: e.target.value },
                        })
                      }
                      className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs disabled:opacity-40"
                    />
                  </div>
                </div>
              );
            })}
          </div>
          <div className="flex gap-2">
            <input
              type="date"
              value={holidayDate}
              onChange={(e) => setHolidayDate(e.target.value)}
              className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
            />
            <input
              type="text"
              value={holidayName}
              onChange={(e) => setHolidayName(e.target.value)}
              placeholder="Nombre del día festivo"
              className="flex-1 rounded-xl border border-slate-200 px-3 py-2 text-xs"
            />
            <button
              type="button"
              onClick={() => {
                if (!holidayDate || !holidayName) return;
                setHolidays([...holidays, { date: holidayDate, name: holidayName }]);
                setHolidayDate("");
                setHolidayName("");
              }}
              className="rounded-xl border border-slate-200 px-4 py-2 text-xs font-medium hover:bg-slate-50"
            >
              + Agregar Feriado
            </button>
          </div>
        </div>
      )}

      {step === 4 && (
        <div className="space-y-5">
          <div className="rounded-2xl border border-violet-200 bg-violet-50/40 p-5">
            <p className="text-sm font-semibold text-slate-900">
              Ciclo de Vida Parametrizable (7 Estados + Campos AD)
            </p>
            <p className="mt-1 text-xs text-slate-600">
              Incluye: Nuevo, En Progreso, Espera de Usuario (trigger 3h), Espera de Proveedor
              (trigger 8h), Resuelto (auto-cierre 48h, bloqueo de cierre técnico), Cerrado y
              Cancelado (excluido de estadísticas), más mapeo de manager, ubicación, extensión IP y
              departamento.
            </p>
            <button
              type="button"
              onClick={loadRecommendedStep4}
              className="gradient-primary mt-3 cursor-pointer rounded-full px-5 py-2 text-xs font-semibold text-white"
            >
              {statusesLoaded && adFieldsLoaded
                ? "✓ Plantilla y Campos AD Cargados"
                : "Cargar Estados, Prioridades y Campos AD en 1 Clic"}
            </button>
          </div>

          <div className="rounded-2xl border border-slate-200 p-4">
            <p className="mb-2 text-xs font-semibold text-slate-700">
              Agregar Atributo Extra desde Active Directory (Opcional)
            </p>
            <div className="grid gap-2 sm:grid-cols-4">
              <input
                type="text"
                placeholder="clave (ej. sala)"
                value={customAdKey}
                onChange={(e) => setCustomAdKey(e.target.value)}
                className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
              />
              <input
                type="text"
                placeholder="Etiqueta (ej. Sala / Piso)"
                value={customAdLabel}
                onChange={(e) => setCustomAdLabel(e.target.value)}
                className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
              />
              <input
                type="text"
                placeholder="Atributo LDAP (ej. extensionAttribute1)"
                value={customAdAttr}
                onChange={(e) => setCustomAdAttr(e.target.value)}
                className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
              />
              <button
                type="button"
                onClick={addCustomAdField}
                className="rounded-xl border border-slate-200 px-3 py-2 text-xs font-medium hover:bg-slate-50"
              >
                + Mapear Atributo AD
              </button>
            </div>
          </div>
        </div>
      )}

      {step === 5 && (
        <div className="space-y-4">
          <div className="flex items-center gap-2 text-sm text-slate-600">
            <Network className="h-4 w-4 text-violet-600" />
            <span>Conexión a Active Directory vía LDAP (Etapa 3 ejecutará sincronización).</span>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <input
              type="text"
              placeholder="Host LDAP (ej. ldaps://ad.empresa.local:636)"
              value={ldapHost}
              onChange={(e) => setLdapHost(e.target.value)}
              className="rounded-xl border border-slate-200 px-4 py-2.5 text-sm"
            />
            <input
              type="text"
              placeholder="Base DN (ej. DC=empresa,DC=local)"
              value={ldapBaseDn}
              onChange={(e) => setLdapBaseDn(e.target.value)}
              className="rounded-xl border border-slate-200 px-4 py-2.5 text-sm"
            />
          </div>
          <div className="flex gap-3">
            <button
              type="button"
              onClick={() => setLdapMode("deferred_local")}
              className={`rounded-2xl border px-4 py-2.5 text-xs font-medium ${
                ldapMode === "deferred_local"
                  ? "border-violet-600 bg-violet-50 text-violet-800"
                  : "border-slate-200 text-slate-700"
              }`}
            >
              Usar Modo Local / Pruebas (Configurar AD después)
            </button>
          </div>
        </div>
      )}

      {step === 6 && checklist && (
        <div className="space-y-4">
          <div className="flex items-center gap-2 text-sm font-medium text-slate-800">
            <ShieldCheck className="h-5 w-5 text-emerald-600" />
            <span>Verificación Final antes de Activar el Catálogo</span>
          </div>
          <div className="grid gap-2 sm:grid-cols-2">
            {[
              { label: "Catálogo creado", ok: checklist.checks.catalog_created },
              { label: "Horario semanal configurado", ok: checklist.checks.schedule_configured },
              { label: "Estados de ciclo de vida", ok: checklist.checks.statuses_configured },
              { label: "Prioridades y SLAs base", ok: checklist.checks.priorities_configured },
              { label: "Active Directory / Modo local", ok: checklist.checks.ldap_ready },
            ].map((c) => (
              <div
                key={c.label}
                className="flex items-center gap-2.5 rounded-xl border border-slate-200 px-4 py-3 text-sm"
              >
                <CheckCircle2
                  className={`h-4 w-4 ${c.ok ? "text-emerald-500" : "text-slate-300"}`}
                />
                <span>{c.label}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Footer Navigation */}
      <div className="mt-8 flex items-center justify-between border-t border-slate-100 pt-5">
        <button
          type="button"
          disabled={step === 1 || saving}
          onClick={() => setStep((s) => Math.max(1, s - 1))}
          className="flex items-center gap-1.5 rounded-full border border-slate-200 px-5 py-2.5 text-sm font-medium text-slate-700 disabled:opacity-40"
        >
          <ChevronLeft className="h-4 w-4" />
          Anterior
        </button>

        {step < 6 ? (
          <button
            type="button"
            disabled={saving}
            onClick={handleNext}
            className="gradient-primary flex cursor-pointer items-center gap-1.5 rounded-full px-6 py-2.5 text-sm font-semibold text-white shadow-sm"
          >
            Siguiente
            <ChevronRight className="h-4 w-4" />
          </button>
        ) : (
          <button
            type="button"
            disabled={saving || !checklist?.ready_to_activate}
            onClick={handleActivate}
            className="gradient-primary cursor-pointer rounded-full px-7 py-2.5 text-sm font-semibold text-white shadow-sm disabled:opacity-40"
          >
            Activar Catálogo
          </button>
        )}
      </div>
    </div>
  );
}
