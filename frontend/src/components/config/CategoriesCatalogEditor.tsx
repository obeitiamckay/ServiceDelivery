import { useEffect, useState } from "react";
import { CheckCircle2, FolderTree, LayoutGrid, Plus, Trash2 } from "lucide-react";
import { apiFetch } from "../../lib/api";

interface CategoryItem {
  id: string;
  name: string;
  parent_id: string | null;
  default_ticket_type: "incidente" | "solicitud";
  default_priority_code: string;
  script_template: string | null;
}

interface CatalogServiceItem {
  id: string;
  category_id: string | null;
  name: string;
  description: string | null;
  requires_approval: boolean;
  default_priority_code: string;
  estimated_sla_label: string;
  approval_config?: { mode?: string };
}

interface CategoriesCatalogEditorProps {
  catalogId: string;
  token: string;
  onChanged?: () => void;
}

export function CategoriesCatalogEditor({
  catalogId,
  token,
  onChanged,
}: CategoriesCatalogEditorProps) {
  const [categories, setCategories] = useState<CategoryItem[]>([]);
  const [services, setServices] = useState<CatalogServiceItem[]>([]);
  const [reqTriage, setReqTriage] = useState<string[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // New category
  const [catName, setCatName] = useState("");
  const [catParentId, setCatParentId] = useState("");
  const [catType, setCatType] = useState<"incidente" | "solicitud">("incidente");
  const [catPrio, setCatPrio] = useState("media");

  // New service item
  const [svcName, setSvcName] = useState("");
  const [svcDesc, setSvcDesc] = useState("");
  const [svcCatId, setSvcCatId] = useState("");
  const [svcSla, setSvcSla] = useState("4 horas");
  const [svcRequiresApproval, setSvcRequiresApproval] = useState(false);
  const [svcApprovalMode, setSvcApprovalMode] = useState("manager_ad");

  const loadAll = async () => {
    if (!catalogId) return;
    try {
      const [cRows, sRows, tRules] = await Promise.all([
        apiFetch<CategoryItem[]>(`/api/v1/catalogs/${catalogId}/categories`, token),
        apiFetch<CatalogServiceItem[]>(`/api/v1/catalogs/${catalogId}/items`, token),
        apiFetch<{ required_on_triage: string[] }>(
          `/api/v1/catalogs/${catalogId}/triage-rules`,
          token
        ).catch(() => ({ required_on_triage: [] })),
      ]);
      setCategories(cRows);
      setServices(sRows);
      setReqTriage(tRules.required_on_triage || []);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando categorías y catálogo");
    }
  };

  useEffect(() => {
    loadAll();
  }, [catalogId, token]);

  const handleAddCategory = async () => {
    if (!catName.trim()) return;
    setError(null);
    setMsg(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/categories`, token, {
        method: "POST",
        body: JSON.stringify({
          name: catName.trim(),
          parent_id: catParentId || null,
          default_ticket_type: catType,
          default_priority_code: catPrio,
        }),
      });
      setCatName("");
      await loadAll();
      setMsg("Categoría creada.");
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error creando categoría");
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

  const handleAddService = async () => {
    if (!svcName.trim()) return;
    setError(null);
    setMsg(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/items`, token, {
        method: "POST",
        body: JSON.stringify({
          name: svcName.trim(),
          description: svcDesc.trim() || null,
          category_id: svcCatId || null,
          estimated_sla_label: svcSla.trim() || "4 horas",
          requires_approval: svcRequiresApproval,
          approval_config: {
            mode: svcApprovalMode,
            approver_user_ids: [],
            approver_role_code: svcApprovalMode === "supervisor" ? "supervisor" : null,
            auto_approve_without_manager: false,
          },
        }),
      });
      setSvcName("");
      setSvcDesc("");
      setSvcRequiresApproval(false);
      await loadAll();
      setMsg("Servicio agregado al catálogo.");
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error creando servicio");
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

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2">
        <FolderTree className="h-5 w-5 text-violet-600" />
        <h3 className="text-base font-semibold text-slate-900">
          Categorías, Subcategorías y Catálogo de Servicios
        </h3>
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

      {/* Categories & Subcategories */}
      <div className="rounded-2xl border border-slate-200 p-4">
        <h4 className="mb-3 text-xs font-semibold text-slate-800">
          Árbol de Categorías ({categories.length})
        </h4>
        <div className="mb-3 grid gap-2 md:grid-cols-5">
          <input
            value={catName}
            onChange={(e) => setCatName(e.target.value)}
            placeholder="Nombre de categoría o subcategoría"
            className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs md:col-span-2"
          />
          <select
            value={catParentId}
            onChange={(e) => setCatParentId(e.target.value)}
            className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
          >
            <option value="">Categoría raíz</option>
            {roots.map((r) => (
              <option key={r.id} value={r.id}>
                Hija de: {r.name}
              </option>
            ))}
          </select>
          <div className="flex gap-1">
            <select
              value={catType}
              onChange={(e) => setCatType(e.target.value as "incidente" | "solicitud")}
              className="flex-1 rounded-xl border border-slate-200 bg-white px-2 py-1.5 text-xs"
            >
              <option value="incidente">INC</option>
              <option value="solicitud">SOL</option>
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
          <button
            type="button"
            onClick={handleAddCategory}
            className="flex cursor-pointer items-center justify-center gap-1 rounded-xl bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800"
          >
            <Plus className="h-3.5 w-3.5" /> Agregar
          </button>
        </div>

        <div className="space-y-2">
          {roots.map((root) => {
            const children = categories.filter((c) => c.parent_id === root.id);
            return (
              <div key={root.id} className="rounded-xl border border-slate-100 bg-slate-50/70 p-2.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-semibold text-slate-900">{root.name}</span>
                  <button
                    type="button"
                    onClick={() => handleDeleteCategory(root.id)}
                    className="cursor-pointer text-slate-400 hover:text-red-600"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
                {children.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-1.5 pl-3">
                    {children.map((ch) => (
                      <span
                        key={ch.id}
                        className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-white px-2.5 py-0.5 text-[11px] text-slate-700"
                      >
                        <span className="font-mono text-[9px] font-bold text-violet-700">
                          {ch.default_ticket_type === "solicitud" ? "SOL" : "INC"}
                        </span>
                        {ch.name}
                        <button
                          type="button"
                          onClick={() => handleDeleteCategory(ch.id)}
                          className="cursor-pointer text-slate-400 hover:text-red-600"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </span>
                    ))}
                  </div>
                )}
              </div>
            );
          })}
          {roots.length === 0 && (
            <p className="text-xs text-slate-400">Sin categorías registradas aún.</p>
          )}
        </div>
      </div>

      {/* Service Catalog items with approval workflow */}
      <div className="rounded-2xl border border-slate-200 p-4">
        <div className="mb-3 flex items-center gap-2">
          <LayoutGrid className="h-4 w-4 text-violet-600" />
          <h4 className="text-xs font-semibold text-slate-800">
            Servicios del Portal y Flujo de Aprobación ({services.length})
          </h4>
        </div>
        <div className="mb-3 grid gap-2 md:grid-cols-3">
          <input
            value={svcName}
            onChange={(e) => setSvcName(e.target.value)}
            placeholder="Nombre del servicio (ej. Acceso VPN)"
            className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
          />
          <select
            value={svcCatId}
            onChange={(e) => setSvcCatId(e.target.value)}
            className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
          >
            <option value="">Categoría vinculada (opcional)</option>
            {categories.map((c) => (
              <option key={c.id} value={c.id}>
                {c.parent_id ? `↳ ${c.name}` : c.name}
              </option>
            ))}
          </select>
          <input
            value={svcSla}
            onChange={(e) => setSvcSla(e.target.value)}
            placeholder="SLA estimado (ej. 4 horas)"
            className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
          />
          <input
            value={svcDesc}
            onChange={(e) => setSvcDesc(e.target.value)}
            placeholder="Descripción para el usuario final"
            className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs md:col-span-2"
          />
          <div className="flex items-center gap-2">
            <label className="flex cursor-pointer items-center gap-1.5 text-xs text-slate-700">
              <input
                type="checkbox"
                checked={svcRequiresApproval}
                onChange={(e) => setSvcRequiresApproval(e.target.checked)}
              />
              Requiere aprobación
            </label>
            {svcRequiresApproval && (
              <select
                value={svcApprovalMode}
                onChange={(e) => setSvcApprovalMode(e.target.value)}
                className="flex-1 rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px]"
              >
                <option value="manager_ad">Jefe directo (AD)</option>
                <option value="supervisor">Supervisor</option>
              </select>
            )}
          </div>
        </div>
        <div className="mb-3 flex justify-end">
          <button
            type="button"
            onClick={handleAddService}
            className="gradient-primary cursor-pointer rounded-full px-5 py-1.5 text-xs font-semibold text-white"
          >
            Agregar servicio al catálogo
          </button>
        </div>

        <div className="grid gap-2 md:grid-cols-2">
          {services.map((s) => (
            <div
              key={s.id}
              className="flex items-start justify-between rounded-xl border border-slate-200 bg-white p-3 text-xs"
            >
              <div>
                <p className="font-semibold text-slate-900">{s.name}</p>
                {s.description && <p className="mt-0.5 text-[11px] text-slate-500">{s.description}</p>}
                <div className="mt-1.5 flex gap-2 text-[10px]">
                  <span className="rounded-full bg-slate-100 px-2 py-0.5 text-slate-600">
                    SLA: {s.estimated_sla_label}
                  </span>
                  {s.requires_approval && (
                    <span className="rounded-full bg-amber-100 px-2 py-0.5 font-semibold text-amber-800">
                      Aprobación: {s.approval_config?.mode || "manager_ad"}
                    </span>
                  )}
                </div>
              </div>
              <button
                type="button"
                onClick={() => handleDeleteService(s.id)}
                className="cursor-pointer text-slate-400 hover:text-red-600"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
        </div>
      </div>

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
    </div>
  );
}
