# Dal, PR ve main akışı

`main` tek kalıcı daldır. Her issue için güncel `main` üzerinden kısa ömürlü ve içeriğe özel bir `feat/`, `fix/`, `test/` veya `chore/` dalı açılır. Örneğin Faz 1 `feat/phase-1-platform`, güç tahsisi `feat/fog-power-allocation`.

```sh
git fetch origin
git switch -c feat/fog-power-allocation origin/main
# Uygula ve doğrula, ardından Conventional Commit ile kaydet.
git push -u origin feat/fog-power-allocation
gh pr create --base main --head feat/fog-power-allocation
```

PR açıklamasına `Closes #3`, test komutları ve sonuçları eklenir. Kontroller ve gerekiyorsa review tamamlanınca GitHub’da **Squash and merge** seçilir. Merge, issue’yu kapatır. Sonraki faz en son `main` üzerinden başlar.

## İş bağımlılıkları

```mermaid
flowchart TD
    PR[Pull request] --> Contracts[Phase 1 sözleşme testleri]
    PR --> Stack[Phase 1 Compose smoke test]
    PR --> Lint[Backend ve frontend lint ve tip kontrolleri]
    Lint --> Unit[Unit test ve coverage]
    Unit --> Sonar[SonarQube Quality Gate]
    Unit --> Integration[Entegrasyon testleri]
    PR --> Sec[Secret, bağımlılık ve container kontrolleri]
    Integration --> Build[Container image build]
    Build --> Baseline[Web güvenlik baseline]
    Contracts --> Merge[Review ve squash merge]
    Stack --> Merge
    Sonar --> Merge
    Baseline --> Merge
    Sec --> Merge
    Merge --> Smoke[main smoke testi]
    Smoke --> Artifact[Release artifact]
```

Phase 1 workflow’u sözleşme, altyapı ve SonarQube Quality Gate kontrollerini çalıştırır. Diğer işler ilgili fazlarda devreye alınır. [Çalışan gate ve edition sınırları](sonar-quality-gate.md).

## SonarQube hedefi

Hedef tasarımda backend ve frontend ayrı proje anahtarları kullanır. Backend pytest XML, frontend Vitest LCOV yükler. Derlenmiş dosyalar, bağımlılıklar ve üretilen kaynaklar analiz kapsamına alınmaz. New Code için reliability, security ve maintainability A, blocker ve critical 0, incelenen security hotspot %100, coverage en az %80 ve duplication en çok %3 hedeflenir. Sonar bekleme adımı kapı başarısızlığında CI’ı başarısız bitirir. SonarQube ayrı PostgreSQL kullanır.

## GitHub kuralı

İşler yeşil sonuç verdikten sonra GitHub Settings → Rules → Rulesets üzerinden `main` için PR zorunluluğu, konuşma çözümü, güncel dal, required status checks ve force push/silme engeli açılır. Erişilebilir bir ikinci reviewer varsa en az bir onay ve kritik dizinler için CODEOWNERS review zorunlu kılınır. Tek kişilik projede sahibin kendi PR’ını onaylayamaması nedeniyle ikinci reviewer eklenene kadar bu kural planlanır. Bu belge GitHub’daki kuralların etkinleştirildiğini göstermez.
