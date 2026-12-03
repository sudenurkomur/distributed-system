# SonarQube Quality Gate

Her PR ve main push’u için `sonar-quality-gate` işi ilgili Git commit’ini checkout eder, test ve coverage üretir ve SonarQube analizini tamamlar. Scanner analizden dönen compute-engine görevinin Quality Gate sonucunu bekler. Analiz, sunucu veya gate başarısızlığı job’u başarısız bitirir. Coverage ve analiz görev kimliği GitHub Actions artefact’ında bulunur.

CI her çalıştırma için yalnızca runner loopback’inde bir SonarQube Community Build ve ayrı PostgreSQL başlatır. Bootstrap rastgele veritabanı parolası ve tek çalıştırmada kullanılan proje token’ı üretir. Runner dışından kalıcı SonarQube servisi ya da GitHub secret’ı gerekmez. Yerel kurulumda da Compose servisi localhost’a bind edilir.

Community Build yerel PR decoration ve çoklu dal analizi sunmaz. Her run boş bir SonarQube veritabanında PR’ın head commit’ini tek proje olarak tarar. Bu nedenle şu an gate tüm taranan kaynaklar üzerinde hesaplanır. Kalıcı geçmiş ve New Code karşılaştırması için sonraki fazda hedef dal analizi veya desteklenen bir edition ile PR analizi gerekir. Şimdilik tek proje Python paketlerini kapsar. Frontend analiz kapsamı ve LCOV frontend eklendiğinde yapılandırılır.

GitHub ruleset içinde `sonar-quality-gate` required check seçilir. Diğer iki Faz 1 kontrolü `mqtt-contracts` ve `compose-smoke`. PR’nın güncel olması ve konuşmaların çözülmesi de istenir. Merge işini ayarlarken ilk olarak PR üzerinde kontrollerin adlarını doğrula.

## Uygulama kapsamı

Sonar kaynak kapsamı `packages`, `apps` ve `frontend/src` dizinlerini içerir. Kapsam raporu uygulama servislerini de ölçer. GitHub işi frontend derlemesi ve Compose izolasyon kontrolü tamamlandıktan sonra SonarQube sonucunu bekler. Kapsam genişletildiğinde mevcut testler yüzde 80 eşiğinin altında kalabilir. Eşik, daha önce Faz 1 için yeşil olan bir koşuda olduğu gibi aynen uygulanır ve eksik kapsam geliştirme işi olarak takip edilir.

Sonar CI raporu yalnızca koşum sırasında üretilen geçici analiz token'ını kullanır. Gitleaks'in tarihsel `curl-auth-user` eşleşmeleri bu değişkenin referansını yakalıyordu. `.gitleaksignore` yalnızca doğrulanan iki eski parmak izini içerir. Güncel rapor adımı bearer kimlik doğrulaması kullanır.
