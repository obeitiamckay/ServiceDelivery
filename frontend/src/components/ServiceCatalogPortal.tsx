import { useEffect, useState } from "react";
import { ExternalLink, Laptop, ShieldCheck } from "lucide-react";

interface CatalogItem {
  id: string;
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

export function ServiceCatalogPortal({
  catalogId,
  token,
}: {
  catalogId: string;
  token?: string;
}) {
  const [items, setItems] = useState<CatalogItem[]>([]);
  const [links, setLinks] = useState<SharepointItem[]>([]);
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    fetch(`/api/v1/catalogs/${catalogId}/items`)
      .then((r) => (r.ok ? r.json() : []))
      .then(setItems);
    fetch(`/api/v1/catalogs/${catalogId}/sharepoint-links`)
      .then((r) => (r.ok ? r.json() : []))
      .then(setLinks);
  }, [catalogId]);

  const requestService = async (item: CatalogItem) => {
    const res = await fetch(`/api/v1/catalog-items/${item.id}/request`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({ description: `Solicitud de servicio: ${item.name}` }),
    });
    if (res.ok) {
      const data = await res.json();
      setMessage(
        `Solicitud ${data.ticket_number} creada.` +
          (data.approval ? " Se envió correo de aprobación a tu Manager." : "")
      );
    }
  };

  return (
    <div className="space-y-6">
      {message && (
        <div className="rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
          {message}
        </div>
      )}

      <div className="grid gap-4 md:grid-cols-3">
        {items.map((item) => (
          <div
            key={item.id}
            className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs"
          >
            <div>
              <div className="mb-3 flex items-center justify-between">
                <div className="gradient-primary flex h-9 w-9 items-center justify-center rounded-xl text-white">
                  <Laptop className="h-4 w-4" />
                </div>
                <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-medium text-slate-600">
                  SLA: {item.estimated_sla_label}
                </span>
              </div>
              <h3 className="text-sm font-semibold text-slate-900">{item.name}</h3>
              <p className="mt-1 text-xs text-slate-500">{item.description}</p>
              {item.requires_approval && (
                <p className="mt-2 inline-flex items-center gap-1 text-[11px] font-medium text-violet-700">
                  <ShieldCheck className="h-3.5 w-3.5" />
                  Requiere aprobación de Manager
                </p>
              )}
            </div>
            <button
              type="button"
              onClick={() => requestService(item)}
              className="mt-4 w-full cursor-pointer rounded-full border border-slate-200 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50"
            >
              Solicitar Servicio
            </button>
          </div>
        ))}
      </div>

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
