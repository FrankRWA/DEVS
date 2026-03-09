from flask import Flask, render_template, request, redirect, url_for, session, jsonify, flash
from werkzeug.security import generate_password_hash, check_password_hash
import os, json, random, string, smtplib, secrets
from datetime import datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from functools import wraps

# ── Load .env if present (local dev) ─────────────────────────────────────────
def _load_env():
    env_path = os.path.join(os.path.dirname(__file__), '.env')
    if os.path.exists(env_path):
        with open(env_path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    k, v = line.split('=', 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
_load_env()

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY') or os.urandom(24)

# ═══════════════════════════════════════════════════════════════════════════════
#  DATABASE — PostgreSQL in production, SQLite locally
#  Auto-detected via DATABASE_URL environment variable (set by Render/Railway)
# ═══════════════════════════════════════════════════════════════════════════════

DATABASE_URL = os.environ.get('DATABASE_URL', '')
USE_POSTGRES  = bool(DATABASE_URL)

# Render gives postgres:// but psycopg2 needs postgresql://
if DATABASE_URL.startswith('postgres://'):
    DATABASE_URL = DATABASE_URL.replace('postgres://', 'postgresql://', 1)

if USE_POSTGRES:
    import psycopg2
    import psycopg2.extras
    def get_db():
        conn = psycopg2.connect(DATABASE_URL)
        conn.autocommit = False
        return conn
    PH = '%s'          # PostgreSQL placeholder
    RETURNING = ' RETURNING id'
    def lastrowid(cur): return cur.fetchone()[0]
    def row_to_dict(row, cur): return dict(zip([d[0] for d in cur.description], row))
    def rows_to_dicts(rows, cur):
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in rows]
else:
    import sqlite3
    _SQLITE_DB = os.path.join(os.path.dirname(__file__), 'tracker.db')
    def get_db():
        conn = sqlite3.connect(_SQLITE_DB)
        conn.row_factory = sqlite3.Row
        return conn
    PH = '?'
    RETURNING = ''
    def lastrowid(cur): return cur.lastrowid
    def row_to_dict(row, cur): return dict(row) if row else None
    def rows_to_dicts(rows, cur): return [dict(r) for r in rows]

def db_fetchone(conn, sql, params=()):
    cur = conn.cursor()
    cur.execute(sql, params)
    row = cur.fetchone()
    if row is None: return None
    return row_to_dict(row, cur)

def db_fetchall(conn, sql, params=()):
    cur = conn.cursor()
    cur.execute(sql, params)
    rows = cur.fetchall()
    return rows_to_dicts(rows, cur)

def db_execute(conn, sql, params=()):
    cur = conn.cursor()
    cur.execute(sql, params)
    return cur

def db_executescript(conn, sql):
    """Execute multiple statements — handles PG vs SQLite differences."""
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute(sql)
    else:
        conn.executescript(sql)

# ── Translate SQLite DDL to PostgreSQL ───────────────────────────────────────
def _pg(sql):
    """Convert SQLite-style DDL to PostgreSQL."""
    import re
    sql = sql.replace('INTEGER PRIMARY KEY AUTOINCREMENT', 'SERIAL PRIMARY KEY')
    sql = sql.replace("DEFAULT (datetime('now'))", "DEFAULT NOW()")
    sql = re.sub(r"FOREIGN KEY\([^)]+\) REFERENCES [^\n,)]+", '', sql)
    # Remove dangling commas before closing paren from FK removal
    sql = re.sub(r',\s*\)', ')', sql)
    return sql

def init_db():
    tables_sqlite = """
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        avatar_color TEXT DEFAULT '#e8956d',
        bio TEXT DEFAULT '',
        theme TEXT DEFAULT 'dark',
        display_name TEXT DEFAULT '',
        email TEXT DEFAULT '',
        whatsapp TEXT DEFAULT '',
        github TEXT DEFAULT '',
        contact TEXT DEFAULT '',
        avatar_url TEXT DEFAULT '',
        security_question TEXT DEFAULT '',
        security_answer TEXT DEFAULT '',
        reset_token TEXT DEFAULT '',
        reset_token_expiry TEXT DEFAULT '',
        created_at TEXT DEFAULT (datetime('now'))
    );
    CREATE TABLE IF NOT EXISTS rooms (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        description TEXT DEFAULT '',
        invite_code TEXT UNIQUE NOT NULL,
        owner_id INTEGER NOT NULL,
        is_public INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY(owner_id) REFERENCES users(id)
    );
    CREATE TABLE IF NOT EXISTS room_members (
        room_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        role TEXT DEFAULT 'member',
        joined_at TEXT DEFAULT (datetime('now')),
        PRIMARY KEY(room_id, user_id),
        FOREIGN KEY(room_id) REFERENCES rooms(id),
        FOREIGN KEY(user_id) REFERENCES users(id)
    );
    CREATE TABLE IF NOT EXISTS goals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        room_id INTEGER,
        title TEXT NOT NULL,
        description TEXT DEFAULT '',
        category TEXT DEFAULT 'General',
        target_date TEXT,
        status TEXT DEFAULT 'in_progress',
        progress INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY(user_id) REFERENCES users(id)
    );
    CREATE TABLE IF NOT EXISTS snippets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        room_id INTEGER,
        goal_id INTEGER,
        title TEXT NOT NULL,
        description TEXT DEFAULT '',
        code TEXT NOT NULL,
        language TEXT DEFAULT 'python',
        tags TEXT DEFAULT '[]',
        likes TEXT DEFAULT '[]',
        created_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY(user_id) REFERENCES users(id)
    );
    CREATE TABLE IF NOT EXISTS comments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        snippet_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        content TEXT NOT NULL,
        created_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY(snippet_id) REFERENCES snippets(id),
        FOREIGN KEY(user_id) REFERENCES users(id)
    );
    CREATE TABLE IF NOT EXISTS chat_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        room_id INTEGER,
        content TEXT NOT NULL,
        created_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY(user_id) REFERENCES users(id)
    );
    CREATE TABLE IF NOT EXISTS challenges (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        author_id INTEGER NOT NULL,
        room_id INTEGER,
        title TEXT NOT NULL,
        description TEXT NOT NULL,
        difficulty TEXT DEFAULT 'medium',
        category TEXT DEFAULT 'Algorithms',
        starter_code TEXT DEFAULT '',
        expected_output TEXT DEFAULT '',
        points INTEGER DEFAULT 10,
        created_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY(author_id) REFERENCES users(id)
    );
    CREATE TABLE IF NOT EXISTS challenge_submissions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        challenge_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        code TEXT NOT NULL,
        language TEXT DEFAULT 'python',
        status TEXT DEFAULT 'submitted',
        note TEXT DEFAULT '',
        created_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY(challenge_id) REFERENCES challenges(id),
        FOREIGN KEY(user_id) REFERENCES users(id)
    );
    """
    conn = get_db()
    try:
        if USE_POSTGRES:
            for stmt in tables_sqlite.strip().split(';'):
                stmt = stmt.strip()
                if not stmt: continue
                pg_stmt = _pg(stmt)
                # Convert IF NOT EXISTS for PG (supported in PG >= 9.1, fine)
                try:
                    db_execute(conn, pg_stmt)
                except Exception as e:
                    conn.rollback()
                    # Table probably exists — ignore duplicate table errors
                    if 'already exists' not in str(e).lower():
                        app.logger.warning(f'init_db stmt warning: {e}')
            conn.commit()
        else:
            db_executescript(conn, tables_sqlite)
            # SQLite migration: add new columns to old DBs
            for sql in [
                "ALTER TABLE users ADD COLUMN theme TEXT DEFAULT 'dark'",
                "ALTER TABLE users ADD COLUMN display_name TEXT DEFAULT ''",
                "ALTER TABLE users ADD COLUMN email TEXT DEFAULT ''",
                "ALTER TABLE users ADD COLUMN whatsapp TEXT DEFAULT ''",
                "ALTER TABLE users ADD COLUMN github TEXT DEFAULT ''",
                "ALTER TABLE users ADD COLUMN contact TEXT DEFAULT ''",
                "ALTER TABLE users ADD COLUMN avatar_url TEXT DEFAULT ''",
                "ALTER TABLE users ADD COLUMN security_question TEXT DEFAULT ''",
                "ALTER TABLE users ADD COLUMN security_answer TEXT DEFAULT ''",
                "ALTER TABLE users ADD COLUMN reset_token TEXT DEFAULT ''",
                "ALTER TABLE users ADD COLUMN reset_token_expiry TEXT DEFAULT ''",
                "ALTER TABLE goals ADD COLUMN room_id INTEGER",
                "ALTER TABLE snippets ADD COLUMN room_id INTEGER",
                "ALTER TABLE chat_messages ADD COLUMN room_id INTEGER",
                "ALTER TABLE challenges ADD COLUMN room_id INTEGER",
            ]:
                try: conn.execute(sql); conn.commit()
                except Exception: pass
    finally:
        conn.close()

init_db()

# ═══════════════════════════════════════════════════════════════════════════════
#  AVATAR STORAGE — Cloudinary in production, local disk in dev
# ═══════════════════════════════════════════════════════════════════════════════

CLOUDINARY_URL = os.environ.get('CLOUDINARY_URL', '')
USE_CLOUDINARY = bool(CLOUDINARY_URL)

def upload_avatar(file_storage, user_id):
    """
    Upload avatar image. Returns public URL or None on failure.
    Uses Cloudinary in production, local /static/uploads/ in dev.
    """
    if not file_storage or not file_storage.filename:
        return None
    allowed = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
    ext = file_storage.filename.rsplit('.', 1)[-1].lower()
    if ext not in allowed:
        return None

    if USE_CLOUDINARY:
        try:
            import cloudinary
            import cloudinary.uploader
            cloudinary.config(cloudinary_url=CLOUDINARY_URL)
            result = cloudinary.uploader.upload(
                file_storage,
                public_id=f'devtrack/avatars/user_{user_id}',
                overwrite=True,
                transformation=[
                    {'width': 256, 'height': 256, 'crop': 'fill', 'gravity': 'face'}
                ]
            )
            return result.get('secure_url')
        except Exception as e:
            app.logger.error(f'Cloudinary upload failed: {e}')
            return None
    else:
        upload_dir = os.path.join(os.path.dirname(__file__), 'static', 'uploads')
        os.makedirs(upload_dir, exist_ok=True)
        fname = f'avatar_{user_id}.{ext}'
        file_storage.save(os.path.join(upload_dir, fname))
        return f'/static/uploads/{fname}'

# ═══════════════════════════════════════════════════════════════════════════════
#  TEMPLATE HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

@app.template_filter('from_json')
def from_json_filter(val):
    try: return json.loads(val) if val else []
    except: return []

@app.context_processor
def inject_globals():
    color = '#e8956d'; theme = 'dark'; avatar = ''
    if 'user_id' in session:
        conn = get_db()
        try:
            u = db_fetchone(conn, f'SELECT avatar_color, theme, avatar_url FROM users WHERE id={PH}',
                           (session['user_id'],))
            if u:
                color  = u.get('avatar_color') or '#e8956d'
                theme  = u.get('theme') or 'dark'
                avatar = u.get('avatar_url') or ''
        finally:
            conn.close()
    return {'current_user_color': color, 'user_theme': theme, 'current_user_avatar': avatar}

# ═══════════════════════════════════════════════════════════════════════════════
#  AUTH HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated

def current_user():
    if 'user_id' not in session: return None
    conn = get_db()
    try: return db_fetchone(conn, f'SELECT * FROM users WHERE id={PH}', (session['user_id'],))
    finally: conn.close()

def gen_invite_code():
    return ''.join(random.choices(string.ascii_uppercase + string.digits, k=8))

def get_user_rooms(user_id):
    conn = get_db()
    try:
        return db_fetchall(conn, f'''
            SELECT r.*, rm.role,
                   (SELECT COUNT(*) FROM room_members WHERE room_id=r.id) as member_count
            FROM rooms r JOIN room_members rm ON r.id=rm.room_id
            WHERE rm.user_id={PH} ORDER BY r.created_at DESC
        ''', (user_id,))
    finally: conn.close()

# ═══════════════════════════════════════════════════════════════════════════════
#  AUTH ROUTES
# ═══════════════════════════════════════════════════════════════════════════════

@app.route('/')
def index():
    return redirect(url_for('dashboard') if 'user_id' in session else url_for('login'))

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username    = request.form['username'].strip()
        password    = request.form['password']
        invite_code = request.form.get('invite_code', '').strip().upper()
        color = random.choice(['#e8956d','#7c6af5','#e07070','#ffa657','#7aaec4','#7eb8a4'])
        conn = get_db()
        try:
            if db_fetchone(conn, f'SELECT id FROM users WHERE username={PH}', (username,)):
                flash('Username taken.', 'error')
                return render_template('auth.html', mode='register', invite_code=invite_code)
            if USE_POSTGRES:
                cur = db_execute(conn, f'INSERT INTO users (username,password,avatar_color) VALUES ({PH},{PH},{PH}) RETURNING id',
                                 (username, generate_password_hash(password), color))
                user_id = cur.fetchone()[0]
            else:
                cur = db_execute(conn, f'INSERT INTO users (username,password,avatar_color) VALUES ({PH},{PH},{PH})',
                                 (username, generate_password_hash(password), color))
                user_id = cur.lastrowid
            if invite_code:
                room = db_fetchone(conn, f'SELECT id FROM rooms WHERE invite_code={PH}', (invite_code,))
                if room:
                    try:
                        db_execute(conn, f'INSERT INTO room_members (room_id,user_id) VALUES ({PH},{PH})',
                                   (room['id'], user_id))
                    except Exception: pass
            conn.commit()
        finally: conn.close()
        flash('Account created! Log in.', 'success')
        return redirect(url_for('login'))
    return render_template('auth.html', mode='register', invite_code=request.args.get('invite',''))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username'].strip()
        password = request.form['password']
        conn = get_db()
        try: user = db_fetchone(conn, f'SELECT * FROM users WHERE username={PH}', (username,))
        finally: conn.close()
        if user and check_password_hash(user['password'], password):
            session['user_id']  = user['id']
            session['username'] = user['username']
            return redirect(url_for('dashboard'))
        flash('Invalid credentials.', 'error')
    return render_template('auth.html', mode='login', invite_code='')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

@app.route('/theme/toggle', methods=['POST'])
@login_required
def toggle_theme():
    conn = get_db()
    try:
        u = db_fetchone(conn, f'SELECT theme FROM users WHERE id={PH}', (session['user_id'],))
        new_theme = 'light' if (u.get('theme') or 'dark') == 'dark' else 'dark'
        db_execute(conn, f'UPDATE users SET theme={PH} WHERE id={PH}', (new_theme, session['user_id']))
        conn.commit()
    finally: conn.close()
    return jsonify({'theme': new_theme})

# ═══════════════════════════════════════════════════════════════════════════════
#  DASHBOARD
# ═══════════════════════════════════════════════════════════════════════════════

@app.route('/dashboard')
@login_required
def dashboard():
    user  = current_user()
    rooms = get_user_rooms(user['id'])
    conn  = get_db()
    try:
        room_ids = [r['id'] for r in rooms]
        if room_ids:
            ph_list = ','.join([PH]*len(room_ids))
            snippets = db_fetchall(conn, f'''
                SELECT s.*, u.username, u.avatar_color FROM snippets s
                JOIN users u ON s.user_id=u.id
                WHERE s.room_id IS NULL OR s.room_id IN ({ph_list})
                ORDER BY s.created_at DESC LIMIT 20''', room_ids)
        else:
            snippets = db_fetchall(conn, '''
                SELECT s.*, u.username, u.avatar_color FROM snippets s
                JOIN users u ON s.user_id=u.id
                WHERE s.room_id IS NULL ORDER BY s.created_at DESC LIMIT 20''')
        my_goals        = db_fetchall(conn, f'SELECT * FROM goals WHERE user_id={PH} ORDER BY created_at DESC LIMIT 5', (user['id'],))
        total_snippets  = db_fetchone(conn, 'SELECT COUNT(*) as c FROM snippets')['c']
        completed_goals = db_fetchone(conn, f"SELECT COUNT(*) as c FROM goals WHERE status={PH}", ('completed',))['c']
        my_snippet_count= db_fetchone(conn, f'SELECT COUNT(*) as c FROM snippets WHERE user_id={PH}', (user['id'],))['c']
        members         = db_fetchall(conn, 'SELECT id, username, avatar_color, bio FROM users ORDER BY username')
    finally: conn.close()
    return render_template('dashboard.html', user=user, members=members, snippets=snippets,
        my_goals=my_goals, total_snippets=total_snippets, completed_goals=completed_goals,
        my_snippet_count=my_snippet_count, rooms=rooms)

# ═══════════════════════════════════════════════════════════════════════════════
#  ROOMS
# ═══════════════════════════════════════════════════════════════════════════════

@app.route('/rooms')
@login_required
def rooms_list():
    user     = current_user()
    my_rooms = get_user_rooms(user['id'])
    conn     = get_db()
    try:
        public_rooms = db_fetchall(conn, f'''
            SELECT r.*, u.username as owner_name,
                   (SELECT COUNT(*) FROM room_members WHERE room_id=r.id) as member_count,
                   (SELECT COUNT(*) FROM room_members WHERE room_id=r.id AND user_id={PH}) as is_member
            FROM rooms r JOIN users u ON r.owner_id=u.id
            WHERE r.is_public=1 ORDER BY r.created_at DESC
        ''', (user['id'],))
    finally: conn.close()
    return render_template('rooms.html', user=user, my_rooms=my_rooms, public_rooms=public_rooms)

@app.route('/rooms/create', methods=['POST'])
@login_required
def create_room():
    user        = current_user()
    name        = request.form['name'].strip()
    description = request.form.get('description','').strip()
    is_public   = 1 if request.form.get('is_public') else 0
    invite_code = gen_invite_code()
    conn = get_db()
    try:
        if USE_POSTGRES:
            cur = db_execute(conn, f'INSERT INTO rooms (name,description,invite_code,owner_id,is_public) VALUES ({PH},{PH},{PH},{PH},{PH}) RETURNING id',
                             (name, description, invite_code, user['id'], is_public))
            room_id = cur.fetchone()[0]
        else:
            cur = db_execute(conn, f'INSERT INTO rooms (name,description,invite_code,owner_id,is_public) VALUES ({PH},{PH},{PH},{PH},{PH})',
                             (name, description, invite_code, user['id'], is_public))
            room_id = cur.lastrowid
        db_execute(conn, f'INSERT INTO room_members (room_id,user_id,role) VALUES ({PH},{PH},{PH})',
                   (room_id, user['id'], 'owner'))
        conn.commit()
    finally: conn.close()
    flash(f'Room "{name}" created!', 'success')
    return redirect(url_for('room_detail', room_id=room_id))

@app.route('/rooms/join', methods=['POST'])
@login_required
def join_room():
    code = request.form.get('invite_code','').strip().upper()
    conn = get_db()
    try:
        room = db_fetchone(conn, f'SELECT * FROM rooms WHERE invite_code={PH}', (code,))
        if not room:
            flash('Invalid invite code.', 'error')
            return redirect(url_for('rooms_list'))
        if db_fetchone(conn, f'SELECT 1 FROM room_members WHERE room_id={PH} AND user_id={PH}',
                       (room['id'], session['user_id'])):
            flash('Already in this room.', 'error')
        else:
            db_execute(conn, f'INSERT INTO room_members (room_id,user_id) VALUES ({PH},{PH})',
                       (room['id'], session['user_id']))
            conn.commit()
            flash(f'Joined "{room["name"]}"!', 'success')
    finally: conn.close()
    return redirect(url_for('room_detail', room_id=room['id']))

@app.route('/rooms/<int:room_id>')
@login_required
def room_detail(room_id):
    user = current_user()
    conn = get_db()
    try:
        if not db_fetchone(conn, f'SELECT 1 FROM room_members WHERE room_id={PH} AND user_id={PH}',
                           (room_id, user['id'])):
            flash('Not a member of this room.', 'error')
            return redirect(url_for('rooms_list'))
        room = db_fetchone(conn, f'''
            SELECT r.*, u.username as owner_name, rm2.role as my_role
            FROM rooms r JOIN users u ON r.owner_id=u.id
            JOIN room_members rm2 ON rm2.room_id=r.id AND rm2.user_id={PH}
            WHERE r.id={PH}''', (user['id'], room_id))
        members    = db_fetchall(conn, f'''SELECT u.id, u.username, u.avatar_color, u.bio, u.avatar_url, rm3.role, rm3.joined_at
            FROM room_members rm3 JOIN users u ON u.id=rm3.user_id
            WHERE rm3.room_id={PH} ORDER BY rm3.role DESC, rm3.joined_at ASC''', (room_id,))
        snippets   = db_fetchall(conn, f'''SELECT s.*, u.username, u.avatar_color FROM snippets s
            JOIN users u ON s.user_id=u.id WHERE s.room_id={PH} ORDER BY s.created_at DESC LIMIT 8''', (room_id,))
        goals      = db_fetchall(conn, f'''SELECT g.*, u.username, u.avatar_color FROM goals g
            JOIN users u ON g.user_id=u.id WHERE g.room_id={PH} ORDER BY g.created_at DESC LIMIT 8''', (room_id,))
        challenges = db_fetchall(conn, f'''SELECT c.*, u.username,
            (SELECT COUNT(*) FROM challenge_submissions WHERE challenge_id=c.id) as sub_count
            FROM challenges c JOIN users u ON c.author_id=u.id
            WHERE c.room_id={PH} ORDER BY c.created_at DESC LIMIT 5''', (room_id,))
    finally: conn.close()
    invite_link = request.host_url.rstrip('/') + url_for('register') + '?invite=' + room['invite_code']
    return render_template('room_detail.html', user=user, room=room, members=members,
        snippets=snippets, goals=goals, challenges=challenges, invite_link=invite_link)

@app.route('/rooms/<int:room_id>/leave', methods=['POST'])
@login_required
def leave_room(room_id):
    conn = get_db()
    try:
        room = db_fetchone(conn, f'SELECT owner_id FROM rooms WHERE id={PH}', (room_id,))
        if room and room['owner_id'] == session['user_id']:
            flash('Owners cannot leave. Delete the room instead.', 'error')
            return redirect(url_for('room_detail', room_id=room_id))
        db_execute(conn, f'DELETE FROM room_members WHERE room_id={PH} AND user_id={PH}',
                   (room_id, session['user_id']))
        conn.commit()
    finally: conn.close()
    flash('Left the room.', 'success')
    return redirect(url_for('rooms_list'))

@app.route('/rooms/<int:room_id>/delete', methods=['POST'])
@login_required
def delete_room(room_id):
    conn = get_db()
    try:
        if not db_fetchone(conn, f'SELECT 1 FROM rooms WHERE id={PH} AND owner_id={PH}',
                           (room_id, session['user_id'])):
            flash('Not authorized.', 'error')
            return redirect(url_for('rooms_list'))
        db_execute(conn, f'DELETE FROM room_members WHERE room_id={PH}', (room_id,))
        db_execute(conn, f'DELETE FROM rooms WHERE id={PH}', (room_id,))
        conn.commit()
    finally: conn.close()
    flash('Room deleted.', 'success')
    return redirect(url_for('rooms_list'))

@app.route('/rooms/<int:room_id>/kick/<int:uid>', methods=['POST'])
@login_required
def kick_member(room_id, uid):
    conn = get_db()
    try:
        room = db_fetchone(conn, f'SELECT owner_id FROM rooms WHERE id={PH}', (room_id,))
        if room and room['owner_id'] == session['user_id'] and uid != session['user_id']:
            db_execute(conn, f'DELETE FROM room_members WHERE room_id={PH} AND user_id={PH}', (room_id, uid))
            conn.commit()
            flash('Member removed.', 'success')
    finally: conn.close()
    return redirect(url_for('room_detail', room_id=room_id))

@app.route('/rooms/<int:room_id>/regen', methods=['POST'])
@login_required
def regen_invite(room_id):
    conn = get_db()
    try:
        if db_fetchone(conn, f'SELECT 1 FROM rooms WHERE id={PH} AND owner_id={PH}',
                       (room_id, session['user_id'])):
            db_execute(conn, f'UPDATE rooms SET invite_code={PH} WHERE id={PH}', (gen_invite_code(), room_id))
            conn.commit()
            flash('New invite code generated.', 'success')
    finally: conn.close()
    return redirect(url_for('room_detail', room_id=room_id))

# ═══════════════════════════════════════════════════════════════════════════════
#  GOALS
# ═══════════════════════════════════════════════════════════════════════════════

@app.route('/goals')
@login_required
def goals():
    user    = current_user()
    room_id = request.args.get('room', type=int)
    rooms   = get_user_rooms(user['id'])
    conn    = get_db()
    try:
        if room_id:
            my_goals   = db_fetchall(conn, f'SELECT * FROM goals WHERE user_id={PH} AND room_id={PH} ORDER BY created_at DESC', (user['id'], room_id))
            team_goals = db_fetchall(conn, f'''SELECT g.*, u.username, u.avatar_color FROM goals g
                JOIN users u ON g.user_id=u.id WHERE g.user_id!={PH} AND g.room_id={PH} ORDER BY g.created_at DESC''', (user['id'], room_id))
        else:
            my_goals   = db_fetchall(conn, f'SELECT * FROM goals WHERE user_id={PH} AND room_id IS NULL ORDER BY created_at DESC', (user['id'],))
            team_goals = db_fetchall(conn, f'''SELECT g.*, u.username, u.avatar_color FROM goals g
                JOIN users u ON g.user_id=u.id WHERE g.user_id!={PH} AND g.room_id IS NULL ORDER BY g.created_at DESC''', (user['id'],))
    finally: conn.close()
    return render_template('goals.html', user=user, my_goals=my_goals, team_goals=team_goals,
        rooms=rooms, current_room=room_id)

@app.route('/goals/add', methods=['POST'])
@login_required
def add_goal():
    room_id = request.form.get('room_id') or None
    conn = get_db()
    try:
        db_execute(conn, f'INSERT INTO goals (user_id,room_id,title,description,category,target_date) VALUES ({PH},{PH},{PH},{PH},{PH},{PH})',
            (session['user_id'], room_id, request.form['title'].strip(),
             request.form.get('description','').strip(), request.form.get('category','General'),
             request.form.get('target_date','')))
        conn.commit()
    finally: conn.close()
    return redirect(request.referrer or url_for('goals'))

@app.route('/goals/<int:gid>/update', methods=['POST'])
@login_required
def update_goal(gid):
    progress = int(request.form.get('progress', 0))
    status   = 'completed' if progress >= 100 else request.form.get('status', 'in_progress')
    conn = get_db()
    try:
        db_execute(conn, f'UPDATE goals SET progress={PH},status={PH} WHERE id={PH} AND user_id={PH}',
                   (progress, status, gid, session['user_id']))
        conn.commit()
    finally: conn.close()
    return redirect(request.referrer or url_for('goals'))

@app.route('/goals/<int:gid>/delete', methods=['POST'])
@login_required
def delete_goal(gid):
    conn = get_db()
    try:
        db_execute(conn, f'DELETE FROM goals WHERE id={PH} AND user_id={PH}', (gid, session['user_id']))
        conn.commit()
    finally: conn.close()
    return redirect(request.referrer or url_for('goals'))

# ═══════════════════════════════════════════════════════════════════════════════
#  SNIPPETS
# ═══════════════════════════════════════════════════════════════════════════════

@app.route('/snippets')
@login_required
def snippets():
    user        = current_user()
    lang_filter = request.args.get('lang','')
    user_filter = request.args.get('user','')
    room_id     = request.args.get('room', type=int)
    rooms       = get_user_rooms(user['id'])
    conn        = get_db()
    try:
        room_ids = [r['id'] for r in rooms]
        conditions = []; params = []
        if room_id:
            conditions.append(f's.room_id={PH}'); params.append(room_id)
        elif room_ids:
            ph = ','.join([PH]*len(room_ids))
            conditions.append(f'(s.room_id IS NULL OR s.room_id IN ({ph}))')
            params.extend(room_ids)
        else:
            conditions.append('s.room_id IS NULL')
        if lang_filter: conditions.append(f's.language={PH}'); params.append(lang_filter)
        if user_filter: conditions.append(f's.user_id={PH}');  params.append(user_filter)
        where = ' AND '.join(conditions)
        all_snippets = db_fetchall(conn, f'''SELECT s.*, u.username, u.avatar_color,
            (SELECT COUNT(*) FROM comments c WHERE c.snippet_id=s.id) as comment_count
            FROM snippets s JOIN users u ON s.user_id=u.id
            WHERE {where} ORDER BY s.created_at DESC''', params)
        languages = db_fetchall(conn, 'SELECT DISTINCT language FROM snippets ORDER BY language')
        members   = db_fetchall(conn, 'SELECT id, username FROM users ORDER BY username')
        my_goals  = db_fetchall(conn, f'SELECT id, title FROM goals WHERE user_id={PH}', (user['id'],))
    finally: conn.close()
    return render_template('snippets.html', user=user, snippets=all_snippets, languages=languages,
        members=members, my_goals=my_goals, lang_filter=lang_filter, user_filter=user_filter,
        rooms=rooms, current_room=room_id)

@app.route('/snippets/add', methods=['POST'])
@login_required
def add_snippet():
    room_id = request.form.get('room_id') or None
    tags    = json.dumps([t.strip() for t in request.form.get('tags','').split(',') if t.strip()])
    conn = get_db()
    try:
        db_execute(conn, f'INSERT INTO snippets (user_id,room_id,goal_id,title,description,code,language,tags) VALUES ({PH},{PH},{PH},{PH},{PH},{PH},{PH},{PH})',
            (session['user_id'], room_id, request.form.get('goal_id') or None,
             request.form['title'].strip(), request.form.get('description','').strip(),
             request.form['code'], request.form.get('language','python'), tags))
        conn.commit()
    finally: conn.close()
    return redirect(url_for('snippets'))

@app.route('/snippets/<int:sid>')
@login_required
def view_snippet(sid):
    user = current_user()
    conn = get_db()
    try:
        snippet  = db_fetchone(conn, f'''SELECT s.*, u.username, u.avatar_color FROM snippets s
            JOIN users u ON s.user_id=u.id WHERE s.id={PH}''', (sid,))
        if not snippet: return redirect(url_for('snippets'))
        comments = db_fetchall(conn, f'''SELECT c.*, u.username, u.avatar_color FROM comments c
            JOIN users u ON c.user_id=u.id WHERE c.snippet_id={PH} ORDER BY c.created_at ASC''', (sid,))
    finally: conn.close()
    return render_template('snippet_detail.html', user=user, snippet=snippet, comments=comments)

@app.route('/snippets/<int:sid>/comment', methods=['POST'])
@login_required
def add_comment(sid):
    content = request.form['content'].strip()
    if content:
        conn = get_db()
        try:
            db_execute(conn, f'INSERT INTO comments (snippet_id,user_id,content) VALUES ({PH},{PH},{PH})',
                       (sid, session['user_id'], content))
            conn.commit()
        finally: conn.close()
    return redirect(url_for('view_snippet', sid=sid))

@app.route('/snippets/<int:sid>/like', methods=['POST'])
@login_required
def like_snippet(sid):
    uid = session['user_id']
    conn = get_db()
    try:
        row   = db_fetchone(conn, f'SELECT likes FROM snippets WHERE id={PH}', (sid,))
        likes = json.loads(row['likes'] or '[]')
        if uid in likes: likes.remove(uid)
        else: likes.append(uid)
        db_execute(conn, f'UPDATE snippets SET likes={PH} WHERE id={PH}', (json.dumps(likes), sid))
        conn.commit()
    finally: conn.close()
    return jsonify({'likes': len(likes), 'liked': uid in likes})

@app.route('/snippets/<int:sid>/delete', methods=['POST'])
@login_required
def delete_snippet(sid):
    conn = get_db()
    try:
        db_execute(conn, f'DELETE FROM snippets WHERE id={PH} AND user_id={PH}', (sid, session['user_id']))
        db_execute(conn, f'DELETE FROM comments WHERE snippet_id={PH}', (sid,))
        conn.commit()
    finally: conn.close()
    return redirect(url_for('snippets'))

# ═══════════════════════════════════════════════════════════════════════════════
#  PROFILE
# ═══════════════════════════════════════════════════════════════════════════════

@app.route('/profile/<username>')
@login_required
def profile(username):
    user = current_user()
    conn = get_db()
    try:
        target = db_fetchone(conn, f'SELECT * FROM users WHERE username={PH}', (username,))
        if not target: return redirect(url_for('dashboard'))
        goals_list    = db_fetchall(conn, f'SELECT * FROM goals WHERE user_id={PH} ORDER BY created_at DESC', (target['id'],))
        snippets_list = db_fetchall(conn, f'''SELECT s.*, u.username, u.avatar_color FROM snippets s
            JOIN users u ON s.user_id=u.id WHERE s.user_id={PH} ORDER BY s.created_at DESC''', (target['id'],))
    finally: conn.close()
    return render_template('profile.html', user=user, target=target, goals=goals_list, snippets=snippets_list)

@app.route('/profile/update', methods=['POST'])
@login_required
def update_profile():
    bio          = request.form.get('bio','').strip()
    display_name = request.form.get('display_name','').strip()
    email        = request.form.get('email','').strip()
    whatsapp     = request.form.get('whatsapp','').strip()
    github       = request.form.get('github','').strip().lstrip('@')
    contact      = request.form.get('contact','').strip()
    avatar_url   = upload_avatar(request.files.get('avatar'), session['user_id'])
    conn = get_db()
    try:
        if avatar_url:
            db_execute(conn, f'UPDATE users SET bio={PH},display_name={PH},email={PH},whatsapp={PH},github={PH},contact={PH},avatar_url={PH} WHERE id={PH}',
                (bio,display_name,email,whatsapp,github,contact,avatar_url,session['user_id']))
        else:
            db_execute(conn, f'UPDATE users SET bio={PH},display_name={PH},email={PH},whatsapp={PH},github={PH},contact={PH} WHERE id={PH}',
                (bio,display_name,email,whatsapp,github,contact,session['user_id']))
        conn.commit()
    finally: conn.close()
    return redirect(url_for('profile', username=session['username']))

# ═══════════════════════════════════════════════════════════════════════════════
#  EMAIL HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

EMAIL_CONFIGURED = bool(os.environ.get('MAIL_USERNAME') and os.environ.get('MAIL_PASSWORD'))

def send_reset_email(to_address, username, reset_url):
    mail_host = os.environ.get('MAIL_HOST', 'smtp.gmail.com')
    mail_port = int(os.environ.get('MAIL_PORT', 587))
    mail_user = os.environ.get('MAIL_USERNAME', '')
    mail_pass = os.environ.get('MAIL_PASSWORD', '')
    mail_from = os.environ.get('MAIL_FROM', mail_user)
    app_name  = os.environ.get('APP_NAME', 'DevTrack')

    html_body = f"""<!DOCTYPE html><html><body style="margin:0;padding:0;background:#13110f;font-family:'Segoe UI',Arial,sans-serif">
  <table width="100%" cellpadding="0" cellspacing="0" style="padding:40px 20px">
    <tr><td align="center">
      <table width="520" cellpadding="0" cellspacing="0" style="background:#201d1a;border:1px solid #4a4440;border-radius:12px;overflow:hidden">
        <tr><td style="background:linear-gradient(90deg,#e8956d,#c4a882);height:4px"></td></tr>
        <tr><td style="padding:32px 36px 0"><p style="font-size:1.4rem;font-weight:700;color:#e8956d;margin:0">dev<span style="color:#c4bdb5">Track</span></p></td></tr>
        <tr><td style="padding:28px 36px">
          <h1 style="font-size:1.2rem;color:#f0ebe4;margin:0 0 12px">Password Reset Request</h1>
          <p style="color:#c4bdb5;font-size:0.9rem;line-height:1.7;margin:0 0 24px">
            Hi <strong style="color:#f0ebe4">{username}</strong>,<br>
            Click the button below to reset your password. This link expires in <strong>1 hour</strong>.
          </p>
          <table cellpadding="0" cellspacing="0"><tr><td>
            <a href="{reset_url}" style="display:inline-block;background:#e8956d;color:#fff;font-size:0.9rem;font-weight:600;padding:13px 28px;border-radius:6px;text-decoration:none">Reset My Password →</a>
          </td></tr></table>
          <p style="color:#7d7570;font-size:0.78rem;margin:20px 0 0">Or paste: <span style="color:#e8956d;word-break:break-all">{reset_url}</span></p>
        </td></tr>
        <tr><td style="padding:20px 36px 28px;border-top:1px solid #37322d">
          <p style="color:#7d7570;font-size:0.75rem;margin:0">If you didn't request this, ignore this email. — The {app_name} Team</p>
        </td></tr>
      </table>
    </td></tr>
  </table>
</body></html>"""

    msg = MIMEMultipart('alternative')
    msg['Subject'] = f'[{app_name}] Reset your password'
    msg['From']    = f'{app_name} <{mail_from}>'
    msg['To']      = to_address
    msg.attach(MIMEText(f'Reset your password: {reset_url}', 'plain'))
    msg.attach(MIMEText(html_body, 'html'))
    with smtplib.SMTP(mail_host, mail_port) as server:
        server.ehlo(); server.starttls()
        server.login(mail_user, mail_pass)
        server.sendmail(mail_from, to_address, msg.as_string())

# ═══════════════════════════════════════════════════════════════════════════════
#  PASSWORD ROUTES
# ═══════════════════════════════════════════════════════════════════════════════

@app.route('/profile/change-password', methods=['POST'])
@login_required
def change_password():
    current_pw = request.form.get('current_password', '')
    new_pw     = request.form.get('new_password', '').strip()
    confirm_pw = request.form.get('confirm_password', '').strip()
    if len(new_pw) < 6:
        flash('New password must be at least 6 characters.', 'error')
        return redirect(url_for('profile', username=session['username']))
    if new_pw != confirm_pw:
        flash('New passwords do not match.', 'error')
        return redirect(url_for('profile', username=session['username']))
    conn = get_db()
    try:
        user = db_fetchone(conn, f'SELECT password FROM users WHERE id={PH}', (session['user_id'],))
        if not check_password_hash(user['password'], current_pw):
            flash('Current password is incorrect.', 'error')
            return redirect(url_for('profile', username=session['username']))
        db_execute(conn, f'UPDATE users SET password={PH} WHERE id={PH}',
                   (generate_password_hash(new_pw), session['user_id']))
        conn.commit()
    finally: conn.close()
    flash('Password changed successfully!', 'success')
    return redirect(url_for('profile', username=session['username']))

@app.route('/profile/set-security', methods=['POST'])
@login_required
def set_security():
    question = request.form.get('security_question', '').strip()
    answer   = request.form.get('security_answer', '').strip().lower()
    if not question or not answer:
        flash('Please provide both a question and an answer.', 'error')
        return redirect(url_for('profile', username=session['username']))
    conn = get_db()
    try:
        db_execute(conn, f'UPDATE users SET security_question={PH},security_answer={PH} WHERE id={PH}',
                   (question, generate_password_hash(answer), session['user_id']))
        conn.commit()
    finally: conn.close()
    flash('Security question saved!', 'success')
    return redirect(url_for('profile', username=session['username']))

def _mask_email(email):
    if not email or '@' not in email: return ''
    local, domain = email.split('@', 1)
    return local[0] + '***@' + domain

@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        conn = get_db()
        try: user = db_fetchone(conn, f'SELECT id, email, security_question FROM users WHERE username={PH}', (username,))
        finally: conn.close()
        if not user:
            flash('If that account exists, recovery options will be shown.', 'success')
            return render_template('forgot_password.html', step='sent')
        has_email    = bool(user.get('email') and EMAIL_CONFIGURED)
        has_security = bool(user.get('security_question'))
        if not has_email and not has_security:
            flash('No recovery method set up for this account.', 'error')
            return render_template('forgot_password.html', step='username')
        return render_template('forgot_password.html', step='choose', username=username,
            has_email=has_email, has_security=has_security,
            email_hint=_mask_email(user.get('email','')) if has_email else '')
    return render_template('forgot_password.html', step='username')

@app.route('/forgot-password/send-email', methods=['POST'])
def send_reset_email_route():
    username = request.form.get('username', '').strip()
    conn = get_db()
    try: user = db_fetchone(conn, f'SELECT id, email, username FROM users WHERE username={PH}', (username,))
    finally: conn.close()
    if not user or not user.get('email'):
        flash('Could not send reset email.', 'error')
        return redirect(url_for('forgot_password'))
    token  = secrets.token_urlsafe(48)
    expiry = (datetime.utcnow() + timedelta(hours=1)).isoformat()
    conn = get_db()
    try:
        db_execute(conn, f'UPDATE users SET reset_token={PH},reset_token_expiry={PH} WHERE id={PH}',
                   (token, expiry, user['id']))
        conn.commit()
    finally: conn.close()
    reset_url = request.host_url.rstrip('/') + url_for('reset_password_page', token=token)
    try:
        send_reset_email(user['email'], user['username'], reset_url)
        flash('Reset link sent! Check your inbox (and spam folder).', 'success')
        return render_template('forgot_password.html', step='sent')
    except Exception as e:
        app.logger.error(f'Email send failed: {e}')
        flash(f'Failed to send email. Check your MAIL_* settings in .env', 'error')
        return redirect(url_for('forgot_password'))

@app.route('/forgot-password/security', methods=['POST'])
def security_question_step():
    username = request.form.get('username', '').strip()
    conn = get_db()
    try: user = db_fetchone(conn, f'SELECT security_question FROM users WHERE username={PH}', (username,))
    finally: conn.close()
    if not user or not user.get('security_question'):
        flash('No security question found.', 'error')
        return redirect(url_for('forgot_password'))
    return render_template('forgot_password.html', step='answer', username=username, question=user['security_question'])

@app.route('/forgot-password/verify', methods=['POST'])
def verify_security():
    username = request.form.get('username', '').strip()
    answer   = request.form.get('answer', '').strip().lower()
    conn = get_db()
    try: user = db_fetchone(conn, f'SELECT id, security_answer, security_question FROM users WHERE username={PH}', (username,))
    finally: conn.close()
    if not user or not user.get('security_answer'):
        flash('Could not verify identity.', 'error')
        return redirect(url_for('forgot_password'))
    if not check_password_hash(user['security_answer'], answer):
        flash('Incorrect answer. Please try again.', 'error')
        return render_template('forgot_password.html', step='answer', username=username, question=user['security_question'])
    token  = secrets.token_urlsafe(48)
    expiry = (datetime.utcnow() + timedelta(minutes=15)).isoformat()
    conn = get_db()
    try:
        db_execute(conn, f'UPDATE users SET reset_token={PH},reset_token_expiry={PH} WHERE id={PH}',
                   (token, expiry, user['id']))
        conn.commit()
    finally: conn.close()
    return redirect(url_for('reset_password_page', token=token))

@app.route('/reset-password/<token>', methods=['GET'])
def reset_password_page(token):
    conn = get_db()
    try: user = db_fetchone(conn, f'SELECT id, username, reset_token_expiry FROM users WHERE reset_token={PH}', (token,))
    finally: conn.close()
    if not user:
        flash('This reset link is invalid or has already been used.', 'error')
        return redirect(url_for('forgot_password'))
    try:
        if datetime.utcnow() > datetime.fromisoformat(user['reset_token_expiry']):
            flash('This reset link has expired. Please request a new one.', 'error')
            return redirect(url_for('forgot_password'))
    except Exception:
        flash('Invalid reset link.', 'error')
        return redirect(url_for('forgot_password'))
    return render_template('forgot_password.html', step='reset', token=token, username=user['username'])

@app.route('/reset-password/<token>', methods=['POST'])
def reset_password(token):
    new_pw  = request.form.get('new_password', '').strip()
    confirm = request.form.get('confirm_password', '').strip()
    if len(new_pw) < 6:
        flash('Password must be at least 6 characters.', 'error')
        return render_template('forgot_password.html', step='reset', token=token)
    if new_pw != confirm:
        flash('Passwords do not match.', 'error')
        return render_template('forgot_password.html', step='reset', token=token)
    conn = get_db()
    try:
        user = db_fetchone(conn, f'SELECT id, reset_token_expiry FROM users WHERE reset_token={PH}', (token,))
        if not user:
            flash('Invalid or already-used reset link.', 'error')
            return redirect(url_for('forgot_password'))
        try:
            if datetime.utcnow() > datetime.fromisoformat(user['reset_token_expiry']):
                flash('Reset link expired.', 'error')
                return redirect(url_for('forgot_password'))
        except Exception:
            flash('Invalid reset link.', 'error')
            return redirect(url_for('forgot_password'))
        db_execute(conn, f"UPDATE users SET password={PH},reset_token='',reset_token_expiry='' WHERE id={PH}",
                   (generate_password_hash(new_pw), user['id']))
        conn.commit()
    finally: conn.close()
    flash('Password reset! You can now log in.', 'success')
    return redirect(url_for('login'))

# ═══════════════════════════════════════════════════════════════════════════════
#  CHAT
# ═══════════════════════════════════════════════════════════════════════════════

@app.route('/chat')
@login_required
def chat():
    user    = current_user()
    room_id = request.args.get('room', type=int)
    rooms   = get_user_rooms(user['id'])
    conn    = get_db()
    try:
        if room_id:
            messages = db_fetchall(conn, f'''SELECT m.*, u.username, u.avatar_color FROM chat_messages m
                JOIN users u ON m.user_id=u.id WHERE m.room_id={PH}
                ORDER BY m.created_at DESC LIMIT 100''', (room_id,))
            members = db_fetchall(conn, f'''SELECT u.id, u.username, u.avatar_color FROM room_members rm
                JOIN users u ON u.id=rm.user_id WHERE rm.room_id={PH}''', (room_id,))
        else:
            messages = db_fetchall(conn, '''SELECT m.*, u.username, u.avatar_color FROM chat_messages m
                JOIN users u ON m.user_id=u.id WHERE m.room_id IS NULL
                ORDER BY m.created_at DESC LIMIT 100''')
            members = db_fetchall(conn, 'SELECT id, username, avatar_color FROM users ORDER BY username')
    finally: conn.close()
    return render_template('chat.html', user=user, messages=list(reversed(messages)),
        members=members, rooms=rooms, current_room=room_id)

@app.route('/chat/send', methods=['POST'])
@login_required
def chat_send():
    content = request.form.get('content','').strip()
    room_id = request.form.get('room_id') or None
    if content:
        conn = get_db()
        try:
            db_execute(conn, f'INSERT INTO chat_messages (user_id,room_id,content) VALUES ({PH},{PH},{PH})',
                       (session['user_id'], room_id, content))
            conn.commit()
        finally: conn.close()
    return redirect(url_for('chat', room=room_id) if room_id else url_for('chat'))

@app.route('/chat/poll')
@login_required
def chat_poll():
    after_id = request.args.get('after', 0, type=int)
    room_id  = request.args.get('room', type=int)
    conn = get_db()
    try:
        if room_id:
            msgs = db_fetchall(conn, f'''SELECT m.*, u.username, u.avatar_color FROM chat_messages m
                JOIN users u ON m.user_id=u.id WHERE m.id>{PH} AND m.room_id={PH}
                ORDER BY m.created_at ASC LIMIT 50''', (after_id, room_id))
        else:
            msgs = db_fetchall(conn, f'''SELECT m.*, u.username, u.avatar_color FROM chat_messages m
                JOIN users u ON m.user_id=u.id WHERE m.id>{PH} AND m.room_id IS NULL
                ORDER BY m.created_at ASC LIMIT 50''', (after_id,))
    finally: conn.close()
    return jsonify(msgs)

# ═══════════════════════════════════════════════════════════════════════════════
#  CHALLENGES
# ═══════════════════════════════════════════════════════════════════════════════

@app.route('/challenges')
@login_required
def challenges():
    user        = current_user()
    diff_filter = request.args.get('diff','')
    cat_filter  = request.args.get('cat','')
    room_id     = request.args.get('room', type=int)
    rooms       = get_user_rooms(user['id'])
    conn        = get_db()
    try:
        room_ids = [r['id'] for r in rooms]
        conditions = []; params = [user['id']]
        if room_id:
            conditions.append(f'c.room_id={PH}'); params.append(room_id)
        elif room_ids:
            ph = ','.join([PH]*len(room_ids))
            conditions.append(f'(c.room_id IS NULL OR c.room_id IN ({ph}))')
            params.extend(room_ids)
        else:
            conditions.append('c.room_id IS NULL')
        if diff_filter: conditions.append(f'c.difficulty={PH}'); params.append(diff_filter)
        if cat_filter:  conditions.append(f'c.category={PH}');   params.append(cat_filter)
        where = ' AND '.join(conditions) if conditions else '1=1'
        all_challenges = db_fetchall(conn, f'''SELECT c.*, u.username, u.avatar_color,
            (SELECT COUNT(*) FROM challenge_submissions cs WHERE cs.challenge_id=c.id) as sub_count,
            (SELECT COUNT(*) FROM challenge_submissions cs WHERE cs.challenge_id=c.id AND cs.user_id={PH}) as my_sub_count
            FROM challenges c JOIN users u ON c.author_id=u.id
            WHERE {where} ORDER BY c.created_at DESC''', params)
        categories  = db_fetchall(conn, 'SELECT DISTINCT category FROM challenges ORDER BY category')
        leaderboard = db_fetchall(conn, f'''SELECT u.id, u.username, u.avatar_color,
            COUNT(DISTINCT cs.challenge_id) as solved, COALESCE(SUM(c.points),0) as total_points
            FROM users u LEFT JOIN challenge_submissions cs ON cs.user_id=u.id
            LEFT JOIN challenges c ON c.id=cs.challenge_id
            GROUP BY u.id, u.username, u.avatar_color ORDER BY total_points DESC, solved DESC''')
    finally: conn.close()
    return render_template('challenges.html', user=user, challenges=all_challenges,
        categories=categories, leaderboard=leaderboard, diff_filter=diff_filter,
        cat_filter=cat_filter, rooms=rooms, current_room=room_id)

@app.route('/challenges/add', methods=['POST'])
@login_required
def add_challenge():
    room_id = request.form.get('room_id') or None
    conn = get_db()
    try:
        db_execute(conn, f'''INSERT INTO challenges (author_id,room_id,title,description,difficulty,category,starter_code,expected_output,points)
            VALUES ({PH},{PH},{PH},{PH},{PH},{PH},{PH},{PH},{PH})''',
            (session['user_id'], room_id, request.form['title'].strip(), request.form['description'].strip(),
             request.form.get('difficulty','medium'), request.form.get('category','Algorithms'),
             request.form.get('starter_code',''), request.form.get('expected_output',''),
             int(request.form.get('points',10))))
        conn.commit()
    finally: conn.close()
    return redirect(url_for('challenges'))

@app.route('/challenges/<int:cid>')
@login_required
def view_challenge(cid):
    user = current_user()
    conn = get_db()
    try:
        challenge = db_fetchone(conn, f'''SELECT c.*, u.username, u.avatar_color FROM challenges c
            JOIN users u ON c.author_id=u.id WHERE c.id={PH}''', (cid,))
        if not challenge: return redirect(url_for('challenges'))
        submissions = db_fetchall(conn, f'''SELECT cs.*, u.username, u.avatar_color FROM challenge_submissions cs
            JOIN users u ON cs.user_id=u.id WHERE cs.challenge_id={PH} ORDER BY cs.created_at DESC''', (cid,))
        my_sub = db_fetchone(conn, f'''SELECT * FROM challenge_submissions WHERE challenge_id={PH} AND user_id={PH}
            ORDER BY created_at DESC LIMIT 1''', (cid, user['id']))
    finally: conn.close()
    return render_template('challenge_detail.html', user=user, challenge=challenge,
        submissions=submissions, my_sub=my_sub)

@app.route('/challenges/<int:cid>/submit', methods=['POST'])
@login_required
def submit_challenge(cid):
    code = request.form.get('code','').strip()
    if code:
        conn = get_db()
        try:
            db_execute(conn, f'''INSERT INTO challenge_submissions (challenge_id,user_id,code,language,status,note)
                VALUES ({PH},{PH},{PH},{PH},{PH},{PH})''',
                (cid, session['user_id'], code, request.form.get('language','python'),
                 request.form.get('status','submitted'), request.form.get('note','').strip()))
            conn.commit()
        finally: conn.close()
    return redirect(url_for('view_challenge', cid=cid))

@app.route('/challenges/<int:cid>/delete', methods=['POST'])
@login_required
def delete_challenge(cid):
    conn = get_db()
    try:
        db_execute(conn, f'DELETE FROM challenges WHERE id={PH} AND author_id={PH}', (cid, session['user_id']))
        db_execute(conn, f'DELETE FROM challenge_submissions WHERE challenge_id={PH}', (cid,))
        conn.commit()
    finally: conn.close()
    return redirect(url_for('challenges'))

# ═══════════════════════════════════════════════════════════════════════════════
if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    debug = not USE_POSTGRES  # never debug in production
    print(f"DevTrack running at http://localhost:{port} | DB: {'PostgreSQL' if USE_POSTGRES else 'SQLite'} | Avatars: {'Cloudinary' if USE_CLOUDINARY else 'Local'}")
    app.run(debug=debug, host='0.0.0.0', port=port)
