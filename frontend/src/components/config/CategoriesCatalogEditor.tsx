import { useEffect, useState } from "react";
import {
  CheckCircle2,
  FolderTree,
  Globe,
  Link2,
  Pencil,
  Plus,
  ShieldCheck,
  Trash2,
  X,
} from "lucide-react";
import { apiFetch } from "../../lib/api";
import { CatalogVisualTile, getCatalogPreset } from "../../lib/catalogIcons";
import { CatalogVisualPicker, type CatalogVisualValue } from "../CatalogVisualPicker";

interface PublishedServiceInfo {
  id: string;
  name: string;
  description: string | null;
  icon_name?: string;
  image_media_id?: string | null;
  image_url?: string | null;
  visual_style?: "icon" | "banner";
  accent_color?: string | null;
  requires_approval: boolean;
  approval_config?: { mode?: string };
  estimated_sla_label: string;
}

interface CategoryItem {
  id: string;
  name: string;
  parent_id: string | null;
  description?: string | null;
  default_ticket_type: "incidente" | "solicitud";
  default_priority_code: string;
  default_sla_policy_id?: string | null;
  default_sla_policy_name?: string | null;
  default_sla_response_minutes?: number | null;
  default_sla_resolution_minutes?: number | null;
  effective_sla_response_minutes?: number;
  effective_sla_resolution_minutes?: number;
  effective_sla_label?: string;
  default_support_group_id?: string | null;
  default_support_group_name?: string | null;
  script_template: string | null;
  published_service?: PublishedServiceInfo | null;
}

interface CatalogServiceItem {
  id: string;
  category_id: string | null;
  category_name?: string | null;
  parent_category_name?: string | null;
  default_support_group_name?: string | null;
  ticket_type?: "incidente" | "solicitud";
  name: string;
  description: string | null;
  requires_approval: boolean;
  default_priority_code: string;
  estimated_sla_label: string;
  approval_config?: { mode?: string };
}

interface SlaPolicyOption {
  id: string;
  name: string;
  is_default?: boolean;
}

interface SupportGroupOption {
  id: string;
  name: string;
  support_level: string;
}

interface CategoriesCatalogEditorProps {
  catalogId: string;
  token: string;
  onChanged?: () => void;
}

const PRIO_BADGE: Record<string, string> = {
  critica: "bg-red-100 text-red-700",
  alta: "bg-orange-100 text-orange-700",
  media: "bg-amber-100 text-amber-800",
  baja: "bg-emerald-100 text-emerald-700",
};

function fmtMin(m?: number | null): string {
  if (!m || m <= 0) return "—";
  if (m < 60) return `${m} min`;
  const h = m / 60;
  return Number.isInteger(h) ? `${h} h` : `${h.toFixed(1)} h`;
}

export function CategoriesCatalogEditor({
  catalogId,
  token,
  onChanged,
}: CategoriesCatalogEditorProps) {
  const [categories, setCategories] = useState<CategoryItem[]>([]);
  const [services, setServices] = useState<CatalogServiceItem[]>([]);
  const [slaPolicies, setSlaPolicies] = useState<SlaPolicyOption[]>([]);
  const [groups, setGroups] = useState<SupportGroupOption[]>([]);
  const [reqTriage, setReqTriage] = useState<string[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Create / Edit Category form
  const [editingCatId, setEditingCatId] = useState<string | null>(null);
  const [catName, setCatName] = useState("");
  const [catParentId, setCatParentId] = useState("");
  const [catType, setCatType] = useState<"incidente" | "solicitud">("incidente");
  const [catPrio, setCatPrio] = useState("media");
  const [catSlaPolicyId, setCatSlaPolicyId] = useState("");
  const [catRespMin, setCatRespMin] = useState("");
  const [catResMin, setCatResMin] = useState("");
  const [catGroupId, setCatGroupId] = useState("");

  // Publish to Portal Catalog modal
  const [publishCat, setPublishCat] = useState<CategoryItem | null>(null);
  const [pubName, setPubName] = useState("");
  const [pubDesc, setPubDesc] = useState("");
  const [pubApproval, setPubApproval] = useState(false);
  const [pubApprovalMode, setPubApprovalMode] = useState("manager_ad");
  const [pubVisual, setPubVisual] = useState<CatalogVisualValue>({
    icon_name: "laptop",
    image_media_id: null,
    image_url: null,
    visual_style: "icon",
    accent_color: "#4f46e5",
  });
  const [pubBusy, setPubBusy] = useState(false);

  const loadAll = async () => {
    if (!catalogId) return;
    try {
      const [cRows, sRows, pRows, gRows, tRules] = await Promise.all([
        apiFetch<CategoryItem[]>(`/api/v1/catalogs/${catalogId}/categories`, token),
        apiFetch<CatalogServiceItem[]>(`/api/v1/catalogs/${catalogId}/items`, token),
        apiFetch<SlaPolicyOption[]>(`/api/v1/catalogs/${catalogId}/sla-policies`, token).catch(
          () => []
        ),
        apiFetch<SupportGroupOption[]>(`/api/v1/catalogs/${catalogId}/groups`, token).catch(
          () => []
        ),
        apiFetch<{ required_on_triage: string[] }>(
          `/api/v1/catalogs/${catalogId}/triage-rules`,
          token
        ).catch(() => ({ required_on_triage: [] })),
      ]);
      setCategories(cRows);
      setServices(sRows);
      setSlaPolicies(pRows);
      setGroups(gRows);
      setReqTriage(tRules.required_on_triage || []);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando categorías y catálogo");
    }
  };

  useEffect(() => {
    loadAll();
  }, [catalogId, token]);

  const resetCatForm = () => {
    setEditingCatId(null);
    setCatName("");
    setCatParentId("");
    setCatType("incidente");
    setCatPrio("media");
    setCatSlaPolicyId("");
    setCatRespMin("");
    setCatResMin("");
    setCatGroupId("");
  };

  const startEditCategory = (c: CategoryItem) => {
    setEditingCatId(c.id);
    setCatName(c.name);
    setCatParentId(c.parent_id || "");
    setCatType(c.default_ticket_type);
    setCatPrio(c.default_priority_code);
    setCatSlaPolicyId(c.default_sla_policy_id || "");
    setCatRespMin(c.default_sla_response_minutes ? String(c.default_sla_response_minutes) : "");
    setCatResMin(c.default_sla_resolution_minutes ? String(c.default_sla_resolution_minutes) : "");
    setCatGroupId(c.default_support_group_id || "");
    setMsg(null);
    setError(null);
  };

  const handleSaveCategory = async () => {
    if (!catName.trim()) return;
    setError(null);
    setMsg(null);
    const body = {
      name: catName.trim(),
      parent_id: catParentId || null,
      default_ticket_type: catType,
      default_priority_code: catPrio,
      default_sla_policy_id: catSlaPolicyId || null,
      default_sla_response_minutes: catRespMin.trim() ? Number(catRespMin) : null,
      default_sla_resolution_minutes: catResMin.trim() ? Number(catResMin) : null,
      default_support_group_id: catGroupId || null,
    };
    try {
      if (editingCatId) {
        await apiFetch(`/api/v1/catalogs/${catalogId}/categories/${editingCatId}`, token, {
          method: "PATCH",
          body: JSON.stringify(body),
        });
        setMsg("Categoría actualizada (y servicio publicado sincronizado si existía).");
      } else {
        await apiFetch(`/api/v1/catalogs/${catalogId}/categories`, token, {
          method: "POST",
          body: JSON.stringify(body),
        });
        setMsg("Categoría creada.");
      }
      resetCatForm();
      await loadAll();
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error guardando categoría");
    }
  };

  const handleDeleteCategory = async (catId: string) => {
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/categories/${catId}`, token, {
        method: "DELETE",
      });
      await loadAll();
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error eliminando categoría");
    }
  };

  const openPublishModal = (cat: CategoryItem) => {
    const parentName = cat.parent_id
      ? categories.find((p) => p.id === cat.parent_id)?.name
      : undefined;
    const preset = getCatalogPreset(
      cat.published_service?.icon_name,
      cat.published_service?.name || cat.name,
      cat.name,
      parentName
    );
    setPublishCat(cat);
    setPubName(cat.published_service?.name || cat.name);
    setPubDesc(cat.published_service?.description || cat.description || "");
    setPubApproval(Boolean(cat.published_service?.requires_approval));
    setPubApprovalMode(cat.published_service?.approval_config?.mode || "manager_ad");
    setPubVisual({
      icon_name: cat.published_service?.icon_name || preset.icon_name,
      image_media_id: cat.published_service?.image_media_id ?? null,
      image_url: cat.published_service?.image_url ?? null,
      visual_style: cat.published_service?.visual_style === "banner" ? "banner" : "icon",
      accent_color: cat.published_service?.accent_color || preset.accent_color,
    });
    setError(null);
    setMsg(null);
  };

  const handleConfirmPublish = async (unpublish = false) => {
    if (!publishCat) return;
    setPubBusy(true);
    setError(null);
    setMsg(null);
    try {
      await apiFetch(
        `/api/v1/catalogs/${catalogId}/categories/${publishCat.id}/publish-service`,
        token,
        {
          method: "POST",
          body: JSON.stringify({
            name: pubName.trim() || publishCat.name,
            description: pubDesc.trim() || null,
            icon_name: pubVisual.icon_name || "laptop",
            image_media_id: pubVisual.image_media_id,
            clear_image: !pubVisual.image_media_id,
            visual_style: pubVisual.visual_style,
            accent_color: pubVisual.accent_color || null,
            requires_approval: pubApproval,
            approval_config: {
              mode: pubApprovalMode,
              approver_user_ids: [],
              approver_role_code: pubApprovalMode === "supervisor" ? "supervisor" : null,
              auto_approve_without_manager: false,
            },
            unpublish,
          }),
        }
      );
      setPublishCat(null);
      await loadAll();
      setMsg(
        unpublish
          ? "Servicio retirado del Portal de Autoservicio."
          : "Servicio publicado en el Catálogo heredando tipo (INC/SOL), prioridad, SLA y cola."
      );
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error publicando servicio en el catálogo");
    } finally {
      setPubBusy(false);
    }
  };

  const handleLinkLegacyService = async (serviceId: string, targetCategoryId: string) => {
    if (!targetCategoryId) return;
    setError(null);
    try {
      await apiFetch(`/api/v1/catalog-items/${serviceId}`, token, {
        method: "PATCH",
        body: JSON.stringify({ category_id: targetCategoryId }),
      });
      await loadAll();
      setMsg("Servicio vinculado correctamente a la categoría.");
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error vinculando servicio");
    }
  };

  const handleDeleteService = async (itemId: string) => {
    try {
      await apiFetch(`/api/v1/catalog-items/${itemId}`, token, { method: "DELETE" });
      await loadAll();
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error eliminando servicio");
    }
  };

  const handleToggleTriageField = async (field: string) => {
    const next = reqTriage.includes(field)
      ? reqTriage.filter((x) => x !== field)
      : [...reqTriage, field];
    setReqTriage(next);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/triage-rules`, token, {
        method: "PUT",
        body: JSON.stringify({ required_on_triage: next }),
      });
      setMsg("Reglas de triage guardadas.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error guardando triage");
    }
  };

  const roots = categories.filter((c) => !c.parent_id);
  const orderedRows: Array<{ cat: CategoryItem; isChild: boolean; parentName?: string }> = [];
  for (const r of roots) {
    orderedRows.push({ cat: r, isChild: false });
    const children = categories.filter((c) => c.parent_id === r.id);
    for (const ch of children) {
      orderedRows.push({ cat: ch, isChild: true, parentName: r.name });
    }
  }
  const orphanServices = services.filter((s) => !s.category_id);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <FolderTree className="h-5 w-5 text-violet-600" />
          <div>
            <h3 className="text-base font-semibold text-slate-900">
              Categorías, Subcategorías y Catálogo de Servicios (Vista Unificada)
            </h3>
            <p className="text-xs text-slate-500">
              Define aquí si cada subcategoría es Incidente (INC) o Solicitud (SOL), su prioridad,
              SLA de respuesta/resolución y cola destino, y publícala al Portal en un clic.
            </p>
          </div>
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

      {/* Create / Edit Category & Subcategory Form */}
      <div className="rounded-2xl border border-slate-200 bg-[#FAFAFC] p-4">
        <div className="mb-3 flex items-center justify-between">
          <h4 className="text-xs font-semibold text-slate-800">
            {editingCatId
              ? "Editar Categoría / Subcategoría"
              : "Nueva Categoría o Subcategoría"}
          </h4>
          {editingCatId && (
            <button
              type="button"
              onClick={resetCatForm}
              className="cursor-pointer text-xs text-slate-500 hover:text-slate-800"
            >
              Cancelar edición
            </button>
          )}
        </div>

        <div className="grid gap-2 md:grid-cols-4">
          <input
            value={catName}
            onChange={(e) => setCatName(e.target.value)}
            placeholder="Nombre (ej. Acceso VPN, Falla Wi-Fi)"
            className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs md:col-span-2"
          />
          <select
            value={catParentId}
            onChange={(e) => setCatParentId(e.target.value)}
            className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
          >
            <option value="">Categoría raíz</option>
            {roots
              .filter((r) => r.id !== editingCatId)
              .map((r) => (
                <option key={r.id} value={r.id}>
                  Subcategoría de: {r.name}
                </option>
              ))}
          </select>
          <div className="flex gap-1.5">
            <select
              value={catType}
              onChange={(e) => setCatType(e.target.value as "incidente" | "solicitud")}
              className="flex-1 rounded-xl border border-slate-200 bg-white px-2 py-1.5 text-xs"
            >
              <option value="incidente">INC (Incidente)</option>
              <option value="solicitud">SOL (Solicitud)</option>
            </select>
            <select
              value={catPrio}
              onChange={(e) => setCatPrio(e.target.value)}
              className="flex-1 rounded-xl border border-slate-200 bg-white px-2 py-1.5 text-xs"
            >
              <option value="critica">Crítica</option>
              <option value="alta">Alta</option>
              <option value="media">Media</option>
              <option value="baja">Baja</option>
            </select>
          </div>

          <select
            value={catGroupId}
            onChange={(e) => setCatGroupId(e.target.value)}
            className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
          >
            <option value="">Cola destino (automática / sin asignar)</option>
            {groups.map((g) => (
              <option key={g.id} value={g.id}>
                {g.support_level} · {g.name}
              </option>
            ))}
          </select>

          <select
            value={catSlaPolicyId}
            onChange={(e) => setCatSlaPolicyId(e.target.value)}
            className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
          >
            <option value="">Política SLA (por defecto del catálogo)</option>
            {slaPolicies.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>

          <div className="flex gap-1.5">
            <input
              type="number"
              min={1}
              value={catRespMin}
              onChange={(e) => setCatRespMin(e.target.value)}
              placeholder="Resp (min) opc."
              title="Override opcional de SLA Respuesta en minutos"
              className="w-1/2 rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
            />
            <input
              type="number"
              min={1}
              value={catResMin}
              onChange={(e) => setCatResMin(e.target.value)}
              placeholder="Resol (min) opc."
              title="Override opcional de SLA Resolución en minutos"
              className="w-1/2 rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
            />
          </div>

          <button
            type="button"
            onClick={handleSaveCategory}
            className="gradient-primary flex cursor-pointer items-center justify-center gap-1 rounded-xl px-4 py-1.5 text-xs font-semibold text-white"
          >
            <Plus className="h-3.5 w-3.5" />
            {editingCatId ? "Guardar Cambios" : "Agregar"}
          </button>
        </div>
      </div>

      {/* Unified Table */}
      <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-200 bg-slate-50 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            <tr>
              <th className="px-4 py-3">Categoría / Subcategoría</th>
              <th className="px-3 py-3">Tipo</th>
              <th className="px-3 py-3">Prioridad</th>
              <th className="px-3 py-3">SLA (Resp / Resol)</th>
              <th className="px-3 py-3">Cola Destino</th>
              <th className="px-3 py-3">Publicada en Portal</th>
              <th className="px-4 py-3 text-right">Acciones</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {orderedRows.map(({ cat, isChild, parentName }) => (
              <tr
                key={cat.id}
                className={`transition hover:bg-slate-50/70 ${isChild ? "bg-white" : "bg-slate-50/40"}`}
              >
                <td className="px-4 py-2.5">
                  <div className={`flex items-center gap-2 ${isChild ? "pl-5" : ""}`}>
                    {isChild && <span className="text-slate-300">↳</span>}
                    <span className={isChild ? "font-medium text-slate-800" : "font-bold text-slate-900"}>
                      {cat.name}
                    </span>
                  </div>
                </td>
                <td className="px-3 py-2.5">
                  <span
                    className={`rounded-full px-2 py-0.5 font-mono text-[10px] font-bold ${
                      cat.default_ticket_type === "solicitud"
                        ? "bg-violet-100 text-violet-700"
                        : "bg-sky-100 text-sky-700"
                    }`}
                  >
                    {cat.default_ticket_type === "solicitud" ? "SOL" : "INC"}
                  </span>
                </td>
                <td className="px-3 py-2.5">
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-semibold capitalize ${
                      PRIO_BADGE[cat.default_priority_code] || "bg-slate-100 text-slate-700"
                    }`}
                  >
                    {cat.default_priority_code}
                  </span>
                </td>
                <td className="px-3 py-2.5 text-[11px] text-slate-700">
                  <div className="font-medium">
                    {fmtMin(cat.effective_sla_response_minutes)} /{" "}
                    {fmtMin(cat.effective_sla_resolution_minutes)}
                  </div>
                  {cat.default_sla_policy_name && (
                    <div className="text-[10px] text-slate-400">{cat.default_sla_policy_name}</div>
                  )}
                </td>
                <td className="px-3 py-2.5 text-[11px] text-slate-700">
                  {cat.default_support_group_name ? (
                    <span className="rounded-full bg-indigo-50 px-2.5 py-0.5 font-medium text-indigo-700">
                      {cat.default_support_group_name}
                    </span>
                  ) : (
                    <span className="text-slate-400">Por reglas / manual</span>
                  )}
                </td>
                <td className="px-3 py-2.5">
                  {cat.published_service ? (
                    <div className="flex items-center gap-2">
                      {cat.published_service.visual_style === "banner" &&
                      cat.published_service.image_url ? (
                        <img
                          src={cat.published_service.image_url}
                          alt={cat.published_service.name}
                          className="h-7 w-10 shrink-0 rounded-md border border-slate-200 object-cover"
                        />
                      ) : (
                        <CatalogVisualTile
                          iconName={cat.published_service.icon_name}
                          imageUrl={cat.published_service.image_url}
                          accentColor={cat.published_service.accent_color}
                          fallbackName={cat.published_service.name}
                          categoryName={cat.name}
                          parentCategoryName={parentName}
                          size="sm"
                        />
                      )}
                      <div className="space-y-0.5">
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-700">
                          <Globe className="h-3 w-3" /> {cat.published_service.name}
                        </span>
                        {cat.published_service.requires_approval && (
                          <div className="flex items-center gap-1 text-[10px] text-amber-700">
                            <ShieldCheck className="h-3 w-3" /> Aprobación Manager
                          </div>
                        )}
                      </div>
                    </div>
                  ) : (
                    <span className="text-[11px] text-slate-400">No publicada</span>
                  )}
                </td>
                <td className="px-4 py-2.5 text-right">
                  <div className="inline-flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => openPublishModal(cat)}
                      className={`inline-flex cursor-pointer items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-semibold transition ${
                        cat.published_service
                          ? "border border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100"
                          : "border border-violet-200 bg-violet-50 text-violet-700 hover:bg-violet-100"
                      }`}
                    >
                      <Globe className="h-3 w-3" />
                      {cat.published_service ? "Editar en Portal" : "Publicar en Catálogo"}
                    </button>
                    <button
                      type="button"
                      title="Editar categoría"
                      onClick={() => startEditCategory(cat)}
                      className="cursor-pointer rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                    >
                      <Pencil className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      title="Eliminar categoría"
                      onClick={() => handleDeleteCategory(cat.id)}
                      className="cursor-pointer rounded-lg p-1.5 text-slate-400 hover:bg-red-50 hover:text-red-600"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </td>
              </tr>
            ))}
            {orderedRows.length === 0 && (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-xs text-slate-400">
                  Sin categorías registradas aún. Crea la primera arriba.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {/* Legacy unlinked portal services (if any) -> allow 1-click link */}
      {orphanServices.length > 0 && (
        <div className="rounded-2xl border border-amber-200 bg-amber-50/40 p-4">
          <div className="mb-2 flex items-center gap-2">
            <Link2 className="h-4 w-4 text-amber-700" />
            <h4 className="text-xs font-semibold text-amber-900">
              Servicios publicados sin categoría vinculada ({orphanServices.length})
            </h4>
          </div>
          <p className="mb-3 text-[11px] text-amber-800">
            Vincula estos servicios existentes a una categoría o subcategoría para que hereden tipo
            (INC/SOL), SLA y cola destino automáticamente.
          </p>
          <div className="grid gap-2 md:grid-cols-2">
            {orphanServices.map((s) => (
              <div
                key={s.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-white p-3 text-xs"
              >
                <div>
                  <p className="font-semibold text-slate-900">{s.name}</p>
                  <p className="text-[10px] text-slate-500">SLA actual: {s.estimated_sla_label}</p>
                </div>
                <div className="flex items-center gap-1.5">
                  <select
                    defaultValue=""
                    onChange={(e) => handleLinkLegacyService(s.id, e.target.value)}
                    className="rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px]"
                  >
                    <option value="">Vincular a categoría...</option>
                    {orderedRows.map(({ cat, isChild, parentName }) => (
                      <option key={cat.id} value={cat.id}>
                        {isChild ? `${parentName} › ${cat.name}` : cat.name}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    title="Eliminar servicio"
                    onClick={() => handleDeleteService(s.id)}
                    className="cursor-pointer rounded-lg p-1 text-slate-400 hover:bg-red-50 hover:text-red-600"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Required Triage Fields */}
      <div className="rounded-2xl border border-slate-200 p-4">
        <h4 className="mb-2 text-xs font-semibold text-slate-800">
          Campos obligatorios antes de pasar a En Progreso / Resuelto (Triage)
        </h4>
        <div className="flex flex-wrap gap-4 text-xs text-slate-700">
          {[
            { key: "category_id", label: "Categoría" },
            { key: "assignee_id", label: "Agente asignado" },
            { key: "priority_code", label: "Prioridad" },
          ].map((f) => (
            <label key={f.key} className="flex cursor-pointer items-center gap-1.5">
              <input
                type="checkbox"
                checked={reqTriage.includes(f.key)}
                onChange={() => handleToggleTriageField(f.key)}
              />
              {f.label}
            </label>
          ))}
        </div>
      </div>

      {/* Publish to Catalog Modal */}
      {publishCat && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-xs">
          <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-3xl border border-slate-200 bg-white p-6 shadow-xl">
            <div className="flex items-start justify-between gap-2 border-b border-slate-100 pb-3">
              <div>
                <h4 className="text-sm font-bold text-slate-900">
                  {publishCat.published_service
                    ? "Editar Servicio en Catálogo del Portal"
                    : "Publicar en Catálogo del Portal"}
                </h4>
                <p className="text-[11px] text-slate-500">
                  Hereda automáticamente las reglas internas de &ldquo;{publishCat.name}&rdquo;.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setPublishCat(null)}
                className="cursor-pointer rounded-lg p-1 text-slate-400 hover:bg-slate-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* Inherited Read-Only Summary */}
            <div className="mt-3 flex flex-wrap gap-1.5 rounded-xl border border-violet-100 bg-violet-50/60 p-3 text-[11px]">
              <span className="rounded-full bg-white px-2.5 py-0.5 font-semibold text-violet-800">
                Tipo: {publishCat.default_ticket_type === "solicitud" ? "Solicitud (SOL)" : "Incidente (INC)"}
              </span>
              <span className="rounded-full bg-white px-2.5 py-0.5 font-semibold text-slate-700 capitalize">
                Prioridad: {publishCat.default_priority_code}
              </span>
              <span className="rounded-full bg-white px-2.5 py-0.5 font-semibold text-slate-700">
                SLA: {fmtMin(publishCat.effective_sla_response_minutes)} /{" "}
                {fmtMin(publishCat.effective_sla_resolution_minutes)}
              </span>
              <span className="rounded-full bg-white px-2.5 py-0.5 font-semibold text-indigo-700">
                Cola: {publishCat.default_support_group_name || "Según reglas"}
              </span>
            </div>

            <div className="mt-4 space-y-3 text-xs">
              <div>
                <label className="mb-1 block font-semibold text-slate-700">
                  Nombre amigable para el usuario final
                </label>
                <input
                  value={pubName}
                  onChange={(e) => setPubName(e.target.value)}
                  placeholder="Ej. Solicitar acceso a VPN corporativa"
                  className="w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
                />
              </div>
              <div>
                <label className="mb-1 block font-semibold text-slate-700">
                  Descripción clara en el portal
                </label>
                <textarea
                  rows={2}
                  value={pubDesc}
                  onChange={(e) => setPubDesc(e.target.value)}
                  placeholder="Explica brevemente cuándo usar este servicio..."
                  className="w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
                />
              </div>
              <CatalogVisualPicker
                value={pubVisual}
                onChange={setPubVisual}
                catalogId={catalogId}
                token={token}
                serviceNameHint={pubName}
                categoryNameHint={publishCat.name}
              />
              <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5">
                <label className="flex cursor-pointer items-center gap-2 font-medium text-slate-800">
                  <input
                    type="checkbox"
                    checked={pubApproval}
                    onChange={(e) => setPubApproval(e.target.checked)}
                  />
                  Requiere aprobación antes de atender
                </label>
                {pubApproval && (
                  <select
                    value={pubApprovalMode}
                    onChange={(e) => setPubApprovalMode(e.target.value)}
                    className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs"
                  >
                    <option value="manager_ad">Manager / Jefe directo (AD)</option>
                    <option value="supervisor">Supervisor de Mesa</option>
                  </select>
                )}
              </div>
            </div>

            <div className="mt-5 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3">
              {publishCat.published_service ? (
                <button
                  type="button"
                  disabled={pubBusy}
                  onClick={() => handleConfirmPublish(true)}
                  className="cursor-pointer rounded-full border border-red-200 bg-red-50 px-4 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-100 disabled:opacity-50"
                >
                  Retirar del Portal
                </button>
              ) : (
                <span />
              )}
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setPublishCat(null)}
                  className="cursor-pointer rounded-full border border-slate-200 px-4 py-1.5 text-xs font-semibold text-slate-600"
                >
                  Cancelar
                </button>
                <button
                  type="button"
                  disabled={pubBusy}
                  onClick={() => handleConfirmPublish(false)}
                  className="gradient-primary cursor-pointer rounded-full px-5 py-1.5 text-xs font-semibold text-white disabled:opacity-50"
                >
                  {pubBusy ? "Guardando..." : "Guardar y Publicar"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
