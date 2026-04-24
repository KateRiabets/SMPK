import { useState, useEffect } from "react";
import {
  startOfMonth, endOfMonth, startOfWeek, endOfWeek,
  addDays, addMonths, subMonths, format,
  isSameMonth, isToday,
} from "date-fns";
import { uk } from "date-fns/locale";
import { useCalendarData, EVENT_COLORS, getKpiWeekNumber } from "../hooks/useCalendarData";
import { useAuth } from "../context/AuthContext";
import { getStudentProfile as getProfile, getKpiGroups } from "../services/api";
import DayView from "./DayView";
import ConsultationPlanner from "./ConsultationPlanner";
import TeacherSearch from "./TeacherSearch";
import AdminPanel from "./AdminPanel";
import EventModal from "./EventModal";
import MyEventsPanel from "./MyEventsPanel";
import ConsultationRequests from "./ConsultationRequests";
import ProfileModal from "./ProfileModal";
import SubjectLinks from "./SubjectLinks";
import NotificationBell from "./NotificationBell";
import MyRequests from "./MyRequests";
import LessonModal from "./LessonModal";
import Sidebar from "./Sidebar";
import "./Calendar.css";

const WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Нд"];

export default function Calendar() {
  const { user, logout }              = useAuth();
  const [currentDate, setCurrentDate] = useState(new Date());
  const [scheduleId, setScheduleId]   = useState(null);
  const [groupName, setGroupName]     = useState("");
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [profileLoaded, setProfileLoaded] = useState(false);
  const [showNoSchedule, setShowNoSchedule] = useState(false);

  const [dayViewDate, setDayViewDate]       = useState(null);
  const [selectedLesson, setSelectedLesson] = useState(null);
  const [showPlanner, setShowPlanner]         = useState(false);
  const [showSearch, setShowSearch]           = useState(false);
  const [showAdmin,  setShowAdmin]            = useState(false);
  const [showEventModal, setShowEventModal]   = useState(false);
  const [showMyEvents, setShowMyEvents]         = useState(false);
  const [showConsultRequests, setShowConsultRequests] = useState(false);
  const [showProfile,      setShowProfile]      = useState(false);
  const [showSubjectLinks, setShowSubjectLinks] = useState(false);
  const [showMyRequests, setShowMyRequests]     = useState(false);
  const [eventModalDate, setEventModalDate]   = useState(null);
  const [editingEvent, setEditingEvent]       = useState(null);

  const isTeacher = user?.roles?.includes("TEA");

  useEffect(() => {
    if (profileLoaded && isTeacher && !scheduleId) {
      const t = setTimeout(() => setShowNoSchedule(true), 3000);
      return () => clearTimeout(t);
    } else {
      setShowNoSchedule(false);
    }
  }, [profileLoaded, isTeacher, scheduleId]);

  const { events, loading, googleConnected, googleNeedsReconnect, getEventsForDay, refetch, refetchEvents } =
    useCalendarData(currentDate, scheduleId);

  useEffect(() => {
    if (!user) return;

    // Запускаємо профіль і групи паралельно — не чекаємо профіль щоб почати завантаження груп
    const profileReq = getProfile(user.userId);
    const groupsReq  = isTeacher ? Promise.resolve(null) : getKpiGroups().catch(() => null);

    Promise.all([profileReq, groupsReq])
      .then(([profileRes, groupsRes]) => {
        const profile = profileRes.data;
        if (isTeacher) {
          if (profile.kpi_lecturer_id) setScheduleId(profile.kpi_lecturer_id);
        } else {
          const gName = profile.group_name;
          if (gName) {
            setGroupName(gName);
            const groups = groupsRes
              ? (Array.isArray(groupsRes.data) ? groupsRes.data : (groupsRes.data?.data || []))
              : [];
            const found = groups.find((g) => g.name?.toLowerCase() === gName.toLowerCase());
            if (found) setScheduleId(String(found.id));
          }
        }
      })
      .catch(() => {})
      .finally(() => setProfileLoaded(true));
  }, [user, isTeacher]);

  const buildCalendarDays = () => {
    const start = startOfWeek(startOfMonth(currentDate), { weekStartsOn: 1 });
    const end   = endOfWeek(endOfMonth(currentDate),     { weekStartsOn: 1 });
    const days  = [];
    let day     = start;
    while (day <= end) { days.push(new Date(day)); day = addDays(day, 1); }
    return days;
  };

  const days    = buildCalendarDays();
  const handleDayClick = (day) => setDayViewDate(day);

  const handleEventClick = (e, event) => {
    e?.stopPropagation?.();
    if (event.type === "custom" && event.type !== "consultation-event") {
      setEditingEvent(event.rawEvent);
      setEventModalDate(null);
      setShowEventModal(true);
    } else if (event.type?.startsWith("kpi") || event.type === "consultation" || event.type === "consultation-event" || event.type === "google") {
      setSelectedLesson(event);
    } else {
      setDayViewDate(event.start);
    }
  };

  return (
    <div className="cal-root">
      <Sidebar
        open={sidebarOpen}
        user={{ ...user, groupName }}
        googleConnected={googleConnected}
        googleNeedsReconnect={googleNeedsReconnect}
        onDayClick={handleDayClick}
        onLogout={logout}
        onConsultations={() => setShowPlanner(true)}
        onCreateEvent={() => { setEventModalDate(new Date()); setEditingEvent(null); setShowEventModal(true); }}
        onMyEvents={() => setShowMyEvents(true)}
        onConsultRequests={() => setShowConsultRequests(true)}
        onSubjectLinks={() => setShowSubjectLinks(true)}
        onMyRequests={() => setShowMyRequests(true)}
        onProfile={() => setShowProfile(true)}
      />

      <div className={`cal-main ${sidebarOpen ? "with-sidebar" : ""}`}>

        {/* Header */}
        <header className="cal-header">
          <button className="cal-sidebar-toggle" onClick={() => setSidebarOpen(!sidebarOpen)}>
            ☰
          </button>

          <div className="cal-nav">
            <button className="cal-nav-btn" onClick={() => setCurrentDate(subMonths(currentDate, 1))}>‹</button>
            <h2 className="cal-month-title">
              {format(currentDate, "LLLL yyyy", { locale: uk })}
            </h2>
            <button className="cal-nav-btn" onClick={() => setCurrentDate(addMonths(currentDate, 1))}>›</button>
          </div>

          <div className="cal-header-right">
            {!isTeacher && groupName && (
              <div className="cal-group-badge">
                <span>📚</span>
                <span>{groupName}</span>
              </div>
            )}

            {/* Єдиний дзвіночок нотифікацій */}
            <NotificationBell
              onOpenConsultations={() => isTeacher ? setShowConsultRequests(true) : null}
              onOpenEvents={() => setShowMyEvents(true)}
            />

            {(isTeacher || user?.roles?.includes("STU")) && (
              <div className="cal-group-badge cal-group-badge-clickable"
                onClick={() => setShowProfile(true)}
                title="Налаштування профілю">
                <span>👤</span>
                <span>{user.fullName?.split(" ")[0]}</span>
                <span style={{fontSize:11, color:"#9CA3AF"}}>⚙</span>
              </div>
            )}

            {user?.roles?.includes("ADM") && (
              <button className="cal-admin-btn" onClick={() => setShowAdmin(true)}
                title="Адміністрування">
                ⚙️
              </button>
            )}

            {!isTeacher && (
              <button className="cal-search-btn" onClick={() => setShowSearch(true)} title="Знайти викладача">
                🔍
              </button>
            )}

            <button className="cal-today-btn" onClick={() => setCurrentDate(new Date())}>
              Сьогодні
            </button>
            {loading && <span className="cal-loading-dot" />}
            <button className="cal-refresh-btn" onClick={refetch} title="Оновити">↻</button>
          </div>
        </header>

        {isTeacher && showNoSchedule && !scheduleId && (
          <div className="cal-no-schedule">
            ⚠️ КПІ розклад не знайдено. Перевірте що ваше ФІО збігається з КПІ базою, або прив'яжіть вручну.
          </div>
        )}

        <div className="cal-weekdays">
          {WEEKDAYS.map((d) => (
            <div key={d} className="cal-weekday">{d}</div>
          ))}
        </div>

        <div className="cal-grid">
          {days.map((day) => {
            const dayEvents  = getEventsForDay(day);
            const isCurrentM = isSameMonth(day, currentDate);
            const isTodayDay = isToday(day);
            const isWeekend  = [0, 6].includes(day.getDay());

            return (
              <div
                key={day.toISOString()}
                className={[
                  "cal-cell",
                  !isCurrentM ? "other-month" : "",
                  isTodayDay  ? "today"       : "",
                  isWeekend   ? "weekend"     : "",
                ].join(" ")}
                onClick={() => handleDayClick(day)}
              >
                <div className="cal-cell-header">
                  <span className="cal-day-num">{format(day, "d")}</span>
                </div>

                <div className="cal-events">
                  {dayEvents.slice(0, 4).map((event) => (
                    <div
                      key={event.id}
                      className="cal-event-chip"
                      style={{
                        background: event.color.bg,
                        borderLeft: `3px solid ${event.color.border}`,
                        color:      event.color.text,
                      }}
                      onClick={(e) => handleEventClick(e, event)}
                      title={`${format(event.start, "HH:mm")} ${event.title}`}
                    >
                      <span className="cal-event-time">{format(event.start, "HH:mm")}</span>
                      <span className="cal-event-title">{event.title}</span>
                    </div>
                  ))}
                  {dayEvents.length > 4 && (
                    <div className="cal-more" onClick={() => handleDayClick(day)}>
                      +{dayEvents.length - 4} ще
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {dayViewDate && (
        <DayView
          date={dayViewDate}
          events={getEventsForDay(dayViewDate)}
          onClose={() => setDayViewDate(null)}
          onEventClick={(event) => {
            if (event.type === "custom" && event.type !== "consultation-event") {
              setEditingEvent(event.rawEvent);
              setEventModalDate(null);
              setShowEventModal(true);
            } else if (event.type?.startsWith("kpi") || event.type === "consultation" || event.type === "consultation-event" || event.type === "google") {
              setSelectedLesson(event);
            }
          }}
        />
      )}

      {showAdmin && <AdminPanel onClose={() => setShowAdmin(false)} />}

      {showSubjectLinks && isTeacher && (
        <SubjectLinks onClose={() => setShowSubjectLinks(false)} />
      )}

      {showMyRequests && !isTeacher && (
        <MyRequests onClose={() => setShowMyRequests(false)} />
      )}

      {showProfile && <ProfileModal onClose={() => setShowProfile(false)} />}

      {showConsultRequests && isTeacher && (
        <ConsultationRequests
          user={user}
          onClose={() => setShowConsultRequests(false)}
          onApproved={() => {
            refetchEvents?.();
            setTimeout(() => refetchEvents?.(), 2000);
          }}
        />
      )}

      {showMyEvents && (
        <MyEventsPanel
          user={user}
          onClose={() => setShowMyEvents(false)}
          onEdit={(ev) => {
            setEditingEvent(ev);
            setEventModalDate(null);
            setShowMyEvents(false);
            setShowEventModal(true);
          }}
        />
      )}

      {showEventModal && (
        <EventModal
          user={user}
          date={eventModalDate}
          event={editingEvent}
          mode={editingEvent ? "view" : "create"}
          onClose={() => { setShowEventModal(false); setEditingEvent(null); }}
          onSaved={() => refetchEvents?.()}
        />
      )}

      {showSearch && <TeacherSearch user={user} onClose={() => setShowSearch(false)} />}

      {showPlanner && (
        <ConsultationPlanner
          user={{ ...user, kpiLecturerId: user.kpiLecturerId || user.kpi_lecturer_id }}
          onClose={() => setShowPlanner(false)}
        />
      )}

      {selectedLesson && (
        <LessonModal
          event={selectedLesson}
          user={user}
          onClose={() => setSelectedLesson(null)}
        />
      )}
    </div>
  );
}
