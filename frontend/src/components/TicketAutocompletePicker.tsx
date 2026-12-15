import { useEffect, useRef, useState } from "react";
import { Loader2, Search, X } from "lucide-react";
import { apiFetch } from "../lib/api";

export interface TicketOption {
  id: string;
  ticket_number: string;
  title: string;
  status_code?: string;
  priority_code?: string;
  support_group_name?: string | null;
  requester_name?: string | null;
}

interface TicketAutocompletePickerProps {
  catalogId: string;
  token: string;
  excludeTicketId?: string;
  value: TicketOption | null;
  onChange: (ticket: TicketOption | null) => void;
  placeholder?: string;
  accent?: "slate" | "rose";
}

export function TicketAutocompletePicker({
  catalogId,
  token,
  excludeTicketId,
  value,
  onChange,
  placeholder = "Buscar por # ticket (INC-0002), título, solicitante o área...",
  accent = "slate",
}: TicketAutocompletePickerProps) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [results, setResults] = useState<TicketOption[]>([]);
  const [highlightIdx, setHighlightIdx] = useState(0);
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, []);

  useEffect(() => {
    if (!open || !catalogId) return;
    let cancelled = false;
    const handle = setTimeout(async () => {
      setLoading(true);
      try {
        const params = new URLSearchParams();
        if (query.trim()) params.set("q", query.trim());
        if (excludeTicketId) params.set("exclude_ticket_id", excludeTicketId);
        params.set("limit", "15");
        const rows = await apiFetch<TicketOption[]>(
          `/api/v1/catalogs/${catalogId}/tickets/search?${params.toString()}`,
          token
        );
        if (!cancelled) {
          setResults(rows);
          setHighlightIdx(0);
        }
      } catch {
        if (!cancelled) setResults([]);
      } finally {
        if (!cancelled) setLoading(false);
      }
    }, 180);
    return () => {
      cancelled = true;
      clearTimeout(handle);
    };
  }, [query, open, catalogId, token, excludeTicketId]);

  const handleSelect = (item: TicketOption) => {
    onChange(item);
    setQuery("");
    setOpen(false);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (!open) {
      if (e.key === "ArrowDown") setOpen(true);
      return;
    }
    if (e.key === "Escape") {
      setOpen(false);
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      setHighlightIdx((i) => Math.min(i + 1, Math.max(0, results.length - 1)));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setHighlightIdx((i) => Math.max(0, i - 1));
    } else if (e.key === "Enter" && results[highlightIdx]) {
      e.preventDefault();
      handleSelect(results[highlightIdx]);
    }
  };

  const borderClass =
    accent === "rose"
      ? "border-rose-200 focus-within:border-rose-400"
      : "border-slate-200 focus-within:border-violet-400";

  if (value) {
    return (
      <div
        className={`flex items-center justify-between gap-2 rounded-xl border bg-white px-2.5 py-1.5 text-[11px] ${
          accent === "rose" ? "border-rose-300 bg-rose-50/30" : "border-violet-300 bg-violet-50/30"
        }`}
      >
        <div className="min-w-0 flex items-center gap-1.5">
          <span className="shrink-0 font-mono font-bold text-violet-700">
            {value.ticket_number}
          </span>
          <span className="truncate font-medium text-slate-800">{value.title}</span>
          {value.support_group_name && (
            <span className="hidden shrink-0 rounded bg-white px-1.5 py-0.5 text-[10px] text-slate-500 ring-1 ring-slate-200 sm:inline">
              {value.support_group_name}
            </span>
          )}
        </div>
        <button
          type="button"
          onClick={() => {
            onChange(null);
            setOpen(true);
          }}
          className="shrink-0 cursor-pointer rounded-full p-0.5 text-slate-400 hover:bg-slate-200 hover:text-slate-700"
          title="Cambiar ticket"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>
    );
  }

  return (
    <div ref={containerRef} className="relative">
      <div
        className={`flex items-center gap-1.5 rounded-xl border bg-white px-2.5 py-1.5 text-[11px] transition ${borderClass}`}
      >
        {loading ? (
          <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-violet-500" />
        ) : (
          <Search className="h-3.5 w-3.5 shrink-0 text-slate-400" />
        )}
        <input
          value={query}
          onFocus={() => setOpen(true)}
          onChange={(e) => {
            setQuery(e.target.value);
            setOpen(true);
          }}
          onKeyDown={handleKeyDown}
          placeholder={placeholder}
          className="w-full bg-transparent text-[11px] text-slate-800 placeholder:text-slate-400 focus:outline-none"
        />
        {query && (
          <button
            type="button"
            onClick={() => setQuery("")}
            className="cursor-pointer text-slate-400 hover:text-slate-600"
          >
            <X className="h-3 w-3" />
          </button>
        )}
      </div>

      {open && (
        <div className="absolute left-0 right-0 z-40 mt-1 max-h-60 overflow-y-auto rounded-xl border border-slate-200 bg-white py-1 shadow-lg">
          <div className="border-b border-slate-100 px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wide text-slate-400">
            {query.trim()
              ? `Resultados para "${query.trim()}" (${results.length})`
              : `Tickets recientes (${results.length}) — escribe para buscar en todo el historial`}
          </div>
          {loading && results.length === 0 ? (
            <div className="px-3 py-3 text-center text-[11px] text-slate-400">
              Buscando tickets...
            </div>
          ) : results.length === 0 ? (
            <div className="px-3 py-3 text-center text-[11px] text-slate-400">
              Sin coincidencias para &ldquo;{query.trim()}&rdquo;
            </div>
          ) : (
            results.map((item, idx) => (
              <button
                key={item.id}
                type="button"
                onMouseEnter={() => setHighlightIdx(idx)}
                onClick={() => handleSelect(item)}
                className={`flex w-full cursor-pointer items-start justify-between gap-2 px-2.5 py-1.5 text-left text-[11px] transition ${
                  idx === highlightIdx ? "bg-violet-50" : "hover:bg-slate-50"
                }`}
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5">
                    <span className="font-mono font-bold text-violet-700">
                      {item.ticket_number}
                    </span>
                    <span className="truncate font-medium text-slate-900">{item.title}</span>
                  </div>
                  <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[10px] text-slate-500">
                    {item.support_group_name && (
                      <span className="rounded bg-slate-100 px-1.5 py-0.2 text-slate-700">
                        {item.support_group_name}
                      </span>
                    )}
                    {item.requester_name && <span>Sol.: {item.requester_name}</span>}
                  </div>
                </div>
                {item.status_code && (
                  <span className="shrink-0 rounded-full bg-slate-100 px-2 py-0.5 text-[9px] font-semibold uppercase text-slate-600">
                    {item.status_code}
                  </span>
                )}
              </button>
            ))
          )}
        </div>
      )}
    </div>
  );
}
