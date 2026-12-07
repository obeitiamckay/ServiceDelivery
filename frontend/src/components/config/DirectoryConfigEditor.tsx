import { useEffect, useState } from "react";
import { CheckCircle2, Network, RefreshCw, Trash2 } from "lucide-react";
import { apiFetch } from "../../lib/api";

interface AdDomainItem {
  id: string;
  domain_name: string;
  ldap_url: string;
  use_ssl: boolean;
  base_dn: string;
  is_active: boolean;
  last_sync_at: string | null;
}

interface DirectoryConfigEditorProps {
  token: string;
  onChanged?: () => void;
}

export function DirectoryConfigEditor({ token, onChanged }: DirectoryConfigEditorProps) {
  const [domains, setDomains] = useState<AdDomainItem[]>([]);
  const [domainName, setDomainName] = useState("");
  const [pdcIp, setPdcIp] = useState("");
  const [useSsl, setUseSsl] = useState(true);
  const [bindDn, setBindDn] = useState("");
  const [bindPass, setBindPass] = useState("");
  const [testing, setTesting] = useState(false);
  const [discoverInfo, setDiscoverInfo] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadDomains = async () => {
    try {
      const rows = await apiFetch<AdDomainItem[]>("/api/v1/ad/domains", token);
      setDomains(rows);
    } catch {
      // May not have domains yet
    }
  };

  useEffect(() => {
    loadDomains();
  }, [token]);

  const handleDiscoverAndSave = async () => {
    if (!domainName.trim() || !pdcIp.trim()) {
      setError("Ingresa el nombre de dominio (ej. empresa.local) y la IP del controlador.");
      return;
    }
    setTesting(true);
    setError(null);
    setMsg(null);
    setDiscoverInfo(null);
    try {
      const disc = await apiFetch<{
        domain_name: string;
        ldap_url: string;
        base_dn: string;
        connected: boolean;
        error: string | null;
      }>("/api/v1/ad/autodiscover", token, {
        method: "POST",
        body: JSON.stringify({
          domain_name: domainName.trim(),
          pdc_ip: pdcIp.trim(),
          use_ssl: useSsl,
          bind_dn: bindDn.trim() || null,
          bind_password: bindPass || null,
        }),
      });
      setDiscoverInfo(
        disc.connected
          ? `Conectado a ${disc.ldap_url} (Base DN: ${disc.base_dn})`
          : `No se pudo enlazar (${disc.error || "sin respuesta"}), pero se calculó Base DN: ${disc.base_dn}`
      );
      if (disc.connected) {
        await apiFetch("/api/v1/ad/domains", token, {
          method: "POST",
          body: JSON.stringify({
            domain_name: disc.domain_name,
            ldap_url: disc.ldap_url,
            use_ssl: useSsl,
            base_dn: disc.base_dn,
            bind_dn: bindDn.trim() || `administrator@${disc.domain_name}`,
            bind_password: bindPass || "changeme",
          }),
        });
        await loadDomains();
        setMsg(`Dominio '${disc.domain_name}' conectado y guardado.`);
        onChanged?.();
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error probando Active Directory");
    } finally {
      setTesting(false);
    }
  };

  const handleSync = async (id: string) => {
    setError(null);
    try {
      await apiFetch(`/api/v1/ad/domains/${id}/sync`, token, { method: "POST" });
      await loadDomains();
      setMsg("Sincronización ejecutada correctamente.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error al sincronizar dominio");
    }
  };

  const handleDelete = async (id: string) => {
    try {
      await apiFetch(`/api/v1/ad/domains/${id}`, token, { method: "DELETE" });
      await loadDomains();
      setMsg("Dominio eliminado.");
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error eliminando dominio");
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex items-center gap-2">
        <Network className="h-5 w-5 text-violet-600" />
        <h3 className="text-base font-semibold text-slate-900">
          Integración con Active Directory / LDAP (Opcional)
        </h3>
      </div>
      <p className="text-xs text-slate-500">
        Permite autenticar usuarios con su UPN corporativo y sincronizar departamentos, ubicaciones,
        jefes directos (para aprobaciones), equipos y salas. Puedes omitir este paso y operar en modo
        local.
      </p>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-xs text-red-700">
          {error}
        </div>
      )}
      {discoverInfo && (
        <div className="rounded-xl border border-violet-200 bg-violet-50 px-4 py-2.5 text-xs text-violet-900">
          {discoverInfo}
        </div>
      )}
      {msg && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-800">
          <CheckCircle2 className="h-4 w-4" /> {msg}
        </div>
      )}

      <div className="rounded-2xl border border-slate-200 p-4">
        <div className="grid gap-3 md:grid-cols-2">
          <input
            value={domainName}
            onChange={(e) => setDomainName(e.target.value)}
            placeholder="Dominio AD (ej. corp.miempresa.com)"
            className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
          />
          <input
            value={pdcIp}
            onChange={(e) => setPdcIp(e.target.value)}
            placeholder="IP o hostname del DC (ej. 10.0.1.10)"
            className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
          />
          <input
            value={bindDn}
            onChange={(e) => setBindDn(e.target.value)}
            placeholder="Cuenta Bind / UPN (ej. svc_ldap@corp.miempresa.com)"
            className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
          />
          <input
            type="password"
            value={bindPass}
            onChange={(e) => setBindPass(e.target.value)}
            placeholder="Contraseña de enlace LDAP"
            className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
          />
        </div>
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
          <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-600">
            <input
              type="checkbox"
              checked={useSsl}
              onChange={(e) => setUseSsl(e.target.checked)}
            />
            Usar LDAPS (puerto 636)
          </label>
          <button
            type="button"
            disabled={testing}
            onClick={handleDiscoverAndSave}
            className="gradient-primary cursor-pointer rounded-full px-5 py-2 text-xs font-semibold text-white disabled:opacity-50"
          >
            {testing ? "Probando conexión..." : "Auto-descubrir y conectar AD"}
          </button>
        </div>
      </div>

      {domains.length > 0 && (
        <div className="space-y-2">
          <p className="text-xs font-semibold text-slate-700">Dominios configurados</p>
          {domains.map((d) => (
            <div
              key={d.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs"
            >
              <div>
                <p className="font-semibold text-slate-900">{d.domain_name}</p>
                <p className="text-[11px] text-slate-500">
                  {d.ldap_url} · Base DN: {d.base_dn}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => handleSync(d.id)}
                  className="flex cursor-pointer items-center gap-1 rounded-full border border-slate-200 px-3 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                >
                  <RefreshCw className="h-3 w-3" /> Sincronizar
                </button>
                <button
                  type="button"
                  onClick={() => handleDelete(d.id)}
                  className="cursor-pointer rounded p-1 text-slate-400 hover:text-red-600"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
