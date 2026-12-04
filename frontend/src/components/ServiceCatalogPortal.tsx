import { useEffect, useState } from "react";
import { ExternalLink, Laptop, Pencil, Plus, ShieldCheck, Trash2 } from "lucide-react";

interface CatalogItem {
  id: string;
  category_id?: string | null;
  ticket_type?: "incidente" | "solicitud";
  script_template?: string | null;
  name: string;
  description: string | null;
  requires_approval: boolean;
  estimated_sla_label: string;
}

interface SharepointItem {
  id: string;
  title: string;
  url: string;
  description: string | null;
}

export function ServiceCatalogPortal({
  catalogId,
  token,
}: {
  catalogId: string;
  token?: string;
}) {
  const [items, setItems] = useState<CatalogItem[]>([]);
  const [links, setLinks] = useState<SharepointItem[]>([]);
  const [categories, setCategories] = useState<
    Array<{
      id: string;
      name: string;
      parent_id: string | null;
      default_ticket_type: "incidente" | "solicitud";
    }>
  >([]);
  const [message, setMessage] = useState<string | null>(null);
  const [showAddService, setShowAddService] = useState(false);
  const [editingItemId, setEditingItemId] = useState<string | null>(null);
  const [showAddLink, setShowAddLink] = useState(false);
  const [requestingItem, setRequestingItem] = useState<CatalogItem | null>(null);
  const [requestDescription, setRequestDescription] = useState("");

  const [svcName, setSvcName] = useState("");
  const [svcDesc, setSvcDesc] = useState("");
  const [svcSla, setSvcSla] = useState("4 horas");
  const [svcCategoryId, setSvcCategoryId] = useState("");
  const [svcApproval, setSvcApproval] = useState(false);

  const [spTitle, setSpTitle] = useState("");
  const [spUrl, setSpUrl] = useState("");

  const hdr = {
    "Content-Type": "application/json",
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  };

  const loadAll = () => {
    fetch(`/api/v1/catalogs/${catalogId}/items`)
      .then((r) => (r.ok ? r.json() : []))
      .then(setItems);
    fetch(`/api/v1/catalogs/${catalogId}/sharepoint-links`)
      .then((r) => (r.ok ? r.json() : []))
      .then(setLinks);
    fetch(`/api/v1/catalogs/${catalogId}/categories`, { headers: hdr })
      .then((r) => (r.ok ? r.json() : []))
      .then(setCategories);
  };

  useEffect(() => {
    loadAll();
  }, [catalogId]);

  const startEditService = (item: CatalogItem) => {
    setEditingItemId(item.id);
    setSvcName(item.name);
    setSvcDesc(item.description ?? "");
    setSvcSla(item.estimated_sla_label);
    setSvcCategoryId(item.category_id ?? "");
    setSvcApproval(item.requires_approval);
    setShowAddService(true);
  };

  const createOrUpdateService = async () => {
    if (!svcName.trim()) return;
    const url = editingItemId
      ? `/api/v1/catalog-items/${editingItemId}`
      : `/api/v1/catalogs/${catalogId}/items`;
    const method = editingItemId ? "PATCH" : "POST";
    const res = await fetch(url, {
      method,
      headers: hdr,
      body: JSON.stringify({
        category_id: svcCategoryId || null,
        name: svcName.trim(),
        description: svcDesc.trim() || null,
        requires_approval: svcApproval,
        estimated_sla_label: svcSla.trim() || "4 horas",
      }),
    });
    if (res.ok) {
      setSvcName("");
      setSvcDesc("");
      setSvcCategoryId("");
      setEditingItemId(null);
      setShowAddService(false);
      setMessage(editingItemId ? "Servicio actualizado." : "Servicio publicado en el catálogo.");
      loadAll();
    }
  };

  const deleteService = async (itemId: string) => {
    const res = await fetch(`/api/v1/catalog-items/${itemId}`, {
      method: "DELETE",
      headers: hdr,
    });
    if (res.ok) {
      setMessage("Servicio eliminado del catálogo.");
      loadAll();
    }
  };

  const createSharepointLink = async () => {
    if (!spTitle.trim() || !spUrl.trim()) return;
    const res = await fetch(`/api/v1/catalogs/${catalogId}/sharepoint-links`, {
      method: "POST",
      headers: hdr,
      body: JSON.stringify({ title: spTitle.trim(), url: spUrl.trim() }),
    });
    if (res.ok) {
      setSpTitle("");
      setSpUrl("");
      setShowAddLink(false);
      setMessage("Enlace de SharePoint agregado.");
      loadAll();
    }
  };

  const openRequestFlow = (item: CatalogItem) => {
    if (item.script_template) {
      setRequestingItem(item);
      setRequestDescription(item.script_template);
    } else {
      void submitServiceRequest(item, `Solicitud de servicio: ${item.name}`);
    }
  };

  const submitServiceRequest = async (item: CatalogItem, desc: string) => {
    const res = await fetch(`/api/v1/catalog-items/${item.id}/request`, {
      method: "POST",
      headers: hdr,
      body: JSON.stringify({ description: desc.trim() || `Solicitud de servicio: ${item.name}` }),
    });
    if (res.ok) {
      const data = await res.json();
      setRequestingItem(null);
      setRequestDescription("");
      setMessage(
        `Ticket ${data.ticket_number} creado.` +
          (data.approval ? " Se envió correo de aprobación a tu Manager." : "")
      );
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">Catálogo de Servicios</h2>
          <p className="text-xs text-slate-500">
            Solicita servicios del departamento o publica nuevos ítems parametrizables.
          </p>
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => setShowAddLink(!showAddLink)}
            className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <Plus className="h-3.5 w-3.5" />
            Enlace SharePoint
          </button>
          <button
            type="button"
            onClick={() => {
              setEditingItemId(null);
              setSvcName("");
              setSvcDesc("");
              setSvcCategoryId("");
              setSvcApproval(false);
              setShowAddService(!showAddService);
            }}
            className="gradient-primary inline-flex cursor-pointer items-center gap-1.5 rounded-full px-5 py-2 text-xs font-semibold text-white"
          >
            <Plus className="h-3.5 w-3.5" />
            Agregar Servicio
          </button>
        </div>
      </div>

      {message && (
        <div className="rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
          {message}
        </div>
      )}

      {showAddService && (
        <div className="rounded-2xl border border-slate-200 bg-white p-5 space-y-3">
          <div className="flex items-center justify-between">
            <p className="text-sm font-semibold text-slate-900">
              {editingItemId ? "Editar Servicio del Catálogo" : "Nuevo Servicio del Catálogo"}
            </p>
            <button
              type="button"
              onClick={() => {
                setShowAddService(false);
                setEditingItemId(null);
              }}
              className="text-xs text-slate-500 hover:text-slate-800"
            >
              Cancelar
            </button>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <input
              type="text"
              placeholder="Nombre (ej. Solicitud de Laptop)"
              value={svcName}
              onChange={(e) => setSvcName(e.target.value)}
              className="rounded-xl border border-slate-200 px-3.5 py-2 text-xs"
            />
            <input
              type="text"
              placeholder="SLA Estimado (ej. 4 horas / 1 día hábil)"
              value={svcSla}
              onChange={(e) => setSvcSla(e.target.value)}
              className="rounded-xl border border-slate-200 px-3.5 py-2 text-xs"
            />
          </div>
          <input
            type="text"
            placeholder="Descripción corta"
            value={svcDesc}
            onChange={(e) => setSvcDesc(e.target.value)}
            className="w-full rounded-xl border border-slate-200 px-3.5 py-2 text-xs"
          />
          <div>
            <label className="mb-1 block text-[11px] font-medium text-slate-600">
              Categoría / Subcategoría (define por detrás si genera Incidente o Solicitud)
            </label>
            <select
              value={svcCategoryId}
              onChange={(e) => setSvcCategoryId(e.target.value)}
              className="w-full rounded-xl border border-slate-200 px-3.5 py-2 text-xs"
            >
              <option value="">Sin categoría (por defecto Solicitud)</option>
              {categories.map((c) => {
                const parent = c.parent_id
                  ? categories.find((p) => p.id === c.parent_id)?.name
                  : null;
                return (
                  <option key={c.id} value={c.id}>
                    {parent ? `${parent} › ${c.name}` : c.name} (
                    {c.default_ticket_type === "incidente" ? "INC" : "SOL"})
                  </option>
                );
              })}
            </select>
          </div>
          <label className="flex items-center gap-2 text-xs text-slate-700">
            <input
              type="checkbox"
              checked={svcApproval}
              onChange={(e) => setSvcApproval(e.target.checked)}
            />
            Requiere aprobación por correo del Manager (AD)
          </label>
          <button
            type="button"
            onClick={createOrUpdateService}
            className="gradient-primary rounded-full px-5 py-2 text-xs font-semibold text-white"
          >
            {editingItemId ? "Guardar Cambios" : "Publicar Servicio"}
          </button>
        </div>
      )}

      {showAddLink && (
        <div className="rounded-2xl border border-slate-200 bg-white p-5 space-y-3">
          <p className="text-sm font-semibold text-slate-900">Nuevo Enlace de SharePoint</p>
          <div className="grid gap-3 sm:grid-cols-2">
            <input
              type="text"
              placeholder="Título (ej. Manual de VPN)"
              value={spTitle}
              onChange={(e) => setSpTitle(e.target.value)}
              className="rounded-xl border border-slate-200 px-3.5 py-2 text-xs"
            />
            <input
              type="url"
              placeholder="https://empresa.sharepoint.com/..."
              value={spUrl}
              onChange={(e) => setSpUrl(e.target.value)}
              className="rounded-xl border border-slate-200 px-3.5 py-2 text-xs"
            />
          </div>
          <button
            type="button"
            onClick={createSharepointLink}
            className="gradient-primary rounded-full px-5 py-2 text-xs font-semibold text-white"
          >
            Guardar Enlace
          </button>
        </div>
      )}

      {requestingItem && (
        <div className="rounded-2xl border border-violet-200 bg-white p-5 shadow-xs space-y-3">
          <div className="flex items-center justify-between">
            <p className="text-sm font-semibold text-slate-900">
              Información requerida para: <span className="text-violet-700">{requestingItem.name}</span>
            </p>
            <button
              type="button"
              onClick={() => setRequestingItem(null)}
              className="text-xs font-medium text-slate-500 hover:text-slate-800"
            >
              Cancelar
            </button>
          </div>
          <p className="text-xs text-slate-500">
            Completa los datos solicitados en el guión para que el ingeniero pueda atender tu caso más rápido:
          </p>
          <textarea
            rows={5}
            value={requestDescription}
            onChange={(e) => setRequestDescription(e.target.value)}
            className="w-full rounded-xl border border-slate-200 px-3.5 py-2.5 text-xs"
          />
          <button
            type="button"
            onClick={() => submitServiceRequest(requestingItem, requestDescription)}
            className="gradient-primary rounded-full px-5 py-2 text-xs font-semibold text-white"
          >
            Enviar Solicitud / Reporte
          </button>
        </div>
      )}

      {items.length === 0 ? (
        <div className="rounded-3xl border border-dashed border-slate-300 bg-[#FAFAFC] p-10 text-center">
          <p className="text-sm font-semibold text-slate-800">
            Aún no hay servicios publicados en este catálogo
          </p>
          <p className="mt-1 text-xs text-slate-500">
            Haz clic en &ldquo;+ Agregar Servicio&rdquo; arriba para publicar el primero.
          </p>
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-3">
          {items.map((item) => (
            <div
              key={item.id}
              className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs"
            >
              <div>
                <div className="mb-3 flex items-center justify-between">
                  <div className="gradient-primary flex h-9 w-9 items-center justify-center rounded-xl text-white">
                    <Laptop className="h-4 w-4" />
                  </div>
                  <div className="flex items-center gap-1.5">
                    <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-medium text-slate-600">
                      SLA: {item.estimated_sla_label}
                    </span>
                    <button
                      type="button"
                      title="Editar servicio"
                      onClick={() => startEditService(item)}
                      className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                    >
                      <Pencil className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      title="Eliminar servicio"
                      onClick={() => deleteService(item.id)}
                      className="rounded-lg p-1 text-slate-400 hover:bg-red-50 hover:text-red-600"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
                <h3 className="text-sm font-semibold text-slate-900">{item.name}</h3>
                <p className="mt-1 text-xs text-slate-500">{item.description}</p>
                {item.requires_approval && (
                  <p className="mt-2 inline-flex items-center gap-1 text-[11px] font-medium text-violet-700">
                    <ShieldCheck className="h-3.5 w-3.5" />
                    Requiere aprobación de Manager
                  </p>
                )}
              </div>
              <button
                type="button"
                onClick={() => openRequestFlow(item)}
                className="mt-4 w-full cursor-pointer rounded-full border border-slate-200 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50"
              >
                Solicitar Servicio
              </button>
            </div>
          ))}
        </div>
      )}

      {links.length > 0 && (
        <div className="rounded-2xl border border-slate-200 bg-[#FAFAFC] p-5">
          <p className="mb-3 text-xs font-semibold uppercase tracking-wide text-slate-500">
            Guías y Documentación en SharePoint
          </p>
          <div className="flex flex-wrap gap-2.5">
            {links.map((l) => (
              <a
                key={l.id}
                href={l.url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-white px-4 py-1.5 text-xs font-medium text-slate-700 hover:border-violet-400"
              >
                <ExternalLink className="h-3.5 w-3.5 text-violet-600" />
                {l.title}
              </a>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
