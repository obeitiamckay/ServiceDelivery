import { useEffect, useState } from "react";
import {
  Activity,
  AlertCircle,
  BookOpen,
  Bug,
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
import { OperationalInbox } from "./components/OperationalInbox";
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

export interface HealthInfo {
  status: string;
  app: string;
  version: string;
  database: string;
  database_version: string;
}

export interface AttachmentPolicy {
  max_file_mb?: number;
  max_files_per_request?: number;
  allowed_extensions?: string[];
  blocked_extensions?: string[];
}

export interface SystemInfo {
  organization_name: string;
  logo_url?: string | null;
  timezone?: string;
  language_mode: string;
  default_language: string;
  max_catalogs: number;
  active_catalog_count: number;
  setup_completed: boolean;
  show_sla_to_end_user?: boolean;
  attachment_policy?: AttachmentPolicy;
}

export interface CurrentUserProfile {
  id?: string;
  upn: string;
  email?: string;
  display_name: string;
  department?: string | null;
  location?: string | null;
  ip_phone?: string | null;
  roles?: string[];
  is_admin?: boolean;
  is_staff?: boolean;
  permissions?: string[];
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
  const [currentUser, setCurrentUser] = useState<CurrentUserProfile | null>(() => {
    const raw = localStorage.getItem("sd_user");
    return raw ? JSON.parse(raw) : null;
  });
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [systemInfo, setSystemInfo] = useState<SystemInfo | null>(null);
  const [catalogs, setCatalogs] = useState<CatalogSummary[]>([]);
  const [selectedCatalogId, setSelectedCatalogId] = useState<string>("");
  const [activeView, setActiveView] = useState<ActiveView>("dashboard");
  const [focusTicketId, setFocusTicketId] = useState<string | null>(null);
  const [wizardPaused, setWizardPaused] = useState(false);
  const [sessionChecked, setSessionChecked] = useState(false);
  const [sessionNotice, setSessionNotice] = useState<string | null>(null);

  const isStaff = Boolean(currentUser?.is_staff);
  const isAdmin = Boolean(currentUser?.is_admin);
  const canManageCatalog =
    isAdmin || Boolean(currentUser?.permissions?.includes("catalog.manage_params"));

  const refreshData = (staffFlag?: boolean) => {
    fetch("/api/v1/system/info")
      .then((r) => (r.ok ? r.json() : null))
      .then((info: SystemInfo | null) => {
        setSystemInfo(info);
        const allowWizard = staffFlag ?? Boolean(currentUser?.is_staff);
        if (info && !info.setup_completed && !wizardPaused && allowWizard) {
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
      .then(async (r) => {
        if (cancelled) return;
        if (r.status === 401) {
          localStorage.removeItem("sd_token");
          localStorage.removeItem("sd_user");
          setToken(null);
          setCurrentUser(null);
          setSessionNotice("Tu sesión expiró. Inicia sesión nuevamente.");
          return;
        }
        const me: CurrentUserProfile | null = r.ok ? await r.json() : null;
        if (me) {
          setCurrentUser(me);
          localStorage.setItem("sd_user", JSON.stringify(me));
          if (!me.is_staff) {
            setActiveView((prev) => (prev === "catalog" || prev === "portal" ? prev : "catalog"));
          }
        }
        setSessionChecked(true);
        fetch("/api/v1/health")
          .then((hr) => (hr.ok ? hr.json() : null))
          .then(setHealth)
          .catch(() => null);
        refreshData(Boolean(me?.is_staff));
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
        onAuthenticated={(tok, user, landingView) => {
          setSessionNotice(null);
          if (landingView) {
            setActiveView(landingView);
          }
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
    sessionStorage.setItem("sd_manual_logout", "1");
    localStorage.removeItem("sd_token");
    localStorage.removeItem("sd_user");
    setToken(null);
    setCurrentUser(null);
    setWizardPaused(false);
    setFocusTicketId(null);
  };

  // First-boot commercial onboarding experience (only for staff/admin)
  const forceOnboardingScreen =
    isStaff && systemInfo !== null && !systemInfo.setup_completed && !wizardPaused;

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
            refreshData(true);
            setActiveView("dashboard");
          }}
          onPause={() => {
            setWizardPaused(true);
            setActiveView("dashboard");
          }}
        />
      </div>
    );
  }

  const navItems: Array<{ label: string; icon: typeof Inbox; view: ActiveView }> = isStaff
    ? [
        { label: es.nav.inbox, icon: Inbox, view: "dashboard" },
        { label: "Portal Autoservicio", icon: Sparkles, view: "portal" },
        { label: es.nav.tickets, icon: Layers, view: "tickets" },
        { label: "Problemas", icon: Bug, view: "problems" },
        { label: "Cambios (CAB)", icon: GitPullRequest, view: "changes" },
        { label: "Base de Conocimiento", icon: BookOpen, view: "kb" },
        { label: "CMDB y Licencias", icon: Database, view: "cmdb" },
        { label: "Catálogo de Servicios", icon: LayoutGrid, view: "catalog" },
        ...(isAdmin ? [{ label: es.nav.wizard, icon: Wand2, view: "wizard" as const }] : []),
        ...(isAdmin ? [{ label: "Roles e Intermedios", icon: Shield, view: "roles" as const }] : []),
        { label: es.nav.analytics, icon: Activity, view: "analytics" },
      ]
    : [
        { label: "Portal Autoservicio", icon: Sparkles, view: "portal" },
        { label: "Catálogo de Servicios", icon: LayoutGrid, view: "catalog" },
        { label: "Base de Conocimiento", icon: BookOpen, view: "kb" },
      ];

  return (
    <div className="flex min-h-screen bg-white text-slate-900">
      <AlertPopups token={token} />

      {/* Sidebar */}
      <aside className="flex w-60 shrink-0 flex-col border-r border-slate-200/80 bg-[#FAFAFC] px-3.5 py-5">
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
                {isStaff
                  ? `Catálogos: ${systemInfo?.active_catalog_count ?? 0}/${systemInfo?.max_catalogs ?? 5}`
                  : "Portal de Usuario"}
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
          {navItems.map((item) => {
            const Icon = item.icon;
            const isActive = activeView === item.view;
            return (
              <button
                key={item.label}
                type="button"
                onClick={() => setActiveView(item.view)}
                className={`flex w-full cursor-pointer items-center gap-3 rounded-xl px-3 py-2 text-left text-[13px] font-medium transition ${
                  isActive
                    ? "bg-white text-slate-900 shadow-2xs ring-1 ring-slate-200/80"
                    : "text-slate-600 hover:bg-white/70 hover:text-slate-900"
                }`}
              >
                <Icon className="h-4 w-4 shrink-0 text-violet-600" />
                <span className="truncate">{item.label}</span>
              </button>
            );
          })}
        </nav>

        <div className="mt-4 space-y-1 border-t border-slate-200/70 pt-3">
          {isStaff && (
            <button
              type="button"
              onClick={() => setActiveView("settings")}
              className={`flex w-full cursor-pointer items-center gap-3 rounded-xl px-3 py-2 text-[13px] font-medium ${
                activeView === "settings"
                  ? "bg-white text-slate-900 shadow-2xs ring-1 ring-slate-200/80"
                  : "text-slate-600 hover:bg-white hover:text-slate-900"
              }`}
            >
              <Settings className="h-4 w-4 text-violet-600" />
              Administración
            </button>
          )}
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
      <main className="min-w-0 flex-1 px-6 py-5">
        {isStaff && systemInfo && !systemInfo.setup_completed && activeView !== "wizard" && (
          <div className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900">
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

        <header className="mb-6 flex items-center justify-between border-b border-slate-100 pb-4">
          <div>
            <h1 className="text-lg font-semibold tracking-tight text-slate-900">
              {systemInfo?.organization_name || es.appName}
            </h1>
            <p className="text-xs text-slate-500">
              {es.subtitle} · {currentUser?.display_name || currentUser?.upn}
            </p>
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

        {activeView === "wizard" && isStaff && (
          <SetupWizard
            token={token}
            onActivated={() => {
              setWizardPaused(false);
              refreshData(true);
              setActiveView("dashboard");
            }}
            onPause={() => {
              setWizardPaused(true);
              setActiveView("dashboard");
            }}
          />
        )}

        {activeView === "roles" && isAdmin && <RoleManager token={token} />}

        {activeView === "settings" && isStaff && (
          <SettingsConsole
            catalogId={selectedCatalogId}
            token={token}
            isAdmin={isAdmin}
            health={health}
            systemInfo={systemInfo}
            onConfigChanged={() => refreshData(true)}
          />
        )}

        {activeView === "portal" &&
          (selectedCatalogId ? (
            <SelfServicePortal
              catalogId={selectedCatalogId}
              token={token}
              currentUser={currentUser}
              showSlaToEndUser={Boolean(systemInfo?.show_sla_to_end_user)}
              attachmentPolicy={systemInfo?.attachment_policy}
            />
          ) : (
            <div className="rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
              No hay catálogos activos todavía.
            </div>
          ))}

        {activeView === "tickets" &&
          isStaff &&
          (selectedCatalogId ? (
            <TicketBoard
              catalogId={selectedCatalogId}
              token={token}
              initialTicketId={focusTicketId}
              onTicketFocused={() => setFocusTicketId(null)}
            />
          ) : (
            <div className="rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
              No hay catálogos activos todavía. Ejecuta el Asistente de Configuración para comenzar.
            </div>
          ))}

        {activeView === "problems" &&
          isStaff &&
          (selectedCatalogId ? (
            <ProblemsBoard catalogId={selectedCatalogId} token={token} />
          ) : (
            <div className="rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
              No hay catálogos activos todavía.
            </div>
          ))}

        {activeView === "changes" &&
          isStaff &&
          (selectedCatalogId ? (
            <ChangesBoard catalogId={selectedCatalogId} token={token} />
          ) : (
            <div className="rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
              No hay catálogos activos todavía.
            </div>
          ))}

        {activeView === "kb" &&
          (selectedCatalogId ? (
            <KnowledgeBaseBoard catalogId={selectedCatalogId} token={token} />
          ) : (
            <div className="rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
              No hay catálogos activos todavía.
            </div>
          ))}

        {activeView === "cmdb" &&
          isStaff &&
          (selectedCatalogId ? (
            <CmdbBoard catalogId={selectedCatalogId} token={token} />
          ) : (
            <div className="rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
              No hay catálogos activos todavía.
            </div>
          ))}

        {activeView === "catalog" &&
          (selectedCatalogId ? (
            <ServiceCatalogPortal
              catalogId={selectedCatalogId}
              token={token}
              currentUser={currentUser}
              canManage={canManageCatalog}
              showSlaBadge={isStaff && Boolean(systemInfo?.show_sla_to_end_user || isAdmin)}
              attachmentPolicy={systemInfo?.attachment_policy}
            />
          ) : (
            <div className="rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
              No hay catálogos activos todavía.
            </div>
          ))}

        {activeView === "analytics" &&
          isStaff &&
          (selectedCatalogId ? (
            <AnalyticsDashboard catalogId={selectedCatalogId} token={token} />
          ) : (
            <div className="rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
              No hay catálogos activos todavía.
            </div>
          ))}

        {activeView === "dashboard" &&
          isStaff &&
          (selectedCatalogId ? (
            <OperationalInbox
              catalogId={selectedCatalogId}
              token={token}
              onOpenTicket={(tid) => {
                setFocusTicketId(tid);
                setActiveView("tickets");
              }}
              onGoToTickets={() => setActiveView("tickets")}
            />
          ) : (
            <div className="rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">
              No hay catálogos activos todavía. Ejecuta el Asistente de Configuración para comenzar.
            </div>
          ))}
      </main>
    </div>
  );
}

export default App;
