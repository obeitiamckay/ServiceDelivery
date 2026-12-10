import { useEffect, useState } from "react";
import { CheckCircle2, Network, Plus, RefreshCw, Search, Shield, Trash2 } from "lucide-react";
import { apiFetch } from "../../lib/api";

interface AdDomainItem {
  id: string;
  domain_name: string;
  ldap_url: string;
  use_ssl: boolean;
  base_dn: string;
  allowed_access_group_dn?: string | null;
  allowed_access_group_name?: string | null;
  is_active: boolean;
  last_sync_at: string | null;
}

interface AdSecurityGroup {
  dn: string;
  cn: string;
  description: string | null;
}

interface GroupRoleMapping {
  id: string;
  ad_domain_id: string;
  domain_name: string;
  group_dn: string;
  group_name: string;
  role_id: string;
  role_code: string;
  role_name: string;
  catalog_id: string | null;
}

interface RoleOption {
  id: string;
  code: string;
  name: string;
}

interface DirectoryConfigEditorProps {
  token: string;
  onChanged?: () => void;
}

export function DirectoryConfigEditor({ token, onChanged }: DirectoryConfigEditorProps) {
  const [domains, setDomains] = useState<AdDomainItem[]>([]);
  const [roles, setRoles] = useState<RoleOption[]>([]);
  const [mappings, setMappings] = useState<GroupRoleMapping[]>([]);

  const [domainName, setDomainName] = useState("");
  const [pdcIp, setPdcIp] = useState("");
  const [useSsl, setUseSsl] = useState(true);
  const [bindDn, setBindDn] = useState("");
  const [bindPass, setBindPass] = useState("");
  const [testing, setTesting] = useState(false);
  const [discoverInfo, setDiscoverInfo] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // AD Security Group -> Role mapping state (read-only AD search)
  const [mapDomainId, setMapDomainId] = useState("");
  const [groupQuery, setGroupQuery] = useState("");
  const [searchingGroups, setSearchingGroups] = useState(false);
  const [foundGroups, setFoundGroups] = useState<AdSecurityGroup[]>([]);
  const [selectedGroup, setSelectedGroup] = useState<AdSecurityGroup | null>(null);
  const [selectedRoleId, setSelectedRoleId] = useState("");

  const loadAll = async () => {
    try {
      const [domRows, roleRows, mapRows] = await Promise.all([
        apiFetch<AdDomainItem[]>("/api/v1/ad/domains", token).catch(() => []),
        apiFetch<RoleOption[]>("/api/v1/rbac/roles", token).catch(() => []),
        apiFetch<GroupRoleMapping[]>("/api/v1/ad/group-mappings", token).catch(() => []),
      ]);
      setDomains(domRows);
      setRoles(roleRows);
      setMappings(mapRows);
      if (domRows.length > 0 && !mapDomainId) setMapDomainId(domRows[0].id);
      if (roleRows.length > 0 && !selectedRoleId) {
        const tech = roleRows.find((r) => r.code === "technician") || roleRows[0];
        setSelectedRoleId(tech.id);
      }
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    loadAll();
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
        setBindPass("");
        await loadAll();
        setMsg(`Dominio '${disc.domain_name}' conectado y guardado (solo lectura).`);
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
    setMsg(null);
    try {
      const res = await apiFetch<{ users_synced?: number; roles_assigned?: number }>(
        `/api/v1/ad/domains/${id}/sync`,
        token,
        { method: "POST" }
      );
      await loadAll();
      setMsg(
        `Sincronización solo lectura completada (${res.users_synced ?? 0} usuarios, ${res.roles_assigned ?? 0} roles desde grupos AD).`
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error al sincronizar dominio");
    }
  };

  const handleDelete = async (id: string) => {
    try {
      await apiFetch(`/api/v1/ad/domains/${id}`, token, { method: "DELETE" });
      await loadAll();
      setMsg("Dominio eliminado.");
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error eliminando dominio");
    }
  };

  const searchAdGroups = async () => {
    if (!mapDomainId) return;
    setSearchingGroups(true);
    setError(null);
    try {
      const rows = await apiFetch<AdSecurityGroup[]>(
        `/api/v1/ad/domains/${mapDomainId}/groups?q=${encodeURIComponent(groupQuery.trim())}&limit=30`,
        token
      );
      setFoundGroups(rows);
      if (rows.length === 0) setMsg("No se encontraron grupos de seguridad AD con ese filtro.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error consultando grupos de seguridad AD");
    } finally {
      setSearchingGroups(false);
    }
  };

  const handleAddMapping = async () => {
    if (!mapDomainId || !selectedGroup || !selectedRoleId) return;
    setError(null);
    setMsg(null);
    try {
      await apiFetch("/api/v1/ad/group-mappings", token, {
        method: "POST",
        body: JSON.stringify({
          ad_domain_id: mapDomainId,
          group_dn: selectedGroup.dn,
          group_name: selectedGroup.cn,
          role_id: selectedRoleId,
          catalog_id: null,
        }),
      });
      setSelectedGroup(null);
      await loadAll();
      setMsg(`Grupo AD '${selectedGroup.cn}' mapeado al rol ITSM correctamente.`);
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error guardando mapeo de grupo AD");
    }
  };

  const handleDeleteMapping = async (mappingId: string) => {
    try {
      await apiFetch(`/api/v1/ad/group-mappings/${mappingId}`, token, { method: "DELETE" });
      await loadAll();
      setMsg("Mapeo de grupo AD eliminado.");
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error eliminando mapeo");
    }
  };

  const handleSetAccessGroup = async (domainId: string, grp: AdSecurityGroup | null) => {
    setError(null);
    setMsg(null);
    try {
      await apiFetch(`/api/v1/ad/domains/${domainId}/access-group`, token, {
        method: "PATCH",
        body: JSON.stringify({
          allowed_access_group_dn: grp ? grp.dn : null,
          allowed_access_group_name: grp ? grp.cn : null,
        }),
      });
      await loadAll();
      setMsg(
        grp
          ? `Grupo '${grp.cn}' configurado como requisito para acceder al Catálogo y crear tickets. Ejecuta "Sincronizar" para actualizar permisos.`
          : "Restricción de grupo de acceso al Portal eliminada."
      );
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error configurando grupo de acceso al Portal");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2">
        <Network className="h-5 w-5 text-violet-600" />
        <h3 className="text-base font-semibold text-slate-900">
          Integración con Active Directory / LDAP (Solo Lectura)
        </h3>
      </div>
      <p className="text-xs text-slate-500">
        Conexión estrictamente de <strong>solo lectura</strong> para autenticar por UPN, sincronizar
        departamento, correo, teléfono IP, manager, oficina, equipos/IP y asignar automáticamente
        roles ITSM mediante <strong>Grupos de Seguridad de AD</strong>.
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

      {/* Register AD domain */}
      <div className="rounded-2xl border border-slate-200 p-4">
        <div className="grid gap-3 md:grid-cols-2">
          <input
            value={domainName}
            onChange={(e) => setDomainName(e.target.value)}
            placeholder="Dominio AD (ej. mayszl.mayszl.com)"
            className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
          />
          <input
            value={pdcIp}
            onChange={(e) => setPdcIp(e.target.value)}
            placeholder="IP o hostname del DC (ej. 10.10.105.141)"
            className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
          />
          <input
            value={bindDn}
            onChange={(e) => setBindDn(e.target.value)}
            placeholder="Cuenta Bind solo lectura / UPN"
            className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
          />
          <input
            type="password"
            value={bindPass}
            onChange={(e) => setBindPass(e.target.value)}
            placeholder="Contraseña de enlace LDAP (nunca se muestra)"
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

      {/* Connected domains */}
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
                  <RefreshCw className="h-3 w-3" /> Sincronizar AD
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

      {/* Security Group -> ITSM Role Mappings */}
      {domains.length > 0 && (
        <div className="space-y-3 rounded-2xl border border-violet-200 bg-violet-50/30 p-4">
          <div className="flex items-center gap-2">
            <Shield className="h-4 w-4 text-violet-600" />
            <h4 className="text-sm font-semibold text-slate-900">
              Grupos de Seguridad AD → Roles ITSM (Ingenieros / Supervisores / Admins)
            </h4>
          </div>
          <p className="text-[11px] text-slate-600">
            Define qué Grupos de Seguridad de Active Directory otorgan rol de{" "}
            <strong>Agente / Técnico</strong>, <strong>Supervisor</strong> o{" "}
            <strong>Administrador</strong>, y opcionalmente qué grupo (ej.{" "}
            <strong>SG.ServiceDesk</strong>) autoriza a usuarios finales a acceder al Catálogo y
            crear tickets.
          </p>

          {/* Current Portal Access Group banner for active domain */}
          {(() => {
            const activeDom = domains.find((d) => d.id === mapDomainId);
            if (!activeDom) return null;
            return (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-amber-50/70 px-3.5 py-2.5 text-xs">
                <div>
                  <span className="font-semibold text-amber-950">
                    Acceso al Portal / Catálogo / Crear Tickets:{" "}
                  </span>
                  {activeDom.allowed_access_group_dn ? (
                    <span className="rounded-full bg-amber-200/80 px-2.5 py-0.5 font-bold text-amber-950">
                      Solo miembros de {activeDom.allowed_access_group_name || activeDom.allowed_access_group_dn}
                    </span>
                  ) : (
                    <span className="text-amber-800">
                      Abierto a todos los usuarios del dominio (sin grupo restringido)
                    </span>
                  )}
                </div>
                {activeDom.allowed_access_group_dn && (
                  <button
                    type="button"
                    onClick={() => handleSetAccessGroup(activeDom.id, null)}
                    className="cursor-pointer rounded-full border border-amber-300 bg-white px-3 py-1 text-[11px] font-semibold text-amber-900 hover:bg-amber-100"
                  >
                    Quitar restricción
                  </button>
                )}
              </div>
            );
          })()}

          <div className="flex flex-wrap items-center gap-2">
            <select
              value={mapDomainId}
              onChange={(e) => setMapDomainId(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
            >
              {domains.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.domain_name}
                </option>
              ))}
            </select>
            <div className="flex flex-1 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-1.5">
              <Search className="h-3.5 w-3.5 text-slate-400" />
              <input
                value={groupQuery}
                onChange={(e) => setGroupQuery(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && searchAdGroups()}
                placeholder="Buscar grupo de seguridad en AD (ej. Soporte, TI, Redes)..."
                className="w-full text-xs outline-none"
              />
            </div>
            <button
              type="button"
              disabled={searchingGroups}
              onClick={searchAdGroups}
              className="cursor-pointer rounded-full bg-slate-900 px-4 py-1.5 text-xs font-semibold text-white disabled:opacity-50"
            >
              {searchingGroups ? "Buscando..." : "Buscar en AD"}
            </button>
          </div>

          {foundGroups.length > 0 && (
            <div className="max-h-44 space-y-1 overflow-y-auto rounded-xl border border-slate-200 bg-white p-2">
              {foundGroups.map((g) => {
                const isSel = selectedGroup?.dn === g.dn;
                return (
                  <button
                    key={g.dn}
                    type="button"
                    onClick={() => setSelectedGroup(g)}
                    className={`flex w-full cursor-pointer items-center justify-between rounded-lg px-2.5 py-1.5 text-left text-xs ${
                      isSel ? "bg-violet-100 font-semibold text-violet-900" : "hover:bg-slate-50"
                    }`}
                  >
                    <span className="truncate">{g.cn}</span>
                    <span className="ml-2 truncate text-[10px] text-slate-400">{g.dn}</span>
                  </button>
                );
              })}
            </div>
          )}

          {selectedGroup && (
            <div className="flex flex-wrap items-center gap-2 rounded-xl border border-violet-300 bg-white p-3 text-xs">
              <span className="font-semibold text-violet-800">
                Grupo seleccionado: {selectedGroup.cn}
              </span>
              <select
                value={selectedRoleId}
                onChange={(e) => setSelectedRoleId(e.target.value)}
                className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs"
              >
                {roles.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.name} ({r.code})
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={handleAddMapping}
                className="gradient-primary inline-flex cursor-pointer items-center gap-1 rounded-full px-4 py-1 text-xs font-semibold text-white"
              >
                <Plus className="h-3.5 w-3.5" /> Vincular Grupo a Rol
              </button>
              <button
                type="button"
                onClick={() => handleSetAccessGroup(mapDomainId, selectedGroup)}
                className="inline-flex cursor-pointer items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-3.5 py-1 text-xs font-semibold text-amber-900 hover:bg-amber-100"
              >
                <Shield className="h-3.5 w-3.5" /> Usar como Acceso al Portal
              </button>
            </div>
          )}

          {mappings.length === 0 ? (
            <p className="text-[11px] text-slate-500">
              Aún no hay grupos de seguridad AD vinculados a roles ITSM.
            </p>
          ) : (
            <div className="space-y-1.5">
              {mappings.map((m) => (
                <div
                  key={m.id}
                  className="flex items-center justify-between rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs"
                >
                  <div>
                    <span className="font-semibold text-slate-900">{m.group_name}</span>
                    <span className="mx-2 text-slate-400">→</span>
                    <span className="rounded-full bg-violet-100 px-2 py-0.5 text-[11px] font-semibold text-violet-800">
                      {m.role_name}
                    </span>
                    <p className="mt-0.5 text-[10px] text-slate-400">{m.group_dn}</p>
                  </div>
                  <button
                    type="button"
                    onClick={() => handleDeleteMapping(m.id)}
                    className="cursor-pointer rounded p-1 text-slate-400 hover:text-red-600"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
