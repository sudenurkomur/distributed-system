# SOH veri kaynakları

Sentetik mod sabit seed ile 9 farklı batarya ve 405 deşarj döngüsü üretir. Değerler demo ve model hattını sınamak içindir.

NASA modu, [NASA Ames PCoE Li-ion Battery Aging](https://data.nasa.gov/dataset/li-ion-battery-aging-datasets) kaydında tanımlanan klasik B-serisi MATLAB dosyalarını okur. [PCoE veri deposundan](https://www.nasa.gov/intelligent-systems-division/discovery-and-systems-health/pcoe/pcoe-data-set-repository/) indirdiğin B0005, B0006, B0007 ve B0018 gibi dosyaları açıp `data/raw/` dizinine yerleştir. Varsayılan nominal kapasite 2 Ah. Farklı bir seri için uygun kapasiteyi `--nominal-capacity` ile gir.

```sh
mkdir -p models/soh data/raw
sh scripts/bootstrap-env.sh
docker compose --profile training run --rm --build cloud-analytics apps.train_soh --mode synthetic --git-sha "$(git rev-parse HEAD)"
# Gerçek dosyaları data/raw/ altına koyduktan sonra:
docker compose --profile training run --rm cloud-analytics apps.train_soh --mode nasa --git-sha "$(git rev-parse HEAD)"
```

Parquet çıktısı `data/processed/` altında oluşur. Model, metadata, özellik şeması ve üç baseline’ın MAE, RMSE, R² sonuçları `models/soh/<version>/` altında saklanır. Gruplama batarya kimliğiyle yapılır. Model seçimi eğitim grubundaki çapraz doğrulamayla yapılır ve ayrılmış bataryalarla değerlendirilir. Kullanılan özellikler voltaj, akım büyüklüğü ve sıcaklıktır.

Edge yalnızca telemetriyle aynı kaynağa ait aktif modeli kullanır. Model yoksa veya kaynak farklıysa kapasite oranını, kapasite de yoksa cihazın sağladığı SOH değerini kullanır. MQTT alanı `inference_mode` sonucu belirtir. Joblib modeli çalıştırılabilir bir serileştirme biçimidir. Model dizinine yalnızca güvenilen yerel eğitim çıktıları konur. Gerçek NASA eğitimi ile canlı NASA replay farklı işlemlerdir. EV simülatörleri bu fazda sentetik telemetri üretir.

Bu aşamada `BATTERY_DATASET_REPLAY` mevcut MQTT ve SQL sözleşmelerinde NASA veri kaynağı için kullanılan etikettir.
