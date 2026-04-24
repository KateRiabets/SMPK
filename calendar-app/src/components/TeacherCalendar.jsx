import { useState, useEffect, useCallback } from "react";
import {
  startOfMonth, endOfMonth, startOfWeek, endOfWeek,
  addDays, addMonths, subMonths, format, isSameMonth, isToday, isSameDay,
} from "date-fns";
import { uk } from "date-fns/locale";
import { getSlots, createRequest, getTeacherByKpi } from "../services/api";
import "./TeacherCalendar.css";

const WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Нд"];

export default function TeacherCalendar({ teacherId, teacherName, user, defaultTopic, onClose }) {
  const [currentDate, setCurrentDate] = useState(new Date());
  const [slots, setSlots]             = useState([]);
  const [loading, setLoading]         = useState(false);
  const [selectedSlot, setSelectedSlot] = useState(null);
  const [topic,     setTopic]     = useState(defaultTopic || "");
  const [comment,   setComment]   = useState("");
  const [withGroup, setWithGroup] = useState(false);
  const [groupName, setGroupName] = useState("");
  const [booking,        setBooking]        = useState(false);
  const [conflictWarning, setConflictWarning] = useState(null);
  const [success,   setSuccess]   = useState("");
  const [error,     setError]     = useState("");

  // teacherId може бути KPI ID (хеш) або user_id (UUID)
  // Якщо це KPI ID — спочатку резолвимо в user_id через Identity
  const isUUID = (s) => /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(s || "");

  useEffect(() => {
    if (!teacherId) return;
    setLoading(true);

    const loadSlots = (userId) => {
      getSlots(userId)
        .then(r => {
          const data = Array.isArray(r.data) ? r.data : (r.data?.slots || []);
          const now = new Date();
          setSlots(data.filter(s => s.is_available && new Date(s.start_time) > now));
        })
        .catch(() => setSlots([]))
        .finally(() => setLoading(false));
    };

    if (isUUID(teacherId)) {
      // Вже є user_id — одразу завантажуємо слоти
      loadSlots(teacherId);
    } else {
      // KPI ID — спочатку знаходимо user_id
      getTeacherByKpi(teacherId)
        .then(r => {
          const userId = r.data?.user_id;
          if (userId) loadSlots(userId);
          else { setSlots([]); setLoading(false); }
        })
        .catch(() => { setSlots([]); setLoading(false); });
    }
  }, [teacherId]);

  // Слоти для конкретного дня
  const getSlotsForDay = useCallback((date) => {
    const dayStr = format(date, "yyyy-MM-dd");
    return slots.filter(s => format(new Date(s.start_time), "yyyy-MM-dd") === dayStr);
  }, [slots]);

  // Генерація клітинок місяця
  const buildDays = () => {
    const start = startOfWeek(startOfMonth(currentDate), { weekStartsOn: 1 });
    const end   = endOfWeek(endOfMonth(currentDate),     { weekStartsOn: 1 });
    const days  = [];
    let d = start;
    while (d <= end) { days.push(new Date(d)); d = addDays(d, 1); }
    return days;
  };

  const handleBook = async () => {
    if (!selectedSlot) return;
    if (!topic.trim()) { setError("Вкажіть тему консультації"); return; }
    setBooking(true); setError("");

    const payload = {
      student_user_id:   user.userId,
      slot_id:           selectedSlot.slot_id || selectedSlot.id_slot,
      topic:             topic.trim(),
      comment:           comment.trim() || null,
      with_group:        withGroup,
      group_name:        withGroup ? groupName.trim() || null : null,
      student_full_name: user.fullName || null,
      participant_ids:   [],
      force:             !!conflictWarning,
    };

    try {
      await createRequest(payload);
      setSuccess("Заявку відправлено! Очікуйте підтвердження від викладача.");
      // Видаляємо слот зі списку — він вже зайнятий
      const bookedId = selectedSlot.slot_id || selectedSlot.id_slot;
      setSlots(prev => prev.filter(s => (s.slot_id || s.id_slot) !== bookedId));
      setSelectedSlot(null);
      setConflictWarning(null);
    } catch (e) {
      const detail = e.response?.data?.detail;
      if (e.response?.status === 409 && detail?.type === "schedule_conflict") {
        setConflictWarning(detail.reason);
      } else {
        setError(detail?.reason || detail || "Помилка при відправці заявки");
      }
    } finally { setBooking(false); }
  };

  const days = buildDays();
  
  return (
    <div className="tc-overlay" onClick={onClose}>
      <div className="tc-modal" onClick={e => e.stopPropagation()}>

        {/* Header */}
        <div className="tc-header">
          <div className="tc-header-left">
            <div className="tc-teacher-avatar">{(teacherName||"?")[0]}</div>
            <div>
              <div className="tc-teacher-name">{teacherName}</div>
              <div className="tc-subtitle">Оберіть слот для консультації</div>
            </div>
          </div>
          <button className="tc-close" onClick={onClose}>✕</button>
        </div>

        {/* Month nav */}
        <div className="tc-nav">
          <button onClick={() => setCurrentDate(subMonths(currentDate, 1))}>‹</button>
          <span className="tc-nav-title">{format(currentDate, "LLLL yyyy", { locale: uk })}</span>
          <button onClick={() => setCurrentDate(addMonths(currentDate, 1))}>›</button>
        </div>
        <div className="tc-weekdays">
          {["Пн","Вт","Ср","Чт","Пт","Сб","Нд"].map(d => <div key={d} className="tc-wd">{d}</div>)}
        </div>

        {/* Calendar */}
        <div className="tc-calendar">
          {loading ? (
            <div className="tc-loading">Завантаження слотів...</div>
          ) : (
            <div className="tc-grid">
              {days.map(day => {
                const daySlots   = getSlotsForDay(day);
                const isCurrentM = isSameMonth(day, currentDate);
                const isTodayDay = isToday(day);
                const isWeekend  = [0, 6].includes(day.getDay());
                const hasSlots   = daySlots.length > 0;

                return (
                  <div
                    key={day.toISOString()}
                    className={[
                      "tc-cell",
                      !isCurrentM ? "other-month" : "",
                      isTodayDay  ? "today"       : "",
                      isWeekend   ? "weekend"     : "",
                      hasSlots    ? "has-slots"   : "",
                    ].join(" ")}
                  >
                    <div className="tc-cell-header"><span className="tc-day-num">{format(day, "d")}</span></div>

                    {hasSlots && (
                      <div className="tc-slots">
                        {daySlots.slice(0, 3).map(slot => {
                          const isSelected = selectedSlot && (
                                (slot.slot_id && selectedSlot.slot_id === slot.slot_id) ||
                                (slot.id_slot && selectedSlot.id_slot === slot.id_slot)
                              );
                          return (
                            <div
                              key={slot.slot_id || slot.id_slot}
                              className={`tc-slot ${isSelected ? "selected" : ""}`}
                              onClick={() => {
                                setSelectedSlot(isSelected ? null : slot);
                                setError(""); setSuccess(""); setConflictWarning(null);
                              }}
                            >
                              <span className="tc-slot-time">
                                {format(new Date(slot.start_time), "HH:mm")}
                              </span>
                              <span className="tc-slot-dur">
                                {Math.round((new Date(slot.end_time) - new Date(slot.start_time)) / 60000)} хв
                              </span>
                            </div>
                          );
                        })}
                        {daySlots.length > 3 && (
                          <div className="tc-more">+{daySlots.length - 3}</div>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Booking form */}
        {selectedSlot && !success && (
          <div className="tc-book">
            <div className="tc-book-slot">
              <span className="tc-book-icon">🕐</span>
              <div className="tc-book-info">
                <strong>
                  {format(new Date(selectedSlot.start_time), "d MMMM, EEEE", { locale: uk })}
                  {" · "}
                  {format(new Date(selectedSlot.start_time), "HH:mm")}
                  {" — "}
                  {format(new Date(selectedSlot.end_time), "HH:mm")}
                </strong>
                <div className="tc-slot-meta">
                  {selectedSlot.format === "online"
                    ? <span className="tc-badge-online">💻 Онлайн</span>
                    : <span className="tc-badge-offline">🏛 Офлайн</span>}
                  {selectedSlot.format !== "online" && selectedSlot.location && (
                    <span className="tc-slot-loc">📍 {selectedSlot.location}</span>
                  )}
                  {selectedSlot.slot_type && (
                    <span className="tc-slot-type">{selectedSlot.slot_type}</span>
                  )}
                </div>
              </div>
            </div>

            <div className="tc-field">
              <label>Тема консультації *</label>
              <input className="tc-input" placeholder="напр. Питання по курсовій роботі"
                value={topic} onChange={e => setTopic(e.target.value)} />
            </div>

            <div className="tc-field">
              <label>Формат участі</label>
              <div className="tc-group-toggle">
                <button className={`tc-toggle-btn ${!withGroup?"active":""}`}
                  onClick={() => setWithGroup(false)}>👤 Сам(а)</button>
                <button className={`tc-toggle-btn ${withGroup?"active":""}`}
                  onClick={() => setWithGroup(true)}>👥 З групою</button>
              </div>
              {withGroup && (
                <input className="tc-input" style={{marginTop:6}}
                  placeholder="Назва групи (необов'язково)"
                  value={groupName} onChange={e => setGroupName(e.target.value)} />
              )}
            </div>

            <div className="tc-field">
              <label>Коментар</label>
              <textarea className="tc-textarea" rows={2}
                placeholder="Додаткова інформація (необов'язково)"
                value={comment} onChange={e => setComment(e.target.value)} />
            </div>

            {error && <div className="tc-error">{error}</div>}

            {conflictWarning && (
              <div className="tc-conflict-warn">
                ⚠️ У цей час у вас є пара: <b>{conflictWarning}</b>
              </div>
            )}

            <div className="tc-book-actions">
              <button className="tc-btn-cancel" onClick={() => { setSelectedSlot(null); setError(""); setConflictWarning(null); }}>
                Скасувати
              </button>
              {conflictWarning ? (
                <button className="tc-btn-force" onClick={handleBook} disabled={booking}>
                  {booking ? "Відправка..." : "Все одно записатись →"}
                </button>
              ) : (
                <button className="tc-btn-book" onClick={handleBook} disabled={booking}>
                  {booking ? "Відправка..." : "Надіслати запит →"}
                </button>
              )}
            </div>
          </div>
        )}

        {success && (
          <div className="tc-success">{success}</div>
        )}

        {!loading && slots.length === 0 && !success && (
          <div className="tc-no-slots">
            Викладач ще не додав доступних слотів для консультацій
          </div>
        )}
      </div>
    </div>
  );
}
