import { useState } from "react";
import {
  format, addMonths, subMonths, startOfMonth,
  getDaysInMonth, getDay, isToday,
} from "date-fns";
import { uk } from "date-fns/locale";
import { getGoogleConnectUrl } from "../services/api";
import "./Sidebar.css";

export default function Sidebar({ open, user, googleConnected, googleNeedsReconnect, onDayClick, onLogout, onConsultations, onCreateEvent, onMyEvents, onConsultRequests, onProfile, onSubjectLinks, onMyRequests }) {
  const [miniDate, setMiniDate] = useState(new Date());
  const [connecting, setConnecting] = useState(false);

  const isTeacher = user?.roles?.includes("TEA");
  const isAdmin   = user?.roles?.includes("ADM");
  const isStudent = user?.roles?.includes("STU");

  const handleGoogleConnect = async () => {
    setConnecting(true);
    try {
      const res = await getGoogleConnectUrl(user.userId);
      window.open(res.data.auth_url, "_blank");
    } catch (e) {
      console.error(e);
    } finally {
      setConnecting(false);
    }
  };

  return (
    <aside className={`sidebar ${open ? "open" : "closed"}`}>

      {/* User — клік відкриває профіль */}
      <div className="sidebar-user" onClick={onProfile} style={{cursor:"pointer"}} title="Налаштування профілю">
        <div className="sidebar-avatar">{user?.fullName?.[0] || "?"}</div>
        <div className="sidebar-user-info">
          <div className="sidebar-user-name">{user?.fullName}</div>
          <div className="sidebar-user-role">
            {isAdmin ? "Адміністратор" : isTeacher ? "Викладач" : "Студент"}
          </div>
          {user?.groupName && (
            <div className="sidebar-user-group">Група: {user.groupName}</div>
          )}
        </div>
      </div>

      <div className="sidebar-divider" />

      {/* Mini calendar */}
      <div className="sidebar-section">
        <div className="sidebar-cal-nav">
          <button onClick={() => setMiniDate(subMonths(miniDate, 1))}>‹</button>
          <span>{format(miniDate, "LLLL yyyy", { locale: uk })}</span>
          <button onClick={() => setMiniDate(addMonths(miniDate, 1))}>›</button>
        </div>
        <MiniCalendar date={miniDate} onDayClick={onDayClick} />
      </div>

      <div className="sidebar-divider" />

      {/* Consultation planner — тільки для викладача */}
      {isTeacher && (
        <>
          <div className="sidebar-section">
            <div className="sidebar-section-title">Консультації</div>
            <button className="sidebar-consult-btn" onClick={onConsultations}>
              📅 Планування консультацій
            </button>
            <button className="sidebar-consult-btn" style={{marginTop:6}} onClick={onConsultRequests}>
              📬 Заявки студентів
            </button>
            <button className="sidebar-consult-btn" style={{marginTop:6}} onClick={onSubjectLinks}>
              🔗 Посилання на предмети
            </button>
          </div>
          <div className="sidebar-divider" />
        </>
      )}

      {/* Мої запити — тільки для студента */}
      {isStudent && (
        <>
          <div className="sidebar-section">
            <div className="sidebar-section-title">Консультації</div>
            <button className="sidebar-requests-btn" onClick={onMyRequests}>
              📬 Мої запити
            </button>
          </div>
          <div className="sidebar-divider" />
        </>
      )}

      {/* Створити подію — для викладачів і адмінів */}
      {(isTeacher || isAdmin) && (
        <>
          <div className="sidebar-section">
            <div className="sidebar-section-title">Події</div>
            <button className="sidebar-event-btn" onClick={onCreateEvent}>
              ✦ Створити подію
            </button>
            <button className="sidebar-myevents-btn" onClick={onMyEvents}>
              📋 Мої події
            </button>
          </div>
          <div className="sidebar-divider" />
        </>
      )}

      {/* Google Calendar */}
      <div className="sidebar-section">
        <div className="sidebar-section-title">Google Calendar</div>
        <div className="sidebar-google">
          <div className={`sidebar-google-status ${googleConnected && !googleNeedsReconnect ? "connected" : googleNeedsReconnect ? "warn" : ""}`}>
            <span className="sidebar-google-dot" />
            {googleNeedsReconnect
              ? "Потрібна повторна авторизація"
              : googleConnected ? "Підключено" : "Не підключено"}
          </div>
          {(!googleConnected || googleNeedsReconnect) && (
            <button className="sidebar-google-btn" onClick={handleGoogleConnect} disabled={connecting}>
              {connecting ? "..." : googleNeedsReconnect ? "Перепідключити" : "Підключити"}
            </button>
          )}
        </div>
      </div>

      <div className="sidebar-divider" />

      {/* Legend */}
      <div className="sidebar-section">
        <div className="sidebar-section-title">Легенда</div>
        <div className="sidebar-legend">
          {[
            { color: "#6366F1", label: "Лекція" },
            { color: "#8B5CF6", label: "Практика" },
            { color: "#A855F7", label: "Лабораторна" },
            { color: "#22C55E", label: "Консультація" },
            { color: "#F97316", label: "Кафедральна подія" },
            { color: "#0EA5E9", label: "Google Calendar" },
          ].map((item) => (
            <div key={item.label} className="sidebar-legend-item">
              <span className="sidebar-legend-dot" style={{ background: item.color }} />
              <span>{item.label}</span>
            </div>
          ))}
        </div>
      </div>

      <div className="sidebar-footer">
        <button className="sidebar-logout" onClick={onLogout}>Вийти</button>
      </div>
    </aside>
  );
}

function MiniCalendar({ date, onDayClick }) {
  const year      = date.getFullYear();
  const month     = date.getMonth();
  const firstDay  = new Date(year, month, 1);
  const daysCount = getDaysInMonth(date);
  const startDow  = (getDay(firstDay) + 6) % 7;

  const cells = [];
  for (let i = 0; i < startDow; i++) cells.push(null);
  for (let d = 1; d <= daysCount; d++) cells.push(new Date(year, month, d));

  return (
    <div className="mini-cal">
      {["Пн","Вт","Ср","Чт","Пт","Сб","Нд"].map((d) => (
        <div key={d} className="mini-cal-wd">{d}</div>
      ))}
      {cells.map((d, i) => (
        <div
          key={i}
          className={[
            "mini-cal-day",
            !d ? "empty" : "",
            d && isToday(d) ? "today" : "",
            d && [0, 6].includes(d.getDay()) ? "weekend" : "",
          ].join(" ")}
          onClick={() => d && onDayClick?.(d)}
        >
          {d ? d.getDate() : ""}
        </div>
      ))}
    </div>
  );
}
