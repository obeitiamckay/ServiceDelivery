import { useEffect, useState } from "react";
import {
  Activity,
  AlertCircle,
  BookOpen,
  Bug,
  CheckCircle2,
  Database,
  GitPullRequest,
  Inbox,
  Layers,
  LayoutGrid,
  LogOut,
  Settings,
  Shield,
  Sparkles,
  Wand2,
} from "lucide-react";
import { es } from "./i18n/es";
import { AuthGate } from "./components/AuthGate";
import { SetupWizard } from "./components/SetupWizard";
import { TicketBoard } from "./components/TicketBoard";
import { ProblemsBoard } from "./components/ProblemsBoard";
import { ChangesBoard } from "./components/ChangesBoard";
import { KnowledgeBaseBoard } from "./components/KnowledgeBaseBoard";
import { CmdbBoard } from "./components/CmdbBoard";
import { SelfServicePortal } from "./components/SelfServicePortal";
import { ServiceCatalogPortal } from "./components/ServiceCatalogPortal";
import { RoleManager } from "./components/RoleManager";
import { AnalyticsDashboard } from "./components/AnalyticsDashboard";
import { AlertPopups } from "./components/AlertPopups";
import { SettingsConsole } from "./components/SettingsConsole";

interface HealthInfo {
  status: string;
  app: string;
  version: string;
  database: string;
  database_version: string;
}

interface SystemInfo {
  organization_name: string;
  logo_url?: string | null;
  timezone?: string;
  language_mode: string;
  default_language: string;
  max_catalogs: number;
  active_catalog_count: number;
  setup_completed: boolean;
}

interface CatalogSummary {
  id: string;
  slug: string;
  name: string;
  department_code: string;
}

type ActiveView =
  | "dashboard"
  | "portal"
  | "tickets"
  | "problems"
  | "changes"
  | "kb"
  | "cmdb"
  | "catalog"
  | "wizard"
  | "roles"
  | "analytics"
  | "settings";

export function App() {
  const [token, setToken] = useState<string | null>(() => localStorage.getItem("sd_token"));
  const [currentUser, setCurrentUser] = useState<{ upn: string; display_name: string } | null>(
    () => {
      const raw = localStorage.getItem("sd_user");
      return raw ? JSON.parse(raw) : null;
    }
  );
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [systemInfo, setSystemInfo] = useState<SystemInfo | null>(null);
  const [catalogs, setCatalogs] = useState<CatalogSummary[]>([]);
  const [selectedCatalogId, setSelectedCatalogId] = useState<string>("");
  const [activeView, setActiveView] = useState<ActiveView>("dashboard");
  const [wizardPaused, setWizardPaused] = useState(false);
  const [sessionChecked, setSessionChecked] = useState(false);
  const [sessionNotice, setSessionNotice] = useState<string | null>(null);

  const refreshData = () => {
    fetch("/api/v1/system/info")
      .then((r) => (r.ok ? r.json() : null))
      .then((info: SystemInfo | null) => {
        setSystemInfo(info);
        if (info && !info.setup_completed && !wizardPaused) {
          setActiveView("wizard");
        }
      })
      .catch(() => null);

    fetch("/api/v1/catalogs")
      .then((r) => (r.ok ? r.json() : []))
      .then((rows: CatalogSummary[]) => {
        setCatalogs(rows);
        if (rows.length > 0 && !selectedCatalogId) {
          setSelectedCatalogId(rows[0].id);
        }
      })
      .catch(() => null);
  };

  useEffect(() => {
    const handleUnauthorized = () => {
      localStorage.removeItem("sd_token");
      localStorage.removeItem("sd_user");
      setToken(null);
      setCurrentUser(null);
      setSessionChecked(false);
      setSessionNotice("Tu sesión expiró. Inicia sesión nuevamente.");
    };
    window.addEventListener("sd:unauthorized", handleUnauthorized);
    return () => window.removeEventListener("sd:unauthorized", handleUnauthorized);
  }, []);

  useEffect(() => {
    if (!token) {
      setSessionChecked(false);
      return;
    }
    let cancelled = false;
    fetch("/api/v1/auth/me", { headers: { Authorization: `Bearer ${token}` } })
      .then((r) => {
        if (cancelled) return;
        if (r.status === 401) {
          localStorage.removeItem("sd_token");
          localStorage.removeItem("sd_user");
          setToken(null);
          setCurrentUser(null);
          setSessionNotice("Tu sesión expiró. Inicia sesión nuevamente.");
          return;
        }
        setSessionChecked(true);
        fetch("/api/v1/health")
          .then((hr) => (hr.ok ? hr.json() : null))
          .then(setHealth)
          .catch(() => null);
        refreshData();
      })
      .catch(() => {
        if (!cancelled) {
          setSessionChecked(true);
          refreshData();
        }
      });
    return () => {
      cancelled = true;
    };
  }, [token]);

  if (!token) {
    return (
      <AuthGate
        notice={sessionNotice}
        onAuthenticated={(tok, user) => {
          setSessionNotice(null);
          setToken(tok);
          setCurrentUser(user);
        }}
      />
    );
  }

  if (!sessionChecked) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#FAFAFC] text-sm text-slate-500">
        Verificando sesión...
      </div>
    );
  }

  const logout = () => {
    localStorage.removeItem("sd_token");
    localStorage.removeItem("sd_user");
    setToken(null);
    setCurrentUser(null);
    setWizardPaused(false);
  };

  // First-boot commercial onboarding experience
  const forceOnboardingScreen =
    systemInfo !== null && !systemInfo.setup_completed && !wizardPaused;

  if (forceOnboardingScreen) {
    return (
      <div className="min-h-screen bg-[#FAFAFC] px-6 py-8 text-slate-900">
        <div className="mx-auto mb-6 flex max-w-6xl items-center justify-between">
          <div className="flex items-center gap-3">
            {systemInfo.logo_url ? (
              <img
                src={systemInfo.logo_url}
                alt="Logo"
                className="h-9 w-9 rounded-xl border border-slate-200 bg-white object-contain p-1"
              />
            ) : (
              <div className="gradient-primary flex h-9 w-9 items-center justify-center rounded-xl text-sm font-bold text-white">
                SD
              </div>
            )}
            <div>
              <h1 className="text-lg font-bold text-slate-900">
                {systemInfo.organization_name || es.appName}
              </h1>
              <p className="text-xs text-slate-500">
                Configuración inicial guiada · {currentUser?.display_name || currentUser?.upn}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={logout}
            className="flex cursor-pointer items-center gap-1.5 rounded-full border border-slate-200 bg-white px-4 py-1.5 text-xs font-medium text-slate-600 hover:text-red-600"
          >
            <LogOut className="h-3.5 w-3.5" /> Salir
          </button>
        </div>
        <SetupWizard
          token={token}
          onActivated={() => {
            setWizardPaused(false);
            refreshData();
            setActiveView("tickets");
          }}
          onPause={() => {
            setWizardPaused(true);
            setActiveView("dashboard");
          }}
        />
      </div>
    );
  }

  return (
    <div className="flex min-h-screen bg-white text-slate-900">
      <AlertPopups token={token} />

      {/* Sidebar */}
      <aside className="flex w-64 flex-col border-r border-slate-200/80 bg-[#FAFAFC] px-4 py-5">
        <div className="mb-4 flex items-center justify-between rounded-xl border border-slate-200 bg-white px-3 py-2.5 shadow-2xs">
          <div className="flex items-center gap-2.5 overflow-hidden">
            {systemInfo?.logo_url ? (
              <img
                src={systemInfo.logo_url}
                alt="Logo"
                className="h-7 w-7 shrink-0 rounded-lg object-contain"
              />
            ) : (
              <div className="gradient-primary flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-xs font-bold text-white">
                SD
              </div>
            )}
            <div className="min-w-0">
              <p className="truncate text-xs font-semibold text-slate-900">
                {systemInfo?.organization_name ?? es.appName}
              </p>
              <p className="text-[11px] text-slate-500">
                Catálogos: {systemInfo?.active_catalog_count ?? 0}/
                {systemInfo?.max_catalogs ?? 5}
              </p>
            </div>
          </div>
          <Layers className="h-4 w-4 shrink-0 text-slate-400" />
        </div>

        {catalogs.length > 0 && (
          <select
            value={selectedCatalogId}
            onChange={(e) => setSelectedCatalogId(e.target.value)}
            className="mb-4 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700"
          >
            {catalogs.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name} ({c.department_code})
              </option>
            ))}
          </select>
        )}

        <nav className="flex-1 space-y-1 text-sm">
          {[
            { label: es.nav.inbox, icon: Inbox, view: "dashboard" as const },
            { label: "Portal Autoservicio", icon: Sparkles, view: "portal" as const },
            { label: es.nav.tickets, icon: Layers, view: "tickets" as const },
            { label: "Problemas", icon: Bug, view: "problems" as const },
            { label: "Cambios (CAB)", icon: GitPullRequest, view: "changes" as const },
            { label: "Base de Conocimiento", icon: BookOpen, view: "kb" as const },
            { label: "CMDB y Licencias", icon: Database, view: "cmdb" as const },
            { label: "Catálogo de Servicios", icon: LayoutGrid, view: "catalog" as const },
            { label: es.nav.wizard, icon: Wand2, view: "wizard" as const },
            { label: "Roles e Intermedios", icon: Shield, view: "roles" as const },
            { label: es.nav.analytics, icon: Activity, view: "analytics" as const },
          ].map((item) => {
            const Icon = item.icon;
            const isActive = activeView === item.view;
            return (
              <button
                key={item.label}
                type="button"
                onClick={() => setActiveView(item.view)}
                className={`flex w-full cursor-pointer items-center gap-3 rounded-xl px-3 py-2.5 text-left font-medium transition ${
                  isActive
                    ? "bg-white text-slate-900 shadow-2xs ring-1 ring-slate-200/80"
                    : "text-slate-600 hover:bg-white/70 hover:text-slate-900"
                }`}
              >
                <Icon className="h-4 w-4 text-violet-600" />
                {item.label}
              </button>
            );
          })}
        </nav>

        <div className="mt-4 space-y-1 border-t border-slate-200/70 pt-3">
          <button
            type="button"
            onClick={() => setActiveView("settings")}
            className={`flex w-full cursor-pointer items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium ${
              activeView === "settings"
                ? "bg-white text-slate-900 shadow-2xs ring-1 ring-slate-200/80"
                : "text-slate-600 hover:bg-white hover:text-slate-900"
            }`}
          >
            <Settings className="h-4 w-4 text-violet-600" />
            Administración
          </button>
          <button
            type="button"
            onClick={logout}
            className="flex w-full cursor-pointer items-center justify-between rounded-xl px-3 py-2 text-xs text-slate-500 hover:bg-white hover:text-red-600"
          >
            <span className="truncate">{currentUser?.upn ?? "Sesión activa"}</span>
            <LogOut className="h-3.5 w-3.5 shrink-0" />
          </button>
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex-1 px-8 py-6">
        {systemInfo && !systemInfo.setup_completed && activeView !== "wizard" && (
          <div className="mb-6 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900">
            <div className="flex items-center gap-2">
              <AlertCircle className="h-4 w-4 shrink-0 text-amber-600" />
              <span>
                La configuración inicial todavía está en progreso. Puedes reanudar exactamente en el
                paso donde te quedaste.
              </span>
            </div>
            <button
              type="button"
              onClick={() => setActiveView("wizard")}
              className="gradient-primary cursor-pointer rounded-full px-4 py-1.5 text-xs font-semibold text-white"
            >
              Reanudar Asistente
            </button>
          </div>
        )}

        <header className="mb-8 flex items-center justify-between border-b border-slate-100 pb-5">
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-slate-900">
              {systemInfo?.organization_name || es.appName}
            </h1>
            <p className="text-sm text-slate-500">{es.subtitle}</p>
          </div>
          {activeView === "wizard" && (
            <button
              type="button"
              onClick={() => setActiveView("dashboard")}
              className="cursor-pointer rounded-full border border-slate-200 px-5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              Volver al Panel
            </button>
          )}
        </header>

        {activeView === "wizard" && (
          <SetupWizard
            token={token}
            onActivated={() => {
              setWizardPaused(false);
              refreshData();
              setActiveView("tickets");
            }}
            onPause={() => {
              setWizardPaused(true);
              setActiveView("dashboard");
            }}
          />
        )}

        {activeView === "roles" && <RoleManager token={token} />}

        {activeView === "settings" && (
          <SettingsConsole
            catalogId={selectedCatalogId}
            token={token}
            onConfigChanged={refreshData}
          />
        )}

        {activeView === "portal" &&
          (selectedCatalogId ? (
            <SelfServicePortal catalogId={selectedCatalogId} token={token} />
          ) : (
            <div className="rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
              No hay catálogos activos todavía. Ejecuta el Asistente de Configuración para comenzar.
            </div>
          ))}

        {activeView === "tickets" &&
          (selectedCatalogId ? (
            <TicketBoard catalogId={selectedCatalogId} token={token} />
          ) : (
            <div className="rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
              No hay catálogos activos todavía. Ejecuta el Asistente de Configuración para comenzar.
            </div>
          ))}

        {activeView === "problems" &&
          (selectedCatalogId ? (
            <ProblemsBoard catalogId={selectedCatalogId} token={token} />
          ) : (
            <div className="rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
              No hay catálogos activos todavía. Ejecuta el Asistente de Configuración para comenzar.
            </div>
          ))}

        {activeView === "changes" &&
          (selectedCatalogId ? (
            <ChangesBoard catalogId={selectedCatalogId} token={token} />
          ) : (
            <div className="rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
              No hay catálogos activos todavía. Ejecuta el Asistente de Configuración para comenzar.
            </div>
          ))}

        {activeView === "kb" &&
          (selectedCatalogId ? (
            <KnowledgeBaseBoard catalogId={selectedCatalogId} token={token} />
          ) : (
            <div className="rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
              No hay catálogos activos todavía. Ejecuta el Asistente de Configuración para comenzar.
            </div>
          ))}

        {activeView === "cmdb" &&
          (selectedCatalogId ? (
            <CmdbBoard catalogId={selectedCatalogId} token={token} />
          ) : (
            <div className="rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
              No hay catálogos activos todavía. Ejecuta el Asistente de Configuración para comenzar.
            </div>
          ))}

        {activeView === "catalog" &&
          (selectedCatalogId ? (
            <ServiceCatalogPortal catalogId={selectedCatalogId} token={token} />
          ) : (
            <div className="rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
              No hay catálogos activos todavía. Ejecuta el Asistente de Configuración para comenzar.
            </div>
          ))}

        {activeView === "analytics" &&
          (selectedCatalogId ? (
            <AnalyticsDashboard catalogId={selectedCatalogId} token={token} />
          ) : (
            <div className="rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
              No hay catálogos activos todavía. Ejecuta el Asistente de Configuración para comenzar.
            </div>
          ))}

        {activeView === "dashboard" && (
          <section className="grid gap-4 md:grid-cols-3">
            <div className="rounded-2xl border border-slate-200/90 bg-white p-5 shadow-2xs">
              <div className="mb-2 flex items-center justify-between">
                <span className="text-xs font-medium text-slate-500">Motor de Base de Datos</span>
                <CheckCircle2 className="h-4 w-4 text-emerald-500" />
              </div>
              <p className="text-lg font-semibold text-slate-900">
                {health ? "PostgreSQL Activo" : "Conectando..."}
              </p>
              <p className="mt-1 truncate text-xs text-slate-500">
                {health?.database_version ?? "Verificando conexión con backend"}
              </p>
            </div>

            <div className="rounded-2xl border border-slate-200/90 bg-white p-5 shadow-2xs">
              <span className="text-xs font-medium text-slate-500">Idioma y Zona Horaria</span>
              <p className="mt-2 text-lg font-semibold text-slate-900">
                {systemInfo?.language_mode === "bilingual" ? "Español / Inglés" : "Solo Español"}
              </p>
              <p className="mt-1 text-xs text-slate-500">
                {systemInfo?.timezone ?? "America/Panama"} · Configurable en Administración
              </p>
            </div>

            <div className="rounded-2xl border border-slate-200/90 bg-white p-5 shadow-2xs">
              <span className="text-xs font-medium text-slate-500">Capacidad Multi-Catálogo</span>
              <p className="gradient-primary-text mt-2 text-lg font-bold">
                {systemInfo?.active_catalog_count ?? 0} / {systemInfo?.max_catalogs ?? 5} Instancias
              </p>
              <p className="mt-1 text-xs text-slate-500">{es.status.catalogLimit}</p>
            </div>
          </section>
        )}
      </main>
    </div>
  );
}

export default App;
