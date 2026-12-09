import { useEffect, useState } from "react";
import { CalendarDays, CheckCircle2, Clock, Plus, Trash2 } from "lucide-react";
import { apiFetch } from "../../lib/api";

interface DayConfig {
  enabled: boolean;
  start: string;
  end: string;
}

interface HolidayItem {
  date: string;
  name: string;
}

interface ScheduleResponse {
  timezone: string;
  weekly_hours: Record<string, DayConfig>;
  holidays: HolidayItem[];
  daily_work_hours?: number;
  configured: boolean;
}

interface ScheduleConfigEditorProps {
  catalogId: string;
  token: string;
  onSaved?: () => void;
}

const DAYS: Array<{ key: string; label: string }> = [
  { key: "mon", label: "Lunes" },
  { key: "tue", label: "Martes" },
  { key: "wed", label: "Miércoles" },
  { key: "thu", label: "Jueves" },
  { key: "fri", label: "Viernes" },
  { key: "sat", label: "Sábado" },
  { key: "sun", label: "Domingo" },
];

const TIMEZONES = [
  "America/Panama",
  "America/Mexico_City",
  "America/Bogota",
  "America/Lima",
  "America/Costa_Rica",
  "America/Guatemala",
  "America/Santo_Domingo",
  "America/Santiago",
  "America/Argentina/Buenos_Aires",
  "America/New_York",
  "Europe/Madrid",
  "UTC",
];

const DEFAULT_HOURS: Record<string, DayConfig> = {
  mon: { enabled: true, start: "08:00", end: "17:00" },
  tue: { enabled: true, start: "08:00", end: "17:00" },
  wed: { enabled: true, start: "08:00", end: "17:00" },
  thu: { enabled: true, start: "08:00", end: "17:00" },
  fri: { enabled: true, start: "08:00", end: "17:00" },
  sat: { enabled: false, start: "09:00", end: "13:00" },
  sun: { enabled: false, start: "09:00", end: "13:00" },
};

export function ScheduleConfigEditor({ catalogId, token, onSaved }: ScheduleConfigEditorProps) {
  const [timezone, setTimezone] = useState("America/Panama");
  const [dailyWorkHours, setDailyWorkHours] = useState<number>(7.5);
  const [weeklyHours, setWeeklyHours] = useState<Record<string, DayConfig>>(DEFAULT_HOURS);
  const [holidays, setHolidays] = useState<HolidayItem[]>([]);
  const [newHolidayDate, setNewHolidayDate] = useState("");
  const [newHolidayName, setNewHolidayName] = useState("");
  const [slaModeNote, setSlaModeNote] = useState<"business_hours" | "24x7">("business_hours");
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!catalogId) return;
    apiFetch<ScheduleResponse>(`/api/v1/catalogs/${catalogId}/schedule`, token)
      .then((res) => {
        setTimezone(res.timezone || "America/Panama");
        setDailyWorkHours(res.daily_work_hours ?? 7.5);
        setWeeklyHours({ ...DEFAULT_HOURS, ...(res.weekly_hours || {}) });
        setHolidays(res.holidays || []);
      })
      .catch((e: Error) => setError(e.message));

    apiFetch<Array<{ id: string; is_default: boolean; calendar_mode: "business_hours" | "24x7" }>>(
      `/api/v1/catalogs/${catalogId}/sla-policies`,
      token
    )
      .then((pols) => {
        const def = pols.find((p) => p.is_default) || pols[0];
        if (def) setSlaModeNote(def.calendar_mode);
      })
      .catch(() => null);
  }, [catalogId, token]);

  const addHoliday = () => {
    if (!newHolidayDate || !newHolidayName.trim()) return;
    if (holidays.some((h) => h.date === newHolidayDate)) {
      setError("Ya existe un feriado para esa fecha.");
      return;
    }
    setError(null);
    setHolidays((prev) =>
      [...prev, { date: newHolidayDate, name: newHolidayName.trim() }].sort((a, b) =>
        a.date.localeCompare(b.date)
      )
    );
    setNewHolidayDate("");
    setNewHolidayName("");
  };

  const handleSave = async () => {
    const enabledCount = Object.values(weeklyHours).filter((d) => d.enabled).length;
    if (enabledCount === 0) {
      setError("Debes habilitar al menos un día laboral.");
      return;
    }
    setSaving(true);
    setError(null);
    setMsg(null);
    try {
      await apiFetch(`/api/v1/catalogs/${catalogId}/schedule`, token, {
        method: "PUT",
        body: JSON.stringify({
          timezone,
          weekly_hours: weeklyHours,
          holidays,
          daily_work_hours: dailyWorkHours,
        }),
      });
      // Sync default SLA policy calendar mode if one exists
      const pols = await apiFetch<Array<{ id: string; is_default: boolean }>>(
        `/api/v1/catalogs/${catalogId}/sla-policies`,
        token
      );
      const def = pols.find((p) => p.is_default);
      if (def) {
        await apiFetch(`/api/v1/catalogs/${catalogId}/sla-policies/${def.id}`, token, {
          method: "PATCH",
          body: JSON.stringify({ calendar_mode: slaModeNote }),
        });
      }
      setMsg("Horario laboral y feriados guardados correctamente.");
      onSaved?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error al guardar el horario");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Clock className="h-5 w-5 text-violet-600" />
          <h3 className="text-base font-semibold text-slate-900">
            Horario Laboral, Feriados y Modo de Reloj SLA
          </h3>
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

      <div className="grid gap-4 md:grid-cols-3">
        <div>
          <label className="mb-1 block text-xs font-medium text-slate-600">
            Zona horaria del catálogo
          </label>
          <select
            value={timezone}
            onChange={(e) => setTimezone(e.target.value)}
            className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm"
          >
            {TIMEZONES.map((tz) => (
              <option key={tz} value={tz}>
                {tz}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-slate-600">
            Jornada laboral neta para KPIs (horas/día)
          </label>
          <input
            type="number"
            min={1}
            max={24}
            step={0.5}
            value={dailyWorkHours}
            onChange={(e) => setDailyWorkHours(Math.max(0.5, Number(e.target.value) || 7.5))}
            className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm"
          />
          <p className="mt-1 text-[11px] text-slate-400">
            Base diaria (por defecto 7.5 h) para Utilización y Carga de Trabajo.
          </p>
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-slate-600">
            Modo de reloj para la política SLA predeterminada
          </label>
          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              onClick={() => setSlaModeNote("business_hours")}
              className={`cursor-pointer rounded-xl border px-3 py-2 text-left text-xs font-medium ${
                slaModeNote === "business_hours"
                  ? "border-violet-500 bg-violet-50 text-violet-900"
                  : "border-slate-200 text-slate-600 hover:bg-slate-50"
              }`}
            >
              Horario laboral
              <span className="block text-[10px] font-normal text-slate-500">
                Pausa fuera de turno y feriados
              </span>
            </button>
            <button
              type="button"
              onClick={() => setSlaModeNote("24x7")}
              className={`cursor-pointer rounded-xl border px-3 py-2 text-left text-xs font-medium ${
                slaModeNote === "24x7"
                  ? "border-orange-500 bg-orange-50 text-orange-900"
                  : "border-slate-200 text-slate-600 hover:bg-slate-50"
              }`}
            >
              Continuo 24×7
              <span className="block text-[10px] font-normal text-slate-500">
                Corre sin interrupciones
              </span>
            </button>
          </div>
          <p className="mt-1 text-[11px] text-slate-400">
            También podrás combinar políticas de horario laboral y 24×7 en la sección Políticas SLA.
          </p>
        </div>
      </div>

      {/* Weekly hours */}
      <div className="rounded-2xl border border-slate-200 p-4">
        <h4 className="mb-3 text-xs font-semibold text-slate-800">Jornada semanal de atención</h4>
        <div className="space-y-2">
          {DAYS.map(({ key, label }) => {
            const cfg = weeklyHours[key] || { enabled: false, start: "08:00", end: "17:00" };
            return (
              <div
                key={key}
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-100 bg-slate-50/70 px-3 py-2"
              >
                <label className="flex w-32 cursor-pointer items-center gap-2 text-xs font-medium text-slate-800">
                  <input
                    type="checkbox"
                    checked={cfg.enabled}
                    onChange={(e) =>
                      setWeeklyHours((prev) => ({
                        ...prev,
                        [key]: { ...cfg, enabled: e.target.checked },
                      }))
                    }
                  />
                  {label}
                </label>
                {cfg.enabled ? (
                  <div className="flex items-center gap-2">
                    <input
                      type="time"
                      value={cfg.start}
                      onChange={(e) =>
                        setWeeklyHours((prev) => ({
                          ...prev,
                          [key]: { ...cfg, start: e.target.value },
                        }))
                      }
                      className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs"
                    />
                    <span className="text-xs text-slate-400">a</span>
                    <input
                      type="time"
                      value={cfg.end}
                      onChange={(e) =>
                        setWeeklyHours((prev) => ({
                          ...prev,
                          [key]: { ...cfg, end: e.target.value },
                        }))
                      }
                      className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs"
                    />
                  </div>
                ) : (
                  <span className="text-xs text-slate-400">Día no laboral</span>
                )}
              </div>
            );
          })}
        </div>
      </div>

      {/* Holidays */}
      <div className="rounded-2xl border border-slate-200 p-4">
        <div className="mb-3 flex items-center gap-2">
          <CalendarDays className="h-4 w-4 text-violet-600" />
          <h4 className="text-xs font-semibold text-slate-800">
            Calendario de días feriados ({holidays.length})
          </h4>
        </div>
        <div className="mb-3 flex flex-wrap gap-2">
          <input
            type="date"
            value={newHolidayDate}
            onChange={(e) => setNewHolidayDate(e.target.value)}
            className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
          />
          <input
            value={newHolidayName}
            onChange={(e) => setNewHolidayName(e.target.value)}
            placeholder="Nombre del feriado (ej. Año Nuevo)"
            className="flex-1 rounded-xl border border-slate-200 px-3 py-1.5 text-xs"
          />
          <button
            type="button"
            onClick={addHoliday}
            className="flex cursor-pointer items-center gap-1 rounded-xl border border-violet-200 bg-violet-50 px-3 py-1.5 text-xs font-medium text-violet-700 hover:bg-violet-100"
          >
            <Plus className="h-3.5 w-3.5" /> Agregar feriado
          </button>
        </div>
        {holidays.length === 0 ? (
          <p className="text-xs text-slate-400">Sin días feriados registrados todavía.</p>
        ) : (
          <div className="flex flex-wrap gap-2">
            {holidays.map((h) => (
              <span
                key={h.date}
                className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-white px-3 py-1 text-xs text-slate-700"
              >
                <span className="font-mono text-[11px] text-violet-700">{h.date}</span>
                <span>{h.name}</span>
                <button
                  type="button"
                  onClick={() => setHolidays((prev) => prev.filter((item) => item.date !== h.date))}
                  className="cursor-pointer text-slate-400 hover:text-red-600"
                >
                  <Trash2 className="h-3 w-3" />
                </button>
              </span>
            ))}
          </div>
        )}
      </div>

      <div className="flex justify-end">
        <button
          type="button"
          disabled={saving}
          onClick={handleSave}
          className="gradient-primary cursor-pointer rounded-full px-6 py-2 text-xs font-semibold text-white shadow-sm disabled:opacity-50"
        >
          {saving ? "Guardando..." : "Guardar horario laboral"}
        </button>
      </div>
    </div>
  );
}
