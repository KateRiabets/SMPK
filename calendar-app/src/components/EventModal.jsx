import { useState, useEffect, useRef, useCallback } from "react";
import { format } from "date-fns";
import { uk } from "date-fns/locale";
import {
  createEvent, updateEvent, deleteEvent,
  rsvpEvent, getEventParticipants, recommendEventTime,
} from "../services/api";
import "./EventModal.css";

const AGG = "http://localhost:8003";

// Пошук користувачів через /users/search — доступний всім авторизованим
async function searchUsers(q, userId) {
  if (!q || q.length < 2) return [];
  try {
    const url = new URL(`${AGG}/users/search`);
    url.searchParams.set("q", q);
    url.searchParams.set("user_id", userId);
    const r = await fetch(url);
    if (!r.ok) return [];
    return await r.json();
  } catch { return []; }
}

const EVENT_TYPES = [
  { value: "MEETING",       label: "📋 Збори/Нарада" },
  { value: "EXAM",          label: "📝 Іспит/Залік" },
  { value: "ANNOUNCEMENT",  label: "📢 Оголошення" },
  { value: "GUEST_LECTURE", label: "🎓 Гостьова лекція" },
  { value: "MASTERCLASS",   label: "🎨 Майстерклас" },
  { value: "SEMINAR",       label: "💬 Семінар" },
  { value: "PERSONAL",      label: "🔖 Особиста" },
];

export const EV_COLORS = {
  MEETING:       { ACCEPTED: { bg:"#FFF7ED", border:"#F97316", text:"#C2410C", label:"Збори" },           PENDING: { bg:"#FFFBEB", border:"#FBBF24", text:"#92400E", label:"Збори" } },
  EXAM:          { ACCEPTED: { bg:"#F5F3FF", border:"#8B5CF6", text:"#6D28D9", label:"Іспит" },           PENDING: { bg:"#FFFBEB", border:"#FBBF24", text:"#92400E", label:"Іспит" } },
  ANNOUNCEMENT:  { ACCEPTED: { bg:"#F0F9FF", border:"#0EA5E9", text:"#0369A1", label:"Оголошення" },      PENDING: { bg:"#FFFBEB", border:"#FBBF24", text:"#92400E", label:"Оголошення" } },
  GUEST_LECTURE: { ACCEPTED: { bg:"#F0FDF4", border:"#22C55E", text:"#15803D", label:"Гостьова лекція" }, PENDING: { bg:"#FFFBEB", border:"#FBBF24", text:"#92400E", label:"Гостьова лекція" } },
  MASTERCLASS:   { ACCEPTED: { bg:"#FFF1F2", border:"#FB7185", text:"#BE123C", label:"Майстерклас" },     PENDING: { bg:"#FFFBEB", border:"#FBBF24", text:"#92400E", label:"Майстерклас" } },
  SEMINAR:       { ACCEPTED: { bg:"#ECFDF5", border:"#10B981", text:"#065F46", label:"Семінар" },         PENDING: { bg:"#FFFBEB", border:"#FBBF24", text:"#92400E", label:"Семінар" } },
  PERSONAL:      { ACCEPTED: { bg:"#F0FDF4", border:"#22C55E", text:"#15803D", label:"Особиста" },        PENDING: { bg:"#FFFBEB", border:"#FBBF24", text:"#92400E", label:"Особиста" } },
};

export function getEventColor(type, rsvp) {
  const c = EV_COLORS[type] || EV_COLORS.PERSONAL;
  return c[rsvp === "PENDING" ? "PENDING" : "ACCEPTED"];
}

// ── Компонент пошуку з тегами ──────────────────────────────────────────────
// ── InvitePanel — розширений пошук учасників ─────────────────────────────────
function InvitePanel({
  invTeachers, setInvTeachers,
  invStudents, setInvStudents,
  invGroups,   setInvGroups,
  userId, showStudents,
}) {
  const AGG_URL = "http://localhost:8003";
  const [tab, setTab]           = useState("teacher"); // teacher | student | tag
  const [query, setQuery]       = useState("");
  const [results, setResults]   = useState([]);
  const [loading, setLoading]   = useState(false);
  const [selected, setSelected] = useState(new Map()); // id -> object вибраних (зберігається між вкладками)
  const [tags, setTags]         = useState([]);
  const [tagResults, setTagResults] = useState([]);

  // Завантажуємо теги один раз
  useEffect(() => {
    fetch(`${AGG_URL}/tags`, { credentials: "include" })
      .then(r => r.json()).then(d => setTags(Array.isArray(d) ? d : [])).catch(() => {});
  }, [userId]);

  // Пошук при зміні query
  useEffect(() => {
    if (!query.trim()) { setResults([]); return; }
    setLoading(true);
    const t = setTimeout(async () => {
      try {
        const url = new URL(`${AGG_URL}/users/search`);
        url.searchParams.set("q", query);
        url.searchParams.set("user_id", userId);
        const r = await fetch(url, { credentials: "include" });
        if (!r.ok) { console.error("[InvitePanel] search error:", r.status); setLoading(false); return; }
        const all = await r.json();

        if (tab === "teacher") {
          // Пошук серед викладачів по імені АБО кафедрі
          const q = query.toLowerCase();
          setResults(all.filter(u =>
            u.roles?.includes("TEA") && (
              u.full_name?.toLowerCase().includes(q) ||
              u.department?.toLowerCase().includes(q) ||
              u.email?.toLowerCase().includes(q)
            )
          ));
        } else if (tab === "student") {
          const q = query.toLowerCase();
          const students = all.filter(u =>
            u.roles?.includes("STU") && (
              u.full_name?.toLowerCase().includes(q) ||
              u.group_name?.toLowerCase().includes(q) ||
              u.email?.toLowerCase().includes(q)
            )
          );
          setResults(students);
        } else if (tab === "group") {
          const q = query.toLowerCase();
          const groups = [...new Set(all.filter(u => u.group_name).map(u => u.group_name))]
            .filter(g => g.toLowerCase().includes(q))
            .map(g => ({ _type: "group", name: g, user_id: `group_${g}` }));
          setResults(groups);
        }
      } catch(e) { console.error("[InvitePanel] search exception:", e); }
      setLoading(false);
    }, 250);
    return () => clearTimeout(t);
  }, [query, tab, userId]);

  // При виборі тегу — завантажуємо викладачів з цим тегом
  const loadByTag = async (tagId) => {
    setLoading(true);
    try {
      const r = await fetch(`${AGG_URL}/tags/${tagId}/teachers`, { credentials: "include" });
      const teachers = await r.json();
      setTagResults(Array.isArray(teachers) ? teachers : []);
    } catch {}
    setLoading(false);
  };

  const toggleSelect = (id, obj) => {
    setSelected(prev => {
      const next = new Map(prev);
      next.has(id) ? next.delete(id) : next.set(id, obj);
      return next;
    });
  };

  const selectAll = () => {
    const list = tab === "tag" ? tagResults : results;
    setSelected(prev => {
      const next = new Map(prev);
      list.forEach(r => next.set(r.user_id || r.name, r));
      return next;
    });
  };

  const addSelected = () => {
    selected.forEach((r, id) => {
      if (r._type === "group") {
        if (!invGroups.includes(r.name)) setInvGroups(prev => [...prev, r.name]);
      } else if (r.roles?.includes("TEA") || tab === "tag") {
        if (!invTeachers.find(t => t.user_id === r.user_id))
          setInvTeachers(prev => [...prev, { user_id: r.user_id, full_name: r.full_name, kpi_lecturer_id: r.kpi_lecturer_id || null }]);
      } else {
        if (!invStudents.find(s => s.user_id === r.user_id))
          setInvStudents(prev => [...prev, { user_id: r.user_id, full_name: r.full_name }]);
      }
    });
    setSelected(new Map());
  };

  const removeTeacher = (i) => setInvTeachers(prev => prev.filter((_,idx)=>idx!==i));
  const removeStudent = (i) => setInvStudents(prev => prev.filter((_,idx)=>idx!==i));
  const removeGroup   = (i) => setInvGroups(prev => prev.filter((_,idx)=>idx!==i));

  const currentList = tab === "tag" ? tagResults : results;
  const totalInvited = invTeachers.length + invStudents.length + invGroups.length;

  return (
    <div className="ip-wrap">
      {/* Вкладки */}
      <div className="ip-tabs">
        {[
          { id: "teacher", label: "👨‍🏫 Викладачі" },
          { id: "student", label: "👨‍🎓 Студенти" },
          { id: "group",   label: "📚 Групи" },
          { id: "tag",     label: "🏷️ За тегом" },
        ].map(t => (
          <button key={t.id}
            className={`ip-tab ${tab === t.id ? "active" : ""}`}
            onClick={() => { setTab(t.id); setQuery(""); setResults([]); setTagResults([]); }}>
            {t.label}
          </button>
        ))}
      </div>

      {/* Пошук або вибір тегу */}
      {tab === "tag" ? (
        <div className="ip-tag-grid">
          {tags.length === 0 && <div className="ip-empty">Тегів ще немає</div>}
          {tags.map(t => (
            <button key={t.id} className="ip-tag-btn"
              style={{borderColor: t.color, color: t.color, background: t.color+"11"}}
              onClick={() => loadByTag(t.id)}>
              <span style={{width:8,height:8,borderRadius:"50%",background:t.color,display:"inline-block"}}/>
              {t.name}
            </button>
          ))}
        </div>
      ) : (
        <div className="ip-search-row">
          <input className="ip-search"
            placeholder={
              tab === "teacher" ? "Пошук за ім'ям або кафедрою..." :
              tab === "student" ? "Пошук за ім'ям або назвою групи..." :
              "Назва групи (напр. ТВ-51)..."
            }
            value={query}
            onChange={e => setQuery(e.target.value)}
          />
          {loading && <span className="ip-spinner">⋯</span>}
        </div>
      )}

      {/* Результати */}
      {currentList.length > 0 && (
        <div className="ip-results">
          <div className="ip-results-header">
            <span className="ip-results-count">{currentList.length} знайдено</span>
            <div style={{display:"flex",gap:8}}>
              <button className="ip-btn-all" onClick={selectAll}>
                Вибрати всіх
              </button>
              {selected.size > 0 && (
                <button className="ip-btn-add" onClick={addSelected}>
                  + Додати {selected.size}
                </button>
              )}
            </div>
          </div>
          <div className="ip-list">
            {currentList.map(r => {
              const id = r.user_id || r.name;
              const on = selected.has(id);
              return (
                <div key={id}
                  className={`ip-row ${on ? "selected" : ""}`}
                  onClick={() => toggleSelect(id, r)}>
                  <div className={`ip-checkbox ${on ? "on" : ""}`}>
                    {on && <span>✓</span>}
                  </div>
                  <div className="ip-row-info">
                    <span className="ip-row-name">
                      {r._type === "group" ? `📚 ${r.name}` : r.full_name}
                    </span>
                    {r.department && <span className="ip-row-sub">{r.department}</span>}
                    {r.group_name && <span className="ip-row-sub">📚 {r.group_name}</span>}
                    {r.email && !r.department && !r.group_name && (
                      <span className="ip-row-sub">{r.email}</span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Кнопка скидання вибору в результатах */}
      {selected.size > 0 && (
        <div style={{display:"flex",alignItems:"center",gap:8,padding:"4px 0"}}>
          <span style={{fontSize:12,color:"#6366F1",fontWeight:700}}>
            Вибрано: {selected.size}
          </span>
          <button style={{fontSize:11,color:"#9CA3AF",background:"none",border:"none",
            cursor:"pointer",textDecoration:"underline"}}
            onClick={() => setSelected(new Map())}>
            скинути вибір
          </button>
        </div>
      )}

      {/* Вибрані учасники */}
      {totalInvited > 0 && (
        <div className="ip-invited">
          <div className="ip-invited-title">Запрошені ({totalInvited})</div>
          <div className="ip-invited-list">
            {invTeachers.map((t, i) => (
              <span key={t.user_id} className="ip-chip ip-chip-tea">
                👨‍🏫 {t.full_name}
                <button onClick={() => removeTeacher(i)}>✕</button>
              </span>
            ))}
            {invStudents.map((s, i) => (
              <span key={s.user_id} className="ip-chip ip-chip-stu">
                👨‍🎓 {s.full_name}
                <button onClick={() => removeStudent(i)}>✕</button>
              </span>
            ))}
            {invGroups.map((g, i) => (
              <span key={g} className="ip-chip ip-chip-grp">
                📚 {g}
                <button onClick={() => removeGroup(i)}>✕</button>
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

// Пошук груп
async function searchGroups(q, userId) {
  if (!q || q.length < 1) return [];
  try {
    const url = new URL(`${AGG}/users/search`);
    url.searchParams.set("q", q);
    url.searchParams.set("user_id", userId);
    const r = await fetch(url);
    if (!r.ok) return [];
    const users = await r.json();
    const groups = [...new Set(
      users.filter(u => u.group_name).map(u => u.group_name)
    )].filter(g => g.toLowerCase().includes(q.toLowerCase()));
    return groups.slice(0, 8);
  } catch { return []; }
}

// ── Головний компонент ─────────────────────────────────────────────────────
export default function EventModal({ user, date, event, onClose, onSaved }) {
  const isAuthor = event && event.created_by === user.userId;
  const isPending = event?.rsvp_status === "PENDING";

  const [form, setForm] = useState({
    title:       event?.title       || "",
    description: event?.description || "",
    event_type:  event?.event_type  || "MEETING",
    format:      event?.format      || "offline",
    start_time:  event?.start_time  ? event.start_time.slice(0,16)
                 : date ? `${format(date,"yyyy-MM-dd")}T09:00` : "",
    end_time:    event?.end_time    ? event.end_time.slice(0,16)
                 : date ? `${format(date,"yyyy-MM-dd")}T10:00` : "",
    location:    event?.location    || "",
  });

  // Запрошені
  const [invStudents,   setInvStudents]   = useState([]); // [{user_id, full_name}]
  const [invTeachers,   setInvTeachers]   = useState([]); // [{user_id, full_name}]
  const [invGroups,     setInvGroups]     = useState([]); // ["ТВ-41", ...]
  const [participants, setParticipants]   = useState([]);
  const [timeMode, setTimeMode]               = useState("manual"); // manual | recommend
  const [recDateFrom, setRecDateFrom]         = useState(form.start_time?.slice(0,10) || "");
  const [recDateTo,   setRecDateTo]           = useState("");
  const [recDuration, setRecDuration]         = useState(60);
  const [recommendations, setRecommendations] = useState(null); // {top_slots, all_slots}
  const [loadingRec, setLoadingRec]           = useState(false);
  const [groupWarnings, setGroupWarnings]     = useState({}); // {group: [subjects]}
  const [showAllRec, setShowAllRec]           = useState(false);
  const [saving,   setSaving]   = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [error,    setError]    = useState("");

  useEffect(() => {
    if (isAuthor && event?.event_id) {
      getEventParticipants(event.event_id)
        .then(async r => {
          const list = Array.isArray(r.data) ? r.data : [];
          // Підвантажуємо імена через batch-names
          try {
            const ids = list.map(p => p.user_id);
            const namesRes = await fetch(`${AGG}/users/batch-names`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify(ids),
              credentials: "include",
            });
            if (namesRes.ok) {
              const nameMap = await namesRes.json();
              setParticipants(list.map(p => ({ ...p, full_name: nameMap[p.user_id] || p.user_id })));
            } else {
              setParticipants(list);
            }
          } catch {
            setParticipants(list);
          }
        })
        .catch(() => {});
    }
  }, [isAuthor, event?.event_id]);

  const color = getEventColor(form.event_type, "ACCEPTED");
  const set   = (k, v) => setForm(f => ({...f, [k]: v}));

  // Пошукові функції
  const searchStudents = useCallback(async (q) => {
    const res = await searchUsers(q, user.userId);
    return res.filter(u =>
      u.roles?.includes("STU") &&
      !invStudents.find(s => s.user_id === u.user_id)
    );
  }, [user.userId, invStudents]);

  const searchGroupsFn = useCallback(async (q) => {
    const res = await searchGroups(q, user.userId);
    return res.filter(g => !invGroups.includes(g));
  }, [user.userId, invGroups]);

  const searchTeachers = useCallback(async (q) => {
    const res = await searchUsers(q, user.userId);
    return res.filter(u =>
      u.roles?.includes("TEA") &&
      u.user_id !== user.userId &&           // не можна запросити себе
      !invTeachers.find(t => t.user_id === u.user_id)
    );
  }, [user.userId, invTeachers]);

  // Рекомендація часу
  const handleRecommend = async () => {
    if (!form.start_time) { setError("Вкажіть дату для пошуку часу"); return; }
    setLoadingRec(true); setRecommendations(null); setError("");
    try {
      const date = form.start_time.slice(0, 10);
      const allInvitees = [...invStudents.map(s=>s.user_id), ...invTeachers.map(t=>t.user_id)];
      const invKpiIds = invTeachers.map(t => t.kpi_lecturer_id).filter(Boolean);
      const r = await recommendEventTime({
        date,
        duration: form.end_time && form.start_time
          ? Math.round((new Date(form.end_time) - new Date(form.start_time)) / 60000) || 60
          : 60,
        organizer_id:     user.userId,
        organizer_kpi_id: user.kpiLecturerId || null,
        invitee_ids:      allInvitees,
        invitee_kpi_ids:  invKpiIds,
        groups:           invGroups,
      });
      setRecommendations(r.data);
      setShowAllRec(false);
    } catch(e) { setError("Не вдалося отримати рекомендації"); }
    finally { setLoadingRec(false); }
  };

  // Застосувати рекомендований слот
  const applySlot = (slot) => {
    const date = slot.date || form.start_time?.slice(0,10) || recDateFrom;
    const dur  = recommendations?.duration || recDuration;
    const startDt = new Date(`${date}T${slot.start}:00`);
    const endDt   = new Date(startDt.getTime() + dur * 60000);
    set("start_time", `${date}T${slot.start}`);
    set("end_time",   `${date}T${String(endDt.getHours()).padStart(2,"0")}:${String(endDt.getMinutes()).padStart(2,"0")}`);
    setTimeMode("manual");
    setRecommendations(null);
    // Перевірка конфліктів груп
    if (slot.group_conflicts && Object.keys(slot.group_conflicts).length > 0) {
      setGroupWarnings(slot.group_conflicts);
    } else {
      setGroupWarnings({});
    }
  };

  // Перевірка конфліктів при зміні часу вручну
  const checkGroupConflicts = (startTime) => {
    // Очищаємо старі попередження при ручній зміні
    setGroupWarnings({});
    setRecommendations(null);
  };

  // Перевірка накладок перед збереженням
  const checkAndConfirmConflicts = async () => {
    if (!form.start_time || !form.end_time) return true;
    const allInvitees = [...invStudents.map(s=>s.user_id), ...invTeachers.map(t=>t.user_id)];
    const invKpiIds   = invTeachers.map(t => t.kpi_lecturer_id).filter(Boolean);
    if (allInvitees.length === 0 && invKpiIds.length === 0 && invGroups.length === 0) return true;

    try {
      const date = form.start_time.slice(0, 10);
      const dur  = Math.round((new Date(form.end_time) - new Date(form.start_time)) / 60000);
      const r = await recommendEventTime({
        date,
        duration:         dur > 0 ? dur : 60,
        organizer_id:     user.userId,
        organizer_kpi_id: user.kpiLecturerId || null,
        invitee_ids:      allInvitees,
        invitee_kpi_ids:  invKpiIds,
        groups:           invGroups,
      });

      const startT = form.start_time.slice(11, 16); // "HH:MM"
      const endT   = form.end_time.slice(11, 16);

      // Знаходимо слот що збігається з вибраним часом
      const allSlots = r.data?.all_slots || [];
      const match = allSlots.find(s => s.start === startT || s.date === date && s.start === startT);

      const conflicts = match?.conflicts_users || 0;
      const groupConf = match?.group_conflicts || {};

      const warnings = [];
      if (conflicts > 0) {
        warnings.push(`У ${conflicts} із ${match?.total_invitees || "?"} запрошених є накладки в цей час.`);
      }
      Object.entries(groupConf).forEach(([g, subjects]) => {
        warnings.push(`Група ${g}: пара "${subjects.join(", ")}"`);
      });

      if (warnings.length > 0) {
        return window.confirm(
          "\u26a0\ufe0f Можливі накладки:\n\n" +
          warnings.join("\n") +
          "\n\nВсе одно запланувати?"
        );
      }
    } catch { /* якщо не вдалось перевірити — не блокуємо */ }
    return true;
  };

  const handleSave = async () => {
    if (!form.title.trim()) { setError("Введіть назву"); return; }
    if (!form.start_time)   { setError("Вкажіть час початку"); return; }
    // Перевірка накладок у запрошених
    const confirmed = await checkAndConfirmConflicts();
    if (!confirmed) return;
    setSaving(true); setError("");
    try {
      const payload = {
        ...form,
        start_time: new Date(form.start_time).toISOString(),
        end_time:   form.end_time ? new Date(form.end_time).toISOString() : null,
        created_by: user.userId,
        invite: {
          user_ids:    [...invStudents.map(s=>s.user_id), ...invTeachers.map(t=>t.user_id)],
          groups:      invGroups,
          departments: [],
        },
      };
      if (event?.event_id) {
        await updateEvent(event.event_id, user.userId, payload);
      } else {
        await createEvent(payload);
      }
      onSaved?.();
      onClose();
    } catch(e) { setError(e.response?.data?.detail || e.message); }
    finally { setSaving(false); }
  };

  const handleDelete = async () => {
    if (!window.confirm("Видалити подію?")) return;
    setDeleting(true);
    try { await deleteEvent(event.event_id, user.userId); onSaved?.(); onClose(); }
    catch(e) { setError(e.response?.data?.detail || "Помилка"); }
    finally { setDeleting(false); }
  };

  const handleRsvp = async (status) => {
    setSaving(true);
    try { await rsvpEvent(event.event_id, user.userId, status); onSaved?.(); onClose(); }
    catch(e) { setError(e.response?.data?.detail || "Помилка"); }
    finally { setSaving(false); }
  };

  // ── RSVP view ──
  if (isPending && !isAuthor) {
    return (
      <div className="em-overlay">
        <div className="em-modal" onClick={e => e.stopPropagation()}>
          <div className="em-color-bar" style={{background:"#FBBF24"}} />
          <div className="em-header">
            <h3 className="em-title">Запрошення на подію</h3>
            <button className="em-close" onClick={onClose}>✕</button>
          </div>
          <div className="em-body">
            <div className="em-view-type">{EVENT_TYPES.find(t=>t.value===event.event_type)?.label}</div>
            <div className="em-view-title">{event.title}</div>
            {event.description && <div className="em-view-desc">{event.description}</div>}
            <div className="em-view-meta">
              <div>🕐 {format(new Date(event.start_time),"d MMMM, EEEE · HH:mm",{locale:uk})}
                {event.end_time && ` — ${format(new Date(event.end_time),"HH:mm")}`}</div>
              {event.location && <div>
                {event.format==="online"
                  ? <><span>🔗 </span><a href={event.location} target="_blank" rel="noopener noreferrer" className="em-link">{event.location}</a></>
                  : <>📍 {event.location}</>}
              </div>}
            </div>
            <div className="em-rsvp-prompt">Підтвердіть вашу участь:</div>
            {error && <div className="em-error">{error}</div>}
          </div>
          <div className="em-footer">
            <button className="em-btn-decline" onClick={() => handleRsvp("DECLINED")} disabled={saving}>✕ Відхилити</button>
            <button className="em-btn-accept"  onClick={() => handleRsvp("ACCEPTED")} disabled={saving}>✓ Підтвердити</button>
          </div>
        </div>
      </div>
    );
  }

  // ── Accepted view (не автор) ──
  if (event && !isAuthor && !isPending) {
    return (
      <div className="em-overlay">
        <div className="em-modal" onClick={e => e.stopPropagation()}>
          <div className="em-color-bar" style={{background: color.border}} />
          <div className="em-header">
            <h3 className="em-title">{event.title}</h3>
            <button className="em-close" onClick={onClose}>✕</button>
          </div>
          <div className="em-body">
            <div className="em-view-type">{EVENT_TYPES.find(t=>t.value===event.event_type)?.label}</div>
            {event.description && <div className="em-view-desc">{event.description}</div>}
            <div className="em-view-meta">
              <div>🕐 {format(new Date(event.start_time),"d MMMM, EEEE · HH:mm",{locale:uk})}
                {event.end_time && ` — ${format(new Date(event.end_time),"HH:mm")}`}</div>
              {event.location && <div>
                {event.format==="online"
                  ? <><span>🔗 </span><a href={event.location} target="_blank" rel="noopener noreferrer" className="em-link">{event.location}</a></>
                  : <>📍 {event.location}</>}
              </div>}
            </div>
            {error && <div className="em-error">{error}</div>}
          </div>
          <div className="em-footer">
            <button className="em-btn-decline" onClick={() => handleRsvp("DECLINED")} disabled={saving}>Не зможу прийти</button>
            <button className="em-btn-cancel" onClick={onClose}>Закрити</button>
          </div>
        </div>
      </div>
    );
  }

  // ── Create / Edit ──
  return (
    <div className="em-overlay">
      <div className="em-modal em-modal-lg" onClick={e => e.stopPropagation()}>
        <div className="em-color-bar" style={{background: color.border}} />
        <div className="em-header">
          <h3 className="em-title">{event ? "Редагування події" : "Нова подія"}</h3>
          <button className="em-close" onClick={onClose}>✕</button>
        </div>

        <div className="em-body">

          {/* Тип */}
          <div className="em-field">
            <label>Тип події</label>
            <div className="em-type-grid">
              {EVENT_TYPES.map(t => (
                <button key={t.value}
                  className={`em-type-btn ${form.event_type===t.value?"active":""}`}
                  style={form.event_type===t.value
                    ? {borderColor:getEventColor(t.value,"ACCEPTED").border, background:getEventColor(t.value,"ACCEPTED").bg}
                    : {}}
                  onClick={() => set("event_type", t.value)}>
                  {t.label}
                </button>
              ))}
            </div>
          </div>

          {/* Назва */}
          <div className="em-field">
            <label>Назва *</label>
            <input className="em-input" value={form.title}
              onChange={e => set("title", e.target.value)} placeholder="Назва події" />
          </div>

          {/* Опис */}
          <div className="em-field">
            <label>Опис</label>
            <textarea className="em-textarea" rows={2} value={(form.description || "").replace(/^\[CONSULTATION\]\s*/, "")}
              onChange={e => set("description", e.target.value)}
              placeholder="Деталі (необов'язково)" />
          </div>

          {/* Час — два режими */}
          <div className="em-field">
            <div className="em-time-mode-tabs">
              <button className={`em-mode-tab ${timeMode==="manual"?"active":""}`}
                onClick={() => setTimeMode("manual")}>
                🕐 Конкретний час
              </button>
              <button className={`em-mode-tab ${timeMode==="recommend"?"active":""}`}
                onClick={() => setTimeMode("recommend")}>
                🔍 Підібрати час
              </button>
            </div>
          </div>

          {timeMode === "manual" && (
            <div className="em-row">
              <div className="em-field">
                <label>Початок *</label>
                <input type="datetime-local" className="em-input" value={form.start_time}
                  onChange={e => { set("start_time", e.target.value); checkGroupConflicts(e.target.value); }} />
              </div>
              <div className="em-field">
                <label>Кінець</label>
                <input type="datetime-local" className="em-input" value={form.end_time}
                  onChange={e => set("end_time", e.target.value)} />
              </div>
            </div>
          )}

          {timeMode === "recommend" && (
            <div className="em-recommend-form">
              <div className="em-row">
                <div className="em-field">
                  <label>Шукати з</label>
                  <input type="date" className="em-input"
                    value={recDateFrom}
                    onChange={e => setRecDateFrom(e.target.value)} />
                </div>
                <div className="em-field">
                  <label>По (необов'язково)</label>
                  <input type="date" className="em-input"
                    value={recDateTo}
                    onChange={e => setRecDateTo(e.target.value)}
                    min={recDateFrom} />
                </div>
              </div>
              <div className="em-field">
                <label>Тривалість (хвилин)</label>
                <div className="em-duration-btns">
                  {[30, 45, 60, 90, 120].map(d => (
                    <button key={d}
                      className={`em-dur-btn ${recDuration===d?"active":""}`}
                      onClick={() => setRecDuration(d)}>
                      {d < 60 ? `${d} хв` : `${d/60} год`}
                    </button>
                  ))}
                </div>
              </div>
              <button className="em-btn-recommend-big"
                onClick={handleRecommend} disabled={loadingRec || !recDateFrom}>
                {loadingRec ? "⏳ Шукаємо найкращий час..." : "🔍 Знайти вільний час"}
              </button>
              {!recDateFrom && (
                <div className="em-recommend-hint">Вкажіть діапазон дат для пошуку</div>
              )}
              {(invStudents.length + invTeachers.length + invGroups.length === 0) && (
                <div className="em-recommend-hint">💡 Додайте запрошених щоб рекомендатор врахував їх розклад</div>
              )}
            </div>
          )}

          {/* Результати рекомендацій */}
          {recommendations && (
            <div className="em-recommendations">
              <div className="em-rec-title">
                Топ рекомендацій на {recommendations.date}:
              </div>
              {(showAllRec ? recommendations.all_slots : recommendations.top_slots).map((slot, i) => {
                const groupConflicts = slot.group_conflicts || {};
                const hasGroupConflict = Object.keys(groupConflicts).length > 0;
                const hasUserConflict  = slot.conflicts_users > 0;
                const hasAnyConflict   = hasGroupConflict || hasUserConflict;
                return (
                  <div key={i} className={`em-rec-slot-wrap ${hasAnyConflict ? "has-conflict" : ""}`}>
                    <button className="em-rec-slot"
                      style={{ borderColor: hasAnyConflict ? "#FCA5A5" : undefined }}
                      onClick={() => applySlot(slot)}>
                      <div className="em-rec-left">
                        {slot.date && <span className="em-rec-date">{new Date(slot.date).toLocaleDateString("uk-UA", {day:"numeric",month:"short",weekday:"short"})}</span>}
                        <span className="em-rec-time">{slot.start} — {slot.end}</span>
                      </div>
                      <span className="em-rec-info">
                        {slot.total_invitees > 0
                          ? <span style={{color: hasAnyConflict ? "#DC2626" : "#15803D"}}>
                              {hasAnyConflict ? "⚠️" : "✓"} {slot.free_count}/{slot.total_invitees} вільні
                            </span>
                          : <span style={{color: "#15803D"}}>✓ Вільно</span>}
                        {hasGroupConflict && (
                          <span style={{color:"#D97706",marginLeft:6}}>⚠️ пари</span>
                        )}
                      </span>
                    </button>
                    {/* Деталі конфліктів — як при записі на консультацію */}
                    {hasAnyConflict && (
                      <div className="em-slot-conflicts">
                        {hasUserConflict && (
                          <div className="em-conflict-row">
                            👤 У {slot.conflicts_users} із {slot.total_invitees} запрошених є накладки
                          </div>
                        )}
                        {Object.entries(groupConflicts).map(([g, subjects]) => (
                          <div key={g} className="em-conflict-row">
                            📚 <b>{g}:</b> {subjects.join(", ")}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })}
              {!showAllRec && recommendations.all_slots.length > 5 && (
                <button className="em-rec-more" onClick={() => setShowAllRec(true)}>
                  Показати всі ({recommendations.all_slots.length})
                </button>
              )}
            </div>
          )}



          {/* Формат */}
          <div className="em-field">
            <label>Формат</label>
            <div className="em-format-toggle">
              <button className={`em-format-btn ${form.format==="offline"?"active":""}`}
                onClick={() => set("format","offline")}>🏛 Офлайн</button>
              <button className={`em-format-btn ${form.format==="online"?"active":""}`}
                onClick={() => set("format","online")}>💻 Онлайн</button>
            </div>
          </div>
          {form.format==="offline" && (
            <div className="em-field">
              <label>Місце проведення</label>
              <input className="em-input" value={form.location}
                onChange={e => set("location", e.target.value)}
                placeholder="напр. Корпус 18, ауд. 18-2" />
            </div>
          )}
          {form.format==="online" && (
            <div className="em-field">
              <label>Посилання</label>
              <input className="em-input" value={form.location}
                onChange={e => set("location", e.target.value)}
                placeholder="https://meet.google.com/..." />
            </div>
          )}

          {/* Запрошення — тільки не для особистих подій */}
          {form.event_type !== "PERSONAL" && (
            <div className="em-invite-section">
              <div className="em-invite-title">Запрошені</div>
              <InvitePanel
                invTeachers={invTeachers} setInvTeachers={setInvTeachers}
                invStudents={invStudents}  setInvStudents={setInvStudents}
                invGroups={invGroups}      setInvGroups={setInvGroups}
                userId={user.userId}
                showStudents={true}
              />
            </div>
          )}

          {/* Учасники при редагуванні */}
          {isAuthor && participants.length > 0 && (
            <div className="em-field">
              <label>Учасники ({participants.length})</label>
              <div className="em-participants">
                {participants.map(p => (
                  <div key={p.user_id} className={`em-participant em-p-${p.status.toLowerCase()}`}>
                    <span className="em-p-status">{p.status==="ACCEPTED"?"✓":p.status==="DECLINED"?"✕":"?"}</span>
                    <span className="em-p-id">{p.full_name || p.user_id.slice(0,8)+"…"}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {error && <div className="em-error">{error}</div>}
        </div>

        <div className="em-footer">
          {isAuthor && (
            <button className="em-btn-delete" onClick={handleDelete} disabled={deleting}>🗑 Видалити</button>
          )}
          <button className="em-btn-cancel" onClick={onClose}>Скасувати</button>
          <button className="em-btn-save" onClick={handleSave} disabled={saving}>
            {saving ? "Збереження..." : event ? "Зберегти" : "Створити подію"}
          </button>
        </div>
      </div>
    </div>
  );
}
