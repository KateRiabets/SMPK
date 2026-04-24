import { useState, useEffect, useCallback } from "react";
import {
  startOfWeek, addDays, addWeeks, subWeeks, format as formatDate, isToday,
} from "date-fns";
import { uk } from "date-fns/locale";
import {
  createSlot, deleteSlot, getSlots, getTeacherSchedule,
  getFreeBusy, getGoogleStatus,
} from "../services/api";
import { parseKpiSchedule, getKpiWeekNumber } from "../hooks/useCalendarData";
import "./ConsultationPlanner.css";

const DAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Нд"];
const GRID_START = 8 * 60;
const GRID_END   = 20 * 60;
const STEP       = 15;   // крок сітки 15 хв — дозволяє слоти по 15 і 30 хв
const ROW_H      = 18;   // висота одного рядка (15 хв)

const ROWS = [];
for (let m = GRID_START; m < GRID_END; m += STEP) {
  const h = Math.floor(m / 60);
  const min = m % 60;
  ROWS.push({
    totalMin: m,
    min,
    label: `${String(h).padStart(2,"0")}:${String(min).padStart(2,"0")}`,
  });
}

function toMin(t) {
  const [h, m] = t.split(":").map(Number);
  return h * 60 + m;
}
function minToTime(m) {
  return `${String(Math.floor(m/60)).padStart(2,"0")}:${String(m%60).padStart(2,"0")}`;
}
function minToY(m)  { return ((m - GRID_START) / STEP) * ROW_H; }
function durToH(d)  { return (d / STEP) * ROW_H; }

// Генеруємо варіанти часу з кроком 15 хв
const TIME_OPTIONS = [];
for (let m = GRID_START; m <= GRID_END; m += 15) {
  TIME_OPTIONS.push(minToTime(m));
}

export default function ConsultationPlanner({ user, onClose }) {
  const [weekStart, setWeekStart] = useState(startOfWeek(new Date(), { weekStartsOn: 1 }));
  const [kpiEvents, setKpiEvents] = useState([]);
  const [googleEvs, setGoogleEvs] = useState([]);
  const [mySlots,   setMySlots]   = useState([]);

  // Стан панелі створення
  const [creating,  setCreating]  = useState(null); // { dayIndex }
  const [startTime, setStartTime] = useState("10:00");
  const [endTime,   setEndTime]   = useState("10:30");
  const [repeat,    setRepeat]    = useState("once");
  const [slotFormat, setSlotFormat] = useState("offline"); // offline | online
  const [location,  setLocation]  = useState("");
  const [saving,    setSaving]    = useState(false);
  const [error,     setError]     = useState("");
  const [success,   setSuccess]   = useState("");

  // Стан модалки редагування слоту
  const [editSlot,     setEditSlot]     = useState(null);
  const [editSlotFormat, setEditSlotFormat] = useState("offline");
  const [editLocation,   setEditLocation]   = useState("");
  const [editStart, setEditStart] = useState("");
  const [editEnd,   setEditEnd]   = useState("");
  const [editRepeat, setEditRepeat] = useState("once");
  const [editSaving, setEditSaving] = useState(false);
  const [editError,  setEditError]  = useState("");

  const kpiId = user?.kpiLecturerId || user?.kpi_lecturer_id;

  const loadAll = useCallback(async () => {
    const weekStr = formatDate(weekStart, "yyyy-MM-dd'T'00:00:00");

    // Всі запити паралельно
    await Promise.allSettled([
      // КПІ розклад
      kpiId
        ? getTeacherSchedule(kpiId, weekStr)
            .then(res => setKpiEvents(parseKpiSchedule(res.data || {}, weekStart)))
            .catch(() => setKpiEvents([]))
        : Promise.resolve(),

      // Слоти консультацій
      user?.userId
        ? getSlots(user.userId)
            .then(res => {
              const data = Array.isArray(res.data) ? res.data : (res.data?.slots || []);
              setMySlots(data);
            })
            .catch(() => setMySlots([]))
        : Promise.resolve(),

      // Google freebusy
      user?.userId
        ? getGoogleStatus(user.userId)
            .then(async st => {
              if (st.data?.connected) {
                const weekEnd = addDays(weekStart, 6);
                const res = await getFreeBusy(user.userId, weekStart.toISOString(), weekEnd.toISOString());
                setGoogleEvs((res.data?.busy_slots || []).map(s => ({
                  start: new Date(s.start), end: new Date(s.end),
                })));
              } else setGoogleEvs([]);
            })
            .catch(() => setGoogleEvs([]))
        : Promise.resolve(),
    ]);
  }, [kpiId, user?.userId, weekStart]);

  useEffect(() => { loadAll(); }, [loadAll]);

  const evToRect = (start, end) => {
    const sMin = start.getHours() * 60 + start.getMinutes();
    const eMin = end.getHours()   * 60 + end.getMinutes();
    const top  = minToY(Math.max(sMin, GRID_START));
    const h    = durToH(Math.min(eMin, GRID_END) - Math.max(sMin, GRID_START));
    return { top, height: Math.max(h, ROW_H) };
  };

  const isOverlap = (aS, aE, bS, bE) => aS < bE && aE > bS;

  const isBusyAt = (dayIndex, startMin, endMin) => {
    const dayStr = formatDate(addDays(weekStart, dayIndex), "yyyy-MM-dd");
    const kpiEv = kpiEvents.find(ev => {
      if (formatDate(ev.start, "yyyy-MM-dd") !== dayStr) return false;
      return isOverlap(startMin, endMin,
        ev.start.getHours()*60 + ev.start.getMinutes(),
        ev.end.getHours()*60   + ev.end.getMinutes());
    });
    const busyG = googleEvs.some(ev => {
      if (formatDate(ev.start, "yyyy-MM-dd") !== dayStr) return false;
      return isOverlap(startMin, endMin,
        ev.start.getHours()*60 + ev.start.getMinutes(),
        ev.end.getHours()*60   + ev.end.getMinutes());
    });
    const busyKpi = !!kpiEv;
    const label = kpiEv?.title || (busyG ? "Google Calendar" : "");
    return { busyKpi, busyGoogle: busyG, busy: busyKpi || busyG, label };
  };

  // Перевірка перекриття з існуючими слотами (виключаючи конкретний слот при редагуванні)
  const hasSlotOverlap = (dayIndex, startMin, endMin, excludeSlotId = null) => {
    const dayStr = formatDate(addDays(weekStart, dayIndex), "yyyy-MM-dd");
    return mySlots.some(s => {
      if (s.id_slot === excludeSlotId) return false;
      const d = new Date(s.start_time);
      if (formatDate(d, "yyyy-MM-dd") !== dayStr) return false;
      const sMin = d.getHours()*60 + d.getMinutes();
      const eMin = new Date(s.end_time).getHours()*60 + new Date(s.end_time).getMinutes();
      return isOverlap(startMin, endMin, sMin, eMin);
    });
  };

  const hasSlotAt = (dayIndex, totalMin) => {
    const dayStr = formatDate(addDays(weekStart, dayIndex), "yyyy-MM-dd");
    return mySlots.some(s => {
      const d = new Date(s.start_time);
      return formatDate(d, "yyyy-MM-dd") === dayStr &&
             d.getHours()*60 + d.getMinutes() === totalMin;
    });
  };

  const getSlotAtRow = (dayIndex, totalMin) => {
    const dayStr = formatDate(addDays(weekStart, dayIndex), "yyyy-MM-dd");
    return mySlots.find(s => {
      const d = new Date(s.start_time);
      return formatDate(d, "yyyy-MM-dd") === dayStr &&
             d.getHours()*60 + d.getMinutes() === totalMin;
    }) || null;
  };

  // Клік на вільний рядок — відкрити панель створення
  const handleRowClick = (dayIndex, row) => {
    const { busy } = isBusyAt(dayIndex, row.totalMin, row.totalMin + STEP);
    const slot = getSlotAtRow(dayIndex, row.totalMin);
    if (slot) {
      // Клік на слот — відкрити редагування
      // Нормалізуємо id (consultation_service може повертати id_slot або slot_id)
      const normalized = { ...slot, id_slot: slot.id_slot || slot.slot_id };
      setEditSlot(normalized);
      setEditStart(formatDate(new Date(slot.start_time), "HH:mm"));
      setEditEnd(formatDate(new Date(slot.end_time), "HH:mm"));
      setEditRepeat("once");
      setEditError("");
      return;
    }
    if (busy) return;
    setCreating({ dayIndex });
    setStartTime(row.label);
    // Встановлюємо кінець: +30 хв або до кінця сітки
    const endMin = Math.min(row.totalMin + 30, GRID_END);
    setEndTime(minToTime(endMin));
    setError(""); setSuccess("");
  };

  // Створення слоту
  const handleCreate = async () => {
    const sMin = toMin(startTime);
    const eMin = toMin(endTime);

    if (eMin <= sMin) { setError("Час закінчення має бути пізніше початку"); return; }
    if (eMin - sMin < 15) { setError("Мінімальна тривалість — 15 хвилин"); return; }

    const { busy, label } = isBusyAt(creating.dayIndex, sMin, eMin);
    if (busy) {
      // Попередження замість жорсткого блокування
      const ok = window.confirm(`⚠️ В цей час є накладка: "${label}"\n\nВсе одно створити слот консультації?`);
      if (!ok) return;
    }
    if (hasSlotOverlap(creating.dayIndex, sMin, eMin)) {
      setError("Цей час перекривається з іншим слотом консультації"); return;
    }

    const dates = [];
    if (repeat === "once")     for (let w=0; w<1;  w++)  dates.push(addDays(addWeeks(weekStart,w), creating.dayIndex));
    if (repeat === "weekly")   for (let w=0; w<8;  w++)  dates.push(addDays(addWeeks(weekStart,w), creating.dayIndex));
    if (repeat === "biweekly") for (let w=0; w<16; w+=2) dates.push(addDays(addWeeks(weekStart,w), creating.dayIndex));

    setSaving(true); setError("");
    try {
      for (const date of dates) {
        await createSlot({
          teacher_user_id: user.userId,
          start_time: `${formatDate(date,"yyyy-MM-dd")}T${startTime}:00`,
          end_time:   `${formatDate(date,"yyyy-MM-dd")}T${endTime}:00`,
          format:   slotFormat,
          location: location || null,
        });
      }
      setSuccess(`Створено ${dates.length} слот${dates.length===1?"":"и/ів"}`);
      setCreating(null);
      await loadAll();
    } catch(e) {
      setError(e.response?.data?.detail || "Помилка при створенні слоту");
    } finally { setSaving(false); }
  };

  // Видалення слоту
  const handleDeleteSlot = async () => {
    if (!editSlot) return;
    if (!window.confirm("Видалити цей слот консультації?")) return;
    setEditSaving(true);
    try {
      await deleteSlot(editSlot.id_slot);
      setEditSlot(null);
      setSuccess("Слот видалено");
      await loadAll();
    } catch(e) {
      setEditError(e.response?.data?.detail || "Помилка при видаленні");
    } finally { setEditSaving(false); }
  };

  // Збереження змін слоту
  const handleSaveEdit = async () => {
    if (!editSlot) return;
    const sMin = toMin(editStart);
    const eMin = toMin(editEnd);
    const dayStr = formatDate(new Date(editSlot.start_time), "yyyy-MM-dd");

    if (eMin <= sMin) { setEditError("Час закінчення має бути пізніше початку"); return; }
    if (eMin - sMin < 15) { setEditError("Мінімальна тривалість — 15 хвилин"); return; }

    // Знайти dayIndex для перевірки
    const slotDate = new Date(editSlot.start_time);
    const dayIndex = Math.round((slotDate - weekStart) / (1000*60*60*24));

    if (dayIndex >= 0 && dayIndex < 7) {
      const { busy } = isBusyAt(dayIndex, sMin, eMin);
      if (busy) { setEditError("Цей час зайнятий парою або Google Calendar"); return; }
      if (hasSlotOverlap(dayIndex, sMin, eMin, editSlot.id_slot)) {
        setEditError("Цей час перекривається з іншим слотом"); return;
      }
    }

    setEditSaving(true); setEditError("");
    try {
      // TODO: оновити слот через API коли буде ендпоінт
      // Поки що: видалити і створити новий
      const dates = [];
      if (editRepeat === "once")     dates.push(new Date(editSlot.start_time));
      if (editRepeat === "weekly")   for (let w=0; w<8;  w++) dates.push(addWeeks(new Date(editSlot.start_time), w));
      if (editRepeat === "biweekly") for (let w=0; w<16; w+=2) dates.push(addWeeks(new Date(editSlot.start_time), w));

      for (const date of dates) {
        await createSlot({
          teacher_user_id: user.userId,
          start_time: `${formatDate(date,"yyyy-MM-dd")}T${editStart}:00`,
          end_time:   `${formatDate(date,"yyyy-MM-dd")}T${editEnd}:00`,
          format:   editSlotFormat,
          location: editLocation || null,
        });
      }
      setEditSlot(null);
      setSuccess(`Оновлено слот`);
      await loadAll();
    } catch(e) {
      setEditError(e.response?.data?.detail || "Помилка при збереженні");
    } finally { setEditSaving(false); }
  };

  const weekDays = Array.from({ length: 7 }, (_, i) => addDays(weekStart, i));
  const totalH   = ROWS.length * ROW_H;

  return (
    <div className="cp-overlay" onClick={onClose}>
      <div className="cp-modal" onClick={e => e.stopPropagation()}>

        {/* Header */}
        <div className="cp-header">
          <div className="cp-header-left">
            <h2 className="cp-title">Планування консультацій</h2>
            <div className="cp-week-nav">
              <button onClick={() => setWeekStart(subWeeks(weekStart,1))}>‹</button>
              <span>
                {formatDate(weekStart,"d MMM",{locale:uk})} –{" "}
                {formatDate(addDays(weekStart,6),"d MMM yyyy",{locale:uk})}
                <span className="cp-week-num"> ({getKpiWeekNumber(weekStart)}-й тиждень)</span>
              </span>
              <button onClick={() => setWeekStart(addWeeks(weekStart,1))}>›</button>
            </div>
          </div>
          <button className="cp-close" onClick={onClose}>✕</button>
        </div>

        {/* Legend */}
        <div className="cp-legend">
          <span className="cp-legend-item"><span className="cp-dot kpi"/>Пара за розкладом</span>
          <span className="cp-legend-item"><span className="cp-dot slot"/>Слот консультації (клікни для редагування)</span>
          <span className="cp-legend-item"><span className="cp-dot google"/>Google Calendar</span>
          <span className="cp-legend-item"><span className="cp-dot free"/>Вільно (клікни щоб додати)</span>
        </div>

        {/* Grid */}
        <div className="cp-body">
          <div className="cp-grid-wrap">
            <div className="cp-time-axis">
              {ROWS.map(row => (
                <div key={row.totalMin} className="cp-time-tick" style={{height: ROW_H}}>
                  {row.label}
                </div>
              ))}
            </div>

            <div className="cp-days-wrap">
              <div className="cp-day-headers">
                {weekDays.map((day, i) => (
                  <div key={i} className={`cp-day-header ${isToday(day)?"today":""}`}>
                    <div className="cp-day-name">{DAYS[i]}</div>
                    <div className="cp-day-date">{formatDate(day,"d MMM",{locale:uk})}</div>
                  </div>
                ))}
              </div>

              <div className="cp-columns" style={{height: totalH}}>
                {weekDays.map((_, dayIndex) => (
                  <div key={dayIndex} className="cp-column">

                    {ROWS.map(row => {
                      const endMin = row.totalMin + STEP;
                      const { busy } = isBusyAt(dayIndex, row.totalMin, endMin);
                      const slot = getSlotAtRow(dayIndex, row.totalMin);
                      const isCr = creating?.dayIndex===dayIndex &&
                                   toMin(startTime) <= row.totalMin && row.totalMin < toMin(endTime);

                      return (
                        <div
                          key={row.totalMin}
                          className={[
                            "cp-row",
                            isCr   ? "creating" : "",
                            !busy && !slot ? "free" : "",
                            busy   ? "row-busy"  : "",
                          ].join(" ")}
                          style={{ top: minToY(row.totalMin), height: ROW_H }}
                          onClick={() => handleRowClick(dayIndex, row)}
                        />
                      );
                    })}

                    {/* КПІ пари */}
                    {kpiEvents
                      .filter(ev => formatDate(ev.start,"yyyy-MM-dd") === formatDate(addDays(weekStart,dayIndex),"yyyy-MM-dd"))
                      .map((ev, idx) => {
                        const { top, height } = evToRect(ev.start, ev.end);
                        return (
                          <div key={idx} className="cp-block kpi-block" style={{top, height}}>
                            <div className="cp-block-title">{ev.title}</div>
                            {ev.groups?.length > 0 && (
                              <div className="cp-block-sub">{ev.groups.map(g=>g.name||g).join(", ")}</div>
                            )}
                          </div>
                        );
                      })}

                    {/* Google події */}
                    {googleEvs
                      .filter(ev => formatDate(ev.start,"yyyy-MM-dd") === formatDate(addDays(weekStart,dayIndex),"yyyy-MM-dd"))
                      .map((ev, idx) => {
                        const { top, height } = evToRect(ev.start, ev.end);
                        return (
                          <div key={idx} className="cp-block google-block" style={{top, height}}>
                            <div className="cp-block-title">Google</div>
                          </div>
                        );
                      })}

                    {/* Слоти консультацій */}
                    {mySlots
                      .filter(s => formatDate(new Date(s.start_time),"yyyy-MM-dd") === formatDate(addDays(weekStart,dayIndex),"yyyy-MM-dd"))
                      .map((s, idx) => {
                        const start = new Date(s.start_time);
                        const end   = new Date(s.end_time);
                        const { top, height } = evToRect(start, end);
                        const isTaken = !s.is_available;
                        return (
                          <div
                            key={idx}
                            className={`cp-block slot-block ${isTaken ? "taken" : "clickable"}`}
                            style={{top, height, opacity: isTaken ? 0.6 : 1, cursor: isTaken ? "default" : "pointer"}}
                            title={isTaken ? "Слот зарезервовано студентом — редагування недоступне" : ""}
                            onClick={(e) => {
                              e.stopPropagation();
                              if (isTaken) return; // не відкривати редагування
                              const normalized = { ...s, id_slot: s.id_slot || s.slot_id };
                              setEditSlot(normalized);
                              setEditStart(formatDate(start,"HH:mm"));
                              setEditEnd(formatDate(end,"HH:mm"));
                              setEditRepeat("once");
                              setEditError("");
                              setCreating(null);
                            }}
                          >
                            <div className="cp-block-title">
                              {formatDate(start,"HH:mm")}–{formatDate(end,"HH:mm")}
                            </div>
                            <div className="cp-block-sub">
                              {isTaken ? "🔒 Зарезервовано" : "✏️ Консультація"}
                            </div>
                          </div>
                        );
                      })}

                    {/* Preview при створенні */}
                    {creating?.dayIndex === dayIndex && (() => {
                      const sMin = toMin(startTime);
                      const eMin = toMin(endTime);
                      if (isNaN(sMin) || isNaN(eMin) || eMin <= sMin) return null;
                      const top = minToY(sMin);
                      const height = durToH(eMin - sMin);
                      return (
                        <div className="cp-block creating-block" style={{top, height: Math.max(height, ROW_H)}}>
                          <div className="cp-block-title">{startTime}–{endTime}</div>
                        </div>
                      );
                    })()}
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>

        {/* Панель створення */}
        {creating && (
          <div className="cp-create-panel">
            <div className="cp-create-info">
              <strong>
                {DAYS[creating.dayIndex]},{" "}
                {formatDate(addDays(weekStart, creating.dayIndex),"d MMMM",{locale:uk})}
              </strong>
            </div>

            <div className="cp-time-row">
              <div className="cp-time-field">
                <label>Початок</label>
                <select value={startTime} onChange={e => {
                  setStartTime(e.target.value);
                  // Автоматично встановити кінець якщо він раніше початку
                  const sMin = toMin(e.target.value);
                  const eMin = toMin(endTime);
                  if (eMin <= sMin) setEndTime(minToTime(Math.min(sMin + 30, GRID_END)));
                }}>
                  {TIME_OPTIONS.filter(t => toMin(t) < GRID_END).map(t => (
                    <option key={t} value={t}>{t}</option>
                  ))}
                </select>
              </div>
              <span className="cp-time-sep">—</span>
              <div className="cp-time-field">
                <label>Кінець</label>
                <select value={endTime} onChange={e => setEndTime(e.target.value)}>
                  {TIME_OPTIONS.filter(t => toMin(t) > toMin(startTime)).map(t => (
                    <option key={t} value={t}>{t}</option>
                  ))}
                </select>
              </div>
              <div className="cp-duration-badge">
                {toMin(endTime) > toMin(startTime) ? `${toMin(endTime)-toMin(startTime)} хв` : ""}
              </div>
            </div>

            {/* Формат консультації */}
            <div className="cp-repeat-row">
              <span className="cp-repeat-label">Формат:</span>
              {[
                { value:"offline", label:"🏛 Офлайн" },
                { value:"online",  label:"💻 Онлайн"  },
              ].map(f => (
                <button key={f.value}
                  className={`cp-repeat-btn ${slotFormat===f.value?"active":""}`}
                  onClick={() => setSlotFormat(f.value)}>
                  {f.label}
                </button>
              ))}
            </div>

            <div className="cp-field">
              <label>{slotFormat==="online" ? "Посилання" : "Аудиторія"}</label>
              <input className="cp-input"
                value={location}
                onChange={e => setLocation(e.target.value)}
                placeholder={slotFormat==="online" ? "https://meet.google.com/..." : "напр. 18-302"} />
            </div>

            <div className="cp-repeat-row">
              <span className="cp-repeat-label">Повторення:</span>
              {[
                { value:"once",     label:"Одноразово" },
                { value:"weekly",   label:"Щотижня (8 тижнів)" },
                { value:"biweekly", label:"Через тиждень (8 разів)" },
              ].map(opt => (
                <button key={opt.value}
                  className={`cp-repeat-btn ${repeat===opt.value?"active":""}`}
                  onClick={() => setRepeat(opt.value)}>
                  {opt.label}
                </button>
              ))}
            </div>

            {error && <div className="cp-error">{error}</div>}

            <div className="cp-create-actions">
              <button className="cp-btn-cancel" onClick={() => setCreating(null)}>Скасувати</button>
              <button className="cp-btn-save" onClick={handleCreate} disabled={saving}>
                {saving ? "Збереження..." : "Створити слот"}
              </button>
            </div>
          </div>
        )}

        {success && !creating && (
          <div className="cp-success-bar">{success}</div>
        )}
      </div>

      {/* Модалка редагування слоту */}
      {editSlot && (
        <div className="cp-edit-overlay" onClick={() => setEditSlot(null)}>
          <div className="cp-edit-modal" onClick={e => e.stopPropagation()}>
            <div className="cp-edit-header">
              <h3>Редагування слоту</h3>
              <button className="cp-close" onClick={() => setEditSlot(null)}>✕</button>
            </div>

            <div className="cp-edit-info">
              {formatDate(new Date(editSlot.start_time), "EEEE, d MMMM yyyy", {locale:uk})}
            </div>

            <div className="cp-time-row">
              <div className="cp-time-field">
                <label>Початок</label>
                <select value={editStart} onChange={e => {
                  setEditStart(e.target.value);
                  const sMin = toMin(e.target.value);
                  if (toMin(editEnd) <= sMin) setEditEnd(minToTime(Math.min(sMin + 30, GRID_END)));
                }}>
                  {TIME_OPTIONS.filter(t => toMin(t) < GRID_END).map(t => (
                    <option key={t} value={t}>{t}</option>
                  ))}
                </select>
              </div>
              <span className="cp-time-sep">—</span>
              <div className="cp-time-field">
                <label>Кінець</label>
                <select value={editEnd} onChange={e => setEditEnd(e.target.value)}>
                  {TIME_OPTIONS.filter(t => toMin(t) > toMin(editStart)).map(t => (
                    <option key={t} value={t}>{t}</option>
                  ))}
                </select>
              </div>
              <div className="cp-duration-badge">
                {toMin(editEnd) > toMin(editStart) ? `${toMin(editEnd)-toMin(editStart)} хв` : ""}
              </div>
            </div>

            {/* Формат і локація */}
            <div className="cp-repeat-row" style={{marginTop:8}}>
              <span className="cp-repeat-label">Формат:</span>
              {[{value:"offline",label:"🏛 Офлайн"},{value:"online",label:"💻 Онлайн"}].map(f => (
                <button key={f.value}
                  className={`cp-repeat-btn ${editSlotFormat===f.value?"active":""}`}
                  onClick={() => setEditSlotFormat(f.value)}>
                  {f.label}
                </button>
              ))}
            </div>
            <div className="cp-field">
              <label>{editSlotFormat==="online" ? "Посилання" : "Аудиторія"}</label>
              <input className="cp-input"
                value={editLocation}
                onChange={e => setEditLocation(e.target.value)}
                placeholder={editSlotFormat==="online" ? "https://meet.google.com/..." : "напр. 18-302"} />
            </div>

            <div className="cp-repeat-row">
              <span className="cp-repeat-label">Також оновити:</span>
              {[
                { value:"once",     label:"Тільки цей" },
                { value:"weekly",   label:"Щотижня (8)" },
                { value:"biweekly", label:"Через тиждень (8)" },
              ].map(opt => (
                <button key={opt.value}
                  className={`cp-repeat-btn ${editRepeat===opt.value?"active":""}`}
                  onClick={() => setEditRepeat(opt.value)}>
                  {opt.label}
                </button>
              ))}
            </div>

            {editError && <div className="cp-error">{editError}</div>}

            <div className="cp-edit-actions">
              <button className="cp-btn-delete" onClick={handleDeleteSlot} disabled={editSaving}>
                🗑 Видалити
              </button>
              <button className="cp-btn-cancel" onClick={() => setEditSlot(null)}>Скасувати</button>
              <button className="cp-btn-save" onClick={handleSaveEdit} disabled={editSaving}>
                {editSaving ? "Збереження..." : "Зберегти"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
