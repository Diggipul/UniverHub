import os, sqlite3, hashlib, secrets, mimetypes, json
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
    c.execute("""CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        display_name TEXT DEFAULT '',
        bio TEXT DEFAULT '',
        avatar TEXT DEFAULT '',
        is_admin INTEGER DEFAULT 0,
        is_banned INTEGER DEFAULT 0,
        created_at TEXT
    )""")
    c.execute("CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, user_id INTEGER NOT NULL)")
    c.execute("""CREATE TABLE IF NOT EXISTS videos (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        title TEXT NOT NULL,
        description TEXT DEFAULT '',
        filename TEXT NOT NULL,
        created_at TEXT
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS video_comments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        video_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        text TEXT NOT NULL,
        created_at TEXT
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS chats (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        type TEXT NOT NULL,
        title TEXT DEFAULT '',
        owner_id INTEGER NOT NULL,
        created_at TEXT
    )""")
    c.execute("CREATE TABLE IF NOT EXISTS chat_members (chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL, role TEXT DEFAULT 'member', PRIMARY KEY (chat_id, user_id))")
    c.execute("""CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        text TEXT DEFAULT '',
        file_name TEXT DEFAULT '',
        orig_name TEXT DEFAULT '',
        file_type TEXT DEFAULT '',
        created_at TEXT
    )""")
    if not c.execute("SELECT id FROM users WHERE username='admin'").fetchone():
        c.execute("INSERT INTO users (username, password, display_name, is_admin, created_at) VALUES (?,?,?,?,?)",
                  ("admin", hash_pw("admin123"), "Admin", 1, datetime.now().isoformat()))
    conn.commit()
    conn.close()

def get_user(request):
    token = request.headers.get("Authorization", "").replace("Bearer ", "").strip() or request.query_params.get("token", "")
    if not token: return None
    conn = get_db()
    row = conn.execute("SELECT u.* FROM sessions s JOIN users u ON s.user_id=u.id WHERE s.token=?", (token,)).fetchone()
    conn.close()
    if not row or row["is_banned"]: return None
    return dict(row)

def safe_user(u):
    if not u: return None
    return {"id": u["id"], "username": u["username"], "display_name": u["display_name"] or u["username"],
            "bio": u["bio"], "avatar": u["avatar"], "is_admin": bool(u["is_admin"]), "is_banned": bool(u["is_banned"])}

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
    token =

cat << 'EOF' > ~/hub_apk/app/src/main/python/ui.html
<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>LocalHub</title><style>
:root{--bg:#0f0f12;--card:#1a1a22;--accent:#3b82f6;--tg:#2aabee;--yt:#ff0033;--txt:#f4f4f5;--mut:#a1a1aa;--brd:#272733}
*{box-sizing:border-box;margin:0;padding:0;font-family:system-ui,sans-serif}
body{background:var(--bg);color:var(--txt);height:100vh;display:flex;flex-direction:column;overflow:hidden}
button,input,textarea,select{font:inherit;color:inherit}
button{cursor:pointer;border:none;border-radius:10px;padding:8px 14px;background:var(--accent);color:#fff}
button.sec{background:var(--brd)} button.danger{background:#ef4444}
input,textarea,select{background:#121218;border:1px solid var(--brd);border-radius:10px;padding:9px 12px;width:100%;outline:none}
.topbar{height:56px;background:var(--card);border-bottom:1px solid var(--brd);display:flex;align-items:center;justify-content:space-between;padding:0 12px;flex-shrink:0}
.nav{display:flex;gap:6px} .nav button{background:transparent;color:var(--mut);font-weight:600} .nav button.active{background:var(--brd);color:#fff}
.main{flex:1;overflow-y:auto;padding:14px} .hidden{display:none!important}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:14px}
.card{background:var(--card);border:1px solid var(--brd);border-radius:14px;overflow:hidden;padding:12px}
.tg-wrap{display:flex;height:calc(100vh - 88px);gap:10px}
.tg-list{width:260px;background:var(--card);border:1px solid var(--brd);border-radius:14px;display:flex;flex-direction:column;overflow:hidden;flex-shrink:0}
.tg-chat{flex:1;background:var(--card);border:1px solid var(--brd);border-radius:14px;display:flex;flex-direction:column;overflow:hidden}
.chat-item{padding:12px;border-bottom:1px solid var(--brd);cursor:pointer} .chat-item.active{background:#232330}
.msgs{flex:1;overflow-y:auto;padding:12px;display:flex;flex-direction:column;gap:8px}
.msg{max-width:75%;padding:9px 12px;border-radius:14px;background:#232330;align-self:flex-start;word-break:break-word}
.msg.me{background:#1d4ed8;align-self:flex-end} .msg small{display:block;color:rgba(255,255,255,.65);font-size:11px}
.msg-form{display:flex;gap:6px;padding:8px;border-top:1px solid var(--brd);background:#15151d}
.auth-box{max-width:340px;margin:60px auto;background:var(--card);border:1px solid var(--brd);border-radius:16px;padding:22px;display:flex;flex-direction:column;gap:10px}
.row{display:flex;gap:8px;align-items:center}
@media(max-width:700px){.tg-list{width:120px}}
</style></head><body>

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
