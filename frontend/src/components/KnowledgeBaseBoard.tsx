import { useEffect, useState } from "react";
import {
  BookOpen,
  CheckCircle2,
  Eye,
  Globe,
  Lock,
  Pencil,
  Plus,
  RefreshCw,
  Save,
  Search,
  ThumbsUp,
  Trash2,
  X,
} from "lucide-react";
import { apiFetch } from "../lib/api";

interface KbArticleItem {
  id: string;
  article_number: string;
  title: string;
  summary: string | null;
  content: string;
  category_name: string | null;
  ticket_category_id: string | null;
  tags: string[];
  visibility: "public" | "internal";
  status: "borrador" | "publicado" | "archivado";
  source_ticket_number: string | null;
  author_name: string | null;
  view_count: number;
  helpful_count: number;
  updated_at: string;
}

export function KnowledgeBaseBoard({ catalogId, token }: { catalogId: string; token: string }) {
  const [articles, setArticles] = useState<KbArticleItem[]>([]);
  const [selected, setSelected] = useState<KbArticleItem | null>(null);
  const [search, setSearch] = useState("");
  const [visFilter, setVisFilter] = useState<"all" | "public" | "internal">("all");
  const [showCreate, setShowCreate] = useState(false);

  const [categories, setCategories] = useState<Array<{ id: string; name: string }>>([]);

  // New article form
  const [title, setTitle] = useState("");
  const [summary, setSummary] = useState("");
  const [content, setContent] = useState("");
  const [catName, setCatName] = useState("");
  const [ticketCatId, setTicketCatId] = useState("");
  const [tagsText, setTagsText] = useState("");
  const [visibility, setVisibility] = useState<"public" | "internal">("public");

  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Edit article state
  const [editing, setEditing] = useState(false);
  const [editTitle, setEditTitle] = useState("");
  const [editSummary, setEditSummary] = useState("");
  const [editCategory, setEditCategory] = useState("");
  const [editVisibility, setEditVisibility] = useState<"public" | "internal">("public");
  const [editTagsText, setEditTagsText] = useState("");
  const [editContent, setEditContent] = useState("");
  const [savingEdit, setSavingEdit] = useState(false);

  // Seed / regenerate 12 manuals modal
  const [showSeedModal, setShowSeedModal] = useState(false);
  const [seeding, setSeeding] = useState(false);

  const loadArticles = async () => {
    try {
      const params = new URLSearchParams();
      if (search.trim()) params.set("q", search.trim());
      if (visFilter !== "all") params.set("visibility", visFilter);
      const qs = params.toString();
      const rows = await apiFetch<KbArticleItem[]>(
        `/api/v1/catalogs/${catalogId}/kb/articles${qs ? `?${qs}` : ""}`,
        token
      );
      setArticles(rows);
      if (selected) {
        const still = rows.find((r) => r.id === selected.id);
        setSelected(still ?? rows[0] ?? null);
      } else if (rows.length > 0) {
        setSelected(rows[0]);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando base de conocimiento");
    }
  };

  useEffect(() => {
    loadArticles();
  }, [catalogId, token, visFilter]);

  useEffect(() => {
    apiFetch<Array<{ id: string; name: string }>>(`/api/v1/catalogs/${catalogId}/categories`, token)
      .then(setCategories)
      .catch(() => null);
  }, [catalogId, token]);

  const openArticle = async (id: string) => {
    try {
      setEditing(false);
      const full = await apiFetch<KbArticleItem>(`/api/v1/kb/articles/${id}`, token);
      setSelected(full);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error abriendo artículo");
    }
  };

  const startEdit = (art: KbArticleItem) => {
    setEditTitle(art.title);
    setEditSummary(art.summary || "");
    setEditCategory(art.category_name || "");
    setEditVisibility(art.visibility);
    setEditTagsText((art.tags || []).filter((t) => !t.startsWith("manual_sistema:")).join(", "));
    setEditContent(art.content);
    setEditing(true);
    setMsg(null);
    setError(null);
  };

  const handleSaveEdit = async () => {
    if (!selected || !editTitle.trim() || !editContent.trim()) return;
    setSavingEdit(true);
    setError(null);
    setMsg(null);
    try {
      const sysTags = (selected.tags || []).filter((t) => t.startsWith("manual_sistema:"));
      const userTags = editTagsText
        .split(",")
        .map((t) => t.trim())
        .filter((t) => t && !t.startsWith("manual_sistema:"));
      const updated = await apiFetch<KbArticleItem>(`/api/v1/kb/articles/${selected.id}`, token, {
        method: "PATCH",
        body: JSON.stringify({
          title: editTitle.trim(),
          summary: editSummary.trim() || null,
          category_name: editCategory.trim() || "General",
          visibility: editVisibility,
          tags: [...sysTags, ...userTags],
          content: editContent.trim(),
        }),
      });
      setSelected(updated);
      setEditing(false);
      setMsg(`Artículo ${updated.article_number} actualizado correctamente.`);
      await loadArticles();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error actualizando artículo");
    } finally {
      setSavingEdit(false);
    }
  };

  const handleSeedManuals = async (overwrite: boolean) => {
    setSeeding(true);
    setError(null);
    setMsg(null);
    try {
      const res = await apiFetch<{
        created: number;
        updated: number;
        skipped: number;
        total_manuals: number;
      }>(`/api/v1/catalogs/${catalogId}/kb/manuals/seed`, token, {
        method: "POST",
        body: JSON.stringify({ overwrite }),
      });
      setShowSeedModal(false);
      setMsg(
        `Manuales procesados (${res.total_manuals}): ${res.created} creados, ${res.updated} regenerados, ${res.skipped} conservados.`
      );
      await loadArticles();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando/regenerando los 12 manuales");
    } finally {
      setSeeding(false);
    }
  };

  const handleCreate = async () => {
    if (!title.trim() || !content.trim()) {
      setError("Completa el título y el contenido del artículo.");
      return;
    }
    setError(null);
    setMsg(null);
    try {
      const created = await apiFetch<KbArticleItem>(
        `/api/v1/catalogs/${catalogId}/kb/articles`,
        token,
        {
          method: "POST",
          body: JSON.stringify({
            title: title.trim(),
            summary: summary.trim() || null,
            content: content.trim(),
            category_name: catName.trim() || "General",
            ticket_category_id: ticketCatId || null,
            tags: tagsText
              .split(",")
              .map((t) => t.trim())
              .filter(Boolean),
            visibility,
            status: "publicado",
          }),
        }
      );
      setTitle("");
      setSummary("");
      setContent("");
      setTagsText("");
      setShowCreate(false);
      setMsg(`Artículo ${created.article_number} publicado.`);
      await loadArticles();
      setSelected(created);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error creando artículo");
    }
  };

  const handleDelete = async (id: string) => {
    await apiFetch(`/api/v1/kb/articles/${id}`, token, { method: "DELETE" });
    setSelected(null);
    await loadArticles();
  };

  const handleHelpful = async (id: string) => {
    const res = await apiFetch<{ helpful_count: number }>(
      `/api/v1/kb/articles/${id}/helpful`,
      token,
      { method: "POST" }
    );
    if (selected && selected.id === id) {
      setSelected({ ...selected, helpful_count: res.helpful_count });
    }
    setMsg("¡Gracias por tu valoración!");
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">Base de Conocimiento (KB)</h2>
          <p className="text-xs text-slate-500">
            Artículos públicos para el portal de autoservicio y guías técnicas internas para
            agentes.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setShowSeedModal(true)}
            className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-violet-200 bg-violet-50 px-4 py-2 text-xs font-semibold text-violet-700 hover:bg-violet-100"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Cargar / Regenerar 12 Manuales
          </button>
          <button
            type="button"
            onClick={() => setShowCreate(!showCreate)}
            className="gradient-primary inline-flex cursor-pointer items-center gap-1.5 rounded-full px-5 py-2 text-xs font-semibold text-white"
          >
            <Plus className="h-4 w-4" /> Nuevo Artículo
          </button>
        </div>
      </div>

      {/* Search & visibility filter */}
      <div className="flex flex-wrap items-center gap-2 rounded-2xl border border-slate-200 bg-white p-3">
        <div className="flex flex-1 items-center gap-2 rounded-xl border border-slate-200 px-3 py-1.5">
          <Search className="h-4 w-4 text-slate-400" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && loadArticles()}
            placeholder="Buscar artículos por título, síntoma o solución..."
            className="w-full text-xs outline-none"
          />
        </div>
        <button
          type="button"
          onClick={loadArticles}
          className="cursor-pointer rounded-full bg-slate-900 px-4 py-1.5 text-xs font-semibold text-white"
        >
          Buscar
        </button>
        {(
          [
            ["all", "Todos"],
            ["public", "Públicos (Portal)"],
            ["internal", "Internos (Agentes)"],
          ] as const
        ).map(([k, lbl]) => (
          <button
            key={k}
            type="button"
            onClick={() => setVisFilter(k)}
            className={`cursor-pointer rounded-full px-3 py-1.5 text-xs font-semibold ${
              visFilter === k
                ? "bg-violet-600 text-white"
                : "border border-slate-200 bg-slate-50 text-slate-600"
            }`}
          >
            {lbl}
          </button>
        ))}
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

      {showCreate && (
        <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
          <h3 className="text-xs font-semibold text-slate-800">Publicar Artículo en KB</h3>
          <div className="grid gap-2 md:grid-cols-3">
            <input
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Título del artículo *"
              className="rounded-xl border border-slate-200 px-3 py-2 text-xs md:col-span-2"
            />
            <select
              value={visibility}
              onChange={(e) => setVisibility(e.target.value as "public" | "internal")}
              className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs"
            >
              <option value="public">Público (Portal y Agentes)</option>
              <option value="internal">Interno (Solo Agentes)</option>
            </select>
          </div>
          <div className="grid gap-2 md:grid-cols-3">
            <input
              value={catName}
              onChange={(e) => setCatName(e.target.value)}
              placeholder="Categoría KB (ej. Redes, VPN, Correo)"
              className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
            />
            <select
              value={ticketCatId}
              onChange={(e) => setTicketCatId(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
            >
              <option value="">Categoría de ticket asociada (para sugerencias)</option>
              {categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
            <input
              value={tagsText}
              onChange={(e) => setTagsText(e.target.value)}
              placeholder="Etiquetas (separadas por coma: vpn, wifi)"
              className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
            />
          </div>
          <input
            value={summary}
            onChange={(e) => setSummary(e.target.value)}
            placeholder="Resumen corto (opcional)"
            className="w-full rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
          />
          <textarea
            rows={5}
            value={content}
            onChange={(e) => setContent(e.target.value)}
            placeholder="Contenido paso a paso de la solución..."
            className="w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
          />
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowCreate(false)}
              className="cursor-pointer rounded-full border border-slate-200 px-4 py-1.5 text-xs font-semibold text-slate-600"
            >
              Cancelar
            </button>
            <button
              type="button"
              onClick={handleCreate}
              className="gradient-primary cursor-pointer rounded-full px-5 py-1.5 text-xs font-semibold text-white"
            >
              Publicar Artículo
            </button>
          </div>
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-5">
        <div className="space-y-2 lg:col-span-2">
          {articles.length === 0 ? (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 text-center text-xs text-slate-400">
              No se encontraron artículos en la base de conocimiento.
            </div>
          ) : (
            articles.map((art) => (
              <button
                key={art.id}
                type="button"
                onClick={() => openArticle(art.id)}
                className={`w-full cursor-pointer rounded-2xl border p-3.5 text-left transition ${
                  selected?.id === art.id
                    ? "border-violet-500 bg-violet-50/30"
                    : "border-slate-200 bg-white hover:border-slate-300"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-[11px] font-bold text-violet-700">
                    {art.article_number}
                  </span>
                  <span
                    className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                      art.visibility === "internal"
                        ? "bg-amber-100 text-amber-800"
                        : "bg-sky-100 text-sky-800"
                    }`}
                  >
                    {art.visibility === "internal" ? (
                      <>
                        <Lock className="h-2.5 w-2.5" /> Interno
                      </>
                    ) : (
                      <>
                        <Globe className="h-2.5 w-2.5" /> Público
                      </>
                    )}
                  </span>
                </div>
                <p className="mt-1 text-xs font-semibold text-slate-900">{art.title}</p>
                <p className="mt-1 line-clamp-2 text-[11px] text-slate-500">
                  {art.summary || art.content}
                </p>
              </button>
            ))
          )}
        </div>

        <div className="lg:col-span-3">
          {!selected ? (
            <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-xs text-slate-400">
              <BookOpen className="mx-auto mb-2 h-6 w-6 text-slate-300" />
              Selecciona un artículo para leerlo.
            </div>
          ) : (
            <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs font-bold text-violet-700">
                      {selected.article_number}
                    </span>
                    <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-700">
                      {selected.category_name || "General"}
                    </span>
                    {selected.tags.some((t) => t.startsWith("manual_sistema:")) && (
                      <span className="rounded-full bg-violet-100 px-2 py-0.5 text-[10px] font-semibold text-violet-800">
                        Manual oficial
                      </span>
                    )}
                    {selected.source_ticket_number && (
                      <span className="rounded-full bg-emerald-50 px-2 py-0.5 font-mono text-[10px] font-semibold text-emerald-800">
                        Origen: {selected.source_ticket_number}
                      </span>
                    )}
                  </div>
                  <h3 className="mt-1 text-base font-bold text-slate-900">{selected.title}</h3>
                  <p className="mt-0.5 flex items-center gap-3 text-[11px] text-slate-400">
                    <span>Autor: {selected.author_name ?? "Soporte"}</span>
                    <span className="inline-flex items-center gap-1">
                      <Eye className="h-3 w-3" /> {selected.view_count} vistas
                    </span>
                    <span className="inline-flex items-center gap-1">
                      <ThumbsUp className="h-3 w-3" /> {selected.helpful_count} útiles
                    </span>
                  </p>
                </div>
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    title="Editar artículo"
                    onClick={() => (editing ? setEditing(false) : startEdit(selected))}
                    className="cursor-pointer rounded-lg p-1.5 text-slate-400 hover:bg-violet-50 hover:text-violet-700"
                  >
                    <Pencil className="h-4 w-4" />
                  </button>
                  <button
                    type="button"
                    title="Eliminar artículo"
                    onClick={() => handleDelete(selected.id)}
                    className="cursor-pointer rounded-lg p-1.5 text-slate-400 hover:bg-red-50 hover:text-red-600"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>

              {editing ? (
                <div className="space-y-3 rounded-xl border border-violet-200 bg-violet-50/30 p-4 text-xs">
                  <div className="grid gap-2 md:grid-cols-3">
                    <input
                      value={editTitle}
                      onChange={(e) => setEditTitle(e.target.value)}
                      className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 md:col-span-2"
                      placeholder="Título"
                    />
                    <select
                      value={editVisibility}
                      onChange={(e) =>
                        setEditVisibility(e.target.value as "public" | "internal")
                      }
                      className="rounded-xl border border-slate-200 bg-white px-3 py-1.5"
                    >
                      <option value="public">Público (Portal)</option>
                      <option value="internal">Interno (Agentes/Admin)</option>
                    </select>
                  </div>
                  <div className="grid gap-2 md:grid-cols-2">
                    <input
                      value={editCategory}
                      onChange={(e) => setEditCategory(e.target.value)}
                      className="rounded-xl border border-slate-200 bg-white px-3 py-1.5"
                      placeholder="Categoría KB"
                    />
                    <input
                      value={editTagsText}
                      onChange={(e) => setEditTagsText(e.target.value)}
                      className="rounded-xl border border-slate-200 bg-white px-3 py-1.5"
                      placeholder="Etiquetas separadas por coma"
                    />
                  </div>
                  <input
                    value={editSummary}
                    onChange={(e) => setEditSummary(e.target.value)}
                    className="w-full rounded-xl border border-slate-200 bg-white px-3 py-1.5"
                    placeholder="Resumen corto"
                  />
                  <textarea
                    rows={12}
                    value={editContent}
                    onChange={(e) => setEditContent(e.target.value)}
                    className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 font-mono text-xs"
                  />
                  <div className="flex justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => setEditing(false)}
                      className="cursor-pointer rounded-full border border-slate-200 bg-white px-4 py-1.5 font-semibold text-slate-600"
                    >
                      Cancelar
                    </button>
                    <button
                      type="button"
                      disabled={savingEdit}
                      onClick={handleSaveEdit}
                      className="gradient-primary inline-flex cursor-pointer items-center gap-1 rounded-full px-5 py-1.5 font-semibold text-white disabled:opacity-50"
                    >
                      <Save className="h-3.5 w-3.5" />
                      {savingEdit ? "Guardando..." : "Guardar cambios"}
                    </button>
                  </div>
                </div>
              ) : (
                <div className="whitespace-pre-wrap rounded-xl bg-slate-50 p-4 text-xs leading-relaxed text-slate-800">
                  {selected.content}
                </div>
              )}

              {selected.tags.filter((t) => !t.startsWith("manual_sistema:")).length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {selected.tags
                    .filter((t) => !t.startsWith("manual_sistema:"))
                    .map((t) => (
                      <span
                        key={t}
                        className="rounded-full bg-violet-50 px-2.5 py-0.5 text-[10px] font-semibold text-violet-700"
                      >
                        #{t}
                      </span>
                    ))}
                </div>
              )}

              <div className="flex items-center justify-between border-t border-slate-100 pt-3">
                <span className="text-xs text-slate-500">¿Este artículo resolvió tu duda?</span>
                <button
                  type="button"
                  onClick={() => handleHelpful(selected.id)}
                  className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-4 py-1.5 text-xs font-semibold text-emerald-800 hover:bg-emerald-100"
                >
                  <ThumbsUp className="h-3.5 w-3.5" /> Sí, fue útil ({selected.helpful_count})
                </button>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Seed / Regenerate 12 Manuals Modal */}
      {showSeedModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-xs">
          <div className="w-full max-w-md space-y-3 rounded-3xl border border-slate-200 bg-white p-6 text-xs shadow-xl">
            <div className="flex items-start justify-between gap-2">
              <div>
                <h4 className="text-sm font-bold text-slate-900">
                  Cargar / Regenerar los 12 Manuales de ServiceDelivery
                </h4>
                <p className="mt-0.5 text-[11px] text-slate-500">
                  Incluye 11 manuales internos paso a paso (configuración y operación) y 1 guía
                  pública para usuarios finales en el Portal.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setShowSeedModal(false)}
                className="cursor-pointer rounded-lg p-1 text-slate-400 hover:bg-slate-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="space-y-2 pt-2">
              <button
                type="button"
                disabled={seeding}
                onClick={() => handleSeedManuals(false)}
                className="gradient-primary w-full cursor-pointer rounded-xl px-4 py-2.5 text-left font-semibold text-white disabled:opacity-50"
              >
                <div>{seeding ? "Procesando..." : "Cargar solo manuales faltantes (Recomendado)"}</div>
                <div className="text-[10px] font-normal text-white/85">
                  Crea los que no existan y conserva intactas tus ediciones personalizadas.
                </div>
              </button>
              <button
                type="button"
                disabled={seeding}
                onClick={() => handleSeedManuals(true)}
                className="w-full cursor-pointer rounded-xl border border-amber-300 bg-amber-50 px-4 py-2.5 text-left font-semibold text-amber-950 hover:bg-amber-100 disabled:opacity-50"
              >
                <div>Regenerar los 12 manuales oficiales (Sobrescribir)</div>
                <div className="text-[10px] font-normal text-amber-800">
                  Restaura el texto oficial actualizado en los 12 manuales sin tocar tus artículos propios.
                </div>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
