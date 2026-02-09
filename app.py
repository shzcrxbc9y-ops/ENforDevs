import os
import sys
import subprocess
import tempfile
import sqlite3
from functools import wraps
from flask import Flask, request, jsonify, render_template, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', os.urandom(24).hex())
app.config['DATABASE'] = os.path.join(os.path.dirname(__file__), 'app.db')
app.config['ADMIN_USERNAMES'] = [x.strip() for x in os.environ.get('ADMIN_USERNAMES', 'nurbol').split(',') if x.strip()]


@app.context_processor
def inject_settings():
    """Передать тему и язык в шаблоны"""
    if session.get('user_id'):
        s = get_user_settings(session['user_id'])
        return {'user_theme': s.get('theme', 'light'), 'user_lang': s.get('lang', 'ru')}
    return {'user_theme': 'light', 'user_lang': 'ru'}


def get_db():
    db = sqlite3.connect(app.config['DATABASE'])
    db.row_factory = sqlite3.Row
    return db


def init_db():
    db = get_db()
    db.executescript('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS words (
            id INTEGER PRIMARY KEY,
            user_id INTEGER,
            word TEXT NOT NULL,
            translation TEXT NOT NULL,
            example TEXT,
            topic TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS progress (
            id INTEGER PRIMARY KEY,
            user_id INTEGER,
            lesson_id TEXT,
            completed INTEGER DEFAULT 0,
            score INTEGER,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS forum_topics (
            id INTEGER PRIMARY KEY,
            category TEXT NOT NULL,
            title TEXT NOT NULL,
            body TEXT,
            user_id INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS forum_replies (
            id INTEGER PRIMARY KEY,
            topic_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            body TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (topic_id) REFERENCES forum_topics(id),
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS login_log (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL,
            username TEXT NOT NULL,
            ip TEXT,
            user_agent TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
    ''')
    try:
        db.execute('ALTER TABLE users ADD COLUMN is_admin INTEGER DEFAULT 0')
        db.commit()
    except sqlite3.OperationalError:
        pass
    # Пользователь nurbol по умолчанию — админ (создать, если нет)
    try:
        cur = db.execute('SELECT id FROM users WHERE username = ?', ('nurbol',))
        if cur.fetchone() is None:
            db.execute(
                'INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)',
                ('nurbol', generate_password_hash('nurbol'))
            )
            db.commit()
        else:
            db.execute('UPDATE users SET is_admin = 1 WHERE username = ?', ('nurbol',))
            db.commit()
    except Exception:
        pass
    # Если нет ни одного админа — сделать первого пользователя админом
    try:
        n = db.execute('SELECT COUNT(*) FROM users WHERE COALESCE(is_admin, 0) = 1').fetchone()[0]
        if n == 0:
            db.execute('UPDATE users SET is_admin = 1 WHERE id = (SELECT id FROM users ORDER BY id ASC LIMIT 1)')
            db.commit()
    except Exception:
        pass
    for col, default in [
        ('display_name', ''),
        ('email', ''),
        ('theme', 'light'),
        ('lang', 'ru'),
        ('notify', '1'),
    ]:
        try:
            if col == 'notify':
                db.execute('ALTER TABLE users ADD COLUMN notify INTEGER DEFAULT 1')
            elif col == 'theme' or col == 'lang':
                db.execute('ALTER TABLE users ADD COLUMN ' + col + ' TEXT DEFAULT \'' + default + '\'')
            else:
                db.execute('ALTER TABLE users ADD COLUMN ' + col + ' TEXT DEFAULT \'\'')
            db.commit()
        except sqlite3.OperationalError:
            pass
    db.close()


def get_user_stats(user_id):
    """Получить статистику пользователя"""
    db = get_db()
    words_count = db.execute('SELECT COUNT(*) FROM words WHERE user_id = ?', (user_id,)).fetchone()[0]
    progress = db.execute(
        'SELECT COUNT(*) FROM progress WHERE user_id = ? AND completed = 1',
        (user_id,)
    ).fetchone()[0]
    topics_count = db.execute('SELECT COUNT(*) FROM forum_topics WHERE user_id = ?', (user_id,)).fetchone()[0]
    replies_count = db.execute('SELECT COUNT(*) FROM forum_replies WHERE user_id = ?', (user_id,)).fetchone()[0]
    db.close()
    return {
        'words': words_count,
        'lessons_completed': progress,
        'forum_topics': topics_count,
        'forum_replies': replies_count,
    }


def get_user_settings(user_id):
    """Настройки пользователя (могут отсутствовать в старых БД)"""
    db = get_db()
    try:
        row = db.execute(
            'SELECT display_name, email, theme, lang, notify FROM users WHERE id = ?',
            (user_id,)
        ).fetchone()
    except sqlite3.OperationalError:
        db.close()
        return {'display_name': '', 'email': '', 'theme': 'light', 'lang': 'ru', 'notify': 1}
    db.close()
    if not row:
        return {'display_name': '', 'email': '', 'theme': 'light', 'lang': 'ru', 'notify': 1}
    return {
        'display_name': row[0] or '',
        'email': row[1] or '',
        'theme': row[2] or 'light',
        'lang': row[3] or 'ru',
        'notify': 1 if (row[4] is None or row[4]) else 0,
    }


def get_user_profile(user_id):
    """Профиль: пользователь + последний вход"""
    db = get_db()
    try:
        user = db.execute(
            'SELECT id, username, created_at, COALESCE(is_admin, 0) as is_admin, '
            'COALESCE(display_name, \'\') as display_name, COALESCE(email, \'\') as email FROM users WHERE id = ?',
            (user_id,)
        ).fetchone()
    except sqlite3.OperationalError:
        user = db.execute(
            'SELECT id, username, created_at, COALESCE(is_admin, 0) as is_admin FROM users WHERE id = ?',
            (user_id,)
        ).fetchone()
        if user:
            user = dict(user)
            user['display_name'] = ''
            user['email'] = ''
        else:
            user = None
    if user and not isinstance(user, dict):
        user = dict(user)
    if not user:
        db.close()
        return None, None
    last_login = db.execute(
        'SELECT created_at, ip FROM login_log WHERE user_id = ? ORDER BY id DESC LIMIT 1',
        (user_id,)
    ).fetchone()
    db.close()
    return dict(user), dict(last_login) if last_login else None


def log_login(user_id, username):
    """Записать вход в login_log"""
    db = get_db()
    ip = request.remote_addr or ''
    ua = request.user_agent.string[:500] if request.user_agent else ''
    db.execute(
        'INSERT INTO login_log (user_id, username, ip, user_agent) VALUES (?, ?, ?, ?)',
        (user_id, username, ip, ua)
    )
    db.commit()
    db.close()


@app.route('/')
def index():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    stats = get_user_stats(session['user_id'])
    progress_pct = min(100, stats['lessons_completed'] * 5)
    return render_template('index.html', stats=stats, progress_pct=progress_pct)


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        if not username or not password:
            flash('Заполните все поля', 'error')
            return render_template('login.html')
        db = get_db()
        user = db.execute('SELECT id, password_hash, COALESCE(is_admin, 0) as is_admin FROM users WHERE username = ?', (username,)).fetchone()
        db.close()
        if user and (check_password_hash(user['password_hash'], password) or user['password_hash'] == password):
            session['user_id'] = user['id']
            session['username'] = username
            session['is_admin'] = bool(user['is_admin']) or (username in app.config.get('ADMIN_USERNAMES', []))
            log_login(user['id'], username)
            flash('Добро пожаловать!', 'success')
            return redirect(url_for('index'))
        flash('Неверный логин или пароль', 'error')
    return render_template('login.html')


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        if not username or not password:
            flash('Заполните все поля', 'error')
            return render_template('register.html')
        if len(username) < 3:
            flash('Логин минимум 3 символа', 'error')
            return render_template('register.html')
        if len(password) < 4:
            flash('Пароль минимум 4 символа', 'error')
            return render_template('register.html')
        db = get_db()
        try:
            db.execute(
                'INSERT INTO users (username, password_hash) VALUES (?, ?)',
                (username, generate_password_hash(password))
            )
            db.commit()
            user = db.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()
            uid = user['id']
            db.close()
            session['user_id'] = uid
            session['username'] = username
            session['is_admin'] = username in app.config.get('ADMIN_USERNAMES', [])
            log_login(uid, username)
            flash('Регистрация успешна!', 'success')
            return redirect(url_for('index'))
        except sqlite3.IntegrityError:
            db.close()
            flash('Пользователь уже существует', 'error')
    return render_template('register.html')


@app.route('/logout')
def logout():
    session.clear()
    flash('Вы вышли из аккаунта', 'info')
    return redirect(url_for('login'))


@app.route('/english')
def english():
    return render_template('english.html')


@app.route('/python')
def python():
    from lessons_data import get_python_lessons
    return render_template('python.html', lessons=get_python_lessons())


@app.route('/dictionary', methods=['GET', 'POST'])
def dictionary():
    if 'user_id' not in session:
        flash('Войдите для доступа к словарю', 'info')
        return redirect(url_for('login'))
    if request.method == 'POST':
        word = request.form.get('word', '').strip()
        translation = request.form.get('translation', '').strip()
        if word and translation:
            db = get_db()
            db.execute(
                'INSERT INTO words (user_id, word, translation, example, topic) VALUES (?, ?, ?, ?, ?)',
                (session['user_id'], word, translation,
                 request.form.get('example', '').strip(),
                 request.form.get('topic', '').strip())
            )
            db.commit()
            db.close()
            flash('Слово добавлено', 'success')
        return redirect(url_for('dictionary'))
    db = get_db()
    words = db.execute(
        'SELECT * FROM words WHERE user_id = ? ORDER BY id DESC',
        (session['user_id'],)
    ).fetchall()
    db.close()
    from lessons_data import get_course_dictionary
    return render_template('dictionary.html', words=words, course_sections=get_course_dictionary())


@app.route('/dictionary/delete/<int:word_id>', methods=['POST'])
def delete_word(word_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))
    db = get_db()
    db.execute('DELETE FROM words WHERE id = ? AND user_id = ?', (word_id, session['user_id']))
    db.commit()
    db.close()
    flash('Слово удалено', 'success')
    return redirect(url_for('dictionary'))


@app.route('/training')
def training():
    from lessons_data import get_training_sources
    return render_template('training.html', sources=get_training_sources())


@app.route('/api/training/words')
def api_training_words():
    """Слова для тренировки: ?source=all|a1-1|python1|..."""
    from lessons_data import get_words_for_training
    source = request.args.get('source', 'all')
    words = get_words_for_training(source if source else 'all')
    import random
    random.shuffle(words)
    return jsonify(words)


FORUM_CATEGORIES = [
    ('english', 'Английский — слова, грамматика, произношение'),
    ('python', 'Python — код, задачи, термины'),
    ('general', 'Общее — опыт, советы, оффтоп'),
]


@app.route('/forum')
def forum():
    """Список тем форума"""
    category = request.args.get('category', '')
    db = get_db()
    q = '''
        SELECT t.id, t.category, t.title, t.body, t.user_id, t.created_at,
               u.username,
               (SELECT COUNT(*) FROM forum_replies r WHERE r.topic_id = t.id) AS reply_count
        FROM forum_topics t
        JOIN users u ON u.id = t.user_id
        ORDER BY t.created_at DESC
    '''
    params = ()
    if category and category in [c[0] for c in FORUM_CATEGORIES]:
        q = '''
            SELECT t.id, t.category, t.title, t.body, t.user_id, t.created_at,
                   u.username,
                   (SELECT COUNT(*) FROM forum_replies r WHERE r.topic_id = t.id) AS reply_count
            FROM forum_topics t
            JOIN users u ON u.id = t.user_id
            WHERE t.category = ?
            ORDER BY t.created_at DESC
        '''
        params = (category,)
    topics = db.execute(q, params).fetchall()
    db.close()
    category_names = {c[0]: c[1].split(' — ')[0] for c in FORUM_CATEGORIES}
    return render_template('forum.html', topics=topics, categories=FORUM_CATEGORIES, category_names=category_names, current_category=category)


@app.route('/forum/topic/<int:topic_id>')
def forum_topic(topic_id):
    """Просмотр темы и ответов"""
    db = get_db()
    topic = db.execute('''
        SELECT t.id, t.category, t.title, t.body, t.user_id, t.created_at, u.username
        FROM forum_topics t JOIN users u ON u.id = t.user_id
        WHERE t.id = ?
    ''', (topic_id,)).fetchone()
    if not topic:
        db.close()
        flash('Тема не найдена', 'error')
        return redirect(url_for('forum'))
    replies = db.execute('''
        SELECT r.id, r.body, r.created_at, u.username
        FROM forum_replies r JOIN users u ON u.id = r.user_id
        WHERE r.topic_id = ? ORDER BY r.created_at ASC
    ''', (topic_id,)).fetchall()
    db.close()
    category_names = {c[0]: c[1].split(' — ')[0] for c in FORUM_CATEGORIES}
    return render_template('forum_topic.html', topic=topic, replies=replies, categories=FORUM_CATEGORIES, category_names=category_names)


@app.route('/forum/new', methods=['GET', 'POST'])
def forum_new():
    """Создать новую тему"""
    if 'user_id' not in session:
        flash('Войдите, чтобы создавать темы', 'info')
        return redirect(url_for('login'))
    if request.method == 'POST':
        category = request.form.get('category', 'general').strip()
        title = request.form.get('title', '').strip()
        body = request.form.get('body', '').strip()
        if not title:
            flash('Укажите заголовок', 'error')
            return render_template('forum_new.html', categories=FORUM_CATEGORIES)
        if category not in [c[0] for c in FORUM_CATEGORIES]:
            category = 'general'
        db = get_db()
        db.execute(
            'INSERT INTO forum_topics (category, title, body, user_id) VALUES (?, ?, ?, ?)',
            (category, title, body, session['user_id'])
        )
        db.commit()
        tid = db.execute('SELECT last_insert_rowid()').fetchone()[0]
        db.close()
        flash('Тема создана', 'success')
        return redirect(url_for('forum_topic', topic_id=tid))
    return render_template('forum_new.html', categories=FORUM_CATEGORIES)


@app.route('/forum/topic/<int:topic_id>/reply', methods=['POST'])
def forum_reply(topic_id):
    """Ответ в теме"""
    if 'user_id' not in session:
        flash('Войдите, чтобы отвечать', 'info')
        return redirect(url_for('login'))
    body = request.form.get('body', '').strip()
    if not body:
        flash('Напишите текст ответа', 'error')
        return redirect(url_for('forum_topic', topic_id=topic_id))
    db = get_db()
    exists = db.execute('SELECT id FROM forum_topics WHERE id = ?', (topic_id,)).fetchone()
    if not exists:
        db.close()
        flash('Тема не найдена', 'error')
        return redirect(url_for('forum'))
    db.execute(
        'INSERT INTO forum_replies (topic_id, user_id, body) VALUES (?, ?, ?)',
        (topic_id, session['user_id'], body)
    )
    db.commit()
    db.close()
    flash('Ответ добавлен', 'success')
    return redirect(url_for('forum_topic', topic_id=topic_id))


@app.route('/profile')
def profile():
    if 'user_id' not in session:
        flash('Войдите в аккаунт', 'info')
        return redirect(url_for('login'))
    user_info, last_login = get_user_profile(session['user_id'])
    user_info = user_info or {}
    last_login = last_login or {}
    stats = get_user_stats(session['user_id'])
    progress_pct = min(100, stats['lessons_completed'] * 5) if stats.get('lessons_completed') else 0
    return render_template('profile.html', stats=stats, user_info=user_info, last_login=last_login, progress_pct=progress_pct)


@app.route('/settings', methods=['GET', 'POST'])
def settings():
    if 'user_id' not in session:
        flash('Войдите в аккаунт', 'info')
        return redirect(url_for('login'))
    uid = session['user_id']
    if request.method == 'POST':
        if request.form.get('action') == 'password':
            current = request.form.get('current_password', '')
            new_pass = request.form.get('new_password', '')
            confirm = request.form.get('confirm_password', '')
            if not current or not new_pass or not confirm:
                flash('Заполните все поля смены пароля', 'error')
            elif new_pass != confirm:
                flash('Новый пароль и подтверждение не совпадают', 'error')
            elif len(new_pass) < 4:
                flash('Пароль минимум 4 символа', 'error')
            else:
                db = get_db()
                user = db.execute('SELECT password_hash FROM users WHERE id = ?', (uid,)).fetchone()
                db.close()
                if user and (check_password_hash(user['password_hash'], current) or user['password_hash'] == current):
                    db = get_db()
                    db.execute('UPDATE users SET password_hash = ? WHERE id = ?', (generate_password_hash(new_pass), uid))
                    db.commit()
                    db.close()
                    flash('Пароль изменён', 'success')
                else:
                    flash('Неверный текущий пароль', 'error')
        elif request.form.get('action') == 'profile':
            display_name = request.form.get('display_name', '').strip()[:100]
            email = request.form.get('email', '').strip()[:255]
            try:
                db = get_db()
                db.execute('UPDATE users SET display_name = ?, email = ? WHERE id = ?', (display_name, email, uid))
                db.commit()
                db.close()
                flash('Профиль обновлён', 'success')
            except sqlite3.OperationalError:
                flash('Сохранение не удалось', 'error')
        elif request.form.get('action') == 'appearance':
            theme = request.form.get('theme', 'light').strip()
            lang = request.form.get('lang', 'ru').strip()
            if theme not in ('light', 'dark', 'auto'):
                theme = 'light'
            if lang not in ('ru', 'en'):
                lang = 'ru'
            try:
                db = get_db()
                db.execute('UPDATE users SET theme = ?, lang = ? WHERE id = ?', (theme, lang, uid))
                db.commit()
                db.close()
                session['theme'] = theme
                session['lang'] = lang
                flash('Настройки отображения сохранены', 'success')
            except sqlite3.OperationalError:
                flash('Сохранение не удалось', 'error')
        elif request.form.get('action') == 'notify':
            notify = 1 if request.form.get('notify') else 0
            try:
                db = get_db()
                db.execute('UPDATE users SET notify = ? WHERE id = ?', (notify, uid))
                db.commit()
                db.close()
                flash('Уведомления обновлены', 'success')
            except sqlite3.OperationalError:
                flash('Сохранение не удалось', 'error')
        else:
            flash('Настройки сохранены', 'success')
        return redirect(url_for('settings'))
    sett = get_user_settings(uid)
    return render_template('settings.html', settings=sett)


def admin_required(f):
    @wraps(f)
    def inner(*args, **kwargs):
        if 'user_id' not in session:
            flash('Войдите в аккаунт', 'info')
            return redirect(url_for('login'))
        if not session.get('is_admin'):
            flash('Доступ только для администратора', 'error')
            return redirect(url_for('index'))
        return f(*args, **kwargs)
    return inner


@app.route('/admin')
@admin_required
def admin():
    """Админ-панель: общая статистика и последние входы"""
    db = get_db()
    total_users = db.execute('SELECT COUNT(*) FROM users').fetchone()[0]
    total_logins = db.execute('SELECT COUNT(*) FROM login_log').fetchone()[0]
    logins_today = db.execute(
        "SELECT COUNT(*) FROM login_log WHERE date(created_at) = date('now', 'localtime')"
    ).fetchone()[0]
    recent_logins = db.execute('''
        SELECT id, user_id, username, ip, user_agent, created_at
        FROM login_log ORDER BY id DESC LIMIT 50
    ''').fetchall()
    db.close()
    return render_template('admin.html', total_users=total_users, total_logins=total_logins,
                          logins_today=logins_today, recent_logins=recent_logins)


@app.route('/admin/users')
@admin_required
def admin_users():
    """Список пользователей с краткой статистикой"""
    db = get_db()
    users = db.execute('''
        SELECT u.id, u.username, u.created_at, COALESCE(u.is_admin, 0) as is_admin,
               (SELECT COUNT(*) FROM words w WHERE w.user_id = u.id) AS words_count,
               (SELECT COUNT(*) FROM forum_topics t WHERE t.user_id = u.id) AS topics_count,
               (SELECT COUNT(*) FROM forum_replies r WHERE r.user_id = u.id) AS replies_count,
               (SELECT created_at FROM login_log l WHERE l.user_id = u.id ORDER BY l.id DESC LIMIT 1) AS last_login
        FROM users u ORDER BY u.id DESC
    ''').fetchall()
    db.close()
    return render_template('admin_users.html', users=users)


@app.route('/admin/user/<int:user_id>')
@admin_required
def admin_user_detail(user_id):
    """Все данные пользователя для админа"""
    db = get_db()
    try:
        user = db.execute(
            'SELECT id, username, created_at, COALESCE(is_admin, 0) as is_admin, '
            'COALESCE(display_name, \'\') as display_name, COALESCE(email, \'\') as email, '
            'COALESCE(theme, \'light\') as theme, COALESCE(lang, \'ru\') as lang, COALESCE(notify, 1) as notify '
            'FROM users WHERE id = ?', (user_id,)
        ).fetchone()
    except sqlite3.OperationalError:
        user = db.execute('SELECT id, username, created_at, COALESCE(is_admin, 0) as is_admin FROM users WHERE id = ?', (user_id,)).fetchone()
        if user:
            user = dict(user)
            user['display_name'] = ''
            user['email'] = ''
            user['theme'] = 'light'
            user['lang'] = 'ru'
            user['notify'] = 1
    if not user:
        db.close()
        flash('Пользователь не найден', 'error')
        return redirect(url_for('admin_users'))
    user = dict(user)
    stats = {
        'words': db.execute('SELECT COUNT(*) FROM words WHERE user_id = ?', (user_id,)).fetchone()[0],
        'lessons': db.execute('SELECT COUNT(*) FROM progress WHERE user_id = ? AND completed = 1', (user_id,)).fetchone()[0],
        'topics': db.execute('SELECT COUNT(*) FROM forum_topics WHERE user_id = ?', (user_id,)).fetchone()[0],
        'replies': db.execute('SELECT COUNT(*) FROM forum_replies WHERE user_id = ?', (user_id,)).fetchone()[0],
    }
    words = db.execute('SELECT id, word, translation, example, topic FROM words WHERE user_id = ? ORDER BY id DESC LIMIT 100', (user_id,)).fetchall()
    topics = db.execute('SELECT id, category, title, created_at FROM forum_topics WHERE user_id = ? ORDER BY id DESC LIMIT 30', (user_id,)).fetchall()
    replies = db.execute('SELECT r.id, r.body, r.created_at, t.title as topic_title FROM forum_replies r LEFT JOIN forum_topics t ON t.id = r.topic_id WHERE r.user_id = ? ORDER BY r.id DESC LIMIT 50', (user_id,)).fetchall()
    logins = db.execute('SELECT id, ip, user_agent, created_at FROM login_log WHERE user_id = ? ORDER BY id DESC LIMIT 50', (user_id,)).fetchall()
    db.close()
    return render_template('admin_user.html', user=user, stats=stats, words=words, topics=topics, replies=replies, logins=logins)


@app.route('/lesson/<lesson_id>')
def lesson(lesson_id):
    from lessons_data import get_lesson, get_all_lesson_ids, get_python_lesson, get_python_lessons, get_all_python_lesson_ids, LESSONS
    valid_ids = get_all_lesson_ids() + get_all_python_lesson_ids()
    python_lesson = get_python_lesson(lesson_id)
    if python_lesson:
        level_data = {'title': 'Python', 'lessons': get_python_lessons()}
        return render_template('lesson.html', level='python', lesson_id=lesson_id, lesson_data=python_lesson, level_data=level_data)
    if lesson_id not in valid_ids:
        # Проверяем уровень (a1, a2...) -> первый урок
        level = lesson_id.split('-')[0] if '-' in lesson_id else lesson_id
        if level in LESSONS and LESSONS[level]['lessons']:
            return redirect(url_for('lesson', lesson_id=LESSONS[level]['lessons'][0]['id']))
        return redirect(url_for('lesson', lesson_id='a1-1'))
    level = lesson_id.split('-')[0]
    level_data, lesson = get_lesson(level, lesson_id)
    return render_template('lesson.html', level=level, lesson_id=lesson_id, lesson_data=lesson, level_data=level_data)


@app.route('/python-run')
def python_run():
    return render_template('python_run.html')


@app.route('/api/run', methods=['POST'])
def run_code():
    data = request.get_json(silent=True) or {}
    code = data.get('code', '')
    if not code.strip():
        return jsonify({'output': '', 'error': ''})
    fd, path = tempfile.mkstemp(suffix='.py')
    try:
        with os.fdopen(fd, 'w') as f:
            f.write(code)
        result = subprocess.run(
            [sys.executable, path],
            capture_output=True,
            text=True,
            timeout=5,
            cwd=os.path.dirname(path)
        )
        output = result.stdout + result.stderr
        return jsonify({'output': output or '(пусто)', 'error': ''})
    except subprocess.TimeoutExpired:
        return jsonify({'output': '', 'error': 'Превышено время выполнения (5 сек)'})
    except Exception as e:
        return jsonify({'output': '', 'error': str(e)})
    finally:
        if os.path.exists(path):
            os.unlink(path)


# Инициализация БД при загрузке приложения (нужно для gunicorn на Render)
try:
    init_db()
except Exception:
    pass

if __name__ == '__main__':
    app.run(debug=True, port=5000)
