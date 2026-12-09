import { useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  GitBranch,
  KeyRound,
  Plus,
  Server,
  Trash2,
} from "lucide-react";
import { apiFetch } from "../lib/api";

interface AssetSummary {
  id: string;
  asset_tag: string;
  name: string;
  asset_type_code: string;
  status: "activo" | "mantenimiento" | "retirado";
  criticality: "baja" | "media" | "alta" | "critica";
  is_business_service: boolean;
  vendor?: string | null;
  location?: string | null;
}

interface AssetDetail extends AssetSummary {
  serial_number: string | null;
  owner_name: string | null;
  notes: string | null;
  outgoing_relations: Array<{
    id: string;
    relation_type: string;
    asset_id: string;
    asset_tag: string;
    asset_name: string;
  }>;
  incoming_relations: Array<{
    id: string;
    relation_type: string;
    asset_id: string;
    asset_tag: string;
    asset_name: string;
  }>;
  impact: {
    total_impacted_cis: number;
    total_impacted_services: number;
    impacted_services: Array<{ id: string; asset_tag: string; name: string; depth: number }>;
    impacted_cis: Array<{
      id: string;
      asset_tag: string;
      name: string;
      depth: number;
      via_relation: string;
      is_business_service: boolean;
    }>;
  };
  change_history: Array<{
    id: string;
    change_number: string;
    title: string;
    status: string;
    scheduled_start: string | null;
  }>;
  linked_tickets: Array<{
    id: string;
    ticket_number: string;
    title: string;
    status_code: string;
  }>;
}

interface LicenseItem {
  id: string;
  name: string;
  vendor: string | null;
  license_type: string;
  total_seats: number;
  used_seats: number;
  available_seats: number;
  expires_at: string | null;
  status: string;
  assignments: Array<{
    id: string;
    user_name: string | null;
    asset_tag: string | null;
    notes: string | null;
  }>;
}

const REL_LABELS: Record<string, string> = {
  depende_de: "Depende de",
  conecta_con: "Conecta con",
  aloja_a: "Aloja a",
  respalda_a: "Respalda a",
};

export function CmdbBoard({ catalogId, token }: { catalogId: string; token: string }) {
  const [tab, setTab] = useState<"assets" | "licenses">("assets");
  const [assets, setAssets] = useState<AssetSummary[]>([]);
  const [selected, setSelected] = useState<AssetDetail | null>(null);
  const [licenses, setLicenses] = useState<LicenseItem[]>([]);
  const [users, setUsers] = useState<Array<{ id: string; display_name: string }>>([]);

  // New Asset form
  const [showCreateAsset, setShowCreateAsset] = useState(false);
  const [aTag, setATag] = useState("");
  const [aName, setAName] = useState("");
  const [aType, setAType] = useState("red");
  const [aCrit, setACrit] = useState<"baja" | "media" | "alta" | "critica">("media");
  const [aService, setAService] = useState(false);
  const [aVendor, setAVendor] = useState("");
  const [aOwnerId, setAOwnerId] = useState("");

  // New CI Relation
  const [relTargetId, setRelTargetId] = useState("");
  const [relType, setRelType] = useState<"depende_de" | "conecta_con" | "aloja_a" | "respalda_a">(
    "depende_de"
  );

  // New License form
  const [lName, setLName] = useState("");
  const [lVendor, setLVendor] = useState("");
  const [lSeats, setLSeats] = useState("10");
  const [lExpires, setLExpires] = useState("");
  const [lAssetId, setLAssetId] = useState("");
  const [assignUserId, setAssignUserId] = useState("");

  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadAssetDetail = async (id: string) => {
    try {
      const detail = await apiFetch<AssetDetail>(`/api/v1/cmdb/assets/${id}`, token);
      setSelected(detail);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando detalle del CI");
    }
  };

  const loadAll = async () => {
    try {
      const [aRows, lRows] = await Promise.all([
        apiFetch<AssetSummary[]>(`/api/v1/catalogs/${catalogId}/cmdb/assets`, token),
        apiFetch<LicenseItem[]>(`/api/v1/catalogs/${catalogId}/cmdb/licenses`, token),
      ]);
      setAssets(aRows);
      setLicenses(lRows);
      if (selected) {
        const still = aRows.find((a) => a.id === selected.id);
        if (still) loadAssetDetail(still.id);
        else setSelected(null);
      } else if (aRows.length > 0) {
        loadAssetDetail(aRows[0].id);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando CMDB");
    }
  };

  useEffect(() => {
    loadAll();
    apiFetch<Array<{ id: string; display_name: string }>>("/api/v1/rbac/users", token)
      .then(setUsers)
      .catch(() => null);
  }, [catalogId, token]);

  const handleCreateAsset = async () => {
    if (!aTag.trim() || !aName.trim()) return;
    setError(null);
    setMsg(null);
    try {
      const created = await apiFetch<{ id: string }>(
        `/api/v1/catalogs/${catalogId}/cmdb/assets`,
        token,
        {
          method: "POST",
          body: JSON.stringify({
            asset_tag: aTag.trim().toUpperCase(),
            name: aName.trim(),
            asset_type_code: aType,
            criticality: aCrit,
            is_business_service: aService,
            vendor: aVendor.trim() || null,
            owner_user_id: aOwnerId || null,
          }),
        }
      );
      setATag("");
      setAName("");
      setAVendor("");
      setAService(false);
      setShowCreateAsset(false);
      setMsg("Activo CI registrado en la CMDB.");
      await loadAll();
      await loadAssetDetail(created.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error creando activo CI");
    }
  };

  const handleAddRelation = async () => {
    if (!selected || !relTargetId) return;
    setError(null);
    try {
      const updated = await apiFetch<AssetDetail>(
        `/api/v1/cmdb/assets/${selected.id}/relations`,
        token,
        {
          method: "POST",
          body: JSON.stringify({ target_asset_id: relTargetId, relation_type: relType }),
        }
      );
      setSelected(updated);
      setRelTargetId("");
      setMsg("Relación entre CIs agregada.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error agregando relación CMDB");
    }
  };

  const handleDeleteRelation = async (relId: string) => {
    if (!selected) return;
    await apiFetch(`/api/v1/cmdb/relations/${relId}`, token, { method: "DELETE" });
    loadAssetDetail(selected.id);
  };

  const handleCreateLicense = async () => {
    if (!lName.trim()) return;
    setError(null);
    setMsg(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/cmdb/licenses`, token, {
        method: "POST",
        body: JSON.stringify({
          name: lName.trim(),
          vendor: lVendor.trim() || null,
          total_seats: Number(lSeats) || 1,
          expires_at: lExpires ? new Date(lExpires).toISOString() : null,
          linked_asset_id: lAssetId || null,
        }),
      });
      setLName("");
      setLVendor("");
      setLExpires("");
      setMsg("Licencia registrada en CMDB.");
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error creando licencia");
    }
  };

  const handleAssignSeat = async (licId: string) => {
    if (!assignUserId) return;
    setError(null);
    try {
      await apiFetch(`/api/v1/cmdb/licenses/${licId}/assign`, token, {
        method: "POST",
        body: JSON.stringify({ user_id: assignUserId }),
      });
      setMsg("Asiento de licencia asignado.");
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo asignar la licencia");
    }
  };

  const handleReleaseSeat = async (licId: string, assignId: string) => {
    await apiFetch(`/api/v1/cmdb/licenses/${licId}/assignments/${assignId}`, token, {
      method: "DELETE",
    });
    await loadAll();
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">
            CMDB: Activos (CIs), Relaciones, Impacto y Licencias
          </h2>
          <p className="text-xs text-slate-500">
            Mapa de dependencias, análisis de impacto en servicios, historial de cambios por CI y
            control de licencias.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setTab("assets")}
            className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full px-4 py-1.5 text-xs font-semibold ${
              tab === "assets"
                ? "bg-slate-900 text-white"
                : "border border-slate-200 bg-white text-slate-600"
            }`}
          >
            <Server className="h-3.5 w-3.5" /> Activos y Relaciones ({assets.length})
          </button>
          <button
            type="button"
            onClick={() => setTab("licenses")}
            className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full px-4 py-1.5 text-xs font-semibold ${
              tab === "licenses"
                ? "bg-slate-900 text-white"
                : "border border-slate-200 bg-white text-slate-600"
            }`}
          >
            <KeyRound className="h-3.5 w-3.5" /> Licencias ({licenses.length})
          </button>
          {tab === "assets" && (
            <button
              type="button"
              onClick={() => setShowCreateAsset(!showCreateAsset)}
              className="gradient-primary inline-flex cursor-pointer items-center gap-1.5 rounded-full px-4 py-1.5 text-xs font-semibold text-white"
            >
              <Plus className="h-3.5 w-3.5" /> Nuevo CI
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-xs text-red-700">
          {error}
        </div>
      )}
      {msg && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-800">
          <CheckCircle2 className="h-4 w-4" /> {msg}
        </div>
      )}

      {tab === "assets" && (
        <>
          {showCreateAsset && (
            <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs text-xs">
              <div className="grid gap-2 md:grid-cols-4">
                <input
                  value={aTag}
                  onChange={(e) => setATag(e.target.value)}
                  placeholder="Etiqueta CI (ej. SRV-ERP-01) *"
                  className="rounded-xl border border-slate-200 px-3 py-1.5 font-mono"
                />
                <input
                  value={aName}
                  onChange={(e) => setAName(e.target.value)}
                  placeholder="Nombre del activo / servicio *"
                  className="rounded-xl border border-slate-200 px-3 py-1.5 md:col-span-2"
                />
                <select
                  value={aCrit}
                  onChange={(e) =>
                    setACrit(e.target.value as "baja" | "media" | "alta" | "critica")
                  }
                  className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5"
                >
                  <option value="baja">Criticidad: Baja</option>
                  <option value="media">Criticidad: Media</option>
                  <option value="alta">Criticidad: Alta</option>
                  <option value="critica">Criticidad: Crítica</option>
                </select>
              </div>
              <div className="grid gap-2 md:grid-cols-4">
                <input
                  value={aType}
                  onChange={(e) => setAType(e.target.value)}
                  placeholder="Tipo (red, servidor, servicio)"
                  className="rounded-xl border border-slate-200 px-3 py-1.5"
                />
                <input
                  value={aVendor}
                  onChange={(e) => setAVendor(e.target.value)}
                  placeholder="Proveedor (opcional)"
                  className="rounded-xl border border-slate-200 px-3 py-1.5"
                />
                <select
                  value={aOwnerId}
                  onChange={(e) => setAOwnerId(e.target.value)}
                  className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5"
                >
                  <option value="">Propietario (para auto-vínculo ticket-CI)</option>
                  {users.map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.display_name}
                    </option>
                  ))}
                </select>
                <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-slate-200 px-3 py-1.5">
                  <input
                    type="checkbox"
                    checked={aService}
                    onChange={(e) => setAService(e.target.checked)}
                  />
                  <span>Es servicio de negocio</span>
                </label>
              </div>
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowCreateAsset(false)}
                  className="cursor-pointer rounded-full border border-slate-200 px-4 py-1.5 font-semibold text-slate-600"
                >
                  Cancelar
                </button>
                <button
                  type="button"
                  onClick={handleCreateAsset}
                  className="gradient-primary cursor-pointer rounded-full px-5 py-1.5 font-semibold text-white"
                >
                  Registrar CI
                </button>
              </div>
            </div>
          )}

          <div className="grid gap-5 lg:grid-cols-5">
            <div className="space-y-2 lg:col-span-2">
              {assets.length === 0 ? (
                <div className="rounded-2xl border border-slate-200 bg-white p-6 text-center text-xs text-slate-400">
                  No hay CIs registrados en la CMDB.
                </div>
              ) : (
                assets.map((a) => (
                  <button
                    key={a.id}
                    type="button"
                    onClick={() => loadAssetDetail(a.id)}
                    className={`w-full cursor-pointer rounded-2xl border p-3.5 text-left transition ${
                      selected?.id === a.id
                        ? "border-violet-500 bg-violet-50/30"
                        : "border-slate-200 bg-white hover:border-slate-300"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs font-bold text-indigo-700">
                        {a.asset_tag}
                      </span>
                      <div className="flex items-center gap-1">
                        {a.is_business_service && (
                          <span className="rounded-full bg-violet-100 px-2 py-0.5 text-[10px] font-bold text-violet-800">
                            Servicio
                          </span>
                        )}
                        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] uppercase text-slate-600">
                          {a.status}
                        </span>
                      </div>
                    </div>
                    <p className="mt-1 text-xs font-semibold text-slate-900">{a.name}</p>
                    <p className="text-[10px] text-slate-500">
                      Tipo: {a.asset_type_code} · Criticidad: {a.criticality}
                    </p>
                  </button>
                ))
              )}
            </div>

            <div className="lg:col-span-3">
              {!selected ? (
                <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-xs text-slate-400">
                  <Database className="mx-auto mb-2 h-6 w-6 text-slate-300" />
                  Selecciona un CI para ver sus relaciones, impacto en servicios e historial.
                </div>
              ) : (
                <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 text-xs">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono font-bold text-indigo-700">
                        {selected.asset_tag}
                      </span>
                      {selected.is_business_service && (
                        <span className="rounded-full bg-violet-100 px-2 py-0.5 text-[10px] font-bold text-violet-800">
                          Servicio de Negocio
                        </span>
                      )}
                      <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] uppercase">
                        Criticidad: {selected.criticality}
                      </span>
                    </div>
                    <h3 className="mt-1 text-sm font-bold text-slate-900">{selected.name}</h3>
                    {selected.owner_name && (
                      <p className="text-[11px] text-slate-500">
                        Propietario: <strong>{selected.owner_name}</strong>
                      </p>
                    )}
                  </div>

                  {/* Service Impact Analysis */}
                  <div className="space-y-1.5 rounded-xl border border-amber-200 bg-amber-50/50 p-3">
                    <div className="flex items-center gap-1.5 font-semibold text-amber-950">
                      <AlertTriangle className="h-4 w-4 text-amber-600" />
                      Análisis de Impacto: {selected.impact.total_impacted_services} servicio(s) de
                      negocio · {selected.impact.total_impacted_cis} CI(s) afectados
                    </div>
                    {selected.impact.impacted_services.length > 0 && (
                      <div className="flex flex-wrap gap-1.5 pt-1">
                        {selected.impact.impacted_services.map((svc) => (
                          <span
                            key={svc.id}
                            className="rounded-full bg-rose-100 px-2.5 py-0.5 text-[10px] font-bold text-rose-800"
                          >
                            Servicio impactado: {svc.name} (salto {svc.depth})
                          </span>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* CI Relationships */}
                  <div className="space-y-2 border-t border-slate-100 pt-3">
                    <div className="flex items-center gap-1.5 font-semibold text-slate-800">
                      <GitBranch className="h-3.5 w-3.5 text-violet-600" />
                      Relaciones con otros CIs
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      <select
                        value={relType}
                        onChange={(e) =>
                          setRelType(
                            e.target.value as
                              | "depende_de"
                              | "conecta_con"
                              | "aloja_a"
                              | "respalda_a"
                          )
                        }
                        className="rounded-xl border border-slate-200 bg-white px-2.5 py-1 text-[11px]"
                      >
                        <option value="depende_de">Depende de</option>
                        <option value="conecta_con">Conecta con</option>
                        <option value="aloja_a">Aloja a</option>
                        <option value="respalda_a">Respalda a</option>
                      </select>
                      <select
                        value={relTargetId}
                        onChange={(e) => setRelTargetId(e.target.value)}
                        className="flex-1 rounded-xl border border-slate-200 bg-white px-2.5 py-1 text-[11px]"
                      >
                        <option value="">Seleccionar CI destino...</option>
                        {assets
                          .filter((a) => a.id !== selected.id)
                          .map((a) => (
                            <option key={a.id} value={a.id}>
                              {a.asset_tag} — {a.name}
                            </option>
                          ))}
                      </select>
                      <button
                        type="button"
                        onClick={handleAddRelation}
                        className="cursor-pointer rounded-full bg-slate-900 px-3 py-1 text-[11px] font-semibold text-white"
                      >
                        Relacionar
                      </button>
                    </div>
                    <div className="space-y-1">
                      {selected.outgoing_relations.map((r) => (
                        <div
                          key={r.id}
                          className="flex items-center justify-between rounded-lg bg-slate-50 px-2.5 py-1 text-[11px]"
                        >
                          <span>
                            Este CI <strong>{REL_LABELS[r.relation_type] ?? r.relation_type}</strong>{" "}
                            <span className="font-mono text-indigo-700">{r.asset_tag}</span> (
                            {r.asset_name})
                          </span>
                          <button
                            type="button"
                            onClick={() => handleDeleteRelation(r.id)}
                            className="cursor-pointer text-slate-400 hover:text-red-600"
                          >
                            <Trash2 className="h-3 w-3" />
                          </button>
                        </div>
                      ))}
                      {selected.incoming_relations.map((r) => (
                        <div
                          key={r.id}
                          className="flex items-center justify-between rounded-lg bg-violet-50/50 px-2.5 py-1 text-[11px]"
                        >
                          <span>
                            <span className="font-mono text-indigo-700">{r.asset_tag}</span> (
                            {r.asset_name}){" "}
                            <strong>{REL_LABELS[r.relation_type] ?? r.relation_type}</strong> este
                            CI
                          </span>
                          <button
                            type="button"
                            onClick={() => handleDeleteRelation(r.id)}
                            className="cursor-pointer text-slate-400 hover:text-red-600"
                          >
                            <Trash2 className="h-3 w-3" />
                          </button>
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* Change History & Linked Tickets */}
                  <div className="grid gap-3 border-t border-slate-100 pt-3 md:grid-cols-2">
                    <div>
                      <p className="mb-1.5 font-semibold text-slate-800">
                        Historial de Cambios ({selected.change_history.length})
                      </p>
                      {selected.change_history.length === 0 ? (
                        <p className="text-[11px] text-slate-400">Sin cambios registrados.</p>
                      ) : (
                        <div className="space-y-1">
                          {selected.change_history.map((c) => (
                            <div key={c.id} className="rounded-lg bg-slate-50 px-2.5 py-1 text-[11px]">
                              <strong className="font-mono text-violet-700">{c.change_number}</strong>{" "}
                              {c.title} ({c.status})
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                    <div>
                      <p className="mb-1.5 font-semibold text-slate-800">
                        Tickets Vinculados ({selected.linked_tickets.length})
                      </p>
                      {selected.linked_tickets.length === 0 ? (
                        <p className="text-[11px] text-slate-400">Sin tickets vinculados.</p>
                      ) : (
                        <div className="space-y-1">
                          {selected.linked_tickets.map((t) => (
                            <div key={t.id} className="rounded-lg bg-slate-50 px-2.5 py-1 text-[11px]">
                              <strong className="font-mono text-violet-700">{t.ticket_number}</strong>{" "}
                              {t.title} ({t.status_code})
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        </>
      )}

      {tab === "licenses" && (
        <div className="space-y-4">
          <div className="space-y-2 rounded-2xl border border-slate-200 bg-white p-4 text-xs">
            <h3 className="font-semibold text-slate-800">Registrar Pool de Licencias</h3>
            <div className="grid gap-2 md:grid-cols-5">
              <input
                value={lName}
                onChange={(e) => setLName(e.target.value)}
                placeholder="Nombre (ej. Microsoft 365 E3) *"
                className="rounded-xl border border-slate-200 px-3 py-1.5 md:col-span-2"
              />
              <input
                value={lVendor}
                onChange={(e) => setLVendor(e.target.value)}
                placeholder="Fabricante"
                className="rounded-xl border border-slate-200 px-3 py-1.5"
              />
              <input
                type="number"
                min={1}
                value={lSeats}
                onChange={(e) => setLSeats(e.target.value)}
                placeholder="Asientos"
                className="rounded-xl border border-slate-200 px-3 py-1.5"
              />
              <input
                type="date"
                value={lExpires}
                onChange={(e) => setLExpires(e.target.value)}
                className="rounded-xl border border-slate-200 px-3 py-1.5"
                title="Fecha de vencimiento"
              />
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <select
                value={lAssetId}
                onChange={(e) => setLAssetId(e.target.value)}
                className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
              >
                <option value="">Activo CMDB asociado (opcional)</option>
                {assets.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.asset_tag} — {a.name}
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={handleCreateLicense}
                className="gradient-primary cursor-pointer rounded-full px-5 py-1.5 font-semibold text-white"
              >
                Agregar Licencia
              </button>
            </div>
          </div>

          <div className="space-y-3">
            {licenses.map((lic) => (
              <div key={lic.id} className="space-y-2 rounded-2xl border border-slate-200 bg-white p-4 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <span className="font-bold text-slate-900">{lic.name}</span>
                    {lic.vendor && <span className="ml-2 text-slate-500">· {lic.vendor}</span>}
                    <span
                      className={`ml-2 rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${
                        lic.status === "vencida"
                          ? "bg-red-100 text-red-800"
                          : lic.status === "por_vencer"
                          ? "bg-amber-100 text-amber-800"
                          : "bg-emerald-100 text-emerald-800"
                      }`}
                    >
                      {lic.status}
                    </span>
                  </div>
                  <span className="font-semibold text-violet-700">
                    Asientos: {lic.used_seats} / {lic.total_seats} ({lic.available_seats} disponibles)
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <select
                    value={assignUserId}
                    onChange={(e) => setAssignUserId(e.target.value)}
                    className="rounded-xl border border-slate-200 bg-white px-2.5 py-1 text-[11px]"
                  >
                    <option value="">Asignar asiento a usuario...</option>
                    {users.map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.display_name}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    onClick={() => handleAssignSeat(lic.id)}
                    className="cursor-pointer rounded-full bg-slate-900 px-3 py-1 text-[11px] font-semibold text-white"
                  >
                    Asignar asiento
                  </button>
                </div>

                {lic.assignments.length > 0 && (
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    {lic.assignments.map((a) => (
                      <span
                        key={a.id}
                        className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] text-slate-700"
                      >
                        {a.user_name || a.asset_tag}
                        <button
                          type="button"
                          onClick={() => handleReleaseSeat(lic.id, a.id)}
                          className="cursor-pointer text-slate-400 hover:text-red-600"
                          title="Liberar asiento"
                        >
                          ×
                        </button>
                      </span>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
