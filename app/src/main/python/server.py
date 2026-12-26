import sqlite3, hashlib, secrets, mimetypes, json
from datetime import datetime
from pathlib import Path
from starlette.applications import Starlette
from starlette.responses import JSONResponse, HTMLResponse, FileResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
import uvicorn

BASE_DIR = Path(".")
DB_PATH = BASE_DIR / "hub.db"
UPLOAD_DIR = BASE_DIR / "uploads"

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def hash_pw(pw: str) -> str:
    return hashlib.sha256(("hub_salt_v1_" + pw).encode()).hexdigest()

def init_db():
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    conn = get_db()
    c = conn.cursor()
    c.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL, password TEXT NOT NULL, display_name TEXT DEFAULT '', bio TEXT DEFAULT '', avatar TEXT DEFAULT '', is_admin INTEGER DEFAULT 0, is_banned INTEGER DEFAULT 0, created_at TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, user_id INTEGER NOT NULL)")
    c.execute("CREATE TABLE IF NOT EXISTS videos (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, title TEXT NOT NULL, description TEXT DEFAULT '', filename TEXT NOT NULL, created_at TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS video_comments (id INTEGER PRIMARY KEY AUTOINCREMENT, video_id INTEGER NOT NULL, user_id INTEGER NOT NULL, text TEXT NOT NULL, created_at TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS chats (id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL, title TEXT DEFAULT '', owner_id INTEGER NOT NULL, created_at TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS chat_members (chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL, role TEXT DEFAULT 'member', PRIMARY KEY (chat_id, user_id))")
    c.execute("CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL, text TEXT DEFAULT '', file_name TEXT DEFAULT '', orig_name TEXT DEFAULT '', file_type TEXT DEFAULT '', created_at TEXT)")
    if not c.execute("SELECT id FROM users WHERE username='admin'").fetchone():
        c.execute("INSERT INTO users (username, password, display_name, is_admin, created_at) VALUES (?,?,?,?,?)", ("admin", hash_pw("admin123"), "Admin", 1, datetime.now().isoformat()))
    conn.commit()
    conn.close()

def get_user(request):
    token = request.headers.get("Authorization", "").replace("Bearer ", "").strip() or request.query_params.get("token", "")
    if not token: return None
    conn = get_db()
    row = conn.execute("SELECT u.* FROM sessions s JOIN users u ON s.user_id=u.id WHERE s.token=?", (token,)).fetchone()
    conn.close()
    return dict(row) if row and not row["is_banned"] else None

def safe_user(u):
    if not u: return None
    return {"id": u["id"], "username": u["username"], "display_name": u["display_name"] or u["username"], "bio": u["bio"], "avatar": u["avatar"], "is_admin": bool(u["is_admin"]), "is_banned": bool(u["is_banned"])}

ws_clients = {}

async def ws_chat(websocket: WebSocket):
    await websocket.accept()
    token = websocket.query_params.get("token", "")
    chat_id = int(websocket.query_params.get("chat_id", "0"))
    conn = get_db()
    u = conn.execute("SELECT u.id FROM sessions s JOIN users u ON s.user_id=u.id WHERE s.token=? AND u.is_banned=0", (token,)).fetchone()
    conn.close()
    if not u or not chat_id:
        await websocket.close()
        return
    ws_clients.setdefault(chat_id, []).append(websocket)
    try:
        while True: await websocket.receive_text()
    except WebSocketDisconnect:
        if chat_id in ws_clients and websocket in ws_clients[chat_id]:
            ws_clients[chat_id].remove(websocket)

async def broadcast_chat(chat_id: int, payload: dict):
    data = json.dumps(payload)
    for ws in list(ws_clients.get(chat_id, [])):
        try: await ws.send_text(data)
        except Exception:
            if ws in ws_clients.get(chat_id, []): ws_clients[chat_id].remove(ws)

async def api_login(request):
    b = await request.json()
    u_name, pw = b.get("username", "").strip().lower(), b.get("password", "")
    conn = get_db()
    u = conn.execute("SELECT * FROM users WHERE username=?", (u_name,)).fetchone()
    if not u or u["password"] != hash_pw(pw):
        conn.close(); return JSONResponse({"error": "Неверный логин или пароль"}, status_code=400)
    if u["is_banned"]:
        conn.close(); return JSONResponse({"error": "Аккаунт заблокирован"}, status_code=403)
    token = secrets.token_hex(24)
    conn.execute("INSERT INTO sessions (token, user_id) VALUES (?,?)", (token, u["id"]))
    conn.commit(); conn.close()
    return JSONResponse({"token": token, "user": safe_user(dict(u))})

async def api_register(request):
    return JSONResponse({"error": "Регистрация отключена. Аккаунты создаёт только администратор."}, status_code=403)

async def _api_register_disabled(request):
    b = await request.json()
    u_name, pw = b.get("username", "").strip().lower(), b.get("password", "")
    d_name = b.get("display_name", "").strip() or u_name
    if len(u_name) < 2 or len(pw) < 3:
        return JSONResponse({"error": "Логин от 2 символов, пароль от 3"}, status_code=400)
    conn = get_db()
    try:
        conn.execute("INSERT INTO users (username, password, display_name, created_at) VALUES (?,?,?,?)", (u_name, hash_pw(pw), d_name, datetime.now().isoformat()))
        conn.commit()
        u = conn.execute("SELECT * FROM users WHERE username=?", (u_name,)).fetchone()
        token = secrets.token_hex(24)
        conn.execute("INSERT INTO sessions (token, user_id) VALUES (?,?)", (token, u["id"]))
        conn.commit(); conn.close()
        return JSONResponse({"token": token, "user": safe_user(dict(u))})
    except sqlite3.IntegrityError:
        conn.close(); return JSONResponse({"error": "Логин уже занят"}, status_code=400)

async def api_me(request):
    u = get_user(request)
    return JSONResponse({"user": safe_user(u)}) if u else JSONResponse({"error": "Unauthorized"}, status_code=401)

async def api_profile_update(request):
    u = get_user(request)
    if not u: return JSONResponse({"error": "Unauthorized"}, status_code=401)
    form = await request.form()
    d_name, bio, new_pw = form.get("display_name", u["display_name"]).strip(), form.get("bio", u["bio"]).strip(), form.get("new_password", "").strip()
    av, af = u["avatar"], form.get("avatar")
    if af and hasattr(af, "read") and af.filename:
        av = f"av_{u['id']}_{secrets.token_hex(4)}{Path(af.filename).suffix or '.jpg'}"
        with open(UPLOAD_DIR / av, "wb") as f: f.write(await af.read())
    conn = get_db()
    if new_pw: conn.execute("UPDATE users SET display_name=?, bio=?, avatar=?, password=? WHERE id=?", (d_name, bio, av, hash_pw(new_pw), u["id"]))
    else: conn.execute("UPDATE users SET display_name=?, bio=?, avatar=? WHERE id=?", (d_name, bio, av, u["id"]))
    conn.commit()
    nu = conn.execute("SELECT * FROM users WHERE id=?", (u["id"],)).fetchone()
    conn.close()
    return JSONResponse({"user": safe_user(dict(nu))})

async def api_videos(request):
    conn = get_db()
    rows = conn.execute("SELECT v.*, u.username, u.display_name FROM videos v JOIN users u ON v.user_id=u.id ORDER BY v.id DESC").fetchall()
    conn.close()
    return JSONResponse({"videos": [dict(r) for r in rows]})

async def api_video_upload(request):
    u = get_user(request)
    if not u: return JSONResponse({"error": "Unauthorized"}, status_code=401)
    form = await request.form()
    title, desc, file = form.get("title", "").strip(), form.get("description", "").strip(), form.get("video")
    if not title or not file or not hasattr(file, "read"):
        return JSONResponse({"error": "Нужно название и видео"}, status_code=400)
    fname = f"vid_{secrets.token_hex(6)}{Path(file.filename).suffix or '.mp4'}"
    with open(UPLOAD_DIR / fname, "wb") as f:
        while chunk := await file.read(1024 * 1024): f.write(chunk)
    conn = get_db()
    conn.execute("INSERT INTO videos (user_id, title, description, filename, created_at) VALUES (?,?,?,?,?)", (u["id"], title, desc, fname, datetime.now().isoformat()))
    conn.commit(); conn.close()
    return JSONResponse({"ok": True})

async def api_video_delete(request):
    u = get_user(request)
    if not u: return JSONResponse({"error": "Unauthorized"}, status_code=401)
    vid = int(request.path_params["id"])
    conn = get_db()
    v = conn.execute("SELECT * FROM videos WHERE id=?", (vid,)).fetchone()
    if not v or (v["user_id"] != u["id"] and not u["is_admin"]):
        conn.close(); return JSONResponse({"error": "Forbidden"}, status_code=403)
    p = UPLOAD_DIR / v["filename"]
    if p.exists(): p.unlink()
    conn.execute("DELETE FROM videos WHERE id=?", (vid,))
    conn.execute("DELETE FROM video_comments WHERE video_id=?", (vid,))
    conn.commit(); conn.close()
    return JSONResponse({"ok": True})

async def api_video_comments(request):
    vid = int(request.path_params["id"])
    conn = get_db()
    if request.method == "POST":
        u = get_user(request)
        if not u: conn.close(); return JSONResponse({"error": "Unauthorized"}, status_code=401)
        t = (await request.json()).get("text", "").strip()
        if t:
            conn.execute("INSERT INTO video_comments (video_id, user_id, text, created_at) VALUES (?,?,?,?)", (vid, u["id"], t, datetime.now().isoformat()))
            conn.commit()
    rows = conn.execute("SELECT c.*, u.display_name, u.avatar FROM video_comments c JOIN users u ON c.user_id=u.id WHERE c.video_id=? ORDER BY c.id ASC", (vid,)).fetchall()
    conn.close()
    return JSONResponse({"comments": [dict(r) for r in rows]})

async def api_chats(request):
    u = get_user(request)
    if not u: return JSONResponse({"error": "Unauthorized"}, status_code=401)
    conn = get_db()
    rows = conn.execute("SELECT * FROM chats ORDER BY id DESC").fetchall() if (u["is_admin"] and request.query_params.get("all") == "1") else conn.execute("SELECT c.* FROM chats c JOIN chat_members m ON c.id=m.chat_id WHERE m.user_id=? ORDER BY c.id DESC", (u["id"],)).fetchall()
    chats = []
    for r in rows:
        d = dict(r)
        if d["type"] == "dm":
            other = conn.execute("SELECT u.display_name, u.username FROM chat_members m JOIN users u ON m.user_id=u.id WHERE m.chat_id=? AND u.id!=?", (d["id"], u["id"])).fetchone()
            if other: d["title"] = other["display_name"] or other["username"]
        chats.append(d)
    conn.close()
    return JSONResponse({"chats": chats})

async def api_chat_create(request):
    u = get_user(request)
    if not u: return JSONResponse({"error": "Unauthorized"}, status_code=401)
    b = await request.json()
    ctype, title, target_u = b.get("type", "dm"), b.get("title", "").strip(), b.get("username", "").strip().lower()
    conn = get_db()
    if ctype == "dm":
        t = conn.execute("SELECT * FROM users WHERE username=?", (target_u,)).fetchone()
        if not t: conn.close(); return JSONResponse({"error": "Пользователь не найден"}, status_code=404)
        cid = conn.execute("INSERT INTO chats (type, title, owner_id, created_at) VALUES (?,?,?,?)", ("dm", t["username"], u["id"], datetime.now().isoformat())).lastrowid
        conn.execute("INSERT OR IGNORE INTO chat_members VALUES (?,?,?)", (cid, u["id"], "owner"))
        conn.execute("INSERT OR IGNORE INTO chat_members VALUES (?,?,?)", (cid, t["id"], "owner"))
    else:
        if not title: conn.close(); return JSONResponse({"error": "Укажите название"}, status_code=400)
        cid = conn.execute("INSERT INTO chats (type, title, owner_id, created_at) VALUES (?,?,?,?)", (ctype, title, u["id"], datetime.now().isoformat())).lastrowid
        conn.execute("INSERT OR IGNORE INTO chat_members VALUES (?,?,?)", (cid, u["id"], "owner"))
    conn.commit(); conn.close()
    return JSONResponse({"ok": True, "chat_id": cid})

async def api_chat_delete(request):
    u = get_user(request)
    if not u: return JSONResponse({"error": "Unauthorized"}, status_code=401)
    cid = int(request.path_params["id"])
    conn = get_db()
    c = conn.execute("SELECT * FROM chats WHERE id=?", (cid,)).fetchone()
    if not c or (c["owner_id"] != u["id"] and not u["is_admin"]):
        conn.close(); return JSONResponse({"error": "Forbidden"}, status_code=403)
    conn.execute("DELETE FROM messages WHERE chat_id=?", (cid,))
    conn.execute("DELETE FROM chat_members WHERE chat_id=?", (cid,))
    conn.execute("DELETE FROM chats WHERE id=?", (cid,))
    conn.commit(); conn.close()
    return JSONResponse({"ok": True})

async def api_messages(request):
    u = get_user(request)
    if not u: return JSONResponse({"error": "Unauthorized"}, status_code=401)
    cid = int(request.path_params["id"])
    conn = get_db()
    if not u["is_admin"] and not conn.execute("SELECT 1 FROM chat_members WHERE chat_id=? AND user_id=?", (cid, u["id"])).fetchone():
        conn.close(); return JSONResponse({"error": "Forbidden"}, status_code=403)
    rows = conn.execute("SELECT m.*, u.display_name FROM messages m JOIN users u ON m.user_id=u.id WHERE m.chat_id=? ORDER BY m.id ASC", (cid,)).fetchall()
    conn.close()
    return JSONResponse({"messages": [dict(r) for r in rows]})

async def api_message_send(request):
    u = get_user(request)
    if not u: return JSONResponse({"error": "Unauthorized"}, status_code=401)
    cid = int(request.path_params["id"])
    form = await request.form()
    text, file = form.get("text", "").strip(), form.get("file")
    fname, orig_name, ftype = "", "", ""
    if file and hasattr(file, "read") and file.filename:
        orig_name = file.filename
        fname = f"msg_{secrets.token_hex(6)}{Path(orig_name).suffix or ""}"
        ftype = mimetypes.guess_type(orig_name)[0] or "application/octet-stream"
        with open(UPLOAD_DIR / fname, "wb") as f:
            while chunk := await file.read(1024 * 1024): f.write(chunk)
    if not text and not fname: return JSONResponse({"error": "Пустое сообщение"}, status_code=400)
    conn = get_db()
    mid = conn.execute("INSERT INTO messages (chat_id, user_id, text, file_name, orig_name, file_type, created_at) VALUES (?,?,?,?,?,?,?)", (cid, u["id"], text, fname, orig_name, ftype, datetime.now().isoformat())).lastrowid
    conn.commit()
    row = dict(conn.execute("SELECT m.*, u.display_name FROM messages m JOIN users u ON m.user_id=u.id WHERE m.id=?", (mid,)).fetchone())
    conn.close()
    await broadcast_chat(cid, row)
    return JSONResponse({"message": row})

async def api_admin_users(request):
    u = get_user(request)
    if not u or not u["is_admin"]: return JSONResponse({"error": "Forbidden"}, status_code=403)
    conn = get_db()
    if request.method == "POST":
        b = await request.json()
        un, pw = b.get("username", "").strip().lower(), b.get("password", "")
        try:
            conn.execute("INSERT INTO users (username, password, display_name, created_at) VALUES (?,?,?,?)", (un, hash_pw(pw), un, datetime.now().isoformat()))
            conn.commit()
        except sqlite3.IntegrityError:
            conn.close(); return JSONResponse({"error": "Логин занят"}, status_code=400)
    rows = conn.execute("SELECT id, username, display_name, is_admin, is_banned FROM users ORDER BY id ASC").fetchall()
    conn.close()
    return JSONResponse({"users": [dict(r) for r in rows]})

async def api_admin_user_action(request):
    u = get_user(request)
    if not u or not u["is_admin"]: return JSONResponse({"error": "Forbidden"}, status_code=403)
    uid = int(request.path_params["id"])
    b = await request.json()
    act = b.get("action")
    conn = get_db()
    if act == "ban" and uid != u["id"]:
        conn.execute("UPDATE users SET is_banned=1 WHERE id=?", (uid,))
        conn.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
    elif act == "unban": conn.execute("UPDATE users SET is_banned=0 WHERE id=?", (uid,))
    elif act == "password" and b.get("password"): conn.execute("UPDATE users SET password=? WHERE id=?", (hash_pw(b["password"]), uid))
    elif act == "delete" and uid != u["id"]:
        conn.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
        conn.execute("DELETE FROM users WHERE id=?", (uid,))
    conn.commit(); conn.close()
    return JSONResponse({"ok": True})

async def serve_upload(request):
    p = UPLOAD_DIR / request.path_params["name"]
    return FileResponse(p) if p.exists() else JSONResponse({"error": "Not found"}, status_code=404)

async def index(request):
    return HTMLResponse((Path(__file__).parent / "ui.html").read_text(encoding="utf-8"))

routes = [
    Route("/", index),
    Route("/api/login", api_login, methods=["POST"]),
    Route("/api/register", api_register, methods=["POST"]),
    Route("/api/me", api_me),
    Route("/api/profile", api_profile_update, methods=["POST"]),
    Route("/api/videos", api_videos, methods=["GET"]),
    Route("/api/videos", api_video_upload, methods=["POST"]),
    Route("/api/videos/{id:int}", api_video_delete, methods=["DELETE"]),
    Route("/api/videos/{id:int}/comments", api_video_comments, methods=["GET", "POST"]),
    Route("/api/chats", api_chats, methods=["GET"]),
    Route("/api/chats", api_chat_create, methods=["POST"]),
    Route("/api/chats/{id:int}", api_chat_delete, methods=["DELETE"]),
    Route("/api/chats/{id:int}/messages", api_messages, methods=["GET"]),
    Route("/api/chats/{id:int}/messages", api_message_send, methods=["POST"]),
    Route("/api/admin/users", api_admin_users, methods=["GET", "POST"]),
    Route("/api/admin/users/{id:int}", api_admin_user_action, methods=["POST"]),
    Route("/uploads/{name:path}", serve_upload),
    WebSocketRoute("/ws/chat", ws_chat),
]

app = Starlette(routes=routes, middleware=[Middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])])

def start_server(data_dir: str, port: int = 8080):
    global BASE_DIR, DB_PATH, UPLOAD_DIR
    BASE_DIR = Path(data_dir)
    DB_PATH = BASE_DIR / "hub.db"
    UPLOAD_DIR = BASE_DIR / "uploads"
    init_db()
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="critical", access_log=False)
