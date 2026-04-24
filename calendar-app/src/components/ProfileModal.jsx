import { useState } from "react";
import axios from "axios";
import { useAuth } from "../context/AuthContext";
import "./ProfileModal.css";

const IDENTITY = "http://localhost:8000";
const AGG      = "http://localhost:8003";

export default function ProfileModal({ onClose }) {
  const { user, logout } = useAuth();

  const [tab, setTab]             = useState("password");
  const [googleConnected, setGoogleConnected] = useState(false);
  const [checkingGoogle, setCheckingGoogle]   = useState(false);
  const [oldPass, setOldPass]   = useState("");
  const [newPass, setNewPass]   = useState("");
  const [newPass2, setNewPass2] = useState("");
  const [saving,  setSaving]    = useState(false);
  const [success, setSuccess]   = useState("");
  const [error,   setError]     = useState("");

  const clear = () => { setError(""); setSuccess(""); };

  const checkGoogleStatus = async () => {
    setCheckingGoogle(true);
    try {
      const res = await axios.get(`${AGG}/google/status`);
      setGoogleConnected(res.data.connected);
    } catch { setGoogleConnected(false); }
    finally { setCheckingGoogle(false); }
  };

  // Перевіряємо статус при відкритті вкладки Google
  const switchTab = (t) => {
    setTab(t); clear();
    if (t === "google") checkGoogleStatus();
  };

  // ── Зміна пароля ──────────────────────────────────────
  const handleChangePassword = async () => {
    clear();
    if (!oldPass || !newPass || !newPass2) { setError("Заповніть всі поля"); return; }
    if (newPass !== newPass2)               { setError("Нові паролі не збігаються"); return; }
    if (newPass.length < 6)                 { setError("Мінімум 6 символів"); return; }
    if (!/[A-ZА-ЯІЇЄҐ]/.test(newPass))    { setError("Пароль має містити велику літеру"); return; }
    if (!/[a-zа-яіїєґ]/.test(newPass))    { setError("Пароль має містити малу літеру"); return; }

    setSaving(true);
    try {
      await axios.post(`${IDENTITY}/auth/change-password`, {
        user_id:      user.userId,
        old_password: oldPass,
        new_password: newPass,
      });
      setSuccess("Пароль успішно змінено!");
      setOldPass(""); setNewPass(""); setNewPass2("");
    } catch(e) {
      setError(e.response?.data?.detail || "Помилка при зміні пароля");
    } finally { setSaving(false); }
  };

  // ── Відключення Google Calendar ───────────────────────
  const handleDisconnectGoogle = async () => {
    if (!window.confirm("Відключити Google Calendar?")) return;
    setSaving(true); clear();
    try {
      await axios.delete(`${AGG}/google/disconnect`, { params: { user_id: user.userId } });
      setSuccess("Google Calendar відключено");
    } catch(e) {
      setError(e.response?.data?.detail || "Помилка");
    } finally { setSaving(false); }
  };

  const roleLabel = user?.roles?.includes("TEA") ? "Викладач"
                  : user?.roles?.includes("STU") ? "Студент" : "Адмін";

  return (
    <div className="pm-overlay">
      <div className="pm-modal" onClick={e => e.stopPropagation()}>

        {/* Header */}
        <div className="pm-header">
          <div className="pm-avatar">{(user?.fullName || "?")[0]}</div>
          <div className="pm-info">
            <div className="pm-name">{user?.fullName}</div>
            <div className="pm-role">{roleLabel}
              {user?.groupName && <span className="pm-group"> · {user.groupName}</span>}
            </div>
          </div>
          <button className="pm-close" onClick={onClose}>✕</button>
        </div>

        {/* Tabs */}
        <div className="pm-tabs">
          <button className={`pm-tab ${tab==="password"?"active":""}`}
            onClick={() => switchTab("password")}>
            🔑 Пароль
          </button>
          <button className={`pm-tab ${tab==="google"?"active":""}`}
            onClick={() => switchTab("google")}>
            🗓 Google Calendar
          </button>
        </div>

        <div className="pm-body">

          {/* Зміна пароля */}
          {tab === "password" && (
            <div className="pm-section">
              <div className="pm-field">
                <label>Поточний пароль</label>
                <input type="password" className="pm-input"
                  value={oldPass} onChange={e => setOldPass(e.target.value)}
                  placeholder="Введіть поточний пароль" />
              </div>
              <div className="pm-field">
                <label>Новий пароль</label>
                <input type="password" className="pm-input"
                  value={newPass} onChange={e => setNewPass(e.target.value)}
                  placeholder="Мін. 6 символів, велика + мала літера" />
              </div>
              <div className="pm-field">
                <label>Повторіть новий пароль</label>
                <input type="password" className="pm-input"
                  value={newPass2} onChange={e => setNewPass2(e.target.value)}
                  placeholder="Повторіть новий пароль" />
              </div>

              {error   && <div className="pm-error">{error}</div>}
              {success && <div className="pm-success">{success}</div>}

              <button className="pm-btn-primary" onClick={handleChangePassword} disabled={saving}>
                {saving ? "Збереження..." : "Змінити пароль"}
              </button>
            </div>
          )}

          {/* Google Calendar */}
          {tab === "google" && (
            <div className="pm-section">
              <div className="pm-google-info">
                <div className="pm-google-icon">🗓</div>
                <div>
                  <div className="pm-google-title">Google Calendar</div>
                  <div className="pm-google-sub">
                    Підключіть Google Calendar щоб бачити свої події в календарі кафедри
                  </div>
                </div>
              </div>

              {checkingGoogle && <div style={{color:"#9CA3AF",fontSize:13}}>Перевіряємо статус...</div>}
              {!checkingGoogle && (
                <div className="pm-google-status">
                  <span className={`pm-google-dot ${googleConnected?"connected":""}`} />
                  {googleConnected ? "Підключено" : "Не підключено"}
                </div>
              )}

              {error   && <div className="pm-error">{error}</div>}
              {success && <div className="pm-success">{success}</div>}

              {googleConnected && !checkingGoogle && (
                <button className="pm-btn-danger" onClick={handleDisconnectGoogle} disabled={saving}>
                  {saving ? "..." : "🔌 Відключити Google Calendar"}
                </button>
              )}
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="pm-footer">
          <button className="pm-btn-logout" onClick={logout}>
            Вийти з акаунту
          </button>
        </div>
      </div>
    </div>
  );
}
