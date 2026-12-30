
import argparse
import base64
import csv
import hashlib
import hmac
import html
import io
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

ROOT = Path(__file__).resolve().parent
DB = Path(os.environ.get("YURTBAKIM_DB", ROOT / "data" / "yurtbakim.sqlite3"))
ROLES = {"student":"Öğrenci", "tech":"Teknisyen", "manager":"Yurt müdürü", "operator":"İşletmeci"}
CATEGORIES = ("Elektrik", "Su ve tesisat", "Isıtma", "Mobilya", "İnternet", "Diğer")
CONDITIONS = ("İyi", "Kullanılabilir", "Hasarlı", "Eksik")
PRIORITIES = ("Düşük", "Normal", "Yüksek", "Acil")
FINAL = ("Kapalı", "İptal", "Mükerrer")
DEMO_PASSWORD = "YurtDemo!2026"
LIMIT = 4_000_000
JOB_QUERY = """SELECT j.*, COALESCE(NULLIF(j.custom_place, ''),p.name) place_name, p.floor, p.building, b.name building_name,
    f.org, f.name facility_name, a.name asset_name, a.code asset_code, u.name tech_name
    FROM jobs j JOIN places p ON p.id=j.place JOIN buildings b ON b.id=p.building
    JOIN facilities f ON f.id=b.facility LEFT JOIN assets a ON a.id=j.asset LEFT JOIN users u ON u.id=j.tech"""
PLACE_QUERY = """SELECT p.*, b.name building_name, b.duty, f.org, f.name facility_name
    FROM places p JOIN buildings b ON b.id=p.building JOIN facilities f ON f.id=b.facility"""


class Problem(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def connect():
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def password_hash(password, salt=None):
    salt = secrets.token_hex(16) if salt is None else salt
    digest = hashlib.scrypt(password.encode(), salt=salt.encode(), n=16384, r=8, p=1).hex()
    return f"{salt}:{digest}"


def verify_password(password, saved):
    return hmac.compare_digest(password_hash(password, saved.split(":")[0]), saved)


def totp(secret, step=None):
    step = int(time.time()) // 30 if step is None else step
    value = hmac.digest(base64.b32decode(secret), step.to_bytes(8, 'big'), 'sha1')
    offset = value[-1] & 15
    return f"{(int.from_bytes(value[offset:offset+4], 'big') & 0x7fffffff) % 1000000:06d}"


def install_demo():
    DB.parent.mkdir(parents=True, exist_ok=True)
    if DB.exists():
        return
    with closing(connect()) as db, db:
        db.executescript((ROOT / "schema.sql").read_text(encoding="utf-8"))
        db.executescript((ROOT / "seed.sql").read_text(encoding="utf-8"))
        accounts = [
            (1,1,1,1,"Deniz Kaya","ogrenci","student"), (2,1,1,2,"Ece Arslan","ece","student"),
            (3,1,1,None,"Kerem Demir","teknisyen","tech"), (4,1,1,None,"Selin Aydın","mudur","manager"),
            (5,1,None,None,"Mert Koç","isletmeci","operator"), (6,1,2,None,"Melis Çetin","dogu-mudur","manager"),
            (7,1,2,None,"Arda Yılmaz","dogu-teknisyen","tech"), (8,2,None,None,"Işıl Er","diger","operator"),
            (9,1,2,5,"Aslı Öz","asli","student")
        ]
        for uid, org, building, room, name, email, role in accounts:
            secret = base64.b32encode(secrets.token_bytes(20)).decode() if role in {"manager","operator"} else None
            db.execute("INSERT INTO users(id,org,building,room,name,email,password,role,mfa) VALUES(?,?,?,?,?,?,?,?,?)",
                       (uid,org,building,room,name,email+"@demo.test",password_hash(DEMO_PASSWORD),role,secret))
        db.executescript((ROOT / "demo.sql").read_text(encoding="utf-8"))


# Version 1 preserves existing reports, users, snapshots and inventory.
# New entries are sample inventory, not changes to historical delivery snapshots.
def migrate():
    extra_assets = (
        (1, "KB-204-Y01", "Yatak", 1, "Tekil"),
        (1, "KB-204-D01", "Gardırop", 1, "Tekil"),
        (1, "KB-204-L01", "Tavan lambası", 1, "Tekil"),
        (1, "KB-204-R01", "Radyatör", 1, "Tekil"),
        (1, "KB-204-PZ01", "Priz", 3, "Adet"),
        (1, "KB-204-A01", "Ayna", 1, "Tekil"),
        (1, "KB-204-KP01", "Kapı kilidi", 1, "Tekil"),
        (1, "KB-204-RA01", "Raf", 2, "Adet"),
        (2, "KB-205-Y01", "Yatak", 1, "Tekil"),
        (2, "KB-205-D01", "Gardırop", 1, "Tekil"),
        (2, "KB-205-M01", "Çalışma masası", 1, "Tekil"),
        (2, "KB-205-K01", "Çalışma koltuğu", 1, "Tekil"),
        (2, "KB-205-P01", "Perde", 2, "Adet"),
        (2, "KB-205-L01", "Tavan lambası", 1, "Tekil"),
        (3, "KB-CH-K01", "Kurutma makinesi", 1, "Tekil"),
        (3, "KB-CH-L01", "Lavabo", 2, "Adet"),
        (3, "KB-CH-PZ01", "Priz", 4, "Adet"),
        (4, "KB-ET-M01", "Çalışma masası", 4, "Adet"),
        (4, "KB-ET-S01", "Sandalye", 12, "Adet"),
        (4, "KB-ET-K01", "Klima", 1, "Tekil"),
        (4, "KB-ET-L01", "Tavan lambası", 4, "Adet"),
        (5, "DB-108-Y01", "Yatak", 1, "Tekil"),
        (5, "DB-108-M01", "Çalışma masası", 1, "Tekil"),
        (5, "DB-108-K01", "Çalışma koltuğu", 1, "Tekil"),
        (5, "DB-108-L01", "Tavan lambası", 1, "Tekil"),
        (6, "DB-MT-B01", "Buzdolabı", 1, "Tekil"),
        (6, "DB-MT-O01", "Ocak", 1, "Tekil"),
        (6, "DB-MT-L01", "Lavabo", 2, "Adet"),
        (7, "UB-101-Y01", "Yatak", 1, "Tekil"),
        (7, "UB-101-D01", "Gardırop", 1, "Tekil"),
        (7, "UB-101-L01", "Tavan lambası", 1, "Tekil"),
    )
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version >= 2:
            return
        if "custom_place" not in {r["name"] for r in db.execute("PRAGMA table_info(jobs)")}:
            db.execute("ALTER TABLE jobs ADD COLUMN custom_place TEXT NOT NULL DEFAULT ''")
        if version < 1:
            for place_id, code, name, quantity, mode in extra_assets:
                db.execute("""INSERT OR IGNORE INTO assets(org,place,code,name,quantity,condition,mode)
                    SELECT f.org,p.id,?,?,?,'İyi',? FROM places p
                    JOIN buildings b ON b.id=p.building JOIN facilities f ON f.id=b.facility
                    WHERE p.id=?""", (code,name,quantity,mode,place_id))
        # Registered demo rooms and shared spaces are used for location selection.
        # Only newly added locations receive the corresponding sample fixtures.
        demo_rooms = (
            (1, "KB", (101,102,103,201,202,203,206,207,208,301,302,303)),
            (2, "DB", (101,102,103,104,105,106,107,109,201,202)),
            (3, "UB", (102,103,104,105,201,202,203)),
        )
        room_items = (
            ("Y01","Yatak",1,"Tekil"), ("D01","Gardırop",1,"Tekil"),
            ("M01","Çalışma masası",1,"Tekil"), ("K01","Çalışma koltuğu",1,"Tekil"),
            ("P01","Perde",2,"Adet"), ("L01","Tavan lambası",1,"Tekil"),
            ("PZ01","Priz",3,"Adet"),
        )
        common_places = (
            ("Zemin","Giriş ve resepsiyon","GR", (("L01","Tavan lambası",3,"Adet"),("KP01","Giriş kapısı",1,"Tekil"))),
            ("Zemin","Yemekhane","YM", (("M01","Yemek masası",8,"Adet"),("S01","Sandalye",32,"Adet"),("K01","Klima",1,"Tekil"))),
            ("Zemin","Mutfak","MT", (("B01","Buzdolabı",1,"Tekil"),("O01","Ocak",1,"Tekil"),("L01","Lavabo",2,"Adet"))),
            ("Zemin","Çamaşırhane","CH", (("M01","Çamaşır makinesi",2,"Adet"),("K01","Kurutma makinesi",1,"Tekil"))),
            ("1","Etüt salonu","ET", (("M01","Çalışma masası",6,"Adet"),("S01","Sandalye",12,"Adet"),("K01","Klima",1,"Tekil"))),
            ("1","Dinlenme salonu","DS", (("TV01","Televizyon",1,"Tekil"),("K01","Koltuk",4,"Adet"))),
            ("1","1. kat koridoru","KR1", (("L01","Tavan lambası",6,"Adet"),("R01","Radyatör",2,"Adet"))),
            ("2","2. kat koridoru","KR2", (("L01","Tavan lambası",6,"Adet"),("R01","Radyatör",2,"Adet"))),
            ("2","Ortak banyo ve WC","BY", (("L01","Lavabo",3,"Adet"),("D01","Duş",3,"Adet"),("W01","Klozet",3,"Adet"))),
        )
        for building, prefix, rooms in demo_rooms:
            org = db.execute("SELECT f.org FROM buildings b JOIN facilities f ON f.id=b.facility WHERE b.id=?", (building,)).fetchone()
            if not org:
                continue
            locations = [(str(n//100),f"Oda {n}",str(n),0,room_items) for n in rooms]
            locations += [(floor,name,code,1,items) for floor,name,code,items in common_places]
            for floor, name, code, common, items in locations:
                row = db.execute("INSERT OR IGNORE INTO places(building,floor,name,common) VALUES(?,?,?,?)",(building,floor,name,common))
                if row.rowcount != 1:
                    continue
                for suffix, item, quantity, mode in items:
                    db.execute("INSERT OR IGNORE INTO assets(org,place,code,name,quantity,condition,mode) VALUES(?,?,?,?,?,'İyi',?)",
                               (org[0],row.lastrowid,f"{prefix}-{code}-{suffix}",item,quantity,mode))
        db.execute("PRAGMA user_version=2")


def install():
    install_demo()
    migrate()


def esc(value):
    return html.escape(str(value if value is not None else ""), quote=True)


def get(data, key, default=""):
    return data.get(key, default)


def required(data, key, label, max_len=1000):
    value = get(data, key).strip()
    if not value or len(value) > max_len:
        raise Problem(f"{label} alanı zorunludur ve en çok {max_len} karakter içerebilir.")
    return value


def number(data, key, optional=False):
    value = get(data, key)
    if not value and optional:
        return None
    if not str(value).isascii() or not str(value).isdigit() or len(str(value)) > 12 or int(value) < 1:
        raise Problem("Geçerli bir kayıt seçin.")
    return int(value)


def option(data, key, choices):
    value = get(data, key)
    if value not in choices:
        raise Problem("Listeden geçerli bir seçenek seçin.")
    return value


def field(label, name, value="", kind="text", attrs=""):
    return f'<label>{esc(label)}<input name="{name}" type="{kind}" value="{esc(value)}" {attrs}></label>'


def textarea(label, name, hint="", required_attr=False):
    mandatory = " required" if required_attr else ""
    return f'<label>{esc(label)}<textarea name="{name}" rows="3" maxlength="1000" placeholder="{esc(hint)}"{mandatory}></textarea></label>'


def select(label, name, pairs, empty=None, selected=None):
    blank = f'<option value="">{esc(empty)}</option>' if empty is not None else ""
    options = "".join(f'<option value="{esc(k)}"{" selected" if str(k)==str(selected) else ""}>{esc(v)}</option>' for k,v in pairs)
    return f'<label>{esc(label)}<select name="{name}">{blank}{options}</select></label>'


def choices(label, name, values, selected=None):
    return select(label, name, [(x,x) for x in values], selected=selected)


def badge(value):
    return f'<span class="badge" data-value="{esc(value)}">{esc(value)}</span>'


def table(headers, rows, empty="Gösterilecek kayıt yok."):
    if not rows:
        return f'<p class="empty">{esc(empty)}</p>'
    head = "".join(f"<th>{esc(name)}</th>" for name in headers)
    body = "".join("<tr>"+"".join(f"<td>{value}</td>" for value in row)+"</tr>" for row in rows)
    return f'<div class="table-wrap"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def panel(title, body, actions=""):
    return f'<section class="panel"><header><h2>{esc(title)}</h2>{actions}</header>{body}</section>'


def heading(title, description, actions=""):
    return f'<div class="heading"><div><h1>{esc(title)}</h1><p>{esc(description)}</p></div><div>{actions}</div></div>'


def link(label, url, style="secondary"):
    return f'<a class="button {style}" href="{esc(url)}">{esc(label)}</a>'


def date(value):
    return esc(value[:16] + " UTC" if value else "—")


def ref(prefix, key):
    return f"{prefix}-{key:04d}"


def csv_bytes(headers, rows):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([("'" + str(v) if str(v).lstrip().startswith(("=", "+", "-", "@")) else v) for v in row])
    return out.getvalue().encode("utf-8-sig")


class Web(BaseHTTPRequestHandler):
    server_version = "YurtBakim"
    protocol_version = "HTTP/1.0"

    def send(self, body, kind="text/html; charset=utf-8", status=200, headers=()):
        if isinstance(body, str):
            body = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", len(body))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; img-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def redirect(self, path="/", message="", headers=()):
        if message:
            path += ("&" if "?" in path else "?") + "mesaj=" + quote(message)
        self.send(b"", status=303, headers=[("Location",path), *headers])

    def cookie(self, token="", age=0):
        secure = "; Secure" if os.environ.get("YURTBAKIM_SECURE_COOKIE") == "1" else ""
        return ("Set-Cookie", f"yb={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={age}{secure}")

    def one(self, sql, args=()):
        return self.db.execute(sql, args).fetchone()

    def all(self, sql, args=()):
        return self.db.execute(sql, args).fetchall()

    def form(self, action, inner, label, style="", multipart=False):
        enctype = ' enctype="multipart/form-data"' if multipart else ""
        return f'<form method="post" action="{action}" class="{style}"{enctype}><input type="hidden" name="csrf" value="{self.session["csrf"]}">{inner}<button>{esc(label)}</button></form>'

    def page(self, title, body, status=200, headers=()):
        logo = '<a class="brand" href="/"><span>YB</span> YurtBakım</a>'
        nav = ""
        if self.user:
            links = {"student":[("Bildirimlerim","/"),("Yeni bildirim","/bildir"),("Oda teslimim","/teslimler")],
                     "tech":[("İşlerim","/")],
                     "manager":[("İş takibi","/"),("Envanter","/envanter"),("Oda teslimleri","/teslimler"),("İşlem günlüğü","/gunluk")],
                     "operator":[("Genel görünüm","/"),("Envanter","/envanter"),("Oda teslimleri","/teslimler"),("İşlem günlüğü","/gunluk")]}
            nav_links = "".join(f'<a href="{url}"{" aria-current=page" if self.path_only==url else ""}>{label}</a>' for label,url in links[self.user["role"]])
            nav = f'<nav aria-label="Ana menü">{nav_links}</nav><div class="account"><span><strong>{esc(self.user["name"])}</strong><small>{ROLES[self.user["role"]]}</small></span>{self.form("/cikis","","Çıkış","logout")}</div>'
        msg = get(self.query,"mesaj")[:250]
        flash = f'<p class="flash" role="status">{esc(msg)}</p>' if msg else ""
        self.send(f'<!doctype html><html lang="tr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(title)} · YurtBakım</title><link rel="stylesheet" href="/style.css"><script src="/app.js" defer></script></head><body><header class="topbar"><div>{logo}{nav}</div></header><main>{flash}{body}</main><footer>YurtBakım <span>·</span> BİL 4009 proje demosu</footer></body></html>', status=status, headers=headers)

    def scope(self, row):
        if not row or row["org"] != self.user["org"] or (self.user["role"] != "operator" and row["building"] != self.user["building"]):
            raise Problem("Bu kayıt bulunamadı veya erişim yetkiniz yok.", 404)
        return row

    def role(self, *allowed):
        if self.user["role"] not in allowed:
            raise Problem("Bu işlem için yetkiniz yok.", 403)

    def scope_sql(self, org="f.org", building="p.building"):
        if self.user["role"] == "operator":
            return f"{org}=?", [self.user["org"]]
        return f"{org}=? AND {building}=?", [self.user["org"],self.user["building"]]

    def place(self, key):
        return self.scope(self.one(PLACE_QUERY+" WHERE p.id=?", (key,)))

    def asset(self, key):
        return self.scope(self.one("""SELECT a.*, p.building, p.name place_name FROM assets a
                                      JOIN places p ON p.id=a.place WHERE a.id=?""",(key,)))

    def job(self, key):
        row = self.scope(self.one(JOB_QUERY+" WHERE j.id=?", (key,)))
        if self.user["role"] == "tech" and row["tech"] != self.user["id"]:
            raise Problem("İş kaydı bulunamadı.",404)
        if self.user["role"] == "student" and not self.one("SELECT 1 FROM reports WHERE job=? AND student=?", (key,self.user["id"])):
            raise Problem("İş kaydı bulunamadı.",404)
        return row

    def audit(self, building, entity, entity_id, action, detail):
        self.db.execute("INSERT INTO audit(actor,building,entity,entity_id,action,detail) VALUES(?,?,?,?,?,?)",
                        (self.user["id"],building,entity,entity_id,action,detail))

    def notify(self, job, text):
        self.db.execute("""INSERT INTO notices(recipient,body,job)
                           SELECT DISTINCT student,?,? FROM reports WHERE job=?""", (text,job,job))

    def values(self):
        length = self.headers.get("Content-Length", "0")
        if not length.isdigit() or int(length) > LIMIT:
            raise Problem("Gönderim boyutu en çok 4 MB olabilir.",413)
        body = self.rfile.read(int(length))
        ctype = self.headers.get("Content-Type","")
        if ctype.startswith("application/x-www-form-urlencoded"):
            return {k:x[0] for k,x in parse_qs(body.decode("utf-8"),keep_blank_values=True,max_num_fields=40).items()}
        if ctype.startswith("multipart/form-data"):
            msg = BytesParser(policy=policy.default).parsebytes(b"Content-Type: "+ctype.encode()+b"\r\n\r\n"+body)
            if not msg.is_multipart():
                raise Problem("Form okunamadı.")
            data = {}
            for part in msg.iter_parts():
                name = part.get_param("name",header="content-disposition")
                content = part.get_payload(decode=True)
                if not name or name in data or content is None:
                    raise Problem("Form alanı okunamadı.")
                is_file = part.get_filename() is not None
                if is_file and name not in {"photo","file"}:
                    raise Problem("Bu alana dosya yüklenemez.")
                data[name] = content if is_file else content.decode("utf-8")
            return data
        raise Problem("Form biçimi desteklenmiyor.",415)

    def do_GET(self):
        self.handle_request(False)

    def do_POST(self):
        self.handle_request(True)

    def handle_request(self, post):
        self.user, self.session, self.token = None, None, ""
        parsed = urlsplit(self.path)
        self.path_only = parsed.path
        self.query = {k:v[0] for k,v in parse_qs(parsed.query).items()}
        try:
            if parsed.path in ("/style.css","/app.js") and not post:
                kind = "text/css" if parsed.path.endswith(".css") else "text/javascript"
                self.send((ROOT / parsed.path[1:]).read_bytes(), kind+"; charset=utf-8")
                return
            data = self.values() if post else None
            with closing(connect()) as self.db:
                if post:
                    self.db.execute("BEGIN IMMEDIATE")
                jar = cookies.SimpleCookie(self.headers.get("Cookie",""))
                self.token = jar["yb"].value if "yb" in jar else ""
                self.session = self.one("SELECT * FROM sessions WHERE token=? AND expires>?",(self.token,int(time.time())))
                if self.session and self.session["user"]:
                    self.user = self.one("SELECT * FROM users WHERE id=?",(self.session["user"],))
                if post:
                    csrf = get(data,"csrf")
                    if not self.session or not isinstance(csrf,str) or not hmac.compare_digest(csrf,self.session["csrf"]):
                        raise Problem("Oturum doğrulanamadı. Sayfayı yenileyip tekrar deneyin.",403)
                    result = self.post(parsed.path,data)
                    self.db.commit()
                    self.redirect(*result)
                else:
                    self.get(parsed.path)
        except (Problem, UnicodeError, ValueError, csv.Error) as error:
            message = str(error) if isinstance(error,Problem) else "Gönderilen veri okunamadı."
            self.page("İşlem tamamlanamadı", heading("İşlem tamamlanamadı",message,link("Ana sayfa","/")),getattr(error,"status",400))
        except sqlite3.IntegrityError:
            self.page("Kayıt çakışması",heading("Kayıt çakışması","Bu bilgiler mevcut bir kayıtla çakışıyor.",link("Ana sayfa","/")),409)

    def login_page(self):
        headers = ()
        if not self.session:
            self.token = secrets.token_urlsafe(32)
            self.db.execute("DELETE FROM sessions WHERE expires<=?",(int(time.time()),))
            self.db.execute("INSERT INTO sessions VALUES(?,NULL,?,?)",(self.token,secrets.token_urlsafe(32),int(time.time())+1800))
            self.db.commit()
            self.session = self.one("SELECT * FROM sessions WHERE token=?",(self.token,))
            headers = (self.cookie(self.token,1800),)
        inner = field("E-posta","email",kind="email",attrs='required autocomplete="username"') + field("Parola","password",kind="password",attrs='required autocomplete="current-password"')
        inner += field("Doğrulama kodu (yönetici hesapları)","otp",attrs='inputmode="numeric" autocomplete="one-time-code" maxlength="6"')
        next_path = get(self.query,"devam")
        inner += f'<input type="hidden" name="next" value="{esc(next_path)}">'
        content = '<div class="login-layout"><section class="login-hero"><p class="overline">YURT OPERASYONLARI</p><h1>Arıza ve oda takibi tek yerde.</h1><p>Bildirimden onarıma, oda girişinden çıkışa kadar kayıtları takip edin.</p></section>'
        content += panel("Giriş yap",'<p class="muted">Yurt hesabınızla devam edin.</p>'+self.form("/giris",inner,"Giriş yap","stack"))+"</div>"
        self.page("Giriş",content,headers=headers)

    def login(self, data):
        email = get(data,"email").strip().lower()[:150]
        now = int(time.time())
        bucket = self.client_address[0]
        self.db.execute("DELETE FROM login_limits WHERE expires<=?",(now,))
        limit = self.one("SELECT hits FROM login_limits WHERE bucket=?",(bucket,))
        if limit and limit["hits"] >= 12:
            return ("/giris","Çok fazla deneme. Birkaç dakika sonra tekrar deneyin.")
        self.db.execute("""INSERT INTO login_limits VALUES(?,1,?) ON CONFLICT(bucket)
                           DO UPDATE SET hits=hits+1""",(bucket,now+300))
        user = self.one("SELECT * FROM users WHERE email=?",(email,))
        password = get(data,"password")[:250]
        if not user or not verify_password(password,user["password"]):
            return ("/giris","E-posta, parola veya doğrulama kodu geçersiz.")
        if user["mfa"]:
            step = now // 30
            approved = next((t for t in (step,step-1,step+1) if t>user["mfa_last"] and hmac.compare_digest(totp(user["mfa"],t),get(data,"otp").encode().decode("ascii",errors="ignore"))),None)
            if approved is None:
                return ("/giris","E-posta, parola veya doğrulama kodu geçersiz.")
            self.db.execute("UPDATE users SET mfa_last=? WHERE id=?",(approved,user["id"]))
        self.db.execute("DELETE FROM sessions WHERE token=?",(self.token,))
        self.db.execute("DELETE FROM login_limits WHERE bucket=?",(bucket,))
        token = secrets.token_urlsafe(32)
        self.db.execute("INSERT INTO sessions VALUES(?,?,?,?)",(token,user["id"],secrets.token_urlsafe(32),now+28800))
        dest = get(data,"next")
        if not re.fullmatch(r"/esya/\d+",dest):
            dest = "/"
        return (dest,"",(self.cookie(token,28800),))

    def get(self, path):
        if not self.user:
            if path == "/giris":
                return self.login_page()
            return self.redirect("/giris"+("?devam="+quote(path) if re.fullmatch(r"/esya/\d+",path) else ""))
        routes = {"/":self.dashboard, "/bildir":self.report_form, "/envanter":self.inventory,
                  "/teslimler":self.deliveries, "/gunluk":self.audit_page, "/aktar":self.export,
                  "/giris":lambda: self.redirect()}
        if path in routes:
            return routes[path]()
        match = re.fullmatch(r"/(is|bildirim|foto|esya|qr|teslim)/(\d{1,12})",path)
        if match:
            route,key = match.groups()
            return {"is":self.job_page,"bildirim":self.report_page,"foto":self.photo,"esya":self.asset_page,
                    "qr":self.qr,"teslim":self.delivery_page}[route](int(key))
        raise Problem("Sayfa bulunamadı.",404)

    def post(self,path,data):
        if path=="/giris":
            return self.login(data)
        if not self.user:
            raise Problem("Bu işlem için giriş yapın.",403)
        if path=="/cikis":
            self.db.execute("DELETE FROM sessions WHERE token=?",(self.token,))
            return ("/giris","",(self.cookie(),))
        handlers = {"/bildir":self.create_report,"/is/degistir":self.change_job,
                    "/envanter/yukle":self.import_inventory,"/esya/durum":self.asset_update,
                    "/teslim/baslat":self.start_delivery,"/teslim/surum":self.save_snapshot,
                    "/teslim/itiraz":self.object_delivery,"/teslim/yanit":self.answer_objection}
        if path not in handlers:
            raise Problem("İşlem bulunamadı.",404)
        return handlers[path](data)


    def stats(self, entries):
        open_jobs = [j for j in entries if j["status"] not in FINAL]
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        return len(open_jobs), sum(not j["tech"] for j in open_jobs), sum(j["due"]<now for j in open_jobs), sum(j["status"]=="Çözüm onayında" for j in open_jobs)

    def dashboard(self):
        role = self.user["role"]
        if role == "student":
            reports = self.all("""SELECT r.id,r.job,r.category,r.created,j.status,COALESCE(NULLIF(j.custom_place,''),p.name) name
                FROM reports r JOIN jobs j ON j.id=r.job JOIN places p ON p.id=j.place
                WHERE r.student=? ORDER BY r.id DESC""",(self.user["id"],))
            notices = self.all("SELECT * FROM notices WHERE recipient=? ORDER BY id DESC LIMIT 8",(self.user["id"],))
            body = heading("Bildirimlerim","Arıza kayıtlarınızı ve yapılan işlemleri takip edin.",link("＋ Yeni bildirim","/bildir","primary"))
            rows = [(link(ref("BLD",r["id"]),f'/bildirim/{r["id"]}',"text"),esc(r["name"]),esc(r["category"]),badge(r["status"]),date(r["created"])) for r in reports]
            body += panel("Arıza kayıtları", table(("Bildirim","Konum","Kategori","Durum","Oluşturulma"),rows))
            body += panel("Son güncellemeler","".join(f'<div class="timeline"><strong>{esc(n["body"])}</strong><small>{date(n["created"])}</small></div>' for n in notices) or '<p class="empty">Yeni güncelleme yok.</p>')
            return self.page("Bildirimlerim",body)
        where,args = self.scope_sql()
        if role=="tech":
            where += " AND j.tech=?"
            args.append(self.user["id"])
        entries = self.all(JOB_QUERY+" WHERE "+where+" ORDER BY j.id DESC",args)
        title = {"tech":"İşlerim","manager":"İş takibi","operator":"Operasyon görünümü"}[role]
        description = {"tech":"Size atanan teknik iş emirleri.","manager":"Binanızdaki arızaları, atamaları ve çözüm onaylarını yönetin.","operator":"Tesis ve binalarınızdaki bakım işlerini karşılaştırın."}[role]
        body = heading(title,description,link("CSV indir","/aktar?tur=isler") if role in ("manager","operator") else "")
        labels = ("Açık iş","Atanmamış","Geciken","Çözüm onayında")
        body += '<div class="stats">'+ "".join(f'<a href="/?filtre={code}"><span>{label}</span><strong>{value}</strong></a>' for code,label,value in zip(("acik","atanmamis","geciken","onay"),labels,self.stats(entries)))+"</div>"
        if role=="operator":
            buildings = self.all("SELECT b.id,b.name,f.name facility FROM buildings b JOIN facilities f ON f.id=b.facility WHERE f.org=? ORDER BY b.id",(self.user["org"],))
            rows = [(esc(b["facility"]),link(b["name"],f'/?bina={b["id"]}',"text"),*map(str,self.stats([j for j in entries if j["building"]==b["id"]]))) for b in buildings]
            body += panel("Binalara göre iş yükü",table(("Tesis","Bina",*labels),rows),link("Tüm binalar","/","text"))
        selected = get(self.query,"filtre")
        building = get(self.query,"bina")
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        filters = {"acik":lambda j:j["status"] not in FINAL,"atanmamis":lambda j:j["status"] not in FINAL and not j["tech"],
                   "geciken":lambda j:j["status"] not in FINAL and j["due"]<now,"onay":lambda j:j["status"]=="Çözüm onayında"}
        visible = [j for j in entries if (not building or str(j["building"])==building) and filters.get(selected,lambda j:True)(j)]
        rows = [(link(ref("İŞ",j["id"]),f'/is/{j["id"]}',"text"),f'<strong>{esc(j["place_name"])}</strong><small>{esc(j["building_name"])}</small>',
                 esc(j["category"]),badge(j["priority"]),badge(j["status"]),esc(j["tech_name"] or "Atanmamış"),date(j["due"])) for j in visible]
        list_title = dict(zip(filters,labels)).get(selected,"İş emirleri")
        self.page(title,body+panel(list_title,table(("İş no","Konum","Kategori","Öncelik","Durum","Sorumlu","Hedef"),rows),link("Tüm işler","/","text") if selected or building else ""))

    def report_form(self):
        self.role("student")
        if not self.user["room"]:
            raise Problem("Bildirim oluşturmak için aktif bir oda ilişkisinin bulunması gerekir.",403)
        room = self.place(self.user["room"])
        allowed = self.all(PLACE_QUERY+" WHERE p.building=? AND f.org=? ORDER BY p.common, p.name, p.floor",(room["building"],self.user["org"]))
        inventory = self.all("SELECT id,code,name,place FROM assets WHERE org=? AND place IN (" + ",".join("?" for _ in allowed)+") ORDER BY name",[self.user["org"],*[p["id"] for p in allowed]])
        inner = '<label>Konum<select name="place" required>'
        for group, common in (("Odalar",0),("Ortak alanlar",1)):
            inner += f'<optgroup label="{group}">'
            for p in allowed:
                if p["common"]==common:
                    caption = f'{p["name"]} · {p["floor"]}. kat' if common and p["floor"].isdigit() and "kat" not in p["name"].lower() else p["name"]
                    inner += f'<option value="{p["id"]}"{" selected" if p["id"]==room["id"] else ""}>{esc(caption)}</option>'
            inner += '</optgroup>'
        inner += '</select></label>'
        inner += '<label>Demirbaş (isteğe bağlı)<select name="asset"><option value="">Demirbaş seçmeden devam et</option>'
        inner += "".join(f'<option value="{a["id"]}" data-place="{a["place"]}">{esc(a["name"])} · {esc(a["code"])}</option>' for a in inventory)+"</select></label>"
        inner += choices("Kategori","category",CATEGORIES)+textarea("Açıklama","description","Sorun nerede ve ne zaman ortaya çıkıyor?",True)
        inner += field("Fotoğraf (isteğe bağlı)","photo",kind="file",attrs='accept="image/jpeg,image/png"')
        inner += '<p class="muted">JPEG veya PNG, en çok 3 MB. Fotoğrafa kişi, kimlik belgesi ve özel eşya dahil etmeyin.</p>'
        inner += f'<input type="hidden" name="request_key" value="{secrets.token_urlsafe(24)}">'
        self.page("Yeni bildirim",heading("Yeni arıza bildirimi","Kayıt tamamlandığında bildirim numaranızı göreceksiniz.")+
            '<div class="split">'+panel("Arıza bilgileri",self.form("/bildir",inner,"Bildirimi gönder","stack",True))+
            panel("Acil bir tehlike mi var?",f'<p>Elektrik kıvılcımı, yoğun su baskını veya benzeri bir tehlike varsa nöbetçi personelle hemen iletişime geçin.</p><p><strong>{esc(room["duty"])}</strong></p><p>Can güvenliği riski varsa ilgili acil yardım kanalına başvurun.</p>')+"</div>")

    def create_report(self,data):
        self.role("student")
        request_key = required(data,"request_key","Gönderim anahtarı",64)
        existing = self.one("SELECT id FROM reports WHERE student=? AND request_key=?",(self.user["id"],request_key))
        if existing:
            return (f'/bildirim/{existing["id"]}',"Bu gönderim daha önce kaydedilmiş.")
        if not self.user["room"]:
            raise Problem("Aktif oda ilişkisi gerekiyor.",403)
        place = self.place(number(data,"place"))
        asset = number(data,"asset",True)
        if asset and self.asset(asset)["place"]!=place["id"]:
            raise Problem("Demirbaş seçilen konumda bulunmuyor.")
        category = option(data,"category",CATEGORIES)
        description = required(data,"description","Açıklama")
        photo = get(data,"photo",b"")
        content_type = None
        if photo:
            if not isinstance(photo,bytes) or len(photo)>3_000_000:
                raise Problem("Fotoğraf en çok 3 MB olabilir.")
            try:
                from PIL import Image, UnidentifiedImageError
            except ImportError:
                raise Problem("Fotoğraf modülü kurulu değil. Kurulum kılavuzuna bakın.",503)
            try:
                with Image.open(io.BytesIO(photo),formats=["JPEG","PNG"]) as image:
                    if image.width*image.height>12_000_000:
                        raise Problem("Fotoğraf çözünürlüğü en çok 12 megapiksel olabilir.")
                    image.thumbnail((1600,1600))
                    clean = io.BytesIO()
                    image.convert("RGB").save(clean,format="JPEG",quality=85)
                    photo,content_type = clean.getvalue(),"image/jpeg"
            except (OSError,UnidentifiedImageError,Image.DecompressionBombError):
                raise Problem("Geçerli bir JPEG veya PNG fotoğrafı yükleyin.")
        job = self.db.execute("INSERT INTO jobs(place,asset,category,summary) VALUES(?,?,?,?)",(place["id"],asset,category,description)).lastrowid
        rid = self.db.execute("INSERT INTO reports(student,job,category,description,request_key,photo,photo_type) VALUES(?,?,?,?,?,?,?)",
            (self.user["id"],job,category,description,request_key,photo or None,content_type)).lastrowid
        self.audit(place["building"],"İş",job,"Oluşturuldu",ref("BLD",rid))
        return (f"/bildirim/{rid}",f"{ref('BLD',rid)} numaralı bildirim kaydedildi.")

    def report_record(self,key):
        report = self.one("SELECT * FROM reports WHERE id=?",(key,))
        if not report or (self.user["role"]=="student" and report["student"]!=self.user["id"]):
            raise Problem("Bildirim bulunamadı.",404)
        if self.user["role"]=="student":
            job = self.one(JOB_QUERY+" WHERE j.id=? AND f.org=?",(report["job"],self.user["org"]))
            if not job:
                raise Problem("Bildirim bulunamadı.",404)
        else:
            job = self.job(report["job"])
        return report,job

    def report_page(self,key):
        r,j = self.report_record(key)
        body = heading(ref("BLD",key),f'{j["building_name"]} · {j["place_name"]}',link("Geri dön","/"))
        detail = f'<p>{badge(j["status"])} {badge(j["priority"])}</p><p><strong>{esc(r["category"])}</strong></p><p class="pre">{esc(r["description"])}</p>'
        if r["photo"]:
            expiry = int(time.time()) + 300
            signature = self.photo_signature(key,expiry)
            detail += f'<img class="photo" src="/foto/{key}?sure={expiry}&amp;imza={signature}" alt="Bildirim fotoğrafı">'
        if j["resolution"]:
            detail += f'<p><strong>Teknik işlem özeti</strong></p><p class="pre">{esc(j["resolution"])}</p>'
        body += panel("Bildirim ayrıntıları",detail)
        if self.user["role"]=="student":
            history = self.all("""SELECT action,created FROM audit WHERE entity='İş' AND entity_id=?
                                 AND action IN ('Oluşturuldu','Atandı','Durum değişti','Çözüm bildirildi','Doğrulandı','Yeniden açıldı','İptal','Mükerrer') ORDER BY id DESC""",(j["id"],))
            body += panel("İşlem geçmişi",table(("İşlem","Tarih"),[(esc(e["action"]),date(e["created"])) for e in history]))
            if j["status"] in ("Çözüm onayında","Kapalı"):
                hidden = f'<input type="hidden" name="report" value="{key}">'
                forms = self.form("/is/degistir",hidden+'<input type="hidden" name="action" value="confirm">',"Çözümü doğrula") if j["status"]=="Çözüm onayında" else ""
                forms += self.form("/is/degistir",hidden+'<input type="hidden" name="action" value="reopen">'+textarea("Yeniden açma gerekçesi","reason","Sorunun nasıl devam ettiğini yazın.",True),"Yeniden aç","stack")
                body += panel("Çözüm doğrulama",forms)
        self.page("Bildirim ayrıntısı",body)

    def photo_signature(self,key,expiry):
        message = f"photo:{key}:{expiry}".encode()
        return hmac.digest(self.session["csrf"].encode(),message,"sha256").hex()

    def photo(self,key):
        r,_ = self.report_record(key)
        expiry = get(self.query,"sure")
        signature = get(self.query,"imza")
        if (not r["photo"] or not re.fullmatch(r"[0-9]{1,12}",expiry)
                or not re.fullmatch(r"[0-9a-f]{64}",signature) or int(expiry)<int(time.time())
                or not hmac.compare_digest(self.photo_signature(key,int(expiry)),signature)):
            raise Problem("Fotoğraf bulunamadı.",404)
        self.send(r["photo"],r["photo_type"])

    def job_page(self,key):
        self.role("tech","manager","operator")
        j = self.job(key)
        hidden = f'<input type="hidden" name="job" value="{key}">'
        details = f'<p>{badge(j["status"])} {badge(j["priority"])}</p><dl><dt>Kategori</dt><dd>{esc(j["category"])}</dd><dt>Sorumlu</dt><dd>{esc(j["tech_name"] or "Atanmamış")}</dd><dt>Hedef</dt><dd>{date(j["due"])}</dd></dl>'
        details += f'<p class="pre">{esc(j["summary"])}</p>'
        for label,k in (("Bekleme / işlem gerekçesi","reason"),("Çözüm özeti","resolution")):
            if j[k]:
                details += f'<p><strong>{label}</strong></p><p class="pre">{esc(j[k])}</p>'
        if j["asset"]:
            details += f'<p>{link(j["asset_name"]+" · "+j["asset_code"],f"/esya/{j['asset']}","text")}</p>'
        if j["parent"]:
            details += f'<p>{link("Ana iş emri",f"/is/{j['parent']}","text")}</p>'
        body = heading(ref("İŞ",key),f'{j["facility_name"]} · {j["building_name"]} · {j["place_name"]}',link("İş listesi","/"))+panel("İş ayrıntıları",details)
        role = self.user["role"]
        if role=="manager" and j["status"] not in FINAL:
            techs = self.all("SELECT id,name FROM users WHERE role='tech' AND org=? AND building=? ORDER BY name",(j["org"],j["building"]))
            assets = [] if j["custom_place"] else self.all("SELECT id,name,code FROM assets WHERE place=? ORDER BY name",(j["place"],))
            assign = select("Teknisyen","tech",[(t["id"],t["name"]) for t in techs],"Atanmamış",j["tech"])
            assign += choices("Öncelik","priority",PRIORITIES,j["priority"])
            assign += select("Demirbaş","asset",[(a["id"],a["name"]+" · "+a["code"]) for a in assets],"Bağlantı yok",j["asset"])
            assign += '<input type="hidden" name="action" value="assign">'
            body += panel("Atama ve öncelik",self.form("/is/degistir",hidden+assign,"Atamayı kaydet","stack"))
            close = select("İşlem","action",[("cancel","İptal et"),("merge","Mükerrer olarak birleştir")])
            close += textarea("İptal gerekçesi","reason")+field("Ana iş no (mükerrer ise)","parent",kind="number",attrs='min="1"')
            body += panel("İptal veya mükerrer kayıt",self.form("/is/degistir",hidden+close,"İşlemi kaydet","stack"))
        if role=="tech" and j["status"] in ("Atandı","İşlemde","Bekliyor","Yeniden açıldı"):
            work = choices("Yeni durum","action",("İşlemde","Bekliyor","Çözüm bildir"))+textarea("Bekleme nedeni / çözüm özeti","reason","Bekleme ve çözüm bildiriminde zorunlu.")
            body += panel("Teknik güncelleme",self.form("/is/degistir",hidden+work,"Güncellemeyi kaydet","stack"))
        reports = self.all("SELECT id,category,created FROM reports WHERE job=? ORDER BY id",(key,))
        body += panel("Bağlı bildirimler",table(("Bildirim","Kategori","Tarih"),[(link(ref("BLD",r["id"]),f'/bildirim/{r["id"]}',"text"),esc(r["category"]),date(r["created"])) for r in reports]))
        body += panel("İşlem geçmişi",self.timeline("İş",key,role))
        self.page("İş emri",body)

    def timeline(self,entity,key,role):
        rows = self.all("""SELECT a.*,u.name FROM audit a JOIN users u ON u.id=a.actor
                           WHERE a.entity=? AND a.entity_id=? ORDER BY a.id DESC""",(entity,key))
        return table(("İşlem","Ayrıntı","Kullanıcı","Tarih"),[(esc(r["action"]),esc(r["detail"]),esc("Öğrenci" if role=="tech" and r["action"] in ("Oluşturuldu","Yeniden açıldı","Doğrulandı") else r["name"]),date(r["created"])) for r in rows])

    def change_job(self,data):
        action = get(data,"action")
        role = self.user["role"]
        if role=="student":
            r,j = self.report_record(number(data,"report"))
            if action=="confirm" and j["status"]=="Çözüm onayında":
                status,label,reason = "Kapalı","Doğrulandı",""
            elif action=="reopen" and j["status"] in ("Kapalı","Çözüm onayında"):
                status,label,reason = "Yeniden açıldı","Yeniden açıldı",required(data,"reason","Yeniden açma gerekçesi")
            else:
                raise Problem("Bu iş için seçilen işlem uygulanamıyor.",409)
            self.db.execute("UPDATE jobs SET status=?,reason=?,due=CASE WHEN ?='Yeniden açıldı' THEN datetime('now','+2 days') ELSE due END WHERE id=?",(status,reason,status,j["id"]))
            self.audit(j["building"],"İş",j["id"],label,f'{j["status"]} → {status}'+(f" · {reason}" if reason else ""))
            self.notify(j["id"],f'{ref("İŞ",j["id"])} · {status}')
            return (f'/bildirim/{r["id"]}',"Çözüm geri bildiriminiz kaydedildi.")
        self.role("manager","tech")
        j = self.job(number(data,"job"))
        key = j["id"]
        if j["status"] in FINAL:
            raise Problem("Bu iş emri tamamlanmış.",409)
        if role=="manager":
            if action=="assign":
                tech = number(data,"tech",True)
                asset = number(data,"asset",True)
                priority = option(data,"priority",PRIORITIES)
                technician = self.one("SELECT name FROM users WHERE id=? AND org=? AND building=? AND role='tech'",(tech,j["org"],j["building"]))
                if tech and not technician:
                    raise Problem("Bu iş için yetkili teknisyen seçin.")
                if asset and (j["custom_place"] or self.asset(asset)["place"]!=j["place"]):
                    raise Problem("Demirbaş işin konumunda bulunmuyor.")
                status = j["status"]
                if tech!=j["tech"] and status!="Çözüm onayında":
                    status = "Atandı" if tech else "Yeni"
                self.db.execute("UPDATE jobs SET tech=?,asset=?,priority=?,status=? WHERE id=?",(tech,asset,priority,status,key))
                tech_name = technician["name"] if technician else "Atanmamış"
                detail = f'{j["status"]} → {status} · {tech_name} · {j["priority"]} → {priority} · Demirbaş {j["asset"] or "—"} → {asset or "—"}'
                label = "Atandı" if tech!=j["tech"] else "İş bilgileri güncellendi"
            elif action=="cancel":
                reason = required(data,"reason","İptal gerekçesi")
                status,label,detail = "İptal","İptal",f'{j["status"]} → İptal · {reason}'
                self.db.execute("UPDATE jobs SET status=?,reason=? WHERE id=?",(status,reason,key))
            elif action=="merge":
                parent = self.job(number(data,"parent"))
                if parent["id"]==key or ((parent["custom_place"].casefold()!=j["custom_place"].casefold()) or (not j["custom_place"] and parent["place"]!=j["place"]) or parent["building"]!=j["building"]) or parent["status"] in FINAL or parent["status"]=="Çözüm onayında":
                    raise Problem("Aynı konumda, işlem bekleyen farklı bir ana iş seçin.")
                status,label,detail = "Mükerrer","Mükerrer",f'{j["status"]} → Mükerrer · Ana iş {ref("İŞ",parent["id"])}'
                self.db.execute("UPDATE jobs SET status=?,parent=? WHERE id=?",(status,parent["id"],key))
                self.db.execute("UPDATE reports SET job=? WHERE job=?",(parent["id"],key))
                self.audit(j["building"],"İş",parent["id"],"Bildirim birleştirildi",ref("İŞ",key))
                self.notify(parent["id"],f'Bildirim ortak iş emrine bağlandı · {ref("İŞ",parent["id"])}')
            else:
                raise Problem("Geçersiz işlem.")
        else:
            if j["status"] not in ("Atandı","İşlemde","Bekliyor","Yeniden açıldı"):
                raise Problem("Teknik güncelleme şu anda uygulanamıyor.",409)
            action = option(data,"action",("İşlemde","Bekliyor","Çözüm bildir"))
            reason = required(data,"reason","Bekleme nedeni" if action=="Bekliyor" else "Çözüm özeti") if action!="İşlemde" else ""
            status = "Çözüm onayında" if action=="Çözüm bildir" else action
            label = "Çözüm bildirildi" if action=="Çözüm bildir" else "Durum değişti"
            detail = f'{j["status"]} → {status}'+(f" · {reason}" if reason else "")
            self.db.execute("UPDATE jobs SET status=?,reason=?,resolution=? WHERE id=?",
                            (status,reason if action=="Bekliyor" else "",reason if action=="Çözüm bildir" else "",key))
        self.audit(j["building"],"İş",key,label,detail)
        if action!="merge":
            self.notify(key,f'{ref("İŞ",key)} · {status}')
        return (f"/is/{key}","İş emri güncellendi.")


    def inventory(self):
        self.role("manager","operator")
        where,args = self.scope_sql()
        places = self.all(PLACE_QUERY+" WHERE "+where+" ORDER BY f.name,b.name,p.floor,p.name",args)
        selected = get(self.query,"konum")
        assets = self.all(f"""SELECT a.*,p.name place_name,b.name building_name FROM assets a JOIN places p ON p.id=a.place
                              JOIN buildings b ON b.id=p.building JOIN facilities f ON f.id=b.facility WHERE {where} ORDER BY b.name,p.name,a.code""",args)
        rows = [(link(a["code"],f'/esya/{a["id"]}',"text"),esc(a["name"]),esc(a["building_name"]),esc(a["place_name"]),esc(a["mode"]),str(a["quantity"]),badge(a["condition"])) for a in assets if not selected or str(a["place"])==selected]
        body = heading("Oda envanteri","Oda ve ortak alanlardaki demirbaşların durumunu izleyin.",link("CSV indir","/aktar?tur=esya"))
        filter_form = '<form class="filters" method="get">'+select("Konum","konum",[(p["id"],p["building_name"]+" · "+p["name"]) for p in places],"Tümü",selected)+"<button>Filtrele</button></form>"
        body += panel("Demirbaşlar",filter_form+table(("Kod","Demirbaş","Bina","Konum","Takip","Adet","Durum"),rows))
        body += panel("Oda ve ortak alanlar",table(("Tesis","Bina","Kat","Konum","Tür"),[(esc(p["facility_name"]),esc(p["building_name"]),esc(p["floor"]),link(p["name"],f'?konum={p["id"]}',"text"),"Ortak alan" if p["common"] else "Oda") for p in places]))
        if self.user["role"]=="manager":
            inner = choices("İçe aktarım türü","kind",("Oda","Demirbaş"))+field("CSV dosyası","file",kind="file",attrs='accept=".csv" required')+field("Veri kaynağı","source",attrs='required maxlength="120"')
            body += panel("CSV ile yükle",
                '<p class="muted">UTF-8 ve virgülle ayrılmış CSV kullanın. Tüm satırlar geçerliyse dosya kaydedilir.</p>'+
                '<p>'+link("Oda şablonu","/aktar?tur=sablon-oda","text")+" · "+link("Demirbaş şablonu","/aktar?tur=sablon-esya","text")+"</p>"+
                self.form("/envanter/yukle",inner,"Dosyayı içe aktar","stack",True))
        self.page("Envanter",body)

    def import_inventory(self,data):
        self.role("manager")
        kind = option(data,"kind",("Oda","Demirbaş"))
        source = required(data,"source","Veri kaynağı",120)
        file = get(data,"file",b"")
        if not isinstance(file,bytes) or not file or len(file)>1_000_000:
            raise Problem("En çok 1 MB boyutunda bir CSV seçin.")
        building,org = self.user["building"],self.user["org"]
        cols = ("kat","konum","ortak") if kind=="Oda" else ("kat","konum","kod","ad","adet","durum","takip")
        reader = csv.DictReader(io.StringIO(file.decode("utf-8-sig")),strict=True)
        if reader.fieldnames!=list(cols):
            raise Problem("CSV sütun başlıkları şablonla eşleşmiyor.")
        count = 0
        for i,row in enumerate(reader,2):
            try:
                if i>1001 or None in row or any(v is None for v in row.values()):
                    raise Problem("Satır biçimi veya 1.000 kayıt sınırı geçersiz.")
                floor = required(row,"kat","Kat",25)
                name = required(row,"konum","Konum",80)
                if kind=="Oda":
                    common = option(row,"ortak",("0","1"))
                    key = self.db.execute("INSERT INTO places(building,floor,name,common) VALUES(?,?,?,?)",(building,floor,name,common)).lastrowid
                else:
                    place = self.one("SELECT id FROM places WHERE building=? AND floor=? AND name=?",(building,floor,name))
                    if not place:
                        raise Problem("Bu bina ve katta konum bulunamadı.")
                    code = required(row,"kod","Kod",45)
                    title = required(row,"ad","Ad",100)
                    qty = number(row,"adet")
                    condition = option(row,"durum",CONDITIONS)
                    mode = option(row,"takip",("Tekil","Adet"))
                    if qty>100000 or (mode=="Tekil" and qty!=1):
                        raise Problem("Tekil kayıt için adet 1 olmalıdır. Adet üst sınırı 100.000.")
                    key = self.db.execute("INSERT INTO assets(org,place,code,name,quantity,condition,mode) VALUES(?,?,?,?,?,?,?)",
                                          (org,place["id"],code,title,qty,condition,mode)).lastrowid
                self.audit(building,kind,key,"CSV aktarımı",source)
                count += 1
            except sqlite3.IntegrityError as error:
                raise Problem(f"Satır {i} mevcut bir kayıtla çakışıyor.") from error
            except Problem as error:
                raise Problem(f"Satır {i} · {error}") from error
        if not count:
            raise Problem("CSV dosyasında aktarılacak satır yok.")
        return ("/envanter",f"{count} kayıt içe aktarıldı.")

    def allowed_asset(self,key):
        a = self.asset(key)
        if self.user["role"]=="tech" and not self.one("SELECT 1 FROM jobs WHERE asset=? AND tech=?",(key,self.user["id"])):
            raise Problem("Demirbaş bulunamadı.",404)
        if self.user["role"]=="student" and a["place"]!=self.user["room"]:
            raise Problem("Demirbaş bulunamadı.",404)
        return a

    def asset_page(self,key):
        a = self.allowed_asset(key)
        role = self.user["role"]
        detail = f'<dl><dt>Kod</dt><dd>{esc(a["code"])}</dd><dt>Takip</dt><dd>{esc(a["mode"])}</dd><dt>Adet</dt><dd>{a["quantity"]}</dd><dt>Durum</dt><dd>{badge(a["condition"])}</dd></dl>'
        body = heading(a["name"],a["place_name"],link("Envantere dön","/envanter") if role in ("manager","operator") else link("Ana sayfa","/"))+panel("Demirbaş bilgileri",detail)
        if role in ("manager","operator"):
            body += panel("Demirbaş QR etiketi",f'<img class="qr" src="/qr/{key}" alt="Demirbaş QR kodu"><p>{esc(a["code"])}</p>')
        if role=="manager":
            inner = f'<input type="hidden" name="asset" value="{key}">'+choices("Durum","condition",CONDITIONS,a["condition"])
            inner += field("Adet","quantity",a["quantity"],"number",'min="1" max="100000" required')+textarea("Değişiklik gerekçesi","reason","Örnek: dönem sonu saha kontrolü",True)
            body += panel("Durumu güncelle",self.form("/esya/durum",inner,"Değişikliği kaydet","stack"))
        if role!="student":
            sql = JOB_QUERY+" WHERE j.asset=?"
            args = [key]
            if role=="tech":
                sql += " AND j.tech=?"
                args.append(self.user["id"])
            jobs = self.all(sql+" ORDER BY j.id DESC",args)
            body += panel("Bağlı iş emirleri",table(("İş","Kategori","Durum"),[(link(ref("İŞ",j["id"]),f'/is/{j["id"]}',"text"),esc(j["category"]),badge(j["status"])) for j in jobs]))
            body += panel("Envanter geçmişi",self.timeline("Demirbaş",key,role))
        self.page(a["name"],body)

    def qr(self,key):
        self.role("manager","operator")
        self.asset(key)
        base = getattr(self.server,"public_url","http://127.0.0.1:8000")
        target = f"{base}/esya/{key}"
        stream = io.BytesIO()
        try:
            import qrcode
            qrcode.make(target).save(stream,format="PNG")
        except ImportError:
            try:
                from PIL import Image, ImageDraw
                from reportlab.graphics.barcode.qrencoder import QRCode, QRErrorCorrectLevel
            except ImportError as error:
                raise Problem("QR modülü kurulu değil. Kurulum kılavuzuna bakın.",503) from error
            code = QRCode(None,QRErrorCorrectLevel.M)
            code.addData(target)
            code.make()
            size = code.getModuleCount()
            scale, border = 7,4
            image = Image.new("RGB",((size+2*border)*scale,)*2,"white")
            draw = ImageDraw.Draw(image)
            for y in range(size):
                for x in range(size):
                    if code.isDark(y,x):
                        left,top = (x+border)*scale,(y+border)*scale
                        draw.rectangle((left,top,left+scale-1,top+scale-1),fill="black")
            image.save(stream,format="PNG")
        self.send(stream.getvalue(),"image/png")

    def asset_update(self,data):
        self.role("manager")
        a = self.asset(number(data,"asset"))
        condition = option(data,"condition",CONDITIONS)
        quantity = number(data,"quantity")
        if quantity>100000 or (a["mode"]=="Tekil" and quantity!=1):
            raise Problem("Tekil kayıt için adet 1 olmalıdır. Adet üst sınırı 100.000.")
        reason = required(data,"reason","Değişiklik gerekçesi")
        self.db.execute("UPDATE assets SET condition=?,quantity=? WHERE id=?",(condition,quantity,a["id"]))
        self.audit(a["building"],"Demirbaş",a["id"],"Durum güncellendi",f'{a["condition"]} × {a["quantity"]} → {condition} × {quantity} · {reason}')
        return (f'/esya/{a["id"]}',"Demirbaş güncellendi.")

    def deliveries(self):
        self.role("student","manager","operator")
        role = self.user["role"]
        where,args = self.scope_sql()
        if role=="student":
            where += " AND d.student=? AND d.place=? AND NOT EXISTS (SELECT 1 FROM deliveries newer WHERE newer.student=d.student AND newer.id>d.id)"
            args.extend([self.user["id"],self.user["room"]])
        rows = self.all("""SELECT d.*,u.name student_name,p.name place_name,b.name building_name,
            (SELECT count(*) FROM objections o WHERE o.delivery=d.id AND o.answered IS NULL) pending
            FROM deliveries d JOIN users u ON u.id=d.student JOIN places p ON p.id=d.place
            JOIN buildings b ON b.id=p.building JOIN facilities f ON f.id=b.facility WHERE """+where+" ORDER BY d.id DESC",args)
        title = "Oda teslimim" if role=="student" else "Oda teslimleri"
        body = heading(title,"Giriş ve çıkış durumlarını sürüm geçmişiyle inceleyin.",
                       link("CSV indir","/aktar?tur=teslim") if role!="student" else "")
        results = [(link(ref("TSL",r["id"]),f'/teslim/{r["id"]}',"text"),esc(r["student_name"]),esc(r["building_name"]),esc(r["place_name"]),date(r["opened"]),badge("Çıkış işlendi" if r["closed"] else "Aktif"),str(r["pending"])) for r in rows]
        body += panel("Teslim kayıtları",table(("Kayıt","Öğrenci","Bina","Oda","Giriş","Durum","Açık itiraz"),results))
        if role=="manager":
            students = self.all("""SELECT id,name FROM users WHERE org=? AND building=? AND role='student'
                                    ORDER BY name""",(self.user["org"],self.user["building"]))
            rooms = self.all("SELECT id,name FROM places WHERE building=? AND common=0 ORDER BY floor,name",(self.user["building"],))
            inner = select("Öğrenci","student",[(u["id"],u["name"]) for u in students],"Seçin")
            inner += select("Oda","place",[(p["id"],p["name"]) for p in rooms],"Seçin")+textarea("Giriş notu","note","Oda teslimine ilişkin kısa not.",True)
            body += panel("Yeni oda teslimi",self.form("/teslim/baslat",inner,"Giriş sürümünü oluştur","stack"))
        self.page(title,body)

    def delivery(self,key):
        self.role("student","manager","operator")
        d = self.scope(self.one("""SELECT d.*,u.name student_name,p.name place_name,p.building,f.org,b.name building_name,u.room current_room
            FROM deliveries d JOIN users u ON u.id=d.student JOIN places p ON p.id=d.place JOIN buildings b ON b.id=p.building
            JOIN facilities f ON f.id=b.facility WHERE d.id=?""",(key,)))
        # A student may review a recorded exit until their room assignment changes.
        if self.user["role"]=="student" and (d["student"]!=self.user["id"] or d["place"]!=self.user["room"] or (d["closed"] and self.one("SELECT 1 FROM deliveries WHERE student=? AND id>? ",(d["student"],key)))):
            raise Problem("Teslim kaydı bulunamadı.",404)
        return d

    def current_items(self,place):
        return [dict(r) for r in self.all("SELECT code,name,quantity,condition FROM assets WHERE place=? ORDER BY code",(place,))]

    def snapshot(self,d,kind,note):
        key = self.db.execute("INSERT INTO snapshots(delivery,actor,kind,note,items) VALUES(?,?,?,?,?)",
                              (d["id"],self.user["id"],kind,note,json.dumps(self.current_items(d["place"]),ensure_ascii=False))).lastrowid
        self.audit(d["building"],"Teslim",d["id"],kind+" sürümü",f"{ref('SRM',key)} · {note}")
        return key

    def start_delivery(self,data):
        self.role("manager")
        student = self.one("SELECT * FROM users WHERE id=? AND role='student' AND org=? AND building=?",
                           (number(data,"student"),self.user["org"],self.user["building"]))
        room = self.place(number(data,"place"))
        note = required(data,"note","Giriş notu")
        if not student or room["common"]:
            raise Problem("Yetkili olduğunuz binadan öğrenci ve oda seçin.")
        if self.one("SELECT 1 FROM deliveries WHERE student=? AND closed IS NULL",(student["id"],)):
            raise Problem("Yeni teslimden önce öğrencinin açık oda teslimi kapatılmalıdır.",409)
        self.db.execute("UPDATE users SET room=? WHERE id=?",(room["id"],student["id"]))
        key = self.db.execute("INSERT INTO deliveries(student,place) VALUES(?,?)",(student["id"],room["id"])).lastrowid
        self.snapshot(self.delivery(key),"Giriş",note)
        return (f"/teslim/{key}","Giriş sürümü oluşturuldu.")

    def save_snapshot(self,data):
        self.role("manager")
        d = self.delivery(number(data,"delivery"))
        kind = option(data,"kind",("Giriş","Çıkış"))
        note = required(data,"note","İşlem notu")
        if d["closed"] and d["current_room"]!=d["place"]:
            raise Problem("Oda değişiminden sonra bu teslimin demirbaşları güncellenemez.",409)
        if d["closed"] and self.one("SELECT 1 FROM deliveries WHERE student=? AND id>?",(d["student"],d["id"])):
            raise Problem("Yeni teslim açıldıktan sonra önceki odaya yeni sürüm eklenemez.",409)
        self.snapshot(d,kind,note)
        if kind=="Çıkış":
            self.db.execute("UPDATE deliveries SET closed=COALESCE(closed,CURRENT_TIMESTAMP) WHERE id=?",(d["id"],))
        return (f'/teslim/{d["id"]}',"Yeni sürüm kaydedildi.")

    def delivery_page(self,key):
        d = self.delivery(key)
        role = self.user["role"]
        snapshots = self.all("SELECT s.*,u.name author FROM snapshots s JOIN users u ON u.id=s.actor WHERE s.delivery=? ORDER BY s.id DESC",(key,))
        selected = get(self.query,"surum")
        version = next((s for s in snapshots if str(s["id"])==selected),None)
        if selected and not version:
            raise Problem("Sürüm bulunamadı.",404)
        entry = next((s for s in snapshots if s["kind"]=="Giriş"),None)
        exit_version = next((s for s in snapshots if s["kind"]=="Çıkış"),None)
        if version and version["kind"]=="Giriş":
            entry = version
        shown = version if version and version["kind"]=="Çıkış" else exit_version
        before = {a["code"]:a for a in json.loads(entry["items"])} if entry else {}
        after = {a["code"]:a for a in (json.loads(shown["items"]) if shown else self.current_items(d["place"]))}
        rows = []
        for code in sorted(before.keys() | after.keys()):
            old,new = before.get(code),after.get(code)
            state = "Değişiklik yok" if old==new else "Yeni eşya" if not old else "Eksik" if not new else "Değişti"
            view = lambda a: f'{esc(a["condition"])} · {a["quantity"]} adet' if a else "—"
            rows.append((esc(code),esc((new or old)["name"]),view(old),view(new),badge(state)))
        title = ref("TSL",key)
        body = heading(title,f'{d["building_name"]} · {d["place_name"]} · {d["student_name"]}',link("Teslim listesi","/teslimler"))
        context = f'<p class="muted">Giriş {ref("SRM",entry["id"]) if entry else "—"} · '+(f'Çıkış {ref("SRM",shown["id"])}' if shown else "Güncel envanter")+"</p>"
        body += panel("Demirbaş karşılaştırması",context+table(("Kod","Demirbaş","Giriş","Çıkış" if shown else "Güncel","Fark"),rows))
        body += panel("Sürüm geçmişi",table(("Sürüm","Tür","Not","Kaydeden","Tarih"),[(link(ref("SRM",s["id"]),f'?surum={s["id"]}',"text"),esc(s["kind"]),esc(s["note"]),esc(s["author"]),date(s["created"])) for s in snapshots]))
        hidden = f'<input type="hidden" name="delivery" value="{key}">'
        if role=="manager" and d["current_room"]==d["place"] and not self.one("SELECT 1 FROM deliveries WHERE student=? AND id>?",(d["student"],key)):
            inner = choices("Sürüm türü","kind",("Giriş","Çıkış"))+textarea("İşlem notu","note","Düzeltme gerekçesini veya çıkış kontrolü sonucunu yazın.",True)
            body += panel("Yeni teslim sürümü",self.form("/teslim/surum",hidden+inner,"Sürümü kaydet","stack"))
        if role=="student" and snapshots:
            inner = select("İtiraz edilen sürüm","snapshot",[(s["id"],ref("SRM",s["id"])+" · "+s["kind"]) for s in snapshots],selected=version["id"] if version else None)
            inner += textarea("İtiraz açıklaması","detail","Hangi eşyanın hangi durumuna itiraz ettiğinizi belirtin.",True)
            body += panel("Teslim itirazı",self.form("/teslim/itiraz",hidden+inner,"İtiraz gönder","stack"))
        objections = self.all("SELECT * FROM objections WHERE delivery=? ORDER BY id DESC",(key,))
        boxes = []
        for obj in objections:
            details = f'<div class="objection"><strong>{ref("SRM",obj["snapshot"])}</strong> {badge("Yanıtlandı" if obj["answered"] else "Yanıt bekliyor")}<p class="pre">{esc(obj["detail"])}</p><small>{date(obj["created"])}</small>'
            if obj["answered"]:
                details += f'<p class="pre"><strong>Yanıt</strong><br>{esc(obj["answer"])}</p>'
            elif role=="manager":
                inner = hidden+f'<input type="hidden" name="objection" value="{obj["id"]}">'+textarea("Yanıt","answer",required_attr=True)
                details += self.form("/teslim/yanit",inner,"Yanıtı kaydet","stack")
            boxes.append(details+"</div>")
        body += panel("İtirazlar","".join(boxes) or '<p class="empty">Henüz itiraz yok.</p>')
        self.page(title,body)

    def object_delivery(self,data):
        self.role("student")
        d = self.delivery(number(data,"delivery"))
        version = number(data,"snapshot")
        if not self.one("SELECT 1 FROM snapshots WHERE delivery=? AND id=?",(d["id"],version)):
            raise Problem("Geçerli bir teslim sürümü seçin.")
        detail = required(data,"detail","İtiraz açıklaması")
        key = self.db.execute("INSERT INTO objections(delivery,snapshot,student,detail) VALUES(?,?,?,?)",(d["id"],version,self.user["id"],detail)).lastrowid
        self.audit(d["building"],"Teslim",d["id"],"İtiraz açıldı",ref("ITR",key))
        return (f'/teslim/{d["id"]}',"İtirazınız kaydedildi.")

    def answer_objection(self,data):
        self.role("manager")
        d = self.delivery(number(data,"delivery"))
        key = number(data,"objection")
        answer = required(data,"answer","Yanıt")
        changed = self.db.execute("UPDATE objections SET answer=?,answered=CURRENT_TIMESTAMP WHERE delivery=? AND id=? AND answered IS NULL",(answer,d["id"],key))
        if not changed.rowcount:
            raise Problem("Açık itiraz bulunamadı.",404)
        self.audit(d["building"],"Teslim",d["id"],"İtiraz yanıtlandı",ref("ITR",key))
        return (f'/teslim/{d["id"]}',"İtiraz yanıtlandı.")

    def audit_rows(self,limit=""):
        where,args = self.scope_sql(building="b.id")
        return self.all("""SELECT a.*,u.name,b.name building_name FROM audit a JOIN users u ON u.id=a.actor
            JOIN buildings b ON b.id=a.building JOIN facilities f ON f.id=b.facility WHERE """+where+" ORDER BY a.id DESC"+limit,args)

    def audit_page(self):
        self.role("manager","operator")
        rows = [(date(r["created"]),esc(r["building_name"]),esc(r["name"]),esc(r["entity"]+" "+str(r["entity_id"])),esc(r["action"]),esc(r["detail"])) for r in self.audit_rows(" LIMIT 250")]
        self.page("İşlem günlüğü",heading("İşlem günlüğü","Yetki alanınızdaki son 250 işlem.",link("CSV indir","/aktar?tur=gunluk"))+
                 panel("Denetim kayıtları",table(("Tarih","Bina","Kullanıcı","Kayıt","İşlem","Ayrıntı"),rows)))

    def export(self):
        self.role("manager","operator")
        kind = get(self.query,"tur")
        where,args = self.scope_sql()
        if kind=="isler":
            rows = self.all(JOB_QUERY+" WHERE "+where+" ORDER BY j.id",args)
            headers = ("iş","tesis","bina","konum","kategori","öncelik","durum","sorumlu","hedef","özet")
            values = [(ref("İŞ",r["id"]),r["facility_name"],r["building_name"],r["place_name"],r["category"],r["priority"],r["status"],r["tech_name"] or "",r["due"],r["summary"]) for r in rows]
        elif kind=="esya":
            headers = ("tesis","bina","kat","konum","kod","ad","adet","durum","takip")
            values = self.all(f"""SELECT f.name,b.name,p.floor,p.name,a.code,a.name,a.quantity,a.condition,a.mode
                FROM assets a JOIN places p ON p.id=a.place JOIN buildings b ON b.id=p.building
                JOIN facilities f ON f.id=b.facility WHERE {where} ORDER BY b.id,p.id,a.code""",args)
        elif kind=="gunluk":
            headers = ("tarih","bina","kullanıcı","varlık","kimlik","işlem","ayrıntı")
            values = [(r["created"],r["building_name"],r["name"],r["entity"],r["entity_id"],r["action"],r["detail"]) for r in self.audit_rows()]
        elif kind=="teslim":
            headers = ("teslim","oda","bina","sürüm","tür","tarih","kod","ad","adet","durum")
            rows = self.all(f"""SELECT d.id delivery,p.name place,b.name building,s.id,s.kind,s.created,s.items
                               FROM snapshots s JOIN deliveries d ON d.id=s.delivery JOIN places p ON p.id=d.place
                               JOIN buildings b ON b.id=p.building JOIN facilities f ON f.id=b.facility
                               WHERE {where} ORDER BY d.id,s.id""",args)
            values = [(r["delivery"],r["place"],r["building"],r["id"],r["kind"],r["created"],
                       a["code"],a["name"],a["quantity"],a["condition"]) for r in rows for a in (json.loads(r["items"]) or [dict(code="",name="",quantity="",condition="")])]
        elif kind=="sablon-oda":
            headers,values = ("kat","konum","ortak"),[("3","Oda 301",0),("3","Dinlenme salonu",1)]
        elif kind=="sablon-esya":
            headers,values = ("kat","konum","kod","ad","adet","durum","takip"),[("2","Oda 204","KB-204-R02","Kitaplık",1,"İyi","Tekil")]
        else:
            raise Problem("Dışa aktarım türü bulunamadı.",404)
        self.send(csv_bytes(headers,values),"text/csv; charset=utf-8",headers=(("Content-Disposition",f'attachment; filename="yurtbakim-{kind}.csv"'),))


def backup(target):
    if not DB.is_file():
        raise SystemExit("Önce demo veritabanını oluşturun.")
    target = Path(target)
    if target.exists():
        raise SystemExit("Yedek hedefi zaten var. Yeni bir dosya adı seçin.")
    target.parent.mkdir(parents=True,exist_ok=True)
    with closing(connect()) as source, closing(sqlite3.connect(target)) as destination:
        source.backup(destination)
        if destination.execute("PRAGMA integrity_check").fetchone()[0]!="ok":
            raise SystemExit("Yedek bütünlük kontrolü başarısız.")
    print(f"Yedek hazır: {target}")


def main():
    parser = argparse.ArgumentParser(description="YurtBakım yerel proje demosu")
    parser.add_argument("--port",type=int,default=8000)
    parser.add_argument("--host",default="127.0.0.1")
    parser.add_argument("--public-url",help="QR etiketinde kullanılacak uygulama adresi")
    parser.add_argument("--otp",metavar="EPOSTA",help="Demo yönetici hesabının geçerli doğrulama kodunu göster")
    parser.add_argument("--backup",metavar="DOSYA",help="SQLite yedeği oluştur ve bütünlüğünü doğrula")
    args = parser.parse_args()
    if args.backup:
        return backup(args.backup)
    install()
    if args.otp:
        with closing(connect()) as db:
            email = args.otp if "@" in args.otp else args.otp+"@demo.test"
            user = db.execute("SELECT mfa FROM users WHERE email=?",(email,)).fetchone()
        if not user or not user["mfa"]:
            parser.error("Hesap bulunamadı veya hesap MFA kullanmıyor.")
        print(totp(user["mfa"]))
        return
    public_url = (args.public_url or f"http://{args.host}:{args.port}").rstrip("/")
    addr = urlsplit(public_url)
    if addr.scheme not in ("http","https") or not addr.hostname or addr.username or addr.password or addr.query or addr.fragment or addr.path:
        parser.error("--public-url geçerli bir HTTP(S) kök adresi olmalıdır.")
    with ThreadingHTTPServer((args.host,args.port),Web) as server:
        server.public_url = public_url
        print(f"YurtBakım hazır: {public_url}",flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nYurtBakım durduruldu.")


if __name__=="__main__":
    main()
