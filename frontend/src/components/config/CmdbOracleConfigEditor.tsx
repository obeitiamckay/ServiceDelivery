import { useEffect, useState } from "react";
import {
  CheckCircle2,
  Database,
  Edit3,
  Plug,
  Plus,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { apiFetch } from "../../lib/api";

interface OracleDbConfigItem {
  id: string;
  catalog_id: string;
  name: string;
  host: string;
  port: number;
  service_name: string | null;
  sid: string | null;
  use_thick_mode: boolean;
  instant_client_dir: string | null;
  username: string;
  has_password: boolean;
  sql_query: string;
  column_mapping: Record<string, string>;
  status_mapping: Record<string, string>;
  auto_sync_enabled: boolean;
  sync_interval_minutes: number;
  last_sync_at: string | null;
  last_sync_summary: {
    total_rows?: number;
    created?: number;
    updated?: number;
    skipped?: number;
    synced_at?: string;
  } | null;
  is_active: boolean;
}

interface OraclePreviewResult {
  ok: boolean;
  db_version?: string;
  columns?: string[];
  sample_rows?: Array<Record<string, unknown>>;
  preview_count?: number;
  error?: string;
}

interface CmdbOracleConfigEditorProps {
  catalogId: string;
  token: string;
  onChanged?: () => void;
}

const DEFAULT_MAPPING: Record<string, string> = {
  asset_tag: "ASSET_TAG",
  name: "NAME",
  asset_type_code: "ASSET_TYPE",
  serial_number: "SERIAL_NUMBER",
  status: "STATUS",
  location: "LOCATION",
  vendor: "VENDOR",
  owner_name: "OWNER_NAME",
  purchase_date: "PURCHASE_DATE",
  warranty_months: "WARRANTY_MONTHS",
  erp_external_id: "ERP_EXTERNAL_ID",
  notes: "NOTES",
};

const MAPPING_LABELS: Array<{ key: string; label: string; required?: boolean }> = [
  { key: "asset_tag", label: "Código / Asset Tag", required: true },
  { key: "name", label: "Nombre / Descripción", required: true },
  { key: "asset_type_code", label: "Tipo / Subtipo CI" },
  { key: "serial_number", label: "Número de Serie" },
  { key: "status", label: "Estado (A/R/F)" },
  { key: "location", label: "Departamento / Ubicación" },
  { key: "owner_name", label: "Responsable" },
  { key: "vendor", label: "Proveedor" },
  { key: "purchase_date", label: "Fecha Compra" },
  { key: "warranty_months", label: "Garantía (meses)" },
  { key: "erp_external_id", label: "ID Externo ERP" },
  { key: "notes", label: "Observaciones" },
];

export function CmdbOracleConfigEditor({
  catalogId,
  token,
  onChanged,
}: CmdbOracleConfigEditorProps) {
  const [configs, setConfigs] = useState<OracleDbConfigItem[]>([]);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [hasSavedPass, setHasSavedPass] = useState(false);

  const [name, setName] = useState("Oracle Activo Fijo (MAYS)");
  const [host, setHost] = useState("");
  const [port, setPort] = useState(1521);
  const [serviceName, setServiceName] = useState("MAYS");
  const [sid, setSid] = useState("");
  const [useThickMode, setUseThickMode] = useState(true);
  const [instantClientDir, setInstantClientDir] = useState("/opt/oracle/instantclient_19");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [sqlQuery, setSqlQuery] = useState("");
  const [colMapping, setColMapping] = useState<Record<string, string>>(DEFAULT_MAPPING);
  const [autoSync, setAutoSync] = useState(true);
  const [syncInterval, setSyncInterval] = useState(360);

  const [testing, setTesting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [syncingId, setSyncingId] = useState<string | null>(null);
  const [preview, setPreview] = useState<OraclePreviewResult | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Legacy Oracle ERP REST (kept available)
  const [erpUrl, setErpUrl] = useState("");
  const [erpToken, setErpToken] = useState("");

  const loadAll = async () => {
    if (!catalogId) return;
    try {
      const [rows, defaults] = await Promise.all([
        apiFetch<OracleDbConfigItem[]>(`/api/v1/catalogs/${catalogId}/cmdb/oracle-db`, token),
        apiFetch<{
          sql_query: string;
          column_mapping: Record<string, string>;
          instant_client_dir: string;
        }>(`/api/v1/catalogs/${catalogId}/cmdb/oracle-db/defaults`, token),
      ]);
      setConfigs(rows);
      if (!sqlQuery && defaults?.sql_query) {
        setSqlQuery(defaults.sql_query);
        setColMapping(defaults.column_mapping || DEFAULT_MAPPING);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando conectores Oracle DB");
    }
  };

  useEffect(() => {
    loadAll();
  }, [catalogId, token]);

  const loadTemplate = async () => {
    try {
      const defaults = await apiFetch<{
        sql_query: string;
        column_mapping: Record<string, string>;
      }>(`/api/v1/catalogs/${catalogId}/cmdb/oracle-db/defaults`, token);
      setSqlQuery(defaults.sql_query);
      setColMapping(defaults.column_mapping || DEFAULT_MAPPING);
      setMsg("Plantilla SQL de solo lectura (ACTIVO_FIJO 2019+, Activos y En Reparación) cargada.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo cargar la plantilla SQL");
    }
  };

  const resetForm = () => {
    setEditingId(null);
    setHasSavedPass(false);
    setName("Oracle Activo Fijo (MAYS)");
    setHost("");
    setPort(1521);
    setServiceName("MAYS");
    setSid("");
    setUseThickMode(true);
    setInstantClientDir("/opt/oracle/instantclient_19");
    setUsername("");
    setPassword("");
    setAutoSync(true);
    setSyncInterval(360);
    setPreview(null);
  };

  const loadForEdit = (cfg: OracleDbConfigItem) => {
    setEditingId(cfg.id);
    setHasSavedPass(cfg.has_password);
    setName(cfg.name);
    setHost(cfg.host);
    setPort(cfg.port);
    setServiceName(cfg.service_name || "");
    setSid(cfg.sid || "");
    setUseThickMode(cfg.use_thick_mode);
    setInstantClientDir(cfg.instant_client_dir || "/opt/oracle/instantclient_19");
    setUsername(cfg.username);
    setPassword("");
    setSqlQuery(cfg.sql_query);
    setColMapping({ ...DEFAULT_MAPPING, ...(cfg.column_mapping || {}) });
    setAutoSync(cfg.auto_sync_enabled);
    setSyncInterval(cfg.sync_interval_minutes || 360);
    setPreview(null);
    setError(null);
    setMsg(`Editando conector "${cfg.name}". Deja la contraseña vacía para conservar la guardada.`);
  };

  const handleTest = async () => {
    if (!host.trim() || !username.trim()) {
      setError("Ingresa el Host/IP y el usuario de solo lectura de Oracle.");
      return;
    }
    setTesting(true);
    setError(null);
    setPreview(null);
    try {
      const res = await apiFetch<OraclePreviewResult>("/api/v1/cmdb/oracle-db/test", token, {
        method: "POST",
        body: JSON.stringify({
          config_id: editingId,
          host: host.trim(),
          port,
          service_name: serviceName.trim() || null,
          sid: sid.trim() || null,
          use_thick_mode: useThickMode,
          instant_client_dir: instantClientDir.trim() || "/opt/oracle/instantclient_19",
          username: username.trim(),
          password,
          sql_query: sqlQuery,
          limit: 5,
        }),
      });
      setPreview(res);
      if (!res.ok && res.error) {
        setError(res.error);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error probando conexión Oracle DB");
    } finally {
      setTesting(false);
    }
  };

  const handleSave = async () => {
    if (!host.trim() || !username.trim() || !sqlQuery.trim()) {
      setError("Host, usuario y consulta SELECT son obligatorios.");
      return;
    }
    setSaving(true);
    setError(null);
    setMsg(null);
    const body = {
      name: name.trim() || "Oracle Activo Fijo",
      host: host.trim(),
      port,
      service_name: serviceName.trim() || null,
      sid: sid.trim() || null,
      use_thick_mode: useThickMode,
      instant_client_dir: instantClientDir.trim() || "/opt/oracle/instantclient_19",
      username: username.trim(),
      password,
      sql_query: sqlQuery,
      column_mapping: colMapping,
      auto_sync_enabled: autoSync,
      sync_interval_minutes: Math.max(15, Number(syncInterval) || 360),
    };
    try {
      if (editingId) {
        await apiFetch(`/api/v1/cmdb/oracle-db/${editingId}`, token, {
          method: "PATCH",
          body: JSON.stringify(body),
        });
        setMsg(`Conector Oracle DB "${body.name}" actualizado.`);
      } else {
        await apiFetch(`/api/v1/catalogs/${catalogId}/cmdb/oracle-db`, token, {
          method: "POST",
          body: JSON.stringify(body),
        });
        setMsg(`Conector Oracle DB "${body.name}" guardado.`);
      }
      resetForm();
      await loadAll();
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error guardando configuración Oracle DB");
    } finally {
      setSaving(false);
    }
  };

  const handleSync = async (cfg: OracleDbConfigItem) => {
    setSyncingId(cfg.id);
    setError(null);
    setMsg(null);
    try {
      const res = await apiFetch<{
        total_rows: number;
        created: number;
        updated: number;
        skipped: number;
      }>(`/api/v1/cmdb/oracle-db/${cfg.id}/sync`, token, { method: "POST" });
      setMsg(
        `Sincronización "${cfg.name}" completada: ${res.total_rows} leídos · ${res.created} creados · ${res.updated} actualizados · ${res.skipped} omitidos.`
      );
      await loadAll();
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error sincronizando activos desde Oracle");
    } finally {
      setSyncingId(null);
    }
  };

  const handleDelete = async (id: string) => {
    try {
      await apiFetch(`/api/v1/cmdb/oracle-db/${id}`, token, { method: "DELETE" });
      if (editingId === id) resetForm();
      await loadAll();
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error eliminando conector Oracle DB");
    }
  };

  const handleInitRest = async () => {
    setError(null);
    setMsg(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/cmdb/asset-types/apply-defaults`, token, {
        method: "POST",
      });
      if (erpUrl.trim()) {
        await apiFetch("/api/v1/erp/config", token, {
          method: "POST",
          body: JSON.stringify({
            catalog_id: catalogId,
            name: "Oracle ERP REST",
            base_url: erpUrl.trim(),
            auth_type: "bearer",
            auth_token: erpToken.trim(),
          }),
        });
      }
      setMsg("Esquemas base CMDB y configuración ERP REST actualizados.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error guardando ERP REST");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Database className="h-5 w-5 text-violet-600" />
          <h3 className="text-base font-semibold text-slate-900">
            CMDB: Conector Directo a Base de Datos Oracle (Solo Lectura)
          </h3>
        </div>
        <button
          type="button"
          onClick={loadTemplate}
          className="flex cursor-pointer items-center gap-1.5 rounded-full border border-violet-200 bg-violet-50 px-4 py-1.5 text-xs font-semibold text-violet-800 hover:bg-violet-100"
        >
          <Sparkles className="h-3.5 w-3.5" /> Cargar plantilla SQL ACTIVO_FIJO (2019+)
        </button>
      </div>

      <div className="flex items-start gap-2 rounded-xl border border-violet-200 bg-violet-50/50 px-3.5 py-2.5 text-xs text-violet-950">
        <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-violet-600" />
        <span>
          Conexión estrictamente de <strong>solo lectura</strong> (valida en servidor que solo se
          ejecuten consultas <code className="font-mono">SELECT</code> /{" "}
          <code className="font-mono">WITH</code>; bloquea cualquier DDL/DML). Soporta{" "}
          <strong>Oracle 11g</strong> (modo Thick con Instant Client 19c) y 12c/19c+.
        </span>
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-xs text-red-700">
          {error}
        </div>
      )}
      {msg && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-800">
          <CheckCircle2 className="h-4 w-4 shrink-0" /> {msg}
        </div>
      )}

      {/* Main Oracle DB Connection & SQL Query Form */}
      <div className="space-y-4 rounded-2xl border border-slate-200 p-4 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="font-semibold text-slate-800">
            {editingId ? "Editar Conector Oracle DB" : "Configurar Conector Oracle DB"}
          </h4>
          {editingId && (
            <button
              type="button"
              onClick={resetForm}
              className="flex cursor-pointer items-center gap-1 rounded-full border border-slate-200 px-3 py-1 text-[11px] text-slate-600 hover:bg-slate-50"
            >
              <X className="h-3 w-3" /> Cancelar edición
            </button>
          )}
        </div>

        <div className="grid gap-2.5 md:grid-cols-3">
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Nombre (ej. Oracle Activo Fijo)"
            className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
          />
          <input
            value={host}
            onChange={(e) => setHost(e.target.value)}
            placeholder="Host / IP Oracle (ej. 10.10.105.60)"
            className="rounded-xl border border-slate-200 px-3 py-2 font-mono text-xs"
          />
          <div className="grid grid-cols-2 gap-2">
            <input
              type="number"
              value={port}
              onChange={(e) => setPort(Number(e.target.value) || 1521)}
              placeholder="Puerto 1521"
              className="rounded-xl border border-slate-200 px-3 py-2 font-mono text-xs"
            />
            <input
              value={serviceName}
              onChange={(e) => setServiceName(e.target.value)}
              placeholder="Service Name (ej. MAYS)"
              className="rounded-xl border border-slate-200 px-3 py-2 font-mono text-xs"
            />
          </div>
          <input
            value={sid}
            onChange={(e) => setSid(e.target.value)}
            placeholder="SID (solo si no usas Service Name)"
            className="rounded-xl border border-slate-200 px-3 py-2 font-mono text-xs"
          />
          <input
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            placeholder="Usuario Oracle (solo lectura)"
            className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
          />
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder={
              hasSavedPass ? "Contraseña guardada (dejar vacío)" : "Contraseña Oracle"
            }
            className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
          />
        </div>

        <div className="grid gap-2.5 md:grid-cols-3">
          <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-700">
            <input
              type="checkbox"
              checked={useThickMode}
              onChange={(e) => setUseThickMode(e.target.checked)}
            />
            Modo Thick (Instant Client 19c · Oracle 11g)
          </label>
          <input
            value={instantClientDir}
            onChange={(e) => setInstantClientDir(e.target.value)}
            placeholder="/opt/oracle/instantclient_19"
            className="rounded-xl border border-slate-200 px-3 py-2 font-mono text-xs"
          />
          <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5">
            <label className="flex cursor-pointer items-center gap-1.5 text-xs text-slate-700">
              <input
                type="checkbox"
                checked={autoSync}
                onChange={(e) => setAutoSync(e.target.checked)}
              />
              Auto-sync cada
            </label>
            <input
              type="number"
              min={15}
              value={syncInterval}
              onChange={(e) => setSyncInterval(Math.max(15, Number(e.target.value) || 360))}
              className="w-20 rounded-lg border border-slate-200 bg-white px-2 py-1 text-xs"
            />
            <span className="text-[11px] text-slate-500">min</span>
          </div>
        </div>

        <div>
          <label className="mb-1 block text-[11px] font-semibold text-slate-700">
            Consulta SQL de extracción (solo lectura — SELECT / WITH)
          </label>
          <textarea
            rows={9}
            value={sqlQuery}
            onChange={(e) => setSqlQuery(e.target.value)}
            placeholder="SELECT 'AF-' || a.no_activo AS asset_tag, a.descripcion AS name, ... FROM ACTIVO_FIJO.AF_ACTIVO a WHERE ..."
            className="w-full rounded-xl border border-slate-200 bg-slate-950 p-3 font-mono text-[11px] text-emerald-300"
          />
        </div>

        <div>
          <p className="mb-2 text-[11px] font-semibold text-slate-700">
            Mapeo de columnas Oracle → campos CMDB (las columnas adicionales se guardan
            automáticamente en atributos)
          </p>
          <div className="grid gap-2 sm:grid-cols-2 md:grid-cols-4">
            {MAPPING_LABELS.map((m) => (
              <div key={m.key}>
                <label className="mb-0.5 block text-[10px] font-medium text-slate-500">
                  {m.label} {m.required ? "*" : ""}
                </label>
                <input
                  value={colMapping[m.key] || ""}
                  onChange={(e) =>
                    setColMapping((prev) => ({ ...prev, [m.key]: e.target.value }))
                  }
                  placeholder={DEFAULT_MAPPING[m.key]}
                  className="w-full rounded-lg border border-slate-200 px-2 py-1 font-mono text-[11px]"
                />
              </div>
            ))}
          </div>
        </div>

        {preview && preview.ok && (
          <div className="space-y-2 rounded-xl border border-emerald-200 bg-emerald-50/50 p-3">
            <p className="font-semibold text-emerald-900">
              Conexión Oracle exitosa · Versión {preview.db_version} · {preview.preview_count}{" "}
              filas de muestra ({preview.columns?.length || 0} columnas detectadas)
            </p>
            {preview.sample_rows && preview.sample_rows.length > 0 && (
              <div className="max-h-52 overflow-auto rounded-lg border border-emerald-200 bg-white">
                <table className="w-full text-left text-[10px]">
                  <thead className="bg-slate-50 text-slate-600">
                    <tr>
                      {(preview.columns || []).slice(0, 8).map((c) => (
                        <th key={c} className="px-2 py-1.5 font-mono font-semibold">
                          {c}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {preview.sample_rows.map((r, i) => (
                      <tr key={i}>
                        {(preview.columns || []).slice(0, 8).map((c) => (
                          <td key={c} className="max-w-[180px] truncate px-2 py-1 text-slate-700">
                            {String(r[c] ?? "—")}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        <div className="flex flex-wrap justify-end gap-2">
          <button
            type="button"
            disabled={testing}
            onClick={handleTest}
            className="flex cursor-pointer items-center gap-1.5 rounded-full border border-slate-200 bg-white px-4 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <Plug className="h-3.5 w-3.5 text-violet-600" />
            {testing ? "Probando Oracle..." : "Probar conexión y vista previa"}
          </button>
          <button
            type="button"
            disabled={saving}
            onClick={handleSave}
            className="flex cursor-pointer items-center gap-1.5 rounded-full bg-slate-900 px-5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800"
          >
            <Plus className="h-3.5 w-3.5" />
            {editingId ? "Actualizar conector" : "Guardar conector"}
          </button>
        </div>

        {/* Saved Oracle DB configs */}
        {configs.length > 0 && (
          <div className="space-y-2 border-t border-slate-100 pt-3">
            <p className="text-[11px] font-semibold text-slate-500">
              Conectores Oracle DB registrados
            </p>
            {configs.map((cfg) => (
              <div
                key={cfg.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-3.5 py-2.5"
              >
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <p className="font-semibold text-slate-900">{cfg.name}</p>
                    <span className="rounded-full bg-violet-100 px-2 py-0.5 font-mono text-[10px] font-semibold text-violet-800">
                      {cfg.host}:{cfg.port}/{cfg.service_name || cfg.sid}
                    </span>
                    {cfg.auto_sync_enabled && (
                      <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-semibold text-emerald-800">
                        Auto cada {cfg.sync_interval_minutes} min
                      </span>
                    )}
                  </div>
                  <p className="mt-0.5 text-[11px] text-slate-500">
                    Usuario: {cfg.username}
                    {cfg.last_sync_at
                      ? ` · Última sync: ${new Date(cfg.last_sync_at).toLocaleString("es-PA")} (${
                          cfg.last_sync_summary?.created ?? 0
                        } creados, ${cfg.last_sync_summary?.updated ?? 0} actualizados)`
                      : " · Sin sincronizar aún"}
                  </p>
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => loadForEdit(cfg)}
                    className="flex cursor-pointer items-center gap-1 rounded-full border border-slate-200 px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                  >
                    <Edit3 className="h-3 w-3" /> Editar
                  </button>
                  <button
                    type="button"
                    disabled={syncingId === cfg.id}
                    onClick={() => handleSync(cfg)}
                    className="gradient-primary flex cursor-pointer items-center gap-1 rounded-full px-3 py-1 text-[11px] font-semibold text-white disabled:opacity-50"
                  >
                    <RefreshCw
                      className={`h-3 w-3 ${syncingId === cfg.id ? "animate-spin" : ""}`}
                    />
                    {syncingId === cfg.id ? "Sincronizando..." : "Sincronizar ahora"}
                  </button>
                  <button
                    type="button"
                    onClick={() => handleDelete(cfg.id)}
                    className="cursor-pointer p-1 text-slate-400 hover:text-red-600"
                    title="Eliminar"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Optional Oracle ERP REST section */}
      <details className="rounded-2xl border border-slate-200 p-4 text-xs">
        <summary className="cursor-pointer font-semibold text-slate-700">
          Opcional: Integración Oracle ERP REST / ORDS y esquemas base CMDB
        </summary>
        <div className="mt-3 space-y-3">
          <div className="grid gap-3 md:grid-cols-2">
            <input
              value={erpUrl}
              onChange={(e) => setErpUrl(e.target.value)}
              placeholder="URL base Oracle ERP / ORDS (ej. https://erp.miempresa.com/ords)"
              className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
            />
            <input
              type="password"
              value={erpToken}
              onChange={(e) => setErpToken(e.target.value)}
              placeholder="Bearer Token Oracle ERP"
              className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
            />
          </div>
          <button
            type="button"
            onClick={handleInitRest}
            className="cursor-pointer rounded-full border border-slate-300 bg-white px-5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            Inicializar esquemas base y guardar ERP REST
          </button>
        </div>
      </details>
    </div>
  );
}
