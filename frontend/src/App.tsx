import { useEffect, useState } from "react";
import {
  Activity,
  CheckCircle2,
  Clock,
  Inbox,
  Layers,
  Network,
  Settings,
  Ticket,
  Wand2,
} from "lucide-react";
import { es } from "./i18n/es";
import { SetupWizard } from "./components/SetupWizard";

interface HealthInfo {
  status: string;
  app: string;
  version: string;
  database: string;
  database_version: string;
}

interface SystemInfo {
  organization_name: string;
  language_mode: string;
  default_language: string;
  max_catalogs: number;
  active_catalog_count: number;
  setup_completed: boolean;
}

export function App() {
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [systemInfo, setSystemInfo] = useState<SystemInfo | null>(null);
  const [activeView, setActiveView] = useState<"dashboard" | "wizard">("dashboard");

  const refreshSystemInfo = () => {
    fetch("/api/v1/system/info")
      .then((r) => (r.ok ? r.json() : null))
      .then(setSystemInfo)
      .catch(() => null);
  };

  useEffect(() => {
    fetch("/api/v1/health")
      .then((r) => (r.ok ? r.json() : null))
      .then(setHealth)
      .catch(() => null);

    refreshSystemInfo();
  }, []);

  return (
    <div className="flex min-h-screen bg-white text-slate-900">
      {/* Sidebar */}
      <aside className="flex w-64 flex-col border-r border-slate-200/80 bg-[#FAFAFC] px-4 py-5">
        <div className="mb-6 flex items-center justify-between rounded-xl border border-slate-200 bg-white px-3 py-2.5 shadow-2xs">
          <div className="flex items-center gap-2.5">
            <div className="gradient-primary flex h-7 w-7 items-center justify-center rounded-lg text-xs font-bold text-white">
              SD
            </div>
            <div>
              <p className="text-xs font-semibold text-slate-900">
                {systemInfo?.organization_name ?? es.appName}
              </p>
              <p className="text-[11px] text-slate-500">
                Catálogos: {systemInfo?.active_catalog_count ?? 0}/
                {systemInfo?.max_catalogs ?? 5}
              </p>
            </div>
          </div>
          <Layers className="h-4 w-4 text-slate-400" />
        </div>

        <nav className="flex-1 space-y-1 text-sm">
          {[
            { label: es.nav.inbox, icon: Inbox, view: "dashboard" as const },
            { label: es.nav.tickets, icon: Ticket, view: "dashboard" as const },
            { label: es.nav.wizard, icon: Wand2, view: "wizard" as const },
            { label: es.nav.slaShifts, icon: Clock, view: "dashboard" as const },
            { label: es.nav.activeDirectory, icon: Network, view: "dashboard" as const },
            { label: es.nav.analytics, icon: Activity, view: "dashboard" as const },
          ].map((item) => {
            const Icon = item.icon;
            const isActive =
              (item.view === "wizard" && activeView === "wizard") ||
              (item.label === es.nav.inbox && activeView === "dashboard");
            return (
              <button
                key={item.label}
                type="button"
                onClick={() => setActiveView(item.view)}
                className={`flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left font-medium transition ${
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

        <button
          type="button"
          onClick={() => setActiveView("wizard")}
          className="mt-4 flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium text-slate-600 hover:bg-white hover:text-slate-900"
        >
          <Settings className="h-4 w-4 text-slate-400" />
          {es.nav.settings}
        </button>
      </aside>

      {/* Main Content */}
      <main className="flex-1 px-8 py-6">
        <header className="mb-8 flex items-center justify-between border-b border-slate-100 pb-5">
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-slate-900">
              {es.appName}
            </h1>
            <p className="text-sm text-slate-500">{es.subtitle}</p>
          </div>
          <button
            type="button"
            onClick={() => setActiveView(activeView === "wizard" ? "dashboard" : "wizard")}
            className="gradient-primary cursor-pointer rounded-full px-6 py-3 text-sm font-semibold text-white shadow-sm transition hover:opacity-95"
          >
            {activeView === "wizard" ? "Volver al Panel" : es.actions.launchWizard}
          </button>
        </header>

        {activeView === "wizard" ? (
          <SetupWizard
            onActivated={() => {
              refreshSystemInfo();
              setActiveView("dashboard");
            }}
          />
        ) : (
          <section className="grid gap-4 md:grid-cols-3">
            <div className="rounded-2xl border border-slate-200/90 bg-white p-5 shadow-2xs">
              <div className="mb-2 flex items-center justify-between">
                <span className="text-xs font-medium text-slate-500">Motor de Base de Datos</span>
                <CheckCircle2 className="h-4 w-4 text-emerald-500" />
              </div>
              <p className="text-lg font-semibold text-slate-900">
                {health ? "PostgreSQL 17 Activo" : "Conectando..."}
              </p>
              <p className="mt-1 truncate text-xs text-slate-500">
                {health?.database_version ?? "Verificando conexión con backend"}
              </p>
            </div>

            <div className="rounded-2xl border border-slate-200/90 bg-white p-5 shadow-2xs">
              <span className="text-xs font-medium text-slate-500">Idioma de Plataforma</span>
              <p className="mt-2 text-lg font-semibold text-slate-900">
                {systemInfo?.language_mode === "bilingual" ? "Español / Inglés" : "Solo Español"}
              </p>
              <p className="mt-1 text-xs text-slate-500">Parametrizable desde el Asistente</p>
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
