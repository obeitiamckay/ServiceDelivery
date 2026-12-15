import { useEffect, useMemo, useRef, useState } from "react";
import {
  ChevronRight,
  ExternalLink,
  ImagePlus,
  LayoutGrid,
  List,
  Loader2,
  Paperclip,
  Pencil,
  Plus,
  Search,
  ShieldCheck,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import type { AttachmentPolicy, CurrentUserProfile } from "../App";
import { CatalogVisualTile, getCatalogPreset } from "../lib/catalogIcons";
import { CatalogVisualPicker, type CatalogVisualValue } from "./CatalogVisualPicker";

interface CatalogItem {
  id: string;
  category_id?: string | null;
  category_name?: string | null;
  parent_category_name?: string | null;
  default_support_group_name?: string | null;
  ticket_type?: "incidente" | "solicitud";
  script_template?: string | null;
  name: string;
  description: string | null;
  icon_name?: string;
  image_media_id?: string | null;
  image_url?: string | null;
  visual_style?: "icon" | "banner";
  accent_color?: string | null;
  requires_approval: boolean;
  estimated_sla_label: string;
}

interface SharepointItem {
  id: string;
  title: string;
  url: string;
  description: string | null;
}

const DEFAULT_ALLOWED_EXT = [
  "png",
  "jpg",
  "jpeg",
  "webp",
  "gif",
  "pdf",
  "txt",
  "csv",
  "docx",
  "xlsx",
  "mp4",
  "webm",
];
const DEFAULT_BLOCKED_EXT = [
  "exe",
  "msi",
  "bat",
  "cmd",
  "ps1",
  "sh",
  "js",
  "vbs",
  "html",
  "htm",
  "svg",
  "php",
  "jar",
  "scr",
];

const EMPTY_VISUAL: CatalogVisualValue = {
  icon_name: "laptop",
  image_media_id: null,
  image_url: null,
  visual_style: "icon",
  accent_color: "#4f46e5",
};

export function ServiceCatalogPortal({
  catalogId,
  token,
  currentUser,
  canManage = false,
  showSlaBadge = false,
  attachmentPolicy,
}: {
  catalogId: string;
  token?: string;
  currentUser?: CurrentUserProfile | null;
  canManage?: boolean;
  showSlaBadge?: boolean;
  attachmentPolicy?: AttachmentPolicy;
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
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [showAddService, setShowAddService] = useState(false);
  const [editingItemId, setEditingItemId] = useState<string | null>(null);
  const [showAddLink, setShowAddLink] = useState(false);
  const [autoAssigning, setAutoAssigning] = useState(false);

  // Compact navigation & filtering for 15-25+ services
  const [searchQuery, setSearchQuery] = useState("");
  const [activeGroup, setActiveGroup] = useState<string>("__ALL__");
  const [viewMode, setViewMode] = useState<"grid" | "list">("grid");

  // Simple end-user request modal state
  const [requestingItem, setRequestingItem] = useState<CatalogItem | null>(null);
  const [requestDescription, setRequestDescription] = useState("");
  const [attachedFiles, setAttachedFiles] = useState<File[]>([]);
  const [fileError, setFileError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [isDragging, setIsDragging] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [svcName, setSvcName] = useState("");
  const [svcDesc, setSvcDesc] = useState("");
  const [svcSla, setSvcSla] = useState("4 horas");
  const [svcCategoryId, setSvcCategoryId] = useState("");
  const [svcApproval, setSvcApproval] = useState(false);
  const [svcVisual, setSvcVisual] = useState<CatalogVisualValue>(EMPTY_VISUAL);

  const [spTitle, setSpTitle] = useState("");
  const [spUrl, setSpUrl] = useState("");

  const maxFileMb = attachmentPolicy?.max_file_mb ?? 10;
  const maxFiles = attachmentPolicy?.max_files_per_request ?? 5;
  const allowedExt = (attachmentPolicy?.allowed_extensions ?? DEFAULT_ALLOWED_EXT).map((e) =>
    e.toLowerCase().replace(/^\./, "")
  );
  const blockedExt = (attachmentPolicy?.blocked_extensions ?? DEFAULT_BLOCKED_EXT).map((e) =>
    e.toLowerCase().replace(/^\./, "")
  );

  const authOnlyHdr: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
  const hdr: Record<string, string> = {
    "Content-Type": "application/json",
    ...authOnlyHdr,
  };

  const loadAll = () => {
    fetch(`/api/v1/catalogs/${catalogId}/items`, { headers: authOnlyHdr })
      .then((r) => (r.ok ? r.json() : []))
      .then(setItems);
    fetch(`/api/v1/catalogs/${catalogId}/sharepoint-links`, { headers: authOnlyHdr })
      .then((r) => (r.ok ? r.json() : []))
      .then(setLinks);
    if (canManage) {
      fetch(`/api/v1/catalogs/${catalogId}/categories`, { headers: hdr })
        .then((r) => (r.ok ? r.json() : []))
        .then(setCategories);
    }
  };

  useEffect(() => {
    loadAll();
  }, [catalogId, canManage, token]);

  // Build parent category filter tabs automatically from available services
  const categoryGroups = useMemo(() => {
    const counts = new Map<string, number>();
    for (const item of items) {
      const grp = item.parent_category_name || item.category_name || "General";
      counts.set(grp, (counts.get(grp) || 0) + 1);
    }
    return Array.from(counts.entries())
      .map(([label, count]) => ({ label, count }))
      .sort((a, b) => b.count - a.count || a.label.localeCompare(b.label, "es"));
  }, [items]);

  const filteredItems = useMemo(() => {
    const q = searchQuery
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase()
      .trim();

    return items.filter((item) => {
      const grp = item.parent_category_name || item.category_name || "General";
      if (activeGroup !== "__ALL__" && grp !== activeGroup) return false;
      if (!q) return true;
      const hay = [
        item.name,
        item.description,
        item.category_name,
        item.parent_category_name,
        item.default_support_group_name,
      ]
        .filter(Boolean)
        .join(" ")
        .normalize("NFD")
        .replace(/[\u0300-\u036f]/g, "")
        .toLowerCase();
      return hay.includes(q);
    });
  }, [items, activeGroup, searchQuery]);

  const startEditService = (item: CatalogItem) => {
    const preset = getCatalogPreset(
      item.icon_name,
      item.name,
      item.category_name,
      item.parent_category_name
    );
    setEditingItemId(item.id);
    setSvcName(item.name);
    setSvcDesc(item.description ?? "");
    setSvcSla(item.estimated_sla_label);
    setSvcCategoryId(item.category_id ?? "");
    setSvcApproval(item.requires_approval);
    setSvcVisual({
      icon_name: item.icon_name || preset.icon_name,
      image_media_id: item.image_media_id ?? null,
      image_url: item.image_url ?? null,
      visual_style: item.visual_style === "banner" ? "banner" : "icon",
      accent_color: item.accent_color || preset.accent_color,
    });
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
        icon_name: svcVisual.icon_name || "laptop",
        image_media_id: svcVisual.image_media_id,
        visual_style: svcVisual.visual_style,
        accent_color: svcVisual.accent_color || null,
        requires_approval: svcApproval,
        estimated_sla_label: svcSla.trim() || "4 horas",
      }),
    });
    if (res.ok) {
      setSvcName("");
      setSvcDesc("");
      setSvcCategoryId("");
      setSvcVisual(EMPTY_VISUAL);
      setEditingItemId(null);
      setShowAddService(false);
      setMessage(editingItemId ? "Servicio actualizado." : "Servicio publicado en el catálogo.");
      loadAll();
    } else {
      const err = await res.json().catch(() => ({}));
      setErrorMsg(err.detail || "No se pudo guardar el servicio.");
    }
  };

  const handleAutoAssignVisuals = async () => {
    setAutoAssigning(true);
    setErrorMsg(null);
    setMessage(null);
    try {
      const res = await fetch(`/api/v1/catalogs/${catalogId}/items/auto-assign-visuals`, {
        method: "POST",
        headers: hdr,
        body: JSON.stringify({ download_iconify: true, overwrite_existing: false }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || "No se pudo ejecutar la auto-asignación visual.");
      }
      const data = await res.json();
      setMessage(
        `Íconos asignados automáticamente a ${data.updated_items} de ${data.total_items} servicios` +
          (data.cached_iconify_svgs > 0
            ? ` (${data.cached_iconify_svgs} íconos a color descargados y guardados localmente).`
            : " usando la galería local.")
      );
      loadAll();
    } catch (e) {
      setErrorMsg(e instanceof Error ? e.message : "Error auto-asignando íconos");
    } finally {
      setAutoAssigning(false);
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
    setRequestingItem(item);
    setRequestDescription(item.script_template || "");
    setAttachedFiles([]);
    setFileError(null);
    setErrorMsg(null);
  };

  const addValidatedFiles = (incoming: FileList | File[]) => {
    setFileError(null);
    const list = Array.from(incoming);
    const next = [...attachedFiles];
    const errors: string[] = [];

    for (const f of list) {
      if (next.length >= maxFiles) {
        errors.push(`Máximo ${maxFiles} archivos por solicitud.`);
        break;
      }
      const ext = f.name.includes(".") ? f.name.split(".").pop()!.toLowerCase() : "";
      if (!ext || blockedExt.includes(ext) || !allowedExt.includes(ext)) {
        errors.push(`"${f.name}": extensión .${ext || "?"} no permitida.`);
        continue;
      }
      if (f.size > maxFileMb * 1024 * 1024) {
        errors.push(`"${f.name}": excede el tamaño máximo de ${maxFileMb} MB.`);
        continue;
      }
      next.push(f);
    }

    setAttachedFiles(next);
    if (errors.length > 0) setFileError(errors.join(" "));
  };

  const handlePaste = (e: React.ClipboardEvent) => {
    const pasted: File[] = [];
    for (const item of Array.from(e.clipboardData.items)) {
      if (item.kind === "file") {
        const f = item.getAsFile();
        if (f) {
          const named =
            f.name && f.name.includes(".")
              ? f
              : new File([f], `captura_${Date.now()}.png`, { type: f.type || "image/png" });
          pasted.push(named);
        }
      }
    }
    if (pasted.length > 0) {
      e.preventDefault();
      addValidatedFiles(pasted);
    }
  };

  const submitServiceRequest = async () => {
    if (!requestingItem) return;
    if (!requestDescription.trim()) {
      setFileError("Por favor describe tu solicitud o incidente antes de enviar.");
      return;
    }
    setSubmitting(true);
    setFileError(null);
    setErrorMsg(null);
    try {
      const res = await fetch(`/api/v1/catalog-items/${requestingItem.id}/request`, {
        method: "POST",
        headers: hdr,
        body: JSON.stringify({ description: requestDescription.trim() }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || "No se pudo crear la solicitud.");
      }
      const data = await res.json();
      const ticketId = data.id || data.ticket_id;

      const uploadWarnings: string[] = [];
      if (ticketId && attachedFiles.length > 0) {
        for (const f of attachedFiles) {
          const form = new FormData();
          form.append("file", f);
          const up = await fetch(`/api/v1/tickets/${ticketId}/attachments`, {
            method: "POST",
            headers: authOnlyHdr,
            body: form,
          });
          if (!up.ok) {
            const err = await up.json().catch(() => ({}));
            uploadWarnings.push(`${f.name}: ${err.detail || "error al adjuntar"}`);
          }
        }
      }

      setRequestingItem(null);
      setRequestDescription("");
      setAttachedFiles([]);
      setMessage(
        `Ticket ${data.ticket_number} creado correctamente.` +
          (attachedFiles.length > 0
            ? ` Evidencias adjuntas: ${attachedFiles.length - uploadWarnings.length}/${attachedFiles.length}.`
            : "") +
          (data.approval ? " Se envió solicitud de aprobación a tu Manager." : "")
      );
      if (uploadWarnings.length > 0) {
        setErrorMsg(`Algunos adjuntos no pudieron subirse: ${uploadWarnings.join("; ")}`);
      }
    } catch (e) {
      setFileError(e instanceof Error ? e.message : "Error enviando la solicitud");
    } finally {
      setSubmitting(false);
    }
  };

  const selectedCatLabel = useMemo(() => {
    const found = categories.find((c) => c.id === svcCategoryId);
    return found?.name;
  }, [categories, svcCategoryId]);

  return (
    <div className="space-y-4">
      {/* Compact Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">Catálogo de Servicios</h2>
          <p className="text-xs text-slate-500">
            {canManage
              ? "Haz clic en cualquier servicio para probar una solicitud o edita su ícono, imagen y categoría."
              : "Haz clic en el servicio que necesitas, describe tu caso y adjunta capturas si aplica."}
          </p>
        </div>
        {canManage && (
          <div className="flex flex-wrap items-center gap-2">
            {items.length > 0 && (
              <button
                type="button"
                disabled={autoAssigning}
                onClick={handleAutoAssignVisuals}
                title="Empareja y guarda localmente íconos a color según el nombre y categoría de cada servicio sin imagen"
                className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-violet-200 bg-violet-50 px-3.5 py-1.5 text-xs font-semibold text-violet-700 hover:bg-violet-100 disabled:opacity-50"
              >
                {autoAssigning ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Sparkles className="h-3.5 w-3.5" />
                )}
                {autoAssigning ? "Asignando..." : "Auto-asignar íconos"}
              </button>
            )}
            <button
              type="button"
              onClick={() => setShowAddLink(!showAddLink)}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-slate-200 bg-white px-3.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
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
                setSvcVisual(EMPTY_VISUAL);
                setShowAddService(!showAddService);
              }}
              className="gradient-primary inline-flex cursor-pointer items-center gap-1.5 rounded-full px-4 py-1.5 text-xs font-semibold text-white"
            >
              <Plus className="h-3.5 w-3.5" />
              Agregar Servicio
            </button>
          </div>
        )}
      </div>

      {message && (
        <div className="flex items-center justify-between gap-2 rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-medium text-emerald-800">
          <span>{message}</span>
          <button
            type="button"
            onClick={() => setMessage(null)}
            className="cursor-pointer text-emerald-600 hover:text-emerald-900"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}
      {errorMsg && (
        <div className="flex items-center justify-between gap-2 rounded-2xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-800">
          <span>{errorMsg}</span>
          <button
            type="button"
            onClick={() => setErrorMsg(null)}
            className="cursor-pointer text-amber-600 hover:text-amber-900"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* Admin Add / Edit Service Form with Visual Picker */}
      {canManage && showAddService && (
        <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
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
              className="cursor-pointer text-xs text-slate-500 hover:text-slate-800"
            >
              Cancelar
            </button>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <input
              type="text"
              placeholder="Nombre (ej. Solicitud de Laptop o Falla Impresora Zebra)"
              value={svcName}
              onChange={(e) => setSvcName(e.target.value)}
              className="rounded-xl border border-slate-200 px-3.5 py-2 text-xs"
            />
            <input
              type="text"
              placeholder="SLA Estimado interno (ej. 4 horas)"
              value={svcSla}
              onChange={(e) => setSvcSla(e.target.value)}
              className="rounded-xl border border-slate-200 px-3.5 py-2 text-xs"
            />
          </div>
          <input
            type="text"
            placeholder="Descripción corta para el usuario"
            value={svcDesc}
            onChange={(e) => setSvcDesc(e.target.value)}
            className="w-full rounded-xl border border-slate-200 px-3.5 py-2 text-xs"
          />
          <div>
            <label className="mb-1 block text-[11px] font-medium text-slate-600">
              Categoría / Subcategoría vinculada (define internamente INC/SOL, SLA y grupo en el catálogo)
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

          <CatalogVisualPicker
            value={svcVisual}
            onChange={setSvcVisual}
            catalogId={catalogId}
            token={token}
            serviceNameHint={svcName}
            categoryNameHint={selectedCatLabel}
          />

          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-700">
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
              className="gradient-primary cursor-pointer rounded-full px-5 py-2 text-xs font-semibold text-white"
            >
              {editingItemId ? "Guardar Cambios" : "Publicar Servicio"}
            </button>
          </div>
        </div>
      )}

      {canManage && showAddLink && (
        <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4">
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
            className="gradient-primary cursor-pointer rounded-full px-5 py-1.5 text-xs font-semibold text-white"
          >
            Guardar Enlace
          </button>
        </div>
      )}

      {/* Compact Search + Category Pills + View Toggle (optimized for 15-25 services) */}
      {items.length > 0 && (
        <div className="space-y-2.5 rounded-2xl border border-slate-200/80 bg-white p-3 shadow-2xs">
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative min-w-[220px] flex-1">
              <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-slate-400" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="¿Qué necesitas? Ej: impresora, correo, contraseña, laptop, bodega..."
                className="w-full rounded-xl border border-slate-200 bg-slate-50/70 py-2 pl-9 pr-8 text-xs text-slate-800 placeholder:text-slate-400 focus:border-violet-400 focus:bg-white focus:outline-none"
              />
              {searchQuery && (
                <button
                  type="button"
                  onClick={() => setSearchQuery("")}
                  className="absolute right-2.5 top-2 cursor-pointer rounded-full p-0.5 text-slate-400 hover:bg-slate-200 hover:text-slate-700"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>

            <div className="inline-flex items-center rounded-xl border border-slate-200 bg-slate-50 p-0.5 text-[11px]">
              <button
                type="button"
                onClick={() => setViewMode("grid")}
                title="Vista mosaico compacto"
                className={`inline-flex cursor-pointer items-center gap-1 rounded-lg px-2.5 py-1 font-semibold transition ${
                  viewMode === "grid"
                    ? "bg-white text-violet-700 shadow-2xs"
                    : "text-slate-500 hover:text-slate-800"
                }`}
              >
                <LayoutGrid className="h-3.5 w-3.5" />
                Mosaico
              </button>
              <button
                type="button"
                onClick={() => setViewMode("list")}
                title="Vista lista rápida"
                className={`inline-flex cursor-pointer items-center gap-1 rounded-lg px-2.5 py-1 font-semibold transition ${
                  viewMode === "list"
                    ? "bg-white text-violet-700 shadow-2xs"
                    : "text-slate-500 hover:text-slate-800"
                }`}
              >
                <List className="h-3.5 w-3.5" />
                Lista
              </button>
            </div>
          </div>

          {categoryGroups.length > 1 && (
            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                onClick={() => setActiveGroup("__ALL__")}
                className={`cursor-pointer rounded-full px-3 py-1 text-[11px] font-semibold transition ${
                  activeGroup === "__ALL__"
                    ? "bg-slate-900 text-white"
                    : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                }`}
              >
                Todos ({items.length})
              </button>
              {categoryGroups.map((g) => (
                <button
                  key={g.label}
                  type="button"
                  onClick={() => setActiveGroup(g.label)}
                  className={`cursor-pointer rounded-full px-3 py-1 text-[11px] font-semibold transition ${
                    activeGroup === g.label
                      ? "bg-violet-600 text-white"
                      : "bg-slate-100 text-slate-600 hover:bg-violet-50 hover:text-violet-700"
                  }`}
                >
                  {g.label} <span className="opacity-75">({g.count})</span>
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Simple End-User Request Modal (Description + Multiple Evidence Photos + Pre-filled AD info) */}
      {requestingItem && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-xs"
          onPaste={handlePaste}
        >
          <div className="w-full max-w-xl rounded-3xl border border-slate-200 bg-white p-6 shadow-xl">
            <div className="mb-4 flex items-start justify-between gap-3">
              <div className="flex items-start gap-3">
                {requestingItem.visual_style === "banner" && requestingItem.image_url ? (
                  <img
                    src={requestingItem.image_url}
                    alt={requestingItem.name}
                    className="h-12 w-16 shrink-0 rounded-xl border border-slate-200 object-cover"
                  />
                ) : (
                  <CatalogVisualTile
                    iconName={requestingItem.icon_name}
                    imageUrl={requestingItem.image_url}
                    accentColor={requestingItem.accent_color}
                    fallbackName={requestingItem.name}
                    categoryName={requestingItem.category_name}
                    parentCategoryName={requestingItem.parent_category_name}
                    size="lg"
                  />
                )}
                <div>
                  <p className="text-[11px] font-semibold uppercase tracking-wide text-violet-600">
                    Nueva Solicitud de Servicio
                  </p>
                  <h3 className="text-base font-bold text-slate-900">{requestingItem.name}</h3>
                  {requestingItem.description && (
                    <p className="mt-0.5 text-xs text-slate-500">{requestingItem.description}</p>
                  )}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setRequestingItem(null)}
                className="cursor-pointer rounded-full p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {currentUser && (
              <div className="mb-4 grid gap-2 rounded-2xl border border-slate-100 bg-[#FAFAFC] p-3 text-[11px] text-slate-600 sm:grid-cols-2">
                <div>
                  <span className="text-slate-400">Solicitante:</span>{" "}
                  <strong className="text-slate-800">{currentUser.display_name}</strong>
                </div>
                <div className="truncate">
                  <span className="text-slate-400">Correo:</span>{" "}
                  <strong className="text-slate-800">{currentUser.email || currentUser.upn}</strong>
                </div>
                {currentUser.department && (
                  <div>
                    <span className="text-slate-400">Departamento:</span>{" "}
                    <strong className="text-slate-800">{currentUser.department}</strong>
                  </div>
                )}
                {(currentUser.location || currentUser.ip_phone) && (
                  <div>
                    <span className="text-slate-400">Oficina / Tel. IP:</span>{" "}
                    <strong className="text-slate-800">
                      {[currentUser.location, currentUser.ip_phone].filter(Boolean).join(" · ")}
                    </strong>
                  </div>
                )}
              </div>
            )}

            <div className="space-y-4">
              <div>
                <label className="mb-1.5 block text-xs font-semibold text-slate-800">
                  Describe qué necesitas o qué está ocurriendo <span className="text-rose-500">*</span>
                </label>
                <textarea
                  rows={4}
                  value={requestDescription}
                  onChange={(e) => setRequestDescription(e.target.value)}
                  placeholder="Ej. Detalla el problema, mensaje de error, equipo afectado o acceso que requieres..."
                  className="w-full rounded-2xl border border-slate-200 px-3.5 py-2.5 text-xs focus:border-violet-400 focus:outline-none"
                />
              </div>

              <div>
                <label className="mb-1.5 block text-xs font-semibold text-slate-800">
                  Evidencias / Fotos (opcional — hasta {maxFiles} archivos, máx. {maxFileMb} MB c/u)
                </label>
                <div
                  onDragOver={(e) => {
                    e.preventDefault();
                    setIsDragging(true);
                  }}
                  onDragLeave={() => setIsDragging(false)}
                  onDrop={(e) => {
                    e.preventDefault();
                    setIsDragging(false);
                    if (e.dataTransfer.files?.length) addValidatedFiles(e.dataTransfer.files);
                  }}
                  onClick={() => fileInputRef.current?.click()}
                  className={`flex cursor-pointer flex-col items-center justify-center rounded-2xl border-2 border-dashed px-4 py-4 text-center transition ${
                    isDragging
                      ? "border-violet-500 bg-violet-50"
                      : "border-slate-200 bg-slate-50/70 hover:border-violet-300"
                  }`}
                >
                  <ImagePlus className="mb-1.5 h-5 w-5 text-violet-600" />
                  <p className="text-xs font-medium text-slate-700">
                    Haz clic para seleccionar fotos, arrástralas aquí o pega una captura con{" "}
                    <kbd className="rounded bg-white px-1.5 py-0.5 font-mono text-[10px] shadow-2xs">
                      Ctrl+V
                    </kbd>
                  </p>
                  <p className="mt-1 text-[10px] text-slate-400">
                    Formatos permitidos: {allowedExt.join(", ")}
                  </p>
                  <input
                    ref={fileInputRef}
                    type="file"
                    multiple
                    accept={allowedExt.map((e) => `.${e}`).join(",")}
                    onChange={(e) => {
                      if (e.target.files?.length) addValidatedFiles(e.target.files);
                      e.target.value = "";
                    }}
                    className="hidden"
                  />
                </div>

                {attachedFiles.length > 0 && (
                  <div className="mt-2.5 flex flex-wrap gap-2">
                    {attachedFiles.map((f, idx) => (
                      <div
                        key={`${f.name}-${idx}`}
                        className="inline-flex items-center gap-1.5 rounded-full border border-violet-200 bg-violet-50 px-3 py-1 text-[11px] text-violet-900"
                      >
                        <Paperclip className="h-3 w-3 text-violet-600" />
                        <span className="max-w-[160px] truncate">{f.name}</span>
                        <span className="text-[10px] text-violet-500">
                          ({(f.size / 1024).toFixed(0)} KB)
                        </span>
                        <button
                          type="button"
                          onClick={() =>
                            setAttachedFiles((prev) => prev.filter((_, i) => i !== idx))
                          }
                          className="cursor-pointer text-violet-500 hover:text-rose-600"
                        >
                          <X className="h-3 w-3" />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {fileError && (
                <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
                  {fileError}
                </div>
              )}

              <div className="flex items-center justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setRequestingItem(null)}
                  className="cursor-pointer rounded-full border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-50"
                >
                  Cancelar
                </button>
                <button
                  type="button"
                  disabled={submitting || !requestDescription.trim()}
                  onClick={submitServiceRequest}
                  className="gradient-primary cursor-pointer rounded-full px-6 py-2 text-xs font-semibold text-white disabled:opacity-50"
                >
                  {submitting ? "Enviando..." : "Enviar Solicitud"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Catalog Content: Empty State / Compact 4-Column Tiles / Quick List */}
      {items.length === 0 ? (
        <div className="rounded-3xl border border-dashed border-slate-300 bg-[#FAFAFC] p-10 text-center">
          <p className="text-sm font-semibold text-slate-800">
            Aún no hay servicios publicados en este catálogo
          </p>
          {canManage && (
            <p className="mt-1 text-xs text-slate-500">
              Haz clic en &ldquo;+ Agregar Servicio&rdquo; arriba para publicar el primero.
            </p>
          )}
        </div>
      ) : filteredItems.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-300 bg-slate-50/70 p-8 text-center">
          <p className="text-xs font-semibold text-slate-700">
            No encontramos servicios que coincidan con &ldquo;{searchQuery}&rdquo;.
          </p>
          <button
            type="button"
            onClick={() => {
              setSearchQuery("");
              setActiveGroup("__ALL__");
            }}
            className="mt-2 cursor-pointer text-xs font-semibold text-violet-600 hover:underline"
          >
            Mostrar todos los servicios ({items.length})
          </button>
        </div>
      ) : viewMode === "grid" ? (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          {filteredItems.map((item) => {
            const isBanner = item.visual_style === "banner" && Boolean(item.image_url);
            const preset = getCatalogPreset(
              item.icon_name,
              item.name,
              item.category_name,
              item.parent_category_name
            );
            const accent = item.accent_color || preset.accent_color;
            const groupBadge = item.parent_category_name || item.category_name;

            return (
              <div
                key={item.id}
                role="button"
                tabIndex={0}
                onClick={() => openRequestFlow(item)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    openRequestFlow(item);
                  }
                }}
                className="group relative flex cursor-pointer flex-col overflow-hidden rounded-2xl border border-slate-200/90 bg-white shadow-2xs transition-all duration-150 hover:-translate-y-0.5 hover:border-violet-300 hover:shadow-md focus:outline-none focus:ring-2 focus:ring-violet-400"
              >
                {/* Top Photo Banner when visual_style === "banner" */}
                {isBanner && item.image_url && (
                  <div className="relative h-24 w-full overflow-hidden bg-slate-100">
                    <img
                      src={item.image_url}
                      alt={item.name}
                      className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-105"
                      loading="lazy"
                    />
                    <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-slate-900/45 via-transparent to-transparent" />
                    {groupBadge && (
                      <span className="absolute bottom-2 left-2.5 rounded-full bg-white/90 px-2 py-0.5 text-[10px] font-semibold text-slate-800 backdrop-blur-xs">
                        {groupBadge}
                      </span>
                    )}
                    {canManage && (
                      <div className="absolute right-2 top-2 flex items-center gap-1 opacity-90 transition group-hover:opacity-100">
                        <button
                          type="button"
                          title="Editar servicio e imagen"
                          onClick={(e) => {
                            e.stopPropagation();
                            startEditService(item);
                          }}
                          className="cursor-pointer rounded-lg bg-white/90 p-1 text-slate-600 shadow-xs hover:bg-white hover:text-violet-700"
                        >
                          <Pencil className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          title="Eliminar servicio"
                          onClick={(e) => {
                            e.stopPropagation();
                            deleteService(item.id);
                          }}
                          className="cursor-pointer rounded-lg bg-white/90 p-1 text-slate-600 shadow-xs hover:bg-red-50 hover:text-red-600"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </div>
                    )}
                  </div>
                )}

                <div className="flex flex-1 flex-col justify-between p-3.5">
                  <div className="flex items-start gap-3">
                    {!isBanner && (
                      <CatalogVisualTile
                        iconName={item.icon_name}
                        imageUrl={item.image_url}
                        accentColor={accent}
                        fallbackName={item.name}
                        categoryName={item.category_name}
                        parentCategoryName={item.parent_category_name}
                      />
                    )}
                    <div className="min-w-0 flex-1">
                      <div className="flex items-start justify-between gap-1.5">
                        <h3 className="line-clamp-2 text-[13px] font-semibold leading-snug text-slate-900 group-hover:text-violet-700">
                          {item.name}
                        </h3>
                        {!isBanner && canManage ? (
                          <div className="flex shrink-0 items-center gap-0.5 opacity-60 transition group-hover:opacity-100">
                            <button
                              type="button"
                              title="Editar servicio e ícono"
                              onClick={(e) => {
                                e.stopPropagation();
                                startEditService(item);
                              }}
                              className="cursor-pointer rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-violet-700"
                            >
                              <Pencil className="h-3 w-3" />
                            </button>
                            <button
                              type="button"
                              title="Eliminar servicio"
                              onClick={(e) => {
                                e.stopPropagation();
                                deleteService(item.id);
                              }}
                              className="cursor-pointer rounded-md p-1 text-slate-400 hover:bg-red-50 hover:text-red-600"
                            >
                              <Trash2 className="h-3 w-3" />
                            </button>
                          </div>
                        ) : (
                          <ChevronRight className="mt-0.5 h-4 w-4 shrink-0 text-slate-300 transition-transform group-hover:translate-x-0.5 group-hover:text-violet-600" />
                        )}
                      </div>

                      {item.description && (
                        <p
                          title={item.description}
                          className="mt-1 line-clamp-2 text-[11px] leading-relaxed text-slate-500"
                        >
                          {item.description}
                        </p>
                      )}
                    </div>
                  </div>

                  {/* Compact bottom tags (approval, staff metadata) */}
                  {(item.requires_approval || showSlaBadge || canManage || currentUser?.is_staff) && (
                    <div className="mt-2.5 flex flex-wrap items-center gap-1 border-t border-slate-100 pt-2 text-[10px]">
                      {item.requires_approval && (
                        <span className="inline-flex items-center gap-0.5 rounded-full bg-violet-50 px-2 py-0.5 font-medium text-violet-700">
                          <ShieldCheck className="h-3 w-3" />
                          Aprobación
                        </span>
                      )}
                      {showSlaBadge && (
                        <span className="rounded-full bg-slate-100 px-2 py-0.5 font-medium text-slate-600">
                          {item.estimated_sla_label}
                        </span>
                      )}
                      {(canManage || currentUser?.is_staff) && (
                        <>
                          <span className="rounded-full bg-slate-100 px-1.5 py-0.5 font-mono font-bold text-slate-700">
                            {item.ticket_type === "incidente" ? "INC" : "SOL"}
                          </span>
                          {item.default_support_group_name && (
                            <span className="truncate rounded-full bg-indigo-50 px-2 py-0.5 font-medium text-indigo-700">
                              {item.default_support_group_name}
                            </span>
                          )}
                        </>
                      )}
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        /* Ultra-Compact Quick List View */
        <div className="divide-y divide-slate-100 overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xs">
          {filteredItems.map((item) => {
            const preset = getCatalogPreset(
              item.icon_name,
              item.name,
              item.category_name,
              item.parent_category_name
            );
            const accent = item.accent_color || preset.accent_color;
            return (
              <div
                key={item.id}
                role="button"
                tabIndex={0}
                onClick={() => openRequestFlow(item)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    openRequestFlow(item);
                  }
                }}
                className="group flex cursor-pointer items-center justify-between gap-3 px-3.5 py-2.5 transition hover:bg-violet-50/40"
              >
                <div className="flex min-w-0 flex-1 items-center gap-3">
                  {item.visual_style === "banner" && item.image_url ? (
                    <img
                      src={item.image_url}
                      alt={item.name}
                      className="h-8 w-12 shrink-0 rounded-lg border border-slate-200 object-cover"
                      loading="lazy"
                    />
                  ) : (
                    <CatalogVisualTile
                      iconName={item.icon_name}
                      imageUrl={item.image_url}
                      accentColor={accent}
                      fallbackName={item.name}
                      categoryName={item.category_name}
                      parentCategoryName={item.parent_category_name}
                      size="sm"
                    />
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="truncate text-xs font-semibold text-slate-900 group-hover:text-violet-700">
                        {item.name}
                      </span>
                      {(item.parent_category_name || item.category_name) && (
                        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-600">
                          {item.parent_category_name || item.category_name}
                        </span>
                      )}
                      {item.requires_approval && (
                        <span className="inline-flex items-center gap-0.5 rounded-full bg-violet-50 px-2 py-0.5 text-[10px] font-medium text-violet-700">
                          <ShieldCheck className="h-2.5 w-2.5" />
                          Aprobación
                        </span>
                      )}
                    </div>
                    {item.description && (
                      <p className="truncate text-[11px] text-slate-500">{item.description}</p>
                    )}
                  </div>
                </div>

                <div className="flex shrink-0 items-center gap-1.5">
                  {(canManage || currentUser?.is_staff) && (
                    <span className="hidden rounded-full bg-slate-100 px-2 py-0.5 font-mono text-[10px] font-bold text-slate-700 sm:inline">
                      {item.ticket_type === "incidente" ? "INC" : "SOL"}
                    </span>
                  )}
                  {canManage && (
                    <>
                      <button
                        type="button"
                        title="Editar servicio"
                        onClick={(e) => {
                          e.stopPropagation();
                          startEditService(item);
                        }}
                        className="cursor-pointer rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-violet-700"
                      >
                        <Pencil className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        title="Eliminar servicio"
                        onClick={(e) => {
                          e.stopPropagation();
                          deleteService(item.id);
                        }}
                        className="cursor-pointer rounded-md p-1 text-slate-400 hover:bg-red-50 hover:text-red-600"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </>
                  )}
                  <ChevronRight className="h-4 w-4 text-slate-300 transition-transform group-hover:translate-x-0.5 group-hover:text-violet-600" />
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Compact SharePoint Links Footer Strip */}
      {links.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-2xl border border-slate-200 bg-[#FAFAFC] px-4 py-3">
          <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Guías SharePoint:
          </span>
          {links.map((l) => (
            <a
              key={l.id}
              href={l.url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-white px-3 py-1 text-[11px] font-medium text-slate-700 transition hover:border-violet-400 hover:text-violet-700"
            >
              <ExternalLink className="h-3 w-3 text-violet-600" />
              {l.title}
            </a>
          ))}
        </div>
      )}
    </div>
  );
}
