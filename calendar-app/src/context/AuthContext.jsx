import { createContext, useContext, useState, useEffect, useRef, useCallback } from "react";
import axios from "axios";
import { prefetchSchedule } from "../services/api";

const AGG      = "http://localhost:8003";
const IDENTITY = "http://localhost:8000";
const AuthCtx  = createContext(null);

export function AuthProvider({ children }) {
  const [user,         setUser]         = useState(null);
  const [accessToken,  setAccessToken]  = useState(null); // в пам'яті, не в storage
  const [loading,      setLoading]      = useState(true);
  const refreshTimer = useRef(null);

  // Зберігаємо токен в пам'яті і ставимо заголовок для axios
  const applyToken = useCallback((token) => {
    setAccessToken(token);
    if (token) {
      axios.defaults.headers.common["Authorization"] = `Bearer ${token}`;
    } else {
      delete axios.defaults.headers.common["Authorization"];
    }
  }, []);

  // Плануємо оновлення токена за 1 хвилину до закінчення (14 хв після отримання)
  const scheduleRefresh = useCallback(() => {
    if (refreshTimer.current) clearTimeout(refreshTimer.current);
    refreshTimer.current = setTimeout(() => {
      refreshAccessToken();
    }, 14 * 60 * 1000); // 14 хвилин
  }, []);

  const refreshAccessToken = useCallback(async () => {
    try {
      const res = await axios.post(`${IDENTITY}/auth/refresh`, {}, { withCredentials: true });
      applyToken(res.data.access_token);
      setUser({
        userId:         res.data.user_id,
        fullName:       res.data.full_name,
        roles:          res.data.roles,
        groupName:      res.data.group_name,
        kpiLecturerId:  res.data.kpi_lecturer_id,
      });
      scheduleRefresh();
    } catch {
      // Refresh token протух — виходимо
      applyToken(null);
      setUser(null);
    }
  }, [applyToken, scheduleRefresh]);

  // При завантаженні — спробуємо відновити сесію по refresh token cookie
  useEffect(() => {
    refreshAccessToken().finally(() => setLoading(false));
    return () => { if (refreshTimer.current) clearTimeout(refreshTimer.current); };
  }, []);

  const login = async (email, password) => {
    const res = await axios.post(`${IDENTITY}/auth/login`,
      { email, password },
      { withCredentials: true }
    );
    const data = res.data;
    applyToken(data.access_token);
    const u = {
      userId:        data.user_id,
      fullName:      data.full_name,
      roles:         data.roles,
      groupName:     data.group_name,
      kpiLecturerId: data.kpi_lecturer_id,
    };
    setUser(u);
    scheduleRefresh();

    // Завантажуємо повний профіль (scheduleId тощо)
    try {
      const profile = await axios.get(`${AGG}/me/profile`,
        { params: { user_id: data.user_id } }
      );
      setUser(prev => ({
        ...prev,
        scheduleId:    profile.data.schedule_id,
        kpiLecturerId: profile.data.kpi_lecturer_id || prev.kpiLecturerId,
        groupName:     profile.data.group_name || prev.groupName,
      }));
    } catch(e) {
      // Навіть якщо профіль не завантажився — запускаємо prefetch з тим що є
    }

    // Прогріваємо кеш розкладу у фоні
    const sid = u.scheduleId;
    const isT = u.roles?.includes("TEA");
    if (sid) setTimeout(() => prefetchSchedule(sid, isT), 100);

    return u;
  };

  const logout = async () => {
    try { await axios.post(`${IDENTITY}/auth/logout`, {}, { withCredentials: true }); } catch {}
    if (refreshTimer.current) clearTimeout(refreshTimer.current);
    applyToken(null);
    setUser(null);
  };

  return (
    <AuthCtx.Provider value={{ user, accessToken, login, logout, loading }}>
      {children}
    </AuthCtx.Provider>
  );
}

export const useAuth = () => useContext(AuthCtx);
