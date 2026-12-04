import { useEffect, useState } from "react";
import { Database, Mail, Network, RefreshCw, Settings2, Terminal } from "lucide-react";

interface SettingsConsoleProps {
  catalogId: string;
  token: string;
}

export function SettingsConsole({ catalogId, token }: SettingsConsoleProps) {
  const [tab, setTab] = useState<"triage" | "ad" | "email" | "cmdb" | "maint">("triage");
  const [msg, setMsg] = useState<string | null>(null);

  // Triage, Categories & Priority Matrix
  const [categories, setCategories] = useState<
    Array<{
      id: string;
      name: string;
      parent_id: string | null;
      default_ticket_type: "incidente" | "solicitud";
      default_priority_code: string;
      script_template: string | null;
    }>
  >([]);
  const [newCatName, setNewCatName] = useState("");
  const [newCatParentId, setNewCatParentId] = useState("");
  const [newCatType, setNewCatType] = useState<"incidente" | "solicitud">("incidente");
  const [newCatScript, setNewCatScript] = useState("");
  const [selectedSubcatId, setSelectedSubcatId] = useState<string>("");
  const [editSubcatType, setEditSubcatType] = useState<"incidente" | "solicitud">("incidente");
  const [editSubcatScript, setEditSubcatScript] = useState("");
  const [matrix, setMatrix] = useState<
    Array<{
      id?: string;
      impact: "alto" | "medio" | "bajo";
      urgency: "critica" | "moderada" | "nula";
      priority_code: string;
      sla_response_minutes: number;
      sla_resolution_minutes: number;
    }>
  >([]);
  const [reqTriage, setReqTriage] = useState<string[]>(["category_id", "assignee_id"]);

  // AD Auto-discover
  const [adDomain, setAdDomain] = useState("");
  const [pdcIp, setPdcIp] = useState("");
  const [bindDn, setBindDn] = useState("");
  const [bindPass, setBindPass] = useState("");
  const [adDomains, setAdDomains] = useState<Array<{ id: string; domain_name: string }>>([]);

  // Email
  const [mailName, setMailName] = useState("Correo Corporativo");
  const [smtpHost, setSmtpHost] = useState("");
  const [smtpPort, setSmtpPort] = useState(25);
  const [smtpTls, setSmtpTls] = useState(false);
  const [fromAddr, setFromAddr] = useState("");

  // Oracle ERP
  const [erpUrl, setErpUrl] = useState("");
  const [erpToken, setErpToken] = useState("");

  // Maintenance
  const [maintOut, setMaintOut] = useState("");

  const hdr = {
    "Content-Type": "application/json",
    Authorization: `Bearer ${token}`,
  };

  const loadMatrix = (subcatId: string) => {
    if (!catalogId) return;
    const qs = subcatId ? `?category_id=${subcatId}` : "";
    fetch(`/api/v1/catalogs/${catalogId}/priority-matrix${qs}`, { headers: hdr })
      .then((r) => (r.ok ? r.json() : []))
      .then(setMatrix);
  };

  const loadCategoriesAndMatrix = () => {
    if (!catalogId) return;
    fetch(`/api/v1/catalogs/${catalogId}/categories`, { headers: hdr })
      .then((r) => (r.ok ? r.json() : []))
      .then(setCategories);
    loadMatrix(selectedSubcatId);
  };

  useEffect(() => {
    loadCategoriesAndMatrix();
    fetch("/api/v1/ad/domains", { headers: hdr })
      .then((r) => (r.ok ? r.json() : []))
      .then(setAdDomains);
  }, [catalogId]);

  useEffect(() => {
    loadMatrix(selectedSubcatId);
    const sub = categories.find((c) => c.id === selectedSubcatId);
    if (sub) {
      setEditSubcatType(sub.default_ticket_type);
      setEditSubcatScript(sub.script_template ?? "");
    }
  }, [selectedSubcatId]);

  const addCategory = async () => {
    if (!newCatName.trim() || !catalogId) return;
    const isSub = Boolean(newCatParentId);
    const res = await fetch(`/api/v1/catalogs/${catalogId}/categories`, {
      method: "POST",
      headers: hdr,
      body: JSON.stringify({
        name: newCatName.trim(),
        parent_id: newCatParentId || null,
        default_ticket_type: isSub ? newCatType : "incidente",
        script_template: isSub && newCatScript.trim() ? newCatScript.trim() : null,
      }),
    });
    if (res.ok) {
      const created = await res.json();
      setNewCatName("");
      setNewCatScript("");
      if (isSub && created.id) {
        setSelectedSubcatId(created.id);
      }
      loadCategoriesAndMatrix();
      setMsg(isSub ? "Subcategoría agregada." : "Categoría principal agregada.");
    }
  };

  const saveSubcategoryConfig = async () => {
    if (!catalogId || !selectedSubcatId) return;
    const res = await fetch(`/api/v1/catalogs/${catalogId}/categories/${selectedSubcatId}`, {
      method: "PATCH",
      headers: hdr,
      body: JSON.stringify({
        default_ticket_type: editSubcatType,
        script_template: editSubcatScript.trim() || null,
      }),
    });
    if (res.ok) {
      loadCategoriesAndMatrix();
      setMsg("Clasificación y guión de la subcategoría guardados.");
    }
  };

  const applyRecommendedMatrix = async () => {
    if (!catalogId) return;
    const qs = selectedSubcatId ? `?category_id=${selectedSubcatId}` : "";
    const res = await fetch(`/api/v1/catalogs/${catalogId}/priority-matrix/apply-recommended${qs}`, {
      method: "POST",
      headers: hdr,
    });
    if (res.ok) {
      const rows = await res.json();
      setMatrix(rows);
      setMsg("Matriz de prioridad recomendada cargada.");
    }
  };

  const saveMatrix = async () => {
    if (!catalogId || matrix.length === 0) return;
    const qs = selectedSubcatId ? `?category_id=${selectedSubcatId}` : "";
    const res = await fetch(`/api/v1/catalogs/${catalogId}/priority-matrix${qs}`, {
      method: "PUT",
      headers: hdr,
      body: JSON.stringify(
        matrix.map((m) => ({
          impact: m.impact,
          urgency: m.urgency,
          priority_code: m.priority_code,
          sla_response_minutes: Number(m.sla_response_minutes) || 15,
          sla_resolution_minutes: Number(m.sla_resolution_minutes) || 60,
        }))
      ),
    });
    if (res.ok) {
      setMatrix(await res.json());
      setMsg("Matriz de Prioridad y SLA guardada.");
    }
  };

  const updateMatrixField = (
    impact: string,
    urgency: string,
    field: "priority_code" | "sla_resolution_minutes",
    value: string | number
  ) => {
    setMatrix((prev) =>
      prev.map((m) => (m.impact === impact && m.urgency === urgency ? { ...m, [field]: value } : m))
    );
  };

  const saveTriage = async () => {
    if (!catalogId) return;
    const res = await fetch(`/api/v1/catalogs/${catalogId}/triage-rules`, {
      method: "PUT",
      headers: hdr,
      body: JSON.stringify({ required_on_triage: reqTriage }),
    });
    if (res.ok) setMsg("Campos obligatorios de Service Delivery guardados.");
  };

  const discoverAndSaveAd = async () => {
    setMsg(null);
    const disc = await fetch("/api/v1/ad/autodiscover", {
      method: "POST",
      headers: hdr,
      body: JSON.stringify({
        domain_name: adDomain,
        pdc_ip: pdcIp,
        use_ssl: true,
        bind_dn: bindDn || null,
        bind_password: bindPass || null,
      }),
    }).then((r) => r.json());

    const save = await fetch("/api/v1/ad/domains", {
      method: "POST",
      headers: hdr,
      body: JSON.stringify({
        domain_name: disc.domain_name,
        ldap_url: disc.ldap_url,
        use_ssl: true,
        base_dn: disc.base_dn,
        bind_dn: bindDn || `CN=svc_ldap,${disc.base_dn}`,
        bind_password: bindPass || "changeme",
      }),
    });
    if (save.ok) {
      setMsg(
        disc.connected
          ? `AD conectado y guardado (${disc.base_dn}).`
          : `Dominio guardado (${disc.base_dn}). Nota PDC: ${disc.error || "verifica red/certificado"}.`
      );
      const rows = await fetch("/api/v1/ad/domains", { headers: hdr }).then((r) => r.json());
      setAdDomains(rows);
    }
  };

  const syncAd = async (domainId: string) => {
    const res = await fetch(`/api/v1/ad/domains/${domainId}/sync`, {
      method: "POST",
      headers: hdr,
    });
    const d = await res.json();
    setMsg(
      res.ok
        ? `Sincronizado: ${d.users_synced} usuarios, ${d.computers_synced} equipos, ${d.rooms_synced} salas.`
        : `Error al sincronizar: ${d.detail}`
    );
  };

  const saveEmail = async () => {
    const res = await fetch("/api/v1/email/channels", {
      method: "POST",
      headers: hdr,
      body: JSON.stringify({
        catalog_id: catalogId || null,
        name: mailName,
        smtp_host: smtpHost,
        smtp_port: Number(smtpPort),
        smtp_use_tls: smtpTls,
        from_address: fromAddr,
      }),
    });
    if (res.ok) setMsg("Canal de correo guardado.");
  };

  const setupCmdbErp = async () => {
    if (catalogId) {
      await fetch(`/api/v1/catalogs/${catalogId}/cmdb/asset-types/apply-defaults`, {
        method: "POST",
        headers: hdr,
      });
    }
    if (erpUrl.trim()) {
      await fetch("/api/v1/erp/config", {
        method: "POST",
        headers: hdr,
        body: JSON.stringify({
          catalog_id: catalogId || null,
          base_url: erpUrl.trim(),
          auth_token: erpToken.trim(),
        }),
      });
    }
    setMsg("Esquemas CMDB (Red y Licencias) y Oracle ERP REST configurados.");
  };

  const runMaint = async (action: string) => {
    setMaintOut(`Ejecutando ${action}...`);
    const res = await fetch("/api/v1/system/maintenance/execute", {
      method: "POST",
      headers: hdr,
      body: JSON.stringify({ action }),
    });
    const d = await res.json();
    setMaintOut(JSON.stringify(d, null, 2));
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap gap-2">
        {[
          { id: "triage", label: "Categorías y Triage", icon: Settings2 },
          { id: "ad", label: "Active Directory", icon: Network },
          { id: "email", label: "Correo SMTP/IMAP", icon: Mail },
          { id: "cmdb", label: "CMDB y Oracle ERP", icon: Database },
          { id: "maint", label: "Mantenimiento Servidor", icon: Terminal },
        ].map((t) => {
          const Icon = t.icon;
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => {
                setMsg(null);
                setTab(t.id as typeof tab);
              }}
              className={`inline-flex cursor-pointer items-center gap-2 rounded-full px-4 py-2 text-xs font-semibold ${
                tab === t.id
                  ? "gradient-primary text-white"
                  : "border border-slate-200 bg-white text-slate-700"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {t.label}
            </button>
          );
        })}
      </div>

      {msg && (
        <div className="rounded-2xl border border-violet-200 bg-violet-50 px-4 py-3 text-xs font-medium text-violet-900">
          {msg}
        </div>
      )}

      {tab === "triage" && (
        <div className="space-y-6">
          <div className="grid gap-6 md:grid-cols-2">
            <div className="rounded-2xl border border-slate-200 bg-white p-5 space-y-3">
              <h3 className="text-sm font-semibold text-slate-900">
                Categorías y Subcategorías del Catálogo
              </h3>
              <p className="text-xs text-slate-500">
                La categoría principal agrupa; la subcategoría define si es Incidente (INC) o Solicitud (SOL), su guión al usuario y su matriz de SLA.
              </p>
              <div className="grid gap-2 sm:grid-cols-2">
                <input
                  type="text"
                  placeholder={
                    newCatParentId
                      ? "Subcategoría (ej. Mi computadora no enciende)"
                      : "Categoría principal (ej. Laptop, Redes)"
                  }
                  value={newCatName}
                  onChange={(e) => setNewCatName(e.target.value)}
                  className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
                />
                <select
                  value={newCatParentId}
                  onChange={(e) => setNewCatParentId(e.target.value)}
                  className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
                >
                  <option value="">Categoría principal (raíz)</option>
                  {categories
                    .filter((c) => !c.parent_id)
                    .map((c) => (
                      <option key={c.id} value={c.id}>
                        Subcategoría de: {c.name}
                      </option>
                    ))}
                </select>
              </div>
              {newCatParentId && (
                <div className="space-y-2 rounded-xl border border-slate-200 bg-slate-50/70 p-3">
                  <select
                    value={newCatType}
                    onChange={(e) => setNewCatType(e.target.value as "incidente" | "solicitud")}
                    className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs"
                  >
                    <option value="incidente">Clasificación: Incidente (INC)</option>
                    <option value="solicitud">Clasificación: Solicitud (SOL)</option>
                  </select>
                  <textarea
                    rows={3}
                    placeholder="Guión / Template para el usuario (ej. 1. ¿El cargador enciende LED?&#10;2. Número de serie o etiqueta del equipo:)"
                    value={newCatScript}
                    onChange={(e) => setNewCatScript(e.target.value)}
                    className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs"
                  />
                </div>
              )}
              <button
                type="button"
                onClick={addCategory}
                className="gradient-primary rounded-full px-4 py-2 text-xs font-semibold text-white"
              >
                + Agregar {newCatParentId ? "Subcategoría" : "Categoría"}
              </button>

              <div className="flex flex-wrap gap-1.5 pt-1">
                {categories
                  .filter((c) => !c.parent_id)
                  .map((c) => (
                    <span
                      key={c.id}
                      className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs font-semibold text-slate-700"
                    >
                      {c.name}
                    </span>
                  ))}
                {categories
                  .filter((c) => Boolean(c.parent_id))
                  .map((c) => {
                    const parent = categories.find((p) => p.id === c.parent_id)?.name;
                    const active = selectedSubcatId === c.id;
                    return (
                      <button
                        key={c.id}
                        type="button"
                        onClick={() => setSelectedSubcatId(active ? "" : c.id)}
                        className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium transition ${
                          active
                            ? "border-violet-600 bg-violet-50 text-violet-900"
                            : "border-slate-200 bg-white text-slate-700 hover:border-slate-300"
                        }`}
                      >
                        {parent ? `${parent} › ${c.name}` : c.name}
                        <span
                          className={`rounded-full px-1.5 py-0.5 text-[10px] font-semibold uppercase ${
                            c.default_ticket_type === "incidente"
                              ? "bg-orange-100 text-orange-700"
                              : "bg-violet-100 text-violet-700"
                          }`}
                        >
                          {c.default_ticket_type === "incidente" ? "INC" : "SOL"}
                        </span>
                      </button>
                    );
                  })}
              </div>
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-5 space-y-3">
              {selectedSubcatId ? (
                <>
                  <div className="flex items-center justify-between">
                    <h3 className="text-sm font-semibold text-slate-900">
                      Configurar Subcategoría:{" "}
                      <span className="text-violet-700">
                        {categories.find((c) => c.id === selectedSubcatId)?.name}
                      </span>
                    </h3>
                    <button
                      type="button"
                      onClick={() => setSelectedSubcatId("")}
                      className="text-[11px] font-medium text-slate-500 hover:text-slate-800"
                    >
                      Ver matriz base
                    </button>
                  </div>
                  <select
                    value={editSubcatType}
                    onChange={(e) =>
                      setEditSubcatType(e.target.value as "incidente" | "solicitud")
                    }
                    className="w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
                  >
                    <option value="incidente">Clasificación: Incidente (INC)</option>
                    <option value="solicitud">Clasificación: Solicitud (SOL)</option>
                  </select>
                  <div>
                    <label className="mb-1 block text-[11px] font-medium text-slate-600">
                      Guión / Template que se pedirá al usuario al reportar esta subcategoría
                    </label>
                    <textarea
                      rows={4}
                      placeholder="Ej. 1. ¿El cargador enciende LED?&#10;2. ¿Probaste otro tomacorriente?&#10;3. Número de activo o serie:"
                      value={editSubcatScript}
                      onChange={(e) => setEditSubcatScript(e.target.value)}
                      className="w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
                    />
                  </div>
                  <button
                    type="button"
                    onClick={saveSubcategoryConfig}
                    className="gradient-primary rounded-full px-5 py-2 text-xs font-semibold text-white"
                  >
                    Guardar Clasificación y Guión
                  </button>
                </>
              ) : (
                <>
                  <h3 className="text-sm font-semibold text-slate-900">
                    Campos Obligatorios al Categorizar / Asignar (Triage)
                  </h3>
                  {[
                    { key: "category_id", label: "Categoría / Subcategoría obligatoria" },
                    { key: "assignee_id", label: "Ingeniero asignado obligatorio" },
                    { key: "priority_code", label: "Prioridad / SLA obligatorio" },
                  ].map((f) => (
                    <label key={f.key} className="flex items-center gap-2 text-xs text-slate-700">
                      <input
                        type="checkbox"
                        checked={reqTriage.includes(f.key)}
                        onChange={(e) =>
                          setReqTriage((prev) =>
                            e.target.checked ? [...prev, f.key] : prev.filter((x) => x !== f.key)
                          )
                        }
                      />
                      {f.label}
                    </label>
                  ))}
                  <button
                    type="button"
                    onClick={saveTriage}
                    className="gradient-primary rounded-full px-5 py-2 text-xs font-semibold text-white"
                  >
                    Guardar Reglas de Triage
                  </button>
                </>
              )}
            </div>
          </div>

          <div className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-semibold text-slate-900">
                  Matriz de Prioridad y SLA (Impacto × Urgencia) ·{" "}
                  <span className="text-violet-700">
                    {selectedSubcatId
                      ? `Subcategoría: ${categories.find((c) => c.id === selectedSubcatId)?.name}`
                      : "Base del Catálogo"}
                  </span>
                </h3>
                <p className="text-xs text-slate-500">
                  Haz clic en una subcategoría arriba para personalizar su propia matriz de SLA o edita la matriz base del catálogo.
                </p>
              </div>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={applyRecommendedMatrix}
                  className="rounded-full border border-slate-200 px-4 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                >
                  Cargar Matriz Recomendada
                </button>
                {matrix.length > 0 && (
                  <button
                    type="button"
                    onClick={saveMatrix}
                    className="gradient-primary rounded-full px-4 py-1.5 text-xs font-semibold text-white"
                  >
                    Guardar Matriz
                  </button>
                )}
              </div>
            </div>

            {matrix.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50 p-4 text-xs text-slate-500">
                Aún no hay celdas configuradas para este catálogo. Haz clic en{" "}
                <span className="font-semibold text-slate-700">Cargar Matriz Recomendada</span>{" "}
                para inicializar las 9 combinaciones (Impacto Alto/Medio/Bajo × Urgencia Crítica/Moderada/Nula).
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 text-slate-500">
                      <th className="py-2 pr-3 font-medium">Impacto</th>
                      <th className="py-2 pr-3 font-medium">Urgencia</th>
                      <th className="py-2 pr-3 font-medium">Prioridad resultante</th>
                      <th className="py-2 font-medium">SLA Resolución (min)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {matrix.map((row) => (
                      <tr key={`${row.impact}-${row.urgency}`}>
                        <td className="py-2 pr-3 font-medium capitalize text-slate-800">
                          {row.impact}
                        </td>
                        <td className="py-2 pr-3 capitalize text-slate-700">{row.urgency}</td>
                        <td className="py-2 pr-3">
                          <select
                            value={row.priority_code}
                            onChange={(e) =>
                              updateMatrixField(
                                row.impact,
                                row.urgency,
                                "priority_code",
                                e.target.value
                              )
                            }
                            className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs"
                          >
                            <option value="critica">Crítica</option>
                            <option value="alta">Alta</option>
                            <option value="media">Media</option>
                            <option value="baja">Baja</option>
                          </select>
                        </td>
                        <td className="py-2">
                          <input
                            type="number"
                            min={15}
                            value={row.sla_resolution_minutes}
                            onChange={(e) =>
                              updateMatrixField(
                                row.impact,
                                row.urgency,
                                "sla_resolution_minutes",
                                Number(e.target.value)
                              )
                            }
                            className="w-28 rounded-lg border border-slate-200 px-2.5 py-1 text-xs"
                          />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {tab === "ad" && (
        <div className="rounded-2xl border border-slate-200 bg-white p-6 space-y-4">
          <h3 className="text-sm font-semibold text-slate-900">
            Active Directory · Auto-Discover por Dominio + IP del PDC
          </h3>
          <div className="grid gap-3 sm:grid-cols-2">
            <input
              type="text"
              placeholder="Dominio completo (ej. empresa.local)"
              value={adDomain}
              onChange={(e) => setAdDomain(e.target.value)}
              className="rounded-xl border border-slate-200 px-3.5 py-2 text-xs"
            />
            <input
              type="text"
              placeholder="IP del Primary Domain Controller (ej. 10.10.100.10)"
              value={pdcIp}
              onChange={(e) => setPdcIp(e.target.value)}
              className="rounded-xl border border-slate-200 px-3.5 py-2 text-xs"
            />
            <input
              type="text"
              placeholder="Usuario lectura LDAP (ej. svc_ldap@empresa.local)"
              value={bindDn}
              onChange={(e) => setBindDn(e.target.value)}
              className="rounded-xl border border-slate-200 px-3.5 py-2 text-xs"
            />
            <input
              type="password"
              placeholder="Contraseña LDAP"
              value={bindPass}
              onChange={(e) => setBindPass(e.target.value)}
              className="rounded-xl border border-slate-200 px-3.5 py-2 text-xs"
            />
          </div>
          <button
            type="button"
            onClick={discoverAndSaveAd}
            className="gradient-primary rounded-full px-5 py-2 text-xs font-semibold text-white"
          >
            Auto-Descubrir y Guardar Dominio
          </button>

          {adDomains.length > 0 && (
            <div className="space-y-2 border-t border-slate-100 pt-4">
              {adDomains.map((d) => (
                <div key={d.id} className="flex items-center justify-between text-xs">
                  <span className="font-medium text-slate-800">{d.domain_name}</span>
                  <button
                    type="button"
                    onClick={() => syncAd(d.id)}
                    className="inline-flex items-center gap-1 rounded-full border border-slate-200 px-3 py-1 font-medium"
                  >
                    <RefreshCw className="h-3 w-3" />
                    Sincronizar Ahora
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {tab === "email" && (
        <div className="rounded-2xl border border-slate-200 bg-white p-6 space-y-3">
          <h3 className="text-sm font-semibold text-slate-900">
            Correo Saliente / Entrante (Relay Local, Exchange o Google)
          </h3>
          <div className="grid gap-3 sm:grid-cols-2">
            <input
              type="text"
              placeholder="Nombre del canal"
              value={mailName}
              onChange={(e) => setMailName(e.target.value)}
              className="rounded-xl border border-slate-200 px-3.5 py-2 text-xs"
            />
            <input
              type="text"
              placeholder="Host SMTP (ej. 10.10.10.25 o smtp.office365.com)"
              value={smtpHost}
              onChange={(e) => setSmtpHost(e.target.value)}
              className="rounded-xl border border-slate-200 px-3.5 py-2 text-xs"
            />
            <input
              type="number"
              placeholder="Puerto SMTP (25 o 587)"
              value={smtpPort}
              onChange={(e) => setSmtpPort(Number(e.target.value))}
              className="rounded-xl border border-slate-200 px-3.5 py-2 text-xs"
            />
            <input
              type="email"
              placeholder="Correo remitente (ej. mesadeservicio@empresa.com)"
              value={fromAddr}
              onChange={(e) => setFromAddr(e.target.value)}
              className="rounded-xl border border-slate-200 px-3.5 py-2 text-xs"
            />
          </div>
          <label className="flex items-center gap-2 text-xs text-slate-700">
            <input
              type="checkbox"
              checked={smtpTls}
              onChange={(e) => setSmtpTls(e.target.checked)}
            />
            Usar STARTTLS (desmarcar para SMTP Relay local puerto 25)
          </label>
          <button
            type="button"
            onClick={saveEmail}
            className="gradient-primary rounded-full px-5 py-2 text-xs font-semibold text-white"
          >
            Guardar Canal de Correo
          </button>
        </div>
      )}

      {tab === "cmdb" && (
        <div className="rounded-2xl border border-slate-200 bg-white p-6 space-y-3">
          <h3 className="text-sm font-semibold text-slate-900">
            CMDB (Equipos de Red / Licencias) y Oracle ERP REST
          </h3>
          <div className="grid gap-3 sm:grid-cols-2">
            <input
              type="text"
              placeholder="URL Base Oracle ERP REST (ej. https://erp.empresa.com/fscmRestApi/...)"
              value={erpUrl}
              onChange={(e) => setErpUrl(e.target.value)}
              className="rounded-xl border border-slate-200 px-3.5 py-2 text-xs"
            />
            <input
              type="password"
              placeholder="Bearer Token Oracle ERP"
              value={erpToken}
              onChange={(e) => setErpToken(e.target.value)}
              className="rounded-xl border border-slate-200 px-3.5 py-2 text-xs"
            />
          </div>
          <button
            type="button"
            onClick={setupCmdbErp}
            className="gradient-primary rounded-full px-5 py-2 text-xs font-semibold text-white"
          >
            Activar Esquemas CMDB + Guardar Oracle ERP
          </button>
        </div>
      )}

      {tab === "maint" && (
        <div className="rounded-2xl border border-slate-200 bg-white p-6 space-y-4">
          <h3 className="text-sm font-semibold text-slate-900">
            Acciones de Mantenimiento (Solo Administrador Global)
          </h3>
          <div className="flex flex-wrap gap-2">
            {[
              { id: "git_status", label: "Estado Git" },
              { id: "git_pull", label: "Actualizar Git (pull)" },
              { id: "db_migrate", label: "Migrar Base de Datos" },
              { id: "db_backup", label: "Respaldar Base de Datos" },
              { id: "restart_api", label: "Reiniciar API" },
            ].map((a) => (
              <button
                key={a.id}
                type="button"
                onClick={() => runMaint(a.id)}
                className="rounded-full border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                {a.label}
              </button>
            ))}
          </div>
          {maintOut && (
            <pre className="max-h-60 overflow-auto rounded-2xl bg-slate-900 p-4 text-xs text-slate-100">
              {maintOut}
            </pre>
          )}
        </div>
      )}
    </div>
  );
}
