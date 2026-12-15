# EV Edge–Fog Charging Lab

Elektrikli araç şarj koordinasyonunu 30 kW istasyon bütçesi altında inceleyen dağıtık sistem laboratuvarı.

## Faz 1 kurulumu

Docker Engine, Docker Compose, OpenSSL ve Python 3.12 gerekir.

```sh
sh scripts/bootstrap-env.sh
docker compose config --quiet
docker compose up -d --wait
docker compose ps
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt -r requirements-training.txt -r requirements-api.txt -r requirements-streaming.txt
.venv/bin/python -m unittest discover -s tests -v
docker compose down
```

Kurulum, EV–Edge ve Edge–PLC HTTPS bağlantıları için yerel sertifikaları `.lab-tls/` altında üretir. Her sunucu kendi anahtarını kullanır. İstemciler laboratuvar CA sertifikasını ve sunucu adını doğrular. Daha önce kurulmuş bir ortamı güncellerken `sh scripts/bootstrap-env.sh` komutunu yeniden çalıştırıp Compose servislerini yeniden oluştur.

`down` volume’ları korur. SQL başlangıç betiği yeni bir PostgreSQL volume’u ilk defa hazırlanırken uygulanır. Sonraki şema değişiklikleri sürümlü migration ile yönetilir.

- [Mimari, servis sözleşmeleri ve yol haritası](docs/architecture.md)
- [Dallar, kontroller ve main’e birleştirme](docs/ci-cd.md)
- [SonarQube Quality Gate ve Community Build sınırları](docs/sonar-quality-gate.md)

## Assumptions

- Faz 1 altyapı servisleri, şema ve MQTT sözleşmelerini kurar. EV, Edge, Fog, PLC ve UI sonraki fazlarda gelir.
- Docker subnet’leri çakışmaları azaltmak için otomatik seçilir. IoT ağı tanımlıdır ve ilk üye servisleri Faz 2’de eklenir.
- Faz 1 servislere host portu açmaz. Local MQTT bağlantıları için TLS’siz ve parolalı iletişim kullanır. Parolalar yerel `.env` dosyasında üretilir.
- Payload’lar saat dilimi içeren ISO 8601 zamanları ve UUID kullanır. Decimal güç alanları JSON sayı dizgesi olarak yazılır. SOC ve SOH birimi yüzdedir. Henüz eğitim veya gerçek veri replay’i çalışmaz.

## Faz 2 simülasyonu

Aynı Compose komutu üç set EV, Edge ve PLC servisini çalıştırır. EV profilleri sentetiktir. EV yerel HTTP üzerinden Edge’e telemetri yollar. Edge doğrulanan veriyi QoS 1 ile Mosquitto’ya iletir. PLC simülatörünün HTTP adaptörü, geçerlilik süresini sınırlayan güç komutu, arıza ve enerji sayaçları içerir. Fog tahsisi gelene kadar PLC güç uygulamaz. Fog karar algoritması, SOH inference ve dashboard ilgili fazlarda eklenir.

## Faz 3 güç tahsisi

Fog son geçerli telemetriyi liveness sinyali olarak kullanır ve her 5 saniyede bir tahsis hesaplar. Komutlar 4 saniyede sona erer. Döngüler arasında kalan 1 saniye farklı tahsislerin aynı anda uygulanmasını engellemek içindir. Fog önce TimescaleDB’ye kararları yazar, ardından MQTT üzerinden yayımlar. DB erişilemezse yeni komut çıkmaz. Telemetri kaydı şu aşamada her döngünün son örneğini saklar.

## Faz 4 batarya sağlığı

[Veri hazırlama, eğitim ve Edge model kullanımı](data/README.md) sentetik demo ile NASA veri modunu açıklar. SOH tahmini bir simülasyon sonucudur. Model dosyası bulunmadığında Edge kapasite oranıyla çalışmayı sürdürür.

## Canlı panel

```sh
sh scripts/bootstrap-env.sh
export DASHBOARD_TOKEN="$(openssl rand -hex 32)"
docker compose --profile dashboard up -d --build
```

Tarayıcıda `http://localhost:8080` adresini aç ve o oturum için oluşturduğun erişim anahtarını gir. Panel yalnızca yerel bilgisayarda yayınlanır. FastAPI, TimescaleDB’den araç ve istasyon durumunu okur. React paneli WebSocket üzerinden her iki saniyede bir güncellenir. Demo anahtarı `viewer` yetkisi verir. Kullanıcı adı ve parolayla erişim için `DASHBOARD_JWT_SECRET` ve kullanacağın hesapların `DASHBOARD_*_PASSWORD_HASH` değişkenlerini tanımla. Kullanıcı adları `viewer`, `operator` ve `admin`. Hash üretmek için API imajında `python -m apps.auth` çalıştır. Argon2 hash'ini `.env` dosyasına yazarken tek tırnak içine al. JWT bir saat geçerlidir. Operator ve admin panelde veritabanı RTT ölçümü çalıştırabilir. Güvenlik taraması geçmişi API'de admin yetkisi ister.

## Prometheus ve Grafana

```sh
export DASHBOARD_TOKEN="$(openssl rand -hex 32)"
export GRAFANA_PASSWORD="$(openssl rand -hex 24)"
docker compose --profile dashboard --profile observability up -d --build
```

Prometheus `http://localhost:9090` üzerinden API metriklerini toplar. Grafana `http://localhost:3001/d/ev-lab` adresinde provision edilen istasyon ve batarya grafiklerini gösterir. İlk Grafana oturumunda kullanıcı adı `admin` ve başlangıçta belirlenen parola kullanılır.

## Ağ ve toparlanma deneyleri

`docker compose exec -T fog-coordinator python -m apps.mqtt_probe --count 100` yerel broker üzerinden ölçülen RTT için p50/p95/p99 ve zaman aşımı oranını verir. Zaman aşımı oranı uygulama katmanına aittir.

`sh scripts/experiments/fog-outage.sh distributed-system` aynı Compose projesinde Fog’u durdurur, PLC gücünün sıfıra düştüğünü kontrol eder ve ardından Fog’u başlatıp gücün geri geldiğini doğrular. Deney sırasında çalışan simülasyonda kısa bir kesinti olur.

## Savunma kontrolleri

`sh scripts/security/check-exposure.sh` Compose yapılandırmasındaki yayınlanan portları ve ağ izolasyonunu denetler. API, Grafana ve Prometheus portları loopback’e bağlanır. Diğer servisler host’a port açmaz.

Dashboard çalışırken OWASP ZAP baseline, Compose içindeki sabit hedefe yönelik pasif bulguları raporlar. İşlem yerel demo paneline tanımlıdır.

```sh
docker compose -f docker-compose.yml -f docker-compose.security.yml \
  --profile dashboard --profile security run --rm --no-deps zap-baseline
```

## Uçtan uca demo ve sınırlı yük testi

Önce Faz 5 ve 6 kurulumuyla simülasyonu, paneli ve izleme servislerini başlat. Araçların veritabanına kayıt olması birkaç saniye sürebilir. Örnek adımlar:

1. Panelde üç aracı ve istasyon tahsisinin 30 kW’ı aşmadığını kontrol et.
2. Grafana’da EV Şarj Laboratuvarı panosunu aç.
3. Fog kesintisi deneyini çalıştır ve gücün geri gelmesini bekle.
4. Aynı `DASHBOARD_TOKEN` ile `python3 scripts/demo/smoke.py --requests 50 --workers 4` çalıştır.
5. `frontend/` içinde `npm ci`, `npx playwright install chromium` ve `npm run test:e2e` çalıştır.
Linux netem senaryosu yalnızca Fog’un broker ağına giden arayüzde çalışır. Desteklenen profiller `delay-50`, `delay-100`, `delay-250`, `jitter`, `loss-1` ve `loss-5`. Değişiklik süre sonunda kaldırılır. Çalıştığı sırada ikinci bir terminalde MQTT RTT probu başlatılabilir.

```sh
docker compose -f docker-compose.yml -f docker-compose.experiments.yml \
  --profile experiments run --rm --no-deps netem /netem.sh delay-50 30
```

Aynı Compose projesinde broker, Edge veya veritabanı toparlanmasını sınamak için
`sh scripts/experiments/failure.sh distributed-system broker` çalıştır. Son argüman `broker`, `edge`, `database` veya `fog` olabilir. Betik yalnızca seçili servisi kısa süre durdurur ve sonunda geri açar.

Ağ profillerinin gerçek MQTT RTT sonuçlarını CSV, JSON ve Markdown'a çıkarmak için netem imajını derle ve probu çalıştır.

```sh
docker compose -f docker-compose.yml -f docker-compose.experiments.yml --profile experiments build netem
python3 scripts/experiments/rtt-report.py --preset baseline delay-50 --probes 10
```

Güvenlik ekranı, yerel ağ için önceden alınmış Nmap XML envanterini admin rolüyle içe alır. `SCAN_ALLOWED_SUBNETS` ortam değişkeninde yalnızca bu Compose labına ait özel IPv4 ağlarını tanımla. Dosyadaki adresler seçilen ağın dışındaysa rapor reddedilir. Bilinen MQTT, Edge ve PLC servisleri izin listesiyle karşılaştırılır.

Panelden ağ deneyleri başlatmak için `LAB_EXPERIMENT_WORKER=enabled` ile API'yi başlat ve
aynı hostta `python3 scripts/experiments/worker.py --project distributed-system` komutunu çalıştır.
API yalnızca operator/admin rolünden gelen izinli senaryoları sıraya alır.
İşçi Docker yetkisini API konteynerine vermeden seçili lab projesinde çalışır ve durumları PostgreSQL'e yazar.

Bağımsız bir Compose projesinde MQTT yük doğrulaması için yalnızca `mqtt-broker`, `timescaledb`
ve `fog-coordinator` servislerini başlat. Fog konteynerinde `python -m apps.telemetry_load --devices 100`
komutunu çalıştır. Boyut seçenekleri 3, 10, 50 ve 100. Test her sanal EV'nin korelasyon kimliğine
karşılık gelen tahsisi doğrular ve p95 gidiş-dönüş süresini ölçer.

Komut gecikmesi için Fog, PLC onayı geldiğinde Edge'in telemetriyi aldığı zamandan ve Fog'un tahsisi
çıkardığı zamandan itibaren geçen süreleri kaydeder. Bu süreler aynı Docker hostunun saatini kullanır.
Dashboard anlık görünümü Redis'te kısa süre paylaşır. Redis erişilemezse API PostgreSQL'den okumayı sürdürür.

Admin, Güvenlik ekranından yerel Docker envanterini de yenileyebilir. Deney işçisi sadece bu
projenin iç ağlarındaki bilinen Edge, PLC ve MQTT konteynerlerinin Linux dinleyici tablolarını okur.
Kayıtlar `LOCAL_LISTENERS` olarak işaretlenir. Nmap XML içe aktarma yolu kendi rapor geçmişini korur.


## 3B istasyon simülasyonu

Panelde **3B Simülasyon** sekmesini veya `http://localhost:8080/?view=simulation` adresini aç. Blender'da üretilen istasyon modeli Three.js içinde gösterilir. Her araç giriş yolundan kendi şarj noktasına ilerler ve çıkış yolundan ayrılır. Sayaçlar oturumdaki ziyaretleri ölçer ve sıfırlanabilir. **Canlı PLC gücü**, panel anahtarıyla bağlanıldığında WebSocket üzerinden gelen istasyon ölçümünü gösterir.

Modeli düzenlemek için Blender 4.5 ile `blender --background --python scripts/visualization/build_station.py` komutunu kullan. Çıktı `frontend/src/station/station.glb` dosyasına yazılır ve ön yüz derlemesine dahil edilir.

## Kafka ile çoklu istasyon simülasyonu

```sh
sh scripts/bootstrap-env.sh
docker compose -f docker-compose.yml -f docker-compose.kafka.yml --profile dashboard up -d --build
python3 scripts/verify-station-stream.py
```

Panelde **3B Simülasyon** sekmesini veya `http://localhost:8080/?view=simulation` adresini aç ve **İstasyon** listesinden IST-01, IST-02 ya da IST-03'ü seç. Tüm tarayıcılar aynı sunucu simülasyonunu görür. Bu istasyonların güç değerleri 7 kW'lık sentetik şarj noktalarından gelir. Mevcut MQTT/PLC telemetrisi İstasyon sekmesinde çalışır.

Üretici, `station.events.v1` Kafka konusuna istasyon kimliğini anahtar olarak kullanarak giriş, çıkış, şarj başlangıcı, şarj bitişi ve durum olaylarını yazar. Durum olaylarını tüketen servis Redis'te kısa ömürlü bir görünüm oluşturur. Panel bu görünümü saniyede bir okur. Simülasyon üreticisi yeniden başladığında sayaçlar yeni bir oturumdan başlar. Kafka günlüğü laboratuvar profilinde 24 saat saklanır. Broker yalnızca Compose iç ağından erişilebilir.

Bu profili kapatmak için aynı Compose dosyaları ve profille `down` çalıştır. Kafka ve mevcut veritabanı birimlerini korumak için `--volumes` ekleme.
