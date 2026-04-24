import { format } from "date-fns";
import { uk } from "date-fns/locale";
import { PAIR_TIMES } from "../hooks/useCalendarData";
import "./DayView.css";

const HOURS = Array.from({ length: 13 }, (_, i) => i + 8); // 8:00–20:00

export default function DayView({ date, events, onClose, onEventClick }) {
  const dayEvents = events.sort((a, b) => a.start - b.start);

  // Позиція події на таймлайні
  const getEventStyle = (event) => {
    const startMins = event.start.getHours() * 60 + event.start.getMinutes();
    const endMins   = event.end.getHours()   * 60 + event.end.getMinutes();
    const top       = ((startMins - 8 * 60) / 60) * 64; // 64px на годину
    const height    = Math.max(((endMins - startMins) / 60) * 64, 40);
    return { top, height };
  };

  return (
    <div className="dayview-overlay" onClick={onClose}>
      <div className="dayview-card" onClick={(e) => e.stopPropagation()}>

        {/* Header */}
        <div className="dayview-header">
          <div className="dayview-header-left">
            <div className="dayview-weekday">
              {format(date, "EEEE", { locale: uk })}
            </div>
            <div className="dayview-date">
              {format(date, "d MMMM yyyy", { locale: uk })}
            </div>
          </div>
          <button className="dayview-close" onClick={onClose}>✕</button>
        </div>

        {/* Timeline */}
        <div className="dayview-body">
          <div className="dayview-timeline">

            {/* Hour lines */}
            {HOURS.map((hour) => (
              <div key={hour} className="dayview-hour-row">
                <div className="dayview-hour-label">{hour}:00</div>
                <div className="dayview-hour-line" />
              </div>
            ))}

            {/* Events */}
            <div className="dayview-events-layer">
              {dayEvents.length === 0 && (
                <div className="dayview-empty">Немає занять на цей день</div>
              )}
              {dayEvents.map((event) => {
                const { top, height } = getEventStyle(event);
                return (
                  <div
                    key={event.id}
                    className="dayview-event"
                    style={{
                      top:          `${top}px`,
                      minHeight:    `${height}px`,
                      background:   event.color.bg,
                      borderLeft:   `4px solid ${event.color.border}`,
                      color:        event.color.text,
                    }}
                    onClick={() => onEventClick?.(event)}
                  >
                    <div className="dayview-event-time">
                      {format(event.start, "HH:mm")} — {format(event.end, "HH:mm")}
                    </div>
                    <div className="dayview-event-title">{event.title}</div>
                    {event.teacherName && (
                      <div className="dayview-event-teacher">
                        👤 {event.teacherName}
                      </div>
                    )}
                    {event.groups?.length > 0 && (
                      <div className="dayview-event-groups">
                        👥 {event.groups.map((g) => g.name || g).join(", ")}
                      </div>
                    )}
                    {event.room && (
                      <div className="dayview-event-room">📍 {event.room}</div>
                    )}
                    {event.color.label && (
                      <div
                        className="dayview-event-type"
                        style={{ background: event.color.border + "22", color: event.color.border }}
                      >
                        {event.color.label}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        </div>

        {/* Pair times reference */}
        <div className="dayview-footer">
          <div className="dayview-pairs">
            {Object.entries(PAIR_TIMES).map(([num, time]) => (
              <span key={num} className="dayview-pair-ref">
                {num}. {time.start}–{time.end}
              </span>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
