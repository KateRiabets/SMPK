"""
Автоматизовані тести системи управління подіями кафедри КПІ
Запуск: pytest test_system.py -v
Вимога: всі сервіси запущені (ports 8000-8006)
"""
import pytest
import httpx
import uuid
from datetime import datetime, timedelta

AGG  = "http://localhost:8003"
ID   = "http://localhost:8000"
CON  = "http://localhost:8001"
EVT  = "http://localhost:8005"
AVL  = "http://localhost:8002"
NOTF = "http://localhost:8006"

# ─── Хелпери ──────────────────────────────────────────────────────────────────
def uid(): return str(uuid.uuid4())

def register(role="STU", **kwargs):
    email = kwargs.get("email", f"test_{uid()[:8]}@test.ua")
    payload = {
        "full_name":  kwargs.get("full_name", "Тестовий Користувач"),
        "email":      email,
        "password":   "TestPass1",
        "role_code":  role,
        "group_name": kwargs.get("group_name"),
        "department": kwargs.get("department"),
        "position":   kwargs.get("position"),
    }
    r = httpx.post(f"{ID}/register", json=payload, timeout=10)
    assert r.status_code == 200, f"register failed: {r.text}"
    return r.json()["user_id"], email

def login(email, password="TestPass1"):
    r = httpx.post(f"{ID}/login", json={"email": email, "password": password}, timeout=10)
    assert r.status_code == 200, f"login failed: {r.text}"
    return r.json()["access_token"]

# ═══════════════════════════════════════════════════════════════════════════════
# 1. Identity Service — аутентифікація та управління користувачами
# ═══════════════════════════════════════════════════════════════════════════════
class TestIdentity:
    def test_register_student(self):
        """Реєстрація студента з групою"""
        user_id, email = register("STU", group_name="ТВ-52мп",
                                  full_name="Тест Студент Один")
        assert uuid.UUID(user_id)

    def test_register_teacher(self):
        """Реєстрація викладача з кафедрою і посадою"""
        user_id, email = register("TEA", department="Кафедра тестування",
                                  position="Доцент", full_name="Тест Викладач Один")
        assert uuid.UUID(user_id)

    def test_login_success(self):
        """Успішна авторизація"""
        _, email = register("STU", group_name="ТВ-41")
        token = login(email)
        assert len(token) > 10

    def test_login_wrong_password(self):
        """Авторизація з неправильним паролем"""
        _, email = register("STU", group_name="ТВ-41")
        r = httpx.post(f"{ID}/login", json={"email": email, "password": "Wrong123"}, timeout=10)
        assert r.status_code in (401, 400)

    def test_duplicate_email_rejected(self):
        """Реєстрація з вже існуючим email неможлива"""
        _, email = register("STU", group_name="ТВ-41")
        r = httpx.post(f"{ID}/register", json={
            "full_name": "Дублікат", "email": email,
            "password": "TestPass1", "role_code": "STU", "group_name": "ТВ-41",
        }, timeout=10)
        assert r.status_code in (400, 409)

    def test_get_profile(self):
        """Отримання профілю користувача"""
        user_id, _ = register("STU", group_name="ТВ-42", full_name="Профіль Тест")
        r = httpx.get(f"{ID}/users/{user_id}/profile", timeout=10)
        assert r.status_code == 200
        data = r.json()
        assert data["full_name"] == "Профіль Тест"
        assert data["group_name"] == "ТВ-42"

    def test_search_users_by_name(self):
        """Пошук користувача по імені"""
        unique = f"Унікальний{uid()[:6]}"
        user_id, _ = register("STU", full_name=unique, group_name="ТВ-41")
        r = httpx.get(f"{ID}/users/search", params={"q": unique}, timeout=10)
        assert r.status_code == 200
        results = r.json()
        assert any(u["user_id"] == user_id for u in results)

    def test_search_users_by_group(self):
        """Пошук користувача по групі"""
        group = f"ТВ-{uid()[:4]}"
        user_id, _ = register("STU", full_name="Груповий Студент", group_name=group)
        r = httpx.get(f"{ID}/users/search", params={"q": group}, timeout=10)
        assert r.status_code == 200
        assert any(u["user_id"] == user_id for u in r.json())

    def test_search_users_by_department(self):
        """Пошук викладача по кафедрі"""
        dept = f"Кафедра{uid()[:6]}"
        user_id, _ = register("TEA", department=dept, position="Доцент")
        r = httpx.get(f"{ID}/users/search", params={"q": dept}, timeout=10)
        assert r.status_code == 200
        assert any(u["user_id"] == user_id for u in r.json())

    def test_batch_names(self):
        """Пакетне отримання імен користувачів"""
        ids = []
        for i in range(3):
            uid_, _ = register("STU", full_name=f"Пакет{i}", group_name="ТВ-41")
            ids.append(uid_)
        r = httpx.post(f"{ID}/users/batch-names", json=ids, timeout=10)
        assert r.status_code == 200
        name_map = r.json()
        for id_ in ids:
            assert id_ in name_map

    def test_tags_crud(self):
        """Створення, отримання та видалення тегів"""
        tag_name = f"Тег_{uid()[:6]}"
        # Створити
        r = httpx.post(f"{ID}/tags", json={"name": tag_name, "color": "#FF5733"}, timeout=10)
        assert r.status_code == 200
        tag_id = r.json()["id"]
        # Отримати список
        r = httpx.get(f"{ID}/tags", timeout=10)
        assert any(t["id"] == tag_id for t in r.json())
        # Видалити
        r = httpx.delete(f"{ID}/tags/{tag_id}", timeout=10)
        assert r.status_code == 200

    def test_assign_tags_to_teacher(self):
        """Призначення тегів викладачу"""
        tea_id, _ = register("TEA", department="Тег Тест", position="Доцент")
        # Створити тег
        tag_name = f"ТегВикл_{uid()[:6]}"
        r = httpx.post(f"{ID}/tags", json={"name": tag_name, "color": "#6366F1"}, timeout=10)
        tag_id = r.json()["id"]
        # Призначити
        r = httpx.put(f"{ID}/teachers/{tea_id}/tags", json={"tag_ids": [tag_id]}, timeout=10)
        assert r.status_code == 200
        # Перевірити
        r = httpx.get(f"{ID}/teachers/{tea_id}/tags", timeout=10)
        assert any(t["id"] == tag_id for t in r.json())
        # Cleanup
        httpx.delete(f"{ID}/tags/{tag_id}", timeout=10)


# ═══════════════════════════════════════════════════════════════════════════════
# 2. Consultation Service — слоти і заявки
# ═══════════════════════════════════════════════════════════════════════════════
class TestConsultations:
    @pytest.fixture(autouse=True)
    def setup(self):
        self.tea_id, tea_email = register("TEA", department="Консультації Тест", position="Доцент")
        self.stu_id, stu_email = register("STU", group_name="ТВ-41", full_name="Студент Консульт")
        self.slot_start = (datetime.now() + timedelta(days=3)).replace(hour=18, minute=0, second=0, microsecond=0)
        self.slot_end   = self.slot_start + timedelta(hours=1)

    def create_slot(self):
        r = httpx.post(f"{CON}/slots/create", json={
            "teacher_user_id": self.tea_id,
            "start_time": self.slot_start.isoformat(),
            "end_time":   self.slot_end.isoformat(),
            "format":     "online",
            "location":   "https://meet.example.com",
        }, timeout=10)
        assert r.status_code == 200, f"create_slot failed: {r.text}"
        return r.json()["slot_id"]

    def test_create_slot(self):
        """Викладач створює слот консультації"""
        slot_id = self.create_slot()
        assert uuid.UUID(slot_id)

    def test_get_teacher_slots(self):
        """Отримання слотів викладача"""
        self.create_slot()
        r = httpx.get(f"{CON}/slots/teacher/{self.tea_id}", timeout=10)
        assert r.status_code == 200
        assert len(r.json()) >= 1

    def test_create_request(self):
        """Студент подає заявку на консультацію"""
        slot_id = self.create_slot()
        # Новий студент для кожного тесту щоб уникнути конфліктів
        stu2_id, _ = register("STU", group_name="ТВ-42", full_name="Студент Тест 2")
        r = httpx.post(f"{CON}/requests/create", json={
            "student_user_id": stu2_id,
            "slot_id":         slot_id,
            "topic":           "Тестова тема",
            "comment":         "Тестовий коментар",
            "force":           True,
        }, timeout=10)
        assert r.status_code == 200, r.text
        assert "request_id" in r.json()

    def test_duplicate_request_rejected(self):
        """Повторна заявка на той самий слот відхиляється"""
        slot_id = self.create_slot()
        payload = {"student_user_id": self.stu_id, "slot_id": slot_id, "topic": "Тема"}
        httpx.post(f"{CON}/requests/create", json=payload, timeout=10)
        r = httpx.post(f"{CON}/requests/create", json=payload, timeout=10)
        assert r.status_code in (400, 409)

    def test_approve_request(self):
        """Викладач підтверджує заявку"""
        slot_id = self.create_slot()
        fresh_stu, _ = register("STU", group_name="ТВ-42", full_name="Студент Тема апрув")
        req_r = httpx.post(f"{CON}/requests/create", json={
            "student_user_id": fresh_stu, "slot_id": slot_id, "topic": "Тема апрув", "force": True,
        }, timeout=10)
        req_id = req_r.json()["request_id"]
        r = httpx.patch(f"{CON}/requests/{req_id}/status",
                        params={"user_id": self.tea_id},
                        json={"status": "APPROVED"}, timeout=10)
        assert r.status_code == 200

    def test_reject_request(self):
        """Викладач відхиляє заявку"""
        slot_id = self.create_slot()
        fresh_stu, _ = register("STU", group_name="ТВ-42", full_name="Студент Тема реджект")
        req_r = httpx.post(f"{CON}/requests/create", json={
            "student_user_id": fresh_stu, "slot_id": slot_id, "topic": "Тема реджект", "force": True,
        }, timeout=10)
        req_id = req_r.json()["request_id"]
        r = httpx.patch(f"{CON}/requests/{req_id}/status",
                        params={"user_id": self.tea_id},
                        json={"status": "REJECTED"}, timeout=10)
        assert r.status_code == 200

    def test_student_requests_list(self):
        """Студент отримує список своїх заявок"""
        slot_id = self.create_slot()
        fresh_stu, _ = register("STU", group_name="ТВ-42", full_name="Студент Ліст")
        httpx.post(f"{CON}/requests/create", json={
            "student_user_id": fresh_stu, "slot_id": slot_id, "topic": "Тема", "force": True,
        }, timeout=10)
        r = httpx.get(f"{CON}/requests/student/{fresh_stu}", timeout=10)
        assert r.status_code == 200
        requests = r.json()
        assert len(requests) >= 1
        assert "teacher_name" in requests[0]
        assert "slot_start" in requests[0]

    def test_cancel_request(self):
        """Студент скасовує заявку зі статусом PENDING"""
        slot_id = self.create_slot()
        fresh_stu, _ = register("STU", group_name="ТВ-42", full_name="Студент Тема скасування")
        req_r = httpx.post(f"{CON}/requests/create", json={
            "student_user_id": fresh_stu, "slot_id": slot_id, "topic": "Тема скасування", "force": True,
        }, timeout=10)
        req_id = req_r.json()["request_id"]
        r = httpx.patch(f"{CON}/requests/{req_id}/status",
                        params={"user_id": self.stu_id},
                        json={"status": "CANCELLED"}, timeout=10)
        assert r.status_code == 200


# ═══════════════════════════════════════════════════════════════════════════════
# 3. Event Service — події та RSVP
# ═══════════════════════════════════════════════════════════════════════════════
class TestEvents:
    @pytest.fixture(autouse=True)
    def setup(self):
        self.tea_id, _ = register("TEA", department="Подія Тест", position="Доцент")
        self.stu_id, _ = register("STU", group_name="ТВ-41")
        self.start = (datetime.now() + timedelta(days=5)).replace(hour=14, minute=0, second=0, microsecond=0)
        self.end   = self.start + timedelta(hours=2)

    def create_event(self, invitees=None):
        r = httpx.post(f"{EVT}/events", json={
            "title":       "Тестова подія",
            "description": "Опис тестової події",
            "event_type":  "ANNOUNCEMENT",
            "start_time":  self.start.isoformat(),
            "end_time":    self.end.isoformat(),
            "format":      "online",
            "created_by":  self.tea_id,
            "invite":      {"user_ids": invitees or [], "groups": [], "departments": []},
        }, timeout=10)
        assert r.status_code == 200, f"create_event failed: {r.text}"
        return r.json()["event_id"]

    def test_create_event(self):
        """Викладач створює подію"""
        event_id = self.create_event()
        assert uuid.UUID(event_id)

    def test_create_event_with_invitees(self):
        """Подія з запрошеними"""
        event_id = self.create_event(invitees=[self.stu_id])
        r = httpx.get(f"{EVT}/events/{event_id}/participants", timeout=10)
        assert r.status_code == 200
        parts = r.json()
        assert any(p["user_id"] == self.stu_id for p in parts)

    def test_rsvp_accepted(self):
        """Запрошений підтверджує участь"""
        event_id = self.create_event(invitees=[self.stu_id])
        r = httpx.post(f"{EVT}/events/{event_id}/rsvp",
                       json={"user_id": self.stu_id, "status": "ACCEPTED"}, timeout=10)
        assert r.status_code == 200

    def test_rsvp_declined(self):
        """Запрошений відхиляє участь"""
        event_id = self.create_event(invitees=[self.stu_id])
        r = httpx.post(f"{EVT}/events/{event_id}/rsvp",
                       json={"user_id": self.stu_id, "status": "DECLINED"}, timeout=10)
        assert r.status_code == 200

    def test_get_events_for_user(self):
        """Отримання подій користувача"""
        event_id = self.create_event(invitees=[self.stu_id])
        r = httpx.get(f"{EVT}/events", params={
            "user_id":   self.stu_id,
            "date_from": self.start.isoformat(),
            "date_to":   self.end.isoformat(),
        }, timeout=10)
        assert r.status_code == 200
        assert any(e["event_id"] == event_id for e in r.json())

    def test_update_event(self):
        """Автор оновлює подію"""
        event_id = self.create_event()
        r = httpx.patch(f"{EVT}/events/{event_id}",
                        params={"user_id": self.tea_id},
                        json={"title": "Оновлена назва"}, timeout=10)
        assert r.status_code == 200

    def test_delete_event(self):
        """Автор видаляє подію"""
        event_id = self.create_event()
        r = httpx.delete(f"{EVT}/events/{event_id}",
                         params={"user_id": self.tea_id}, timeout=10)
        assert r.status_code == 200

    def test_non_author_cannot_delete(self):
        """Не-автор не може видалити подію"""
        event_id = self.create_event()
        r = httpx.delete(f"{EVT}/events/{event_id}",
                         params={"user_id": self.stu_id}, timeout=10)
        assert r.status_code in (403, 404)


# ═══════════════════════════════════════════════════════════════════════════════
# 4. Notification Service
# ═══════════════════════════════════════════════════════════════════════════════
class TestNotifications:
    @pytest.fixture(autouse=True)
    def setup(self):
        self.user_id, _ = register("STU", group_name="ТВ-41")

    def send_notif(self, type_="test"):
        return httpx.post(f"{NOTF}/notifications", json={
            "user_id":   self.user_id,
            "type":      type_,
            "title":     "Тестове повідомлення",
            "body":      "Текст тестового повідомлення",
        }, timeout=10)

    def test_send_notification(self):
        """Надсилання нотифікації"""
        r = self.send_notif()
        assert r.status_code == 200

    def test_get_notification_count(self):
        """Отримання кількості непрочитаних"""
        self.send_notif()
        r = httpx.get(f"{NOTF}/notifications/count", params={"user_id": self.user_id}, timeout=10)
        assert r.status_code == 200
        assert r.json()["count"] >= 1

    def test_get_unread_notifications(self):
        """Отримання непрочитаних нотифікацій"""
        self.send_notif("consultation_approved")
        r = httpx.get(f"{NOTF}/notifications/unread", params={"user_id": self.user_id}, timeout=10)
        assert r.status_code == 200
        assert len(r.json()) >= 1

    def test_mark_as_read(self):
        """Позначення нотифікацій як прочитаних"""
        self.send_notif()
        r = httpx.patch(f"{NOTF}/notifications/read", params={"user_id": self.user_id}, timeout=10)
        assert r.status_code == 200
        r2 = httpx.get(f"{NOTF}/notifications/count", params={"user_id": self.user_id}, timeout=10)
        assert r2.json()["count"] == 0


# ═══════════════════════════════════════════════════════════════════════════════
# 5. Aggregator — інтеграційні тести
# ═══════════════════════════════════════════════════════════════════════════════
class TestAggregator:
    @pytest.fixture(autouse=True)
    def setup(self):
        self.tea_id, _ = register("TEA", department="Агрегатор Тест", position="Доцент")
        self.stu_id, _ = register("STU", group_name="ТВ-42", full_name="Агрегатор Студент")

    def test_search_through_aggregator(self):
        """Пошук через агрегатор"""
        r = httpx.get(f"{AGG}/users/search",
                      params={"q": "Агрегатор", "user_id": self.tea_id}, timeout=10)
        assert r.status_code == 200

    def test_batch_names_through_aggregator(self):
        """batch-names через агрегатор"""
        r = httpx.post(f"{AGG}/users/batch-names",
                       json=[self.tea_id, self.stu_id], timeout=10)
        assert r.status_code == 200
        data = r.json()
        assert self.tea_id in data
        assert self.stu_id in data

    def test_tags_through_aggregator(self):
        """Теги через агрегатор"""
        r = httpx.get(f"{AGG}/tags", params={"admin_id": self.tea_id}, timeout=10)
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_full_consultation_flow(self):
        """E2E: повний цикл консультації через агрегатор"""
        # 1. Створити слот
        start = (datetime.now() + timedelta(days=7)).replace(hour=18, minute=0, second=0, microsecond=0)
        slot_r = httpx.post(f"{CON}/slots/create", json={
            "teacher_user_id": self.tea_id,
            "start_time": start.isoformat(),
            "end_time":   (start + timedelta(hours=1)).isoformat(),
            "format": "online",
        }, timeout=10)
        assert slot_r.status_code == 200
        slot_id = slot_r.json()["slot_id"]

        # 2. Свіжий студент щоб уникнути конфліктів
        e2e_stu, _ = register("STU", group_name="ТВ-43", full_name="E2E Студент")
        req_r = httpx.post(f"{CON}/requests/create", json={
            "student_user_id": e2e_stu,
            "slot_id": slot_id,
            "topic": "E2E тест",
            "force": True,
        }, timeout=10)
        assert req_r.status_code == 200
        req_id = req_r.json()["request_id"]

        # 3. Викладач підтверджує
        appr_r = httpx.patch(f"{CON}/requests/{req_id}/status",
                             params={"user_id": self.tea_id},
                             json={"status": "APPROVED"}, timeout=15)
        assert appr_r.status_code == 200

        # 4. Перевіряємо що студент бачить заявку
        list_r = httpx.get(f"{AGG}/consultations/requests/student/{e2e_stu}", timeout=10)
        assert list_r.status_code == 200
        reqs = list_r.json()
        assert any(r["request_id"] == req_id for r in reqs)
        approved = next(r for r in reqs if r["request_id"] == req_id)
        assert approved["status"] == "APPROVED"
        assert approved["teacher_name"] != "Викладач"  # ім'я завантажилось
