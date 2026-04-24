import { useState, useEffect } from "react";
import { resolveSubjectLinkCached, getTeacherByKpiCached } from "../services/api";
import { format } from "date-fns";
import { uk } from "date-fns/locale";
import TeacherCalendar from "./TeacherCalendar";
import "./LessonModal.css";

export default function LessonModal({ event, user, onClose }) {
  const [showCalendar, setShowCalendar] = useState(false);
  const [subjectUrl,     setSubjectUrl]     = useState(null);
  const [subjectUrlLoading, setSubjectUrlLoading] = useState(false);

  // Резолвимо посилання викладача при відкритті пари
  // Резолвимо посилання на пару
  useEffect(() => {
    if (!event.teacherId || !event.title) return;

    const groupName  = user?.groupName || event.groups?.[0]?.name || event.groups?.[0] || "";
    const LESSON_LABELS = {
      "lec":"Лекція","Лек":"Лекція","Лекц":"Лекція","Лекція":"Лекція",
      "prac":"Практика","Прак":"Практика","Практ":"Практика","Практика":"Практика",
      "lab":"Лабораторна","Лаб":"Лабораторна",
    };
    const lessonType = event.lessonType
      ? (LESSON_LABELS[event.lessonType] || event.lessonType)
      : (event.color?.label || "");

    setSubjectUrlLoading(true);

    const resolveFor = (userId) =>
      resolveSubjectLinkCached(userId, event.title, groupName, lessonType)
        .then(r => setSubjectUrl(r?.data?.url || null))
        .catch(() => {})
        .finally(() => setSubjectUrlLoading(false));

    const isTeacher = user?.roles?.includes("TEA");

    if (isTeacher) {
      // Викладач — одразу резолвимо за своїм user.userId
      resolveFor(user.userId);
    } else {
      // Студент — KPI ID → user_id → посилання
      getTeacherByKpiCached(event.teacherId)
        .then(r => {
          const userId = r.data?.user_id;
          if (!userId) { setSubjectUrlLoading(false); return; }
          return resolveFor(userId);
        })
        .catch(() => setSubjectUrlLoading(false));
    }
  }, [event.teacherId, event.title, user?.groupName, user?.kpiLecturerId]);

  const isStudent  = user?.roles?.includes("STU");
  const hasTeacher = Boolean(event.teacherId || event.teacherName);

  return (
    <>
      <div className="lesson-overlay" onClick={onClose}>
        <div className="lesson-card" onClick={e => e.stopPropagation()}>

          <div className="lesson-color-bar" style={{ background: event.color.border }} />

          <div className="lesson-header">
            <div className="lesson-type-badge" style={{
              background:  event.color.bg,
              color:       event.color.text,
              borderColor: event.color.border,
            }}>
              {event.color.label || "Заняття"}
            </div>
            <button className="lesson-close" onClick={onClose}>✕</button>
          </div>

          <div className="lesson-body">
            <h2 className="lesson-title">{event.title}</h2>

            <div className="lesson-meta">
              <div className="lesson-meta-row">
                <span className="lesson-meta-icon">🕐</span>
                <span>
                  {format(event.start, "HH:mm")} — {format(event.end, "HH:mm")}
                  {" · "}
                  {format(event.start, "d MMMM", { locale: uk })}
                </span>
              </div>

              {event.teacherName && (
                <div className="lesson-meta-row">
                  <span className="lesson-meta-icon">👤</span>
                  <span>{event.teacherName}</span>
                </div>
              )}

              {event.groups?.length > 0 && (
                <div className="lesson-meta-row">
                  <span className="lesson-meta-icon">👥</span>
                  <span>{event.groups.map(g => g.name || g).join(", ")}</span>
                </div>
              )}

              {event.room && (
                <div className="lesson-meta-row">
                  <span className="lesson-meta-icon">📍</span>
                  <span>{event.room}</span>
                </div>
              )}

              {/* Посилання на пару (від викладача) */}
              {event.teacherId && !event.type?.includes("consultation") && (
                <div className="lesson-meta-row">
                  <span className="lesson-meta-icon">🔗</span>
                  {subjectUrlLoading
                    ? <span style={{color:"#9CA3AF",fontSize:13}}>Завантаження посилання...</span>
                    : subjectUrl || event.url
                      ? <a href={subjectUrl || event.url} target="_blank" rel="noopener noreferrer" className="lesson-link">
                          Перейти на заняття
                        </a>
                      : <span style={{color:"#D1D5DB",fontSize:12}}>Посилання не додано</span>
                  }
                </div>
              )}

              {/* Для консультацій — формат і посилання/місце */}
              {event.type === "consultation-event" && (
                <>
                  <div className="lesson-meta-row">
                    <span className="lesson-meta-icon">
                      {event.format === "online" ? "💻" : "🏛"}
                    </span>
                    <span>{event.format === "online" ? "Онлайн" : "Офлайн"}</span>
                  </div>
                  {event.location && (
                    <div className="lesson-meta-row">
                      <span className="lesson-meta-icon">
                        {event.format === "online" ? "🔗" : "📍"}
                      </span>
                      {event.format === "online" ? (
                        <a href={event.location} target="_blank" rel="noopener noreferrer" className="lesson-link">
                          Перейти на консультацію
                        </a>
                      ) : (
                        <span>{event.location}</span>
                      )}
                    </div>
                  )}
                  {event.description && (
                    <div className="lesson-meta-row">
                      <span className="lesson-meta-icon">💬</span>
                      <span>{event.description.replace(/^\[CONSULTATION\]\s*/, "")}</span>
                    </div>
                  )}
                </>
              )}
            </div>

            {/* Кнопка запису — не показуємо для консультацій */}
            {isStudent && hasTeacher && event.type !== "consultation-event" && (
              <div className="lesson-consult">
                <button
                  className="lesson-consult-btn"
                  onClick={() => setShowCalendar(true)}
                >
                  📅 Записатись на консультацію до {event.teacherName?.split(" ")[0] || "викладача"}
                </button>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Календар слотів викладача */}
      {showCalendar && (
        <TeacherCalendar
          teacherId={event.teacherId}
          teacherName={event.teacherName}
          user={user}
          defaultTopic={event.title}
          onClose={() => setShowCalendar(false)}
        />
      )}
    </>
  );
}
