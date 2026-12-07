import { useEffect, useState } from "react";
import { CheckCircle2, Gauge, Sparkles } from "lucide-react";
import { apiFetch } from "../../lib/api";

interface MatrixCell {
  impact: "alto" | "medio" | "bajo";
  urgency: "critica" | "moderada" | "nula";
  priority_code: string;
  sla_response_minutes: number;
  sla_resolution_minutes: number;
}

interface PriorityItem {
  id: string;
  code: string;
  name: string;
  level: number;
  color: string;
  response_target_minutes: number;
  resolution_target_minutes: number;
}

interface PriorityMatrixEditorProps {
  catalogId: string;
  token: string;
  categoryId?: string;
  onSaved?: () => void;
}

const IMPACTS: Array<{ key: MatrixCell["impact"]; label: string }> = [
  { key: "alto", label: "Impacto Alto" },
  { key: "medio", label: "Impacto Medio" },
  { key: "bajo", label: "Impacto Bajo" },
];

const URGENCIES: Array<{ key: MatrixCell["urgency"]; label: string }> = [
  { key: "critica", label: "Urgencia Crítica" },
  { key: "moderada", label: "Urgencia Moderada" },
  { key: "nula", label: "Urgencia Baja/Nula" },
];

const PRIO_COLORS: Record<string, string> = {
  critica: "bg-red-100 text-red-800 border-red-200",
  alta: "bg-orange-100 text-orange-800 border-orange-200",
  media: "bg-violet-100 text-violet-800 border-violet-200",
  baja: "bg-slate-100 text-slate-700 border-slate-200",
};

export function PriorityMatrixEditor({
  catalogId,
  token,
  categoryId = "",
  onSaved,
}: PriorityMatrixEditorProps) {
  const [priorities, setPriorities] = useState<PriorityItem[]>([]);
  const [cells, setCells] = useState<MatrixCell[]>([]);
  const [previewImpact, setPreviewImpact] = useState<MatrixCell["impact"]>("alto");
  const [previewUrgency, setPreviewUrgency] = useState<MatrixCell["urgency"]>("critica");
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadData = async () => {
    if (!catalogId) return;
    try {
      const qs = categoryId ? `?category_id=${categoryId}` : "";
      const [pRows, mRows] = await Promise.all([
        apiFetch<PriorityItem[]>(`/api/v1/catalogs/${catalogId}/priorities`, token),
        apiFetch<MatrixCell[]>(`/api/v1/catalogs/${catalogId}/priority-matrix${qs}`, token),
      ]);
      setPriorities(pRows);
      setCells(mRows);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando matriz de prioridades");
    }
  };

  useEffect(() => {
    loadData();
  }, [catalogId, categoryId, token]);

  const applyDefaults = async () => {
    setError(null);
    setMsg(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/priorities/apply-recommended`, token, {
        method: "POST",
      });
      const qs = categoryId ? `?category_id=${categoryId}` : "";
      await apiFetch(`/api/v1/catalogs/${catalogId}/priority-matrix/apply-recommended${qs}`, token, {
        method: "POST",
      });
      await loadData();
      setMsg("Prioridades y matriz 3×3 ITIL precargadas.");
      onSaved?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error precargando matriz");
    }
  };

  const getCell = (impact: MatrixCell["impact"], urgency: MatrixCell["urgency"]): MatrixCell => {
    return (
      cells.find((c) => c.impact === impact && c.urgency === urgency) || {
        impact,
        urgency,
        priority_code: "media",
        sla_response_minutes: 60,
        sla_resolution_minutes: 480,
      }
    );
  };

  const updateCell = (
    impact: MatrixCell["impact"],
    urgency: MatrixCell["urgency"],
    patch: Partial<MatrixCell>
  ) => {
    setCells((prev) => {
      const exists = prev.some((c) => c.impact === impact && c.urgency === urgency);
      if (exists) {
        return prev.map((c) =>
          c.impact === impact && c.urgency === urgency ? { ...c, ...patch } : c
        );
      }
      return [...prev, { ...getCell(impact, urgency), ...patch }];
    });
  };

  const saveMatrix = async () => {
    setSaving(true);
    setError(null);
    setMsg(null);
    try {
      const fullGrid: MatrixCell[] = [];
      for (const imp of IMPACTS) {
        for (const urg of URGENCIES) {
          fullGrid.push(getCell(imp.key, urg.key));
        }
      }
      const qs = categoryId ? `?category_id=${categoryId}` : "";
      await apiFetch(`/api/v1/catalogs/${catalogId}/priority-matrix${qs}`, token, {
        method: "PUT",
        body: JSON.stringify(fullGrid),
      });
      setMsg("Matriz Impacto × Urgencia guardada correctamente.");
      onSaved?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error guardando matriz");
    } finally {
      setSaving(false);
    }
  };

  const previewCell = getCell(previewImpact, previewUrgency);
  const prioOptions = priorities.length
    ? priorities.map((p) => ({ code: p.code, name: p.name }))
    : [
        { code: "critica", name: "Crítica" },
        { code: "alta", name: "Alta" },
        { code: "media", name: "Media" },
        { code: "baja", name: "Baja" },
      ];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Gauge className="h-5 w-5 text-violet-600" />
          <h3 className="text-base font-semibold text-slate-900">
            Matriz de Prioridades (Impacto × Urgencia)
          </h3>
        </div>
        <button
          type="button"
          onClick={applyDefaults}
          className="flex cursor-pointer items-center gap-1.5 rounded-full border border-violet-200 bg-violet-50 px-4 py-1.5 text-xs font-semibold text-violet-800 hover:bg-violet-100"
        >
          <Sparkles className="h-3.5 w-3.5" /> Cargar matriz ITIL recomendada
        </button>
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

      {/* Live preview simulator */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-violet-100 bg-violet-50/40 p-4">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="font-semibold text-violet-900">Vista previa en vivo:</span>
          <select
            value={previewImpact}
            onChange={(e) => setPreviewImpact(e.target.value as MatrixCell["impact"])}
            className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs"
          >
            {IMPACTS.map((i) => (
              <option key={i.key} value={i.key}>
                {i.label}
              </option>
            ))}
          </select>
          <span className="text-slate-400">×</span>
          <select
            value={previewUrgency}
            onChange={(e) => setPreviewUrgency(e.target.value as MatrixCell["urgency"])}
            className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs"
          >
            {URGENCIES.map((u) => (
              <option key={u.key} value={u.key}>
                {u.label}
              </option>
            ))}
          </select>
          <span className="text-slate-400">→</span>
          <span
            className={`rounded-full border px-3 py-1 text-xs font-bold uppercase ${
              PRIO_COLORS[previewCell.priority_code] || "bg-slate-100 text-slate-800"
            }`}
          >
            {previewCell.priority_code}
          </span>
        </div>
        <p className="text-xs text-slate-600">
          Respuesta: <strong>{previewCell.sla_response_minutes} min</strong> · Resolución:{" "}
          <strong>{previewCell.sla_resolution_minutes} min</strong>
        </p>
      </div>

      {/* Editable 3x3 grid */}
      <div className="overflow-x-auto rounded-2xl border border-slate-200">
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-50 text-[11px] text-slate-600">
            <tr>
              <th className="p-3">Impacto \ Urgencia</th>
              {URGENCIES.map((u) => (
                <th key={u.key} className="p-3">
                  {u.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {IMPACTS.map((imp) => (
              <tr key={imp.key}>
                <td className="bg-slate-50/50 p-3 font-semibold text-slate-700">{imp.label}</td>
                {URGENCIES.map((urg) => {
                  const c = getCell(imp.key, urg.key);
                  return (
                    <td key={urg.key} className="p-3 align-top">
                      <div className="space-y-1.5 rounded-xl border border-slate-200 bg-white p-2.5">
                        <select
                          value={c.priority_code}
                          onChange={(e) =>
                            updateCell(imp.key, urg.key, { priority_code: e.target.value })
                          }
                          className={`w-full rounded-lg border px-2 py-1 text-xs font-semibold ${
                            PRIO_COLORS[c.priority_code] || "border-slate-200 bg-white"
                          }`}
                        >
                          {prioOptions.map((p) => (
                            <option key={p.code} value={p.code}>
                              {p.name}
                            </option>
                          ))}
                        </select>
                        <div className="grid grid-cols-2 gap-1.5">
                          <label className="block text-[10px] text-slate-500">
                            Resp (min)
                            <input
                              type="number"
                              min={1}
                              value={c.sla_response_minutes}
                              onChange={(e) =>
                                updateCell(imp.key, urg.key, {
                                  sla_response_minutes: Math.max(1, Number(e.target.value) || 15),
                                })
                              }
                              className="mt-0.5 w-full rounded border border-slate-200 px-1.5 py-0.5 text-xs text-slate-800"
                            />
                          </label>
                          <label className="block text-[10px] text-slate-500">
                            Resol (min)
                            <input
                              type="number"
                              min={1}
                              value={c.sla_resolution_minutes}
                              onChange={(e) =>
                                updateCell(imp.key, urg.key, {
                                  sla_resolution_minutes: Math.max(1, Number(e.target.value) || 60),
                                })
                              }
                              className="mt-0.5 w-full rounded border border-slate-200 px-1.5 py-0.5 text-xs text-slate-800"
                            />
                          </label>
                        </div>
                      </div>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="flex justify-end">
        <button
          type="button"
          disabled={saving}
          onClick={saveMatrix}
          className="gradient-primary cursor-pointer rounded-full px-6 py-2 text-xs font-semibold text-white shadow-sm disabled:opacity-50"
        >
          {saving ? "Guardando..." : "Guardar matriz de prioridades"}
        </button>
      </div>
    </div>
  );
}
