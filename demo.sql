
INSERT INTO jobs(id,place,asset,tech,status,priority,category,summary,created,due) VALUES
(1,1,1,NULL,'Yeni','Normal','Mobilya','Çalışma masasının çekmecesi sıkışıyor.',datetime('now','-3 hours'),datetime('now','+2 days')),
(2,3,4,3,'İşlemde','Yüksek','Elektrik','Çamaşır makinesi programı yarıda kesiyor.',datetime('now','-3 days'),datetime('now','-1 day')),
(3,5,5,7,'Atandı','Normal','Mobilya','Gardırop kapağının menteşesi gevşek.',datetime('now','-1 day'),datetime('now','+1 days')),
(4,7,6,NULL,'Yeni','Normal','Mobilya','Masa ayağı sallanıyor.',CURRENT_TIMESTAMP,datetime('now','+2 days'));
INSERT INTO reports(id,student,job,category,description,request_key) VALUES
(1,1,1,'Mobilya','Çalışma masasının çekmecesi sıkışıyor.','demo-1'),
(2,2,2,'Elektrik','Çamaşır makinesi programı yarıda kesiyor.','demo-2'),
(3,9,3,'Mobilya','Gardırop kapağının menteşesi gevşek.','demo-3');
INSERT INTO deliveries(id,student,place,opened) VALUES(1,1,1,datetime('now','-10 days')),(2,2,2,datetime('now','-8 days')),(3,9,5,datetime('now','-8 days'));
INSERT INTO snapshots(delivery,actor,kind,note,items,created) VALUES
(1,4,'Giriş','Dönem başı teslimi','[{"code":"KB-204-M01","name":"Çalışma masası","quantity":1,"condition":"İyi"},{"code":"KB-204-K01","name":"Çalışma koltuğu","quantity":1,"condition":"İyi"},{"code":"KB-204-P01","name":"Perde","quantity":2,"condition":"İyi"}]',datetime('now','-10 days')),
(2,4,'Giriş','Dönem başı teslimi','[]',datetime('now','-8 days')),
(3,6,'Giriş','Dönem başı teslimi','[{"code":"DB-108-D01","name":"Gardırop","quantity":1,"condition":"İyi"}]',datetime('now','-8 days'));
INSERT INTO audit(actor,building,entity,entity_id,action,detail) VALUES
(1,1,'İş',1,'Oluşturuldu','Yeni öğrenci bildirimi'),
(4,1,'İş',2,'Atandı','Kerem Demir'),
(3,1,'İş',2,'Durum değişti','Atandı → İşlemde'),
(7,2,'İş',3,'Atandı','Doğu Bina teknik ekibi'),
(4,1,'Teslim',1,'Giriş sürümü','Dönem başı teslimi');
