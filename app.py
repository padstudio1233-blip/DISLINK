
import os
import secrets
import sqlite3
from urllib.parse import urlencode, urlparse

import requests
from dotenv import load_dotenv
from flask import (
    Flask,
    render_template,
    redirect,
    request,
    session,
    url_for
)

# -------------------------
# 기본 설정
# -------------------------

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

load_dotenv(os.path.join(BASE_DIR, ".env"))

app = Flask(
    __name__,
    template_folder=os.path.join(BASE_DIR, "templates"),
    static_folder=os.path.join(BASE_DIR, "static"),
    static_url_path="/static"
)

app.secret_key = os.getenv("FLASK_SECRET_KEY")

CLIENT_ID = os.getenv("DISCORD_CLIENT_ID")
CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET")

REDIRECT_URI = os.getenv(
    "DISCORD_REDIRECT_URI",
    "http://127.0.0.1:5000/callback"
)

DISCORD_API = "https://discord.com/api/v10"

DB_PATH = os.path.join(BASE_DIR, "dislink.db")

OAUTH_TOKENS = {}


# -------------------------
# 데이터베이스
# -------------------------

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS servers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id TEXT UNIQUE NOT NULL,
                owner_id TEXT NOT NULL,
                name TEXT NOT NULL,
                description TEXT NOT NULL,
                category TEXT NOT NULL,
                language TEXT NOT NULL,
                tags TEXT NOT NULL,
                invite_url TEXT NOT NULL,
                website TEXT,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)


init_db()


# -------------------------
# 공통 함수
# -------------------------

def current_user():
    return session.get("discord_user")


def render_page(page, **kwargs):
    return render_template(
        "index.html",
        page=page,
        user=current_user(),
        **kwargs
    )


def get_discord_guilds():
    user = current_user()

    if not user:
        return None

    token = OAUTH_TOKENS.get(user["id"])

    if not token:
        return None

    response = requests.get(
        f"{DISCORD_API}/users/@me/guilds",
        headers={
            "Authorization": f"Bearer {token}"
        },
        timeout=15
    )

    if not response.ok:
        return None

    guilds = response.json()
    manageable = []

    for guild in guilds:
        permissions = int(guild.get("permissions", "0"))

        is_owner = guild.get("owner", False)
        can_manage = bool(permissions & 32)
        is_admin = bool(permissions & 8)

        if is_owner or can_manage or is_admin:
            manageable.append(guild)

    return manageable


def valid_discord_invite(value):
    try:
        parsed = urlparse(value)
        host = (parsed.hostname or "").lower()

        return (
            parsed.scheme == "https"
            and host in (
                "discord.gg",
                "discord.com",
                "www.discord.com"
            )
            and (
                host == "discord.gg"
                or parsed.path.startswith("/invite/")
            )
        )

    except ValueError:
        return False


# -------------------------
# 홈페이지
# -------------------------

@app.route("/")
def home():
    return render_page("home")


# -------------------------
# 서버 검색
# -------------------------

@app.route("/servers")
def servers():
    keyword = request.args.get("q", "").strip()

    with get_db() as db:
        if keyword:
            results = db.execute("""
                SELECT * FROM servers
                WHERE status = 'approved'
                AND (
                    name LIKE ?
                    OR description LIKE ?
                    OR tags LIKE ?
                    OR category LIKE ?
                )
                ORDER BY created_at DESC
            """, (
                f"%{keyword}%",
                f"%{keyword}%",
                f"%{keyword}%",
                f"%{keyword}%"
            )).fetchall()

        else:
            results = db.execute("""
                SELECT * FROM servers
                WHERE status = 'approved'
                ORDER BY created_at DESC
            """).fetchall()

    return render_page(
        "servers",
        servers=results,
        keyword=keyword
    )


# -------------------------
# 서버 등록
# -------------------------

@app.route("/register", methods=["GET", "POST"])
def register():

    if not current_user():
        return redirect(url_for("login"))

    try:
        guilds = get_discord_guilds()

    except requests.RequestException:
        guilds = None

    if guilds is None:
        return render_page(
            "register",
            guilds=[],
            error="Discord 서버 정보를 불러오지 못했습니다. 다시 로그인해 주세요."
        )

    if request.method == "POST":

        guild_id = request.form.get("guild_id", "").strip()
        description = request.form.get("description", "").strip()
        category = request.form.get("category", "").strip()
        language = request.form.get("language", "").strip()
        raw_tags = request.form.get("tags", "").strip()
        invite_url = request.form.get("invite_url", "").strip()
        website = request.form.get("website", "").strip()

        selected_guild = next(
            (g for g in guilds if g["id"] == guild_id),
            None
        )

        if not selected_guild:
            return render_page(
                "register",
                guilds=guilds,
                error="등록할 수 있는 서버를 선택해 주세요."
            )

        if not 400 <= len(description) <= 5000:
            return render_page(
                "register",
                guilds=guilds,
                error="서버 설명은 400자 이상 5,000자 이하여야 합니다."
            )

        allowed_categories = [
            "게임",
            "친목",
            "커뮤니티",
            "교육",
            "음악",
            "기술",
            "취미",
            "기타"
        ]

        if category not in allowed_categories:
            return render_page(
                "register",
                guilds=guilds,
                error="올바른 카테고리를 선택해 주세요."
            )

        allowed_languages = [
            "한국어",
            "영어",
            "일본어",
            "기타"
        ]

        if language not in allowed_languages:
            return render_page(
                "register",
                guilds=guilds,
                error="올바른 언어를 선택해 주세요."
            )

        # 자유 태그 처리
        tags_list = [
            tag.strip()
            for tag in raw_tags.split(",")
            if tag.strip()
        ]

        # 중복 제거
        tags_list = list(dict.fromkeys(tags_list))

        if len(tags_list) > 10:
            return render_page(
                "register",
                guilds=guilds,
                error="태그는 최대 10개까지 입력할 수 있습니다."
            )

        if any(len(tag) > 20 for tag in tags_list):
            return render_page(
                "register",
                guilds=guilds,
                error="각 태그는 20자 이내로 입력해 주세요."
            )

        tags = ",".join(tags_list)

        if not valid_discord_invite(invite_url):
            return render_page(
                "register",
                guilds=guilds,
                error="올바른 Discord 초대 링크를 입력해 주세요."
            )

        if website:
            parsed = urlparse(website)

            if (
                parsed.scheme != "https"
                or not parsed.netloc
            ):
                return render_page(
                    "register",
                    guilds=guilds,
                    error="웹사이트는 https:// 주소로 입력해 주세요."
                )

        try:
            with get_db() as db:
                db.execute("""
                    INSERT INTO servers (
                        guild_id,
                        owner_id,
                        name,
                        description,
                        category,
                        language,
                        tags,
                        invite_url,
                        website,
                        status
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')
                """, (
                    guild_id,
                    current_user()["id"],
                    selected_guild["name"],
                    description,
                    category,
                    language,
                    tags,
                    invite_url,
                    website
                ))

            return render_page("register_success")

        except sqlite3.IntegrityError:
            return render_page(
                "register",
                guilds=guilds,
                error="이미 등록 신청된 서버입니다."
            )

    return render_page(
        "register",
        guilds=guilds,
        error=None
    )


# -------------------------
# 내 서버
# -------------------------

@app.route("/my/servers")
def my_servers():

    if not current_user():
        return redirect(url_for("login"))

    with get_db() as db:
        results = db.execute("""
            SELECT * FROM servers
            WHERE owner_id = ?
            ORDER BY created_at DESC
        """, (current_user()["id"],)).fetchall()

    return render_page(
        "my_servers",
        servers=results
    )


# -------------------------
# Discord 로그인
# -------------------------

@app.route("/login")
def login():
    return render_page("login")


@app.route("/login/discord")
def discord_login():

    if not CLIENT_ID or not CLIENT_SECRET:
        return "Discord OAuth2 설정을 확인해 주세요.", 500

    if not app.secret_key:
        return "FLASK_SECRET_KEY가 설정되지 않았습니다.", 500

    state = secrets.token_urlsafe(32)
    session["oauth_state"] = state

    params = {
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": "identify guilds",
        "state": state
    }

    return redirect(
        "https://discord.com/oauth2/authorize?"
        + urlencode(params)
    )


@app.route("/callback")
def discord_callback():

    if request.args.get("error"):
        return redirect(url_for("login"))

    code = request.args.get("code")
    state = request.args.get("state")
    saved_state = session.pop("oauth_state", None)

    if (
        not code
        or not state
        or not saved_state
        or not secrets.compare_digest(state, saved_state)
    ):
        return "인증 정보가 올바르지 않습니다.", 400

    try:
        token_response = requests.post(
            f"{DISCORD_API}/oauth2/token",
            data={
                "client_id": CLIENT_ID,
                "client_secret": CLIENT_SECRET,
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": REDIRECT_URI
            },
            timeout=15
        )

        if not token_response.ok:
            return "Discord 토큰 인증에 실패했습니다.", 400

        token_data = token_response.json()
        access_token = token_data.get("access_token")

        if not access_token:
            return "액세스 토큰이 없습니다.", 400

        user_response = requests.get(
            f"{DISCORD_API}/users/@me",
            headers={
                "Authorization": f"Bearer {access_token}"
            },
            timeout=15
        )

        if not user_response.ok:
            return "Discord 사용자 정보를 가져오지 못했습니다.", 400

        discord_user = user_response.json()

        session.clear()

        session["discord_user"] = {
            "id": discord_user["id"],
            "username": discord_user["username"],
            "global_name": discord_user.get("global_name"),
            "avatar": discord_user.get("avatar")
        }

        OAUTH_TOKENS[discord_user["id"]] = access_token

        return redirect(url_for("home"))

    except requests.RequestException:
        return "Discord 서버와 통신할 수 없습니다.", 503


# -------------------------
# 로그아웃
# -------------------------

@app.route("/logout")
def logout():

    user = current_user()

    if user:
        OAUTH_TOKENS.pop(user["id"], None)

    session.clear()

    return redirect(url_for("home"))


# -------------------------
# 서버 상세
# -------------------------

@app.route("/server/<int:server_id>")
def server_detail(server_id):

    with get_db() as db:
        server = db.execute("""
            SELECT * FROM servers
            WHERE id = ? AND status = 'approved'
        """, (server_id,)).fetchone()

    if not server:
        return "서버를 찾을 수 없습니다.", 404

    return render_page(
        "detail",
        server=server
    )


# -------------------------
# 정적 파일 확인
# -------------------------

@app.route("/health")
def health():
    return {
        "status": "ok",
        "app": "DISLINK",
        "static_folder": app.static_folder,
        "template_folder": app.template_folder
    }


# -------------------------
# 오류 처리
# -------------------------

@app.errorhandler(404)
def not_found(error):
    return "요청한 페이지를 찾을 수 없습니다.", 404


# -------------------------
# 실행
# -------------------------

if __name__ == "__main__":

    if not app.secret_key:
        raise RuntimeError(
            ".env 파일의 FLASK_SECRET_KEY를 확인해 주세요."
        )

    print("================================")
    print("DISLINK 웹사이트 실행")
    print("http://127.0.0.1:5000")
    print("================================")

    app.run(
        host="127.0.0.1",
        port=5000,
        debug=True
    )
