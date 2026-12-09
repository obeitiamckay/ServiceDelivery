import { useEffect, useState } from "react";
import { Building2, CheckCircle2, Hash, Upload } from "lucide-react";
import { apiFetch } from "../../lib/api";

export interface SystemSettingsData {
  organization_name: string;
  logo_media_id: string | null;
  logo_url: string | null;
  timezone: string;
  date_format: string;
  time_format: "24h" | "12h";
  currency: string;
  base_url: string;
  default_notification_email: string | null;
  numbering_config: Record<string, { prefix: string; padding: number }>;
  sla_thresholds: { yellow_pct: number; orange_pct: number; red_pct: number };
  language_mode: "es_only" | "bilingual";
  default_language: "es" | "en";
  show_sla_to_end_user?: boolean;
  attachment_policy?: {
    max_file_mb?: number;
    max_files_per_request?: number;
    allowed_extensions?: string[];
    blocked_extensions?: string[];
  };
}

interface OrganizationConfigEditorProps {
  token: string;
  showCatalogInit?: boolean;
  onSaved?: (settings: SystemSettingsData, catalogId?: string) => void;
}

const TIMEZONES = [
  "America/Panama",
  "America/Mexico_City",
  "America/Bogota",
  "America/Lima",
  "America/Costa_Rica",
  "America/Guatemala",
  "America/Santo_Domingo",
  "America/Santiago",
  "America/Argentina/Buenos_Aires",
  "America/New_York",
  "Europe/Madrid",
  "UTC",
];

const CURRENCIES = ["USD", "PAB", "MXN", "COP", "PEN", "CRC", "EUR", "CLP", "ARS"];
const DATE_FORMATS = ["DD/MM/YYYY", "YYYY-MM-DD", "MM/DD/YYYY"];

const DEFAULT_NUMBERING: Record<string, { prefix: string; padding: number }> = {
  incidente: { prefix: "INC", padding: 4 },
  solicitud: { prefix: "SOL", padding: 4 },
  problema: { prefix: "PRB", padding: 4 },
  cambio: { prefix: "CHG", padding: 4 },
};

export function OrganizationConfigEditor({
  token,
  showCatalogInit = false,
  onSaved,
}: OrganizationConfigEditorProps) {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [orgName, setOrgName] = useState("Mi Empresa");
  const [logoMediaId, setLogoMediaId] = useState<string | null>(null);
  const [logoUrl, setLogoUrl] = useState<string | null>(null);
  const [timezone, setTimezone] = useState("America/Panama");
  const [languageMode, setLanguageMode] = useState<"es_only" | "bilingual">("es_only");
  const [defaultLanguage, setDefaultLanguage] = useState<"es" | "en">("es");
  const [dateFormat, setDateFormat] = useState("DD/MM/YYYY");
  const [timeFormat, setTimeFormat] = useState<"24h" | "12h">("24h");
  const [currency, setCurrency] = useState("USD");
  const [baseUrl, setBaseUrl] = useState(
    typeof window !== "undefined" ? window.location.origin : "https://service.mayszl.com"
  );
  const [fallbackEmail, setFallbackEmail] = useState("");
  const [showSlaToEndUser, setShowSlaToEndUser] = useState(false);
  const [maxFileMb, setMaxFileMb] = useState(10);
  const [maxFilesPerReq, setMaxFilesPerReq] = useState(5);
  const [allowedExtText, setAllowedExtText] = useState(
    "png, jpg, jpeg, webp, gif, pdf, txt, csv, docx, xlsx, mp4, webm"
  );
  const [numbering, setNumbering] = useState(DEFAULT_NUMBERING);
  const [yellowPct, setYellowPct] = useState(50);
  const [orangePct, setOrangePct] = useState(75);
  const [redPct, setRedPct] = useState(100);

  // Initial catalog fields for onboarding wizard
  const [catalogName, setCatalogName] = useState("Mesa de Servicio TI");
  const [departmentCode, setDepartmentCode] = useState("TI");
  const [hasExistingCatalog, setHasExistingCatalog] = useState(false);

  useEffect(() => {
    setLoading(true);
    Promise.all([
      apiFetch<SystemSettingsData>("/api/v1/system/settings", token),
      showCatalogInit
        ? apiFetch<Array<{ id: string; name: string; department_code: string }>>(
            "/api/v1/catalogs",
            token
          )
        : Promise.resolve([]),
    ])
      .then(([s, cats]) => {
        setOrgName(s.organization_name || "Mi Empresa");
        setLogoMediaId(s.logo_media_id || null);
        setLogoUrl(s.logo_url || null);
        setTimezone(s.timezone || "America/Panama");
        setLanguageMode(s.language_mode || "es_only");
        setDefaultLanguage(s.default_language || "es");
        setDateFormat(s.date_format || "DD/MM/YYYY");
        setTimeFormat(s.time_format || "24h");
        setCurrency(s.currency || "USD");
        if (s.base_url) setBaseUrl(s.base_url);
        setFallbackEmail(s.default_notification_email || "");
        setShowSlaToEndUser(Boolean(s.show_sla_to_end_user));
        if (s.attachment_policy) {
          setMaxFileMb(s.attachment_policy.max_file_mb ?? 10);
          setMaxFilesPerReq(s.attachment_policy.max_files_per_request ?? 5);
          if (s.attachment_policy.allowed_extensions?.length) {
            setAllowedExtText(s.attachment_policy.allowed_extensions.join(", "));
          }
        }
        if (s.numbering_config) {
          setNumbering({ ...DEFAULT_NUMBERING, ...s.numbering_config });
        }
        if (s.sla_thresholds) {
          setYellowPct(s.sla_thresholds.yellow_pct ?? 50);
          setOrangePct(s.sla_thresholds.orange_pct ?? 75);
          setRedPct(s.sla_thresholds.red_pct ?? 100);
        }
        if (cats.length > 0) {
          setHasExistingCatalog(true);
          setCatalogName(cats[0].name);
          setDepartmentCode(cats[0].department_code);
        }
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false));
  }, [token, showCatalogInit]);

  const handleLogoUpload = async (file: File | null) => {
    if (!file) return;
    setUploading(true);
    setError(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const uploaded = await apiFetch<{ id: string }>("/api/v1/media/upload", token, {
        method: "POST",
        body: fd,
      });
      setLogoMediaId(uploaded.id);
      setLogoUrl(`/api/v1/media/${uploaded.id}`);
      setMsg("Logo subido. Recuerda guardar la configuración.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo subir el logo");
    } finally {
      setUploading(false);
    }
  };

  const handleSave = async () => {
    setSaving(true);
    setError(null);
    setMsg(null);
    try {
      const saved = await apiFetch<SystemSettingsData>("/api/v1/system/settings", token, {
        method: "PUT",
        body: JSON.stringify({
          organization_name: orgName.trim() || "Mi Empresa",
          logo_media_id: logoMediaId,
          timezone,
          language_mode: languageMode,
          default_language: languageMode === "es_only" ? "es" : defaultLanguage,
          date_format: dateFormat,
          time_format: timeFormat,
          currency,
          base_url: baseUrl.trim() || window.location.origin,
          default_notification_email: fallbackEmail.trim() || null,
          show_sla_to_end_user: showSlaToEndUser,
          attachment_policy: {
            max_file_mb: Math.max(1, maxFileMb),
            max_files_per_request: Math.max(1, maxFilesPerReq),
            allowed_extensions: allowedExtText
              .split(/[\s,;]+/)
              .map((x) => x.trim().toLowerCase().replace(/^\./, ""))
              .filter(Boolean),
            blocked_extensions: [
              "exe",
              "msi",
              "bat",
              "cmd",
              "ps1",
              "sh",
              "js",
              "vbs",
              "html",
              "htm",
              "svg",
              "php",
              "jar",
              "scr",
            ],
          },
          numbering_config: numbering,
          sla_thresholds: {
            yellow_pct: yellowPct,
            orange_pct: orangePct,
            red_pct: redPct,
          },
        }),
      });

      let ensuredCatalogId: string | undefined;
      if (showCatalogInit) {
        const slug =
          catalogName
            .toLowerCase()
            .normalize("NFD")
            .replace(/[\u0300-\u036f]/g, "")
            .replace(/[^a-z0-9]+/g, "-")
            .replace(/^-|-$/g, "") || "ti-soporte";
        const cat = await apiFetch<{ id: string }>("/api/v1/setup-wizard/ensure-catalog", token, {
          method: "POST",
          body: JSON.stringify({
            name: catalogName.trim() || "Mesa de Servicio TI",
            slug,
            department_code: departmentCode.trim().toUpperCase() || "TI",
          }),
        });
        ensuredCatalogId = cat.id;
        setHasExistingCatalog(true);
      }

      setMsg("Configuración de organización guardada correctamente.");
      onSaved?.(saved, ensuredCatalogId);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error al guardar la organización");
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return <p className="text-sm text-slate-500">Cargando configuración de organización...</p>;
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2">
        <Building2 className="h-5 w-5 text-violet-600" />
        <h3 className="text-base font-semibold text-slate-900">
          Datos de la Organización y Preferencias Globales
        </h3>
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

      <div className="grid gap-4 md:grid-cols-2">
        <div>
          <label className="mb-1 block text-xs font-medium text-slate-600">
            Nombre de la organización
          </label>
          <input
            value={orgName}
            onChange={(e) => setOrgName(e.target.value)}
            className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm"
            placeholder="Ej. Corporativo Acme"
          />
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-slate-600">
            Logo corporativo
          </label>
          <div className="flex items-center gap-3">
            {logoUrl ? (
              <img
                src={logoUrl}
                alt="Logo"
                className="h-10 w-10 rounded-lg border border-slate-200 object-contain p-1"
              />
            ) : (
              <div className="gradient-primary flex h-10 w-10 items-center justify-center rounded-lg text-xs font-bold text-white">
                {orgName.slice(0, 2).toUpperCase()}
              </div>
            )}
            <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-slate-200 px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50">
              <Upload className="h-3.5 w-3.5 text-violet-600" />
              {uploading ? "Subiendo..." : "Subir imagen (PNG/SVG/JPG)"}
              <input
                type="file"
                accept="image/*"
                className="hidden"
                onChange={(e) => handleLogoUpload(e.target.files?.[0] ?? null)}
              />
            </label>
            {logoMediaId && (
              <button
                type="button"
                onClick={() => {
                  setLogoMediaId(null);
                  setLogoUrl(null);
                }}
                className="text-xs text-slate-500 hover:text-red-600"
              >
                Quitar
              </button>
            )}
          </div>
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-slate-600">
            Zona horaria principal
          </label>
          <select
            value={timezone}
            onChange={(e) => setTimezone(e.target.value)}
            className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm"
          >
            {TIMEZONES.map((tz) => (
              <option key={tz} value={tz}>
                {tz}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-slate-600">
            Idioma de la plataforma
          </label>
          <div className="flex gap-2">
            <select
              value={languageMode}
              onChange={(e) => setLanguageMode(e.target.value as "es_only" | "bilingual")}
              className="flex-1 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm"
            >
              <option value="es_only">Solo Español</option>
              <option value="bilingual">Bilingüe (Español / Inglés)</option>
            </select>
            {languageMode === "bilingual" && (
              <select
                value={defaultLanguage}
                onChange={(e) => setDefaultLanguage(e.target.value as "es" | "en")}
                className="w-28 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm"
              >
                <option value="es">ES</option>
                <option value="en">EN</option>
              </select>
            )}
          </div>
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-slate-600">
            Formato de fecha y hora
          </label>
          <div className="flex gap-2">
            <select
              value={dateFormat}
              onChange={(e) => setDateFormat(e.target.value)}
              className="flex-1 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm"
            >
              {DATE_FORMATS.map((f) => (
                <option key={f} value={f}>
                  {f}
                </option>
              ))}
            </select>
            <select
              value={timeFormat}
              onChange={(e) => setTimeFormat(e.target.value as "24h" | "12h")}
              className="w-28 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm"
            >
              <option value="24h">24 horas</option>
              <option value="12h">12 horas</option>
            </select>
          </div>
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-slate-600">Moneda</label>
          <select
            value={currency}
            onChange={(e) => setCurrency(e.target.value)}
            className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm"
          >
            {CURRENCIES.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-slate-600">
            URL base para enlaces en correos
          </label>
          <input
            value={baseUrl}
            onChange={(e) => setBaseUrl(e.target.value)}
            className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm"
            placeholder="https://soporte.miempresa.com"
          />
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-slate-600">
            Correo de alertas de respaldo (si no hay supervisor)
          </label>
          <input
            value={fallbackEmail}
            onChange={(e) => setFallbackEmail(e.target.value)}
            className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm"
            placeholder="servicedesk@miempresa.com"
          />
        </div>
      </div>

      {showCatalogInit && (
        <div className="rounded-2xl border border-violet-100 bg-violet-50/40 p-4">
          <p className="mb-2 text-xs font-semibold text-violet-900">
            {hasExistingCatalog
              ? "Catálogo principal activo"
              : "Catálogo de servicios inicial (Departamento)"}
          </p>
          <div className="grid gap-3 md:grid-cols-2">
            <div>
              <label className="mb-1 block text-[11px] font-medium text-slate-600">
                Nombre del catálogo
              </label>
              <input
                value={catalogName}
                disabled={hasExistingCatalog}
                onChange={(e) => setCatalogName(e.target.value)}
                className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm disabled:bg-slate-50"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] font-medium text-slate-600">
                Código de departamento
              </label>
              <input
                value={departmentCode}
                disabled={hasExistingCatalog}
                onChange={(e) => setDepartmentCode(e.target.value)}
                className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm disabled:bg-slate-50"
              />
            </div>
          </div>
        </div>
      )}

      {/* Numbering & SLA Semaphores */}
      <div className="grid gap-4 md:grid-cols-2">
        <div className="rounded-2xl border border-slate-200 p-4">
          <div className="mb-3 flex items-center gap-2">
            <Hash className="h-4 w-4 text-violet-600" />
            <h4 className="text-xs font-semibold text-slate-800">Prefijos y Numeración</h4>
          </div>
          <div className="grid grid-cols-2 gap-2.5">
            {(["incidente", "solicitud", "problema", "cambio"] as const).map((key) => {
              const cfg = numbering[key] || DEFAULT_NUMBERING[key];
              return (
                <div key={key} className="rounded-xl border border-slate-100 bg-slate-50 p-2.5">
                  <p className="mb-1 text-[11px] font-semibold capitalize text-slate-600">{key}</p>
                  <div className="flex gap-1.5">
                    <input
                      value={cfg.prefix}
                      maxLength={8}
                      onChange={(e) =>
                        setNumbering((prev) => ({
                          ...prev,
                          [key]: { ...cfg, prefix: e.target.value.toUpperCase() },
                        }))
                      }
                      className="w-20 rounded-lg border border-slate-200 bg-white px-2 py-1 text-xs font-mono"
                    />
                    <input
                      type="number"
                      min={3}
                      max={8}
                      value={cfg.padding}
                      onChange={(e) =>
                        setNumbering((prev) => ({
                          ...prev,
                          [key]: { ...cfg, padding: Math.max(3, Number(e.target.value) || 4) },
                        }))
                      }
                      className="w-16 rounded-lg border border-slate-200 bg-white px-2 py-1 text-xs"
                      title="Dígitos"
                    />
                  </div>
                  <p className="mt-1 text-[10px] text-slate-400">
                    Ej: {cfg.prefix}-{"1".padStart(cfg.padding, "0")}
                  </p>
                </div>
              );
            })}
          </div>
        </div>

        <div className="rounded-2xl border border-slate-200 p-4">
          <h4 className="mb-3 text-xs font-semibold text-slate-800">
            Umbrales del Semáforo SLA (%)
          </h4>
          <div className="space-y-3">
            <div className="flex items-center justify-between gap-3">
              <span className="text-xs text-amber-700">Seguimiento (Amarillo)</span>
              <input
                type="number"
                min={10}
                max={95}
                value={yellowPct}
                onChange={(e) => setYellowPct(Number(e.target.value) || 50)}
                className="w-24 rounded-lg border border-slate-200 px-2.5 py-1 text-xs"
              />
            </div>
            <div className="flex items-center justify-between gap-3">
              <span className="text-xs text-orange-700">Advertencia / Por vencer (Naranja)</span>
              <input
                type="number"
                min={20}
                max={99}
                value={orangePct}
                onChange={(e) => setOrangePct(Number(e.target.value) || 75)}
                className="w-24 rounded-lg border border-slate-200 px-2.5 py-1 text-xs"
              />
            </div>
            <div className="flex items-center justify-between gap-3">
              <span className="text-xs text-red-700">Vencido (Rojo)</span>
              <input
                type="number"
                min={50}
                max={200}
                value={redPct}
                onChange={(e) => setRedPct(Number(e.target.value) || 100)}
                className="w-24 rounded-lg border border-slate-200 px-2.5 py-1 text-xs"
              />
            </div>
          </div>
        </div>
      </div>

      {/* Portal SLA Visibility & Attachment Security Policy */}
      <div className="grid gap-4 md:grid-cols-2">
        <div className="rounded-2xl border border-slate-200 p-4 space-y-2">
          <h4 className="text-xs font-semibold text-slate-800">
            Visibilidad en Portal de Autoservicio
          </h4>
          <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-700">
            <input
              type="checkbox"
              checked={showSlaToEndUser}
              onChange={(e) => setShowSlaToEndUser(e.target.checked)}
            />
            Mostrar SLA estimado al usuario final en tarjetas del Catálogo de Servicios
          </label>
          <p className="text-[11px] text-slate-400">
            Desactivado por defecto para que el usuario final vea un catálogo simple sin detalles internos de SLA.
          </p>
        </div>

        <div className="rounded-2xl border border-slate-200 p-4 space-y-2.5">
          <h4 className="text-xs font-semibold text-slate-800">
            Política de Seguridad de Adjuntos
          </h4>
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="mb-1 block text-[11px] text-slate-600">Tamaño máx. (MB)</label>
              <input
                type="number"
                min={1}
                max={100}
                value={maxFileMb}
                onChange={(e) => setMaxFileMb(Math.max(1, Number(e.target.value) || 10))}
                className="w-full rounded-lg border border-slate-200 px-2.5 py-1 text-xs"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-600">Máx. archivos/envío</label>
              <input
                type="number"
                min={1}
                max={20}
                value={maxFilesPerReq}
                onChange={(e) => setMaxFilesPerReq(Math.max(1, Number(e.target.value) || 5))}
                className="w-full rounded-lg border border-slate-200 px-2.5 py-1 text-xs"
              />
            </div>
          </div>
          <div>
            <label className="mb-1 block text-[11px] text-slate-600">
              Extensiones permitidas (separadas por coma)
            </label>
            <input
              type="text"
              value={allowedExtText}
              onChange={(e) => setAllowedExtText(e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
            />
            <p className="mt-1 text-[10px] text-slate-400">
              Ejecutables y scripts (.exe, .bat, .ps1, .sh, .js, .html, .svg, .php) siempre bloqueados.
            </p>
          </div>
        </div>
      </div>

      <div className="flex justify-end">
        <button
          type="button"
          disabled={saving}
          onClick={handleSave}
          className="gradient-primary cursor-pointer rounded-full px-6 py-2 text-xs font-semibold text-white shadow-sm disabled:opacity-50"
        >
          {saving ? "Guardando..." : "Guardar configuración de organización"}
        </button>
      </div>
    </div>
  );
}
