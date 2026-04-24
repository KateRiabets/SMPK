import { useState, useEffect, useRef } from "react";
import { getKpiTeachers } from "../services/api";
import TeacherCalendar from "./TeacherCalendar";
import "./TeacherSearch.css";

export default function TeacherSearch({ user, onClose }) {
  const [query, setQuery]       = useState("");
  const [teachers, setTeachers] = useState([]);
  const [filtered, setFiltered] = useState([]);
  const [selected, setSelected] = useState(null); // обраний викладач
  const inputRef = useRef(null);

  useEffect(() => {
    getKpiTeachers()
      .then(r => setTeachers(Array.isArray(r.data) ? r.data : (r.data?.data || [])))
      .catch(() => {});
    setTimeout(() => inputRef.current?.focus(), 100);
  }, []);

  useEffect(() => {
    if (!query.trim()) { setFiltered([]); return; }
    const q = query.toLowerCase();
    setFiltered(
      teachers
        .filter(t => (t.name || t.fullName || "").toLowerCase().includes(q))
        .slice(0, 12)
    );
  }, [query, teachers]);

  // Якщо обрано викладача — показуємо TeacherCalendar
  if (selected) {
    return (
      <TeacherCalendar
        teacherId={selected.id || selected.lecturerId}
        teacherName={selected.name || selected.fullName}
        user={user}
        onClose={() => setSelected(null)} // назад до пошуку
      />
    );
  }

  return (
    <div className="ts-overlay" onClick={onClose}>
      <div className="ts-modal" onClick={e => e.stopPropagation()}>

        <div className="ts-header">
          <h3>Пошук викладача</h3>
          <button className="ts-close" onClick={onClose}>✕</button>
        </div>

        <div className="ts-search-wrap">
          <span className="ts-icon">🔍</span>
          <input
            ref={inputRef}
            className="ts-input"
            placeholder="Введіть прізвище викладача..."
            value={query}
            onChange={e => setQuery(e.target.value)}
          />
        </div>

        <div className="ts-body">
          {!query && (
            <div className="ts-hint">Почніть вводити прізвище для пошуку</div>
          )}
          {query && filtered.length === 0 && (
            <div className="ts-hint">Нікого не знайдено</div>
          )}
          {filtered.map(t => (
            <div
              key={t.id || t.lecturerId}
              className="ts-item"
              onClick={() => setSelected(t)}
            >
              <div className="ts-avatar">{(t.name || t.fullName || "?")[0]}</div>
              <div className="ts-info">
                <div className="ts-name">{t.name || t.fullName}</div>
                {t.department && <div className="ts-dept">{t.department}</div>}
              </div>
              <span className="ts-arrow">›</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
