import { AuthProvider, useAuth } from "./context/AuthContext";
import Login from "./components/Login";
import Calendar from "./components/Calendar";
import AdminPanel from "./components/AdminPanel";
import "./App.css";

function AppContent() {
  const { user, loading } = useAuth();

  // Поки перевіряємо refresh token — показуємо лоадер, не логін
  if (loading) return (
    <div style={{
      display: "flex", alignItems: "center", justifyContent: "center",
      height: "100vh", flexDirection: "column", gap: 12,
      fontFamily: "Arial, sans-serif", color: "#6B7280",
    }}>
      <div style={{
        width: 36, height: 36, border: "3px solid #E5E7EB",
        borderTop: "3px solid #6366F1", borderRadius: "50%",
        animation: "spin 0.8s linear infinite",
      }} />
      <style>{`@keyframes spin { to { transform: rotate(360deg); } }`}</style>
      Завантаження...
    </div>
  );

  if (!user) return <Login onLogin={() => {}} />;
  if (user.roles?.includes("ADM")) return <AdminPanel />;
  return <Calendar />;
}

export default function App() {
  return (
    <AuthProvider>
      <AppContent />
    </AuthProvider>
  );
}
