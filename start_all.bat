@echo off
echo === Запуск всіх сервісів KPI Calendar ===

set ROOT=%~dp0
set VENV=%ROOT%venv\Scripts\activate.bat

:: Identity Service (:8000)
start "Identity Service :8000" cmd /k "call %VENV% && cd /d %ROOT% && python Identity.py"

:: Consultation Service (:8001)
start "Consultation Service :8001" cmd /k "call %VENV% && cd /d %ROOT% && python consultation_service.py"

:: Availability Service (:8002)
start "Availability Service :8002" cmd /k "call %VENV% && cd /d %ROOT% && python availability_service.py"

:: Aggregator (:8003)
start "Aggregator :8003" cmd /k "call %VENV% && cd /d %ROOT% && python aggregator.py"

:: Integration Service (:8004)
start "Integration Service :8004" cmd /k "call %VENV% && cd /d %ROOT%integrations && python integration.py"

:: Event Service (:8005)
start "Event Service :8005" cmd /k "call %VENV% && cd /d %ROOT% && python event_service.py"

:: Notification Service (:8006)
start "Notification Service :8006" cmd /k "call %VENV% && cd /d %ROOT% && python notification_service.py"

:: Frontend
start "Frontend :3000" cmd /k "cd /d %ROOT%calendar-app && npm start"

echo.
echo Всі сервіси запускаються...
echo Зачекай 10-15 секунд і відкрий http://localhost:3000
pause
