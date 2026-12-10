import { useEffect, useState } from "react";
import { Lock, ShieldCheck } from "lucide-react";

interface SsoInfo {
  enabled: boolean;
  provider: string;
  auto_redirect: boolean;
  allow_local_fallback: boolean;
  end_user_landing?: "catalog" | "portal";
  button_label: string;
}

interface AuthGateProps {
  onAuthenticated: (
    token: string,
    user: { upn: string; display_name: string },
    landingView?: "dashboard" | "catalog" | "portal"
  ) => void;
  notice?: string | null;
}

export function AuthGate({ onAuthenticated, notice }: AuthGateProps) {
  const [hasUsers, setHasUsers] = useState<boolean | null>(null);
  const [sso, setSso] = useState<SsoInfo | null>(null);
  const [ssoBusy, setSsoBusy] = useState(false);
  const [showLocalForm, setShowLocalForm] = useState(false);
  const [upn, setUpn] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const ssoCode = params.get("sso_code");
    const ssoError = params.get("sso_error");
    const forceLocal = params.get("local") === "1";

    if (ssoError) {
      setError(ssoError);
      setShowLocalForm(true);
      window.history.replaceState({}, "", window.location.pathname);
    }

    if (ssoCode) {
      setSsoBusy(true);
      window.history.replaceState({}, "", window.location.pathname);
      fetch("/api/v1/auth/sso/exchange", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: ssoCode }),
      })
        .then(async (res) => {
          if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            throw new Error(err.detail || "No se pudo completar el inicio de sesión SSO");
          }
          return res.json();
        })
        .then((data) => {
          sessionStorage.removeItem("sd_manual_logout");
          localStorage.setItem("sd_token", data.access_token);
          localStorage.setItem("sd_user", JSON.stringify(data.user));
          onAuthenticated(data.access_token, data.user, data.landing_view);
        })
        .catch((e) => {
          setError(e instanceof Error ? e.message : "Error completando SSO");
          setSsoBusy(false);
          setShowLocalForm(true);
        });
      return;
    }

    fetch("/api/v1/auth/status")
      .then((r) => (r.ok ? r.json() : { has_users: true, sso: null }))
      .then((d) => {
        const usersExist = Boolean(d.has_users);
        const ssoCfg: SsoInfo | null = d.sso || null;
        setHasUsers(usersExist);
        setSso(ssoCfg);

        const manualLogout = sessionStorage.getItem("sd_manual_logout") === "1";
        if (
          usersExist &&
          ssoCfg?.enabled &&
          ssoCfg?.auto_redirect &&
          !ssoError &&
          !forceLocal &&
          !manualLogout
        ) {
          setSsoBusy(true);
          window.location.href = "/api/v1/auth/sso/entra/login";
          return;
        }
        if (forceLocal || !ssoCfg?.enabled || !ssoCfg?.auto_redirect || manualLogout) {
          setShowLocalForm(true);
        }
      })
      .catch(() => {
        setHasUsers(true);
        setShowLocalForm(true);
      });
  }, []);

  const handleSsoRedirect = () => {
    sessionStorage.removeItem("sd_manual_logout");
    setSsoBusy(true);
    window.location.href = "/api/v1/auth/sso/entra/login";
  };

  const submit = async () => {
    setError(null);
    setLoading(true);
    try {
      const url = hasUsers ? "/api/v1/auth/login" : "/api/v1/auth/bootstrap-admin";
      const body = hasUsers
        ? { upn: upn.trim(), password }
        : { upn: upn.trim(), display_name: displayName.trim() || "Administrador Global", password };

      const res = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || "No se pudo autenticar");
      }
      const data = await res.json();
      sessionStorage.removeItem("sd_manual_logout");
      localStorage.setItem("sd_token", data.access_token);
      localStorage.setItem("sd_user", JSON.stringify(data.user));
      const landing = data.user?.is_staff
        ? "dashboard"
        : (sso?.end_user_landing || "catalog");
      onAuthenticated(data.access_token, data.user, landing);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error de autenticación");
    } finally {
      setLoading(false);
    }
  };

  if (ssoBusy) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-3 bg-[#FAFAFC] px-4 text-center">
        <div className="gradient-primary flex h-12 w-12 items-center justify-center rounded-2xl text-white shadow-sm">
          <ShieldCheck className="h-6 w-6" />
        </div>
        <p className="text-sm font-semibold text-slate-800">
          Conectando con tu cuenta corporativa Microsoft 365...
        </p>
        <p className="text-xs text-slate-500">
          Validando acceso automático para entrar al catálogo sin contraseña.
        </p>
        <button
          type="button"
          onClick={() => {
            setSsoBusy(false);
            setShowLocalForm(true);
          }}
          className="mt-2 cursor-pointer text-xs font-medium text-violet-700 underline"
        >
          Usar inicio de sesión con usuario y contraseña
        </button>
      </div>
    );
  }

  if (hasUsers === null) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-white text-sm text-slate-500">
        Cargando ServiceDelivery...
      </div>
    );
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-[#FAFAFC] px-4">
      <div className="w-full max-w-md rounded-3xl border border-slate-200 bg-white p-8 shadow-sm">
        <div className="mb-6 flex items-center gap-3">
          <div className="gradient-primary flex h-10 w-10 items-center justify-center rounded-2xl text-white">
            <Lock className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-lg font-semibold text-slate-900">
              {hasUsers ? "Iniciar Sesión" : "Crear Administrador Inicial"}
            </h1>
            <p className="text-xs text-slate-500">
              {hasUsers
                ? "Ingresa con tu usuario corporativo (usuario@empresa.com)"
                : "Configura la cuenta principal para iniciar el Asistente"}
            </p>
          </div>
        </div>

        {notice && !error && (
          <div className="mb-4 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-800">
            {notice}
          </div>
        )}

        {error && (
          <div className="mb-4 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-700">
            {error}
          </div>
        )}

        {hasUsers && sso?.enabled && (
          <div className="mb-4 space-y-3">
            <button
              type="button"
              onClick={handleSsoRedirect}
              className="flex w-full cursor-pointer items-center justify-center gap-2 rounded-full bg-slate-900 py-3 text-sm font-semibold text-white transition hover:bg-slate-800"
            >
              <ShieldCheck className="h-4 w-4 text-violet-300" />
              {sso.button_label || "Entrar con Microsoft 365 (SSO)"}
            </button>
            {(showLocalForm || sso.allow_local_fallback) && (
              <div className="relative flex items-center py-1">
                <div className="flex-grow border-t border-slate-200" />
                <span className="mx-3 flex-shrink text-[11px] text-slate-400">
                  o con usuario y contraseña
                </span>
                <div className="flex-grow border-t border-slate-200" />
              </div>
            )}
          </div>
        )}

        {(!hasUsers || !sso?.enabled || showLocalForm || sso?.allow_local_fallback) && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              submit();
            }}
            className="space-y-3"
          >
            {!hasUsers && (
              <input
                type="text"
                placeholder="Nombre completo (ej. Administrador TI)"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                className="w-full rounded-xl border border-slate-200 px-4 py-2.5 text-sm"
              />
            )}
            <input
              type="email"
              placeholder="usuario@empresa.com"
              value={upn}
              onChange={(e) => setUpn(e.target.value)}
              className="w-full rounded-xl border border-slate-200 px-4 py-2.5 text-sm"
            />
            <input
              type="password"
              placeholder={hasUsers ? "Contraseña" : "Contraseña (mínimo 8 caracteres)"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full rounded-xl border border-slate-200 px-4 py-2.5 text-sm"
            />
            <button
              type="submit"
              disabled={loading}
              className="gradient-primary mt-2 w-full cursor-pointer rounded-full py-3 text-sm font-semibold text-white"
            >
              {loading
                ? "Validando..."
                : hasUsers
                  ? "Entrar a ServiceDelivery"
                  : "Crear Admin y Continuar"}
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
