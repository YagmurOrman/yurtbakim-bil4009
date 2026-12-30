
import html
import http.client
import io
import re
import tempfile
import threading
import unittest
from contextlib import closing
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode

import app


class Browser:
    def __init__(self, port):
        self.port = port
        self.cookie = ""
        self.csrf = ""

    def request(self, method, path, body=None, ctype="application/x-www-form-urlencoded"):
        headers = {"Cookie":self.cookie}
        if body is not None:
            headers["Content-Type"] = ctype
        with closing(http.client.HTTPConnection("127.0.0.1",self.port,timeout=8)) as connection:
            connection.request(method,path,body,headers)
            response = connection.getresponse()
            if response.getheader("Set-Cookie"):
                self.cookie = SimpleCookie(response.getheader("Set-Cookie"))["yb"].OutputString().split(";")[0]
            raw = response.read()
            if "text/html" in response.getheader("Content-Type",""):
                tokens = re.findall(rb'name="csrf" value="([^"]+)"',raw)
                if tokens:
                    self.csrf = tokens[0].decode()
            return response.status,response.getheader("Location",""),raw

    def form(self,path,**fields):
        return self.request("POST",path,urlencode({"csrf":self.csrf,**fields}))

    def upload(self,path,key,name,payload,**fields):
        boundary = "ybAcceptanceBoundary"
        chunks = []
        for field,value in {"csrf":self.csrf,**fields}.items():
            chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"\r\n\r\n{value}\r\n'.encode())
        chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"; filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode())
        chunks.extend([payload,f"\r\n--{boundary}--\r\n".encode()])
        return self.request("POST",path,b"".join(chunks),"multipart/form-data; boundary="+boundary)

    def login(self,name):
        self.request("GET","/giris")
        email = name+"@demo.test"
        with closing(app.connect()) as db:
            secret = db.execute("SELECT mfa FROM users WHERE email=?",(email,)).fetchone()[0]
        otp = app.totp(secret) if secret else ""
        response = self.form("/giris",email=email,password=app.DEMO_PASSWORD,otp=otp)
        if response[:2]==(303,"/"):
            self.request("GET","/")
        return response


class Acceptance(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        old_db = app.DB
        self.addCleanup(setattr,app,"DB",old_db)
        app.DB = Path(self.temp.name) / "test.sqlite3"
        app.install()
        self.server = ThreadingHTTPServer(("127.0.0.1",0),app.Web)
        self.server.public_url = f"http://127.0.0.1:{self.server.server_port}"
        thread = threading.Thread(target=self.server.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def browser(self,name):
        browser = Browser(self.server.server_port)
        self.assertEqual(browser.login(name)[:2],(303,"/"))
        return browser

    def assert_status(self,response,status):
        body = response[2].decode("utf-8","replace")
        self.assertEqual(response[0],status,body[body.find("<main>"):][:700])

    def test_fr01_fr03_lifecycle_and_role_boundaries(self):
        student = self.browser("ogrenci")
        manager = self.browser("mudur")
        tech = self.browser("teknisyen")
        data = dict(place=1,asset=1,category="Mobilya",description="Çekmece takılıyor",request_key="acceptance-1")
        self.assert_status(student.form("/bildir",**{**data,"description":""}),400)
        self.assert_status(student.form("/bildir",**{**data,"place":5,"asset":""}),404)
        self.assert_status(student.form("/bildir",**{**data,"csrf":"invalid"}),403)
        first = student.form("/bildir",**data)
        self.assertTrue(first[1].startswith("/bildirim/4?"))
        self.assertTrue(student.form("/bildir",**data)[1].startswith("/bildirim/4?"))
        with closing(app.connect()) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM reports WHERE request_key='acceptance-1'").fetchone()[0],1)
        self.assert_status(student.request("GET","/bildirim/2"),404)
        self.assert_status(manager.request("GET","/is/3"),404)
        self.assert_status(tech.request("GET","/is/5"),404)
        self.assert_status(manager.form("/is/degistir",job=5,action="assign",tech=7,asset=1,priority="Yüksek"),400)
        self.assert_status(manager.form("/is/degistir",job=5,action="assign",tech=3,asset=1,priority="Yüksek"),303)
        self.assert_status(tech.request("GET","/is/5"),200)
        self.assert_status(tech.form("/is/degistir",job=5,action="Bekliyor"),400)
        self.assert_status(tech.form("/is/degistir",job=5,action="Bekliyor",reason="Parça bekleniyor"),303)
        self.assert_status(tech.form("/is/degistir",job=5,action="Çözüm bildir"),400)
        self.assert_status(tech.form("/is/degistir",job=5,action="Çözüm bildir",reason="Ray değişti"),303)
        self.assert_status(student.form("/is/degistir",report=4,action="reopen"),400)
        self.assert_status(student.form("/is/degistir",report=4,action="reopen",reason="Çekmece tekrar takıldı"),303)
        self.assert_status(tech.form("/is/degistir",job=5,action="Çözüm bildir",reason="Ray yeniden takıldı"),303)
        self.assert_status(student.form("/is/degistir",report=4,action="confirm"),303)
        body = student.request("GET","/bildirim/4")[2].decode()
        for text in ("Kapalı","Doğrulandı","Yeniden açıldı","Ray yeniden takıldı"):
            self.assertIn(text,body)

    def test_registered_report_location_and_expanded_inventory(self):
        student = self.browser("ogrenci")
        manager = self.browser("mudur")
        status,_,raw = student.request("GET","/bildir")
        self.assertEqual(status,200)
        page = raw.decode()
        self.assertNotIn('name="custom_place"',page)
        self.assertNotIn('Başka konum',page)
        self.assertIn('<optgroup label="Odalar">',page)
        self.assertIn('<optgroup label="Ortak alanlar">',page)
        for text in ("Oda 101", "Oda 205", "Oda 302", "Yemekhane", "Ortak banyo ve WC", "Yatak", "Gardırop", "Klima", "Kurutma makinesi"):
            self.assertIn(text,page)
        self.assertNotIn("DB-108-Y01",page)
        self.assertNotIn("UB-101-Y01",page)
        with closing(app.connect()) as db:
            asset = db.execute("SELECT id FROM assets WHERE code='KB-205-Y01'").fetchone()[0]
            room = db.execute("SELECT id FROM places WHERE name='Oda 302' AND building=1").fetchone()[0]
            self.assertEqual(db.execute("SELECT count(*) FROM places WHERE building=1").fetchone()[0],23)
            self.assertEqual(db.execute("SELECT count(*) FROM places").fetchone()[0],60)
        data = dict(place=2,asset=asset,category="Mobilya",description="Yatak arızalı",request_key="registered-location")
        self.assert_status(student.form("/bildir",**{**data,"place":"custom"}),400)
        self.assert_status(student.form("/bildir",**{**data,"place":5,"asset":""}),404)
        self.assert_status(student.form("/bildir",**{**data,"asset":1}),400)
        self.assert_status(student.upload("/bildir","photo","",b"",**data),303)
        self.assert_status(student.form("/bildir",**data),303)
        self.assertIn("Oda 205",student.request("GET","/")[2].decode())
        self.assertIn("Oda 205",student.request("GET","/bildirim/4")[2].decode())
        self.assertIn("Oda 205",manager.request("GET","/")[2].decode())
        self.assertIn("Oda 205",manager.request("GET","/aktar?tur=isler")[2].decode("utf-8-sig"))
        self.assert_status(student.request("GET",f"/esya/{asset}"),404)
        self.assert_status(student.form("/bildir",**{**data,"place":room,"asset":"","request_key":"new-room"}),303)
        with closing(app.connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reports WHERE request_key='registered-location'").fetchone()[0],1)
        with closing(http.client.HTTPConnection("127.0.0.1",self.server.server_port,timeout=8)) as connection:
            connection.request("GET","/giris")
            response = connection.getresponse()
            self.assertIn("connect-src 'self'",response.getheader("Content-Security-Policy"))
            response.read()

    def test_existing_database_upgrade_preserves_data(self):
        with closing(app.connect()) as db, db:
            db.execute("DELETE FROM assets WHERE id>6")
            db.execute("DELETE FROM places WHERE id>7")
            db.execute("ALTER TABLE jobs DROP COLUMN custom_place")
            db.execute("PRAGMA user_version=0")
            db.execute("UPDATE assets SET condition='Hasarlı' WHERE id=1")
        app.install()
        app.install()
        with closing(app.connect()) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],2)
            self.assertEqual(db.execute("SELECT count(*) FROM reports").fetchone()[0],3)
            self.assertEqual(db.execute("SELECT count(*) FROM snapshots").fetchone()[0],3)
            self.assertEqual(db.execute("SELECT condition FROM assets WHERE id=1").fetchone()[0],"Hasarlı")
            self.assertEqual(db.execute("SELECT count(*) FROM assets").fetchone()[0],298)
            self.assertEqual(db.execute("SELECT count(*) FROM places").fetchone()[0],60)
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(),[])

    def test_merge_and_cancel(self):
        student = self.browser("ogrenci")
        manager = self.browser("mudur")
        payload = dict(place=3,category="Elektrik",description="Çamaşır makinesi duruyor",request_key="merge")
        self.assert_status(student.form("/bildir",**payload),303)
        self.assert_status(manager.form("/is/degistir",job=5,action="merge",parent=1),400)
        self.assert_status(manager.form("/is/degistir",job=5,action="merge",parent=2),303)
        self.assertIn("İşlemde",student.request("GET","/bildirim/4")[2].decode())
        self.assert_status(student.request("GET","/bildirim/2"),404)
        self.assert_status(manager.form("/is/degistir",job=1,action="cancel"),400)
        self.assert_status(manager.form("/is/degistir",job=1,action="cancel",reason="Test bildirimi geri alındı"),303)

    def test_fr04_snapshots_objections_and_room_move(self):
        manager = self.browser("mudur")
        student = self.browser("ogrenci")
        self.assert_status(manager.form("/esya/durum",asset=1,condition="Hasarlı",quantity=1,reason="Yüzey kırık"),303)
        self.assert_status(manager.form("/teslim/surum",delivery=1,kind="Çıkış",note="Çıkış kontrolü"),303)
        body = student.request("GET","/teslim/1")[2].decode()
        self.assertIn("Hasarlı",body)
        self.assertIn("Değişti",body)
        self.assert_status(student.form("/teslim/itiraz",delivery=1,snapshot=2,detail="Başka sürüm"),400)
        self.assert_status(student.form("/teslim/itiraz",delivery=1,snapshot=4,detail="Giriş fotoğrafı incelenebilir."),303)
        self.assert_status(manager.form("/teslim/yanit",delivery=1,objection=1,answer="Tutanak kontrol edildi."),303)
        self.assertIn("Tutanak kontrol edildi.",student.request("GET","/teslim/1")[2].decode())
        self.assert_status(manager.form("/teslim/surum",delivery=1,kind="Giriş",note="Ek tespit"),303)
        old = manager.request("GET","/teslim/1?surum=1")[2].decode()
        self.assertIn("Giriş SRM-0001",old)
        self.assertIn("İyi · 1 adet",old)
        self.assert_status(manager.form("/teslim/baslat",student=1,place=2,note="Yeni odaya geçiş"),303)
        self.assert_status(student.request("GET","/teslim/1"),404)
        self.assert_status(student.request("GET","/esya/1"),404)

    def test_fr05_scoped_csv_import_export_qr_and_backup(self):
        manager = self.browser("mudur")
        operator = self.browser("isletmeci")
        other = self.browser("diger")
        ops = operator.request("GET","/")[2].decode()
        self.assertIn("Doğu Bina",ops)
        self.assertIn("Kuzey Bina",ops)
        self.assertNotIn("Ufuk Bina",ops)
        self.assert_status(other.request("GET","/is/1"),404)
        self.assert_status(operator.form("/esya/durum",asset=1,condition="Hasarlı",quantity=1,reason="Yetki testi"),403)
        partial = b"kat,konum,ortak\n3,Oda 399,0\n3,Oda 398,9\n"
        self.assert_status(manager.upload("/envanter/yukle","file","odalar.csv",partial,kind="Oda",source="Deneme"),400)
        self.assertNotIn("Oda 399",manager.request("GET","/envanter")[2].decode())
        valid = b"kat,konum,ortak\n3,Oda 399,0\n"
        self.assert_status(manager.upload("/envanter/yukle","file","odalar.csv",valid,kind="Oda",source="Liste A"),303)
        asset = "kat,konum,kod,ad,adet,durum,takip\n3,Oda 399,KB-399-P01,Perde,2,İyi,Adet\n".encode()
        self.assert_status(manager.upload("/envanter/yukle","file","esya.csv",asset,kind="Demirbaş",source="Liste B"),303)
        self.assertIn("KB-399-P01",manager.request("GET","/aktar?tur=esya")[2].decode("utf-8-sig"))
        self.assertNotIn("KB-399-P01",other.request("GET","/aktar?tur=esya")[2].decode("utf-8-sig"))
        status,_,raw = manager.request("GET","/qr/1")
        self.assertEqual(status,200,raw[:200])
        self.assertTrue(raw.startswith(b"\x89PNG"))
        backup = Path(self.temp.name) / "yedek.sqlite3"
        app.backup(backup)
        with closing(app.sqlite3.connect(backup)) as restored:
            self.assertEqual(restored.execute("PRAGMA foreign_key_check").fetchall(),[])
            self.assertEqual(restored.execute("SELECT count(*) FROM assets WHERE code='KB-399-P01'").fetchone()[0],1)

    def test_photo_and_mfa(self):
        from PIL import Image
        manager = Browser(self.server.server_port)
        manager.request("GET","/giris")
        self.assertIn("mesaj=",manager.form("/giris",email="mudur@demo.test",password=app.DEMO_PASSWORD)[1])
        self.assertEqual(manager.login("mudur")[1],"/")
        student = self.browser("ogrenci")
        fields = dict(place=1,category="Diğer",description="Fotoğraf örneği",request_key="photo")
        self.assert_status(student.upload("/bildir","photo","yanlis.png",b"bad",**fields),400)
        image = io.BytesIO()
        Image.new("RGB",(30,30),"red").save(image,format="PNG")
        self.assert_status(student.upload("/bildir","photo","ornek.png",image.getvalue(),**fields),303)
        detail = student.request("GET","/bildirim/4")[2].decode()
        url = html.unescape(re.search(r'src="(/foto/4[^"]+)"',detail).group(1))
        self.assertTrue(student.request("GET",url)[2].startswith(b"\xff\xd8"))
        self.assert_status(student.request("GET","/foto/4"),404)
        self.assert_status(self.browser("ece").request("GET",url),404)


if __name__=="__main__":
    unittest.main(verbosity=2)
