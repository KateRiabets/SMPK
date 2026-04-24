import { useState, useEffect, useCallback } from "react";
import {
  startOfMonth, endOfMonth, startOfWeek, endOfWeek,
  addDays, format,
} from "date-fns";
import { getFreeBusy, getGoogleStatus, getGroupSchedule, getTeacherSchedule, getEvents } from "../services/api";

// Короткий кеш для events і freebusy — 2 хвилини
// Актуальність: при будь-якій зміні (створення події, підтвердження консультації)
// дані оновлюються через refetchEvents() примусово
const _eventsCache  = new Map(); // key: "userId-monthStart" -> {data, ts}
const _freebusyCache = new Map();
const SHORT_TTL = 5 * 60 * 1000; // 5 хвилин

function shortCacheGet(map, key) {
  const entry = map.get(key);
  if (!entry) return null;
  if (Date.now() - entry.ts > SHORT_TTL) { map.delete(key); return null; }
  return entry.data;
}
function shortCacheSet(map, key, data) {
  map.set(key, { data, ts: Date.now() });
}
import { useAuth } from "../context/AuthContext";

export const EVENT_COLORS = {
  kpi_lecture:  { bg: "#EEF2FF", border: "#6366F1", text: "#4338CA", dot: "#6366F1", label: "Лекція" },
  kpi_practice: { bg: "#F5F3FF", border: "#8B5CF6", text: "#6D28D9", dot: "#8B5CF6", label: "Практика" },
  kpi_lab:      { bg: "#FAF5FF", border: "#A855F7", text: "#7E22CE", dot: "#A855F7", label: "Лабораторна" },
  consultation: { bg: "#F0FDF4", border: "#22C55E", text: "#15803D", dot: "#22C55E", label: "Консультація" },
  department:   { bg: "#FFF7ED", border: "#F97316", text: "#C2410C", dot: "#F97316", label: "Кафедральна подія" },
  google:       { bg: "#F0F9FF", border: "#0EA5E9", text: "#0369A1", dot: "#0EA5E9", label: "Google Calendar" },
};

const LESSON_TYPE_MAP = {
  "lec":  "kpi_lecture",
  "Лек":  "kpi_lecture",  "Лекц": "kpi_lecture",  "Лекція": "kpi_lecture",
  "prac": "kpi_practice",
  "Прак": "kpi_practice", "Практ": "kpi_practice", "Практика": "kpi_practice",
  "lab":  "kpi_lab",
  "Лаб":  "kpi_lab",      "Лабор": "kpi_lab",      "Лабораторна": "kpi_lab",
};

const TIME_TO_PAIR = {
  "08:30": { num: 1, end: "10:05" },
  "10:25": { num: 2, end: "12:00" },
  "12:20": { num: 3, end: "13:55" },
  "14:15": { num: 4, end: "15:50" },
  "16:10": { num: 5, end: "17:45" },
  "18:05": { num: 6, end: "19:40" },
};

export const PAIR_TIMES = {
  1: { start: "08:30", end: "10:05" },
  2: { start: "10:25", end: "12:00" },
  3: { start: "12:20", end: "13:55" },
  4: { start: "14:15", end: "15:50" },
  5: { start: "16:10", end: "17:45" },
  6: { start: "18:05", end: "19:40" },
};

// Дата початку семестру — зберігається в localStorage адміном
export function getSemesterStart() {
  const stored = localStorage.getItem("semesterStart");
  if (stored) return new Date(stored);
  // Fallback: перший понеділок вересня поточного навчального року
  const now = new Date();
  const year = now.getMonth() >= 8 ? now.getFullYear() : now.getFullYear() - 1;
  const sep1 = new Date(year, 8, 1);
  // Знаходимо перший понеділок вересня
  const dow = sep1.getDay(); // 0=Sun
  const daysToMon = dow === 1 ? 0 : dow === 0 ? 1 : 8 - dow;
  return new Date(year, 8, 1 + daysToMon);
}

export function setSemesterStart(date) {
  localStorage.setItem("semesterStart", date instanceof Date ? date.toISOString() : date);
}

export function getKpiWeekNumber(date) {
  const semStart = getSemesterStart();
  // Знаходимо понеділок тижня що перевіряємо
  const d = new Date(date);
  const dow = d.getDay();
  const daysToMon = dow === 0 ? -6 : 1 - dow;
  const weekMon = new Date(d);
  weekMon.setDate(d.getDate() + daysToMon);
  weekMon.setHours(0,0,0,0);

  // Знаходимо понеділок тижня початку семестру
  const sd = new Date(semStart);
  sd.setHours(0,0,0,0);
  const sdDow = sd.getDay();
  const sdDaysToMon = sdDow === 0 ? -6 : 1 - sdDow;
  const semMon = new Date(sd);
  semMon.setDate(sd.getDate() + sdDaysToMon);

  const diffMs   = weekMon - semMon;
  const diffWeeks = Math.round(diffMs / (7 * 24 * 60 * 60 * 1000));
  // Тиждень 1 або 2 (чергуються)
  return diffWeeks % 2 === 0 ? 1 : 2;
}

export function parseKpiSchedule(scheduleData, weekMonday) {
  const weekNum = getKpiWeekNumber(weekMonday);
  const key = weekNum === 1 ? "scheduleFirstWeek" : "scheduleSecondWeek";
  const events = [];
  const seenIds = new Set(); // уникаємо дублів

  // Основний тиждень — пари без конкретних дат
  const weekSchedule = scheduleData[key] || scheduleData.scheduleFirstWeek || [];

  // Для пар з конкретними датами перевіряємо ОБИДВА тижні
  const allWeeks = [
    ...(scheduleData.scheduleFirstWeek || []),
    ...(scheduleData.scheduleSecondWeek || []),
  ];

  weekSchedule.forEach((dayData, dayIndex) => {
    if (dayIndex >= 6) return;
    const dayDate = addDays(weekMonday, dayIndex);
    const pairs = Array.isArray(dayData) ? dayData : (dayData?.pairs || []);

    pairs.forEach((pair, pairIdx) => {
      const timeRaw  = pair.time || "";
      const startT   = timeRaw.slice(0, 5);
      const pairInfo = TIME_TO_PAIR[startT];
      const endT     = pairInfo?.end || "10:05";
      if (!startT) return;

      const dateStr = format(dayDate, "yyyy-MM-dd");
      const specificDates = pair.dates || [];

      // Пари без конкретних дат — йдуть щотижня (вже в правильному тижні)
      if (specificDates.length === 0) {
        const uid = `${dateStr}-${startT}-${pair.name}`;
        if (seenIds.has(uid)) return;
        seenIds.add(uid);
        events.push(makePairEvent(pair, dayDate, dateStr, startT, endT, pairInfo, pairIdx));
      }
      // Пари з конкретними датами — тільки якщо ця дата є в списку
      else if (specificDates.includes(dateStr)) {
        const uid = `${dateStr}-${startT}-${pair.name}`;
        if (seenIds.has(uid)) return;
        seenIds.add(uid);
        events.push(makePairEvent(pair, dayDate, dateStr, startT, endT, pairInfo, pairIdx));
      }
    });
  });

  // Додатково — шукаємо пари з конкретними датами в ІНШОМУ тижні
  // які могли бути пропущені бо там "не той" тиждень
  const otherKey = weekNum === 1 ? "scheduleSecondWeek" : "scheduleFirstWeek";
  const otherSchedule = scheduleData[otherKey] || [];

  otherSchedule.forEach((dayData, dayIndex) => {
    if (dayIndex >= 6) return;
    const dayDate = addDays(weekMonday, dayIndex);
    const pairs = Array.isArray(dayData) ? dayData : (dayData?.pairs || []);

    pairs.forEach((pair, pairIdx) => {
      const specificDates = pair.dates || [];
      if (specificDates.length === 0) return; // без конкретних дат — вже оброблено

      const timeRaw = pair.time || "";
      const startT  = timeRaw.slice(0, 5);
      if (!startT) return;
      const pairInfo = TIME_TO_PAIR[startT];
      const endT     = pairInfo?.end || "10:05";
      const dateStr  = format(dayDate, "yyyy-MM-dd");

      if (!specificDates.includes(dateStr)) return;

      const uid = `${dateStr}-${startT}-${pair.name}`;
      if (seenIds.has(uid)) return;
      seenIds.add(uid);
      events.push(makePairEvent(pair, dayDate, dateStr, startT, endT, pairInfo, pairIdx));
    });
  });

  return events;
}

function makePairEvent(pair, dayDate, dateStr, startT, endT, pairInfo, pairIdx) {
  const typeKey   = pair.tag || pair.type || "";
  const eventType = LESSON_TYPE_MAP[typeKey] || "kpi_lecture";
  const teacherName = typeof pair.lecturer === "object"
    ? (pair.lecturer?.name || "")
    : (pair.lecturer || pair.teacherName || "");
  const teacherId = typeof pair.lecturer === "object"
    ? (pair.lecturer?.id || null)
    : (pair.teacherId || null);
  const groups = pair.groups || [];
  const pairTitle = typeof pair.name === "object"
    ? (pair.name?.title || pair.name?.uri || "Пара")
    : (pair.name || "Пара");
  const pairRoom = typeof pair.location === "object"
    ? (pair.location?.title || pair.location?.uri || "")
    : (pair.location || pair.room || "");
  return {
    id:         `kpi-${format(dayDate, "yyyyMMdd")}-${startT}-${pairIdx}`,
    type:       eventType,
    title:      pairTitle,
    teacherName,
    teacherId,
    groups,
    room:       pairRoom,
    lessonType: pair.type || typeKey,
    pairNumber: pairInfo?.num || pairIdx + 1,
    start:      new Date(`${dateStr}T${startT}:00`),
    end:        new Date(`${dateStr}T${endT}:00`),
    color:      EVENT_COLORS[eventType],
    url:        null,
  };
}

export function useCalendarData(currentDate, scheduleId) {
  const { user } = useAuth();
  const [rawSchedule, setRawSchedule]     = useState(null);
  const [customEvents, setCustomEvents]   = useState([]);
  const [googleSlots, setGoogleSlots]     = useState([]);
  const [loading, setLoading]             = useState(false);
  const [googleConnected, setGoogleConnected] = useState(false);
  const [googleNeedsReconnect, setGoogleNeedsReconnect] = useState(false);

  const isTeacher = user?.roles?.includes("TEA");

  const checkGoogleStatus = () => {
    if (!user) return;
    getGoogleStatus(user.userId)
      .then((r) => {
        setGoogleConnected(r.data.connected);
        if (r.data.connected) setGoogleNeedsReconnect(false);
      })
      .catch(() => setGoogleConnected(false));
  };

  useEffect(() => {
    checkGoogleStatus();
  }, [user]);

  // Перевіряємо статус коли користувач повертається на вкладку
  // Не частіше ніж раз на 2 хвилини щоб не спамити запитами
  useEffect(() => {
    let lastCheck = 0;
    const handleFocus = () => {
      const now = Date.now();
      if (now - lastCheck < 2 * 60 * 1000) return;
      lastCheck = now;
      checkGoogleStatus();
    };
    window.addEventListener("focus", handleFocus);
    return () => window.removeEventListener("focus", handleFocus);
  }, [user]);

  // Завантаження КПІ розкладу — один раз при зміні scheduleId
  // Кеш в api.js гарантує миттєву відповідь при повторному запиті
  useEffect(() => {
    if (!user || !scheduleId) return;
    setLoading(true);
    const anyWeekStr = format(new Date(), "yyyy-MM-dd'T'00:00:00");
    const req = isTeacher
      ? getTeacherSchedule(scheduleId, anyWeekStr)
      : getGroupSchedule(scheduleId, anyWeekStr);
    req
      .then((res) => setRawSchedule(res.data || {}))
      .catch((e) => console.warn("KPI schedule error:", e))
      .finally(() => setLoading(false));
  }, [scheduleId, user, isTeacher]);

  // Завантаження подій і freebusy паралельно при зміні місяця
  useEffect(() => {
    if (!user) return;
    const monthStart = startOfMonth(currentDate);
    const monthEnd   = endOfMonth(currentDate);
    const evKey = `${user.userId}-${monthStart.toISOString()}`;
    const fbKey = `fb-${user.userId}-${monthStart.toISOString()}`;

    const evHit = shortCacheGet(_eventsCache, evKey);
    if (evHit) setCustomEvents(evHit);

    const fbHit = googleConnected ? shortCacheGet(_freebusyCache, fbKey) : null;
    if (fbHit) setGoogleSlots(fbHit);

    // Запускаємо тільки те що не закешовано
    const promises = [];
    if (!evHit) {
      promises.push(
        getEvents(user.userId, monthStart.toISOString(), monthEnd.toISOString())
          .then(res => {
            const data = Array.isArray(res.data) ? res.data : [];
            shortCacheSet(_eventsCache, evKey, data);
            setCustomEvents(data);
          })
          .catch(() => setCustomEvents([]))
      );
    }
    if (!fbHit && googleConnected) {
      promises.push(
        getFreeBusy(user.userId, monthStart.toISOString(), monthEnd.toISOString())
          .then(res => {
            const slots = res.data?.busy_slots || [];
            shortCacheSet(_freebusyCache, fbKey, slots);
            setGoogleSlots(slots);
            setGoogleNeedsReconnect(false);
          })
          .catch(e => {
            setGoogleSlots([]);
            const status = e.response?.status;
            if (status === 400 || status === 401 || status === 500) setGoogleNeedsReconnect(true);
          })
      );
    }
    // Всі запити паралельно
    if (promises.length > 0) Promise.all(promises);
  }, [currentDate, user, googleConnected]);

  // Парсинг подій — чисто обчислення без запитів
  const events = useCallback(() => {
    if (!rawSchedule) return [];
    const monthStart = startOfMonth(currentDate);
    const monthEnd   = endOfMonth(currentDate);
    const calStart   = startOfWeek(monthStart, { weekStartsOn: 1 });
    const calEnd     = endOfWeek(monthEnd,     { weekStartsOn: 1 });
    const allEvents  = [];

    let cur = calStart;
    while (cur <= calEnd) {
      allEvents.push(...parseKpiSchedule(rawSchedule, cur));
      cur = addDays(cur, 7);
    }

    // Кастомні події з кольором залежно від RSVP статусу
    const EV_COLORS = {
      MEETING:       { ACCEPTED: { bg:"#FFF7ED", border:"#F97316", text:"#C2410C", label:"Збори" },       PENDING: { bg:"#FFFBEB", border:"#FBBF24", text:"#92400E", label:"Збори" } },
      EXAM:          { ACCEPTED: { bg:"#F5F3FF", border:"#8B5CF6", text:"#6D28D9", label:"Іспит" },       PENDING: { bg:"#FFFBEB", border:"#FBBF24", text:"#92400E", label:"Іспит" } },
      ANNOUNCEMENT:  { ACCEPTED: { bg:"#F0F9FF", border:"#0EA5E9", text:"#0369A1", label:"Оголошення" },  PENDING: { bg:"#FFFBEB", border:"#FBBF24", text:"#92400E", label:"Оголошення" } },
      GUEST_LECTURE: { ACCEPTED: { bg:"#F0FDF4", border:"#22C55E", text:"#15803D", label:"Гостьова лекція" }, PENDING: { bg:"#FFFBEB", border:"#FBBF24", text:"#92400E", label:"Гостьова лекція" } },
      MASTERCLASS:   { ACCEPTED: { bg:"#FFF1F2", border:"#FB7185", text:"#BE123C", label:"Майстерклас" }, PENDING: { bg:"#FFFBEB", border:"#FBBF24", text:"#92400E", label:"Майстерклас" } },
      SEMINAR:       { ACCEPTED: { bg:"#ECFDF5", border:"#10B981", text:"#065F46", label:"Семінар" },     PENDING: { bg:"#FFFBEB", border:"#FBBF24", text:"#92400E", label:"Семінар" } },
      PERSONAL:      { ACCEPTED: { bg:"#F0FDF4", border:"#22C55E", text:"#15803D", label:"Особиста" },    PENDING: { bg:"#FFFBEB", border:"#FBBF24", text:"#92400E", label:"Особиста" } },
    };
    customEvents.forEach((ev) => {
      const rsvp   = ev.rsvp_status || "ACCEPTED";
      const isConsultation = (ev.description || "").startsWith("[CONSULTATION]");
      const colors = EV_COLORS[ev.event_type] || EV_COLORS.PERSONAL;
      const color  = isConsultation
        ? { bg: "#F0FDF4", border: "#22C55E", text: "#15803D", label: "Консультація" }
        : colors[rsvp === "PENDING" ? "PENDING" : "ACCEPTED"];
      allEvents.push({
        id:         `event-${ev.event_id}`,
        type:       isConsultation ? "consultation-event" : "custom",
        eventType:  ev.event_type,
        title:      (ev.description || "").startsWith("[CONSULTATION]") ? ev.title : ev.title,
        description:ev.description,
        start:      new Date(ev.start_time),
        end:        ev.end_time ? new Date(ev.end_time) : new Date(new Date(ev.start_time).getTime() + 60*60*1000),
        location:   ev.location,
        format:     ev.format,
        color,
        rsvpStatus: rsvp,
        createdBy:  ev.created_by,
        eventId:    ev.event_id,
        rawEvent:   ev,
      });
    });

    googleSlots.forEach((slot) => {
      allEvents.push({
        id:    `google-${slot.start}`,
        type:  "google",
        title: "Зайнято (Google)",
        start: new Date(slot.start),
        end:   new Date(slot.end),
        color: EVENT_COLORS.google,
      });
    });

    return allEvents;
  }, [rawSchedule, currentDate, googleSlots, customEvents]);

  const allEvents = events();

  const refetch = useCallback(() => {
    if (!user || !scheduleId) return;
    setLoading(true);
    const anyWeekStr = format(new Date(), "yyyy-MM-dd'T'00:00:00");
    const req = isTeacher
      ? getTeacherSchedule(scheduleId, anyWeekStr)
      : getGroupSchedule(scheduleId, anyWeekStr);
    req
      .then((res) => setRawSchedule(res.data || {}))
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [scheduleId, user, isTeacher]);

  const getEventsForDay = useCallback((date) => {
    const dayStr = format(date, "yyyy-MM-dd");
    return allEvents
      .filter((e) => format(e.start, "yyyy-MM-dd") === dayStr)
      .sort((a, b) => a.start - b.start);
  }, [allEvents]);

  const refetchEvents = () => {
    if (!user) return;
    const monthStart = startOfMonth(currentDate);
    const monthEnd   = endOfMonth(currentDate);
    // Примусово скидаємо кеш і перезавантажуємо
    const evKey = `${user.userId}-${monthStart.toISOString()}`;
    _eventsCache.delete(evKey);
    getEvents(user.userId, monthStart.toISOString(), monthEnd.toISOString())
      .then(res => {
        const data = Array.isArray(res.data) ? res.data : [];
        shortCacheSet(_eventsCache, evKey, data);
        setCustomEvents(data);
      })
      .catch(() => {});
  };

  return { events: allEvents, loading, googleConnected, googleNeedsReconnect, getEventsForDay, refetch, refetchEvents, rawSchedule };
}
