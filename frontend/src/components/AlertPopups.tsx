import { useEffect, useState } from "react";
import { AlertTriangle, Bell, X } from "lucide-react";

interface AlertItem {
  id: string;
  severity: "info" | "warning" | "critical";
  title: string;
  message: string;
}

export function AlertPopups({ token }: { token?: string }) {
  const [alerts, setAlerts] = useState<AlertItem[]>([]);

  const fetchAlerts = () => {
    if (!token) return;
    fetch("/api/v1/notifications/unread", {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then((r) => (r.ok ? r.json() : []))
      .then(setAlerts)
      .catch(() => null);
  };

  useEffect(() => {
    fetchAlerts();
    const timer = setInterval(fetchAlerts, 15000);
    return () => clearInterval(timer);
  }, [token]);

  const dismiss = async (id: string) => {
    setAlerts((prev) => prev.filter((a) => a.id !== id));
    if (!token) return;
    await fetch(`/api/v1/notifications/${id}/read`, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}` },
    });
  };

  if (alerts.length === 0) return null;

  return (
    <div className="fixed right-5 top-5 z-50 flex w-96 flex-col gap-2.5">
      {alerts.map((a) => (
        <div
          key={a.id}
          className={`flex items-start gap-3 rounded-2xl border bg-white p-4 shadow-lg ${
            a.severity === "critical"
              ? "border-red-300"
              : "border-orange-200"
          }`}
        >
          {a.severity === "critical" ? (
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-red-600" />
          ) : (
            <Bell className="mt-0.5 h-5 w-5 shrink-0 text-orange-500" />
          )}
          <div className="flex-1">
            <p className="text-xs font-semibold text-slate-900">{a.title}</p>
            <p className="mt-0.5 text-xs text-slate-600">{a.message}</p>
          </div>
          <button
            type="button"
            onClick={() => dismiss(a.id)}
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      ))}
    </div>
  );
}
