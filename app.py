#@author M U Adarsha
import os
from datetime import date, datetime
from flask import Flask, render_template, request, redirect, url_for, session, flash, send_from_directory, g
import sqlite3
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.secret_key = "your_secret_key_change_in_production" 
DATABASE = "task_management.db"

# ---------------------------- FILE UPLOADS ----------------------------
UPLOAD_FOLDER = os.path.join(os.path.dirname(__file__), 'uploads')
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
ALLOWED_EXTENSIONS = {"pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt", "png", "jpg", "jpeg", "zip", "rar"}

def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS

# ---------------------------- DATABASE CONNECTION ----------------------------
def get_db():
    if 'db' not in g:
        db = sqlite3.connect(DATABASE, timeout=30.0)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL;")
        db.execute("PRAGMA busy_timeout = 10000;")
        db.execute("PRAGMA foreign_keys = ON;")
        g.db = db
    return g.db

@app.teardown_appcontext
def close_db(error):
    db = g.pop('db', None)
    if db is not None:
        db.close()

def init_db():
    with app.app_context():
        db = get_db()
        cursor = db.cursor()

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            role TEXT NOT NULL,
            department TEXT NOT NULL
        )""")

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT,
            department TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Pending',
            due_date TEXT,
            progress INTEGER DEFAULT 0,
            priority TEXT DEFAULT 'Medium',
            attachment TEXT,
            created_at TEXT DEFAULT (datetime('now'))
        )""")

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS task_assignments (
            task_id INTEGER NOT NULL,
            lecturer TEXT NOT NULL,
            PRIMARY KEY (task_id, lecturer),
            FOREIGN KEY (task_id) REFERENCES tasks (id) ON DELETE CASCADE
        )""")

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS task_comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL,
            lecturer TEXT NOT NULL,
            comment TEXT NOT NULL,
            created_at TEXT DEFAULT (datetime('now'))
        )""")

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS leave_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lecturer TEXT NOT NULL,
            department TEXT NOT NULL,
            from_date TEXT NOT NULL,
            to_date TEXT NOT NULL,
            reason TEXT,
            status TEXT DEFAULT 'Pending',
            created_at TEXT DEFAULT (datetime('now'))
        )""")

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS lecturer_uploads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lecturer TEXT NOT NULL,
            department TEXT NOT NULL,
            filename TEXT NOT NULL,
            original_name TEXT NOT NULL,
            note TEXT,
            created_at TEXT DEFAULT (datetime('now'))
        )""")

        db.commit()

# Run once on startup
init_db()

# ---------------------------- HELPERS ----------------------------
def get_lecturers_by_department(dept):
    cur = get_db().cursor()
    cur.execute("SELECT username FROM users WHERE role='lecturer' AND department=?", (dept,))
    return [row["username"] for row in cur.fetchall()]

def get_user(username):
    cur = get_db().cursor()
    cur.execute("SELECT * FROM users WHERE username=?", (username,))
    return cur.fetchone()

def get_task(task_id):
    cur = get_db().cursor()
    cur.execute("SELECT * FROM tasks WHERE id=?", (task_id,))
    return cur.fetchone()

def get_task_assignees(task_id):
    cur = get_db().cursor()
    cur.execute("SELECT lecturer FROM task_assignments WHERE task_id=?", (task_id,))
    return [row["lecturer"] for row in cur.fetchall()]

def validate_future_date(iso_date_str):
    try:
        d = datetime.strptime(iso_date_str, "%Y-%m-%d").date()
        return d >= date.today()  # Allows today and future
    except:
        return False

# ---------------------------- ROUTES ----------------------------
@app.route("/")
def home():
    return render_template("login.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form["username"].strip()
        password = request.form["password"]
        user = get_user(username)
        if user and check_password_hash(user["password"], password):
            session["username"] = username
            session["role"] = user["role"]
            session["department"] = user["department"]
            if user["role"] == "hod":
                return redirect(url_for("dashboard_hod"))
            else:
                return redirect(url_for("dashboard_lecturer"))
        flash("Invalid username or password.", "error")
        return render_template("login.html")
    return render_template("login.html")

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form["username"].strip()
        password = generate_password_hash(request.form["password"])
        role = request.form["role"]
        department = request.form["department"]
        try:
            db = get_db()
            db.execute(
                "INSERT INTO users (username, password, role, department) VALUES (?, ?, ?, ?)",
                (username, password, role, department),
            )
            db.commit()
            flash("Registration successful! Please log in.", "success")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("Username already exists.", "error")
        return render_template("register.html")
    return render_template("register.html")

@app.route("/forgot_password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        username = request.form["username"].strip()
        new_password = generate_password_hash(request.form["new_password"])
        user = get_user(username)
        if user:
            db = get_db()
            db.execute("UPDATE users SET password = ? WHERE username = ?", (new_password, username))
            db.commit()
            flash("Password updated successfully!", "success")
        else:
            flash("No account found with that username.", "error")
        return render_template("forgot_password.html")
    return render_template("forgot_password.html")

@app.route('/add_task', methods=['GET', 'POST'])
def add_task():
    if session.get("role") != "hod":
        flash("Access denied. Only HoD can add tasks.", "error")
        return redirect(url_for("login"))

    department = session["department"]
    lecturers = get_lecturers_by_department(department)
    
    if not lecturers:
        flash("No lecturers in your department. Register some first.", "error")
        return redirect(url_for('dashboard_hod'))

    if request.method == 'POST':
        title = request.form.get('title', '').strip()
        description = request.form.get('description', '').strip()
        due_date = request.form.get('due_date')
        priority = request.form.get('priority', 'Medium')
        assignees = request.form.getlist('assigned_to')  # Works with checkboxes

        # Debug prints (remove after testing)
        print(f"DEBUG: title='{title}', assignees={assignees}, due_date='{due_date}'")

        errors = []
        if not title:
            errors.append("Title is required")
        if not assignees:
            errors.append("Please assign at least one lecturer")
        if not due_date:
            errors.append("Due date is required")
        elif not validate_future_date(due_date):
            errors.append("Due date must be today or in the future")

        if errors:
            for error in errors:
                flash(error, "error")
            return render_template('add_task.html', lecturers=lecturers)

        attachment = None
        if 'attachment' in request.files:
            file = request.files["attachment"]
            if file and file.filename and allowed_file(file.filename):
                filename = secure_filename(f"HOD_{datetime.now().strftime('%Y%m%d%H%M%S')}_{file.filename}")
                file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
                attachment = filename

        db = get_db()
        cursor = db.cursor()
        cursor.execute("""
            INSERT INTO tasks (title, description, department, status, due_date, priority, attachment)
            VALUES (?, ?, ?, 'Pending', ?, ?, ?)
        """, (title, description, department, due_date, priority, attachment))
        
        task_id = cursor.lastrowid

        # Insert assignments
        for lec in assignees:
            if lec in lecturers:
                cursor.execute("INSERT OR IGNORE INTO task_assignments (task_id, lecturer) VALUES (?, ?)", (task_id, lec))

        db.commit()
        flash(f"Task '{title}' assigned to {len(assignees)} lecturer(s)!", "success")
        return redirect(url_for('dashboard_hod'))

    return render_template('add_task.html', lecturers=lecturers)

@app.route('/dashboard_hod')
def dashboard_hod():
    if 'username' not in session or session.get('role') != 'hod':
        return redirect(url_for('login'))

    department = session['department']
    db = get_db()

    # Tasks + assignees
    tasks = db.execute("SELECT * FROM tasks WHERE department = ? ORDER BY created_at DESC", (department,)).fetchall()
    task_assignees = {task['id']: ', '.join(get_task_assignees(task['id'])) or 'None' for task in tasks}

    # Stats by status
    stats_rows = db.execute("SELECT status, COUNT(*) as count FROM tasks WHERE department = ? GROUP BY status", (department,)).fetchall()
    stats = {row['status']: row['count'] for row in stats_rows}

    # Fetch comments for all tasks
    task_comments = {}
    for task in tasks:
        comments = db.execute("""
            SELECT tc.*, u.username as lecturer_name 
            FROM task_comments tc 
            JOIN users u ON tc.lecturer = u.username 
            WHERE tc.task_id = ? 
            ORDER BY tc.created_at
        """, (task['id'],)).fetchall()
        task_comments[task['id']] = comments

    # Pending leaves
    leaves = db.execute("""
        SELECT * FROM leave_requests WHERE department = ? AND status = 'Pending' ORDER BY created_at DESC
    """, (department,)).fetchall()

    # Uploads
    uploads = db.execute("""
        SELECT * FROM lecturer_uploads WHERE department = ? ORDER BY created_at DESC
    """, (department,)).fetchall()

    lecturers = get_lecturers_by_department(department)

    return render_template('dashboard_hod.html',
                          tasks=tasks,
                          task_assignees=task_assignees,
                          task_comments=task_comments,
                          stats=stats,
                          leaves=leaves,
                          uploads=uploads,
                          lecturers=lecturers)

@app.route('/dashboard_lecturer')
def dashboard_lecturer():
    if 'username' not in session or session.get('role') != 'lecturer':
        return redirect(url_for('login'))

    username = session['username']
    department = session['department']
    db = get_db()

    # My tasks
    tasks = db.execute("""
        SELECT t.* FROM tasks t
        JOIN task_assignments ta ON t.id = ta.task_id
        WHERE ta.lecturer = ? AND t.department = ?
        ORDER BY t.due_date
    """, (username, department)).fetchall()

    # My leaves
    leaves = db.execute("""
        SELECT * FROM leave_requests WHERE lecturer = ? ORDER BY created_at DESC
    """, (username,)).fetchall()

    return render_template('dashboard_lecturer.html', tasks=tasks, leaves=leaves)

@app.route("/task/<int:task_id>/edit", methods=["GET", "POST"])
def edit_task(task_id):
    if session.get("role") != "hod":
        return redirect(url_for("login"))
    task = get_task(task_id)
    if not task:
        flash("Task not found.", "error")
        return redirect(url_for('dashboard_hod'))
    department = session["department"]
    lecturers = get_lecturers_by_department(department)
    current_assignees = get_task_assignees(task_id)

    if request.method == "POST":
        title = request.form["title"].strip()
        description = request.form["description"].strip()
        status = request.form["status"]
        due_date = request.form["due_date"]
        priority = request.form["priority"]
        assignees = request.form.getlist("assigned_to")

        if not title or not assignees or not validate_future_date(due_date):
            flash("Invalid: Title, assignee(s), and future due date required.", "error")
            return render_template('edit_task.html', task=task, lecturers=lecturers, current_assignees=current_assignees)

        progress = 100 if status == "Completed" else task["progress"]

        attachment = task["attachment"]
        if 'attachment' in request.files:
            file = request.files["attachment"]
            if file and file.filename and allowed_file(file.filename):
                filename = secure_filename(f"HOD_{datetime.now().strftime('%Y%m%d%H%M%S')}_{file.filename}")
                file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
                attachment = filename

        db = get_db()
        db.execute("""
            UPDATE tasks SET title=?, description=?, status=?, due_date=?, progress=?, priority=?, attachment=?
            WHERE id=?
        """, (title, description, status, due_date, progress, priority, attachment, task_id))

        db.execute("DELETE FROM task_assignments WHERE task_id=?", (task_id,))
        for lec in assignees:
            db.execute("INSERT OR IGNORE INTO task_assignments (task_id, lecturer) VALUES (?, ?)", (task_id, lec))

        db.commit()
        return redirect(url_for('dashboard_hod'))

    return render_template('edit_task.html', task=task, lecturers=lecturers, current_assignees=current_assignees)

@app.route("/task/<int:task_id>/delete", methods=["POST"])
def delete_task(task_id):
    if session.get("role") != "hod":
        return redirect(url_for("login"))
    db = get_db()
    db.execute("DELETE FROM tasks WHERE id=?", (task_id,))
    db.commit()
    flash("Task deleted.", "success")
    return redirect(url_for('dashboard_hod'))

@app.route("/task/<int:task_id>/comment", methods=["POST"])
def add_comment(task_id):
    if session.get("role") != "lecturer":
        return redirect(url_for("login"))
    comment = request.form.get("comment", "").strip()
    if not comment:
        flash("Comment cannot be empty.", "error")
        return redirect(url_for("dashboard_lecturer"))

    db = get_db()
    db.execute("INSERT INTO task_comments (task_id, lecturer, comment) VALUES (?, ?, ?)",
               (task_id, session["username"], comment))
    db.commit()
    flash("Comment added.", "success")
    return redirect(url_for("dashboard_lecturer"))

@app.route("/request_leave", methods=["POST"])
def request_leave():
    if session.get("role") != "lecturer":
        return redirect(url_for("login"))

    from_date = request.form["from_date"]
    to_date = request.form["to_date"]
    reason = request.form.get("reason", "").strip()

    try:
        f = datetime.strptime(from_date, "%Y-%m-%d").date()
        t = datetime.strptime(to_date, "%Y-%m-%d").date()
        if f < date.today() or t < f:
            raise ValueError()
    except:
        flash("Invalid leave dates.", "error")
        return redirect(url_for("dashboard_lecturer"))

    db = get_db()
    db.execute("INSERT INTO leave_requests (lecturer, department, from_date, to_date, reason) VALUES (?, ?, ?, ?, ?)",
               (session["username"], session["department"], from_date, to_date, reason))
    db.commit()
    flash("Leave request submitted.", "success")
    return redirect(url_for("dashboard_lecturer"))

@app.route("/leaves/<int:leave_id>/approve", methods=["POST"])
def approve_leave(leave_id):
    if session.get("role") != "hod": return redirect(url_for("login"))
    get_db().execute("UPDATE leave_requests SET status='Approved' WHERE id=?", (leave_id,))
    get_db().commit()
    return redirect(url_for("dashboard_hod"))

@app.route("/leaves/<int:leave_id>/reject", methods=["POST"])
def reject_leave(leave_id):
    if session.get("role") != "hod": return redirect(url_for("login"))
    get_db().execute("UPDATE leave_requests SET status='Rejected' WHERE id=?", (leave_id,))
    get_db().commit()
    return redirect(url_for("dashboard_hod"))

@app.route("/update_progress", methods=["POST"])
def update_progress():
    if session.get("role") != "lecturer":
        return redirect(url_for("login"))
    task_id = request.form["task_id"]
    progress = request.form["progress"]
    db = get_db()
    db.execute("UPDATE tasks SET progress=? WHERE id=?", (progress, task_id))
    db.commit()
    flash("Progress updated.", "success")
    return redirect(url_for("dashboard_lecturer"))

@app.route("/upload_to_hod", methods=["POST"])
def upload_to_hod():
    if session.get("role") != "lecturer":
        return redirect(url_for("login"))

    note = request.form.get("note", "").strip()
    file = request.files.get("file")
    if not file or not file.filename or not allowed_file(file.filename):
        flash("Invalid or unsupported file.", "error")
        return redirect(url_for("dashboard_lecturer"))

    safe_name = secure_filename(f"LEC_{session['username']}_{datetime.now().strftime('%Y%m%d%H%M%S')}_{file.filename}")
    file.save(os.path.join(app.config["UPLOAD_FOLDER"], safe_name))

    db = get_db()
    db.execute("INSERT INTO lecturer_uploads (lecturer, department, filename, original_name, note) VALUES (?, ?, ?, ?, ?)",
               (session["username"], session["department"], safe_name, file.filename, note))
    db.commit()
    flash("File uploaded to HoD.", "success")
    return redirect(url_for("dashboard_lecturer"))

@app.route("/uploads/<path:filename>")
def serve_upload(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename, as_attachment=True)

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)