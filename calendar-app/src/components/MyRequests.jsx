import { useState, useEffect } from "react";
import { useAuth } from "../context/AuthContext";
import "./MyRequests.css";

const AGG = "http://localhost:8003";

const STATUS_LABEL = {
  PENDING:   { text: "Очікує",    bg: "#FFFBEB", color: "#D97706", border: "#FDE68A" },
  APPROVED:  { text: "Підтверджено", bg: "#F0FDF4", color: "#15803D", border: "#BBF7D0" },
  REJECTED:  { text: "Відхилено", bg: "#FEF2F2", color: "#DC2626", border: "#FECACA" },
  CANCELLED: { text: "Скасовано", bg: "#F9FAFB", color: "#6B7280", border: "#E5E7EB" },
};

export default function MyRequests({ onClose }) {
  const { user } = useAuth();
  const [requests, setRequests] = useState([]);
  const [loading, setLoading]   = useState(true);
  const [error, setError]       = useState("");
  const [cancelling, setCancelling] = useState(null);

  const load = () => {
    setLoading(true);
    fetch(`${AGG}/consultations/requests/student/${user.userId}`)
      .then(r => r.json())
      .then(d => setRequests(Array.isArray(d) ? d : []))
      .catch(() => setError("Не вдалось завантажити заявки"))
      .finally(() => setLoading(false));
  };

  useEffect(() => { load(); }, []);

  const handleCancel = async (requestId) => {
    if (!window.confirm("Скасувати заявку?")) return;
    setCancelling(requestId);
    try {
      await fetch(`${AGG}/consultations/requests/${requestId}/status?user_id=${user.userId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: "CANCELLED" }),
      });
      load();
    } catch { setError("Помилка при скасуванні"); }
    finally { setCancelling(null); }
  };

  const grouped = {
    PENDING:   requests.filter(r => r.status === "PENDING"),
    APPROVED:  requests.filter(r => r.status === "APPROVED"),
    REJECTED:  requests.filter(r => r.status === "REJECTED"),
    CANCELLED: requests.filter(r => r.status === "CANCELLED"),
  };

  return (
    <div className="mr-overlay">
      <div className="mr-modal">
        <div className="mr-header">
          <div>
            <div className="mr-title">📬 Мої запити на консультації</div>
            <div className="mr-sub">Статус ваших заявок до викладачів</div>
          </div>
          <button className="mr-close" onClick={onClose}>✕</button>
        </div>

        {error && <div className="mr-error">{error}</div>}

        <div className="mr-body">
          {loading && <div className="mr-empty">Завантаження...</div>}

          {!loading && requests.length === 0 && (
            <div className="mr-empty">У вас немає жодних заявок</div>
          )}

          {!loading && ["PENDING", "APPROVED", "REJECTED", "CANCELLED"].map(status => {
            const list = grouped[status];
            if (list.length === 0) return null;
            const s = STATUS_LABEL[status];
            return (
              <div key={status} className="mr-group">
                <div className="mr-group-title" style={{color: s.color}}>
                  {s.text} ({list.length})
                </div>
                {list.map(r => (
                  <div key={r.request_id} className="mr-card"
                    style={{borderLeft: `4px solid ${s.border}`}}>
                    <div className="mr-card-header">
                      <div>
                        <div className="mr-topic">{r.topic || "Без теми"}</div>
                        <div className="mr-teacher">
                          👨‍🏫 {r.teacher_name || "Викладач"}
                        </div>
                      </div>
                      <span className="mr-badge"
                        style={{background: s.bg, color: s.color, border: `1px solid ${s.border}`}}>
                        {s.text}
                      </span>
                    </div>

                    <div className="mr-meta">
                      <span>🕐 {r.slot_start
                        ? new Date(r.slot_start).toLocaleString("uk-UA", {
                            day: "2-digit", month: "2-digit",
                            hour: "2-digit", minute: "2-digit"
                          })
                        : "—"}
                      </span>
                      <span>{r.slot_format === "online" ? "🌐 Онлайн" : "📍 Офлайн"}</span>
                      {r.slot_location && <span>{r.slot_location}</span>}
                    </div>

                    {r.comment && (
                      <div className="mr-comment">💬 {r.comment}</div>
                    )}

                    {status === "PENDING" && (
                      <button className="mr-cancel-btn"
                        onClick={() => handleCancel(r.request_id)}
                        disabled={cancelling === r.request_id}>
                        {cancelling === r.request_id ? "..." : "Скасувати заявку"}
                      </button>
                    )}
                  </div>
                ))}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
