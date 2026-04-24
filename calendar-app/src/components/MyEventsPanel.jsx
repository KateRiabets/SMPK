import { useState, useEffect } from "react";
import { format } from "date-fns";
import { uk } from "date-fns/locale";
import { getMyEvents, deleteEvent } from "../services/api";
import { EV_COLORS } from "./EventModal";
import "./MyEventsPanel.css";

const EVENT_TYPE_LABELS = {
  MEETING:       "📋 Збори/Нарада",
  EXAM:          "📝 Іспит/Залік",
  ANNOUNCEMENT:  "📢 Оголошення",
  GUEST_LECTURE: "🎓 Гостьова лекція",
  MASTERCLASS:   "🎨 Майстерклас",
  SEMINAR:       "💬 Семінар",
  PERSONAL:      "🔖 Особиста",
};

export default function MyEventsPanel({ user, onClose, onEdit }) {
  const [events, setEvents] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError]   = useState("");

  const load = () => {
    setLoading(true);
    getMyEvents(user.userId)
      .then(r => setEvents(Array.isArray(r.data) ? r.data : []))
      .catch(() => setError("Не вдалося завантажити події"))
      .finally(() => setLoading(false));
  };

  useEffect(() => { load(); }, []);

  const handleDelete = async (ev) => {
    if (!window.confirm(`Видалити "${ev.title}"?`)) return;
    try {
      await deleteEvent(ev.event_id, user.userId);
      load();
    } catch(e) {
      setError(e.response?.data?.detail || "Помилка при видаленні");
    }
  };

  const upcoming = events.filter(e => new Date(e.start_time) >= new Date());
  const past     = events.filter(e => new Date(e.start_time) <  new Date());

  return (
    <div className="mep-overlay" onClick={onClose}>
      <div className="mep-panel" onClick={e => e.stopPropagation()}>

        <div className="mep-header">
          <div>
            <h2 className="mep-title">Мої події</h2>
            <div className="mep-subtitle">Ви є організатором</div>
          </div>
          <button className="mep-close" onClick={onClose}>✕</button>
        </div>

        {error && <div className="mep-error">{error}</div>}

        <div className="mep-body">
          {loading && <div className="mep-empty">Завантаження...</div>}

          {!loading && events.length === 0 && (
            <div className="mep-empty">
              Ви ще не створили жодної події.<br/>
              Натисніть "✦ Створити подію" в сайдбарі.
            </div>
          )}

          {upcoming.length > 0 && (
            <div className="mep-section">
              <div className="mep-section-title">Майбутні ({upcoming.length})</div>
              {upcoming.map(ev => <EventCard key={ev.event_id} ev={ev} onEdit={onEdit} onDelete={handleDelete} />)}
            </div>
          )}

          {past.length > 0 && (
            <div className="mep-section">
              <div className="mep-section-title">Минулі ({past.length})</div>
              {past.map(ev => <EventCard key={ev.event_id} ev={ev} onEdit={onEdit} onDelete={handleDelete} past />)}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function EventCard({ ev, onEdit, onDelete, past }) {
  const colors = (EV_COLORS[ev.event_type] || EV_COLORS.PERSONAL).ACCEPTED;
  const stats  = ev.stats || {};
  const total  = stats.total_invited || 0;

  return (
    <div className={`mep-card ${past ? "past" : ""}`}
      style={{ borderLeft: `4px solid ${colors.border}` }}>

      <div className="mep-card-header">
        <div className="mep-card-type" style={{ color: colors.text }}>
          {EVENT_TYPE_LABELS[ev.event_type] || ev.event_type}
        </div>
        <div className="mep-card-actions">
          <button className="mep-btn-edit" onClick={() => onEdit(ev)}>✏️</button>
          <button className="mep-btn-del"  onClick={() => onDelete(ev)}>🗑</button>
        </div>
      </div>

      <div className="mep-card-title">{ev.title}</div>

      <div className="mep-card-meta">
        <span>🕐 {format(new Date(ev.start_time), "d MMM, EEEE · HH:mm", { locale: uk })}
          {ev.end_time && ` — ${format(new Date(ev.end_time), "HH:mm")}`}
        </span>
        {ev.location && (
          <span>
            {ev.format === "online"
              ? <a href={ev.location} target="_blank" rel="noopener noreferrer">🔗 Посилання</a>
              : `📍 ${ev.location}`}
          </span>
        )}
      </div>

      {/* Статистика запрошених */}
      {total > 0 && (
        <div className="mep-stats">
          <div className="mep-stat accepted">
            <span className="mep-stat-num">{stats.accepted}</span>
            <span className="mep-stat-label">підтвердили</span>
          </div>
          <div className="mep-stat pending">
            <span className="mep-stat-num">{stats.pending}</span>
            <span className="mep-stat-label">очікують</span>
          </div>
          <div className="mep-stat declined">
            <span className="mep-stat-num">{stats.declined}</span>
            <span className="mep-stat-label">відхилили</span>
          </div>
          <div className="mep-stat-bar">
            <div className="mep-bar-accepted"
              style={{ width: `${total ? (stats.accepted/total)*100 : 0}%` }} />
            <div className="mep-bar-pending"
              style={{ width: `${total ? (stats.pending/total)*100 : 0}%` }} />
            <div className="mep-bar-declined"
              style={{ width: `${total ? (stats.declined/total)*100 : 0}%` }} />
          </div>
        </div>
      )}
    </div>
  );
}
