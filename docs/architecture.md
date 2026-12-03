# Mimari ve ilk geliştirme planı

```mermaid
flowchart LR
    EV[3 EV simülatörü] --> Edge[3 Edge servisi]
    Edge --> MQTT[Mosquitto]
    MQTT --> Fog[Fog koordinatörü]
    Fog --> MQTT
    MQTT --> Edge
    Edge --> PLC[3 PLC simülatörü]
    Fog --> DB[(TimescaleDB)]
    Fog --> Redis[(Redis)]
    DB --> API[FastAPI]
    Redis --> API
    API --> UI[React]
    DB --> ML[Cloud Analytics]
    ML --> Registry[Model dosyaları]
    Registry --> Edge
    Fog -. /metrics .-> Prom[Prometheus]
    API -. /metrics .-> Prom
    Prom --> Grafana
```

## Hedef depo yapısı

```text
apps/                       api, frontend, fog, edge, ev, plc, analytics, network-monitor
packages/mqtt_contracts/    ortak Pydantic modelleri
data/                       kaynak ve işlenmiş veri yönergeleri
models/soh/                 model sürümleri
infrastructure/             Mosquitto, TimescaleDB, Prometheus, Grafana, SonarQube
scripts/                    kurulum, deney, veri ve bakım komutları
tests/                      sözleşme, entegrasyon, uçtan uca ve yük testleri
docs/                       mimari ve operasyon
.github/workflows/          PR ve main pipeline’ları
docker-compose.yml          temel servisler ve ağlar
```

## Container, port ve ağ üyeliği

| Servis | Container portu | Ağ | Faz |
| --- | --- | --- | --- |
| Mosquitto | 1883/TCP | edge_fog_net | 1 |
| TimescaleDB | 5432/TCP | cloud_net | 1 |
| Redis | 6379/TCP | cloud_net | 1 |
| EV 01–03 | Çıkış bağlantısı | iot_edge_net | 2 |
| Edge 01–03 | 8081/TCP telemetri | iot_edge_net, edge_fog_net | 2 |
| PLC 01–03 | 5020/TCP HTTP şarj simülasyonu | iot_edge_net | 2 |
| Fog | 9100/TCP metrik | edge_fog_net, cloud_net | 3 |
| Cloud Analytics | Çıkış bağlantısı | cloud_net | 4 |
| API ve Frontend | 8000 ve 80/TCP | cloud_net | 5 |
| Prometheus ve Grafana | 9090 ve 3000/TCP | cloud_net | 6 |
| Network Monitor | Çıkış bağlantısı | edge_fog_net | 7–8 |
| SonarQube ve ayrı Sonar DB | 9000 ve 5432/TCP | cloud_net | 9 |

Portlar container içindir. Faz 1’in üç servisi de Compose sağlık kontrolü kullanır. Sonraki fazların istemcileri ağ kesintilerinde üstel beklemeyle yeniden bağlanır.

## MQTT sözleşmeleri

Ortak alanlar `schema_version=1.0` ve `correlation_id`. Modeller `model_json_schema()` ile JSON Schema üretebilir.

| Topic | Payload | QoS | Retain |
| --- | --- | --- | --- |
| ev/{device_id}/telemetry | Telemetry: mesaj kimliği, sıra, araç ve Edge, zaman, voltaj, akım, sıcaklık, SOC/SOH, talep, limit, durum ve veri kaynağı | 1 | Hayır |
| ev/{device_id}/status | DeviceStatus: araç, zaman ve durum | 1 | Evet |
| ev/{device_id}/heartbeat | Heartbeat: araç, zaman ve sıra | 0 | Hayır |
| fog/allocation/{device_id} | Allocation: tahsis kimliği, araç, güç, istasyon toplamı ve bütçesi, algoritma sürümü, nedenler, başlangıç ve TTL | 1 | Hayır |
| fog/command/{device_id} | StopCommand: komut kimliği, araç, STOP, zaman ve neden | 2 | Hayır |
| system/events | SystemEvent: zaman, kaynak ve olay kodu | 1 | Hayır |
| system/dead-letter | DeadLetter: olay alanları, orijinal topic ve hata | 1 | Hayır |

Heartbeat kaybı sonraki heartbeat ile telafi edilir. QoS 2 STOP teslimatındaki broker–istemci tekrarlarını azaltır. Edge uygulama seviyesinde kimlik tekrarlarını ve gecikmiş mesajları ayrıca reddeder. Retained tahsis kullanılmaz.

## Veritabanı

[SQL şeması](../infrastructure/timescaledb/001-schema.sql) devices, telemetry, allocations, experiments, network_metrics, security_scans, security_findings ve model_versions tablolarını kurar. Telemetry ve network_metrics zamana göre bölünür. Ham telemetri 30, ağ ölçümleri 90 gün saklanır. İleriki fazlarda zaman kovası bazlı özetlerden önce ham kayıt verisi doğrulanır. Tahsisler cihaz, ağ ölçümleri deney ve güvenlik bulguları tarama kaydına bağlıdır.

## API ve Prometheus hedefleri

- Genel sağlık `GET /api/v1/health`, `GET /api/v1/ready`.
- Viewer `GET /api/v1/devices[/{device_id}[/telemetry|/allocations]]`, `/api/v1/station/status`, `/api/v1/station/allocations`, `/api/v1/network/metrics`, `/api/v1/experiments[/{experiment_id}]`, `/api/v1/security/scans[/{scan_id}]`, `/api/v1/model/status` ve canlı `/api/v1/ws`.
- Operator ve admin `POST /api/v1/experiments/{scenario}/start` ve `POST /api/v1/experiments/restore`. Admin `POST /api/v1/security/scans`.
- Sayaçlar `ev_telemetry_messages_total`, `ev_telemetry_invalid_total`, `fog_allocation_cycles_total`, `station_budget_violations_total`, `mqtt_publish_total`, `mqtt_consume_total`, `mqtt_reconnect_total`, `mqtt_duplicate_messages_total`, `stale_allocations_rejected_total`, `fallback_activations_total`, `model_inference_failures_total`, `nmap_scans_total`, `nmap_unexpected_ports_total`.
- Gauge `ev_soc_percent`, `ev_soh_percent`, `ev_temperature_celsius`, `ev_requested_power_kw`, `ev_allocated_power_kw`, `ev_applied_power_kw`, `station_capacity_kw`, `station_allocated_power_kw`, `network_packet_loss_ratio`, `network_jitter_seconds`.
- Histogram `fog_allocation_duration_seconds`, `edge_fog_latency_seconds`, `fog_edge_command_latency_seconds`, `model_inference_duration_seconds`. Kimlik veya correlation ID Prometheus etiketi yapılmaz.

## Backlog

| Issue | Faz |
| --- | --- |
| [#1](https://github.com/sudenurkomur/distributed-system/issues/1) | Platform ve ortak sözleşmeler |
| [#2](https://github.com/sudenurkomur/distributed-system/issues/2) | EV, Edge ve PLC |
| [#3](https://github.com/sudenurkomur/distributed-system/issues/3) | Fog ve 30 kW bütçe |
| [#4](https://github.com/sudenurkomur/distributed-system/issues/4) | SOH modeli |
| [#5](https://github.com/sudenurkomur/distributed-system/issues/5) | API ve canlı dashboard |
| [#6](https://github.com/sudenurkomur/distributed-system/issues/6) | Gözlemlenebilirlik |
| [#7](https://github.com/sudenurkomur/distributed-system/issues/7) | Ağ deneyleri ve toparlanma |
| [#8](https://github.com/sudenurkomur/distributed-system/issues/8) | Savunma kontrolleri |
| [#9](https://github.com/sudenurkomur/distributed-system/issues/9) | CI ve kalite kapısı |
| [#10](https://github.com/sudenurkomur/distributed-system/issues/10) | E2E, yük testi ve demo |

PLC uygulama onayı Edge üzerinden `ev/{device_id}/applied` konusuna QoS 1 ile gönderilir. Fog onayı yalnızca ilgili araç ve süresi geçmemiş tahsis kaydıyla eşleşirse yazar. Onay ilk kez yazılır ve bildirilen güç tahsis sınırını aşamaz. Panel ve Grafana planlanan gücü ve PLC'nin onayladığı gücü ayrı gösterir.
