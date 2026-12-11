import { useState } from "react";
import {
  Building2,
  CheckCircle2,
  Clock,
  Database,
  Download,
  FolderTree,
  Gauge,
  GitBranch,
  GitPullRequest,
  History,
  Mail,
  Network,
  RefreshCw,
  Rocket,
  ShieldCheck,
  Star,
  Terminal,
  Users,
  Zap,
} from "lucide-react";
import type { HealthInfo, SystemInfo } from "../App";
import { es } from "../i18n/es";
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
import { ChangeWorkflowConfigEditor } from "./config/ChangeWorkflowConfigEditor";
import { ProductivityConfigEditor } from "./config/ProductivityConfigEditor";
import { WorkflowRulesEditor } from "./config/WorkflowRulesEditor";
import { ConfigAuditViewer } from "./config/ConfigAuditViewer";

interface SettingsConsoleProps {
  catalogId: string;
  token: string;
  isAdmin?: boolean;
  health?: HealthInfo | null;
  systemInfo?: SystemInfo | null;
  onConfigChanged?: () => void;
}

type AdminSection =
  | "organization"
  | "schedule"
  | "lifecycle"
  | "priorities"
  | "sla"
  | "groups"
  | "categories"
  | "email"
  | "directory"
  | "changes_cab"
  | "productivity"
  | "workflows"
  | "cmdb"
  | "maint"
  | "audit";

const NAV_ITEMS: Array<{
  key: AdminSection;
  label: string;
  icon: typeof Building2;
  requiresCatalog?: boolean;
  adminOnly?: boolean;
}> = [
  { key: "organization", label: "Organización y Numeración", icon: Building2 },
  { key: "schedule", label: "Horario Laboral y Feriados", icon: Clock, requiresCatalog: true },
  { key: "lifecycle", label: "Ciclo de Vida y Transiciones", icon: GitBranch, requiresCatalog: true },
  { key: "priorities", label: "Matriz de Prioridades", icon: Gauge, requiresCatalog: true },
  { key: "sla", label: "Políticas SLA", icon: ShieldCheck, requiresCatalog: true },
  { key: "groups", label: "Grupos y Agentes", icon: Users, requiresCatalog: true },
  { key: "categories", label: "Categorías y Catálogo", icon: FolderTree, requiresCatalog: true },
  { key: "email", label: "Correo y Plantillas", icon: Mail },
  { key: "directory", label: "Directorio AD/LDAP", icon: Network },
  { key: "changes_cab", label: "Cambios y CAB", icon: GitPullRequest, requiresCatalog: true },
  { key: "productivity", label: "Productividad y CSAT", icon: Star, requiresCatalog: true },
  { key: "workflows", label: "Motor de Workflow", icon: Zap, requiresCatalog: true },
  { key: "cmdb", label: "CMDB y Oracle ERP", icon: Database, requiresCatalog: true },
  { key: "maint", label: "Mantenimiento Servidor", icon: Terminal, adminOnly: true },
  { key: "audit", label: "Bitácora de Configuración", icon: History },
];

export function SettingsConsole({
  catalogId,
  token,
  isAdmin = true,
  health,
  systemInfo,
  onConfigChanged,
}: SettingsConsoleProps) {
  const [section, setSection] = useState<AdminSection>("organization");
  const [erpUrl, setErpUrl] = useState("");
  const [erpToken, setErpToken] = useState("");
  const [cmdbMsg, setCmdbMsg] = useState<string | null>(null);
  const [maintOut, setMaintOut] = useState("");
  const [maintRunning, setMaintRunning] = useState(false);
  const [updateInfo, setUpdateInfo] = useState<{
    current_commit: string;
    branch: string;
    commits_behind: number;
    update_available: boolean;
    error?: string;
  } | null>(null);
  const [checkingUpdate, setCheckingUpdate] = useState(false);
  const [exportingAc, setExportingAc] = useState(false);

  const handleSaveCmdb = async () => {
    setCmdbMsg(null);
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
      setCmdbMsg("Tipos de activos CMDB (Red y Licencias) y configuración Oracle ERP aplicados.");
    } catch (e) {
      setCmdbMsg(e instanceof Error ? e.message : "Error guardando CMDB/ERP");
    }
  };

  const checkUpdates = async () => {
    setCheckingUpdate(true);
    try {
      const res = await apiFetch<{
        current_commit: string;
        branch: string;
        commits_behind: number;
        update_available: boolean;
        error?: string;
      }>("/api/v1/system/maintenance/update-status", token);
      setUpdateInfo(res);
    } catch (e) {
      setMaintOut(e instanceof Error ? e.message : "No se pudo verificar actualizaciones");
    } finally {
      setCheckingUpdate(false);
    }
  };

  const downloadAutoconfig = async (includeSecrets: boolean) => {
    setExportingAc(true);
    try {
      const res = await fetch(
        `/api/v1/system/maintenance/autoconfig/export?include_secrets=${includeSecrets ? "true" : "false"}`,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || "No se pudo exportar la autoconfiguración");
      }
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = includeSecrets
        ? "servicedelivery-autoconfig-completo.json"
        : "servicedelivery-autoconfig-plantilla.json";
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
      setMaintOut(
        `Archivo de autoconfiguración (${
          includeSecrets ? "completo con credenciales para reinstalación" : "plantilla sin secretos"
        }) descargado correctamente.`
      );
    } catch (e) {
      setMaintOut(e instanceof Error ? e.message : "Error exportando autoconfiguración");
    } finally {
      setExportingAc(false);
    }
  };

  const runMaintenance = async (action: string) => {
    setMaintRunning(true);
    setMaintOut("");
    try {
      const res = await apiFetch<Record<string, unknown>>(
        "/api/v1/system/maintenance/execute",
        token,
        {
          method: "POST",
          body: JSON.stringify({ action }),
        }
      );
      setMaintOut(JSON.stringify(res, null, 2));
    } catch (e) {
      setMaintOut(e instanceof Error ? e.message : "Error ejecutando mantenimiento");
    } finally {
      setMaintRunning(false);
    }
  };

  const activeNav = NAV_ITEMS.find((i) => i.key === section);
  const missingCatalog = Boolean(activeNav?.requiresCatalog && !catalogId);

  return (
    <div className="grid gap-6 lg:grid-cols-12">
      {/* Admin Center Left Menu */}
      <aside className="space-y-1 rounded-3xl border border-slate-200 bg-[#FAFAFC] p-3 lg:col-span-3">
        <p className="px-3 py-2 text-[11px] font-semibold uppercase tracking-wide text-slate-400">
          Centro de Administración
        </p>
        {NAV_ITEMS.filter((item) => !item.adminOnly || isAdmin).map((item) => {
          const Icon = item.icon;
          const active = section === item.key;
          return (
            <button
              key={item.key}
              type="button"
              onClick={() => setSection(item.key)}
              className={`flex w-full cursor-pointer items-center gap-2.5 rounded-xl px-3 py-2 text-left text-xs font-medium transition ${
                active
                  ? "bg-white text-slate-900 shadow-2xs ring-1 ring-slate-200"
                  : "text-slate-600 hover:bg-white/80 hover:text-slate-900"
              }`}
            >
              <Icon className={`h-4 w-4 shrink-0 ${active ? "text-violet-600" : "text-slate-400"}`} />
              <span className="truncate">{item.label}</span>
            </button>
          );
        })}
      </aside>

      {/* Active Section Panel */}
      <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-2xs lg:col-span-9">
        {missingCatalog ? (
          <div className="rounded-2xl border border-amber-200 bg-amber-50 p-6 text-center text-xs text-amber-900">
            Primero crea un catálogo de servicio (desde el Asistente de Configuración) para
            administrar esta sección.
          </div>
        ) : (
          <>
            {section === "organization" && (
              <OrganizationConfigEditor token={token} onSaved={() => onConfigChanged?.()} />
            )}
            {section === "schedule" && (
              <ScheduleConfigEditor
                catalogId={catalogId}
                token={token}
                onSaved={() => onConfigChanged?.()}
              />
            )}
            {section === "lifecycle" && (
              <LifecycleConfigEditor
                catalogId={catalogId}
                token={token}
                onChanged={() => onConfigChanged?.()}
              />
            )}
            {section === "priorities" && (
              <PriorityMatrixEditor
                catalogId={catalogId}
                token={token}
                onSaved={() => onConfigChanged?.()}
              />
            )}
            {section === "sla" && (
              <SlaPoliciesEditor
                catalogId={catalogId}
                token={token}
                onChanged={() => onConfigChanged?.()}
              />
            )}
            {section === "groups" && (
              <GroupsAgentsEditor
                catalogId={catalogId}
                token={token}
                onChanged={() => onConfigChanged?.()}
              />
            )}
            {section === "changes_cab" && (
              <ChangeWorkflowConfigEditor
                catalogId={catalogId}
                token={token}
                onSaved={() => onConfigChanged?.()}
              />
            )}
            {section === "productivity" && (
              <ProductivityConfigEditor
                catalogId={catalogId}
                token={token}
                onSaved={() => onConfigChanged?.()}
              />
            )}
            {section === "workflows" && (
              <WorkflowRulesEditor
                catalogId={catalogId}
                token={token}
                onChanged={() => onConfigChanged?.()}
              />
            )}
            {section === "categories" && (
              <CategoriesCatalogEditor
                catalogId={catalogId}
                token={token}
                onChanged={() => onConfigChanged?.()}
              />
            )}
            {section === "email" && (
              <EmailConfigEditor
                catalogId={catalogId}
                token={token}
                onChanged={() => onConfigChanged?.()}
              />
            )}
            {section === "directory" && (
              <DirectoryConfigEditor token={token} onChanged={() => onConfigChanged?.()} />
            )}
            {section === "cmdb" && (
              <div className="space-y-4">
                <div className="flex items-center gap-2">
                  <Database className="h-5 w-5 text-violet-600" />
                  <h3 className="text-base font-semibold text-slate-900">
                    CMDB (Activos y Licencias) e Integración Oracle ERP REST
                  </h3>
                </div>
                {cmdbMsg && (
                  <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-800">
                    {cmdbMsg}
                  </div>
                )}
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
                  onClick={handleSaveCmdb}
                  className="gradient-primary cursor-pointer rounded-full px-6 py-2 text-xs font-semibold text-white"
                >
                  Inicializar esquemas CMDB y guardar ERP
                </button>
              </div>
            )}
            {section === "maint" && isAdmin && (
              <div className="space-y-5">
                <div className="flex items-center gap-2">
                  <Terminal className="h-5 w-5 text-violet-600" />
                  <h3 className="text-base font-semibold text-slate-900">
                    Mantenimiento y Salud del Servidor (Rocky Linux 10)
                  </h3>
                </div>

                {/* Technical Server Status Cards (moved from Bandeja — admin_global only) */}
                <div className="grid gap-3 md:grid-cols-3">
                  <div className="rounded-2xl border border-slate-200 bg-[#FAFAFC] p-4">
                    <div className="mb-1.5 flex items-center justify-between">
                      <span className="text-[11px] font-medium text-slate-500">
                        Motor de Base de Datos
                      </span>
                      <CheckCircle2 className="h-4 w-4 text-emerald-500" />
                    </div>
                    <p className="text-sm font-semibold text-slate-900">
                      {health ? "PostgreSQL Activo" : "Verificando..."}
                    </p>
                    <p className="mt-1 truncate text-[11px] text-slate-500">
                      {health?.database_version ?? "Conectando con backend"}
                    </p>
                  </div>

                  <div className="rounded-2xl border border-slate-200 bg-[#FAFAFC] p-4">
                    <span className="text-[11px] font-medium text-slate-500">
                      Idioma y Zona Horaria
                    </span>
                    <p className="mt-1.5 text-sm font-semibold text-slate-900">
                      {systemInfo?.language_mode === "bilingual"
                        ? "Español / Inglés"
                        : "Solo Español"}
                    </p>
                    <p className="mt-1 text-[11px] text-slate-500">
                      {systemInfo?.timezone ?? "America/Panama"}
                    </p>
                  </div>

                  <div className="rounded-2xl border border-slate-200 bg-[#FAFAFC] p-4">
                    <span className="text-[11px] font-medium text-slate-500">
                      Capacidad Multi-Catálogo
                    </span>
                    <p className="gradient-primary-text mt-1.5 text-sm font-bold">
                      {systemInfo?.active_catalog_count ?? 0} / {systemInfo?.max_catalogs ?? 5}{" "}
                      Instancias
                    </p>
                    <p className="mt-1 text-[11px] text-slate-500">{es.status.catalogLimit}</p>
                  </div>
                </div>

                {/* Self-Sufficient Auto-Upgrade & Autoconfig Export Card */}
                <div className="space-y-3 rounded-2xl border border-violet-200 bg-violet-50/40 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <p className="text-xs font-semibold text-violet-950">
                        Actualización Autosuficiente de Componentes y Autoconfiguración
                      </p>
                      <p className="mt-0.5 text-[11px] text-slate-600">
                        Actualiza automáticamente código Git, Python/cryptography, Sidecar, Node/Frontend,
                        systemd, sudoers, migraciones Alembic y manuales KB nuevos, con respaldo previo y
                        rollback automático.
                      </p>
                    </div>
                    {updateInfo && (
                      <span
                        className={`rounded-full px-3 py-1 text-[11px] font-semibold ${
                          updateInfo.update_available
                            ? "bg-amber-100 text-amber-900"
                            : "bg-emerald-100 text-emerald-800"
                        }`}
                      >
                        {updateInfo.update_available
                          ? `${updateInfo.commits_behind} actualización(es) disponible(s)`
                          : `Al día (${updateInfo.current_commit})`}
                      </span>
                    )}
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      disabled={maintRunning}
                      onClick={() => runMaintenance("full_upgrade")}
                      className="gradient-primary flex cursor-pointer items-center gap-1.5 rounded-full px-5 py-2 text-xs font-semibold text-white disabled:opacity-50"
                    >
                      <Rocket className="h-3.5 w-3.5" />
                      {maintRunning ? "Actualizando componentes..." : "Actualización Completa Autosuficiente"}
                    </button>
                    <button
                      type="button"
                      disabled={checkingUpdate || maintRunning}
                      onClick={checkUpdates}
                      className="flex cursor-pointer items-center gap-1.5 rounded-full border border-violet-200 bg-white px-4 py-2 text-xs font-semibold text-violet-800 hover:bg-violet-50 disabled:opacity-50"
                    >
                      <RefreshCw className={`h-3.5 w-3.5 ${checkingUpdate ? "animate-spin" : ""}`} />
                      Verificar actualizaciones
                    </button>
                    <button
                      type="button"
                      disabled={exportingAc}
                      onClick={() => downloadAutoconfig(true)}
                      className="flex cursor-pointer items-center gap-1.5 rounded-full border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                      title="Incluye FQDN, SSL DNS, AD, Correo, SLA y SSO para reinstalar Rocky Linux 10 desde cero"
                    >
                      <Download className="h-3.5 w-3.5 text-violet-600" />
                      Exportar Autoconfiguración (Completa)
                    </button>
                    <button
                      type="button"
                      disabled={exportingAc}
                      onClick={() => downloadAutoconfig(false)}
                      className="flex cursor-pointer items-center gap-1.5 rounded-full border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-50 disabled:opacity-50"
                    >
                      <Download className="h-3.5 w-3.5 text-slate-400" />
                      Exportar Plantilla (Sin Secretos)
                    </button>
                  </div>
                </div>

                <p className="text-xs text-slate-500">
                  Operaciones administrativas individuales en el servidor. Requieren rol
                  Administrador Global.
                </p>
                <div className="flex flex-wrap gap-2">
                  {[
                    { action: "git_status", label: "Estado Git" },
                    { action: "git_pull", label: "Solo git pull" },
                    { action: "db_migrate", label: "Aplicar Migraciones (alembic)" },
                    { action: "db_backup", label: "Respaldar Base de Datos" },
                    { action: "restart_api", label: "Reiniciar Servicio API" },
                    { action: "restart_scheduler", label: "Reiniciar Scheduler" },
                  ].map((b) => (
                    <button
                      key={b.action}
                      type="button"
                      disabled={maintRunning}
                      onClick={() => runMaintenance(b.action)}
                      className="cursor-pointer rounded-full border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                    >
                      {b.label}
                    </button>
                  ))}
                </div>
                {maintOut && (
                  <pre className="max-h-80 overflow-auto rounded-2xl bg-slate-900 p-4 font-mono text-xs text-emerald-300">
                    {maintOut}
                  </pre>
                )}
              </div>
            )}
            {section === "audit" && <ConfigAuditViewer token={token} />}
          </>
        )}
      </section>
    </div>
  );
}
