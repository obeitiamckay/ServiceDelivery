import { useEffect, useState } from "react";
import {
  CheckCircle2,
  FileText,
  MessageSquareText,
  Plus,
  Save,
  Star,
  Trash2,
} from "lucide-react";
import { apiFetch } from "../../lib/api";

interface ProductivityConfig {
  enabled: boolean;
  scale_max: number;
  question_text: string;
  comment_prompt: string;
  block_resolve_with_open_tasks: boolean;
}

interface CannedItem {
  id: string;
  title: string;
  shortcut: string | null;
  category_tag: string | null;
  body: string;
  is_internal_default: boolean;
}

interface TemplateItem {
  id: string;
  name: string;
  ticket_type: "incidente" | "solicitud";
  default_title: string;
  default_description: string;
  default_priority_code: string;
  default_tasks: Array<{ title: string }>;
}

export function ProductivityConfigEditor({
  catalogId,
  token,
  onSaved,
}: {
  catalogId: string;
  token: string;
  onSaved?: () => void;
}) {
  const [cfg, setCfg] = useState<ProductivityConfig>({
    enabled: true,
    scale_max: 5,
    question_text: "¿Qué tan satisfecho estás con la atención recibida en este ticket?",
    comment_prompt: "Comentarios adicionales (opcional)",
    block_resolve_with_open_tasks: false,
  });
  const [canned, setCanned] = useState<CannedItem[]>([]);
  const [templates, setTemplates] = useState<TemplateItem[]>([]);

  // New canned response
  const [cTitle, setCTitle] = useState("");
  const [cShortcut, setCShortcut] = useState("");
  const [cBody, setCBody] = useState("");
  const [cInternal, setCInternal] = useState(false);

  // New ticket template
  const [tName, setTName] = useState("");
  const [tType, setTType] = useState<"incidente" | "solicitud">("solicitud");
  const [tDefTitle, setTDefTitle] = useState("");
  const [tDefDesc, setTDefDesc] = useState("");
  const [tPrio, setTPrio] = useState("media");
  const [tTasksText, setTTasksText] = useState("");

  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadAll = async () => {
    if (!catalogId) return;
    try {
      const [pCfg, cRows, tRows] = await Promise.all([
        apiFetch<ProductivityConfig>(
          `/api/v1/catalogs/${catalogId}/productivity-config`,
          token
        ),
        apiFetch<CannedItem[]>(`/api/v1/catalogs/${catalogId}/canned-responses`, token),
        apiFetch<TemplateItem[]>(`/api/v1/catalogs/${catalogId}/ticket-templates`, token),
      ]);
      setCfg(pCfg);
      setCanned(cRows);
      setTemplates(tRows);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando productividad");
    }
  };

  useEffect(() => {
    loadAll();
  }, [catalogId, token]);

  const handleSaveConfig = async () => {
    setError(null);
    setMsg(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/productivity-config`, token, {
        method: "PUT",
        body: JSON.stringify(cfg),
      });
      setMsg("Política de tareas y encuesta CSAT guardada.");
      onSaved?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error guardando configuración");
    }
  };

  const handleCreateCanned = async () => {
    if (!cTitle.trim() || !cBody.trim()) return;
    setError(null);
    setMsg(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/canned-responses`, token, {
        method: "POST",
        body: JSON.stringify({
          title: cTitle.trim(),
          shortcut: cShortcut.trim() || null,
          body: cBody.trim(),
          is_internal_default: cInternal,
        }),
      });
      setCTitle("");
      setCShortcut("");
      setCBody("");
      setCInternal(false);
      await loadAll();
      setMsg("Respuesta predefinida creada.");
      onSaved?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error creando respuesta predefinida");
    }
  };

  const handleDeleteCanned = async (id: string) => {
    await apiFetch(`/api/v1/catalogs/${catalogId}/canned-responses/${id}`, token, {
      method: "DELETE",
    });
    await loadAll();
  };

  const handleCreateTemplate = async () => {
    if (!tName.trim() || !tDefTitle.trim() || !tDefDesc.trim()) return;
    setError(null);
    setMsg(null);
    const defaultTasks = tTasksText
      .split("\n")
      .map((line) => line.trim())
      .filter(Boolean)
      .map((title) => ({ title }));
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/ticket-templates`, token, {
        method: "POST",
        body: JSON.stringify({
          name: tName.trim(),
          ticket_type: tType,
          default_title: tDefTitle.trim(),
          default_description: tDefDesc.trim(),
          default_priority_code: tPrio,
          default_tasks: defaultTasks,
        }),
      });
      setTName("");
      setTDefTitle("");
      setTDefDesc("");
      setTTasksText("");
      await loadAll();
      setMsg("Plantilla de ticket creada.");
      onSaved?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error creando plantilla");
    }
  };

  const handleDeleteTemplate = async (id: string) => {
    await apiFetch(`/api/v1/catalogs/${catalogId}/ticket-templates/${id}`, token, {
      method: "DELETE",
    });
    await loadAll();
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2">
        <Star className="h-5 w-5 text-violet-600" />
        <div>
          <h3 className="text-base font-semibold text-slate-900">
            Productividad del Agente, Plantillas y Encuesta CSAT
          </h3>
          <p className="text-xs text-slate-500">
            Controla bloqueo por tareas abiertas, escala de encuesta de satisfacción, respuestas
            predefinidas y plantillas de ticket.
          </p>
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

      {/* Tasks block & CSAT settings */}
      <div className="space-y-3 rounded-2xl border border-slate-200 p-4 text-xs">
        <h4 className="font-semibold text-slate-800">Política de Tareas y Encuesta CSAT</h4>
        <div className="grid gap-3 md:grid-cols-2">
          <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-slate-200 bg-slate-50/50 px-3 py-2">
            <input
              type="checkbox"
              checked={cfg.block_resolve_with_open_tasks}
              onChange={(e) =>
                setCfg({ ...cfg, block_resolve_with_open_tasks: e.target.checked })
              }
            />
            <span>No permitir resolver un ticket mientras existan tareas abiertas</span>
          </label>
          <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-slate-200 bg-slate-50/50 px-3 py-2">
            <input
              type="checkbox"
              checked={cfg.enabled}
              onChange={(e) => setCfg({ ...cfg, enabled: e.target.checked })}
            />
            <span>Habilitar encuesta de satisfacción (CSAT) al resolver/cerrar</span>
          </label>
        </div>

        <div className="grid gap-3 md:grid-cols-3">
          <div>
            <label className="mb-1 block text-[11px] font-medium text-slate-600">
              Escala de satisfacción
            </label>
            <select
              value={cfg.scale_max}
              onChange={(e) => setCfg({ ...cfg, scale_max: Number(e.target.value) })}
              className="w-full rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs"
            >
              <option value={3}>1 a 3 (Simple)</option>
              <option value={5}>1 a 5 (Estrellas clásico)</option>
              <option value={10}>1 a 10 (Escala NPS)</option>
            </select>
          </div>
          <div className="md:col-span-2">
            <label className="mb-1 block text-[11px] font-medium text-slate-600">
              Pregunta de la encuesta
            </label>
            <input
              value={cfg.question_text}
              onChange={(e) => setCfg({ ...cfg, question_text: e.target.value })}
              className="w-full rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
            />
          </div>
        </div>
        <div className="flex justify-end">
          <button
            type="button"
            onClick={handleSaveConfig}
            className="gradient-primary inline-flex cursor-pointer items-center gap-1.5 rounded-full px-5 py-1.5 text-xs font-semibold text-white"
          >
            <Save className="h-3.5 w-3.5" /> Guardar política y CSAT
          </button>
        </div>
      </div>

      {/* Canned responses */}
      <div className="space-y-3 rounded-2xl border border-slate-200 p-4">
        <div className="flex items-center gap-2">
          <MessageSquareText className="h-4 w-4 text-violet-600" />
          <h4 className="text-xs font-semibold text-slate-800">
            Respuestas Predefinidas ({canned.length})
          </h4>
        </div>
        <div className="grid gap-2 md:grid-cols-3">
          <input
            value={cTitle}
            onChange={(e) => setCTitle(e.target.value)}
            placeholder="Título (ej. Instrucciones reinicio VPN)"
            className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs md:col-span-2"
          />
          <input
            value={cShortcut}
            onChange={(e) => setCShortcut(e.target.value)}
            placeholder="Atajo (ej. /vpn)"
            className="rounded-xl border border-slate-200 px-3 py-1.5 font-mono text-xs"
          />
        </div>
        <textarea
          rows={2}
          value={cBody}
          onChange={(e) => setCBody(e.target.value)}
          placeholder="Texto de la respuesta rápida..."
          className="w-full rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
        />
        <div className="flex items-center justify-between text-xs">
          <label className="flex cursor-pointer items-center gap-1.5 text-slate-600">
            <input
              type="checkbox"
              checked={cInternal}
              onChange={(e) => setCInternal(e.target.checked)}
            />
            Marcar por defecto como nota interna privada
          </label>
          <button
            type="button"
            onClick={handleCreateCanned}
            className="inline-flex cursor-pointer items-center gap-1 rounded-full bg-slate-900 px-4 py-1.5 text-xs font-semibold text-white"
          >
            <Plus className="h-3.5 w-3.5" /> Agregar respuesta
          </button>
        </div>

        <div className="space-y-1.5">
          {canned.map((c) => (
            <div
              key={c.id}
              className="flex items-start justify-between gap-2 rounded-xl border border-slate-100 bg-slate-50/70 p-2.5 text-xs"
            >
              <div>
                <div className="flex items-center gap-2">
                  <span className="font-semibold text-slate-900">{c.title}</span>
                  {c.shortcut && (
                    <span className="rounded bg-violet-100 px-1.5 py-0.5 font-mono text-[10px] font-bold text-violet-800">
                      {c.shortcut}
                    </span>
                  )}
                  {c.is_internal_default && (
                    <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800">
                      Nota interna
                    </span>
                  )}
                </div>
                <p className="mt-0.5 text-[11px] text-slate-600">{c.body}</p>
              </div>
              <button
                type="button"
                onClick={() => handleDeleteCanned(c.id)}
                className="cursor-pointer text-slate-400 hover:text-red-600"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
        </div>
      </div>

      {/* Ticket Templates */}
      <div className="space-y-3 rounded-2xl border border-slate-200 p-4">
        <div className="flex items-center gap-2">
          <FileText className="h-4 w-4 text-violet-600" />
          <h4 className="text-xs font-semibold text-slate-800">
            Plantillas de Ticket con Tareas Predefinidas ({templates.length})
          </h4>
        </div>
        <div className="grid gap-2 md:grid-cols-3">
          <input
            value={tName}
            onChange={(e) => setTName(e.target.value)}
            placeholder="Nombre de plantilla (ej. Alta nuevo colaborador)"
            className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
          />
          <select
            value={tType}
            onChange={(e) => setTType(e.target.value as "incidente" | "solicitud")}
            className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
          >
            <option value="incidente">Incidente</option>
            <option value="solicitud">Solicitud</option>
          </select>
          <select
            value={tPrio}
            onChange={(e) => setTPrio(e.target.value)}
            className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
          >
            <option value="critica">Prioridad: Crítica</option>
            <option value="alta">Prioridad: Alta</option>
            <option value="media">Prioridad: Media</option>
            <option value="baja">Prioridad: Baja</option>
          </select>
        </div>
        <input
          value={tDefTitle}
          onChange={(e) => setTDefTitle(e.target.value)}
          placeholder="Título predeterminado del ticket"
          className="w-full rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
        />
        <div className="grid gap-2 md:grid-cols-2">
          <textarea
            rows={2}
            value={tDefDesc}
            onChange={(e) => setTDefDesc(e.target.value)}
            placeholder="Descripción predeterminada..."
            className="w-full rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
          />
          <textarea
            rows={2}
            value={tTasksText}
            onChange={(e) => setTTasksText(e.target.value)}
            placeholder="Tareas automáticas (una por línea, ej. Crear cuenta AD)"
            className="w-full rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
          />
        </div>
        <div className="flex justify-end">
          <button
            type="button"
            onClick={handleCreateTemplate}
            className="inline-flex cursor-pointer items-center gap-1 rounded-full bg-slate-900 px-4 py-1.5 text-xs font-semibold text-white"
          >
            <Plus className="h-3.5 w-3.5" /> Agregar plantilla
          </button>
        </div>

        <div className="space-y-1.5">
          {templates.map((tpl) => (
            <div
              key={tpl.id}
              className="flex items-start justify-between gap-2 rounded-xl border border-slate-100 bg-slate-50/70 p-2.5 text-xs"
            >
              <div>
                <div className="flex items-center gap-2">
                  <span className="font-semibold text-slate-900">{tpl.name}</span>
                  <span className="rounded bg-slate-200 px-1.5 py-0.5 text-[10px] uppercase">
                    {tpl.ticket_type}
                  </span>
                  <span className="text-[10px] text-slate-500">
                    {tpl.default_tasks.length} tarea(s) predefinida(s)
                  </span>
                </div>
                <p className="text-[11px] text-slate-600">{tpl.default_title}</p>
              </div>
              <button
                type="button"
                onClick={() => handleDeleteTemplate(tpl.id)}
                className="cursor-pointer text-slate-400 hover:text-red-600"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
