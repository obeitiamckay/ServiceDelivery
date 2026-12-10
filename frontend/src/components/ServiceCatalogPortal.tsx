import { useEffect, useRef, useState } from "react";
import {
  ExternalLink,
  ImagePlus,
  Laptop,
  Paperclip,
  Pencil,
  Plus,
  ShieldCheck,
  Trash2,
  X,
} from "lucide-react";
import type { AttachmentPolicy, CurrentUserProfile } from "../App";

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
    if (canManage) {
      fetch(`/api/v1/catalogs/${catalogId}/categories`, { headers: hdr })
        .then((r) => (r.ok ? r.json() : []))
        .then(setCategories);
    }
  };

  useEffect(() => {
    loadAll();
  }, [catalogId, canManage]);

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

      // Upload attached evidence files one by one
      const uploadWarnings: string[] = [];
      if (ticketId && attachedFiles.length > 0) {
        for (const f of attachedFiles) {
          const form = new FormData();
          form.append("file", f);
          const up = await fetch(`/api/v1/tickets/${ticketId}/attachments`, {
            method: "POST",
            headers: token ? { Authorization: `Bearer ${token}` } : {},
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

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">Catálogo de Servicios</h2>
          <p className="text-xs text-slate-500">
            {canManage
              ? "Solicita servicios del departamento o publica nuevos ítems parametrizables."
              : "Elige el servicio que necesitas, describe tu caso y adjunta capturas o evidencia."}
          </p>
        </div>
        {canManage && (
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
        )}
      </div>

      {message && (
        <div className="rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
          {message}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-800">
          {errorMsg}
        </div>
      )}

      {canManage && showAddService && (
        <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-5">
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
              placeholder="Nombre (ej. Solicitud de Laptop)"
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
              Categoría / Subcategoría vinculada (define internamente INC/SOL y SLA)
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
            className="gradient-primary cursor-pointer rounded-full px-5 py-2 text-xs font-semibold text-white"
          >
            {editingItemId ? "Guardar Cambios" : "Publicar Servicio"}
          </button>
        </div>
      )}

      {canManage && showAddLink && (
        <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-5">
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
            className="gradient-primary cursor-pointer rounded-full px-5 py-2 text-xs font-semibold text-white"
          >
            Guardar Enlace
          </button>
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
              <div>
                <p className="text-[11px] font-semibold uppercase tracking-wide text-violet-600">
                  Nueva Solicitud de Servicio
                </p>
                <h3 className="text-base font-bold text-slate-900">{requestingItem.name}</h3>
                {requestingItem.description && (
                  <p className="mt-0.5 text-xs text-slate-500">{requestingItem.description}</p>
                )}
              </div>
              <button
                type="button"
                onClick={() => setRequestingItem(null)}
                className="cursor-pointer rounded-full p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* Pre-filled AD Requester Context (Read-Only) */}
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

              {/* Multi-file Dropzone + Clipboard Paste */}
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
      ) : (
        <div className="grid gap-4 md:grid-cols-3">
          {items.map((item) => (
            <div
              key={item.id}
              className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs transition hover:border-violet-200"
            >
              <div>
                <div className="mb-3 flex items-center justify-between">
                  <div className="gradient-primary flex h-9 w-9 items-center justify-center rounded-xl text-white">
                    <Laptop className="h-4 w-4" />
                  </div>
                  <div className="flex items-center gap-1.5">
                    {showSlaBadge && (
                      <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-medium text-slate-600">
                        SLA: {item.estimated_sla_label}
                      </span>
                    )}
                    {canManage && (
                      <>
                        <button
                          type="button"
                          title="Editar servicio"
                          onClick={() => startEditService(item)}
                          className="cursor-pointer rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                        >
                          <Pencil className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          title="Eliminar servicio"
                          onClick={() => deleteService(item.id)}
                          className="cursor-pointer rounded-lg p-1 text-slate-400 hover:bg-red-50 hover:text-red-600"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </>
                    )}
                  </div>
                </div>
                <h3 className="text-sm font-semibold text-slate-900">{item.name}</h3>
                {item.description && (
                  <p className="mt-1 text-xs text-slate-500">{item.description}</p>
                )}
                {item.requires_approval && (
                  <p className="mt-2 inline-flex items-center gap-1 text-[11px] font-medium text-violet-700">
                    <ShieldCheck className="h-3.5 w-3.5" />
                    Requiere aprobación de Manager
                  </p>
                )}
                {(canManage || currentUser?.is_staff) && (
                  <div className="mt-2.5 flex flex-wrap gap-1 border-t border-slate-100 pt-2 text-[10px]">
                    <span className="rounded-full bg-slate-100 px-2 py-0.5 font-mono font-bold text-slate-700">
                      {item.ticket_type === "incidente" ? "INC" : "SOL"}
                    </span>
                    {item.category_name && (
                      <span className="rounded-full bg-violet-50 px-2 py-0.5 font-medium text-violet-700">
                        {item.parent_category_name
                          ? `${item.parent_category_name} › ${item.category_name}`
                          : item.category_name}
                      </span>
                    )}
                    {item.default_support_group_name && (
                      <span className="rounded-full bg-indigo-50 px-2 py-0.5 font-medium text-indigo-700">
                        Cola: {item.default_support_group_name}
                      </span>
                    )}
                  </div>
                )}
              </div>
              <button
                type="button"
                onClick={() => openRequestFlow(item)}
                className="mt-4 w-full cursor-pointer rounded-full border border-slate-200 py-2 text-xs font-semibold text-slate-800 hover:border-violet-300 hover:bg-violet-50/40"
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
