import { useState, useEffect, useRef } from "react";
import { getNotificationCount, getUnreadNotifications, markNotificationsRead } from "../services/api";
import { useAuth } from "../context/AuthContext";
import "./NotificationBell.css";

const TYPE_ICON = {
  consultation_request:  "📬",
  consultation_approved: "✅",
  consultation_rejected: "❌",
  event_invite:          "📅",
};
const TYPE_LABEL = {
  consultation_request:  "Новий запит",
  consultation_approved: "Підтверджено",
  consultation_rejected: "Відхилено",
  event_invite:          "Запрошення",
};

export default function NotificationBell({ onOpenConsultations, onOpenEvents }) {
  const { user } = useAuth();
  const [count,  setCount]  = useState(0);
  const [open,   setOpen]   = useState(false);
  const [notifs, setNotifs] = useState([]);
  const [loading, setLoading] = useState(false);
  const ref = useRef(null);

  // Polling кожні 30 секунд
  useEffect(() => {
    if (!user) return;
    const poll = () => {
      getNotificationCount()
        .then(r => setCount(r.data?.count || 0))
        .catch(() => {});
    };
    poll();
    const id = setInterval(poll, 30000);
    return () => clearInterval(id);
  }, [user]);

  // Закриваємо при кліку поза панеллю
  useEffect(() => {
    const handler = (e) => {
      if (ref.current && !ref.current.contains(e.target)) setOpen(false);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, []);

  const handleOpen = async () => {
    if (open) { setOpen(false); return; }
    setOpen(true);
    setLoading(true);
    try {
      const r = await getUnreadNotifications();
      setNotifs(Array.isArray(r.data) ? r.data : []);
    } catch {}
    finally { setLoading(false); }
  };

  const handleClick = async (notif) => {
    // Позначаємо прочитаною
    await markNotificationsRead(notif.id).catch(() => {});
    setNotifs(prev => prev.filter(n => n.id !== notif.id));
    setCount(prev => Math.max(0, prev - 1));
    setOpen(false);

    // Навігація
    if (notif.link_type === "consultations") onOpenConsultations?.();
    else if (notif.link_type === "events")   onOpenEvents?.();
    else if (notif.link_type === "calendar") onOpenConsultations?.(); // відкриваємо заявки
  };

  const handleMarkAll = async () => {
    await markNotificationsRead().catch(() => {});
    setNotifs([]);
    setCount(0);
  };

  return (
    <div className="nb-wrap" ref={ref}>
      <button className="nb-btn" onClick={handleOpen} title="Нотифікації">
        🔔
        {count > 0 && <span className="nb-badge">{count > 9 ? "9+" : count}</span>}
      </button>

      {open && (
        <div className="nb-panel">
          <div className="nb-header">
            <span className="nb-title">Нотифікації</span>
            {notifs.length > 0 && (
              <button className="nb-mark-all" onClick={handleMarkAll}>
                Позначити всі прочитаними
              </button>
            )}
          </div>

          <div className="nb-body">
            {loading && <div className="nb-empty">Завантаження...</div>}
            {!loading && notifs.length === 0 && (
              <div className="nb-empty">Немає нових нотифікацій</div>
            )}
            {notifs.map(n => (
              <div key={n.id} className={`nb-item nb-item-${n.type}`}
                onClick={() => handleClick(n)}>
                <span className="nb-icon">{TYPE_ICON[n.type] || "🔔"}</span>
                <div className="nb-content">
                  <div className="nb-item-title">{n.title}</div>
                  <div className="nb-item-body">{n.body}</div>
                  <div className="nb-item-time">
                    {new Date(n.created_at).toLocaleString("uk-UA", {
                      day:"2-digit", month:"2-digit", hour:"2-digit", minute:"2-digit"
                    })}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
