import { useState, useEffect } from "react";
import { format } from "date-fns";
import { uk } from "date-fns/locale";
import { getTeacherConsultationRequests, updateRequestStatus } from "../services/api";

const AGG = "http://localhost:8003";
import "./ConsultationRequests.css";

const STATUS_LABEL = {
  PENDING:   { label: "Очікує",     color: "#D97706", bg: "#FFFBEB", border: "#FDE68A" },
  APPROVED:  { label: "Підтверджено", color: "#15803D", bg: "#F0FDF4", border: "#BBF7D0" },
  REJECTED:  { label: "Відхилено",  color: "#DC2626", bg: "#FEF2F2", border: "#FECACA" },
  CANCELLED: { label: "Скасовано",  color: "#6B7280", bg: "#F9FAFB", border: "#E5E7EB" },
};

export default function ConsultationRequests({ user, onClose, onApproved }) {
  const [requests, setRequests] = useState([]);
  const [loading,  setLoading]  = useState(false);
  const [filter,   setFilter]   = useState("PENDING");
  const [error,    setError]    = useState("");

  const load = async (showSpinner = true) => {
    if (showSpinner) setLoading(true);
    try {
      const r = await getTeacherConsultationRequests(user.userId);
      const reqs = Array.isArray(r.data) ? r.data : [];
      setRequests(reqs);


    } catch {
      setError("Не вдалось завантажити заявки");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(true); }, []);

  const handleAction = async (requestId, status) => {
    try {
      await updateRequestStatus(requestId, status, user.userId);
      load(false); // оновлюємо без спінера
      if (status === "APPROVED") {
        // Даємо event_service час створити подію перед refetch
        setTimeout(() => onApproved?.(), 2000);
      }
    } catch(e) {
      setError(e.response?.data?.detail || "Помилка");
    }
  };

  const filtered = requests.filter(r => filter === "ALL" || r.status === filter);
  const counts   = {
    PENDING:  requests.filter(r => r.status === "PENDING").length,
    APPROVED: requests.filter(r => r.status === "APPROVED").length,
    ALL:      requests.length,
  };

  return (
    <div className="cr-overlay" onClick={onClose}>
      <div className="cr-panel" onClick={e => e.stopPropagation()}>

        <div className="cr-header">
          <div>
            <h2 className="cr-title">Заявки на консультації</h2>
            <div className="cr-subtitle">Вхідні запити від студентів</div>
          </div>
          <button className="cr-close" onClick={onClose}>✕</button>
        </div>

        {/* Filter tabs */}
        <div className="cr-filters">
          {[
            { key:"PENDING",  label:`Очікують (${counts.PENDING})` },
            { key:"APPROVED", label:`Підтверджені (${counts.APPROVED})` },
            { key:"ALL",      label:`Всі (${counts.ALL})` },
          ].map(f => (
            <button key={f.key}
              className={`cr-filter-btn ${filter===f.key?"active":""}`}
              onClick={() => setFilter(f.key)}>
              {f.label}
            </button>
          ))}
        </div>

        {error && <div className="cr-error">{error}</div>}

        <div className="cr-body">
          {loading && <div className="cr-empty">Завантаження...</div>}
          {!loading && filtered.length === 0 && (
            <div className="cr-empty">
              {filter === "PENDING" ? "Немає нових заявок" : "Заявок не знайдено"}
            </div>
          )}

          {filtered.map(req => {
            const st = STATUS_LABEL[req.status] || STATUS_LABEL.PENDING;
            return (
              <div key={req.request_id} className="cr-card"
                style={{ borderLeft: `4px solid ${st.border}` }}>

                <div className="cr-card-header">
                  <div className="cr-card-date">
                    🕐 {format(new Date(req.slot_start), "d MMMM, EEEE · HH:mm", { locale: uk })}
                    {" — "}
                    {format(new Date(req.slot_end), "HH:mm")}
                  </div>
                  <span className="cr-status" style={{ color: st.color, background: st.bg, border: `1px solid ${st.border}` }}>
                    {st.label}
                  </span>
                </div>

                <div className="cr-card-topic">{req.topic}</div>
                <div className="cr-student-name">👤 <b>{req.student_full_name || "Невідомий студент"}</b></div>

                <div className="cr-card-meta">
                  {req.with_group && (
                    <span className="cr-badge-group">
                      👥 З групою{req.group_name ? ` ${req.group_name}` : ""}
                    </span>
                  )}
                  {!req.with_group && <span className="cr-badge-solo">👤 Індивідуально</span>}
                  <span className={`cr-badge-format ${req.slot_format==="online"?"online":""}`}>
                    {req.slot_format==="online" ? "💻 Онлайн" : "🏛 Офлайн"}
                  </span>
                  {req.slot_format !== "online" && req.slot_location && (
                    <span className="cr-loc">📍 {req.slot_location}</span>
                  )}
                </div>

                {req.comment && (
                  <div className="cr-comment">💬 {req.comment}</div>
                )}

                {req.status === "PENDING" && (
                  <div className="cr-actions">
                    <button className="cr-btn-reject"
                      onClick={() => handleAction(req.request_id, "REJECTED")}>
                      ✕ Відхилити
                    </button>
                    <button className="cr-btn-approve"
                      onClick={() => handleAction(req.request_id, "APPROVED")}>
                      ✓ Підтвердити
                    </button>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
