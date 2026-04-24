import { useState, useEffect } from "react";
import { useAuth } from "../context/AuthContext";
import { getSubjectLinks, upsertSubjectLink, deleteSubjectLink, getTeacherSchedule } from "../services/api";
import { parseKpiSchedule } from "../hooks/useCalendarData";
import { format } from "date-fns";
import "./SubjectLinks.css";

// Кеш розкладу між відкриттями модалки (на час сесії)
const _scheduleCache = new Map();

export default function SubjectLinks({ onClose }) {
  const { user } = useAuth();

  const [subjects,  setSubjects]  = useState([]);
  const [links,     setLinks]     = useState([]);
  const [loading,   setLoading]   = useState(true);
  const [expanded,  setExpanded]  = useState(null); // яка секція відкрита
  const [error,     setError]     = useState("");

  // mode: "all" = одне для всіх груп, "per-group" = окремо для кожної
  const [modes,  setModes]  = useState({}); // {subjectName: "all"|"per-group"}
  const [drafts, setDrafts] = useState({}); // {key: url}
  const [saving, setSaving] = useState(null);

  const makeKey = (subjectKey, group) => `${subjectKey || ""}||${group || ""}`;

  useEffect(() => {
    if (!user?.kpiLecturerId) { setLoading(false); return; }
    const weekStr = format(new Date(), "yyyy-MM-dd'T'00:00:00");
    Promise.all([
      (() => {
        if (_scheduleCache.has(user.kpiLecturerId)) return Promise.resolve({ data: _scheduleCache.get(user.kpiLecturerId) });
        return getTeacherSchedule(user.kpiLecturerId, weekStr).then(r => { _scheduleCache.set(user.kpiLecturerId, r.data); return r; });
      })(),
      getSubjectLinks(user.userId),
    ])
      .then(([schedRes, linksRes]) => {
        const sched = schedRes.data || {};
        // subjectMap: { "Назва||Лек": Set<groupName> }
        const LESSON_TYPE_MAP = {
          "lec": "Лекція", "Лек": "Лекція", "Лекц": "Лекція", "Лекція": "Лекція",
          "prac": "Практика", "Прак": "Практика", "Практ": "Практика", "Практика": "Практика",
          "lab": "Лабораторна", "Лаб": "Лабораторна",
        };
        const subjectMap = {};
        ["scheduleFirstWeek", "scheduleSecondWeek"].forEach(wk => {
          (sched[wk] || []).forEach(day => {
            (day.pairs || []).forEach(pair => {
              const name = pair.name || pair.subject;
              if (!name) return;
              const rawType  = pair.tag || pair.type || "";
              const typeLabel = LESSON_TYPE_MAP[rawType] || null;
              const key = typeLabel ? `${name}||${typeLabel}` : `${name}||`;
              if (!subjectMap[key]) subjectMap[key] = { name, typeLabel, groups: new Set() };
              (pair.groups || []).forEach(g => {
                const gName = typeof g === "string" ? g : g.name;
                if (gName) subjectMap[key].groups.add(gName);
              });
            });
          });
        });
        const subjectList = Object.values(subjectMap)
          .map(v => ({ ...v, key: v.typeLabel ? `${v.name}||${v.typeLabel}` : `${v.name}||`, groups: [...v.groups].sort() }))
          .sort((a, b) => a.name.localeCompare(b.name) || (a.typeLabel||"").localeCompare(b.typeLabel||""));
        setSubjects(subjectList);

        const saved = Array.isArray(linksRes.data) ? linksRes.data : [];
        setLinks(saved);

        // Ініціалізуємо drafts і modes
        const initDrafts = {};
        const initModes  = {};
        saved.forEach(l => {
          const sk = `${l.subject || ""}||${l.lesson_type || ""}`;
          const groupKey = makeKey(sk, l.group_name);
          initDrafts[groupKey] = l.url;
        });
        // Загальне посилання (subject=null, lesson_type=null, group_name=null) має ключ "||"
        // makeKey("||", null) = "||||" — неправильно, тому окремо
        const generalLink = saved.find(l => !l.subject && !l.lesson_type && !l.group_name);
        if (generalLink) initDrafts[makeKey(null, null)] = generalLink.url;
        // Визначаємо mode для кожного предмету
        subjectList.forEach(s => {
          const [sName, sType] = (s.key || "").split("||");
          const hasPerGroup = saved.some(l =>
            l.subject === sName &&
            (l.lesson_type || "") === (sType || "") &&
            l.group_name
          );
          initModes[s.key] = hasPerGroup ? "per-group" : "all";
        });
        setDrafts(initDrafts);
        setModes(initModes);
      })
      .catch(() => setError("Не вдалось завантажити дані"))
      .finally(() => setLoading(false));
  }, [user]);

  // subjectKey = "Назва предмету||Лекція" або "Назва||"
  const parseSubjectKey = (subjectKey) => {
    const [name, typeLabel] = (subjectKey || "").split("||");
    return { name: name || null, typeLabel: typeLabel || null };
  };

  const handleSave = async (subjectKey, group) => {
    const key = makeKey(subjectKey, group);
    const url = (drafts[key] || "").trim();
    setSaving(key); setError("");
    const { name, typeLabel } = parseSubjectKey(subjectKey);
    try {
      if (url) {
        await upsertSubjectLink(user.userId, {
          subject: name, lesson_type: typeLabel || null,
          group_name: group || null, url,
        });
      } else {
        const link = links.find(l =>
          (l.subject || "") === (name || "") &&
          (l.lesson_type || "") === (typeLabel || "") &&
          (l.group_name || "") === (group || "")
        );
        if (link) await deleteSubjectLink(user.userId, link.id);
      }
      const res = await getSubjectLinks(user.userId);
      const saved = Array.isArray(res.data) ? res.data : [];
      setLinks(saved);
      // Оновлюємо drafts щоб isDirty відобразив ✓
      const generalLink = saved.find(l => !l.subject && !l.lesson_type && !l.group_name);
      setDrafts(prev => {
        const next = { ...prev };
        // Загальне посилання
        if (generalLink) next[makeKey(null, null)] = generalLink.url;
        else if (!url && !name && !typeLabel) delete next[makeKey(null, null)];
        // Поточний збережений ключ
        saved.forEach(l => {
          const sk = `${l.subject || ""}||${l.lesson_type || ""}`;
          next[makeKey(sk, l.group_name)] = l.url;
        });
        return next;
      });
    } catch(e) {
      console.error("SubjectLinks save error:", e.response?.data || e.message || e);
      setError(e.response?.data?.detail || e.message || "Помилка при збереженні");
    } finally { setSaving(null); }
  };

  const savedUrl = (subjectKey, group) => {
    const { name, typeLabel } = parseSubjectKey(subjectKey);
    const l = links.find(l =>
      (l.subject     || "") === (name      || "") &&
      (l.lesson_type || "") === (typeLabel || "") &&
      (l.group_name  || "") === (group     || "")
    );
    return l?.url || "";
  };

  const isDirty = (subjectKey, group) => {
    const key = makeKey(subjectKey, group);
    const draft = (drafts[key] || "").trim();
    const { name, typeLabel } = parseSubjectKey(subjectKey);
    const saved = links.find(l =>
      (l.subject     || "") === (name      || "") &&
      (l.lesson_type || "") === (typeLabel || "") &&
      (l.group_name  || "") === (group     || "")
    );
    const savedVal = (saved?.url || "").trim();
    return draft !== savedVal;
  };

  const subjectHasLink = (subjectKey) => {
    const { name, typeLabel } = parseSubjectKey(subjectKey);
    return links.some(l =>
      (l.subject || "") === (name || "") &&
      (l.lesson_type || "") === (typeLabel || "")
    );
  };

  return (
    <div className="sl-overlay">
      <div className="sl-modal">

        <div className="sl-header">
          <div>
            <h2 className="sl-title">Посилання на предмети</h2>
            <div className="sl-subtitle">Відображаються при кліку на пару в календарі</div>
          </div>
          <button className="sl-close" onClick={onClose}>✕</button>
        </div>

        {error && <div className="sl-error">{error}</div>}

        <div className="sl-body">
          {loading && <div className="sl-loading">Завантаження...</div>}

          {!loading && (
            <>
              {/* Загальне посилання */}
              <div className="sl-general">
                <div className="sl-general-label">🔗 Загальне посилання для всіх пар</div>
                <div className="sl-general-hint">Використовується якщо для конкретного предмету або групи не задано окремого</div>
                <div className="sl-row-input">
                  <input className="sl-input"
                    value={drafts[makeKey(null, null)] || ""}
                    onChange={e => setDrafts(p => ({ ...p, [makeKey(null,null)]: e.target.value }))}
                    placeholder="https://meet.google.com/... або Zoom/Teams посилання"
                    onKeyDown={e => e.key==="Enter" && isDirty(null,null) && handleSave(null,null)}
                  />
                  {isDirty(null,null) && (
                    <button className="sl-btn-save" onClick={() => handleSave(null,null)} disabled={saving===makeKey(null,null)}>
                      {saving===makeKey(null,null) ? "..." : "Зберегти"}
                    </button>
                  )}
                  {!isDirty(null,null) && drafts[makeKey(null,null)] && <span className="sl-saved">✓</span>}
                </div>
              </div>

              <div className="sl-divider" />

              {/* Предмети — акордеон */}
              {subjects.length === 0 && (
                <div className="sl-empty">Предмети з розкладу КПІ не знайдено</div>
              )}
              {subjects.map((subj, si) => {
                const isOpen   = expanded === subj.key;
                const hasLink  = subjectHasLink(subj.key);
                const mode     = modes[subj.key] || "all";

                return (
                  <div key={subj.key || `${subj.name}-${si}`} className={`sl-accordion ${isOpen?"open":""}`}>
                    {/* Заголовок */}
                    <button className="sl-accordion-header"
                      onClick={() => setExpanded(isOpen ? null : subj.key)}>
                      <div className="sl-accordion-left">
                        <span className="sl-accordion-arrow">{isOpen ? "▾" : "▸"}</span>
                        <span className="sl-accordion-name">{subj.name}</span>
                        {subj.typeLabel && (
                          <span className="sl-type-badge">{subj.typeLabel}</span>
                        )}
                        {hasLink && <span className="sl-has-link">🔗</span>}
                      </div>
                      <span className="sl-accordion-groups">{subj.groups.join(", ")}</span>
                    </button>

                    {/* Контент */}
                    {isOpen && (
                      <div className="sl-accordion-body">
                        {/* Перемикач режиму */}
                        <div className="sl-mode-toggle">
                          <button
                            className={`sl-mode-btn ${mode==="all"?"active":""}`}
                            onClick={() => setModes(p => ({ ...p, [subj.key]: "all" }))}>
                            Одне для всіх груп
                          </button>
                          <button
                            className={`sl-mode-btn ${mode==="per-group"?"active":""}`}
                            onClick={() => setModes(p => ({ ...p, [subj.key]: "per-group" }))}>
                            Окремо для кожної групи
                          </button>
                        </div>

                        {mode === "all" ? (
                          // Одне посилання для всіх груп
                          <div className="sl-field">
                            <div className="sl-field-label">Посилання для всіх груп</div>
                            <div className="sl-row-input">
                              <input className="sl-input"
                                value={drafts[makeKey(subj.key, null)] || ""}
                                onChange={e => setDrafts(p => ({ ...p, [makeKey(subj.key,null)]: e.target.value }))}
                                placeholder="https://meet.google.com/..."
                                onKeyDown={e => e.key==="Enter" && isDirty(subj.key,null) && handleSave(subj.key,null)}
                              />
                              {isDirty(subj.key, null) && (
                                <button className="sl-btn-save"
                                  onClick={() => handleSave(subj.key, null)}
                                  disabled={saving===makeKey(subj.key,null)}>
                                  {saving===makeKey(subj.key,null) ? "..." : "Зберегти"}
                                </button>
                              )}
                              {!isDirty(subj.key,null) && drafts[makeKey(subj.key,null)] && <span className="sl-saved">✓</span>}
                            </div>
                          </div>
                        ) : (
                          // Окремо для кожної групи
                          subj.groups.map(g => (
                            <div key={g} className="sl-field">
                              <div className="sl-field-label">Група {g}</div>
                              <div className="sl-row-input">
                                <input className="sl-input"
                                  value={drafts[makeKey(subj.key, g)] || ""}
                                  onChange={e => setDrafts(p => ({ ...p, [makeKey(subj.key,g)]: e.target.value }))}
                                  placeholder={`Посилання для ${g}`}
                                  onKeyDown={e => e.key==="Enter" && isDirty(subj.key,g) && handleSave(subj.key,g)}
                                />
                                {isDirty(subj.key, g) && (
                                  <button className="sl-btn-save"
                                    onClick={() => handleSave(subj.key, g)}
                                    disabled={saving===makeKey(subj.key,g)}>
                                    {saving===makeKey(subj.key,g) ? "..." : "Зберегти"}
                                  </button>
                                )}
                                {!isDirty(subj.key,g) && drafts[makeKey(subj.key,g)] && <span className="sl-saved">✓</span>}
                              </div>
                            </div>
                          ))
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
