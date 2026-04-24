import { useState, useEffect, useMemo, useRef } from "react";
import * as XLSX from "xlsx";
import { useAuth } from "../context/AuthContext";
import { getSemesterStart, setSemesterStart } from "../hooks/useCalendarData";
import "./AdminPanel.css";

const AGG = "http://localhost:8003";

function api(method, path, body, adminId) {
  const url = new URL(`${AGG}${path}`);
  url.searchParams.set("admin_id", adminId);
  return fetch(url, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  }).then(async r => {
    const data = await r.json();
    if (!r.ok) throw new Error(data.detail || "Помилка");
    return data;
  });
}

const ROLE_LABEL = { STU: "Студент", TEA: "Викладач", ADM: "Адмін" };
const ROLE_COLOR = { STU: "#EFF6FF", TEA: "#F0FDF4", ADM: "#FFF7ED" };
const ROLE_TEXT  = { STU: "#1D4ED8", TEA: "#15803D", ADM: "#C2410C" };

export default function AdminPanel() {
  const { user, logout } = useAuth();
  const [users, setUsers]       = useState([]);
  const [loading, setLoading]   = useState(false);
  const [search, setSearch]     = useState("");
  const [filter, setFilter]     = useState("ALL");
  const [selected, setSelected] = useState(new Set());
  const [editing, setEditing]   = useState(null);
  const [editForm, setEditForm] = useState({});
  const [saving, setSaving]     = useState(false);
  const [error, setError]       = useState("");
  const [success, setSuccess]   = useState("");
  const [showCreate, setShowCreate] = useState(false);
  const [showImport, setShowImport] = useState(false);
  const [createForm, setCreateForm] = useState({ role: "STU", full_name: "", email: "", password: "", group_name: "", department: "", position: "" });
  const [creating, setCreating] = useState(false);
  const [importRows, setImportRows] = useState([]);
  const [importing, setImporting]   = useState(false);
  const [importResult, setImportResult] = useState(null);
  const fileRef = useRef();

  // Теги
  const [tags, setTags]               = useState([]);
  const [tagFilter, setTagFilter]     = useState(null);
  const [tagsOpen, setTagsOpen]       = useState(false);
  const [showManageTags, setShowManageTags] = useState(false);
  const [newTagName, setNewTagName]   = useState("");
  const [newTagColor, setNewTagColor] = useState("#6366F1");
  const [tagLoading, setTagLoading]   = useState(false);
  const [editingTagIds, setEditingTagIds] = useState(new Set()); // теги для поточного editing

  const [semesterDate, setSemesterDate] = useState(() => {
    const d = getSemesterStart();
    return d.toISOString().slice(0, 10);
  });
  const [semesterSaved, setSemesterSaved] = useState(false);

  const handleSaveSemester = () => {
    setSemesterStart(new Date(semesterDate));
    setSemesterSaved(true);
    setTimeout(() => setSemesterSaved(false), 2000);
  };

  const loadTags = () => {
    fetch(`${AGG}/tags?admin_id=${user.userId}`)
      .then(r => r.json()).then(d => setTags(Array.isArray(d) ? d : [])).catch(() => {});
  };

  const load = () => {
    setLoading(true); setError(""); setSelected(new Set());
    // Завантажуємо юзерів і для кожного TEA — його теги паралельно
    api("GET", "/admin/users", null, user.userId)
      .then(async (usersData) => {
        const teachers = usersData.filter(u => u.roles?.includes("TEA"));
        const tagResults = await Promise.allSettled(
          teachers.map(u =>
            fetch(`${AGG}/teachers/${u.user_id}/tags?admin_id=${user.userId}`)
              .then(r => r.json())
              .then(tags => ({ user_id: u.user_id, tags }))
          )
        );
        const tagMap = {};
        tagResults.forEach(r => { if (r.status === "fulfilled") tagMap[r.value.user_id] = r.value.tags; });
        setUsers(usersData.map(u => ({ ...u, tags: tagMap[u.user_id] || [] })));
      })
      .catch(e => setError(e.message))
      .finally(() => setLoading(false));
  };

  useEffect(() => { load(); loadTags(); }, []);

  // При фільтрі по тегу — фільтруємо тільки серед TEA
  const filtered = useMemo(() => users.filter(u => {
    const matchRole   = filter === "ALL" || u.roles?.includes(filter);
    const q           = search.toLowerCase();
    const matchSearch = !q ||
      u.full_name?.toLowerCase().includes(q) ||
      u.email?.toLowerCase().includes(q) ||
      u.group_name?.toLowerCase().includes(q) ||
      u.department?.toLowerCase().includes(q);
    // Фільтр по тегу — перевіряємо теги завантажені разом з юзером
    const matchTag = !tagFilter || (u.tags || []).some(t => t.id === tagFilter);
    return matchRole && matchSearch && matchTag;
  }), [users, filter, search, tagFilter]);

  const toggleSelect = (userId) => {
    setSelected(prev => {
      const next = new Set(prev);
      next.has(userId) ? next.delete(userId) : next.add(userId);
      return next;
    });
  };

  const toggleSelectAll = () => {
    if (filtered.every(u => selected.has(u.user_id))) {
      setSelected(new Set());
    } else {
      setSelected(new Set(filtered.map(u => u.user_id)));
    }
  };

  const allSelected  = filtered.length > 0 && filtered.every(u => selected.has(u.user_id));
  const someSelected = selected.size > 0;

  const handleDeleteSelected = async () => {
    const names = [...selected].map(id => users.find(u => u.user_id === id)?.full_name).filter(Boolean);
    if (!window.confirm(`Видалити ${selected.size} користувачів?\n${names.join(", ")}\n\nЦю дію неможливо скасувати.`)) return;
    setError(""); setSaving(true);
    let done = 0;
    for (const uid of selected) {
      if (uid === user.userId) continue;
      try { await api("DELETE", `/admin/users/${uid}`, null, user.userId); done++; } catch {}
    }
    setSuccess(`Видалено ${done} користувачів`);
    load(); setSaving(false);
  };

  const handleCreate = async () => {
    setCreating(true); setError("");
    try {
      await api("POST", "/auth/register", {
        full_name:  createForm.full_name,
        email:      createForm.email,
        password:   createForm.password,
        role_code:  createForm.role,
        group_name: createForm.role === "STU" ? createForm.group_name : undefined,
        department: createForm.role === "TEA" ? createForm.department : undefined,
        position:   createForm.role === "TEA" ? createForm.position   : undefined,
      }, user.userId);
      setSuccess(`Користувача ${createForm.full_name} створено`);
      setShowCreate(false);
      setCreateForm({ role: "STU", full_name: "", email: "", password: "", group_name: "", department: "", position: "" });
      load();
    } catch(e) { setError(e.message); }
    finally { setCreating(false); }
  };

  const handleFileChange = (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (evt) => {
      const wb   = XLSX.read(evt.target.result, { type: "binary" });
      const ws   = wb.Sheets[wb.SheetNames[0]];
      const rows = XLSX.utils.sheet_to_json(ws, { defval: "" });
      const normalized = rows.map(r => {
        const get = (...keys) => keys.map(k => r[k] || r[k?.toLowerCase()] || "").find(v => v) || "";
        return {
          full_name:  get("full_name","ПІБ","Ім'я","Name","FullName"),
          email:      get("email","Email","Пошта"),
          password:   get("password","Password","Пароль") || "Temp1234",
          role:       (get("role","Роль","Role") || "STU").toUpperCase(),
          group_name: get("group_name","group","Група","Group"),
          department: get("department","Кафедра","Department"),
          position:   get("position","Посада","Position"),
        };
      }).filter(r => r.full_name && r.email);
      setImportRows(normalized); setImportResult(null);
    };
    reader.readAsBinaryString(file);
  };

  const handleImport = async () => {
    setImporting(true); setError("");
    const ok = [], errors = [];
    for (const row of importRows) {
      try {
        await api("POST", "/auth/register", {
          full_name:  row.full_name, email: row.email, password: row.password,
          role_code:  row.role,
          group_name: row.role === "STU" ? row.group_name : undefined,
          department: row.role === "TEA" ? row.department : undefined,
          position:   row.role === "TEA" ? row.position   : undefined,
        }, user.userId);
        ok.push(row.full_name);
      } catch(e) { errors.push({ name: row.full_name, reason: e.message }); }
    }
    setImportResult({ ok, errors }); setImporting(false);
    if (ok.length > 0) { setSuccess(`Імпортовано ${ok.length} користувачів`); load(); }
  };

  // Відкриваємо редагування — якщо TEA, підвантажуємо його теги
  const openEdit = async (u) => {
    setEditing(u);
    setEditForm({
      full_name:       u.full_name       || "",
      email:           u.email           || "",
      group_name:      u.group_name      || "",
      department:      u.department      || "",
      position:        u.position        || "",
      kpi_lecturer_id: u.kpi_lecturer_id || "",
    });
    setError(""); setSuccess("");
    if (u.roles?.includes("TEA")) {
      try {
        const res = await fetch(`${AGG}/teachers/${u.user_id}/tags?admin_id=${user.userId}`);
        const userTags = await res.json();
        setEditingTagIds(new Set(Array.isArray(userTags) ? userTags.map(t => t.id) : []));
      } catch { setEditingTagIds(new Set()); }
    } else {
      setEditingTagIds(new Set());
    }
  };

  const handleSave = async () => {
    setSaving(true); setError(""); setSuccess("");
    try {
      await api("PATCH", `/admin/users/${editing.user_id}`, {
        full_name: editForm.full_name || null,
        email:     editForm.email     || null,
      }, user.userId);
      if (editing.roles?.includes("STU")) {
        await api("PATCH", `/admin/students/${editing.user_id}`, { group_name: editForm.group_name || null }, user.userId);
      }
      if (editing.roles?.includes("TEA")) {
        await api("PATCH", `/admin/teachers/${editing.user_id}`, {
          department:      editForm.department      || null,
          position:        editForm.position        || null,
          kpi_lecturer_id: editForm.kpi_lecturer_id || null,
        }, user.userId);
        // Зберігаємо теги
        await fetch(`${AGG}/teachers/${editing.user_id}/tags?admin_id=${user.userId}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ tag_ids: [...editingTagIds] }),
        });
      }
      setSuccess("Збережено"); setEditing(null); load();
    } catch(e) { setError(e.message); }
    finally { setSaving(false); }
  };

  const handleDelete = async (u) => {
    if (!window.confirm(`Видалити ${u.full_name}?\nЦю дію неможливо скасувати.`)) return;
    setError("");
    try {
      await api("DELETE", `/admin/users/${u.user_id}`, null, user.userId);
      setSuccess(`${u.full_name} видалено`); load();
    } catch(e) { setError(e.message); }
  };

  // Теги — управління
  const handleCreateTag = async () => {
    if (!newTagName.trim()) return;
    setTagLoading(true);
    try {
      await api("POST", "/tags", { name: newTagName.trim(), color: newTagColor }, user.userId);
      setNewTagName(""); loadTags();
    } catch(e) { setError(e.message); }
    finally { setTagLoading(false); }
  };

  const handleDeleteTag = async (tagId) => {
    if (!window.confirm("Видалити тег? Він буде знятий з усіх викладачів.")) return;
    try {
      await api("DELETE", `/tags/${tagId}`, null, user.userId);
      if (tagFilter === tagId) setTagFilter(null);
      loadTags();
    } catch(e) { setError(e.message); }
  };

  const toggleEditTag = (tagId) => {
    setEditingTagIds(prev => {
      const next = new Set(prev);
      next.has(tagId) ? next.delete(tagId) : next.add(tagId);
      return next;
    });
  };

  const counts = {
    ALL: users.length,
    STU: users.filter(u => u.roles?.includes("STU")).length,
    TEA: users.filter(u => u.roles?.includes("TEA")).length,
    ADM: users.filter(u => u.roles?.includes("ADM")).length,
  };

  const groups = useMemo(() =>
    [...new Set(users.filter(u => u.group_name).map(u => u.group_name))].sort()
  , [users]);

  return (
    <div className="ap-page">

      <header className="ap-header">
        <div className="ap-header-left">
          <div className="ap-logo">⚙️</div>
          <div>
            <div className="ap-title">Адміністрування</div>
            <div className="ap-subtitle">КПІ · Кафедральна система</div>
          </div>
        </div>
        <div className="ap-header-right">
          <span className="ap-admin-name">{user.fullName}</span>
          <button className="ap-logout" onClick={logout}>Вийти</button>
        </div>
      </header>

      <div className="ap-content">

        {/* Sidebar */}
        <aside className="ap-sidebar">
          <div className="ap-sidebar-title">Фільтр</div>
          {["ALL","STU","TEA","ADM"].map(f => (
            <button key={f}
              className={`ap-filter-item ${filter === f && !tagFilter ? "active" : ""}`}
              onClick={() => { setFilter(f); setTagFilter(null); setSelected(new Set()); }}>
              <span className="ap-filter-label">{f === "ALL" ? "Всі" : ROLE_LABEL[f]}</span>
              <span className="ap-filter-count">{counts[f]}</span>
            </button>
          ))}

          {/* Фільтр за тегами */}
          {tags.length > 0 && (
            <>
              <button className="ap-filter-item ap-tags-toggle"
                onClick={() => setTagsOpen(p => !p)}
                style={{marginTop:8}}>
                <span className="ap-filter-label">🏷️ За тегом</span>
                <span style={{fontSize:11,color:"#9CA3AF"}}>{tagsOpen ? "▴" : "▾"}</span>
              </button>
              {tagsOpen && (
                <div className="ap-tags-list">
                  {tags.map(t => (
                    <button key={t.id}
                      className={`ap-filter-item ap-tag-item ${tagFilter === t.id ? "active" : ""}`}
                      onClick={() => {
                        setTagFilter(t.id === tagFilter ? null : t.id);
                        setFilter("TEA");
                        setSelected(new Set());
                      }}>
                      <span style={{display:"flex",alignItems:"center",gap:7}}>
                        <span style={{width:8,height:8,borderRadius:"50%",background:t.color,flexShrink:0,display:"inline-block"}}/>
                        {t.name}
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </>
          )}

          {/* Управління тегами */}
          <button className="ap-semester-btn" style={{marginTop:8,width:"100%"}}
            onClick={() => setShowManageTags(true)}>
            + Керувати тегами
          </button>

          {/* Семестр */}
          <div className="ap-sidebar-title" style={{marginTop:24}}>Семестр</div>
          <div className="ap-semester-block">
            <label className="ap-semester-label">Дата початку</label>
            <input type="date" className="ap-semester-input"
              value={semesterDate}
              onChange={e => { setSemesterDate(e.target.value); setSemesterSaved(false); }}
            />
            <button className="ap-semester-btn" onClick={handleSaveSemester}>
              {semesterSaved ? "✓ Збережено" : "Зберегти"}
            </button>
            <div className="ap-semester-hint">Тижні 1/2 розраховуються від цієї дати</div>
          </div>
        </aside>

        {/* Main */}
        <main className="ap-main">
          <div className="ap-toolbar">
            <input className="ap-search"
              placeholder="Пошук за ім'ям, email, групою, кафедрою..."
              value={search} onChange={e => setSearch(e.target.value)} />
            {someSelected && (
              <div className="ap-bulk">
                <span className="ap-bulk-count">{selected.size} вибрано</span>
                <button className="ap-bulk-del" onClick={handleDeleteSelected} disabled={saving}>
                  🗑 Видалити вибраних
                </button>
                <button className="ap-bulk-clear" onClick={() => setSelected(new Set())}>
                  Скасувати вибір
                </button>
              </div>
            )}
            <button className="ap-btn-create" onClick={() => { setShowCreate(true); setError(""); }}>
              + Додати
            </button>
            <button className="ap-btn-import" onClick={() => { setShowImport(true); setImportRows([]); setImportResult(null); }}>
              📥 Імпорт Excel
            </button>
            <button className="ap-refresh" onClick={load} title="Оновити">↻</button>
          </div>

          {error   && <div className="ap-error">{error}</div>}
          {success && <div className="ap-success">{success}</div>}



          <div className="ap-table-wrap">
            {loading ? (
              <div className="ap-empty">Завантаження...</div>
            ) : (
              <table className="ap-table">
                <thead>
                  <tr>
                    <th className="ap-th-check">
                      <input type="checkbox" checked={allSelected} onChange={toggleSelectAll} />
                    </th>
                    <th>Ім'я</th>
                    <th>Email</th>
                    <th>Роль</th>
                    <th>Деталі</th>
                    <th>Теги</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {filtered.map(u => {
                    const isSelected = selected.has(u.user_id);
                    return (
                      <tr key={u.user_id} className={isSelected ? "row-selected" : ""}>
                        <td className="ap-td-check">
                          <input type="checkbox" checked={isSelected} onChange={() => toggleSelect(u.user_id)} />
                        </td>
                        <td>
                          <div className="ap-user-name">{u.full_name}</div>

                        </td>
                        <td className="ap-cell-secondary">{u.email}</td>
                        <td>
                          {u.roles?.map(r => (
                            <span key={r} className="ap-badge"
                              style={{ background: ROLE_COLOR[r], color: ROLE_TEXT[r] }}>
                              {ROLE_LABEL[r] || r}
                            </span>
                          ))}
                        </td>
                        <td className="ap-cell-secondary">
                          {u.group_name && <div>📚 {u.group_name}</div>}
                          {u.department && <div>🏛 {u.department}</div>}
                          {u.position   && <div>💼 {u.position}</div>}
                        </td>
                        <td>
                          <div style={{display:"flex",gap:4,flexWrap:"wrap"}}>
                            {(u.tags || []).map(t => (
                              <span key={t.id} style={{
                                fontSize:11,fontWeight:700,padding:"2px 8px",borderRadius:99,
                                background:t.color+"22",color:t.color,border:`1px solid ${t.color}44`,
                                whiteSpace:"nowrap",
                              }}>{t.name}</span>
                            ))}
                          </div>
                        </td>
                        <td>
                          <div className="ap-row-actions">
                            <button className="ap-btn-icon edit" onClick={() => openEdit(u)}>✏️</button>
                            {u.user_id !== user.userId && (
                              <button className="ap-btn-icon del" onClick={() => handleDelete(u)}>🗑</button>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                  {filtered.length === 0 && (
                    <tr><td colSpan={7} className="ap-empty">Нікого не знайдено</td></tr>
                  )}
                </tbody>
              </table>
            )}
          </div>
        </main>
      </div>

      {/* Edit modal */}
      {editing && (
        <div className="ap-modal-overlay">
          <div className="ap-modal">
            <div className="ap-modal-header">
              <div>
                <div className="ap-modal-title">Редагування</div>
                <div className="ap-modal-sub">{editing.full_name}</div>
              </div>
              <button className="ap-modal-close" onClick={() => setEditing(null)}>✕</button>
            </div>
            <div className="ap-modal-body">
              <div className="ap-section-title">Основна інформація</div>
              <div className="ap-field">
                <label>Повне ім'я</label>
                <input value={editForm.full_name}
                  onChange={e => setEditForm({...editForm, full_name: e.target.value})} />
              </div>
              <div className="ap-field">
                <label>Email</label>
                <input type="email" value={editForm.email}
                  onChange={e => setEditForm({...editForm, email: e.target.value})} />
              </div>

              {editing.roles?.includes("STU") && (
                <>
                  <div className="ap-section-title">Студент</div>
                  <div className="ap-field">
                    <label>Група</label>
                    <input value={editForm.group_name}
                      onChange={e => setEditForm({...editForm, group_name: e.target.value})}
                      placeholder="напр. ТВ-52мп" list="ap-groups-list" />
                    <datalist id="ap-groups-list">
                      {groups.map(g => <option key={g} value={g} />)}
                    </datalist>
                  </div>
                </>
              )}

              {editing.roles?.includes("TEA") && (
                <>
                  <div className="ap-section-title">Викладач</div>
                  <div className="ap-field">
                    <label>Кафедра</label>
                    <input value={editForm.department}
                      onChange={e => setEditForm({...editForm, department: e.target.value})} />
                  </div>
                  <div className="ap-field">
                    <label>Посада</label>
                    <input value={editForm.position}
                      onChange={e => setEditForm({...editForm, position: e.target.value})}
                      placeholder="напр. Доцент" />
                  </div>
                  <div className="ap-field">
                    <label>KPI Lecturer ID</label>
                    <input value={editForm.kpi_lecturer_id}
                      onChange={e => setEditForm({...editForm, kpi_lecturer_id: e.target.value})}
                      placeholder="залишіть порожнім для автоприв'язки" />
                  </div>

                  {/* Теги */}
                  {tags.length > 0 && (
                    <>
                      <div className="ap-section-title">Теги</div>
                      <div className="ap-tags-picker">
                        {tags.map(t => {
                          const on = editingTagIds.has(t.id);
                          return (
                            <button key={t.id}
                              className={`ap-tag-chip ${on ? "on" : ""}`}
                              style={{
                                borderColor: on ? t.color : "#E5E7EB",
                                background:  on ? t.color + "22" : "#F9FAFB",
                                color:       on ? t.color : "#374151",
                              }}
                              onClick={() => toggleEditTag(t.id)}>
                              <span style={{width:7,height:7,borderRadius:"50%",
                                background: on ? t.color : "#D1D5DB",display:"inline-block"}}/>
                              {t.name}
                              {on && <span style={{fontWeight:800}}>✓</span>}
                            </button>
                          );
                        })}
                      </div>
                    </>
                  )}
                </>
              )}

              {error && <div className="ap-error">{error}</div>}
            </div>
            <div className="ap-modal-footer">
              <button className="ap-btn-secondary" onClick={() => setEditing(null)}>Скасувати</button>
              <button className="ap-btn-primary" onClick={handleSave} disabled={saving}>
                {saving ? "Збереження..." : "Зберегти зміни"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Create modal */}
      {showCreate && (
        <div className="ap-modal-overlay">
          <div className="ap-modal">
            <div className="ap-modal-header">
              <div>
                <div className="ap-modal-title">Новий користувач</div>
                <div className="ap-modal-sub">Заповніть дані</div>
              </div>
              <button className="ap-modal-close" onClick={() => setShowCreate(false)}>✕</button>
            </div>
            <div className="ap-modal-body">
              <div className="ap-section-title">Роль</div>
              <div className="ap-role-tabs">
                {["STU","TEA"].map(r => (
                  <button key={r}
                    className={`ap-role-tab ${createForm.role === r ? "active" : ""}`}
                    onClick={() => setCreateForm({...createForm, role: r})}>
                    {ROLE_LABEL[r]}
                  </button>
                ))}
              </div>
              <div className="ap-section-title">Основне</div>
              <div className="ap-field">
                <label>Повне ім'я</label>
                <input value={createForm.full_name}
                  onChange={e => setCreateForm({...createForm, full_name: e.target.value})}
                  placeholder="Іваненко Іван Іванович" />
              </div>
              <div className="ap-field">
                <label>Email</label>
                <input type="email" value={createForm.email}
                  onChange={e => setCreateForm({...createForm, email: e.target.value})}
                  placeholder="user@example.com" />
              </div>
              <div className="ap-field">
                <label>Пароль</label>
                <input type="password" value={createForm.password}
                  onChange={e => setCreateForm({...createForm, password: e.target.value})}
                  placeholder="мін. 1 велика + 1 мала літера" />
              </div>
              {createForm.role === "STU" && (
                <>
                  <div className="ap-section-title">Студент</div>
                  <div className="ap-field">
                    <label>Група</label>
                    <input value={createForm.group_name}
                      onChange={e => setCreateForm({...createForm, group_name: e.target.value})}
                      placeholder="напр. ТВ-52мп" list="ap-groups-list" />
                  </div>
                </>
              )}
              {createForm.role === "TEA" && (
                <>
                  <div className="ap-section-title">Викладач</div>
                  <div className="ap-field">
                    <label>Кафедра</label>
                    <input value={createForm.department}
                      onChange={e => setCreateForm({...createForm, department: e.target.value})} />
                  </div>
                  <div className="ap-field">
                    <label>Посада</label>
                    <input value={createForm.position}
                      onChange={e => setCreateForm({...createForm, position: e.target.value})}
                      placeholder="напр. Доцент" />
                  </div>
                </>
              )}
              {error && <div className="ap-error">{error}</div>}
            </div>
            <div className="ap-modal-footer">
              <button className="ap-btn-secondary" onClick={() => setShowCreate(false)}>Скасувати</button>
              <button className="ap-btn-primary" onClick={handleCreate} disabled={creating}>
                {creating ? "Створення..." : "Створити"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Import modal */}
      {showImport && (
        <div className="ap-modal-overlay">
          <div className="ap-modal ap-modal-wide">
            <div className="ap-modal-header">
              <div>
                <div className="ap-modal-title">Імпорт з Excel</div>
                <div className="ap-modal-sub">Завантажте файл зі списком користувачів</div>
              </div>
              <button className="ap-modal-close" onClick={() => setShowImport(false)}>✕</button>
            </div>
            <div className="ap-modal-body">
              <div className="ap-import-hint">
                <div className="ap-hint-title">📋 Формат колонок</div>
                <div className="ap-hint-cols">
                  <div><b>ПІБ</b> — повне ім'я <i>(обов'язково)</i></div>
                  <div><b>Email</b> — email <i>(обов'язково)</i></div>
                  <div><b>Роль</b> — STU або TEA <i>(за замовч. STU)</i></div>
                  <div><b>Пароль</b> — якщо порожньо, буде <code>Temp1234</code></div>
                  <div><b>Група</b> — для студентів</div>
                  <div><b>Кафедра</b>, <b>Посада</b> — для викладачів</div>
                </div>
              </div>
              <input ref={fileRef} type="file" accept=".xlsx,.xls,.csv"
                className="ap-file-input" onChange={handleFileChange} />
              {importRows.length > 0 && !importResult && (
                <div className="ap-import-preview">
                  <div className="ap-preview-title">Знайдено {importRows.length} записів:</div>
                  <div className="ap-preview-list">
                    {importRows.slice(0, 8).map((r, i) => (
                      <div key={i} className="ap-preview-row">
                        <span className="ap-badge" style={{ background: ROLE_COLOR[r.role] || "#F3F4F6", color: ROLE_TEXT[r.role] || "#374151" }}>
                          {ROLE_LABEL[r.role] || r.role}
                        </span>
                        <span className="ap-preview-name">{r.full_name}</span>
                        <span className="ap-preview-detail">{r.email}</span>
                        {r.group_name && <span className="ap-preview-detail">📚 {r.group_name}</span>}
                        {r.department && <span className="ap-preview-detail">🏛 {r.department}</span>}
                      </div>
                    ))}
                    {importRows.length > 8 && <div className="ap-preview-more">... ще {importRows.length - 8} записів</div>}
                  </div>
                </div>
              )}
              {importResult && (
                <div className="ap-import-result">
                  {importResult.ok.length > 0 && <div className="ap-result-ok">✅ Створено: {importResult.ok.length} користувачів</div>}
                  {importResult.errors.length > 0 && (
                    <div className="ap-result-errors">
                      <div>❌ Помилки ({importResult.errors.length}):</div>
                      {importResult.errors.map((e, i) => (
                        <div key={i} className="ap-result-err-row"><b>{e.name}</b>: {e.reason}</div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
            <div className="ap-modal-footer">
              <button className="ap-btn-secondary" onClick={() => setShowImport(false)}>Закрити</button>
              {importRows.length > 0 && !importResult && (
                <button className="ap-btn-primary" onClick={handleImport} disabled={importing}>
                  {importing ? "Імпортується..." : `Імпортувати ${importRows.length} записів`}
                </button>
              )}
              {importResult && (
                <button className="ap-btn-secondary" onClick={() => { setImportRows([]); setImportResult(null); if(fileRef.current) fileRef.current.value=""; }}>
                  Завантажити інший файл
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Manage tags modal */}
      {showManageTags && (
        <div className="ap-modal-overlay" onClick={() => setShowManageTags(false)}>
          <div className="ap-modal" onClick={e => e.stopPropagation()}>
            <div className="ap-modal-header">
              <div>
                <div className="ap-modal-title">🏷️ Теги</div>
                <div className="ap-modal-sub">Створення та видалення тегів викладачів</div>
              </div>
              <button className="ap-modal-close" onClick={() => setShowManageTags(false)}>✕</button>
            </div>
            <div className="ap-modal-body">
              <div className="ap-section-title">Новий тег</div>
              <div style={{display:"flex",gap:8,alignItems:"center"}}>
                <input className="ap-search" style={{flex:1}}
                  placeholder="Назва тегу..."
                  value={newTagName}
                  onChange={e => setNewTagName(e.target.value)}
                  onKeyDown={e => e.key==="Enter" && handleCreateTag()}
                />
                <input type="color" value={newTagColor}
                  onChange={e => setNewTagColor(e.target.value)}
                  style={{width:38,height:38,border:"1.5px solid #E5E7EB",borderRadius:8,cursor:"pointer",padding:2}}
                />
                <button className="ap-btn-primary" onClick={handleCreateTag} disabled={tagLoading || !newTagName.trim()}>
                  {tagLoading ? "..." : "Додати"}
                </button>
              </div>

              <div className="ap-section-title" style={{marginTop:12}}>Всі теги</div>
              {tags.length === 0 && <div className="ap-empty" style={{padding:"12px 0"}}>Тегів ще немає</div>}
              <div style={{display:"flex",flexDirection:"column",gap:6}}>
                {tags.map(t => (
                  <div key={t.id} style={{
                    display:"flex",alignItems:"center",gap:10,
                    padding:"8px 12px",background:"#F9FAFB",borderRadius:8,
                  }}>
                    <span style={{width:12,height:12,borderRadius:"50%",background:t.color,flexShrink:0}}/>
                    <span style={{flex:1,fontSize:14,fontWeight:600,color:"#111827"}}>{t.name}</span>
                    <button className="ap-btn-icon del" onClick={() => handleDeleteTag(t.id)}>🗑</button>
                  </div>
                ))}
              </div>
            </div>
            <div className="ap-modal-footer">
              <button className="ap-btn-primary" onClick={() => setShowManageTags(false)}>Готово</button>
            </div>
          </div>
        </div>
      )}

    </div>
  );
}
