import { useEffect, useState } from "react";
import { Lock } from "lucide-react";

interface AuthGateProps {
  onAuthenticated: (token: string, user: { upn: string; display_name: string }) => void;
  notice?: string | null;
}

export function AuthGate({ onAuthenticated, notice }: AuthGateProps) {
  const [hasUsers, setHasUsers] = useState<boolean | null>(null);
  const [upn, setUpn] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    fetch("/api/v1/auth/status")
      .then((r) => (r.ok ? r.json() : { has_users: true }))
      .then((d) => setHasUsers(Boolean(d.has_users)))
      .catch(() => setHasUsers(true));
  }, []);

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
      localStorage.setItem("sd_token", data.access_token);
      localStorage.setItem("sd_user", JSON.stringify(data.user));
      onAuthenticated(data.access_token, data.user);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error de autenticación");
    } finally {
      setLoading(false);
    }
  };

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
      </div>
    </div>
  );
}
