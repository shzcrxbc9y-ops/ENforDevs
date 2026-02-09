# Как выложить сайт в интернет (открыть в браузере)

Чтобы приложение «Английский для программистов» работало не только у вас на компьютере, а открывалось в браузере по ссылке у любого пользователя, его нужно **задеплоить** (разместить на сервере).

---

## Вариант 1: Render.com (бесплатно, просто)

1. **Зарегистрируйтесь** на [render.com](https://render.com) (можно через GitHub).

2. **Залейте код на GitHub:**
   - Создайте репозиторий на [github.com](https://github.com).
   - В папке проекта выполните в терминале:
   ```bash
   cd C:\Users\User\Desktop\til
   git init
   git add .
   git commit -m "First commit"
   git remote add origin https://github.com/ВАШ_ЛОГИН/ВАШ_РЕПОЗИТОРИЙ.git
   git push -u origin main
   ```

3. **Подключите проект к Render:**
   - В Render нажмите **New** → **Web Service**.
   - Подключите ваш GitHub-репозиторий и выберите его.
   - **Root Directory:** оставьте пустым или укажите папку, где лежат `app.py` и `requirements.txt`.
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `gunicorn -w 1 -b 0.0.0.0:$PORT app:app`
   - Нажмите **Create Web Service**.

4. После сборки Render выдаст ссылку вида `https://ваш-сервис.onrender.com` — это и есть ваш сайт в браузере.

5. **Важно:** в настройках сервиса добавьте переменную окружения **SECRET_KEY** (любая длинная случайная строка), иначе сессии будут небезопасны.

---

## Вариант 2: Railway

1. Зарегистрируйтесь на [railway.app](https://railway.app).
2. **New Project** → **Deploy from GitHub** → выберите репозиторий.
3. Railway сам подхватит Python и `requirements.txt`. Если не запустится, в настройках укажите:
   - **Start Command:** `gunicorn -w 1 -b 0.0.0.0:$PORT app:app`
4. Добавьте переменную **SECRET_KEY** в разделе Variables.
5. Сайт откроется по ссылке вида `https://ваш-проект.up.railway.app`.

---

## Вариант 3: PythonAnywhere

1. Зарегистрируйтесь на [pythonanywhere.com](https://www.pythonanywhere.com).
2. Залейте проект (через Git или загрузку файлов).
3. В разделе **Web** создайте веб-приложение, выберите **Manual configuration** и Python 3.
4. В **WSGI configuration file** укажите загрузку приложения из `app:app`.
5. Установите зависимости в консоли: `pip install -r requirements.txt`.
6. Добавьте **SECRET_KEY** в настройках (или в коде для теста).
7. Сайт будет доступен по адресу типа `ваш-логин.pythonanywhere.com`.

---

## Что нужно перед деплоем

- Код в репозитории (GitHub/GitLab).
- В корне проекта есть **requirements.txt** и **app.py**.
- Для продакшена в **requirements.txt** добавлен **gunicorn** (уже добавлен).
- Переменная окружения **SECRET_KEY** задана на хостинге (для сессий и паролей).

После деплоя любой человек сможет открыть ваш сайт в браузере по выданной ссылке.
