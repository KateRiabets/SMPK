import axios from "axios";

// ── In-memory cache ───────────────────────────────────
const _cache = new Map();
const CACHE_TTL = 6 * 60 * 60 * 1000; // 6 годин

function cacheGet(key) {
  const entry = _cache.get(key);
  if (!entry) return null;
  if (Date.now() - entry.ts > CACHE_TTL) { _cache.delete(key); return null; }
  return entry.data;
}
function cacheSet(key, data) {
  _cache.set(key, { data, ts: Date.now() });
}

async function cachedGet(url, params = {}) {
  const key = url + JSON.stringify(params);
  const hit = cacheGet(key);
  if (hit) return { data: hit };
  const res = await axios.get(url, { params });
  cacheSet(key, res.data);
  return res;
}


// Єдина точка входу — агрегатор
const AGG = "http://localhost:8003";

// ── Auth ──────────────────────────────────────────────
export const login = (email, password) =>
  axios.post(`${AGG}/auth/login`, { email, password });

export const register = (data) =>
  axios.post(`${AGG}/auth/register`, data);

// ── Me / Profile ──────────────────────────────────────
export const getStudentProfile = (userId) =>
  axios.get(`${AGG}/me/profile`, { params: { user_id: userId } });

export const getMyCalendar = (userId, weekStart, groupId, kpiId) =>
  axios.get(`${AGG}/me/calendar`, {
    params: { user_id: userId, week_start: weekStart, group_id: groupId, kpi_id: kpiId },
  });

// ── Teachers ──────────────────────────────────────────
export const getKpiTeachers = (q) =>
  q ? axios.get(`${AGG}/teachers`, { params: { q } }) : cachedGet(`${AGG}/kpi/teachers`);

// Пошук з рядком запиту (для TeacherSearch)
export const searchTeachers = (q) =>
  axios.get(`${AGG}/teachers`, { params: { q } });

export const getTeacherSlots = (kpiLecturerId) =>
  axios.get(`${AGG}/teachers/${kpiLecturerId}/slots`);

export const updateRequestStatus = (requestId, status, userId) =>
  axios.patch(`${AGG}/consultations/requests/${requestId}/status`, { status }, { params: { user_id: userId } });

export const getTeacherConsultationRequests = (teacherUserId) =>
  axios.get(`${AGG}/consultations/requests/teacher/${teacherUserId}`);

export const getTeacherRequests = (teacherUserId) =>
  axios.get(`${AGG}/consultations/requests`, { params: { teacher_id: teacherUserId } });

export const linkKpiLecturer = (userId, kpiLecturerId) =>
  axios.post(`${AGG}/teachers/link-kpi`, {
    user_id: userId, kpi_lecturer_id: kpiLecturerId,
  });

// ── Consultations ─────────────────────────────────────
export const getSlots = (teacherUserId) =>
  axios.get(`${AGG}/consultations/slots`, { params: { teacher_id: teacherUserId } });

export const createSlot = (data) =>
  axios.post(`${AGG}/consultations/slots/create`, data);

export const deleteSlot = (slotId) =>
  axios.delete(`${AGG}/consultations/slots/${slotId}`);

export const createRequest = (data) =>
  axios.post(`${AGG}/consultations/request`, data);

export const reviewRequest = (data) =>
  axios.post(`${AGG}/consultations/review`, data);

export const cancelRequest = (requestId, studentUserId) =>
  axios.post(`${AGG}/consultations/cancel/request`, null, {
    params: { request_id: requestId, student_user_id: studentUserId },
  });

// ── KPI Schedule ──────────────────────────────────────
export const getKpiGroups = () =>
  cachedGet(`${AGG}/kpi/groups`);

export const searchKpiGroups = (q) =>
  axios.get(`${AGG}/kpi/groups/search`, { params: { q } });

// Розклад КПІ — кешуємо ТІЛЬКИ по ID, week_start ігноруємо в ключі
// API повертає повний розклад (обидва тижні) незалежно від week_start
const _scheduleCache = new Map();

async function getScheduleCached(url, weekStart) {
  const hit = _scheduleCache.get(url);
  if (hit) return { data: hit };
  const res = await axios.get(url, { params: { week_start: weekStart } });
  _scheduleCache.set(url, res.data);
  return res;
}

export const getGroupSchedule = (groupId, weekStart) =>
  getScheduleCached(`${AGG}/kpi/schedule/group/${groupId}`, weekStart);

export const getTeacherSchedule = (kpiId, weekStart) =>
  getScheduleCached(`${AGG}/kpi/schedule/teacher/${kpiId}`, weekStart);

// ── Google Calendar ───────────────────────────────────
export const getGoogleStatus = () =>
  axios.get(`${AGG}/google/status`);

export const getGoogleConnectUrl = (userId) =>
  axios.get(`${AGG}/google/connect`, { params: { user_id: userId } });

export const getFreeBusy = (userId, timeMin, timeMax) =>
  axios.get(`${AGG}/google/freebusy`, {
    params: { user_id: userId, time_min: timeMin, time_max: timeMax },
  });

export const getGoogleCalendars = (userId) =>
  axios.get(`${AGG}/google/calendars`, { params: { user_id: userId } });

export const getTeacherByKpi = (kpiId) =>
  axios.get(`${AGG}/teachers/by-kpi/${kpiId}`);

// ── Events ───────────────────────────────────────────────────────────────────

export const recommendEventTime = (data) =>
  axios.post(`${AGG}/events/recommend-time`, data);

export const getMyEvents = () =>
  axios.get(`${AGG}/events/my`);

export const getEvents = (userId, dateFrom, dateTo) =>
  axios.get(`${AGG}/events`, { params: { date_from: dateFrom, date_to: dateTo } });

export const createEvent = (data) =>
  axios.post(`${AGG}/events`, data);

export const updateEvent = (eventId, userId, data) =>
  axios.patch(`${AGG}/events/${eventId}`, data, { params: { user_id: userId } });

export const deleteEvent = (eventId, userId) =>
  axios.delete(`${AGG}/events/${eventId}`, { params: { user_id: userId } });

export const rsvpEvent = (eventId, userId, status) =>
  axios.post(`${AGG}/events/${eventId}/rsvp`, { user_id: userId, status });

export const getEventParticipants = (eventId) =>
  axios.get(`${AGG}/events/${eventId}/participants`);

export const getPendingInvitations = (userId) =>
  axios.get(`${AGG}/invitations/pending`, { params: { user_id: userId } });

// ── Кеш teacher KPI ID → user_id (in-memory, не протухає)
const _teacherKpiCache = new Map();
export const getTeacherByKpiCached = async (kpiId) => {
  if (_teacherKpiCache.has(kpiId)) return { data: _teacherKpiCache.get(kpiId) };
  const res = await axios.get(`${AGG}/teachers/by-kpi/${kpiId}`);
  if (res.data?.user_id) _teacherKpiCache.set(kpiId, res.data);
  return res;
};

// ── Кеш subject links resolve (5 хвилин)
const _resolveCache = new Map();
const RESOLVE_TTL = 5 * 60 * 1000;
export const resolveSubjectLinkCached = async (teacherId, subject, groupName, lessonType) => {
  const key = `${teacherId}|${subject}|${groupName}|${lessonType}`;
  const hit = _resolveCache.get(key);
  if (hit && Date.now() - hit.ts < RESOLVE_TTL) return { data: hit.data };
  const res = await axios.get(`${AGG}/teachers/${teacherId}/subject-links/resolve`,
    { params: { subject, group_name: groupName || "", lesson_type: lessonType || "" } });
  _resolveCache.set(key, { data: res.data, ts: Date.now() });
  return { data: res.data };
};

// ── Нотифікації ──────────────────────────────────────────────────────────────
export const getNotificationCount = () =>
  axios.get(`${AGG}/notifications/count`);
export const getUnreadNotifications = () =>
  axios.get(`${AGG}/notifications/unread`);
export const markNotificationsRead = (notificationId) =>
  axios.patch(`${AGG}/notifications/read`,
    {}, { params: notificationId ? { notification_id: notificationId } : {} });

// ── Теги ─────────────────────────────────────────────────────────────────────
export const getAllTags          = () => axios.get(`${AGG}/tags`);
export const createTag          = (data) => axios.post(`${AGG}/tags`, data);
export const deleteTag          = (tagId) => axios.delete(`${AGG}/tags/${tagId}`);
export const getTeacherTags     = (userId) => axios.get(`${AGG}/teachers/${userId}/tags`);
export const assignTags         = (userId, tagIds) => axios.put(`${AGG}/teachers/${userId}/tags`, { tag_ids: tagIds });
export const searchByTag        = (tagId) => axios.get(`${AGG}/tags/${tagId}/teachers`);

// ── Посилання на предмети ────────────────────────────────────────────────────
export const getSubjectLinks    = (teacherId) =>
  axios.get(`${AGG}/teachers/${teacherId}/subject-links`);
export const upsertSubjectLink  = (teacherId, data) =>
  axios.put(`${AGG}/teachers/${teacherId}/subject-links`, data);
export const deleteSubjectLink  = (teacherId, linkId) =>
  axios.delete(`${AGG}/teachers/${teacherId}/subject-links/${linkId}`);
export const resolveSubjectLink = (teacherId, subject, groupName, lessonType) =>
  axios.get(`${AGG}/teachers/${teacherId}/subject-links/resolve`,
    { params: { subject, group_name: groupName || "", lesson_type: lessonType || "" } });

// ── Prefetch розкладу ────────────────────────────────────────────────────────
// Викликається після логіну щоб прогріти кеш заздалегідь
export async function prefetchSchedule(scheduleId, isTeacher) {
  if (!scheduleId) return;
  const weeks = [];
  const now = new Date();
  // Поточний тиждень + наступні 3 тижні
  for (let i = 0; i < 4; i++) {
    const d = new Date(now);
    d.setDate(d.getDate() - d.getDay() + 1 + i * 7); // Понеділок
    d.setHours(0, 0, 0, 0);
    weeks.push(d.toISOString());
  }
  const url = isTeacher
    ? (w) => `${AGG}/kpi/schedule/teacher/${scheduleId}`
    : (w) => `${AGG}/kpi/schedule/group/${scheduleId}`;

  // Завантажуємо паралельно у фоні
  await Promise.allSettled(
    weeks.map(w => getScheduleCached(url(w), w))
  );
}

// ── Сумісність ────────────────────────────────────────
export const getTeacherSlotsByUserId = getSlots;
