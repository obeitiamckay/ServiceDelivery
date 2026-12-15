import { useRef, useState } from "react";
import {
  Check,
  Globe,
  ImagePlus,
  LayoutGrid,
  Loader2,
  Search,
  Sparkles,
  Trash2,
  Upload,
} from "lucide-react";
import {
  ACCENT_SWATCHES,
  CATALOG_VISUAL_PRESETS,
  CatalogVisualTile,
  suggestPresetClient,
} from "../lib/catalogIcons";

export interface CatalogVisualValue {
  icon_name: string;
  image_media_id: string | null;
  image_url: string | null;
  visual_style: "icon" | "banner";
  accent_color: string;
}

interface PublicVisualResult {
  id: string;
  title: string;
  collection: string;
  source: string;
  visual_style: "icon" | "banner";
  preview_url: string;
  download_url: string;
  license?: string;
}

const QUICK_TERMS = [
  "impresora",
  "laptop",
  "correo",
  "red",
  "clave",
  "telefono",
  "bodega",
  "servidor",
  "seguridad",
  "camara",
  "compras",
  "carpeta",
];

export function CatalogVisualPicker({
  value,
  onChange,
  catalogId,
  token,
  serviceNameHint,
  categoryNameHint,
}: {
  value: CatalogVisualValue;
  onChange: (next: CatalogVisualValue) => void;
  catalogId: string;
  token?: string;
  serviceNameHint?: string;
  categoryNameHint?: string;
}) {
  const [tab, setTab] = useState<"presets" | "public" | "upload">("presets");
  const [publicSource, setPublicSource] = useState<"iconify" | "photos">("iconify");
  const [searchQ, setSearchQ] = useState("");
  const [searching, setSearching] = useState(false);
  const [results, setResults] = useState<PublicVisualResult[]>([]);
  const [searchNote, setSearchNote] = useState<string | null>(null);
  const [importingId, setImportingId] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);

  const authHdr: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};

  const runPublicSearch = async (queryOverride?: string, sourceOverride?: "iconify" | "photos") => {
    const q = (queryOverride ?? searchQ).trim();
    const src = sourceOverride ?? publicSource;
    if (q.length < 2) return;
    setSearching(true);
    setErr(null);
    setSearchNote(null);
    try {
      const params = new URLSearchParams({ q, source: src, limit: "16" });
      const res = await fetch(`/api/v1/catalog-visuals/search?${params.toString()}`, {
        headers: authHdr,
      });
      if (!res.ok) {
        const d = await res.json().catch(() => ({}));
        throw new Error(d.detail || "No se pudo buscar en la librería pública.");
      }
      const data = await res.json();
      setResults(data.results || []);
      setSearchNote(data.note || null);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Error buscando imágenes.");
    } finally {
      setSearching(false);
    }
  };

  const handleImportPublic = async (item: PublicVisualResult) => {
    setImportingId(item.id);
    setErr(null);
    try {
      const res = await fetch("/api/v1/catalog-visuals/import", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...authHdr },
        body: JSON.stringify({
          url: item.download_url,
          catalog_id: catalogId,
          filename_hint: item.title.slice(0, 32),
        }),
      });
      if (!res.ok) {
        const d = await res.json().catch(() => ({}));
        throw new Error(d.detail || "No se pudo importar la imagen.");
      }
      const data = await res.json();
      onChange({
        ...value,
        image_media_id: data.media_id,
        image_url: data.image_url,
        visual_style: item.visual_style,
      });
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Error importando imagen.");
    } finally {
      setImportingId(null);
    }
  };

  const handleUploadFile = async (file: File) => {
    if (!file.type.startsWith("image/")) {
      setErr("Selecciona una imagen válida (PNG, JPG, WebP o SVG).");
      return;
    }
    if (file.size > 3 * 1024 * 1024) {
      setErr("La imagen excede 3 MB.");
      return;
    }
    setUploading(true);
    setErr(null);
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("catalog_id", catalogId);
      const res = await fetch("/api/v1/media/upload", {
        method: "POST",
        headers: authHdr,
        body: form,
      });
      if (!res.ok) {
        const d = await res.json().catch(() => ({}));
        throw new Error(d.detail || "No se pudo subir la imagen.");
      }
      const data = await res.json();
      const isSvg = (file.type || "").includes("svg");
      onChange({
        ...value,
        image_media_id: data.id,
        image_url: `/api/v1/media/${data.id}`,
        visual_style: isSvg ? "icon" : value.visual_style,
      });
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Error subiendo imagen.");
    } finally {
      setUploading(false);
    }
  };

  const handleAutoSuggest = () => {
    const preset = suggestPresetClient(serviceNameHint || "", categoryNameHint);
    onChange({
      ...value,
      icon_name: preset.icon_name,
      accent_color: preset.accent_color,
      image_media_id: null,
      image_url: null,
      visual_style: "icon",
    });
  };

  return (
    <div
      className="space-y-3 rounded-2xl border border-slate-200 bg-slate-50/70 p-3.5"
      onPaste={(e) => {
        if (tab !== "upload") return;
        for (const item of Array.from(e.clipboardData.items)) {
          if (item.kind === "file" && item.type.startsWith("image/")) {
            const f = item.getAsFile();
            if (f) {
              e.preventDefault();
              handleUploadFile(
                new File([f], `catalogo_${Date.now()}.png`, { type: f.type || "image/png" })
              );
              break;
            }
          }
        }
      }}
    >
      {/* Live Mini Preview + Style Toggle */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white p-2.5">
        <div className="flex items-center gap-2.5">
          {value.visual_style === "banner" && value.image_url ? (
            <img
              src={value.image_url}
              alt="Vista previa"
              className="h-11 w-16 rounded-lg border border-slate-200 object-cover"
            />
          ) : (
            <CatalogVisualTile
              iconName={value.icon_name}
              imageUrl={value.image_url}
              accentColor={value.accent_color}
              fallbackName={serviceNameHint}
              categoryName={categoryNameHint}
            />
          )}
          <div>
            <p className="text-[11px] font-semibold text-slate-800">
              Apariencia en el Catálogo
            </p>
            <p className="text-[10px] text-slate-500">
              {value.image_url
                ? value.visual_style === "banner"
                  ? "Banner fotográfico guardado localmente"
                  : "Ícono / imagen guardada localmente"
                : `Ícono temático (${value.icon_name})`}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {value.image_url && (
            <>
              <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-[10px]">
                <button
                  type="button"
                  onClick={() => onChange({ ...value, visual_style: "icon" })}
                  className={`cursor-pointer rounded-md px-2 py-0.5 font-semibold ${
                    value.visual_style === "icon"
                      ? "bg-white text-violet-700 shadow-2xs"
                      : "text-slate-500"
                  }`}
                >
                  Ícono 48px
                </button>
                <button
                  type="button"
                  onClick={() => onChange({ ...value, visual_style: "banner" })}
                  className={`cursor-pointer rounded-md px-2 py-0.5 font-semibold ${
                    value.visual_style === "banner"
                      ? "bg-white text-violet-700 shadow-2xs"
                      : "text-slate-500"
                  }`}
                >
                  Banner Foto
                </button>
              </div>
              <button
                type="button"
                title="Quitar imagen y volver a ícono"
                onClick={() =>
                  onChange({
                    ...value,
                    image_media_id: null,
                    image_url: null,
                    visual_style: "icon",
                  })
                }
                className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-rose-200 bg-rose-50 px-2 py-1 text-[10px] font-semibold text-rose-700 hover:bg-rose-100"
              >
                <Trash2 className="h-3 w-3" />
                Quitar
              </button>
            </>
          )}
          <button
            type="button"
            onClick={handleAutoSuggest}
            className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-violet-200 bg-violet-50 px-2.5 py-1 text-[10px] font-semibold text-violet-700 hover:bg-violet-100"
          >
            <Sparkles className="h-3 w-3" />
            Sugerir
          </button>
        </div>
      </div>

      {/* Mode Tabs */}
      <div className="flex flex-wrap gap-1.5 text-[11px]">
        <button
          type="button"
          onClick={() => setTab("presets")}
          className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full px-3 py-1 font-semibold transition ${
            tab === "presets"
              ? "bg-violet-600 text-white"
              : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-100"
          }`}
        >
          <LayoutGrid className="h-3 w-3" />
          Galería Temática
        </button>
        <button
          type="button"
          onClick={() => {
            setTab("public");
            if (!searchQ && (serviceNameHint || categoryNameHint)) {
              const seed = (categoryNameHint || serviceNameHint || "").split(/\s+/).slice(0, 2).join(" ");
              setSearchQ(seed);
            }
          }}
          className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full px-3 py-1 font-semibold transition ${
            tab === "public"
              ? "bg-violet-600 text-white"
              : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-100"
          }`}
        >
          <Globe className="h-3 w-3" />
          Librería Pública (Iconify / Fotos)
        </button>
        <button
          type="button"
          onClick={() => setTab("upload")}
          className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full px-3 py-1 font-semibold transition ${
            tab === "upload"
              ? "bg-violet-600 text-white"
              : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-100"
          }`}
        >
          <Upload className="h-3 w-3" />
          Subir / Pegar
        </button>
      </div>

      {err && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-1.5 text-[11px] text-rose-700">
          {err}
        </div>
      )}

      {/* TAB 1: Curated Local Presets */}
      {tab === "presets" && (
        <div className="space-y-2.5">
          <div className="grid max-h-44 grid-cols-3 gap-1.5 overflow-y-auto pr-1 sm:grid-cols-4">
            {CATALOG_VISUAL_PRESETS.map((p) => {
              const selected = !value.image_url && value.icon_name === p.icon_name;
              const Icon = p.Icon;
              return (
                <button
                  key={p.icon_name}
                  type="button"
                  onClick={() =>
                    onChange({
                      ...value,
                      icon_name: p.icon_name,
                      accent_color: p.accent_color,
                      image_media_id: null,
                      image_url: null,
                      visual_style: "icon",
                    })
                  }
                  className={`flex cursor-pointer items-center gap-2 rounded-xl border px-2 py-1.5 text-left transition ${
                    selected
                      ? "border-violet-500 bg-violet-50 ring-1 ring-violet-400"
                      : "border-slate-200 bg-white hover:border-slate-300"
                  }`}
                >
                  <span
                    className="flex h-6 w-6 shrink-0 items-center justify-center rounded-lg"
                    style={{ backgroundColor: `${p.accent_color}18`, color: p.accent_color }}
                  >
                    <Icon className="h-3.5 w-3.5" />
                  </span>
                  <span className="truncate text-[10px] font-medium text-slate-700">
                    {p.label}
                  </span>
                </button>
              );
            })}
          </div>

          <div className="flex flex-wrap items-center gap-1.5 pt-1">
            <span className="text-[10px] font-semibold text-slate-500">Color:</span>
            {ACCENT_SWATCHES.map((hex) => (
              <button
                key={hex}
                type="button"
                title={hex}
                onClick={() => onChange({ ...value, accent_color: hex })}
                className={`flex h-5 w-5 cursor-pointer items-center justify-center rounded-full border-2 transition ${
                  value.accent_color === hex ? "scale-110 border-slate-900" : "border-white"
                }`}
                style={{ backgroundColor: hex }}
              >
                {value.accent_color === hex && <Check className="h-2.5 w-2.5 text-white" />}
              </button>
            ))}
          </div>
        </div>
      )}

      {/* TAB 2: Public Library Search (Iconify + Wikimedia/Openverse) */}
      {tab === "public" && (
        <div className="space-y-2.5">
          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5 text-[11px]">
              <button
                type="button"
                onClick={() => {
                  setPublicSource("iconify");
                  if (searchQ.trim().length >= 2) runPublicSearch(searchQ, "iconify");
                }}
                className={`cursor-pointer rounded-md px-2.5 py-1 font-semibold ${
                  publicSource === "iconify"
                    ? "bg-violet-600 text-white"
                    : "text-slate-600 hover:bg-slate-100"
                }`}
              >
                Íconos a Color (Iconify)
              </button>
              <button
                type="button"
                onClick={() => {
                  setPublicSource("photos");
                  if (searchQ.trim().length >= 2) runPublicSearch(searchQ, "photos");
                }}
                className={`cursor-pointer rounded-md px-2.5 py-1 font-semibold ${
                  publicSource === "photos"
                    ? "bg-violet-600 text-white"
                    : "text-slate-600 hover:bg-slate-100"
                }`}
              >
                Fotos Libres (Wikimedia / Openverse)
              </button>
            </div>
          </div>

          <div className="flex gap-1.5">
            <div className="relative flex-1">
              <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
              <input
                type="text"
                value={searchQ}
                onChange={(e) => setSearchQ(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    runPublicSearch();
                  }
                }}
                placeholder="Buscar en español o inglés (ej. impresora, correo, laptop, bodega)..."
                className="w-full rounded-xl border border-slate-200 bg-white py-1.5 pl-8 pr-3 text-xs"
              />
            </div>
            <button
              type="button"
              disabled={searching || searchQ.trim().length < 2}
              onClick={() => runPublicSearch()}
              className="gradient-primary inline-flex cursor-pointer items-center gap-1 rounded-xl px-3.5 py-1.5 text-xs font-semibold text-white disabled:opacity-50"
            >
              {searching ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Search className="h-3.5 w-3.5" />}
              Buscar
            </button>
          </div>

          <div className="flex flex-wrap gap-1">
            {QUICK_TERMS.map((term) => (
              <button
                key={term}
                type="button"
                onClick={() => {
                  setSearchQ(term);
                  runPublicSearch(term);
                }}
                className="cursor-pointer rounded-full border border-slate-200 bg-white px-2 py-0.5 text-[10px] font-medium text-slate-600 hover:border-violet-300 hover:text-violet-700"
              >
                {term}
              </button>
            ))}
          </div>

          {searchNote && (
            <p className="rounded-lg bg-amber-50 px-2.5 py-1.5 text-[11px] text-amber-800">
              {searchNote}
            </p>
          )}

          {results.length > 0 && (
            <div className="grid max-h-52 grid-cols-4 gap-2 overflow-y-auto pr-1 sm:grid-cols-6">
              {results.map((r) => {
                const busy = importingId === r.id;
                return (
                  <button
                    key={r.id}
                    type="button"
                    disabled={importingId !== null}
                    onClick={() => handleImportPublic(r)}
                    title={`${r.title} (${r.collection}) — Clic para importar y guardar localmente`}
                    className="group relative flex cursor-pointer flex-col items-center justify-center rounded-xl border border-slate-200 bg-white p-2 transition hover:border-violet-400 hover:shadow-xs disabled:opacity-50"
                  >
                    {r.visual_style === "banner" ? (
                      <img
                        src={r.preview_url}
                        alt={r.title}
                        className="h-12 w-full rounded-lg object-cover"
                        loading="lazy"
                      />
                    ) : (
                      <img
                        src={r.preview_url}
                        alt={r.title}
                        className="h-9 w-9 object-contain"
                        loading="lazy"
                      />
                    )}
                    <span className="mt-1 w-full truncate text-center text-[9px] text-slate-500">
                      {r.title}
                    </span>
                    {busy && (
                      <span className="absolute inset-0 flex items-center justify-center rounded-xl bg-white/80">
                        <Loader2 className="h-4 w-4 animate-spin text-violet-600" />
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          )}

          <p className="text-[10px] text-slate-400">
            Al hacer clic en un resultado, se descarga y guarda en tu base de datos local para cargar al instante sin depender de internet externo.
          </p>
        </div>
      )}

      {/* TAB 3: Upload / Paste */}
      {tab === "upload" && (
        <div
          onClick={() => fileRef.current?.click()}
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            const f = e.dataTransfer.files?.[0];
            if (f) handleUploadFile(f);
          }}
          className="flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-slate-300 bg-white px-4 py-5 text-center transition hover:border-violet-400"
        >
          {uploading ? (
            <Loader2 className="mb-1.5 h-5 w-5 animate-spin text-violet-600" />
          ) : (
            <ImagePlus className="mb-1.5 h-5 w-5 text-violet-600" />
          )}
          <p className="text-xs font-medium text-slate-700">
            {uploading
              ? "Guardando imagen..."
              : "Haz clic para subir una foto/ícono, arrástrala o pégala con Ctrl+V"}
          </p>
          <p className="mt-0.5 text-[10px] text-slate-400">
            PNG, JPG, WebP o SVG · Máximo 3 MB · Guardado local en PostgreSQL
          </p>
          <input
            ref={fileRef}
            type="file"
            accept="image/png,image/jpeg,image/webp,image/svg+xml,image/gif"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) handleUploadFile(f);
              e.target.value = "";
            }}
            className="hidden"
          />
        </div>
      )}
    </div>
  );
}
