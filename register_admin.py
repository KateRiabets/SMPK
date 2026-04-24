"""
Скрипт створення адміністратора.
Запуск: python register_admin.py
Адмін може бути створений ТІЛЬКИ через цей скрипт.
"""
import httpx

IDENTITY_URL = "http://localhost:8000"

def ask(prompt, secret=False):
    import getpass
    while True:
        val = (getpass.getpass if secret else input)(f"{prompt}: ").strip()
        if val: return val
        print("  Поле обов'язкове.")

def main():
    print("\n=== Реєстрація адміністратора ===")
    print("⚠️  Адмін має повний доступ до системи. Використовуйте обережно.\n")

    full_name = ask("Повне ім'я")
    email     = ask("Email")
    password  = ask("Пароль (мін. 1 велика + 1 мала літера)", secret=True)
    confirm   = ask("Підтвердіть пароль", secret=True)

    if password != confirm:
        print("\n❌ Паролі не співпадають.")
        return

    print(f"\nСтворюємо адміністратора через {IDENTITY_URL} ...")

    try:
        r = httpx.post(f"{IDENTITY_URL}/register", json={
            "full_name": full_name,
            "email":     email,
            "password":  password,
            "role_code": "ADM",
        }, timeout=10)
        data = r.json()

        if r.status_code == 200:
            print(f"\n✅ Адміністратора створено!")
            print(f"   user_id: {data.get('user_id')}")
            print(f"   email:   {email}")
            print(f"\n   Для входу використовуйте ці дані на http://localhost:3000")
        else:
            print(f"\n❌ Помилка {r.status_code}: {data.get('detail', data)}")

    except httpx.ConnectError:
        print(f"\n❌ Identity сервіс недоступний на {IDENTITY_URL}")
        print("   Запустіть Identity сервіс і спробуйте ще раз.")
    except Exception as e:
        print(f"\n❌ Помилка: {e}")
    print()

if __name__ == "__main__":
    main()
