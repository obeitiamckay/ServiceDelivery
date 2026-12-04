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
  Trash2,
} from "lucide-react";

interface SetupWizardProps {
  token: string;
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
    categories_configured: boolean;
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
  { num: 4, title: "Estados y Categorías" },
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

const TIMEZONES = [
  "America/Panama",
  "America/Mexico_City",
  "America/Bogota",
  "America/Lima",
  "America/Costa_Rica",
  "America/Santiago",
  "America/Argentina/Buenos_Aires",
  "UTC",
];

export function SetupWizard({ token, onActivated }: SetupWizardProps) {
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
  const [timezone, setTimezone] = useState("America/Panama");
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
  const [categories, setCategories] = useState<Array<{ id: string; name: string }>>([]);
  const [newCategoryName, setNewCategoryName] = useState("");
  const [customAdLabel, setCustomAdLabel] = useState("");
  const [customAdAttr, setCustomAdAttr] = useState("employeeID");
  const [extraAdFields, setExtraAdFields] = useState<Array<{ label: string; attr: string }>>([]);

  // Paso 5 (Auto-discover AD)
  const [adDomainName, setAdDomainName] = useState("");
  const [adPdcIp, setAdPdcIp] = useState("");
  const [adBindUser, setAdBindUser] = useState("");
  const [adBindPass, setAdBindPass] = useState("");
  const [adDiscoverMsg, setAdDiscoverMsg] = useState<string | null>(null);
  const [ldapMode, setLdapMode] = useState<"pending" | "tested" | "deferred_local">("pending");
  const [discoveredBaseDn, setDiscoveredBaseDn] = useState("");

  // Paso 6
  const [checklist, setChecklist] = useState<WizardChecklist | null>(null);

  const authHdr = {
    "Content-Type": "application/json",
    Authorization: `Bearer ${token}`,
  };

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
          headers: authHdr,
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
            headers: authHdr,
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
          headers: authHdr,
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
        if (categories.length === 0) {
          setError("Agrega al menos una categoría para el catálogo de servicio.");
          return;
        }
        setStep(5);
      } else if (step === 5 && catalogId) {
        if (ldapMode === "pending") {
          setError("Ejecuta 'Auto-Descubrir y Probar' o selecciona 'Modo Local / Pruebas'.");
          return;
        }
        await fetch(`/api/v1/catalogs/${catalogId}/wizard`, {
          method: "PUT",
          headers: authHdr,
          body: JSON.stringify({
            current_step: 6,
            completed_steps: [1, 2, 3, 4, 5],
            ldap_mode: ldapMode,
            ldap_config: {
              domain_name: adDomainName,
              pdc_ip: adPdcIp,
              base_dn: discoveredBaseDn,
            },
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
        headers: authHdr,
      });
      await fetch(`/api/v1/catalogs/${catalogId}/priorities/apply-recommended`, {
        method: "POST",
        headers: authHdr,
      });
      await fetch(`/api/v1/catalogs/${catalogId}/fields/apply-recommended-ad`, {
        method: "POST",
        headers: authHdr,
      });
      setStatusesLoaded(true);
    } finally {
      setSaving(false);
    }
  };

  const addCategory = async () => {
    if (!catalogId || !newCategoryName.trim()) return;
    const res = await fetch(`/api/v1/catalogs/${catalogId}/categories`, {
      method: "POST",
      headers: authHdr,
      body: JSON.stringify({ name: newCategoryName.trim() }),
    });
    if (res.ok) {
      const created = await res.json();
      setCategories((prev) => [...prev, created]);
      setNewCategoryName("");
    }
  };

  const addCustomAdField = async () => {
    if (!catalogId || !customAdLabel.trim() || !customAdAttr.trim()) return;
    setError(null);
    const autoKey = customAdLabel
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "_")
      .replace(/^_|_$/g, "");
    const res = await fetch(`/api/v1/catalogs/${catalogId}/fields`, {
      method: "POST",
      headers: authHdr,
      body: JSON.stringify({
        field_key: `ad_${autoKey || "extra"}`,
        label: customAdLabel.trim(),
        field_type: "ad_attribute",
        ad_attribute_name: customAdAttr.trim(),
      }),
    });
    if (!res.ok) {
      setError("No se pudo agregar el campo AD.");
      return;
    }
    setExtraAdFields((prev) => [...prev, { label: customAdLabel.trim(), attr: customAdAttr }]);
    setCustomAdLabel("");
  };

  const autoDiscoverAd = async () => {
    if (!adDomainName.trim() || !adPdcIp.trim()) {
      setError("Ingresa el nombre completo del dominio y la IP del Primary Domain Controller.");
      return;
    }
    setError(null);
    setSaving(true);
    try {
      const res = await fetch("/api/v1/ad/autodiscover", {
        method: "POST",
        headers: authHdr,
        body: JSON.stringify({
          domain_name: adDomainName.trim(),
          pdc_ip: adPdcIp.trim(),
          use_ssl: true,
          bind_dn: adBindUser.trim() || null,
          bind_password: adBindPass || null,
        }),
      });
      const d = await res.json();
      setDiscoveredBaseDn(d.base_dn);
      if (d.connected) {
        await fetch("/api/v1/ad/domains", {
          method: "POST",
          headers: authHdr,
          body: JSON.stringify({
            domain_name: d.domain_name,
            ldap_url: d.ldap_url,
            use_ssl: true,
            base_dn: d.base_dn,
            bind_dn: adBindUser.trim() || `CN=svc_ldap,${d.base_dn}`,
            bind_password: adBindPass || "changeme",
          }),
        });
        setLdapMode("tested");
        setAdDiscoverMsg(`✓ Conectado a ${d.pdc_ip} · Base DN detectado: ${d.base_dn}`);
      } else {
        setAdDiscoverMsg(
          `Base DN calculado (${d.base_dn}), pero el PDC no respondió por LDAPS: ${d.error || "revisa firewall/certificado"}.`
        );
      }
    } finally {
      setSaving(false);
    }
  };

  const handleActivate = async () => {
    if (!catalogId) return;
    setSaving(true);
    setError(null);
    try {
      const res = await fetch(`/api/v1/catalogs/${catalogId}/wizard/activate`, {
        method: "POST",
        headers: authHdr,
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
              className="w-full rounded-xl border border-slate-200 px-4 py-2.5 text-sm"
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
                    : "border-slate-200"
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
                    : "border-slate-200"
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
            <input
              type="text"
              value={catalogName}
              onChange={(e) => setCatalogName(e.target.value)}
              disabled={Boolean(catalogId)}
              placeholder="Nombre del Catálogo (ej. Tecnología)"
              className="rounded-xl border border-slate-200 px-4 py-2.5 text-sm"
            />
            <input
              type="text"
              value={departmentCode}
              onChange={(e) => setDepartmentCode(e.target.value)}
              disabled={Boolean(catalogId)}
              placeholder="Código Depto (ej. IT-OPS)"
              className="rounded-xl border border-slate-200 px-4 py-2.5 text-sm"
            />
          </div>
          <input
            type="text"
            value={catalogSlug}
            onChange={(e) => setCatalogSlug(e.target.value)}
            disabled={Boolean(catalogId)}
            placeholder="Identificador URL opcional (ej. tecnologia)"
            className="w-full rounded-xl border border-slate-200 px-4 py-2.5 text-sm"
          />
        </div>
      )}

      {step === 3 && (
        <div className="space-y-4">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-sm text-slate-600">
              <Clock className="h-4 w-4 text-violet-600" />
              <span>Define el horario laboral por día y los feriados del catálogo.</span>
            </div>
            <select
              value={timezone}
              onChange={(e) => setTimezone(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
            >
              {TIMEZONES.map((tz) => (
                <option key={tz} value={tz}>
                  {tz}
                </option>
              ))}
            </select>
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
                if (!holidayDate || !holidayName.trim()) return;
                setHolidays([...holidays, { date: holidayDate, name: holidayName.trim() }]);
                setHolidayDate("");
                setHolidayName("");
              }}
              className="cursor-pointer rounded-xl border border-slate-200 px-4 py-2 text-xs font-medium hover:bg-slate-50"
            >
              + Agregar Feriado
            </button>
          </div>
          {holidays.length > 0 && (
            <div className="flex flex-wrap gap-2 rounded-2xl bg-slate-50 p-3">
              {holidays.map((h, idx) => (
                <span
                  key={`${h.date}-${idx}`}
                  className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-white px-3 py-1 text-xs font-medium text-slate-700"
                >
                  {h.date} · {h.name}
                  <button
                    type="button"
                    onClick={() => setHolidays(holidays.filter((_, i) => i !== idx))}
                    className="text-slate-400 hover:text-red-600"
                  >
                    <Trash2 className="h-3 w-3" />
                  </button>
                </span>
              ))}
            </div>
          )}
        </div>
      )}

      {step === 4 && (
        <div className="space-y-5">
          <div className="rounded-2xl border border-violet-200 bg-violet-50/40 p-5">
            <p className="text-sm font-semibold text-slate-900">
              1. Ciclo de Vida (7 Estados) + Campos AD Base
            </p>
            <p className="mt-1 text-xs text-slate-600">
              Carga Nuevo, En Progreso, Espera Usuario (3h), Espera Proveedor (8h), Resuelto (48h
              cierre usuario), Cerrado y Cancelado, más manager, ubicación, ipPhone y departamento.
            </p>
            <button
              type="button"
              onClick={loadRecommendedStep4}
              className="gradient-primary mt-3 cursor-pointer rounded-full px-5 py-2 text-xs font-semibold text-white"
            >
              {statusesLoaded
                ? "✓ Estados, Prioridades y Campos AD Cargados"
                : "Cargar Estados, Prioridades y Campos AD en 1 Clic"}
            </button>
          </div>

          <div className="rounded-2xl border border-slate-200 p-4 space-y-3">
            <p className="text-xs font-semibold text-slate-800">
              2. Categorías del Catálogo de Servicio (Mínimo 1 obligatoria)
            </p>
            <div className="flex gap-2">
              <input
                type="text"
                placeholder="Ej. Hardware, Redes, Accesos y Licencias"
                value={newCategoryName}
                onChange={(e) => setNewCategoryName(e.target.value)}
                className="flex-1 rounded-xl border border-slate-200 px-3 py-2 text-xs"
              />
              <button
                type="button"
                onClick={addCategory}
                className="rounded-xl border border-slate-200 px-4 py-2 text-xs font-semibold hover:bg-slate-50"
              >
                + Agregar Categoría
              </button>
            </div>
            {categories.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {categories.map((c) => (
                  <span
                    key={c.id}
                    className="rounded-full bg-violet-50 px-3 py-1 text-xs font-medium text-violet-700"
                  >
                    ✓ {c.name}
                  </span>
                ))}
              </div>
            )}
          </div>

          <div className="rounded-2xl border border-slate-200 p-4 space-y-2">
            <p className="text-xs font-semibold text-slate-700">
              3. Atributo Extra desde Active Directory (Opcional)
            </p>
            <div className="grid gap-2 sm:grid-cols-3">
              <input
                type="text"
                placeholder="Nombre visible (ej. No. Empleado)"
                value={customAdLabel}
                onChange={(e) => setCustomAdLabel(e.target.value)}
                className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
              />
              <select
                value={customAdAttr}
                onChange={(e) => setCustomAdAttr(e.target.value)}
                className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs"
              >
                <option value="employeeID">employeeID</option>
                <option value="title">title (Puesto)</option>
                <option value="company">company (Empresa)</option>
                <option value="mobile">mobile (Celular)</option>
                <option value="extensionAttribute1">extensionAttribute1</option>
                <option value="extensionAttribute2">extensionAttribute2</option>
              </select>
              <button
                type="button"
                onClick={addCustomAdField}
                className="rounded-xl border border-slate-200 px-3 py-2 text-xs font-medium hover:bg-slate-50"
              >
                + Mapear Atributo AD
              </button>
            </div>
            {extraAdFields.length > 0 && (
              <p className="text-[11px] text-emerald-700">
                Agregados: {extraAdFields.map((x) => `${x.label} (${x.attr})`).join(", ")}
              </p>
            )}
          </div>
        </div>
      )}

      {step === 5 && (
        <div className="space-y-4">
          <div className="flex items-center gap-2 text-sm text-slate-600">
            <Network className="h-4 w-4 text-violet-600" />
            <span>Auto-Discover de Active Directory (Dominio + IP del Primary Domain Controller).</span>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <input
              type="text"
              placeholder="Nombre completo del dominio (ej. empresa.local)"
              value={adDomainName}
              onChange={(e) => setAdDomainName(e.target.value)}
              className="rounded-xl border border-slate-200 px-4 py-2.5 text-sm"
            />
            <input
              type="text"
              placeholder="IP del Primary Domain Controller (ej. 10.10.100.10)"
              value={adPdcIp}
              onChange={(e) => setAdPdcIp(e.target.value)}
              className="rounded-xl border border-slate-200 px-4 py-2.5 text-sm"
            />
            <input
              type="text"
              placeholder="Usuario lectura AD (ej. svc_ldap@empresa.local)"
              value={adBindUser}
              onChange={(e) => setAdBindUser(e.target.value)}
              className="rounded-xl border border-slate-200 px-4 py-2.5 text-sm"
            />
            <input
              type="password"
              placeholder="Contraseña usuario lectura AD"
              value={adBindPass}
              onChange={(e) => setAdBindPass(e.target.value)}
              className="rounded-xl border border-slate-200 px-4 py-2.5 text-sm"
            />
          </div>
          {adDiscoverMsg && (
            <p className="rounded-xl bg-slate-50 px-4 py-2.5 text-xs text-slate-700">
              {adDiscoverMsg}
            </p>
          )}
          <div className="flex flex-wrap gap-3">
            <button
              type="button"
              onClick={autoDiscoverAd}
              className="gradient-primary cursor-pointer rounded-full px-5 py-2.5 text-xs font-semibold text-white"
            >
              Auto-Descubrir y Probar Conexión
            </button>
            <button
              type="button"
              onClick={() => setLdapMode("deferred_local")}
              className={`cursor-pointer rounded-full border px-4 py-2.5 text-xs font-medium ${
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
              { label: "Categorías configuradas", ok: checklist.checks.categories_configured },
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
